"""MiniMax Code 上游 Provider。"""
from __future__ import annotations

from admin.providers.base import ProviderMeta
from admin.providers.minimax.credential import (
    MinimaxCredentialError,
    MinimaxCredentialManager,
    MinimaxSessionExpired,
)
from admin.providers.minimax.session import AccountSession

META = ProviderMeta(
    vendor="minimax",
    display_name="MiniMax Code",
    auth_modes=("oauth_device",),
    supports_quota=True,
    supports_automation=True,
    risk_note=(
        "MiniMax Code 签到/积分接口为桌面端私有接口，非官方公开 API；"
        "自动化签到可能违反上游服务条款。本项目为开源学习用途，不提供可用性保证。"
    ),
)


class Provider:
    meta = META
    CredentialManager = MinimaxCredentialManager
    CredentialError = MinimaxCredentialError
    AccountSession = AccountSession


__all__ = [
    "META", "Provider", "MinimaxCredentialManager",
    "MinimaxCredentialError", "MinimaxSessionExpired", "AccountSession",
]
