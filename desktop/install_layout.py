"""Stable Windows install layout used by installers, updates and rollback.

The user launches a fixed-name entry EXE so Windows Firewall (which keys rules
by executable path) keeps asking once per install, while version payloads are
swapped behind it.  A legacy flat layout (versioned EXE next to _internal) can
be read while migrating; keeping its filenames for reading makes an interrupted
upgrade recoverable.
"""
from __future__ import annotations

import re
from pathlib import Path

ENTRY_NAME = "WorkBuddy2API.exe"
RELEASES_DIR_NAME = "_releases"
_VERSION_RE = re.compile(r"^WorkBuddy2API-([0-9A-Za-z.\-]+)-windows-x64$")


def is_versioned_exe(name: str) -> bool:
    return bool(_VERSION_RE.match(Path(str(name or "")).stem)) and Path(str(name)).suffix.lower() == ".exe"


def install_root(executable: Path) -> Path:
    """Return the directory owning _internal and stable entry for an EXE."""
    exe = Path(executable).resolve()
    parent = exe.parent
    if parent.name == RELEASES_DIR_NAME and exe.name.lower() == ENTRY_NAME.lower():
        return parent.parent
    if _VERSION_RE.match(parent.name) or parent.name == RELEASES_DIR_NAME:
        return parent.parent
    return parent


def entry_path(root: Path) -> Path:
    return Path(root) / ENTRY_NAME


def is_entry(executable: Path) -> bool:
    exe = Path(executable)
    return exe.name.lower() == ENTRY_NAME.lower() and exe.parent.name != RELEASES_DIR_NAME


def release_dir(root: Path) -> Path:
    return Path(root) / RELEASES_DIR_NAME


def release_target(root: Path, source_name: str) -> Path:
    """Where an incoming release EXE lives inside the stable layout."""
    name = Path(str(source_name or "")).name
    if not is_versioned_exe(name):
        raise ValueError("更新包 EXE 命名无效")
    return release_dir(root) / name


def stable_root(executable: Path) -> Path:
    """Directory holding the fixed entry and shared _internal for an EXE."""
    exe = Path(executable).resolve()
    if exe.parent.name == RELEASES_DIR_NAME:
        return exe.parent.parent
    return exe.parent


def legacy_target(root: Path, source_name: str) -> Path:
    return Path(root) / Path(str(source_name or "")).name
