from io import BytesIO
from pathlib import Path
from shutil import rmtree
from tempfile import mkdtemp

from PIL import Image, ImageOps, UnidentifiedImageError
from pillow_heif import register_heif_opener

from closet.models import Photo
from closet.storage import new_id

register_heif_opener()
MAX_UPLOAD = 25 * 1024 * 1024
MAX_PIXELS = 60_000_000
ALLOWED = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp", "HEIF": "image/heif"}


class PhotoError(ValueError):
    pass


def render_variants(image, staged):
    for name, size in (("display", 1600), ("thumb", 480)):
        variant = image.copy()
        variant.thumbnail((size, size), Image.Resampling.LANCZOS)
        variant.info.clear()
        variant.save(staged / (name + ".webp"), quality=88, method=4)


def decode_upload(upload):
    data = upload.file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise PhotoError("Use a photo smaller than 25 MiB.")
    try:
        with Image.open(BytesIO(data)) as image:
            mime = ALLOWED.get(image.format)
            if mime is None:
                raise PhotoError("Choose a JPEG, PNG, WebP, or HEIC photo.")
            if image.width * image.height > MAX_PIXELS:
                raise PhotoError("Use a photo under 60 megapixels.")
            normalized = ImageOps.exif_transpose(image)
            normalized = normalized.convert("RGBA" if "A" in normalized.getbands() or "transparency" in normalized.info else "RGB")
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError) as error:
        if isinstance(error, PhotoError):
            raise
        raise PhotoError("This photo could not be decoded.") from error
    return data, mime, normalized


def prepare_upload(media: Path, upload):
    photo_id = new_id()
    staged = Path(mkdtemp(dir=media, prefix=".upload-"))
    try:
        data, mime, normalized = decode_upload(upload)
        (staged / "original").write_bytes(data)
        render_variants(normalized, staged)
        return Photo(id=photo_id, original_type=mime, width=normalized.width, height=normalized.height), staged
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


def prepare_adjustment(media, image, source_id):
    staged = Path(mkdtemp(dir=media, prefix=".edit-"))
    try:
        render_variants(image, staged)
        return Photo(id=new_id(), source_id=source_id, width=image.width, height=image.height), staged
    except BaseException:
        rmtree(staged)
        raise
