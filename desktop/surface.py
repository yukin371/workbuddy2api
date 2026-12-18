"""Keep the WebView2 rendering surface aligned with the frameless WinForms form.

pywebview hosts WebView2 inside a WinForms form. After DPI changes or window
state transitions (maximize / restore / resize) the WebView2 controller can keep
a stale bounds, rasterization scale or zoom factor, so the page lays out for a
different viewport than the one that gets painted: content stops at a
sub-rectangle of the window, the rest stays the background colour and the
custom title-bar buttons disappear. `sync_surface` pushes the controller back
to the form's real client size, monitor DPI scale and 100% zoom;
`surface_info` exposes both sides so the page can detect the mismatch and ask
for a resync.
"""
from __future__ import annotations

import ctypes
import logging

log = logging.getLogger("desktop.surface")


def _webview(form):
    webview = getattr(form, "webview", None)
    if webview is None:
        browser = getattr(form, "browser", None)
        webview = getattr(browser, "webview", None)
    return webview


def _controller(webview):
    from System.Reflection import BindingFlags
    flags = BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public
    field = webview.GetType().GetField("_coreWebView2Controller", flags)
    return field.GetValue(webview) if field is not None else None


def _dpi_scale(form) -> float:
    """Monitor DPI scale for the host window (the WinForms DeviceDpi stays 96 here)."""
    try:
        dpi = int(ctypes.windll.user32.GetDpiForWindow(int(form.Handle.ToInt64())))
        if dpi > 0:
            return dpi / 96.0
    except Exception:
        pass
    try:
        dpi = int(form.DeviceDpi)
        if dpi > 0:
            return dpi / 96.0
    except Exception:
        pass
    return 1.0


def _run_on_ui(form, callback) -> dict:
    """Run `callback()` on the WinForms UI thread (WebView2 COM objects require it)."""
    from System import Func, Type

    result: dict = {}

    def _invoke():
        try:
            result.update(callback())
        except Exception as exc:
            result["error"] = str(exc)
            log.exception("WebView2 surface operation failed")

    if form.InvokeRequired:
        form.Invoke(Func[Type](_invoke))
    else:
        _invoke()
    return result


def _controller_info(controller) -> dict | None:
    if controller is None:
        return None
    bounds = controller.Bounds
    return {"bounds": [int(bounds.X), int(bounds.Y), int(bounds.Width), int(bounds.Height)],
            "scale": float(controller.RasterizationScale), "zoom": float(controller.ZoomFactor)}


def surface_info(window) -> dict:
    """Report the host form geometry next to what WebView2 currently renders with."""
    form = getattr(window, "native", None)
    if form is None:
        return {"error": "no-window"}

    def _read():
        webview = _webview(form)
        info = {"client": [int(form.ClientSize.Width), int(form.ClientSize.Height)],
                "scale": _dpi_scale(form), "state": str(form.WindowState),
                "webview": None, "controller": None}
        if webview is not None:
            info["webview"] = {"size": [int(webview.Width), int(webview.Height)]}
            try:
                info["controller"] = _controller_info(_controller(webview))
            except Exception as exc:
                info["controller"] = {"error": str(exc)}
        return info

    return _run_on_ui(form, _read)


def _sync_on_ui(form) -> dict:
    from System.Drawing import Rectangle

    webview = _webview(form)
    if webview is None:
        return {"skipped": "no-webview"}
    width, height = int(form.ClientSize.Width), int(form.ClientSize.Height)
    scale = _dpi_scale(form)
    result = {"client": [width, height], "scale": scale, "repaired": False}

    controller = None
    try:
        controller = _controller(webview)
    except Exception as exc:
        result["controller_error"] = str(exc)

    # 只在尺寸 / DPI / 缩放真的不一致时才修复：正常状态下不要每次窗口
    # focus 都做 1px 尺寸往返 —— 那会触发无谓的 resize，原生输入框的候选
    # 弹层一出现就会被关掉。
    needs_layout = False
    try:
        needs_layout = int(webview.Width) != width or int(webview.Height) != height
    except Exception as exc:
        result["layout_error"] = str(exc)
    if controller is not None:
        try:
            bounds = controller.Bounds
            if ((int(bounds.X), int(bounds.Y), int(bounds.Width), int(bounds.Height)) != (0, 0, width, height)
                    or abs(float(controller.RasterizationScale) - scale) > 0.001
                    or abs(float(controller.ZoomFactor) - 1.0) > 0.001):
                needs_layout = True
        except Exception:
            needs_layout = True

    # A one-pixel size round-trip makes WinForms raise SizeChanged, which is
    # what drives the WebView2 wrapper's own controller bounds update.
    if needs_layout:
        try:
            if int(webview.Width) == width and int(webview.Height) == height:
                webview.Width = max(1, width - 1)
                webview.Width = width
                webview.Height = max(1, height - 1)
                webview.Height = height
        except Exception as exc:
            result["layout_error"] = str(exc)

    if controller is not None:
        try:
            bounds = controller.Bounds
            if abs(float(controller.RasterizationScale) - scale) > 0.001:
                controller.RasterizationScale = scale
                result["repaired"] = True
            if abs(float(controller.ZoomFactor) - 1.0) > 0.001:
                controller.ZoomFactor = 1.0
                result["repaired"] = True
            if (int(bounds.X), int(bounds.Y), int(bounds.Width), int(bounds.Height)) != (0, 0, width, height):
                controller.Bounds = Rectangle(0, 0, width, height)
                result["repaired"] = True
        except Exception as exc:
            result["controller_error"] = str(exc)
    try:
        result["controller"] = _controller_info(controller)
    except Exception:
        pass
    return result


def sync_surface(window) -> dict:
    """Force WebView2 to re-read the form's client size, DPI scale and zoom (UI thread)."""
    form = getattr(window, "native", None)
    if form is None:
        return {"error": "no-window"}
    return _run_on_ui(form, lambda: _sync_on_ui(form))
