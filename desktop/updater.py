"""Apply desktop updates: spawn the shared hand-off script, report startup and rollback notes."""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

from desktop.common import ROOT, VERSION, atomic_json

logger = logging.getLogger("desktop.updater")

SCRIPT_NAME = "apply-update.ps1"
RESULT_NAME = "last-update-result.json"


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


def _stage_script(base: Path) -> Path:
    updates = base / "updates"
    updates.mkdir(parents=True, exist_ok=True)
    script = updates / SCRIPT_NAME
    script.write_text((ROOT / "desktop" / SCRIPT_NAME).read_text(encoding="utf-8-sig"),
                      encoding="utf-8-sig")
    return script


def spawn_apply(base: Path, source: Path, target: Path, *, old: Path | None = None,
                sha_source: Path | None = None, pid: int | None = None, argv=None,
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
    script = _stage_script(base)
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
    return subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
         "-File", str(script)],
        env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), close_fds=True)


def run_handoff(base: Path, source: Path, target: Path, *, old: Path | None = None,
                sha_source: Path | None = None, argv=(), timeout: float = 90.0,
                log: Path | None = None) -> dict:
    """Run one synchronous install through the same hand-off engine (local deploy)."""
    updates = base / "updates"
    updates.mkdir(parents=True, exist_ok=True)
    stamp = f"{os.getpid()}-{int(time.time() * 1000)}"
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
