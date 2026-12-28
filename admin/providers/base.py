"""Provider 协议：多上游软件抽象层的公共契约。

设计约束（第一阶段只做抽象，不改变现有 WorkBuddy 行为）：
- 每个 Provider 包只暴露少量稳定符号：`META`、`open_session`、`CredentialManager`。
- 核心模块（pool/proxy/scheduler）不得反向依赖具体 Provider 的内部实现；
  需要新增上游时只新增 `admin/providers/<vendor>/` 并登记到 registry。
- 风险声明写进 `ProviderMeta.risk_note`，UI / 日志可原样展示。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable


@dataclass(frozen=True)
class ProviderMeta:
    """Provider 的公开元数据。

    `vendor` 是稳定标识（数据库里的 accounts.vendor / 配置键前缀）；
    `risk_note` 用来声明登录态复用与自动任务的风险与免责边界。
    """
    vendor: str
    display_name: str
    auth_modes: tuple[str, ...] = ("oauth_device",)
    supports_quota: bool = True
    supports_automation: bool = True
    risk_note: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class ProviderCredential(Protocol):
    """最小凭据契约：任意 Provider 的会话对象都应满足。"""

    def get_headers(self, extra: dict | None = None) -> dict[str, str]: ...
    def export_json(self) -> str: ...


@runtime_checkable
class ProviderSession(Protocol):
    """最小账号会话契约：供对话代理与后台任务使用。"""

    def get_headers(self, extra: dict | None = None) -> dict[str, str]: ...
    def fetch_balance(self) -> dict: ...
    def fetch_models(self) -> list[dict]: ...
    def updated_json(self) -> str: ...
    def close(self) -> None: ...
