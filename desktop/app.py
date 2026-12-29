from __future__ import annotations

import ctypes
import json
import logging
import os
import secrets
import shutil
import socket
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

import webbrowser

from desktop import updater
from desktop.autostart import AutostartMixin
from desktop.backend_runtime import EmbeddedBackend
from desktop.bridge import Bridge
from desktop.common import ROOT, VERSION, atomic_json, data_dir, fill_defaults, local_console_url
from desktop.portable_sync import PortableSyncMixin, open_portable_mirror
from desktop.runtime import configure_node, ensure_node, ensure_webview2
from desktop.splash import SPLASH
from desktop.tray import TrayController
from desktop.updates import (CHANNELS, STAGING_DIR_NAME, UpdateService, is_beta_version,
                             normalize_channel, warmup_install)
from desktop import install_layout
from desktop.update_scheduler import start_periodic_updates


class _NullTray:
    """Stand-in used before the real tray exists and when tray mode is off."""

    def set_state(self, state):
        pass

    def notify(self, message):
        pass

    state = "stopped"


def select_port(preferred: int, wait_seconds: float = 3.0) -> int:
    """Keep the configured port unless another listener or reservation owns it.

    A restart can briefly race with the previous backend releasing the port; wait a
    moment before falling back. The fallback port is temporary (see save_port) and
    never becomes the new preferred port, otherwise configured clients break.
    """
    preferred = int(preferred)
    if not 1 <= preferred <= 65535:
        raise ValueError("服务端口必须在 1 到 65535 之间")
    deadline = time.monotonic() + max(0.0, float(wait_seconds))
    while True:
        with socket.socket() as sock:
            try:
                with socket.socket() as probe:
                    probe.settimeout(.2)
                    if probe.connect_ex(("127.0.0.1", preferred)) == 0:
                        raise OSError("Port already in use")
                sock.bind(("0.0.0.0", preferred))
                return preferred
            except OSError:
                if time.monotonic() >= deadline:
                    sock.bind(("0.0.0.0", 0))
                    return sock.getsockname()[1]
        time.sleep(.25)


def save_port(base: Path, config: dict, port: int, preferred: int | None = None) -> None:
    # A temporary fallback port must not overwrite the configured port, or the
    # next start (and every client pointing at the configured port) loses the gateway.
    if preferred is not None and int(port) != int(preferred):
        return
    if config.get("port") != port:
        # Write only after our own backend confirms readiness, never on a failed start.
        config["port"] = port
        atomic_json(base / "config.json", config)


def configure_environment(base: Path) -> dict:
    file = base / "config.json"
    if file.is_file():
        config = json.loads(file.read_text(encoding="utf-8"))
    else:
        config = {"port": 8790, "username": "desktop", "password": secrets.token_urlsafe(32),
                  "jwt_secret": secrets.token_urlsafe(48)}
        atomic_json(file, config)
    if "converter_api_key" not in config:
        config["converter_api_key"] = "wb-" + secrets.token_urlsafe(32)
        atomic_json(file, config)
    fill_defaults(file, config, auto_update=False, portable_sync=False)
    os.environ.update({"WORKBUDDY_DESKTOP": "1", "WORKBUDDY_DESKTOP_DATA": str(base),
                       "WB_LAN_PAIR_CODE": str(config.get("lan_pair_code") or ""),
                       "WB_LAN_PAIR_EXPIRES": str(config.get("lan_pair_expires") or 0),
                       "WB_LAN_REVOKED_AT": str(config.get("lan_revoked_at") or 0),
                       "ADMIN_DATABASE_URL": "sqlite:///" + (base / "workbuddy.db").as_posix(),
                       "ADMIN_GATEWAY_LIMIT_BACKEND": "memory", "ADMIN_HOST": "0.0.0.0",
                       "ADMIN_USERNAME": config["username"], "ADMIN_PASSWORD": config["password"],
                       "ADMIN_JWT_SECRET": config["jwt_secret"], "PYTHONUTF8": "1",
                       "CONVERTER_API_KEY": config["converter_api_key"],
                       "CONVERTER_LOG": str(base / "logs/converter.log")})
    configure_node(base)
    os.chdir(base)
    return config


def setup_logging(base: Path):
    logs = base / "logs"
    logs.mkdir(exist_ok=True)
    handler = RotatingFileHandler(logs / "desktop.log", maxBytes=4*1048576,
                                 backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)


