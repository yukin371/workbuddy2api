"""PyInstaller entry: one bundled interpreter runs UI or backend, never needs system Python."""
import os
import sys
from pathlib import Path


def _capture_update_verify() -> None:
    """Take the updater readiness marker path from argv (a direct WMI launch has no env)."""
    argv = sys.argv[1:]
    if "--update-verify" not in argv:
        return
    index = argv.index("--update-verify")
    if index + 1 < len(argv):
        os.environ["WB_UPDATE_VERIFY"] = argv[index + 1]
        del sys.argv[index:index + 2]


def _bootloader_pid() -> int:
    """Onefile keeps a parent bootloader owning the EXE until cleanup; onedir runs directly."""
    executable = Path(sys.executable).resolve()
    raw = getattr(sys, "_MEIPASS", None)
    if raw:
        meipass = Path(raw).resolve()
        if meipass.parent != executable.parent:
            return os.getppid()
    return os.getpid()


if __name__ == "__main__":
    _capture_update_verify()
    # The bootloader's parent PID remains alive until extraction cleanup is finished.
    if getattr(sys, "frozen", False):
        os.environ["WB_BOOTLOADER_PID"] = str(_bootloader_pid())
        # Windowed executables have no console streams; dependencies still expect write().
        if sys.stdout is None:
            sys.stdout = open(os.devnull, "w", encoding="utf-8")
        if sys.stderr is None:
            sys.stderr = open(os.devnull, "w", encoding="utf-8")
    if "--warmup" in sys.argv[1:]:
        # 更新解压后的预热：只把新版本二进制与重依赖加载一遍后退出，让安全软件
        # 扫描与系统文件缓存发生在旧版本仍可服务时，不占用切换停机窗口。
        import tempfile
        temp = Path(tempfile.gettempdir())
        probe = temp / f"wb-warmup-{os.getpid()}.db"
        os.environ["ADMIN_DATABASE_URL"] = "sqlite:///" + probe.as_posix()
        os.environ["ADMIN_GATEWAY_LIMIT_BACKEND"] = "memory"
        os.environ.setdefault("ADMIN_JWT_SECRET", "warmup-only-not-a-secret-0123456789")
        os.environ.setdefault("CONVERTER_LOG", str(temp / "wb-warmup.log"))
        # 桌面真实启动一定带 CONVERTER_API_KEY 并加载 converter；预热走同一路径，
        # 提前把 converter 的模块与扩展读进文件缓存。
        os.environ.setdefault("CONVERTER_API_KEY", "wb-warmup-key")
        try:
            from admin import server  # noqa: F401
            try:
                import webview  # noqa: F401
            except Exception:
                pass
        finally:
            for suffix in ("", "-wal", "-shm"):
                Path(str(probe) + suffix).unlink(missing_ok=True)
        raise SystemExit(0)
    from desktop.app import backend, run
    if len(sys.argv) == 3 and sys.argv[1] == "--backend":
        backend(int(sys.argv[2]))
    elif len(sys.argv) == 3 and sys.argv[1] == "--smoke-test":
        # Packaging verification needs the legacy windowed flow, never the tray.
        os.environ["WB_DESKTOP_SMOKE"] = sys.argv[2]
        run()
    else:
        # Double-clicking the EXE starts the service and opens the console;
        # --tray (autostart registration) starts the service quietly in the tray.
        # Pass --no-tray for the original single-window behaviour.
        run(tray_mode="--no-tray" not in sys.argv, background="--tray" in sys.argv)
