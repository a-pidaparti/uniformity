from contextlib import asynccontextmanager, contextmanager
from io import BytesIO
import os
from pathlib import Path
from shutil import rmtree
from typing import Annotated
from urllib.parse import urlsplit

from alembic import command
from alembic.config import Config
from fastapi import Depends, FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from PIL import Image
from sqlalchemy import delete, or_, select, text
from sqlalchemy.orm import Session

from closet import codex
from closet.models import Item, Outfit, OutfitItem, Photo, now
from closet.photos import MAX_UPLOAD, PhotoError, adjust_display, decode_upload, prepare_adjustment, prepare_upload
from closet.storage import CATEGORIES, SLOTS, make_engine, write_transaction

PACKAGE = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(PACKAGE / "templates"))
templates.env.globals.update(categories=CATEGORIES, slots=SLOTS)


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
    final = media / photo.id
    try:
        staged.rename(final)
    except BaseException:
        rmtree(staged)
        raise
    try:
        yield photo
    except BaseException:
        rmtree(final)
        raise



@contextmanager
def stage_photo(media, upload):
    if not upload or not upload.filename:
        yield None
        return
    try:
        prepared = prepare_upload(media, upload)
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


ITEM_LIMITS = {"name": 120, "subtype": 80, "color": 80, "brand": 100, "size": 80, "tags": 300}


def item_values(
    name: Annotated[str, Form(max_length=ITEM_LIMITS["name"])],
    category: Annotated[str, Form()],
    brand: Annotated[str, Form(max_length=ITEM_LIMITS["brand"])] = "",
    size: Annotated[str, Form(max_length=ITEM_LIMITS["size"])] = "",
    color: Annotated[str, Form(max_length=ITEM_LIMITS["color"])] = "",
    subtype: Annotated[str, Form(max_length=ITEM_LIMITS["subtype"])] = "",
    tags: Annotated[str, Form(max_length=ITEM_LIMITS["tags"])] = "",
    notes: Annotated[str, Form(max_length=2000)] = "",
):
    if category not in CATEGORIES:
        raise HTTPException(422, "Choose a clothing category.")
    return dict(
        name=validate_name(name), category=category, brand=brand.strip(),
        size=size.strip(), color=color.strip(), subtype=subtype.strip(), tags=tags.strip(), notes=notes.strip(),
    )


def outfit_values(
    name: Annotated[str, Form(max_length=120)],
    notes: Annotated[str, Form(max_length=2000)] = "",
    shirt: Annotated[str, Form()] = "",
    pants: Annotated[str, Form()] = "",
    shoes: Annotated[str, Form()] = "",
    watch: Annotated[str, Form()] = "",
    layer: Annotated[str, Form()] = "",
):
    picks = dict(shirt=shirt, pants=pants, shoes=shoes, watch=watch, layer=layer)
    return validate_name(name), notes.strip(), picks


def current_picks(db, outfit_id):
    entries = db.execute(
        select(OutfitItem.slot, Item)
        .join(Item, Item.id == OutfitItem.item_id)
        .where(OutfitItem.outfit_id == outfit_id)
    )
    return {slot: item for slot, item in entries}


def replace_picks(db, outfit_id, picks, previous):
    chosen = [item_id for item_id in picks.values() if item_id]
    if len(set(chosen)) != len(chosen):
        raise HTTPException(422, "Choose a different item for each slot.")
    for slot, (label, category, required) in SLOTS.items():
        item_id = picks[slot]
        if not item_id:
            if required:
                raise HTTPException(422, f"Choose an item for {label.lower()}.")
            continue
        if slot in previous and previous[slot].id == item_id:
            continue
        item = db.get(Item, item_id)
        if not item or item.category != category or item.availability != "Clean":
            raise HTTPException(409, f"The selected item for {label.lower()} is unavailable. Reopen the outfit and choose again.")
    db.execute(delete(OutfitItem).where(OutfitItem.outfit_id == outfit_id))
    for slot, item_id in picks.items():
        if item_id:
            db.add(OutfitItem(outfit_id=outfit_id, slot=slot, item_id=item_id))


