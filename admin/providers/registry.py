"""Provider 注册表：按 vendor 取元数据/凭据工厂/会话工厂。

核心模块只通过这里访问 Provider，避免散落的 vendor 判断。
"""
from __future__ import annotations

from typing import Any

from admin.providers.base import ProviderMeta

#: vendor -> Provider 包的模块路径（新增上游时在此登记一行）。
_VENDOR_MODULES: dict[str, str] = {
    "workbuddy": "admin.providers.workbuddy",
    "minimax": "admin.providers.minimax",
}


def _load(vendor: str):
    """惰性导入 Provider 包（不触发其内部模块的网络/磁盘副作用）。"""
    import importlib
    module_path = _VENDOR_MODULES.get(vendor)
    if not module_path:
        raise KeyError(f"unknown provider vendor: {vendor!r}")
    return importlib.import_module(module_path)


def vendors() -> list[str]:
    return list(_VENDOR_MODULES)


def meta(vendor: str) -> ProviderMeta:
    return _load(vendor).META


def credential_manager(vendor: str):
    return _load(vendor).Provider.CredentialManager


def session_class(vendor: str):
    return _load(vendor).Provider.AccountSession


def default_vendor() -> str:
    """历史数据（没有 vendor 列）默认按 WorkBuddy 解释。"""
    return "workbuddy"


def meta_list() -> list[ProviderMeta]:
    return [meta(v) for v in _VENDOR_MODULES]
