"""Apply desktop updates: spawn the shared hand-off script, report startup and rollback notes."""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from desktop.common import ROOT, VERSION, atomic_json
from desktop.updates import STAGING_DIR_NAME
from desktop.update_snapshot import stage_snapshot
from desktop import install_layout

logger = logging.getLogger("desktop.updater")

SCRIPT_NAME = "apply-update.ps1"
RESULT_NAME = "last-update-result.json"
HISTORY_NAME = "version-history.json"
HISTORY_ROOT = "history"

def _unique_temp(folder: str) -> str:
    return f"{folder}.copying-{os.getpid()}-{int(time.time() * 1000)}"


def launch_args(argv=None) -> list[str]:
    """Keep the user's launch mode (--tray / --no-tray) across an update restart."""
    args = list(sys.argv[1:] if argv is None else argv)
    # Smoke/backend helper invocations are one-shot and must never be replayed.
    if any(arg in ("--smoke-test", "--backend") for arg in args):
        return []
    return args


def mark_start(ok: bool, *, port: int | None = None, error: str = "") -> None:
    """Tell the waiting updater whether this freshly started process is usable."""
    target = os.environ.pop("WB_UPDATE_VERIFY", "")
    if not target:
        return
    payload = {"ok": bool(ok), "version": VERSION, "pid": os.getpid(), "time": time.time()}
    if port:
        payload["port"] = int(port)
    if error:
        payload["error"] = error
    path = Path(target)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_json(path, payload)
    except OSError:
        logger.warning("写入更新校验标记失败: %s", target, exc_info=True)


def _stage_script(base: Path, source: Path | None = None) -> Path:  # +fixed-layout script choice
    updates = base / "updates"; updates.mkdir(parents=True, exist_ok=True)
    script = updates / SCRIPT_NAME
    candidates = [ROOT / "desktop" / SCRIPT_NAME]
    if source is not None: candidates.append(Path(source).parent / "_internal" / "desktop" / SCRIPT_NAME)
    best, best_score = "", -1
    for candidate in candidates:
        if candidate.is_file():
            text = candidate.read_text(encoding="utf-8-sig", errors="ignore"); score = (10 if "stableMode" in text else 0) + len(text)
            if score > best_score: best, best_score = text, score
    script.write_text(best, encoding="utf-8-sig"); return script


def spawn_apply(base: Path, source: Path, target: Path, *, old: Path | None = None,
                sha_source: Path | None = None, keep_backup: bool = False,
                backup_target: Path | None = None, pid: int | None = None, argv=None,
                verify: Path | None = None, result: Path | None = None,
                timeout: float = 90.0, log: Path | None = None,
                require_frozen: bool = True) -> subprocess.Popen:
    """Stage the shared hand-off script and start it; the caller closes the client next."""
    if require_frozen and not getattr(sys, "frozen", False):
        raise ValueError("源码模式不支持自动安装更新")
    # Preflight write permission before shutting down the current working client.
    probe = target.parent / f".wb-update-{os.getpid()}.tmp"
    probe.touch()
    probe.unlink()
    updates = base / "updates"
    script = _stage_script(base, source)
    # PyInstaller onefile uses a parent bootloader which owns the executable handle.
    if pid is None:
        pid = int(os.environ.get("WB_BOOTLOADER_PID", os.getpid()))
    if verify is None:
        verify = updates / f"verify-{int(pid)}-{int(time.time())}.json"
    if result is None:
        result = updates / RESULT_NAME
    if log is None:
        log = base / "logs" / "update.log"
    env = dict(os.environ, WB_UPDATE_SOURCE=str(source), WB_UPDATE_TARGET=str(target),
               WB_UPDATE_PID=str(max(0, int(pid))),
               WB_UPDATE_LOG=str(log),
               WB_UPDATE_ARGS=json.dumps(launch_args(argv), ensure_ascii=False),
               WB_UPDATE_VERIFY=str(verify),
               WB_UPDATE_RESULT=str(result),
               WB_UPDATE_TIMEOUT=f"{float(timeout):g}")
    if old is not None:
        env["WB_UPDATE_OLD"] = str(old)
    if sha_source is not None:
        env["WB_UPDATE_SHA_SOURCE"] = str(sha_source)
    if keep_backup:
        env["WB_UPDATE_KEEP_BACKUP"] = "1"
    if backup_target is not None:
        env["WB_UPDATE_BACKUP_TARGET"] = str(backup_target)
    return subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
         "-File", str(script)],
        env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), close_fds=True)


