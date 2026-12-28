"""Pre-stage rollback snapshots before the client exits.

Windows refuses to read a running EXE, and some loaded DLLs are locked too, so
a snapshot copied after the old process stops would still sit in the outage
window.  This module prepares the copy while the old version serves; locked
files are logged and skipped, and the hand-off script notices a missing copy
and performs a best-effort direct backup during the swap.  No shell commands
are spawned here and no account data leaves the install directory.
"""
from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path

logger = logging.getLogger("desktop.snapshot")

COPY_RETRIES = 3


def _copy_bytes(src: Path, dst: Path) -> bool:
    for _ in range(COPY_RETRIES):
        try:
            shutil.copy2(src, dst)
            return True
        except (PermissionError, FileNotFoundError, OSError) as exc:
            logger.debug("snapshot copy skipped %s: %s", src, exc)
    return False


def stage_snapshot(exe: Path, install: Path, target: Path) -> dict:
    """Copy a running install to *target* with locked files logged, never raised."""
    exe, install, target = Path(exe), Path(install), Path(target)
    staged = {"copied": 0, "skipped": [], "ok": False}
    try:
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
        target.mkdir(parents=True, exist_ok=True)
        internal = install / "_internal"
        if internal.is_dir():
            root = target / "_internal"
            root.mkdir(parents=True, exist_ok=True)
            for src in internal.rglob("*"):
                if not src.is_file():
                    continue
                dst = root / src.relative_to(internal)
                dst.parent.mkdir(parents=True, exist_ok=True)
                if _copy_bytes(src, dst):
                    staged["copied"] += 1
                else:
                    staged["skipped"].append(str(src))
        # A running fixed-name entry EXE cannot be read on Windows.  A
        # versioned release EXE is copied when available; a legacy flat
        # install still copies its own EXE as before.
        copy_exe = exe
        release = install / "_releases"
        if release.is_dir():
            candidates = sorted(release.glob("WorkBuddy2API-*-windows-x64.exe"), key=lambda p: p.stat().st_mtime, reverse=True)
            if candidates:
                copy_exe = candidates[0]
        if copy_exe.is_file():
            if _copy_bytes(copy_exe, target / copy_exe.name):
                staged["copied"] += 1
            else:
                staged["skipped"].append(str(copy_exe))
        sha = copy_exe.with_name(copy_exe.name + ".sha256")
        if sha.is_file():
            _copy_bytes(sha, target / sha.name)
        staged["ok"] = staged["copied"] > 0
    except OSError as exc:
        staged["error"] = str(exc)
        logger.debug("snapshot stage failed: %s", exc)
    return staged
