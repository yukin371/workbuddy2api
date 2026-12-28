"""WorkBuddy 客户端参数元数据（导入期常量，不查库）。"""
from __future__ import annotations

from admin import client_profile as cprofile

_PROFILE_AT_IMPORT = cprofile.effective_local()
DESKTOP_VERSION = _PROFILE_AT_IMPORT["desktop_version"]
CLI_VERSION = _PROFILE_AT_IMPORT["cli_version"]
USER_AGENT = _PROFILE_AT_IMPORT["user_agent"]


def client_user_agent() -> str:
    """**实时的**出站 UA（后台改版本号后立即生效，无需重启）。"""
    return cprofile.ua()


def describe_client() -> str:
    """一行客户端诊断信息（启动日志 / 排障用）。"""
    ua = cprofile.ua()
    try:
        from wb_install import WB
        return f"UA={ua}｜{WB.describe()}"
    except Exception:
        return f"UA={ua}"


def desktop_version() -> str:
    return cprofile.desktop_version()


def cli_version() -> str:
    return cprofile.cli_version()


def _desktop_ua() -> str:
    """**实时的**三段式 UA（与旧 admin/backend.py 同名函数一致）。"""
    return cprofile.ua()
