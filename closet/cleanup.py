"""Generate a catalog photo and standardize its framing and background."""
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen

import numpy as np
from PIL import Image, ImageOps

MODEL = Path(__file__).resolve().parents[1] / ".venv" / "u2netp.onnx"
URL = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2netp.onnx"
CHECKSUM = "309c8469258dda742793dce0ebea8e6dd393174f89934733ecc8b14c76f4ddd8"


@lru_cache(maxsize=1)
def session():
    import onnxruntime as ort

    if not MODEL.exists():
        with urlopen(URL, timeout=30) as response:
            weights = response.read(10 * 1024 * 1024)
        if sha256(weights).hexdigest() != CHECKSUM:
            raise RuntimeError("Unexpected segmentation weights")
        MODEL.parent.mkdir(exist_ok=True)
        MODEL.write_bytes(weights)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    # Release the segmentation buffers between sporadic uploads.
    options.enable_cpu_mem_arena = False
    return ort.InferenceSession(str(MODEL), options, providers=["CPUExecutionProvider"])


def mask_for(image):
    if "A" in image.getbands():
        alpha = image.getchannel("A")
        if alpha.getextrema()[0] == 0:
            return alpha
    try:
        model = session()
    except Exception as error:
        raise RuntimeError("Cannot load garment model") from error
    pixels = np.asarray(image.resize((320, 320)).convert("RGB"), dtype=np.float32) / 255
    pixels = (pixels - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]
    inputs = pixels.transpose(2, 0, 1)[None].astype(np.float32)
    try:
        prediction = model.run(None, {model.get_inputs()[0].name: inputs})[0][0, 0]
    except Exception as error:
        raise RuntimeError("Cannot segment garment") from error
    if prediction.max() < 0.35 or np.ptp(prediction) < 0.2:
        raise ValueError("No foreground")
    alpha = Image.fromarray(prediction).resize(image.size, Image.Resampling.BICUBIC)
    return alpha.point(lambda x: (x - 0.15) * 364).convert("L")


def frame(image):
    # The generator can vary the background by a few shades. Normalize it
    # outside the garment, keeping the generated print and texture intact.
    alpha = mask_for(image)
    bounds = alpha.getbbox()
    if not bounds or min(image.size) < 256:
        raise ValueError("Missing catalog subject")
    garment = image.crop(bounds).convert("RGB")
    garment.putalpha(alpha.crop(bounds))
    garment = ImageOps.contain(garment, (1280, 1280), Image.Resampling.LANCZOS)
    result = Image.new("RGB", (1600, 1600), "#f2f2f2")
    result.paste(garment, ((1600 - garment.width) // 2, (1600 - garment.height) // 2), garment)
    return result


if __name__ == "__main__":
    session()
