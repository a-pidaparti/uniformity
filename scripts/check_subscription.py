"""Check signed-in Codex with a synthetic outfit and photo. Uses plan limits."""

import argparse
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw


def subscription_env():
    return {
        key: value for key, value in os.environ.items()
        if key not in {"OPENAI_API_KEY", "CODEX_API_KEY"}
    }


def run_codex(executable, root, schema, prompt, image=None):
    schema_file = root / "schema.json"
    schema_file.write_text(json.dumps(schema))
    output = root / "result.json"
    output.unlink(missing_ok=True)
    args = [
        executable, "exec", "--ephemeral", "--sandbox", "read-only",
        "--config", 'forced_login_method="chatgpt"',
        "--skip-git-repo-check", "--output-schema", str(schema_file),
        "--output-last-message", str(output),
    ]
    if image:
        args.extend(["--image", str(image)])
    args.append(prompt)
    result = subprocess.run(
        args, cwd=root, capture_output=True, text=True, timeout=180, env=subscription_env()
    )
    if result.returncode != 0 or not output.is_file():
        raise RuntimeError(result.stderr.strip()[-1500:] or "Codex did not produce a result.")
    return json.loads(output.read_text())


def schema(properties):
    return {
        "type": "object", "properties": properties,
        "required": list(properties), "additionalProperties": False,
    }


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
    result = run_codex(
        executable, root, schema({field: {"type": "number"} for field in fields}),
        "Inspect this synthetic garment silhouette. Return the clockwise rotation in degrees that makes "
        "the shirt upright (negative for counterclockwise). Then return left, top, right and bottom crop "
        "insets as percentages of the canvas after rotation with expansion. Leave a margin around the "
        "whole shirt. Use the requested structured response. Do not edit the image yourself.",
        path,
    )
    if set(result) != set(fields) or not all(type(value) in (float, int) for value in result.values()):
        raise ValueError("Photo result did not return a complete numeric transform.")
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