def run_handoff(base: Path, source: Path, target: Path, *, old: Path | None = None,
                sha_source: Path | None = None, argv=(), timeout: float = 90.0,
                log: Path | None = None) -> dict:
    """Run one synchronous install through the same hand-off engine (local deploy)."""
    updates = base / "updates"; updates.mkdir(parents=True, exist_ok=True); stamp = f"{os.getpid()}-{int(time.time() * 1000)}"
    verify = updates / f"verify-{stamp}.json"
    result = updates / f"result-{stamp}.json"
    proc = spawn_apply(base, source, target, old=old, sha_source=sha_source, pid=0,
                       argv=list(argv), verify=verify, result=result, timeout=timeout,
                       log=log, require_frozen=False)
    try:
        try:
            proc.wait(timeout=max(180.0, float(timeout) * 2 + 60.0))
        except subprocess.TimeoutExpired:
            proc.kill()
            return {"status": "failed", "error": "更新脚本执行超时"}
        try:
            data = json.loads(result.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            data = {"status": "failed", "error": f"更新脚本未返回结果（退出码 {proc.returncode}）"}
    finally:
        for path in (verify, result):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
    return data


def pending_notice(base: Path, max_age: float = 600.0) -> str:
    """One-shot tray notice after an update rolled back or failed to start."""
    path = base / "updates" / RESULT_NAME
    try:
        age = time.time() - path.stat().st_mtime
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        path.unlink(missing_ok=True)
    except (OSError, ValueError):
        return ""
    if age > max_age or data.get("status") not in ("rolled-back", "failed"):
        return ""
    error = str(data.get("error") or "").strip()
    if data.get("status") == "rolled-back":
        head = "更新失败，已自动恢复旧版本并重新启动"
    else:
        head = "更新未应用，当前版本仍可正常使用"
    return f"{head}{('：' + error) if error else ''}"


def notify_pending(tray, base: Path, max_age: float = 600.0) -> None:
    """Show a one-shot tray notice when the previous update did not take effect."""
    notice = pending_notice(base, max_age)
    if notice:
        tray.notify(notice)


def _history_file(base: Path) -> Path:
    return Path(base) / "updates" / HISTORY_NAME


def _history_path(base: Path) -> Path:
    return Path(base) / "updates" / HISTORY_ROOT


def load_history(base: Path) -> list[dict]:
    """Return locally retained installable versions, newest first."""
    file = _history_file(base)
    try:
        rows = json.loads(file.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return []
    if not isinstance(rows, list):
        return []
    result = []
    for row in rows:
        if isinstance(row, dict) and row.get("version") and row.get("path"):
            result.append(row)
    return result


def save_history(base: Path, rows: list[dict]) -> None:
    file = _history_file(base)
    file.parent.mkdir(parents=True, exist_ok=True)
    kept = []
    for row in rows:
        version = str(row.get("version") or "").strip()
        path = Path(str(row.get("path") or ""))
        if version and path.is_dir():
            kept.append({"version": version, "path": str(path), "saved_at": row.get("saved_at", ""),
                         "source": row.get("source", "")})
    atomic_json(file, kept[:5])



def _snapshot_complete(root: Path, exe_name: str = "") -> bool:
    """A reusable rollback copy must contain both a launchable EXE and every
    packaged resource file; an interrupted copytree looks plausible at the top
    level but fails only when the staged rollback EXE starts."""
    root = Path(root)
    internal = root / "_internal"
    if not root.is_dir() or not internal.is_dir():
        return False
    exes = list(root.glob("*.exe")) if not exe_name else [root / exe_name]
    if not any(p.is_file() for p in exes):
        return False
    if not (internal / "python313.dll").is_file():
        return False
    admin = internal / "admin"
    if admin.is_dir() and not any(p.is_file() for p in admin.rglob("*")):
        return False
    return True


def remember_current_version(base: Path, *, install_dir: Path | None = None) -> dict | None:
    """Keep one runnable copy of the currently installed version before replacing it.

    This is intentionally a local snapshot, not a network download: after a
    broken release the user can go back even when GitHub is unavailable. Each
    version is copied once and old snapshots are pruned to five versions.
    """
    if not getattr(sys, "frozen", False):
        return None
    exe = Path(sys.executable).resolve()
    install = Path(install_dir or install_layout.install_root(exe)).resolve()
    version = str(VERSION)
    if not exe.is_file() or not (install / "_internal").is_dir() or not version:
        return None
    history = load_history(base)
    existing = next((row for row in history if row.get("version") == version), None)
    existing_path = Path(existing.get("path", "")) if existing else Path()
    if existing and _snapshot_complete(existing_path):
        return existing
    folder = f"WorkBuddy2API-{version}-windows-x64"
    root = Path(base) / "updates" / HISTORY_ROOT
    target = root / folder
    temp = root / _unique_temp(folder)
    try:
        # Copy while the old process can still serve; locked files are logged
        # and the PowerShell hand-off performs the final best-effort backup.
        stage_snapshot(exe, install, temp)
        if not _snapshot_complete(temp):
            raise OSError(f"回滚快照不完整，已丢弃: {target}")
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
        temp.replace(target)
        # A previous interrupted copy can leave a sibling behind; once the
        # atomic target exists, any stray staging copy is safe to discard.
        for stale in root.glob(f"{folder}.copying-*"):
            shutil.rmtree(stale, ignore_errors=True)
    except OSError:
        logger.warning("保留当前版本用于回滚失败：%s", target, exc_info=True)
        shutil.rmtree(temp, ignore_errors=True)
        for stale in root.glob(f"{folder}.copying-*"):
            shutil.rmtree(stale, ignore_errors=True)
        return None
    row = {"version": version, "path": str(target),
           "saved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "source": "installed"}
    history = [item for item in history if item.get("version") != version]
    history.insert(0, row)
    save_history(base, history)
    return row


def history_for_ui(base: Path) -> list[dict]:
    """Versions that can currently be rolled back, excluding the running one."""
    rows = []
    for row in load_history(base):
        root = Path(row["path"])
        valid = bool(_snapshot_complete(root) and row.get("version") != str(VERSION))
        if valid:
            rows.append({"version": row["version"], "saved_at": row.get("saved_at", ""),
                         "available": True})
    return rows


def rollback_source(base: Path, version: str) -> Path:
    """Return the retained EXE for a version; IDs are version strings, never paths."""
    if not version:
        raise ValueError("回滚版本无效")
    for row in load_history(base):
        if str(row.get("version")) != str(version):
            continue
        root = Path(row["path"])
        exes = list(root.glob("*.exe"))
        if len(exes) == 1 and _snapshot_complete(root, exes[0].name):
            return exes[0]
    raise ValueError("该历史版本已不存在或文件不完整")
