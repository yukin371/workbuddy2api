"""Fixed-name Windows entry that launches the installed versioned release."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

_RELEASE_PREFIX = "WorkBuddy2API-"
_RELEASE_SUFFIX = "-windows-x64.exe"


def find_release(root: Path, preferred: str = "") -> Path:
    folder = root / "_releases"
    if not folder.is_dir():
        return Path()
    if preferred:
        wanted = root / preferred
        if wanted.is_file():
            return wanted
    candidates = []
    for item in folder.iterdir():
        if not item.is_file():
            continue
        if not (item.name.lower().startswith(_RELEASE_PREFIX.lower()) and
                item.name.lower().endswith(_RELEASE_SUFFIX)):
            continue
        try:
            candidates.append((item.stat().st_mtime_ns, item))
        except OSError:
            continue
    candidates.sort(reverse=True)
    current = str(Path(sys.executable).resolve()).lower()
    for _, candidate in candidates:
        if str(candidate.resolve()).lower() == current:
            continue
        return candidate
    return Path()


def main() -> int:
    root = Path(sys.executable).resolve().parent
    preferred = ""
    argv = sys.argv[1:]
    for index, arg in enumerate(argv):
        if arg == "--update-release" and index + 1 < len(argv):
            preferred = argv[index + 1]
            del argv[index:index + 2]
            break
    release = find_release(root, preferred)
    if not release.is_file():
        return 1
    env = dict(os.environ)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    try:
        return subprocess.call([str(release), *argv], cwd=str(root), env=env)
    except OSError:
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
