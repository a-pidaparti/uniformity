"""Run the signed-in Windows CLI for the two local wardrobe containers."""

import json
import os
from pathlib import Path
import sys
import time
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from closet.codex import run_codex


def process(job):
    request = job / "ready.json"
    try:
        request.rename(job / "running.json")
    except FileNotFoundError:
        return
    try:
        data = json.loads((job / "running.json").read_text(encoding="utf-8"))
        clients = (Path(os.environ["LOCALAPPDATA"]) / "OpenAI" / "Codex" / "bin").glob("*/codex.exe")
        executable = max(clients, key=lambda path: path.stat().st_mtime)
        with TemporaryDirectory(prefix="closet-codex-") as folder:
            root = Path(folder)
            image = None
            if (job / "image.png").is_file():
                image = root / "image.png"
                image.write_bytes((job / "image.png").read_bytes())
            result = run_codex(str(executable), root, data["schema"], data["prompt"], image,
                               catalog=data.get("catalog", False))
            if data.get("catalog") and not result.get("problem"):
                (job / "catalog.png").write_bytes((root / "catalog.png").read_bytes())
        (job / "output.tmp").write_text(json.dumps(result), encoding="utf-8")
        (job / "output.tmp").rename(job / "output.json")
    except Exception:
        if job.is_dir():
            (job / "failed").touch()


if __name__ == "__main__":
    queue = ROOT / ".venv" / "queue"
    queue.mkdir(exist_ok=True)
    while True:
        for ready in queue.glob("*/ready.json"):
            process(ready.parent)
        time.sleep(0.25)