def backend(port: int):
    """Standalone helper mode; the desktop shell runs the backend in-process."""
    base = data_dir()
    configure_environment(base)
    setup_logging(base)
    embedded = EmbeddedBackend(base, port)
    embedded.start()
    try:
        while embedded.alive():
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        embedded.stop()
    if embedded.error:
        raise RuntimeError(embedded.error)


class DesktopAPI(PortableSyncMixin, AutostartMixin):
    def __init__(self, base: Path, config: dict, mirror=None):
        self.base, self.config = base, config
        self._init_portable(mirror)
        self.window = None
        self._backend = None
        self.launch_clock = time.monotonic()
        self.port = 0
        self.message = "正在启动本地服务…"
        self.failed = False
        self.runtime_message = "正在准备 Node.js…"
        self.runtime_busy = False
        self.update_state = {"busy": False, "message": "", "ready": False}; self.update_file = None
        self.update_name = ""
        self.tray_startup_update_check = False
        self.startup_update_checked = False
        self.updates = UpdateService(base)
        self.closing = threading.Event(); self.start_lock = threading.Lock()
        self.runtime_lock = threading.Lock()
        self.update_lock = threading.Lock()
        # Tray mode has no window at rest; the main thread waits on this event
        # and only starts a pywebview session when a window is requested.
        self._window_event = threading.Event()
        # Serializes window creation with shutdown/update window teardown so a
        # late request cannot leave a window alive and block process exit.
        self._window_lock = threading.Lock()
        self._console_reported = False
        # Assigned immediately after construction; a no-op stub keeps every call
        # site safe even if construction fails before the tray is attached.
        self.tray = _NullTray()

    def startup_status(self):
        return {"message": self.message, "failed": self.failed}

    def save_text(self, filename, text, mime="application/json"):
        """Save only after the owner chooses a destination in the native picker."""
        if not local_console_url(self.window.get_current_url(), self.port):
            return {"ok": False, "error": "只允许本地工作台导出文件"}
        if not isinstance(text, str) or len(text.encode("utf-8")) > 32 * 1024 * 1024:
            return {"ok": False, "error": "导出文件过大"}
        import re
        import webview
        name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', '_', str(filename))[:120]
        if Path(name).suffix.lower() not in ('.info', '.json', '.jsonl', '.csv', '.txt'):
            return {"ok": False, "error": "不支持的导出文件类型"}
        try:
            selected = self.window.create_file_dialog(webview.FileDialog.SAVE, save_filename=name)
            if not selected:
                return {"ok": False, "cancelled": True}
            target = selected[0] if isinstance(selected, (list, tuple)) else selected
            Path(target).write_bytes(text.encode("utf-8"))
            return {"ok": True}
        except Exception:
            return {"ok": False, "error": "文件保存失败，请更换保存位置后重试"}

    def startup_diagnostic(self):
        from admin.request_metrics import safe_error_text
        import platform
        report = f"WorkBuddy2API {VERSION} 启动诊断\n系统：{platform.platform()}\n阶段：{self.message}\n环境：{self.runtime_message}\n"
        backend = self._backend
        state = "未启动"
        if backend:
            state = "运行中" if backend.alive() else "已退出"
            if backend.error:
                state += f"（{backend.error}）"
        report += f"本地服务：{state}\n"
        log = self.base / "logs/backend.log"
        if log.is_file():
            with log.open("rb") as source:
                source.seek(max(0, log.stat().st_size - 8192))
                report += "\n本地服务日志末尾（凭据脱敏）：\n" + source.read(8192).decode("utf-8", errors="replace")
        return {"report": safe_error_text(report)}

    def lan_pair_code(self):
        """生成/更换局域网配对码：本机授权，其他设备凭它换取管理令牌。"""
        if not local_console_url(self.window.get_current_url(), self.port):
            raise RuntimeError("只允许本地桌面界面生成配对码")
        code = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(8))
        self.config["lan_pair_code"] = code
        self.config["lan_pair_expires"] = int(time.time()) + 10 * 60
        atomic_json(self.base / "config.json", self.config)
        os.environ["WB_LAN_PAIR_CODE"] = code
        os.environ["WB_LAN_PAIR_EXPIRES"] = str(self.config["lan_pair_expires"])
        return {"code": code, "expires_at": self.config["lan_pair_expires"]}

    def revoke_lan_devices(self):
        if not local_console_url(self.window.get_current_url(), self.port):
            raise RuntimeError("只允许本地桌面界面撤销局域网设备")
        self.config["lan_pair_code"] = ""
        self.config["lan_pair_expires"] = 0
        self.config["lan_revoked_at"] = int(time.time())
        atomic_json(self.base / "config.json", self.config)
        os.environ["WB_LAN_PAIR_CODE"] = ""
        os.environ["WB_LAN_PAIR_EXPIRES"] = "0"
        os.environ["WB_LAN_REVOKED_AT"] = str(self.config["lan_revoked_at"])
        return {"ok": True}

    def desktop_login(self):
        if not local_console_url(self.window.get_current_url(), self.port):
            raise RuntimeError("只允许本地桌面界面登录")
        if not self._console_reported:
            self._console_reported = True
            logging.info("控制台页面就绪（启动 %.2fs）", time.monotonic() - self.launch_clock)
        from datetime import datetime, timedelta, timezone
        import jwt
        # Local ownership authenticates the shell; no password form or login request.
        token = jwt.encode({"sub": self.config["username"], "local_shell": True},
                           self.config["jwt_secret"], algorithm="HS256")
        return {"token": token}

    def update_channel(self) -> str:
        if self.config.get("update_channel"): return normalize_channel(self.config.get("update_channel"))
        # Test builds carry a -beta.N version and follow the beta channel until changed.
        return "beta" if is_beta_version(VERSION) else "stable"

    def check_updates(self, force=False):
        channel = self.update_channel()
        if force or not self.startup_update_checked:
            result = self.updates.check(channel)
            handled = True if force else bool(self.tray_startup_update_check)
            self.startup_update_checked = True
        else:
            result, handled = self.updates.cached(channel), True
        result.update(runtime=self.runtime_message, update=self.update_state,
                      startup_prompt_handled=handled,
                      auto_update=self.auto_update_enabled(),
                      rollback_versions=updater.history_for_ui(self.base),
                      **self.portable_update_fields(),
                      **self.autostart_update_fields())
        return result

    def auto_update_enabled(self) -> bool:
        return bool(self.config.get("auto_update", False))

    def update_settings(self):
        return {"auto_update": self.auto_update_enabled(), "channel": self.update_channel(),
                **self.autostart_update_fields()}

    def set_auto_update(self, enabled):
        self.config["auto_update"] = bool(enabled)
        atomic_json(self.base / "config.json", self.config)
        return {"ok": True, "auto_update": self.auto_update_enabled()}

    def set_update_channel(self, channel):
        if channel not in CHANNELS:
            return {"error": "无效的更新渠道"}
        self.config["update_channel"] = channel; atomic_json(self.base / "config.json", self.config)
        self.updates.channel = channel
        if not self.update_state.get("busy"):
            self.update_file = None
            self.update_name = ""
            self.update_state = {"busy": False, "message": "", "ready": False}
        return {"ok": True, "channel": channel}

    def _install_from_tray(self, latest):
        response = self.download_update(latest["id"])
        if response.get("error"):
            self.tray.notify(response["error"])
            return
        while self.update_state.get("busy"):
            if self.closing.wait(.25):
                return
        if self.update_state.get("ready") and not self.closing.is_set():
            response = self.apply_update()
            if response.get("error"):
                self.tray.notify(response["error"])
        else:
            self.tray.notify(self.update_state.get("message") or "更新下载失败，请稍后重试")

    def _check_tray_startup_update(self):
        """Check for updates on startup; install automatically when the switch is on."""
        self.startup_update_checked = True
        try:
            result = self.updates.check(self.update_channel())
            latest = result.get("latest")
            if not result.get("available") or not latest or self.closing.is_set():
                return
            if self.auto_update_enabled() and getattr(sys, "frozen", False):
                self.tray.notify(f"发现新版本 {latest['tag']}，正在自动更新…")
                self._install_from_tray(latest)
                return
            choice = ctypes.windll.user32.MessageBoxW(
                None, f"发现新版本 {latest['tag']}（当前 v{VERSION}）。\n\n"
                "是否立即更新？\n选择“是”将下载、校验并重启客户端；选择“否”暂不更新。",
                "WorkBuddy2API · 版本更新", 0x00010024)
            if choice != 6 or self.closing.is_set():  # IDYES
                return
            self._install_from_tray(latest)
        except Exception:
            logging.exception("Tray startup update check failed")

    def update_status(self):
        return dict(self.update_state, runtime=self.runtime_message)

    def retry_runtime(self):
        if self.runtime_lock.acquire(blocking=False):
            threading.Thread(target=self._runtime_worker, daemon=True).start()
        return {"ok": True}

    def _runtime_worker(self):
        self.runtime_busy = True
        try:
            ensure_node(self.base, lambda message: setattr(self, "runtime_message", message))
            self.runtime_message = "Node.js 已就绪 · Python 与项目依赖已内置"
        except Exception as exc:
            self.runtime_message = str(exc)
            logging.exception("Node setup failed")
        finally:
            self.runtime_busy = False
            self.runtime_lock.release()

    def download_update(self, release_id):
        if not getattr(sys, "frozen", False):
            return {"error": "源码模式请使用 Releases 中的 EXE"}
        if not self.update_lock.acquire(blocking=False):
            return {"error": "更新下载正在进行"}
        self.update_state = {"busy": True, "message": "正在下载更新…", "ready": False}
        self.update_name = ""
        threading.Thread(target=self._download_worker, args=(release_id,), daemon=True).start()
        return {"ok": True}

    def _download_worker(self, release_id):
        try:
            archive = self.updates.stage(release_id, lambda n, total: self.update_state.update(
                message=f"下载更新：{n / 1048576:.1f} / {total / 1048576:.1f} MB"), channel=self.update_channel())
            self.update_state.update(message="正在解压更新…")
            root = install_layout.install_root(Path(sys.executable))
            # Never unpack or warm up the next release inside the live install: that
            # would pair the new EXE with the old _internal while the old backend runs.
            staging = self.base / STAGING_DIR_NAME
            extracted = self.updates.extract(
                archive, root, folder=self.updates.installed_folder(release_id),
                progress=lambda n, total: self.update_state.update(
                    message=f"正在解压更新：{n / 1048576:.1f} / {total / 1048576:.1f} MB"),
                staging_root=staging)
            sha = archive.with_suffix(".sha256")
            if sha.is_file():
                digest = sha.read_text(encoding="utf-8").strip().split()[0]
                extracted.with_name(extracted.name + ".sha256").write_text(
                    f"{digest}  {extracted.name}\n", encoding="ascii")
            self.update_file = extracted
            self.update_name = extracted.name
            self.update_state.update(message="正在预热新版本…")
            warmup_install(extracted)
            self.update_state.update(busy=False, ready=True, message="校验通过，正在安装并重启")
            applied = self.apply_update()
            if applied.get("error"):
                self.update_state.update(ready=False, message=applied["error"])
        except Exception as exc:
            self.update_state.update(busy=False, ready=False, message=str(exc))
            logging.exception("Update download failed")
        finally:
            self.update_lock.release()

    def apply_update(self):
        if not self.update_file or not self.update_state["ready"]:
            return {"error": "请先完成下载和校验"}
        old = Path(sys.executable).resolve()
        source = Path(self.update_file).resolve()
        root = install_layout.install_root(old)
        target = install_layout.release_target(root, source.name)
        if not source.is_file() or source.parent != (self.base / STAGING_DIR_NAME).resolve():
            return {"error": "更新包已失效，请重新下载"}
        sha = source.with_name(source.name + ".sha256")
        backup_target = None
        try:
            # Keep the version being replaced so the user can roll back even
            # after the new release has been removed from GitHub or is broken.
            backup_target = self._remember_current_for_rollback(old, root)
            updater.spawn_apply(self.base, source, target,
                                old=old if old != target.resolve() else None,
                                sha_source=sha if sha.is_file() else None,
                                keep_backup=backup_target is not None,
                                backup_target=backup_target)
        except Exception as exc:
            return {"error": f"无法安装更新：{exc}"}
        self.update_state.update(busy=True, message="正在重启并应用更新…")
        threading.Thread(target=self._close_for_update, daemon=True).start()
        return {"ok": True}

    def _remember_current_for_rollback(self, old: Path, root: Path) -> Path | None:
        try:
            return updater.remember_current_version(self.base, install_dir=root)
        except Exception:
            logging.getLogger("desktop.updater").warning("记录当前版本失败，继续更新", exc_info=True)
            return None

    def rollback_update(self, version: str):
        """Switch the installed client back to a locally retained working version."""
        if not getattr(sys, "frozen", False):
            return {"error": "源码模式不支持回滚安装包"}
        if self.update_state.get("busy"):
            return {"error": "更新正在进行，稍后再回滚"}
        try:
            source = updater.rollback_source(self.base, version)
        except (ValueError, OSError) as exc:
            return {"error": str(exc)}
        old = Path(sys.executable).resolve()
        root = install_layout.install_root(old)
        if Path(source).resolve() == old:
            return {"error": "当前已经是该版本"}
        workspace = self.base / STAGING_DIR_NAME
        try:
            if workspace.exists():
                shutil.rmtree(workspace)
            workspace.mkdir(parents=True)
            shutil.copy2(source, workspace / source.name)
            shutil.copytree(source.parent / "_internal", workspace / "_internal")
            staged = workspace / source.name
            warmup_install(staged)
            target = install_layout.release_target(root, source.name)
            updater.spawn_apply(self.base, staged, target,
                                old=old if old != target.resolve() else None,
                                keep_backup=False,
                                backup_target=None)
        except Exception as exc:
            return {"error": f"无法准备回滚：{exc}"}
        self.update_state.update(busy=True, message=f"正在重启并回滚到 v{version}…")
        threading.Thread(target=self._close_for_update, daemon=True).start()
        return {"ok": True}

    def _close_for_update(self):
        self.closing.set()
        self.wake_window_loop()
        # The updater waits for this process to exit before replacing the EXE
        # and before relaunching; keep the single-instance lock until then so
        # no second copy can slip in during teardown.
        self._destroy_windows()

    def _destroy_windows(self):
        with self._window_lock:
            if sys.modules.get("webview") is None:
                return
            import webview
            for window in list(webview.windows):
                try:
                    window.destroy()
                except Exception:
                    logging.exception("Failed to destroy window")

    def retry_start(self):
        if self.closing.is_set():
            return {"error": "客户端正在关闭"}
        if self.start_lock.acquire(blocking=False):
            threading.Thread(target=self._start_worker, daemon=True).start()
        return {"ok": True}

    def _start_worker(self):
        try:
            if self.closing.is_set():
                return
            self.failed = False
            self.message = "正在启动本地服务…"
            self.tray.set_state("starting")
            if self._backend:
                self._backend.stop()
            preferred_port = int(self.config.get("port", 8790))
            self.port = select_port(preferred_port)
            backend = EmbeddedBackend(self.base, self.port)
            self._backend = backend
            backend.start()
            # Closing during startup must not leave a background server alive.
            if self.closing.is_set():
                self.stop()
                return
            deadline = time.monotonic() + 90
            while not self.closing.is_set() and time.monotonic() < deadline:
                if not backend.alive():
                    raise RuntimeError(f"本地服务启动失败：{backend.error or '见 logs/desktop.log'}")
                # server.started 在端口 bind 完成后置 True：直接看进程内状态，
                # 省掉 HTTP 轮询（含 50ms 间隔）再进入控制台加载。
                if backend.ready():
                    save_port(self.base, self.config, self.port, preferred_port)
                    if not self.closing.is_set():
                        updater.mark_start(True, port=self.port)
                    self.tray.set_state("running")
                    logging.info("本地服务已就绪（端口 %s，启动 %.2fs）",
                                 self.port, time.monotonic() - self.launch_clock)
                    window = self.window
                    if not self._window_alive(window):
                        # Tray-only session: starting succeeded, so nothing else to show.
                        self.tray.notify(f"服务已启动 · 控制台端口 {self.port}")
                        return
                    try:
                        window.load_url(f"http://127.0.0.1:{self.port}/admin?desktop=1")
                        logging.info("控制台页面开始加载（启动 %.2fs）",
                                     time.monotonic() - self.launch_clock)
                    except Exception:
                        logging.exception("Failed to load console URL")
                    self._maybe_smoke()
                    return
                self.closing.wait(.02)
            if not self.closing.is_set():
                raise RuntimeError("本地服务启动超时，可以点击重试")
        except Exception as exc:
            self.message = str(exc)
            self.failed = True
            updater.mark_start(False, error=self.message)
            self.tray.set_state("stopped")
            self.tray.notify(f"启动失败：{exc}")
            logging.exception("Backend startup failed")
            if not self.window:
                return
            try:
                self.window.evaluate_js("document.getElementById('status').textContent=" + json.dumps(self.message) +
                                        ";document.getElementById('bar').style.display='none'")
            except Exception:
                pass
        finally:
            self.start_lock.release()

    # -- tray-driven actions --------------------------------------------

    def _window_alive(self, window) -> bool:
        """pywebview drops closed windows from its registry; that is the truth."""
        if window is None or sys.modules.get("webview") is None:
            return False
        import webview
        return window in webview.windows

    def request_window(self):
        """Ask the main thread to open the console window."""
        if self.closing.is_set():
            return
        self._window_event.set()

    def wait_window_request(self, timeout: float | None = None) -> bool:
        """Main-thread wait for the next window request; False on timeout."""
        if not self._window_event.wait(timeout):
            return False
        self._window_event.clear()
        return True

    def wake_window_loop(self):
        """Wake the main-thread wait so shutdown/update paths do not hang."""
        self._window_event.set()

    def run_window_session(self, base: Path):
        """Run one console window session on the main thread.

        pywebview must start on the main thread and stops its GUI loop once every
        window is gone, so tray mode blocks here only while a window is open.
        Closing the window returns to the tray loop and releases WebView2.
        """
        import webview
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
        webview.settings["ALLOW_DOWNLOADS"] = True  # SQLite 备份等 blob 下载走系统保存对话框
        window = None
        try:
            with self._window_lock:
                if self.closing.is_set():
                    return
                window = webview.create_window(
                    f"WorkBuddy2API · v{VERSION}", html=SPLASH, js_api=Bridge(self),
                    width=1280, height=860, min_size=(900, 600),
                    background_color="#f5f6f8", text_select=True, frameless=True, easy_drag=False)
                self.window = window
                self._console_reported = False
                window.events.closed += self._on_window_closed

            def boot():
                logging.info("界面线程已启动（启动 %.2fs）", time.monotonic() - self.launch_clock)
                if self.closing.is_set():
                    window.destroy()
                    return
                if self.running():
                    try:
                        window.load_url(f"http://127.0.0.1:{self.port}/admin?desktop=1")
                        return
                    except Exception:
                        logging.exception("Failed to load console URL")
                self.start()

            webview.start(boot, gui="edgechromium", private_mode=False,
                          storage_path=str(base / "webview"),
                          icon=str(ROOT / "desktop/assets/app.ico"))
        except Exception:
            logging.exception("Console window failed")
            if window is not None:
                try:
                    if window in webview.windows:
                        window.destroy()
                except Exception:
                    logging.exception("Failed to destroy failed console window")
            self.tray.notify("窗口启动失败，请改用「在浏览器中打开」")
        finally:
            if window is not None and self.window is window:
                self.window = None

    def open_window(self):
        """Restore the live console window, or ask the main thread to create one."""
        if self.closing.is_set():
            return {"error": "客户端正在关闭"}
        if self._window_alive(self.window):
            try:
                self.window.show()
                self.window.restore()
                return {"ok": True}
            except Exception:
                logging.exception("Failed to restore window")
        self.request_window()
        return {"ok": True}

    def open_console(self):
        """Open the admin console in the user's default browser.

        Starting is asynchronous and the port can shift when the configured one
        is taken by another deployment (a restart picks a new port), so resolve
        *this instance's* actual port and only open once it accepts TCP. A
        timeout notifies instead of handing the browser a dead URL.

        The URL carries a short-lived JWT (?token=) because a plain browser has
        no pywebview bridge to sign in with: ?desktop=1 hides the login form
        behind an overlay that only clears once that bridge reports ready, so
        without a token the browser would sit on a blank boot screen forever.
        """
        if not self.running():
            self.start()
            # Wait for _start_worker to commit a port before probing it.
            deadline = time.monotonic() + 90
            while not self.port and time.monotonic() < deadline and not self.closing.is_set():
                time.sleep(.25)
        port = self.port
        if not port:
            self.tray.notify("服务未能启动，无法打开控制台（见日志目录）")
            return {"error": "服务未启动"}
        deadline = time.monotonic() + 60
        ready = False
        while time.monotonic() < deadline and not self.closing.is_set():
            with socket.socket() as probe:
                probe.settimeout(.25)
                if probe.connect_ex(("127.0.0.1", port)) == 0:
                    ready = True
                    break
            if not self.running():
                break  # backend died while we waited; don't spin for 60s
            time.sleep(.5)
        if not ready:
            self.tray.notify(f"端口 {port} 未就绪，请稍后重试")
            return {"error": "服务未就绪"}
        from datetime import datetime, timedelta, timezone
        import jwt
        token = jwt.encode({"sub": self.config["username"], "local_shell": True},
                           self.config["jwt_secret"], algorithm="HS256")
        url = f"http://127.0.0.1:{port}/admin?token={token}"
        webbrowser.open(url)
        # Restarts can move the port; make sure the user knows which one is live.
        self.tray.notify(f"控制台已在浏览器打开（端口 {port}，免登录）")
        return {"ok": True, "url": url}

    def _on_window_closed(self):
        """Close button must not stop services - the app lives in the tray."""
        self.window = None

    def _state_monitor(self):
        """Reconcile the tray badge when the backend dies on its own."""
        while not self.closing.wait(2):
            if self.tray.state == "running" and not self.running():
                self.tray.set_state("stopped")
                self.tray.notify("本地服务已退出，可从托盘菜单重新启动")

    def quit(self):
        """Exit the application entirely (tray → 退出)."""
        self.stop()
        self.wake_window_loop()
        self._destroy_windows()
        return {"ok": True}

    def _smoke_test(self):
        result = {"ok": False, "version": VERSION, "port": self.port}
        try:
            for _ in range(60):
                if self.closing.wait(.5):
                    break
                ready = self.window.evaluate_js("document.getElementById('app') && "
                    "!document.getElementById('app').classList.contains('hidden') && "
                    "document.getElementById('appVersion').textContent.includes('v" + VERSION + "')")
                if ready:
                    result.update(ok=True, title=self.window.evaluate_js("document.title"),
                                  footer=self.window.evaluate_js("document.getElementById('appVersion').textContent"))
                    break
        except Exception as exc:
            result["error"] = str(exc)
        finally:
            atomic_json(Path(os.environ["WB_DESKTOP_SMOKE"]), result)
            self.window.destroy()

    def _maybe_smoke(self):
        if not os.getenv("WB_DESKTOP_SMOKE") or getattr(self, "_smoke_started", False):
            return
        self._smoke_started = True
        threading.Thread(target=self._smoke_test, daemon=True).start()

    def running(self) -> bool:
        """True while the in-process backend is ready to serve the console."""
        backend = self._backend
        return bool(backend and backend.ready() and not backend.error)

    def teardown_backend(self):
        """Stop the in-process server and drop the port so the next start re-selects."""
        backend, self._backend = self._backend, None
        if backend:
            backend.stop()
        self.port = 0  # stale ports would misdirect the console after a restart

    def start(self):
        """Start services and load the console. Used by both splash and tray."""
        if self.closing.is_set():
            return {"error": "客户端正在关闭"}
        if self.start_lock.acquire(blocking=False):
            threading.Thread(target=self._start_worker, daemon=True).start()
            return {"ok": True}
        # A start is already in flight; report where things stand without queueing another.
        return {"ok": True, "busy": True}

    def restart(self):
        """Tear down the backend and bring it back on the same port."""
        if self.closing.is_set():
            return {"error": "客户端正在关闭"}
        if self.start_lock.acquire(blocking=False):
            threading.Thread(target=self._restart_worker, daemon=True).start()
            return {"ok": True}
        return {"ok": True, "busy": True}

    def _restart_worker(self):
        try:
            self.tray.set_state("starting")
            self.teardown_backend()
            self.start_lock.release()
            self.start()
        except Exception as exc:
            self.start_lock.release()
            self.tray.set_state("stopped")
            logging.exception("Restart failed")
            self.tray.notify(f"重启失败：{exc}")

    def stop_services(self):
        """Stop the backend but keep the app resident so it can be restarted."""
        self.teardown_backend()
        self.tray.set_state("stopped")
        self.tray.notify("服务已停止")
        if self._window_alive(self.window):
            # Back to the splash page; its 重试启动 button is still wired to us.
            try:
                self.window.load_html(SPLASH)
            except Exception:
                logging.getLogger("desktop.tray").debug("无法刷新停止界面", exc_info=True)
        return {"ok": True}

    def stop(self):
        self.closing.set()
        self.teardown_backend()
        self.stop_portable_sync()


