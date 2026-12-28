"""Generate a catalog photo and standardize its framing and background."""
from collections import OrderedDict
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from threading import Lock
from urllib.request import urlopen

import cv2
import numpy as np
import onnxruntime as ort
from PIL import Image, ImageOps

from closet import codex

MODEL = Path(__file__).resolve().parents[1] / ".venv" / "u2netp.onnx"
URL = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2netp.onnx"
CHECKSUM = "309c8469258dda742793dce0ebea8e6dd393174f89934733ecc8b14c76f4ddd8"


@lru_cache(maxsize=1)
def session():
    if not MODEL.exists():
        with urlopen(URL, timeout=30) as response:
            weights = response.read(10 * 1024 * 1024)
        if sha256(weights).hexdigest() != CHECKSUM:
            raise RuntimeError("Unexpected segmentation weights")
        MODEL.parent.mkdir(exist_ok=True)
        MODEL.write_bytes(weights)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    return ort.InferenceSession(str(MODEL), options, providers=["CPUExecutionProvider"])


def mask_for(image):
    if "A" in image.getbands() and image.getchannel("A").getextrema()[0] < 255:
        return np.asarray(image.getchannel("A"))
    try:
        model = session()
    except Exception as error:
        raise RuntimeError("Cannot load garment model") from error
    pixels = np.asarray(image.resize((320, 320)), dtype=np.float32) / 255
    pixels = (pixels - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]
    inputs = pixels.transpose(2, 0, 1)[None].astype(np.float32)
    try:
        prediction = model.run(None, {model.get_inputs()[0].name: inputs})[0][0, 0]
    except Exception as error:
        raise RuntimeError("Cannot segment garment") from error
    if prediction.max() < 0.35 or np.ptp(prediction) < 0.2:
        raise ValueError("No foreground")
    alpha = cv2.resize(prediction, image.size, interpolation=cv2.INTER_CUBIC)
    return np.clip((alpha - 0.15) * 364, 0, 255).astype(np.uint8)


def frame(image):
    # The generator can vary the background by a few shades. Normalize it
    # outside the garment, keeping the generated print and texture intact.
    image = image.convert("RGB")
    alpha = Image.fromarray(mask_for(image))
    bounds = alpha.getbbox()
    if not bounds or min(image.size) < 256:
        raise ValueError("Missing catalog subject")
    garment = image.crop(bounds)
    garment.putalpha(alpha.crop(bounds))
    garment = ImageOps.contain(garment, (1280, 1280), Image.Resampling.LANCZOS)
    result = Image.new("RGB", (1600, 1600), "#f2f2f2")
    result.paste(garment, ((1600 - garment.width) // 2, (1600 - garment.height) // 2), garment)
    return result


class Retake(Exception):
    pass


# ponytail: keep only finished images in memory. A single worker handles
# preview, optional analysis and save without paying for three generations.
_recent = OrderedDict()
_lock = Lock()


def cached(key):
    # ponytail: only the generated image and source MIME type survive preview.
    entry = _recent.get(key)
    if entry is None:
        raise Retake("Preview expired. Select the photo again to regenerate it.")
    return entry


def clean(data, image, mime, expected=""):
    key = sha256(data).hexdigest()
    with _lock:
        if expected and expected != key:
            raise Retake("The selected photo changed. Select it again to refresh the preview.")
        if key in _recent or expected:
            return cached(key)[1]
        with codex.workspace() as folder:
            image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
            image.info.clear()
            path = folder / "source.png"
            image.save(path, compress_level=1)
            if problem := codex.generate_catalog(path):
                raise Retake(problem)
            with Image.open(folder / "catalog.png", formats=["PNG"]) as generated:
                output = frame(generated)
        _recent[key] = (mime, output)
        if len(_recent) > 8:
            _recent.popitem(last=False)
        return output


if __name__ == "__main__":
    session()
