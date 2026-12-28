"""WorkBuddy / CodeBuddy 上游 Provider。"""
from __future__ import annotations

from admin.providers.base import ProviderMeta
from admin.providers.workbuddy.credential import CredentialError, CredentialManager
from admin.providers.workbuddy.session import AccountSession

META = ProviderMeta(
    vendor="workbuddy",
    display_name="WorkBuddy / CodeBuddy",
    auth_modes=("desktop_credential", "phone_login"),
    supports_quota=True,
    supports_automation=True,
    risk_note=(
        "仅支持用户自行登录的账号态；登录态复用与自动任务可能违反上游服务条款，"
        "存在账号被限制风险。本项目为开源学习用途，不提供任何可用性保证。"
    ),
)


class Provider:
    """WorkBuddy Provider 的最小注册入口（session/credential 供 registry 使用）。"""

    meta = META
    CredentialManager = CredentialManager
    CredentialError = CredentialError
    AccountSession = AccountSession


__all__ = ["META", "Provider", "CredentialManager", "CredentialError", "AccountSession"]
