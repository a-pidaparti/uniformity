from collections import OrderedDict
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import logging
from time import perf_counter
from pathlib import Path
from shutil import rmtree
from tempfile import mkdtemp
from threading import Lock

import rawpy
from PIL import Image, ImageOps, UnidentifiedImageError
from pillow_heif import register_heif_opener

from closet import cleanup, codex
from closet.models import Photo
from closet.storage import new_id

register_heif_opener()
MAX_UPLOAD = 100 * 1024 * 1024
MAX_PIXELS = 60_000_000
PHOTO_TYPES = "image/jpeg,image/png,image/webp,image/heic,image/heif,image/x-adobe-dng,.jpg,.jpeg,.png,.webp,.heic,.heif,.dng"
# iPhone JPEGs with an auxiliary image can open as MPO. Pillow starts on the primary frame.
ALLOWED = {"JPEG": "image/jpeg", "MPO": "image/jpeg", "PNG": "image/png",
           "WEBP": "image/webp", "HEIF": "image/heif"}


class PhotoError(ValueError):
    pass


@dataclass
class Catalog:
    key: str
    mime: str
    variants: dict[str, bytes]
    details: dict


# ponytail: only the two finished WebPs and identification survive a request.
_recent = OrderedDict()
_lock = Lock()


def render_variants(image, *, catalog=False):
    variants = {}
    for name, size in (("display", 1600), ("thumb", 480)):
        variant = image if catalog and name == "display" else image.copy()
        if variant is not image:
            variant.thumbnail((size, size), Image.Resampling.LANCZOS)
            variant.info.clear()
        output = BytesIO()
        # In lossless mode quality controls encoder effort, not pixel fidelity.
        lossless = name == "display"
        variant.save(output, "WEBP", lossless=lossless, exact=True,
                     quality=5 if catalog and lossless else 88, method=0 if catalog else 4)
        if catalog:
            with Image.open(output, formats=["WEBP"]) as saved:
                saved.load()
                if saved.size != (size, size):
                    raise ValueError("Incomplete catalog image")
        variants[name] = output.getvalue()
    return variants


def decode_dng(data):
    try:
        with rawpy.imread(BytesIO(data)) as raw:
            if raw.sizes.width * raw.sizes.height > MAX_PIXELS:
                raise PhotoError("Use a photo under 60 megapixels.")
            image = Image.fromarray(raw.postprocess(use_camera_wb=True))
            image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
            return image
    except rawpy.LibRawError as error:
        raise PhotoError("This ProRAW photo could not be decoded.") from error


def decode_upload(data, filename):
    if filename.lower().endswith(".dng") and data.startswith((b"II*\0", b"MM\0*")):
        return "image/x-adobe-dng", decode_dng(data)
    try:
        with Image.open(BytesIO(data)) as image:
            mime = ALLOWED.get(image.format)
            if mime is None:
                raise PhotoError("Choose a JPEG, PNG, WebP, HEIC, HEIF, or ProRAW photo.")
            if image.width * image.height > MAX_PIXELS:
                raise PhotoError("Use a photo under 60 megapixels.")
            if image.format == "HEIF":
                # libheif applies container rotation and mirroring, while Pillow's
                # plugin resets the EXIF tag even on files with only EXIF rotation.
                heif = getattr(image, "_heif_file", None)
                transforms = getattr(getattr(heif[image.tell()], "_c_image", None), "transformations", ()) if heif else ()
                orientation = image.info.get("original_orientation")
                if orientation and not any(t[0] in {"irot", "imir"} for t in transforms):
                    image.getexif()[274] = orientation
            if image.format in {"JPEG", "MPO"}:
                image.draft(None, (1600, 1600))
            ImageOps.exif_transpose(image, in_place=True)
            image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
            normalized = image.convert("RGBA" if "A" in image.getbands() or "transparency" in image.info else "RGB")
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError) as error:
        if isinstance(error, PhotoError):
            raise
        raise PhotoError("This photo could not be decoded.") from error
    return mime, normalized


def process_upload(upload, expected=""):
    try:
        started = perf_counter()
        key = expected
        if upload and upload.filename:
            data = upload.file.read(MAX_UPLOAD + 1)
            if len(data) > MAX_UPLOAD:
                raise PhotoError("Use a photo up to 100 MiB.")
            len_upload = len(data)
            key = sha256(data).hexdigest()
            if expected and expected != key:
                raise PhotoError("The selected photo changed. Select it again to refresh the preview.")
        elif not expected:
            raise PhotoError("Select a photo first.")

        if result := _recent.get(key):
            return result
        if expected:
            raise PhotoError("Preview expired. Select the photo again to regenerate it.")

        # A duplicate may have finished while this request waited on generation.
        with _lock:
            if key in _recent:
                return _recent[key]
            acquired = perf_counter()
            mime, image = decode_upload(data, upload.filename)
            with codex.workspace() as folder:
                path = folder / "source.png"
                image.info.clear()
                image.save(path, compress_level=1)
                image.close()
                del data
                generating = perf_counter()
                details = codex.generate_catalog(path)
                generated_at = perf_counter()
                with Image.open(folder / "catalog.png", formats=["PNG"]) as generated:
                    framed = cleanup.frame(generated)
            result = Catalog(key, mime, render_variants(framed, catalog=True), details)
            logging.getLogger("uvicorn.error").info(
                "Catalog bytes=%d wait=%.3fs preparation=%.3fs generation=%.3fs rendering=%.3fs",
                len_upload, acquired - started, generating - acquired, generated_at - generating,
                perf_counter() - generated_at,
            )
            _recent[key] = result
            if len(_recent) > 8:
                _recent.popitem(last=False)
            return result
    except PhotoError:
        raise
    except codex.Retake as error:
        raise PhotoError(str(error)) from error
    except codex.SuggestionError as error:
        raise PhotoError("Could not generate the catalog photo. Check Codex and retry.") from error
    except (RuntimeError, OSError, ValueError) as error:
        raise PhotoError("Could not frame the garment. Try a clearer photo with the whole piece visible.") from error


def stage_variants(media, image, *, source_id=None):
    if isinstance(image, Catalog):
        variants, mime, size = image.variants, image.mime, (1600, 1600)
    else:
        variants, mime, size = render_variants(image), None, image.size
    staged = Path(mkdtemp(dir=media, prefix=".upload-" if mime else ".edit-"))
    try:
        for name, data in variants.items():
            (staged / (name + ".webp")).write_bytes(data)
        photo = Photo(id=new_id(), source_id=source_id, original_type=mime,
                      width=size[0], height=size[1])
        return photo, staged
    except BaseException:
        rmtree(staged)
        raise


def adjust_display(media, source_id, angle, left, top, right, bottom):
    if left + right >= 90 or top + bottom >= 90:
        raise PhotoError("Keep at least 10% of the photo in each direction.")
    path = media / source_id / "display.webp"
    if not path.is_file():
        raise PhotoError("The source photo file is unavailable.")
    with Image.open(path) as source:
        image = source.convert("RGBA").rotate(-angle, resample=Image.Resampling.BICUBIC, expand=True)
    return image.crop((
        round(image.width * left / 100),
        round(image.height * top / 100),
        round(image.width * (100 - right) / 100),
        round(image.height * (100 - bottom) / 100),
    ))
