"""Portable data mirror for the Windows desktop build.

%LOCALAPPDATA%\\WorkBuddy2API stays the live data directory. A consistent
SQLite snapshot plus config.json is mirrored into <EXE folder>\\data so the
application folder can be copied to another PC and inherit accounts/settings.
If the folder is not writable (e.g. Program Files), mirroring degrades to the
local directory without blocking startup.
"""
from __future__ import annotations

import json
import logging
import os
import secrets
import sqlite3
import sys
import threading
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from desktop.common import VERSION, atomic_json

logger = logging.getLogger("desktop.datasync")

DB = "workbuddy.db"
CONFIG = "config.json"
INFO = "data-info.json"
FOLDER = "data"
DEVICE = "device-id"
STAMP_TOLERANCE_NS = 2_000_000_000


def portable_dir(executable: Path | None = None) -> Path | None:
    """Return the mirror folder beside the EXE, or None when not applicable."""
    if os.environ.get("WORKBUDDY_DESKTOP_DATA"):
        return None  # explicit custom data dir (smoke tests, isolated runs)
    if executable is None:
        if not getattr(sys, "frozen", False):
            return None
        executable = Path(sys.executable)
    return Path(executable).resolve().parent / FOLDER


def _stamp(directory: Path) -> int:
    latest = 0
    for name in (DB, DB + "-wal"):
        try:
            latest = max(latest, (directory / name).stat().st_mtime_ns)
        except OSError:
            pass
    return latest


def _write_bytes(path: Path, data: bytes, mtime_ns: int | None = None) -> None:
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temp.write_bytes(data)
        if mtime_ns is not None:
            os.utime(temp, ns=(mtime_ns, mtime_ns))
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


