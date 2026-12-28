"""Check signed-in Codex with a synthetic outfit and photo. Uses plan limits."""

import argparse
from pathlib import Path
import sys
import subprocess
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from closet.codex import run_codex, schema, subscription_env, suggest_photo


def check_outfit(executable, root):
    candidates = {"shirt": ["s1", "s2"], "pants": ["p1"], "shoes": ["f1"], "watch": ["w1"]}
    output_schema = schema({
        **{slot: {"type": "string", "enum": ids} for slot, ids in candidates.items() if slot != "watch"},
        "watch": {"type": ["string", "null"], "enum": ["w1", None]},
        "why": {"type": "string"},
    })
    result = run_codex(
        executable, root, output_schema,
        "Choose an outfit for a casual office from these synthetic, clean items. "
        "The shoes are pinned. s1: navy oxford shirt. s2: white tee. p1: sand chinos. "
        "f1: white low-top sneakers. w1: black field watch. Return only the specified schema.",
    )
    if set(result) != set(output_schema["properties"]) or not all(
        result[slot] in (allowed + ([None] if slot == "watch" else []))
        for slot, allowed in candidates.items()
    ) or not isinstance(result["why"], str) or not result["why"].strip():
        raise ValueError("Recommendation included a missing or invalid selection.")
    print("Outfit recommendation returned valid IDs.")


def check_photo(executable, root):
    # Create a deliberately tilted, blank garment silhouette. No closet data is used.
    image = Image.new("RGB", (720, 720), "#e9e6e0")
    shirt = [(245, 194), (311, 166), (330, 194), (390, 194), (409, 166),
             (475, 194), (551, 295), (477, 346), (455, 314), (455, 537),
             (265, 537), (265, 314), (243, 346), (169, 295)]
    ImageDraw.Draw(image).polygon(shirt, fill="#294456")
    path = root / "tilted-test.png"
    image.rotate(-14, resample=Image.Resampling.BICUBIC, fillcolor="#e9e6e0").save(path)
    fields = ("angle", "left", "top", "right", "bottom")
    result = suggest_photo(executable, root, path)
    angle = result["angle"]
    crop = [result[side] for side in fields[1:]]
    if not (-20 <= angle <= -8 and all(0 <= value <= 50 for value in crop)):
        raise ValueError(f"Photo transform did not pass the synthetic sanity check: {result}")
    adjusted = Image.open(path).rotate(
        -angle, expand=True, resample=Image.Resampling.BICUBIC, fillcolor="#e9e6e0"
    )
    left, top, right, bottom = crop
    box = (
        round(adjusted.width * left / 100), round(adjusted.height * top / 100),
        round(adjusted.width * (100 - right) / 100),
        round(adjusted.height * (100 - bottom) / 100),
    )
    foreground = Image.eval(adjusted.getchannel("R"), lambda value: 255 if value < 100 else 0).getbbox()
    if foreground is None or not (
        box[0] <= foreground[0] and box[1] <= foreground[1] and
        box[2] >= foreground[2] and box[3] >= foreground[3]
    ):
        raise ValueError(f"Photo crop clipped the synthetic garment: {result}")
    print(f"Image analysis found a usable correction ({angle:g}° clockwise).")


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--codex", default="codex", help="Path to the signed-in Codex CLI.")
    executable = args.parse_args().codex
    status = subprocess.run(
        [executable, "login", "status"], check=True, timeout=20,
        text=True, capture_output=True, env=subscription_env(),
    )
    if "chatgpt" not in (status.stdout + status.stderr).casefold():
        raise SystemExit("Sign in to Codex with your ChatGPT account before running this pilot.")
    with TemporaryDirectory(prefix="closet-subscription-pilot-") as directory:
        root = Path(directory)
        check_outfit(executable, root)
        check_photo(executable, root)


if __name__ == "__main__":
    main()
