"""Resolve the local WorkBuddy desktop auth storage directory.

WorkBuddy 5.13+ copies the legacy ``%LOCALAPPDATA%\\CodeBuddyExtension\\Data\\
Public\\auth\\workbuddy-desktop.info`` file into ``~/.workbuddy/auth`` once and
then keeps reading/writing only the new location.  ``WORKBUDDY_CONFIG_DIR``
overrides ``~/.workbuddy`` inside the client, so honour it here as well.

This module is pure stdlib so both the admin backend and standalone
``converter.py`` can share the same detection rules.
"""
from __future__ import annotations

import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

AUTH_FILE_NAME = "workbuddy-desktop.info"
#: 注入前保留的历史登录态备份数量（含本次），避免频繁切号无限堆积。
BACKUP_KEEP = 5


def _home(env: dict) -> Path:
    raw = env.get("USERPROFILE") or env.get("HOME")
    return Path(raw) if raw else Path.home()


def _expand(path: str) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(path.strip())))


def client_config_dir(env: dict | None = None) -> Path:
    """Client shared data directory (runtime-context2: WORKBUDDY_CONFIG_DIR)."""
    env = os.environ if env is None else env
    raw = (env.get("WORKBUDDY_CONFIG_DIR") or "").strip()
    return _expand(raw) if raw else _home(env) / ".workbuddy"


def current_auth_dir(env: dict | None = None) -> Path:
    """Post-5.13 auth directory: <config dir>/auth."""
    return client_config_dir(env) / "auth"


def legacy_auth_dir(env: dict | None = None, platform_name: str | None = None,
                    home: str | Path | None = None) -> Path:
    """Pre-5.13 auth directory: CodeBuddyExtension/Data/Public/auth."""
    env = os.environ if env is None else env
    home_path = Path(home) if home is not None else _home(env)
    plat = platform_name or sys.platform
    if plat == "darwin":
        return (home_path / "Library" / "Application Support"
                / "CodeBuddyExtension" / "Data" / "Public" / "auth")
    if plat == "win32":
        local = env.get("LOCALAPPDATA") or str(home_path / "AppData" / "Local")
        return Path(local) / "CodeBuddyExtension" / "Data" / "Public" / "auth"
    xdg = env.get("XDG_DATA_HOME") or str(home_path / ".local" / "share")
    return Path(xdg) / "CodeBuddyExtension" / "Data" / "Public" / "auth"


def _auth_state_present(directory: Path) -> bool:
    live = directory / AUTH_FILE_NAME
    return (live.exists()
            or Path(str(live) + ".logged-out").exists()
            or Path(str(live) + ".migrated").exists())


def resolve_client_auth_dir(explicit: str | None = None, *,
                            env: dict | None = None,
                            platform_name: str | None = None,
                            home: str | Path | None = None) -> str:
    """Pick the directory the installed client actually uses.

    Explicit overrides always win.  Otherwise prefer the post-5.13 directory
    when it has any auth state (live file, migrated marker, logged-out marker);
    fall back to a populated legacy directory for old clients, then to the new
    directory as the forward default.
    """
    if explicit and str(explicit).strip():
        return str(_expand(str(explicit)))
    env = os.environ if env is None else env
    new = current_auth_dir(env)
    old = legacy_auth_dir(env, platform_name=platform_name, home=home)
    if _auth_state_present(new):
        return str(new)
    if old.is_dir() and any(old.glob("*.info")):
        return str(old)
    if new.is_dir():
        return str(new)
    if old.is_dir():
        return str(old)
    return str(new)


def candidate_auth_dirs(*, env: dict | None = None,
                        platform_name: str | None = None,
                        home: str | Path | None = None) -> list[Path]:
    """Ordered candidate directories: new client layout first, legacy second."""
    env = os.environ if env is None else env
    dirs = [current_auth_dir(env),
            legacy_auth_dir(env, platform_name=platform_name, home=home)]
    out: list[Path] = []
    for directory in dirs:
        if directory not in out:
            out.append(directory)
    return out


def mark_client_auth_active(target: str) -> None:
    """Clear the client's logged-out marker after injecting a live session."""
    try:
        os.remove(target + ".logged-out")
    except OSError:
        pass


def prune_client_auth_backups(target: str, keep: int = BACKUP_KEEP) -> None:
    """Keep only the newest ``keep`` ``<target>.bak-*`` files."""
    directory = os.path.dirname(target) or "."
    prefix = os.path.basename(target) + ".bak-"
    try:
        names = [entry.name for entry in os.scandir(directory)
                 if entry.is_file() and entry.name.startswith(prefix)]
    except OSError:
        return
    # Names embed UTC/local timestamp; sort by mtime first, name as tiebreaker.
    def sort_key(name: str):
        try:
            mtime = os.path.getmtime(os.path.join(directory, name))
        except OSError:
            mtime = 0.0
        return (mtime, name)

    for name in sorted(names, key=sort_key, reverse=True)[max(0, keep):]:
        try:
            os.remove(os.path.join(directory, name))
        except OSError:
            pass


def backup_client_auth(target: str, new_content: str,
                       keep: int = BACKUP_KEEP) -> str | None:
    """Back up the existing auth file when it differs, then prune old copies.

    Returns the backup path, or ``None`` when the file is absent/unchanged.
    """
    try:
        with open(target, "rb") as source:
            current = source.read()
    except OSError:
        prune_client_auth_backups(target, keep)
        return None
    backup = None
    if current != new_content.encode("utf-8"):
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = f"{target}.bak-{stamp}"
        suffix = 1
        while os.path.exists(backup):
            backup = f"{target}.bak-{stamp}-{suffix}"
            suffix += 1
        try:
            shutil.copy2(target, backup)
        except OSError:
            backup = None
    prune_client_auth_backups(target, keep)
    return backup
