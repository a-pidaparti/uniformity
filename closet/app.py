from secrets import compare_digest
from contextlib import asynccontextmanager, contextmanager
from io import BytesIO
import os
from pathlib import Path
from shutil import rmtree
from typing import Annotated
from time import monotonic
from threading import Lock
from urllib.parse import urlsplit

from alembic import command
from alembic.config import Config
from fastapi import Depends, FastAPI, Form, HTTPException, Request, UploadFile, Query
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from PIL import Image
from sqlalchemy import func, or_, select, text, update
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from closet import codex, weather
from closet.models import Draft, Item, Outfit, OutfitItem, Photo, now
from closet.photos import MAX_UPLOAD, PHOTO_TYPES, PhotoError, adjust_display, process_upload, stage_variants
from closet.signin import CALLBACK, configured_login
from closet.storage import CATEGORIES, CONTEXTS, SLOTS, make_engine, new_id, write_transaction

PACKAGE = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(PACKAGE / "templates"))
templates.env.globals.update(categories=CATEGORIES, slots=SLOTS, contexts=CONTEXTS)


def load_row(db, model, row_id):
    row = db.get(model, row_id)
    if row is None:
        raise HTTPException(404, "This entry could not be found.")
    return row


def check_revision(row, revision):
    if row.revision != revision:
        raise HTTPException(409, "This entry changed in another tab. Reopen it and try again.")


def redirect(path):
    return RedirectResponse(path, status_code=303)


def validate_name(name):
    name = name.strip()
    if not name:
        raise HTTPException(422, "Enter a name before saving.")
    return name


@contextmanager
def commit_media(media, prepared):
    photo, staged = prepared
    try:
        staged = staged.rename(media / photo.id)
        yield photo
    except BaseException:
        rmtree(staged)
        raise


def attach_photo(db, item, photo):
    photo.item_id = item.id
    db.add(photo)
    item.photo_id = photo.id


@contextmanager
def stage_photo(media, upload, expected):
    if not expected and (not upload or not upload.filename):
        yield None
        return
    try:
        prepared = stage_variants(media, process_upload(upload, expected))
    except PhotoError as error:
        raise HTTPException(422, str(error)) from error
    with commit_media(media, prepared) as photo:
        yield photo


def photo_adjustment(
    angle: Annotated[float, Form(ge=-180, le=180)] = 0,
    left: Annotated[float, Form(ge=0, le=85)] = 0,
    top: Annotated[float, Form(ge=0, le=85)] = 0,
    right: Annotated[float, Form(ge=0, le=85)] = 0,
    bottom: Annotated[float, Form(ge=0, le=85)] = 0,
):
    return angle, left, top, right, bottom


ITEM_LIMITS = {"name": 120, "subtype": 80, "brand": 100, "size": 80, "color": 80, "tags": 300}
templates.env.globals.update(limits=ITEM_LIMITS, photo_types=PHOTO_TYPES)
MAX_QUANTITY = 2**63 - 1


def item_values(
    name: Annotated[str, Form(max_length=ITEM_LIMITS["name"])],
    category: Annotated[str, Form()],
    brand: Annotated[str, Form(max_length=ITEM_LIMITS["brand"])] = "",
    size: Annotated[str, Form(max_length=ITEM_LIMITS["size"])] = "",
    color: Annotated[str, Form(max_length=ITEM_LIMITS["color"])] = "",
    subtype: Annotated[str, Form(max_length=ITEM_LIMITS["subtype"])] = "",
    tags: Annotated[str, Form(max_length=ITEM_LIMITS["tags"])] = "",
    notes: Annotated[str, Form(max_length=2000)] = "",
    quantity: Annotated[int | None, Form(ge=1, le=MAX_QUANTITY)] = None,
    contexts: Annotated[list[str], Form()] = [],
):
    if category not in CATEGORIES:
        raise HTTPException(422, "Choose a clothing category.")
    values = dict(name=validate_name(name), category=category, brand=brand.strip(), size=size.strip(),
                  color=color.strip(), subtype=subtype.strip(), tags=tags.strip(), notes=notes.strip())
    if contexts:
        if any(key and key not in CONTEXTS for key in contexts):
            raise HTTPException(422, "Unknown context.")
        values.update({key: key in contexts for key in CONTEXTS})
    if quantity is not None:
        values["quantity"] = quantity
    return values


