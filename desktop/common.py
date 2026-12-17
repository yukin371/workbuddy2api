from __future__ import annotations

import json
import os
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
METADATA = json.loads((ROOT / "desktop/version.json").read_text(encoding="utf-8"))
VERSION = METADATA["version"]
REPOSITORY = METADATA["repository"]
RELEASES_URL = f"https://github.com/{REPOSITORY}/releases"


def data_dir() -> Path:
    path = Path(os.environ.get("WORKBUDDY_DESKTOP_DATA") or
                str(Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "WorkBuddy2API"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def atomic_json(path: Path, value: dict) -> None:
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def local_console_url(url: str, port: int) -> bool:
    """Desktop window is on its own local console page (any tab or query)."""
    current = urllib.parse.urlsplit(url or "")
    return (current.scheme == "http" and current.netloc == f"127.0.0.1:{port}"
            and current.path.rstrip("/") == "/admin"
            and urllib.parse.parse_qs(current.query).get("desktop") == ["1"])


def fill_defaults(path: Path, config: dict, **defaults) -> None:
    missing = {key: value for key, value in defaults.items() if key not in config}
    if missing:
        config.update(missing)
        atomic_json(path, config)
