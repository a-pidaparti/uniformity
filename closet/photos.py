from io import BytesIO
from pathlib import Path
from shutil import rmtree
from tempfile import mkdtemp

import cv2
import rawpy
from PIL import Image, ImageOps, UnidentifiedImageError
from pillow_heif import register_heif_opener

from closet import codex
from closet.cleanup import cached, clean, Retake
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


def render_variants(image, staged, *, catalog=False):
    for name, size in (("display", 1600), ("thumb", 480)):
        variant = image if catalog and name == "display" else image.copy()
        if variant is not image:
            variant.thumbnail((size, size), Image.Resampling.LANCZOS)
            variant.info.clear()
        path = staged / (name + ".webp")
        variant.save(path, lossless=name == "display", exact=True, quality=88, method=0 if catalog else 4)
        if catalog:
            with Image.open(path, formats=["WEBP"]) as saved:
                saved.load()
                if saved.size != (size, size):
                    raise ValueError("Incomplete catalog image")


def decode_dng(data):
    try:
        with rawpy.imread(BytesIO(data)) as raw:
            if raw.sizes.width * raw.sizes.height > MAX_PIXELS:
                raise PhotoError("Use a photo under 60 megapixels.")
            return Image.fromarray(raw.postprocess(use_camera_wb=True))
    except rawpy.LibRawError as error:
        raise PhotoError("This ProRAW photo could not be decoded.") from error


def decode_upload(upload):
    data = upload.file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise PhotoError("Use a photo up to 100 MiB.")
    if (upload.filename or "").lower().endswith(".dng") and data.startswith((b"II*\0", b"MM\0*")):
        return data, "image/x-adobe-dng", decode_dng(data)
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
            normalized = ImageOps.exif_transpose(image)
            normalized = normalized.convert("RGBA" if "A" in normalized.getbands() or "transparency" in normalized.info else "RGB")
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError) as error:
        if isinstance(error, PhotoError):
            raise
        raise PhotoError("This photo could not be decoded.") from error
    return data, mime, normalized


def process_upload(upload, expected=""):
    try:
        if not upload or not upload.filename:
            if not expected:
                raise PhotoError("Select a photo first.")
            return None, *cached(expected)
        data, mime, image = decode_upload(upload)
        return data, mime, clean(data, image, mime, expected)
    except PhotoError:
        raise
    except Retake as error:
        raise PhotoError(str(error)) from error
    except codex.SuggestionError as error:
        raise PhotoError("Could not generate the catalog photo. Check Codex and retry.") from error
    except (RuntimeError, OSError, ValueError, cv2.error) as error:
        raise PhotoError("Could not frame the garment. Try a clearer photo with the whole piece visible.") from error


def prepare_upload(media: Path, upload, expected=""):
    _, mime, image = process_upload(upload, expected)
    return stage_variants(media, image, original_type=mime)


def stage_variants(media, image, *, original_type=None, source_id=None):
    prefix = ".upload-" if original_type else ".edit-"
    staged = Path(mkdtemp(dir=media, prefix=prefix))
    try:
        render_variants(image, staged, catalog=bool(original_type))
        photo = Photo(id=new_id(), source_id=source_id, original_type=original_type,
                      width=image.width, height=image.height)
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
