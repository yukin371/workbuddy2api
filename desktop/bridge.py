"""pywebview JS bridge: only whitelisted desktop controller methods are exposed."""
from __future__ import annotations

import ctypes
import os


class Bridge:
    """Expose methods only: pywebview recursively serializes public object attributes."""
    def __init__(self, controller):
        self._controller = controller

    def startup_status(self):
        return self._controller.startup_status()

    def save_text(self, filename, text, mime="application/json"):
        return self._controller.save_text(filename, text, mime)

    def startup_diagnostic(self):
        return self._controller.startup_diagnostic()

    def desktop_login(self):
        return self._controller.desktop_login()

    def lan_pair_code(self):
        return self._controller.lan_pair_code()

    def revoke_lan_devices(self):
        return self._controller.revoke_lan_devices()

    def check_updates(self, force=False):
        return self._controller.check_updates(force)

    def update_status(self):
        return self._controller.update_status()

    def update_settings(self):
        return self._controller.update_settings()

    def set_auto_update(self, enabled):
        return self._controller.set_auto_update(enabled)

    def set_portable_sync(self, enabled):
        return self._controller.set_portable_sync(enabled)

    def set_autostart(self, enabled):
        return self._controller.set_autostart(enabled)

    def set_update_channel(self, channel):
        return self._controller.set_update_channel(channel)

    def retry_runtime(self):
        return self._controller.retry_runtime()

    def retry_start(self):
        return self._controller.retry_start()

    def download_update(self, release_id):
        return self._controller.download_update(release_id)

    def apply_update(self):
        return self._controller.apply_update()

    def rollback_update(self, version):
        return self._controller.rollback_update(version)

    def surface_info(self):
        from desktop.surface import surface_info

        return surface_info(self._controller.window)

    def sync_surface(self):
        from desktop.surface import sync_surface

        return sync_surface(self._controller.window)

    def window_action(self, action):
        window = self._controller.window
        if action == "minimize":
            window.minimize()
        elif action == "maximize":
            if str(window.native.WindowState) == "Maximized":
                window.restore()
            else:
                window.maximize()
        elif action == "close":
            window.destroy()
        elif action.startswith("resize-") and os.name == "nt":
            edges = {"left": 1, "right": 2, "top": 3, "top-left": 4, "top-right": 5,
                     "bottom": 6, "bottom-left": 7, "bottom-right": 8}
            edge = edges.get(action.removeprefix("resize-"))
            if edge and str(window.native.WindowState) == "Normal":
                user32 = ctypes.WinDLL("user32", use_last_error=True)
                user32.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
                user32.PostMessageW(window.native.Handle.ToInt64(), 0x0112, 0xF000 + edge, 0)