def run(tray_mode: bool = False, background: bool = False):
    """桌面向前端入口。

    tray_mode: 默认路径 —— 启动本地服务并打开工作台窗口，托盘常驻。
    background: 开机自启（--tray）时只启动服务驻留托盘，不主动弹出窗口。
    窗口模式（--no-tray）保留旧行为以兼容 --smoke-test。
    """
    if os.name != "nt":
        raise RuntimeError("桌面 EXE 支持 Windows 10/11 x64")
    base = data_dir()
    # Per-user lock; shared open lets the updater inspect the byte lock safely.
    lock = open(base / "desktop.lock", "a+b", buffering=0)
    lock.seek(0)
    try:
        import msvcrt
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        ctypes.windll.user32.MessageBoxW(None, "WorkBuddy2API 已在运行，请查看系统托盘图标。", "WorkBuddy2API", 64)
        lock.close()
        return
    api = tray = mirror = None
    try:
        mirror = open_portable_mirror(base)
        setup_logging(base)
        logging.info("桌面客户端启动 v%s（托盘模式=%s，后台=%s）", VERSION, tray_mode, background)
        config = configure_environment(base)
        ensure_webview2(base)
        api = DesktopAPI(base, config, mirror)
        start_periodic_updates(api)

        if tray_mode:
            tray = TrayController(api, ROOT, VERSION)
            api.tray = tray
            if not tray.start():
                ctypes.windll.user32.MessageBoxW(
                    None, "托盘组件不可用，将以窗口模式启动。\n\n数据和日志：" + str(base),
                    "WorkBuddy2API", 48)
                tray_mode = False
            else:
                updater.notify_pending(tray, base)

        if not tray_mode:
            # Original path: window owns everything, closing it exits the app.
            # 后端线程先跑起来，让模块导入与 WebView/pywebview 初始化并行。
            api.start()
            logging.info("启动阶段：开始加载界面组件（%.2fs）", time.monotonic() - api.launch_clock)
            import webview
            logging.info("启动阶段：界面组件已加载（%.2fs）", time.monotonic() - api.launch_clock)
            webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
            webview.settings["ALLOW_DOWNLOADS"] = True
            window = webview.create_window(f"WorkBuddy2API · v{VERSION}", html=SPLASH, js_api=Bridge(api),
                                          width=1280, height=860, min_size=(900, 600),
                                          background_color="#f5f6f8", text_select=True, frameless=True, easy_drag=False)
            api.window = window
            window.events.closed += api.stop
            logging.info("启动阶段：窗口对象已创建（%.2fs）", time.monotonic() - api.launch_clock)

            def boot():
                api.retry_runtime()
                if api.running() and not api.closing.is_set():
                    try:
                        window.load_url(f"http://127.0.0.1:{api.port}/admin?desktop=1")
                    except Exception:
                        logging.exception("Failed to load console URL")
                    api._maybe_smoke()
                else:
                    api.retry_start()

            webview.start(boot, gui="edgechromium",
                          private_mode=False, storage_path=str(base / "webview"),
                          icon=str(ROOT / "desktop/assets/app.ico"))
            return

        # Tray mode keeps no WebView2 host alive: the main thread blocks here
        # until a console window is requested, then runs one pywebview session.
        # Closing that window returns to the wait loop and frees WebView2.
        threading.Thread(target=api._state_monitor, name="tray-state", daemon=True).start()
        api.tray_startup_update_check = bool(background)
        api.retry_runtime()
        if background:
            tray.notify("WorkBuddy2API 已在托盘运行，正在启动服务…")
            api.start()
            threading.Thread(target=api._check_tray_startup_update,
                             name="startup-update", daemon=True).start()
        else:
            # Start the backend before building the window so imports overlap
            # WebView2 setup instead of running after the window appears.
            # The console page checks for updates itself once it loads.
            api.start()
            api.request_window()
        while not api.closing.is_set():
            if not api.wait_window_request(timeout=0.5):
                continue
            if api.closing.is_set():
                break
            api.run_window_session(base)
    except Exception as exc:
        logging.exception("Desktop failed")
        ctypes.windll.user32.MessageBoxW(None, str(exc) + f"\n\n数据和日志：{base}", "WorkBuddy2API", 16)
    finally:
        if api:
            api.stop()
        if mirror:
            mirror.stop()
        if tray:
            tray.stop()
        if lock and not getattr(lock, "closed", False):
            lock.close()