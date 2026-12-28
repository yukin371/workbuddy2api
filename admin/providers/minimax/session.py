"""MiniMax Code 单账号会话（与 WorkBuddy AccountSession 保持相同最小接口）。"""
from __future__ import annotations

import json

from admin.providers.minimax.credential import MinimaxCredentialManager


class AccountSession:
    """把一个账号的 auth_json 包成可用的后端会话（对话/签到共用）。"""

    def __init__(self, auth_json: str):
        self.cm = MinimaxCredentialManager.from_json(auth_json)

    def get_headers(self, extra: dict | None = None) -> dict:
        return self.cm.get_headers(extra=extra)

    def fetch_models(self) -> list[dict]:
        return self.cm.fetch_models()

    def fetch_balance(self) -> dict:
        return self.cm.fetch_balance()

    def checkin_status(self) -> dict:
        return self.cm.checkin_status()

    def claim_checkin(self) -> dict:
        return self.cm.claim_checkin()

    def checkin(self) -> dict:
        return self.cm.checkin()

    def export_json(self) -> str:
        return self.cm.export_json()

    def updated_json(self) -> str:
        return json.dumps(json.loads(self.cm.export_json()), ensure_ascii=False)

    def close(self) -> None:
        return None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
