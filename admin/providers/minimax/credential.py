"""MiniMax Code 凭据管理：读取 / 刷新 / 回写 / 签到 / 积分查询。"""
from __future__ import annotations

import json
import time
from pathlib import Path

import httpx

from admin.providers.minimax.device_flow import (
    CREDIT_DETAILS_PATH,
    OAUTH_CLIENT_ID,
    OAUTH_TOKEN_ENDPOINT,
    SIGNIN_CLAIM_PATH,
    SIGNIN_STATUS_PATH,
    SESSION_INVALID_CODE,
    DAY_STATUS_CLAIMED,
    CLAIM_RESULT_OK,
    CLAIM_RESULT_ALREADY,
    MinimaxCredentialError,
    MinimaxSessionExpired,
    _redact,
    _signed_request,
)


class MinimaxCredentialManager:
    """MiniMax Code 凭据管理：读取 / 刷新 / 回写，以及签到与积分查询。"""

    def __init__(self, raw: str | dict | None = None):
        self._raw: dict = {}
        self._auth: dict = {}
        if isinstance(raw, str) and raw:
            try:
                self._raw = json.loads(raw)
            except Exception as exc:
                raise MinimaxCredentialError("MiniMax 凭据不是有效 JSON") from exc
        elif isinstance(raw, dict):
            self._raw = raw
        self._auth = self._extract_auth(self._raw)

    @staticmethod
    def _extract_auth(raw: dict) -> dict:
        if not isinstance(raw, dict):
            raise MinimaxCredentialError("MiniMax 凭据格式无效")
        if isinstance(raw.get("oauth"), dict):
            entries = raw["oauth"]
            key = raw.get("current_account")
            if isinstance(key, str) and isinstance(entries.get(key), dict):
                node = entries[key]
            else:
                node = next((v for v in entries.values() if isinstance(v, dict)), None)
            if isinstance(node, dict):
                return dict(node)
        if raw.get("accessToken") and raw.get("refreshToken"):
            return dict(raw)
        # 兼容旧脚本 .auth/auth.json：{"accessToken":...,"refreshToken":...}
        if isinstance(raw.get("auth"), dict) and raw["auth"].get("accessToken"):
            return dict(raw["auth"])
        raise MinimaxCredentialError("MiniMax 凭据缺少 accessToken/refreshToken")

    @classmethod
    def from_json(cls, raw: str):
        return cls(raw)

    def export_json(self) -> str:
        return json.dumps(self._raw, ensure_ascii=False)

    def _is_expired(self) -> bool:
        try:
            expires = float(self._auth.get("expiresAtMs") or 0)
        except (TypeError, ValueError):
            expires = 0
        return time.time() * 1000 >= (expires - 60_000)

    def _refresh(self) -> None:
        """刷新 token。MiniMax refresh token 为轮换制，成功后立刻更新内存缓存。"""
        refresh = str(self._auth.get("refreshToken") or "")
        try:
            resp = httpx.post(OAUTH_TOKEN_ENDPOINT, timeout=20, data={
                "grant_type": "refresh_token",
                "refresh_token": refresh,
                "client_id": OAUTH_CLIENT_ID,
            })
            body = resp.json()
        except Exception as exc:
            raise MinimaxCredentialError("MiniMax 凭据刷新失败（网络）") from exc
        if resp.status_code >= 400 or not isinstance(body, dict) or not body.get("access_token"):
            if isinstance(body, dict) and body.get("error") in (
                    "invalid_grant", "invalid_token", "unauthorized_client"):
                raise MinimaxSessionExpired("MiniMax 登录态已失效，请重新授权") from None
            raise MinimaxCredentialError("MiniMax 凭据刷新失败，请稍后重试")
        self._auth["accessToken"] = str(body["access_token"])
        if body.get("refresh_token"):
            self._auth["refreshToken"] = str(body["refresh_token"])
        expires_in = int(body.get("expires_in") or 3600)
        self._auth["expiresAtMs"] = time.time() * 1000 + expires_in * 1000
        self._sync_raw()

    def _sync_raw(self) -> None:
        if not isinstance(self._raw, dict):
            self._raw = {}
        if isinstance(self._raw.get("oauth"), dict):
            key = self._raw.get("current_account")
            entries = self._raw["oauth"]
            if isinstance(key, str) and key in entries:
                entries[key] = self._auth
                return
            for name, node in entries.items():
                if isinstance(node, dict):
                    entries[name] = self._auth
                    return
        self._raw.update(self._auth)

    def get_headers(self, extra: dict | None = None) -> dict:
        if self._is_expired():
            self._refresh()
        headers = {
            "Authorization": "Bearer " + str(self._auth.get("accessToken") or ""),
            "Content-Type": "application/json",
        }
        if extra:
            headers.update(extra)
        return headers

    def summary(self) -> dict:
        return {
            "uid": self._auth.get("uid") or "",
            "nickname": self._auth.get("nickname") or "",
            "expires_at": self._auth.get("expiresAtMs"),
            "expired": self._is_expired(),
        }

    def fetch_balance(self) -> dict:
        """读取积分余额（credit/details）。字段口径以接口实际返回为准。"""
        token = self._valid_token()
        code, body = _signed_request(CREDIT_DETAILS_PATH, token)
        if code == -1:
            raise MinimaxCredentialError("MiniMax 余额查询网络失败")
        if code in (401, 403) or _session_invalid(code, body):
            raise MinimaxSessionExpired("MiniMax 登录态已失效，请重新授权")
        data = body.get("data") if isinstance(body, dict) else None
        remaining = 0
        total = 0
        if isinstance(data, dict):
            for key in ("remaining_amount", "remaining_credits", "balance"):
                raw = data.get(key)
                if raw is not None:
                    try:
                        remaining = int(float(raw))
                    except (TypeError, ValueError):
                        remaining = 0
                    break
            for key in ("total_amount", "total_credits", "total"):
                raw = data.get(key)
                if raw is not None:
                    try:
                        total = int(float(raw))
                    except (TypeError, ValueError):
                        total = 0
                    break
        if not total:
            total = remaining
        return {"total": total, "remain": remaining}

    def fetch_models(self) -> list[dict]:
        # MiniMax 当前不提供桌面端公开模型目录；静态返回常用模型即可。
        return [
            {"id": "MiniMax-M3.1-Flash"},
            {"id": "MiniMax-M3"},
        ]

    def _valid_token(self) -> str:
        if self._is_expired():
            self._refresh()
        token = str(self._auth.get("accessToken") or "")
        if not token:
            raise MinimaxSessionExpired("MiniMax 缺少访问令牌，请重新授权")
        return token

    def checkin_status(self) -> dict:
        token = self._valid_token()
        code, body = _signed_request(SIGNIN_STATUS_PATH, token)
        if code == -1:
            return {"ok": False, "code": "network", "msg": "网络不可达"}
        if code in (401, 403) or _session_invalid(code, body):
            raise MinimaxSessionExpired("MiniMax 登录态已失效，请重新授权")
        if code >= 500:
            return {"ok": False, "code": "upstream", "msg": f"上游 {code}"}
        base = body.get("base_resp") if isinstance(body, dict) else None
        if isinstance(base, dict) and base.get("status_code") not in (0, None):
            return {"ok": False, "code": "business",
                    "msg": str(base.get("status_msg") or base.get("status_code"))[:120]}
        data = body.get("data") if isinstance(body, dict) else None
        days = data.get("days") if isinstance(data, dict) else None
        if not isinstance(days, list) or not days:
            return {"ok": False, "code": "format", "msg": "签到面板为空或结构异常"}
        today = next((d for d in days if isinstance(d, dict) and d.get("is_today")), None)
        if today is None:
            return {"ok": True, "code": "inactive", "msg": "面板无今日项",
                    "already": False, "today": None}
        return {
            "ok": True,
            "code": "ok",
            "already": today.get("status") == DAY_STATUS_CLAIMED,
            "today": {
                "day_no": today.get("day_no"),
                "points": today.get("points"),
                "status": today.get("status"),
            },
        }

    def claim_checkin(self) -> dict:
        token = self._valid_token()
        code, body = _signed_request(SIGNIN_CLAIM_PATH, token, method="POST",
                                     body="{}")
        if code == -1:
            return {"ok": False, "code": "network", "msg": "领取请求未送达"}
        if code in (401, 403) or _session_invalid(code, body):
            raise MinimaxSessionExpired("MiniMax 登录态已失效，请重新授权")
        if code >= 500:
            return {"ok": False, "code": "upstream", "msg": f"上游 {code}"}
        if not 200 <= code < 300:
            return {"ok": False, "code": "http", "msg": f"HTTP {code}"}
        data = body.get("data") if isinstance(body, dict) else None
        result = data.get("claim_result") if isinstance(data, dict) else None
        if result in (CLAIM_RESULT_OK, CLAIM_RESULT_ALREADY):
            return {"ok": True, "code": "ok",
                    "msg": "领取成功" if result == CLAIM_RESULT_OK else "今日已领取"}
        base = body.get("base_resp") if isinstance(body, dict) else None
        if isinstance(base, dict) and base.get("status_code") not in (0, None):
            return {"ok": False, "code": "business",
                    "msg": str(base.get("status_msg") or base.get("status_code"))[:120]}
        return {"ok": False, "code": "unknown", "msg": "领取结果未知"}

    def checkin(self) -> dict:
        """查状态并领取（幂等）。"""
        status = self.checkin_status()
        if not status.get("ok"):
            return status
        if status.get("already"):
            return {"ok": True, "code": "already", "msg": "今日已签到"}
        return self.claim_checkin()


def _session_invalid(http_code: int, body: dict) -> bool:
    base = body.get("base_resp") if isinstance(body, dict) else None
    return (isinstance(base, dict)
            and base.get("status_code") == SESSION_INVALID_CODE)


def load_auth_file(path: Path) -> MinimaxCredentialManager:
    """从本机 auth.json 读取（供 device flow 结果或 CLI 调试使用）。"""
    data = json.loads(path.read_text(encoding="utf-8"))
    return MinimaxCredentialManager(data)
