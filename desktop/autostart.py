"""Per-user Windows autostart (HKCU Run) and the desktop shell switch.

开机自启写的是 ``<当前 EXE> --tray``：登录 Windows 后只在托盘拉起本地服务，
不主动弹窗。更新会把客户端换到新版本目录，因此启动托盘时用
``sync_autostart()`` 把已开启的注册表命令刷新到当前 EXE 路径。
"""
from __future__ import annotations

import logging
import os
import sys
import winreg

logger = logging.getLogger("desktop.autostart")

AUTOSTART_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_NAME = "WorkBuddy2API"


def autostart_available() -> bool:
    """Only a frozen build has a stable EXE path worth registering."""
    return os.name == "nt" and bool(getattr(sys, "frozen", False))


def _command() -> str:
    return f'"{sys.executable}" --tray'


def read_autostart() -> str:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY) as handle:
            value, _ = winreg.QueryValueEx(handle, AUTOSTART_NAME)
            return str(value or "")
    except OSError:
        return ""


def autostart_enabled() -> bool:
    return bool(read_autostart())


def _write(command: str) -> bool:
    try:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY, 0,
                                winreg.KEY_SET_VALUE) as handle:
            winreg.SetValueEx(handle, AUTOSTART_NAME, 0, winreg.REG_SZ, command)
        return True
    except OSError:
        logger.warning("开机自启写入失败", exc_info=True)
        return False


def _set_registry(enabled: bool) -> bool:
    if enabled:
        return _write(_command())
    try:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY, 0,
                                winreg.KEY_SET_VALUE) as handle:
            try:
                winreg.DeleteValue(handle, AUTOSTART_NAME)
            except OSError:
                pass
        return True
    except OSError:
        logger.warning("开机自启设置失败", exc_info=True)
        return False


def set_autostart(enabled: bool) -> bool:
    """Register or clear this EXE under HKCU Run. Requires a frozen build."""
    return _set_registry(enabled) if autostart_available() else False


def sync_autostart() -> None:
    """版本更新会换目录：已开启开机自启时把注册表命令刷新到当前 EXE。"""
    if not autostart_available():
        return
    value = read_autostart()
    if value and value != _command():
        _write(_command())


class AutostartMixin:
    """DesktopAPI 的开机自启开关（pywebview 桥接与设置界面调用）。"""

    def autostart_available(self) -> bool:
        return autostart_available()

    def autostart_enabled(self) -> bool:
        return autostart_enabled()

    def autostart_update_fields(self) -> dict:
        return {"autostart": self.autostart_enabled(),
                "autostart_available": self.autostart_available()}

    def set_autostart(self, enabled):
        enabled = bool(enabled)
        if not self.autostart_available():
            return {"ok": False, "error": "仅打包后的 Windows 桌面版支持开机自启"}
        if not _set_registry(enabled):
            return {"ok": False, "error": "开机自启设置失败，请检查当前用户注册表权限"}
        return {"ok": True, "autostart": self.autostart_enabled()}
