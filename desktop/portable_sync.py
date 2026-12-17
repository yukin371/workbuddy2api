"""Opt-in switch and runtime lifecycle for the portable data mirror.

The switch lives in ``config.json`` as ``portable_sync`` (default off). A
fresh installation may adopt an opted-in mirror copied from another PC only
when ``data/data-info.json`` explicitly records ``portable_sync: true``.
"""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path

from desktop.common import atomic_json
from desktop.datasync import DB, INFO, PortableMirror, portable_dir

logger = logging.getLogger("desktop.datasync")


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def portable_opted_in(portable: Path | None = None) -> bool:
    """True when a portable copy explicitly opted in and actually holds data."""
    directory = portable if portable is not None else portable_dir()
    if directory is None:
        return False
    return bool(_read_json(directory / INFO).get("portable_sync")) and (directory / DB).is_file()


def portable_sync_wanted(base: Path) -> bool:
    """Local config wins once it exists; only a fresh install reads the marker."""
    config_file = base / "config.json"
    if config_file.is_file():
        return bool(_read_json(config_file).get("portable_sync"))
    return portable_opted_in()


def open_portable_mirror(base: Path) -> PortableMirror | None:
    """Prepare and start the mirror during startup when the switch is on."""
    if not portable_sync_wanted(base):
        return None
    mirror = PortableMirror(base)
    mirror.prepare()
    if mirror.active:
        mirror.start()
        return mirror
    # The EXE folder is read-only: persist the disabled state instead of
    # showing an enabled switch that silently never backs anything up.
    if portable_dir() is not None:
        config_file = base / "config.json"
        config = _read_json(config_file)
        if config.get("portable_sync"):
            config["portable_sync"] = False
            atomic_json(config_file, config)
            logger.warning("便携数据目录不可写，已关闭便携数据备份开关")
    return None


class PortableSyncMixin:
    """Runtime toggle mixed into DesktopAPI; the mirror starts only on opt-in."""

    def _init_portable(self, mirror: PortableMirror | None = None) -> None:
        self.mirror = mirror
        self._mirror_lock = threading.Lock()
        active = bool(mirror and mirror.active)
        if self.portable_sync_available() and bool(self.config.get("portable_sync", False)) != active:
            self.config["portable_sync"] = active
            atomic_json(self.base / "config.json", self.config)

    def portable_sync_enabled(self) -> bool:
        return bool(self.config.get("portable_sync", False))

    def portable_sync_available(self) -> bool:
        return portable_dir() is not None

    def portable_update_fields(self) -> dict:
        return {"portable_sync": self.portable_sync_enabled(),
                "portable_sync_available": self.portable_sync_available()}

    def set_portable_sync(self, enabled):
        enabled = bool(enabled)
        with self._mirror_lock:
            if enabled:
                if self.mirror and self.mirror.active:
                    return {"ok": True, "portable_sync": True}
                if not self.portable_sync_available():
                    return {"ok": False, "error": "仅打包后的 Windows 桌面版支持便携数据备份"}
                mirror = PortableMirror(self.base)
                if not mirror.ensure_ready():
                    return {"ok": False, "error": "便携数据目录不可写，请把程序放到有写入权限的文件夹"}
                self.config["portable_sync"] = True
                atomic_json(self.base / "config.json", self.config)
                self.mirror = mirror
                mirror.start()
                return {"ok": True, "portable_sync": True}
            mirror, self.mirror = self.mirror, None
            self.config["portable_sync"] = False
            atomic_json(self.base / "config.json", self.config)
            if mirror:
                # Turning the switch off stops writes immediately; no final
                # flush, because the user asked to stop copying credentials.
                mirror.stop(flush=False)
                mirror.mark_disabled()
            return {"ok": True, "portable_sync": False}

    def stop_portable_sync(self) -> None:
        with self._mirror_lock:
            mirror, self.mirror = self.mirror, None
            if mirror:
                mirror.stop()