def create_app():
    root = Path(os.environ.get("CLOSET_DATA_DIR", "data")).resolve()
    media = root / "media"
    engine = make_engine(root)
    origin = os.environ.get("CLOSET_PUBLIC_ORIGIN", "http://127.0.0.1:8080").rstrip("/")
    parsed = urlsplit(origin)
    owner = os.environ.get("CLOSET_TAILSCALE_USER", "")
    query_token = os.environ.get("CLOSET_QUERY_TOKEN", "").strip()
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.path or parsed.query or parsed.fragment:
        raise RuntimeError("CLOSET_PUBLIC_ORIGIN must contain a scheme and host, plus the port if needed.")
    if not owner and parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise RuntimeError("CLOSET_TAILSCALE_USER is required for Tailnet access.")

    @asynccontextmanager
    async def lifespan(_app):
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        media.mkdir(mode=0o700, exist_ok=True)
        config = Config(str(PACKAGE.parent / "alembic.ini"))
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        yield
        engine.dispose()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=str(PACKAGE / "static")), name="static")

    login = configured_login(origin)
    if login:
        login.routes(app, templates)

    def pending_count():
        with Session(engine) as db:
            return db.scalar(select(func.count()).select_from(Draft))

    @app.middleware("http")
    async def protect(request, call_next):
        if request.url.path == "/health" and request.client.host == "127.0.0.1":
            return await call_next(request)
        host = request.headers.get("host")
        expected_origin = origin
        if (origin in {"http://homebase.taild38770.ts.net:8080", "http://homebase.taild38770.ts.net:8081"}
                and host == f"homebase:{parsed.port}"):
            expected_origin = f"http://{host}"
        elif host != parsed.netloc:
            return JSONResponse({"detail": "Invalid host."}, 400)
        if request.url.path == "/api/closet" and request.method == "GET":
            auth = request.headers.getlist("authorization")
            identities = request.headers.getlist("tailscale-user-login")
            if (not query_token or len(auth) != 1
                    or not compare_digest(auth[0].encode(), f"Bearer {query_token}".encode())):
                return JSONResponse({"detail": "Access denied."}, 401, headers={"WWW-Authenticate": "Bearer"})
            if identities and identities != [owner]:
                return JSONResponse({"detail": "Access denied."}, 403)
            response = await call_next(request)
            response.headers["Cache-Control"] = "private, no-store"
            return response
        if owner and request.headers.getlist("tailscale-user-login") != [owner]:
            return JSONResponse({"detail": "Access denied."}, 403)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            if request.headers.get("origin") != expected_origin:
                return JSONResponse({"detail": "This form must be submitted from the closet app."}, 403)
            try:
                length = int(request.headers.get("content-length", "0"))
            except ValueError:
                return JSONResponse({"detail": "Invalid request length."}, 400)
            if length > MAX_UPLOAD + 1024 * 1024:
                return JSONResponse({"detail": "Use a photo up to 100 MiB."}, 413)
        auth_page = login and request.url.path in {"/signin", "/auth/openai", CALLBACK}
        if login and not auth_page and not request.url.path.startswith("/static/"):
            if not login.authenticated(request):
                if request.method == "GET" and "text/html" in request.headers.get("accept", ""):
                    return RedirectResponse("/signin", 303, headers={"Cache-Control": "no-store"})
                return JSONResponse({"detail": "Sign in to open this wardrobe."}, 401,
                                    headers={"Cache-Control": "no-store"})
            request.state.chatgpt = True
        if (not auth_page and request.method == "GET"
                and not request.url.path.startswith(("/static/", "/media/", "/health"))):
            request.state.pending = await run_in_threadpool(pending_count)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer" if auth_page else "same-origin"
        response.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' blob:; object-src 'none'; frame-ancestors 'none'; form-action 'self'"
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @app.exception_handler(HTTPException)
    async def handle_error(request, error):
        return templates.TemplateResponse(
            request, "error.html", {"message": error.detail}, status_code=error.status_code
        )

    @app.get("/health")
    def health():
        with Session(engine) as db:
            db.execute(text("SELECT 1"))
        return {"status": "ok"}

    def matches_term(term):
        fields = (Item.name, Item.subtype, Item.brand, Item.tags, Item.color, Item.size)
        matches = [field.icontains(term, autoescape=True) for field in fields]
        matches.extend(getattr(Item, key) for key in CONTEXTS if term.casefold() in key)
        return or_(*matches)

    @app.get("/")
    def closet(request: Request, q: str = "", category: str = "", state: str = ""):
        with Session(engine) as db:
            query = select(Item).order_by(Item.created_at.desc(), Item.id)
            if q.strip():
                query = query.where(matches_term(q.strip()))
            if category:
                query = query.where(Item.category == category)
            query = query.where(Item.archived_at.is_not(None) if state == "archived" else Item.archived_at.is_(None))
            if state in {"clean", "dirty"}:
                query = query.where(Item.dirty_count > 0 if state == "dirty" else Item.dirty_count < Item.quantity)
            items = db.scalars(query).all()
            dirty_total = db.scalar(select(func.sum(Item.dirty_count)).where(Item.archived_at.is_(None))) or 0
        return templates.TemplateResponse(
            request, "closet.html", dict(items=items, q=q, category=category, state=state, dirty_total=dirty_total)
        )

    @app.get("/api/closet")
    def inventory(name: str = "", category: str = "", color: str = "", q: str = "",
                  offset: int = Query(0, ge=0, le=MAX_QUANTITY), limit: int = Query(30, ge=1, le=100)):
        query = select(Item).where(Item.archived_at.is_(None)).order_by(Item.created_at.desc(), Item.id)
        if q.strip():
            query = query.where(matches_term(q.strip()))
        for field, value in ((Item.name, name), (Item.category, category), (Item.color, color)):
            if value.strip():
                query = query.where(field.icontains(value.strip(), autoescape=True))
        with Session(engine) as db:
            items = db.scalars(query.offset(offset).limit(limit + 1)).all()
        return {
            "items": [dict(id=item.id, name=item.name, category=item.category, subtype=item.subtype,
                           brand=item.brand, color=item.color, size=item.size, tags=item.tags,
                           quantity=item.quantity, clean_count=item.clean_count,
                           dirty_count=item.dirty_count, availability=item.availability,
                           contexts=item.contexts)
                      for item in items[:limit]],
            "next_offset": offset + limit if len(items) > limit else None,
        }

    @app.post("/items/{item_id}/context")
    def toggle_context(item_id: str, context: Annotated[str, Form()],
                       selected: Annotated[bool | None, Form()] = None):
        if context not in CONTEXTS:
            raise HTTPException(422, "Unknown context.")
        with write_transaction(engine) as db:
            item = load_row(db, Item, item_id)
            if selected is None:
                selected = not getattr(item, context)
            setattr(item, context, selected)
        return {"selected": selected}

    @app.get("/items/new")
    def new_item(request: Request):
        return templates.TemplateResponse(request, "item.html", dict(item=None, affected=[]))

    @app.get("/items/{item_id}")
    def edit_item(request: Request, item_id: str):
        with Session(engine) as db:
            item = load_row(db, Item, item_id)
            affected = db.scalars(
                select(Outfit.name).join(OutfitItem).where(OutfitItem.item_id == item_id).order_by(Outfit.name)
            ).all()
        return templates.TemplateResponse(request, "item.html", dict(item=item, affected=affected))

    @app.post("/items/preview")
    def preview_item(photo: UploadFile):
        try:
            catalog = process_upload(photo)
        except PhotoError as error:
            return JSONResponse({"detail": str(error)}, status_code=422)
        return Response(catalog.variants["display"], media_type="image/webp",
                        headers={"X-Catalog-Id": catalog.key})

    @app.post("/items/analyze")
    def analyze_item(photo: UploadFile | None = None, catalog_id: Annotated[str, Form()] = ""):
        try:
            return suggestions(process_upload(photo, catalog_id).details)
        except PhotoError as error:
            return JSONResponse({"detail": str(error)}, status_code=422)

    def suggestions(result):
        values = {}
        for field, limit in ITEM_LIMITS.items():
            value = result.get(field)
            if isinstance(value, str) and 0 < len(value.strip()) <= limit:
                values[field] = value.strip()
        if isinstance(result.get("category"), str) and result["category"] in CATEGORIES:
            values["category"] = result["category"]
        return values

    @app.get("/review")
    def review(request: Request):
        with Session(engine) as db:
            drafts = db.scalars(select(Draft).order_by(Draft.created_at, Draft.id)).all()
        return templates.TemplateResponse(request, "review.html", dict(drafts=drafts))

    def draft_response(draft):
        return {"id": draft.id, "card": templates.get_template("draft.html").render(draft=draft)}

    @app.post("/review")
    def upload_draft(key: Annotated[str, Form(pattern=r"^[a-f0-9]{32}$")],
                     photo: UploadFile | None = None, automatic: Annotated[bool, Form()] = False):
        # A retry can check its receipt before sending the file again.
        with Session(engine) as db:
            if draft := db.get(Draft, key):
                return draft_response(draft)
            if db.get(Item, key):
                return {"id": key}
        if not photo:
            return {"missing": True}
        try:
            catalog = process_upload(photo)
            staged, directory = stage_variants(media, catalog)
        except PhotoError as error:
            return JSONResponse({"detail": str(error)}, status_code=422)
        staged.id = key
        details = suggestions(catalog.details)
        draft = Draft(id=key, filename=(photo.filename or "Photo")[:255],
                      original_type=staged.original_type, width=staged.width, height=staged.height,
                      suggestions=details if automatic else {"pending": details})
        try:
            with commit_media(media, (staged, directory)), write_transaction(engine) as db:
                db.add(draft)
        except OSError:
            # A concurrent retry may have already committed this key.
            with Session(engine) as db:
                if existing := db.get(Draft, key):
                    return draft_response(existing)
                if db.get(Item, key):
                    return {"id": key}
                raise
        return draft_response(draft)

    @app.post("/review/{draft_id}/analyze")
    def analyze_draft(draft_id: str):
        with Session(engine) as db:
            draft = load_row(db, Draft, draft_id)
            details = draft.suggestions.get("pending")
            if draft.suggestions and details is None:
                return draft.suggestions
        if details is None:
            # Legacy drafts have no identification saved.
            with codex.workspace() as folder:
                path = folder / "item.png"
                with Image.open(media / draft_id / "display.webp") as image:
                    image.thumbnail((1024, 1024))
                    image.save(path, compress_level=1)
                details = suggestions(codex.describe_item(path))
        with write_transaction(engine) as db:
            draft = load_row(db, Draft, draft_id)
            draft.suggestions = details
            return details

    @app.post("/review/{draft_id}/quantity")
    def update_quantity(draft_id: str, quantity: Annotated[int, Form(ge=1, le=MAX_QUANTITY)]):
        with write_transaction(engine) as db:
            load_row(db, Draft, draft_id).quantity = quantity
        return {"quantity": quantity}

    @app.post("/review/{draft_id}/approve")
    def approve_draft(draft_id: str, values: Annotated[dict, Depends(item_values)]):
        with write_transaction(engine) as db:
            if db.get(Item, draft_id):
                return redirect("/review")
            draft = load_row(db, Draft, draft_id)
            values.setdefault("quantity", draft.quantity)
            item = Item(id=draft.id, **values)
            db.add(item)
            db.flush()
            photo = Photo(id=draft.id, original_type=draft.original_type, width=draft.width, height=draft.height)
            attach_photo(db, item, photo)
            db.delete(draft)
        return redirect("/review")

    @app.post("/review/{draft_id}/discard")
    def discard_draft(draft_id: str):
        discarded = None
        try:
            with write_transaction(engine) as db:
                draft = load_row(db, Draft, draft_id)
                directory = media / draft.id
                discarded = directory.rename(media / (".discard-" + new_id()))
                db.delete(draft)
        except BaseException:
            if discarded is not None:
                discarded.rename(directory)
            raise
        rmtree(discarded)
        return redirect("/review")

    @app.post("/items")
    def add_item(values: Annotated[dict, Depends(item_values)], photo: UploadFile | None = None,
                 catalog_id: Annotated[str, Form()] = ""):
        with stage_photo(media, photo, catalog_id) as staged, write_transaction(engine) as db:
            item = Item(**values)
            db.add(item)
            db.flush()
            if staged:
                attach_photo(db, item, staged)
        return redirect("/")

    @app.post("/laundry/wash-all")
    def wash_all(request: Request):
        with write_transaction(engine) as db:
            db.execute(update(Item).where(Item.archived_at.is_(None), Item.dirty_count > 0)
                       .values(dirty_count=0, revision=Item.revision + 1))
        return redirect("/?" + request.url.query if request.url.query else "/")

    @app.post("/items/laundry")
    def laundry(request: Request, ids: Annotated[list[str], Form()], state: Annotated[str, Form()],
                back: Annotated[str, Form()] = ""):
        if state != "dirty" or len(set(ids)) != 1:
            raise HTTPException(422, "Choose one item to mark dirty.")
        with write_transaction(engine) as db:
            item = load_row(db, Item, ids[0])
            if item.archived_at:
                raise HTTPException(409, "Restore the archived item before changing laundry status.")
            if item.clean_count:
                item.dirty_count += 1
                item.last_dirty_at = now()
                item.revision += 1
        if back == "item":
            return redirect(f"/items/{ids[0]}")
        return redirect("/?" + request.url.query if request.url.query else "/")

    @app.post("/items/{item_id}")
    def save_item(
        item_id: str, values: Annotated[dict, Depends(item_values)],
        revision: Annotated[int, Form()], photo: UploadFile | None = None,
        catalog_id: Annotated[str, Form()] = "",
    ):
        with stage_photo(media, photo, catalog_id) as staged, write_transaction(engine) as db:
            item = load_row(db, Item, item_id)
            check_revision(item, revision)
            if item.category != values["category"] and db.scalar(
                select(OutfitItem.item_id).where(OutfitItem.item_id == item_id).limit(1)
            ):
                raise HTTPException(409, "This item belongs to a previous outfit. Its category is fixed.")
            # Added copies are clean. Remove clean copies first when downsizing.
            if "quantity" in values:
                item.dirty_count = min(item.dirty_count, values["quantity"])
            for field, value in values.items():
                setattr(item, field, value)
            if staged:
                attach_photo(db, item, staged)
            item.revision += 1
        return redirect(f"/items/{item_id}")

    @app.post("/items/{item_id}/membership")
    def membership(item_id: str, action: Annotated[str, Form()], revision: Annotated[int, Form()]):
        if action not in {"archive", "restore"}:
            raise HTTPException(422, "Choose whether to remove or restore the item.")
        with write_transaction(engine) as db:
            item = load_row(db, Item, item_id)
            check_revision(item, revision)
            item.archived_at = now() if action == "archive" else None
            item.revision += 1
        return redirect("/" if action == "archive" else f"/items/{item_id}")


    @app.get("/items/{item_id}/photo")
    def edit_photo(request: Request, item_id: str):
        with Session(engine) as db:
            item = load_row(db, Item, item_id)
            if not item.photo_id:
                raise HTTPException(404, "Add a photo before editing it.")
        return templates.TemplateResponse(request, "photo.html", dict(item=item))

    @app.post("/items/{item_id}/photos/{photo_id}/suggest")
    def suggest_photo(item_id: str, photo_id: str, revision: Annotated[int, Form()]):
        with Session(engine) as db:
            item = load_row(db, Item, item_id)
            check_revision(item, revision)
            if item.photo_id != photo_id:
                raise HTTPException(409, "Reopen the current photo.")
        with codex.workspace() as folder:
            path = folder / "garment.png"
            with Image.open(media / photo_id / "display.webp") as image:
                image.thumbnail((1024, 1024))
                image.save(path)
            return codex.suggest_photo(os.environ.get("CLOSET_CODEX", "codex"), folder, path)

    @app.post("/items/{item_id}/photos/{photo_id}/edit")
    @app.post("/items/{item_id}/photos/{photo_id}/apply")
    def adjust_photo(
        request: Request, item_id: str, photo_id: str,
        revision: Annotated[int, Form()], values: Annotated[tuple, Depends(photo_adjustment)],
    ):
        with Session(engine) as db:
            item = load_row(db, Item, item_id)
            check_revision(item, revision)
            if item.photo_id != photo_id:
                raise HTTPException(409, "This photo has been replaced. Open the current photo to edit it.")
        try:
            image = adjust_display(media, photo_id, *values)
        except PhotoError as error:
            raise HTTPException(422, str(error)) from error
        if request.url.path.endswith("/edit"):
            image.thumbnail((800, 800))
            output = BytesIO()
            image.save(output, format="WEBP", quality=85)
            return Response(output.getvalue(), media_type="image/webp")
        staged = stage_variants(media, image, source_id=photo_id)
        with commit_media(media, staged) as photo, write_transaction(engine) as db:
            item = load_row(db, Item, item_id)
            check_revision(item, revision)
            attach_photo(db, item, photo)
            item.revision += 1
        return redirect(f"/items/{item_id}")

    @app.get("/media/{photo_id}/{variant}")
    def get_photo(photo_id: str, variant: str):
        if variant not in {"display", "thumb"}:
            raise HTTPException(404, "Photo variant unavailable.")
        with Session(engine) as db:
            photo = db.get(Photo, photo_id) or load_row(db, Draft, photo_id)
            path = media / photo.id / (variant + ".webp")
        if not path.is_file():
            raise HTTPException(404, "Photo file unavailable.")
        return FileResponse(path, media_type="image/webp")

    @app.get("/outfits/saved")
    def outfit_list(request: Request):
        with Session(engine) as db:
            # ponytail: load all saved outfits and their picks in one query.
            rows = db.execute(
                select(Outfit, OutfitItem.slot, Item)
                .outerjoin(OutfitItem, OutfitItem.outfit_id == Outfit.id)
                .outerjoin(Item, Item.id == OutfitItem.item_id)
                .order_by(Outfit.created_at.desc())
            )
            entries = {}
            for outfit, slot, item in rows:
                picks = entries.setdefault(outfit, {})
                if slot is not None:
                    # Previously saved outfits used "layer" for the outer shirt.
                    picks["overlayer" if slot == "layer" else slot] = item
        return templates.TemplateResponse(request, "outfits.html", dict(entries=entries.items()))

    # ponytail: the picker and Codex share the same eligibility rules.
    def eligible_items(db):
        clean = select(Item).where(Item.archived_at.is_(None), Item.dirty_count < Item.quantity)
        return db.scalars(clean.order_by(Item.name)).all()

    @app.get("/outfits")
    @app.get("/outfits/new")
    def builder(request: Request):
        with Session(engine) as db:
            eligible = eligible_items(db)
        return templates.TemplateResponse(request, "builder.html", dict(eligible=eligible))

    @app.exception_handler(codex.SuggestionError)
    async def suggestion_error(request, error):
        return JSONResponse({"detail": str(error)}, status_code=503)

    forecasts = {}
    forecast_lock = Lock()

    @app.post("/outfits/forecast")
    def get_forecast(location: Annotated[str, Form(min_length=2, max_length=120)]):
        try:
            result = weather.forecast(location.strip())
        except weather.WeatherError as error:
            return JSONResponse({"detail": str(error)}, status_code=422)
        token = new_id()
        with forecast_lock:
            now_seconds = monotonic()
            for key, (expiry, _) in list(forecasts.items()):
                if expiry <= now_seconds:
                    del forecasts[key]
            forecasts[token] = (now_seconds + 600, result["conditions"])
        return {**result, "token": token}

    @app.post("/outfits/suggest")
    def suggest_outfit(
        context: Annotated[str, Form(max_length=500)] = "",
        forecast_token: Annotated[str, Form(max_length=32)] = "",
        shirt: Annotated[str, Form()] = "",
        pants: Annotated[str, Form()] = "",
        shoes: Annotated[str, Form()] = "",
        watch: Annotated[str, Form()] = "",
        overlayer: Annotated[str, Form()] = "",
        underlayer: Annotated[str, Form()] = "",
    ):
        picks = dict(shirt=shirt, pants=pants, shoes=shoes, watch=watch,
                     overlayer=overlayer, underlayer=underlayer)
        with Session(engine) as db:
            eligible = eligible_items(db)
        candidates = {
            slot: [item for item in eligible if item.category == category]
            for slot, (_, category, _) in SLOTS.items()
        }
        pinned = {slot: value for slot, value in picks.items() if value}
        conditions = ""
        if forecast_token:
            with forecast_lock:
                expiry, conditions = forecasts.get(forecast_token, (0, ""))
            if expiry <= monotonic():
                return JSONResponse({"detail": "Forecast expired. Refresh it or turn off weather."}, 422)
        return codex.suggest_outfit(candidates, "", pinned, context.strip(), conditions)

    return app