def create_app():
    root = Path(os.environ.get("CLOSET_DATA_DIR", "data")).resolve()
    media = root / "media"
    engine = make_engine(root)
    origin = os.environ.get("CLOSET_PUBLIC_ORIGIN", "http://127.0.0.1:8080").rstrip("/")
    parsed = urlsplit(origin)
    owner = os.environ.get("CLOSET_TAILSCALE_USER", "")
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

    @app.middleware("http")
    async def protect(request, call_next):
        host = request.headers.get("host")
        expected_origin = origin
        if (origin in {"http://homebase.taild38770.ts.net:8080", "http://homebase.taild38770.ts.net:8081"}
                and host == f"homebase:{parsed.port}"):
            expected_origin = f"http://{host}"
        elif host != parsed.netloc:
            return JSONResponse({"detail": "Invalid host."}, 400)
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
                return JSONResponse({"detail": "Use a photo smaller than 25 MiB."}, 413)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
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

    @app.get("/")
    def closet(request: Request, q: str = "", category: str = "", state: str = ""):
        with Session(engine) as db:
            query = select(Item).order_by(Item.created_at.desc(), Item.id)
            if q.strip():
                query = query.where(or_(*(
                    field.icontains(q.strip(), autoescape=True)
                    for field in (Item.name, Item.brand, Item.tags, Item.color, Item.size)
                )))
            if category:
                query = query.where(Item.category == category)
            if state == "archived":
                query = query.where(Item.archived_at.is_not(None))
            else:
                query = query.where(Item.archived_at.is_(None))
                if state in {"clean", "dirty"}:
                    query = query.where(Item.dirty == (state == "dirty"))
            items = db.scalars(query).all()
        return templates.TemplateResponse(
            request, "closet.html", dict(items=items, q=q, category=category, state=state)
        )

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

    @app.post("/items/analyze")
    def analyze_item(photo: UploadFile):
        try:
            _, _, image = decode_upload(photo)
        except PhotoError as error:
            return JSONResponse({"detail": str(error)}, status_code=422)
        with codex.workspace() as folder:
            image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
            image.info.clear()
            path = folder / "item.png"
            image.save(path)
            result = codex.describe_item(path, CATEGORIES)

        suggestions = {}
        for field, limit in ITEM_LIMITS.items():
            value = (result[field] or "").strip()
            if value and len(value) <= limit:
                suggestions[field] = value
        if result["category"] in CATEGORIES:
            suggestions["category"] = result["category"]
        return suggestions

    @app.post("/items")
    def add_item(values: Annotated[dict, Depends(item_values)], photo: UploadFile | None = None):
        with stage_photo(media, photo) as staged, write_transaction(engine) as db:
            item = Item(**values)
            db.add(item)
            db.flush()
            if staged:
                staged.item_id = item.id
                db.add(staged)
                item.photo_id = staged.id
        return redirect("/")

    @app.post("/items/laundry")
    def laundry(ids: Annotated[list[str], Form()], state: Annotated[str, Form()], back: Annotated[str, Form()] = ""):
        if state not in {"clean", "dirty"}:
            raise HTTPException(422, "Choose clean or dirty.")
        with write_transaction(engine) as db:
            for item_id in set(ids):
                item = load_row(db, Item, item_id)
                if item.archived_at:
                    raise HTTPException(409, "Restore the archived item before changing laundry status.")
                item.dirty = state == "dirty"
                item.revision += 1
        path = f"/items/{ids[0]}" if back == "item" and len(ids) == 1 else "/"
        return redirect(path)

    @app.post("/items/{item_id}")
    def save_item(
        item_id: str, values: Annotated[dict, Depends(item_values)],
        revision: Annotated[int, Form()], photo: UploadFile | None = None,
    ):
        with stage_photo(media, photo) as staged, write_transaction(engine) as db:
            item = load_row(db, Item, item_id)
            check_revision(item, revision)
            if item.category != values["category"] and db.scalar(
                select(OutfitItem.item_id).where(OutfitItem.item_id == item_id).limit(1)
            ):
                raise HTTPException(409, "Swap this item out of its saved outfits before changing its category.")
            for field, value in values.items():
                setattr(item, field, value)
            if staged:
                staged.item_id = item.id
                db.add(staged)
                item.photo_id = staged.id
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
            if not item.photo_id or item.photo_id != photo_id:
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
            if not item.photo_id or item.photo_id != photo_id:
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
        prepared = prepare_adjustment(media, image, photo_id)
        with commit_media(media, prepared) as photo, write_transaction(engine) as db:
            item = load_row(db, Item, item_id)
            check_revision(item, revision)
            photo.item_id = item.id
            db.add(photo)
            item.photo_id = photo.id
            item.revision += 1
        return redirect(f"/items/{item_id}")

    @app.get("/media/{photo_id}/{variant}")
    def get_photo(photo_id: str, variant: str):
        if variant not in {"display", "thumb"}:
            raise HTTPException(404, "Photo variant unavailable.")
        with Session(engine) as db:
            photo = load_row(db, Photo, photo_id)
            path = media / photo.id / (variant + ".webp")
        if not path.is_file():
            raise HTTPException(404, "Photo file unavailable.")
        return FileResponse(path, media_type="image/webp")

    @app.get("/outfits")
    def outfit_list(request: Request):
        with Session(engine) as db:
            outfits = db.scalars(select(Outfit).order_by(Outfit.created_at.desc())).all()
            entries = [(outfit, current_picks(db, outfit.id)) for outfit in outfits]
        return templates.TemplateResponse(request, "outfits.html", dict(entries=entries))

    @app.get("/outfits/{outfit_id}")
    @app.get("/outfits/new")
    def builder(request: Request, outfit_id: str = ""):
        with Session(engine) as db:
            outfit = load_row(db, Outfit, outfit_id) if outfit_id else None
            selected = current_picks(db, outfit_id) if outfit else {}
            eligible = db.scalars(
                select(Item).where(Item.archived_at.is_(None), Item.dirty.is_(False)).order_by(Item.name)
            ).all()
        return templates.TemplateResponse(
            request, "builder.html", dict(outfit=outfit, selected=selected, eligible=eligible)
        )

    @app.exception_handler(codex.SuggestionError)
    async def suggestion_error(request, error):
        return JSONResponse({"detail": str(error)}, status_code=503)

    @app.post("/outfits/suggest")
    def suggest_outfit(
        name: Annotated[str, Form(max_length=120)] = "",
        notes: Annotated[str, Form(max_length=2000)] = "",
        shirt: Annotated[str, Form()] = "",
        pants: Annotated[str, Form()] = "",
        shoes: Annotated[str, Form()] = "",
        watch: Annotated[str, Form()] = "",
        layer: Annotated[str, Form()] = "",
    ):
        picks = dict(shirt=shirt, pants=pants, shoes=shoes, watch=watch, layer=layer)
        with Session(engine) as db:
            eligible = db.scalars(
                select(Item).where(Item.archived_at.is_(None), Item.dirty.is_(False)).order_by(Item.name)
            ).all()
        candidates = {
            slot: [item for item in eligible if item.category == category]
            for slot, (_, category, _) in SLOTS.items()
        }
        pinned = {slot: value for slot, value in picks.items() if value}
        return codex.suggest_outfit(candidates, f"{name} {notes}", pinned)

    @app.post("/outfits")
    def create_outfit(values: Annotated[tuple, Depends(outfit_values)]):
        name, notes, picks = values
        with write_transaction(engine) as db:
            outfit = Outfit(name=name, notes=notes)
            db.add(outfit)
            db.flush()
            replace_picks(db, outfit.id, picks, {})
            outfit_id = outfit.id
        return redirect(f"/outfits/{outfit_id}")

    @app.post("/outfits/{outfit_id}")
    def update_outfit(outfit_id: str, revision: Annotated[int, Form()], values: Annotated[tuple, Depends(outfit_values)]):
        name, notes, picks = values
        with write_transaction(engine) as db:
            outfit = load_row(db, Outfit, outfit_id)
            check_revision(outfit, revision)
            replace_picks(db, outfit.id, picks, current_picks(db, outfit_id))
            outfit.name, outfit.notes = name, notes
            outfit.revision += 1
        return redirect("/outfits")

    @app.post("/outfits/{outfit_id}/delete")
    def delete_outfit(outfit_id: str, revision: Annotated[int, Form()]):
        with write_transaction(engine) as db:
            outfit = load_row(db, Outfit, outfit_id)
            check_revision(outfit, revision)
            db.delete(outfit)
        return redirect("/outfits")

    return app
