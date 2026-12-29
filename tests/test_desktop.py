"""Release workflow entry: self-contained desktop lifecycle regression.

Runs under `python -m unittest discover -s tests -p test_desktop.py`.
The other tests under tests/ are local-only and ignored by .gitignore, so this
file must not import them.
"""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from desktop.app import DesktopAPI


class _ClosedSignal:
    def __init__(self):
        self.callbacks = []

    def __iadd__(self, callback):
        self.callbacks.append(callback)
        return self


class _FakeWindow:
    def __init__(self, title, **kwargs):
        self.title = title
        self.options = kwargs
        self.registry = []
        self.events = SimpleNamespace(closed=_ClosedSignal())
        self.loaded_urls = []
        self.shown = self.restored = self.destroyed = False

    def load_url(self, url):
        self.loaded_urls.append(url)

    def load_html(self, html):
        pass

    def show(self):
        self.shown = True

    def restore(self):
        self.restored = True

    def destroy(self):
        if self.destroyed:
            return
        self.destroyed = True
        if self in self.registry:
            self.registry.remove(self)
        for callback in list(self.events.closed.callbacks):
            callback()


class _FakeWebView:
    def __init__(self):
        self.settings = {}
        self.windows = []
        self.created = []

    def create_window(self, title, **kwargs):
        window = _FakeWindow(title, **kwargs)
        window.registry = self.windows
        self.windows.append(window)
        self.created.append(window)
        return window

    def start(self, boot, **kwargs):
        boot()
        if self.windows:
            self.windows[-1].destroy()


class DesktopWorkflowEntryTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory(prefix="wb-desktop-entry-")
        self.addCleanup(self.work.cleanup)
        self.base = Path(self.work.name)
        self.api = DesktopAPI(self.base, {"port": 8790, "username": "desktop",
                                          "password": "test", "jwt_secret": "x" * 48})
        self.api.running = lambda: True
        self.api.port = 8790

    def test_window_is_created_on_request_and_loaded(self):
        fake = _FakeWebView()
        with patch.dict(sys.modules, {"webview": fake}):
            self.api.open_window()
            self.assertTrue(self.api.wait_window_request(0.05))
            self.api.run_window_session(self.base)
        self.assertEqual(len(fake.created), 1)
        self.assertEqual(fake.created[0].loaded_urls,
                         ["http://127.0.0.1:8790/admin?desktop=1"])
        self.assertIs(fake.settings.get("ALLOW_DOWNLOADS"), True)

    def test_desktop_login_rejects_foreign_origin(self):
        fake = _FakeWebView()
        with patch.dict(sys.modules, {"webview": fake}):
            window = fake.create_window("console")
            self.api.window = window
            window.get_current_url = lambda: "http://evil.example:8790/admin?desktop=1"
            with self.assertRaisesRegex(RuntimeError, "只允许本地桌面界面登录"):
                self.api.desktop_login()


if __name__ == "__main__":
    unittest.main()
