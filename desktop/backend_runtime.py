"""In-process uvicorn backend for the desktop shell.

Spawning ``sys.executable --backend`` in a PyInstaller onefile build extracts the
whole archive a second time on every launch (several seconds before the first
screen). Running the server in a daemon thread shares the already extracted
runtime and still allows restarting the service without closing the window.
"""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

logger = logging.getLogger("desktop.backend")


class EmbeddedBackend:
    """One uvicorn server bound to a port; stop() is idempotent and joinable."""

    def __init__(self, base: Path, port: int):
        self.base = Path(base)
        self.port = int(port)
        self.thread: threading.Thread | None = None
        self.server = None
        self.error = ""
        self._cancel = threading.Event()
        self._handler = None

    def start(self) -> None:
        if self.alive():
            return
        self.error = ""
        self._cancel.clear()
        self.thread = threading.Thread(target=self._run, name="wb-backend", daemon=True)
        self.thread.start()

    def alive(self) -> bool:
        return bool(self.thread and self.thread.is_alive())

    def ready(self) -> bool:
        """True once uvicorn finished startup and is accepting connections."""
        server = self.server
        return bool(self.alive() and server is not None and getattr(server, "started", False))

    def _attach_log(self) -> None:
        logs = self.base / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(logs / "backend.log", mode="w", encoding="utf-8")
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s [%(name)s] %(message)s"))
        logging.getLogger("admin").addHandler(handler)
        self._handler = handler

    def _detach_log(self) -> None:
        handler, self._handler = self._handler, None
        if handler is None:
            return
        logging.getLogger("admin").removeHandler(handler)
        try:
            handler.close()
        except OSError:
            pass

    def _runtime_watch(self) -> None:
        from desktop.runtime import node_dir
        for _ in range(600):
            if self._cancel.is_set():
                return
            if (node_dir(self.base) / "node.exe").is_file():
                from admin.turing_token import clear_cache, warmup
                clear_cache()
                warmup()
                return
            time.sleep(1)

    def _run(self) -> None:
        started = time.monotonic()
        try:
            self._attach_log()
            # run() already applied configure_environment(): ADMIN_* and
            # WORKBUDDY_DESKTOP are process-wide, so admin.server can be imported here.
            from admin.server import app, _CONVERTER_EMBEDDED
            if not _CONVERTER_EMBEDDED:
                raise RuntimeError("内嵌网关未能加载，请检查打包依赖")
            from admin.db import init_db
            if not init_db():
                raise RuntimeError("本地数据库初始化失败")
            threading.Thread(target=self._runtime_watch, name="wb-runtime-watch",
                             daemon=True).start()
            if self._cancel.is_set():
                return
            import uvicorn
            config = uvicorn.Config(
                app, host="0.0.0.0", port=self.port, log_config=None, access_log=False,
                loop="asyncio", http="h11", ws="none", timeout_graceful_shutdown=5)
            self.server = uvicorn.Server(config)
            if self._cancel.is_set():
                self.server.should_exit = True
            logger.info("本地服务准备就绪（端口 %s，导入与建库 %.2fs）",
                        self.port, time.monotonic() - started)
            self.server.run()
        except BaseException as exc:
            self.error = str(exc) or exc.__class__.__name__
            logger.exception("本地服务启动失败")
        finally:
            self._detach_log()

    def stop(self, timeout: float = 12.0) -> None:
        self._cancel.set()
        server, thread = self.server, self.thread
        self.server = None
        self.thread = None
        if server is not None:
            server.should_exit = True
        if thread and thread.is_alive():
            thread.join(timeout=timeout)
            if thread.is_alive():
                logger.warning("本地服务线程未在 %.0fs 内退出", timeout)