class PortableMirror:
    """Mirrors a live local SQLite directory to a portable copy beside the EXE."""

    def __init__(self, local: Path, portable: Path | None = None):
        self.local = Path(local)
        self.portable = Path(portable) if portable is not None else portable_dir()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._fingerprint = None
        self._warned = ""

    @property
    def active(self) -> bool:
        return self.portable is not None

    def ensure_ready(self) -> bool:
        """Verify the mirror folder is writable before enabling the switch."""
        return bool(self.portable) and self._ensure_writable()

    def prepare(self) -> str:
        """Before backend start: restore from a newer portable copy if needed."""
        if not self.portable or not self._ensure_writable():
            return ""
        mirror_db = self.portable / DB
        local_db = self.local / DB
        if not mirror_db.is_file():
            return ""
        mirror_stamp = _stamp(self.portable)
        # A mirror created on another PC (copied application folder) always wins
        # once, even if its timestamp looks older than stale local data here.
        imported = self._mirror_device() not in ("", self._local_device(create=False))
        if not local_db.is_file() or imported or mirror_stamp > _stamp(self.local) + STAMP_TOLERANCE_NS:
            try:
                self._restore(mirror_db)
                logger.info("已从便携数据目录恢复账号与配置: %s", self.portable)
                return "restored"
            except Exception as exc:
                logger.warning("从便携数据目录恢复失败，继续使用本机数据: %s", exc)
        return ""

    def _local_device(self, create: bool = True) -> str:
        path = self.local / DEVICE
        try:
            value = path.read_text(encoding="utf-8").strip()
        except OSError:
            value = ""
        if value or not create:
            return value
        value = secrets.token_hex(12)
        try:
            path.write_text(value, encoding="utf-8")
        except OSError:
            pass
        return value

    def _mirror_device(self) -> str:
        try:
            return str(json.loads((self.portable / INFO).read_text(encoding="utf-8")).get("device", ""))
        except (OSError, ValueError):
            return ""

    def _ensure_writable(self) -> bool:
        try:
            self.portable.mkdir(parents=True, exist_ok=True)
            probe = self.portable / f".wb-write-{os.getpid()}.tmp"
            probe.write_bytes(b"")
            probe.unlink()
            return True
        except OSError as exc:
            logger.warning("便携数据目录不可写，退回仅本机数据目录 %s: %s", self.portable, exc)
            self.portable = None
            return False

    def _restore(self, mirror_db: Path) -> None:
        local_db = self.local / DB
        if local_db.is_file():
            keep = self.local / (DB + ".before-portable")
            temp = self.local / f".{DB}.backup-{os.getpid()}.tmp"
            try:
                with closing(sqlite3.connect(str(local_db), timeout=10)) as source, \
                     closing(sqlite3.connect(str(temp))) as target:
                    source.backup(target, pages=256, sleep=0.01)
                os.replace(temp, keep)
            except Exception as exc:
                logger.warning("覆盖前备份本机数据库失败，改用文件副本: %s", exc)
                try:
                    keep.write_bytes(local_db.read_bytes())
                except OSError:
                    pass
            finally:
                temp.unlink(missing_ok=True)
        stamp = mirror_db.stat().st_mtime_ns
        data = mirror_db.read_bytes()
        # Stale WAL/SHM from the previous local DB must not replay into the restored file.
        for suffix in ("-wal", "-shm", "-journal"):
            (self.local / (DB + suffix)).unlink(missing_ok=True)
        _write_bytes(local_db, data, stamp)
        mirror_config = self.portable / CONFIG
        if mirror_config.is_file():
            _write_bytes(self.local / CONFIG, mirror_config.read_bytes())
        self._fingerprint = None

    def _local_fingerprint(self):
        parts = []
        for name in (DB, DB + "-wal", CONFIG):
            path = self.local / name
            try:
                stat = path.stat()
                parts.append((name, stat.st_mtime_ns, stat.st_size))
            except OSError:
                parts.append((name, None, None))
        return tuple(parts)

    def sync_now(self, force: bool = False) -> bool:
        if not self.portable or not (self.local / DB).is_file():
            return False
        fingerprint = self._local_fingerprint()
        with self._lock:
            if not force and fingerprint == self._fingerprint and (self.portable / DB).is_file():
                return True
            try:
                self.portable.mkdir(parents=True, exist_ok=True)
                stamp = _stamp(self.local)
                mirror_db = self.portable / DB
                temp = self.portable / f".{DB}.{os.getpid()}.tmp"
                temp.unlink(missing_ok=True)
                try:
                    with closing(sqlite3.connect(str(self.local / DB), timeout=15)) as source, \
                         closing(sqlite3.connect(str(temp))) as target:
                        source.execute("PRAGMA busy_timeout=5000")
                        source.backup(target, pages=256, sleep=0.01)
                        if target.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                            raise sqlite3.DatabaseError("便携备份完整性检查失败")
                        target.execute("PRAGMA journal_mode=DELETE")
                    os.replace(temp, mirror_db)
                    # Carry the data write time, not the sync time, so startup can
                    # tell which side is newer without false restores.
                    os.utime(mirror_db, ns=(stamp, stamp))
                finally:
                    temp.unlink(missing_ok=True)
                config = self.local / CONFIG
                if config.is_file():
                    _write_bytes(self.portable / CONFIG, config.read_bytes(), config.stat().st_mtime_ns)
                atomic_json(self.portable / INFO, {
                    "app_version": VERSION, "device": self._local_device(),
                    "portable_sync": True,
                    "db_bytes": mirror_db.stat().st_size,
                    "synced_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
                self._fingerprint = fingerprint
                self._warned = ""
                return True
            except Exception as exc:
                message = str(exc)
                if message != self._warned:
                    logger.warning("便携数据镜像同步失败，稍后重试: %s", exc)
                    self._warned = message
                return False

    def _run(self, interval: float) -> None:
        # Retry quickly until the first snapshot exists (backend creates the DB
        # asynchronously), then settle into change-driven mirroring.
        delay = 1.0
        while not self._stop.is_set():
            self.sync_now()
            if self._fingerprint is not None:
                delay = interval
            if self._stop.wait(delay):
                break

    def mark_disabled(self) -> None:
        """Record opt-out in the mirror marker so copied folders stay inert."""
        if not self.portable or not (self.portable / INFO).is_file():
            return
        try:
            data = json.loads((self.portable / INFO).read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data["portable_sync"] = False
                atomic_json(self.portable / INFO, data)
        except (OSError, ValueError) as exc:
            logger.warning("更新便携数据开关状态失败: %s", exc)

    def start(self, interval: float = 15.0) -> None:
        if not self.portable or self._thread:
            return
        self._stop.clear()
        # Force one snapshot on every start so re-enabling refreshes the marker.
        self._fingerprint = None
        self._thread = threading.Thread(target=self._run, args=(interval,),
                                        name="portable-mirror", daemon=True)
        self._thread.start()

    def stop(self, flush: bool = True) -> None:
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread and thread.is_alive():
            thread.join(timeout=5)
        if flush and self.portable:
            self.sync_now(force=True)
