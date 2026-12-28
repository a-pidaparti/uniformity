"""Run the desktop host under the signed-in Windows account."""

import os
from pathlib import Path
import sys

import uvicorn


if __name__ == "__main__":
    test_wardrobe = sys.argv[1:] == ["--test-wardrobe"]
    port = 8081 if test_wardrobe else 8080
    data_dir = "test-wardrobe" if test_wardrobe else "data"
    root = Path(__file__).resolve().parents[1]
    os.chdir(root)
    sys.path.insert(0, str(root))
    with (root / ".venv" / ("test-host.log" if test_wardrobe else "host.log")).open("a", encoding="utf-8") as log:
        sys.stdout = sys.stderr = log
        os.environ["CLOSET_DATA_DIR"] = str(root / data_dir)
        os.environ["CLOSET_PUBLIC_ORIGIN"] = f"http://homebase.taild38770.ts.net:{port}"
        os.environ["CLOSET_TAILSCALE_USER"] = "a-pidaparti@github"
        binaries = Path(os.environ["LOCALAPPDATA"]) / "OpenAI" / "Codex" / "bin"
        clients = list(binaries.glob("*/codex.exe"))
        if clients:
            os.environ["CLOSET_CODEX"] = str(max(clients, key=lambda path: path.stat().st_mtime))
        uvicorn.run("closet.app:create_app", factory=True, host="127.0.0.1", port=port)
