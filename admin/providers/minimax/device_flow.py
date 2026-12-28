"""MiniMax Code 签到凭据与积分查询（基于公开 RFC 8628 device flow）。

凭证文件沿用 MiniMax Code 桌面端 / 社区脚本的 auth.json 结构：
`{"oauth": {"<account>": {"accessToken": ..., "refreshToken": ..., "expiresAtMs": ...}}}`
也兼容旧版 `{"accessToken": ..., "refreshToken": ...}` 顶层结构。

安全约定：
- access/refresh token 只存在于内存与调用方数据库，不打印、不写日志。
- refresh token 是**轮换制**：每次刷新后旧 refresh 立即失效。刷新后必须
  调用 `export_json()` 并写回调用方存储；本模块不在无持久化的情况下重试刷新。
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
import urllib.parse
from pathlib import Path

import httpx

API_BASE = "https://agent.minimax.cn"
OAUTH_TOKEN_ENDPOINT = "https://account.minimax.cn/oauth2/token"
OAUTH_DEVICE_ENDPOINT = "https://account.minimax.cn/oauth2/device/code"
OAUTH_CLIENT_ID = "mcode-public"
OAUTH_SCOPE = "agent.default"
OAUTH_AUDIENCE = "agent-backend"
DEVICE_GRANT_TYPE = "urn:ietf:params:oauth:grant-type:device_code"

SIGNIN_STATUS_PATH = "/minimax-cloud/api/v1/signin/status"
SIGNIN_CLAIM_PATH = "/minimax-cloud/api/v1/signin/claim"
CREDIT_DETAILS_PATH = "/minimax-cloud/api/v1/credit/details"

#: 客户端公开的签名盐（不是用户凭据）。上游轮换需同步更新本常量。
_SIGN_SALT = "I*7Cf%WZ#S&%1RlZJ&C2"

#: 签到面板 today.status 语义：1 未领，2 可领，3 已领，4 不可用。
DAY_STATUS_CLAIMED = 3

#: claim_result：1 领取成功，2 今日已领。
CLAIM_RESULT_OK = 1
CLAIM_RESULT_ALREADY = 2

#: 登录态失效业务码。
SESSION_INVALID_CODE = 1022100011

DESKTOP_VERSION = "3.1.6"
_IMMORTAL = False


class MinimaxCredentialError(RuntimeError):
    """MiniMax 凭据无效（固定文案，不含 token）。"""


class MinimaxSessionExpired(MinimaxCredentialError):
    """登录态失效，用户需要重新授权。"""


class DeviceFlow:
    """RFC 8628 device flow 会话（需要用户在浏览器确认 user_code）。"""

    def __init__(self, timeout: float = 20.0):
        self.timeout = timeout
        self.verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode()
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(self.verifier.encode("ascii")).digest()
        ).rstrip(b"=").decode()
        self._client = httpx.Client(timeout=timeout)
        try:
            resp = self._client.post(OAUTH_DEVICE_ENDPOINT, data={
                "client_id": OAUTH_CLIENT_ID,
                "scope": OAUTH_SCOPE,
                "audience": OAUTH_AUDIENCE,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            })
            body = resp.json()
        except Exception as exc:
            raise MinimaxCredentialError("MiniMax 授权服务不可用") from exc
        if not isinstance(body, dict):
            raise MinimaxCredentialError("MiniMax 授权服务返回了无效响应")
        self.device_code = str(body.get("device_code") or "")
        self.user_code = str(body.get("user_code") or "")
        self.verification_uri = str(
            body.get("verification_uri_complete") or body.get("verification_uri") or "")
        if not (self.device_code and self.user_code and self.verification_uri):
            raise MinimaxCredentialError("MiniMax 授权响应缺少必要字段")
        self.expires_in = max(1, int(body.get("expires_in") or 300))
        self.interval = max(1, int(body.get("interval") or 5))
        self.deadline = time.time() + self.expires_in

    @property
    def expired(self) -> bool:
        return time.time() >= self.deadline

    def poll(self) -> dict | None:
        """轮询一次。返回 token 字典（含 accessToken/refreshToken），未完成返回 None。"""
        if self.expired:
            raise MinimaxCredentialError("MiniMax 授权已过期，请重新发起")
        try:
            resp = self._client.post(OAUTH_TOKEN_ENDPOINT, data={
                "grant_type": DEVICE_GRANT_TYPE,
                "device_code": self.device_code,
                "client_id": OAUTH_CLIENT_ID,
                "code_verifier": self.verifier,
            })
        except Exception:
            return None
        try:
            body = resp.json()
        except Exception:
            return None
        if isinstance(body, dict) and body.get("error") == "authorization_pending":
            return None
        if isinstance(body, dict) and body.get("error") == "slow_down":
            self.interval += 5
            return None
        if resp.status_code >= 400 or not isinstance(body, dict):
            raise MinimaxCredentialError("MiniMax 授权失败，请重新发起")
        access = body.get("access_token")
        refresh = body.get("refresh_token")
        if not access or not refresh:
            raise MinimaxCredentialError("MiniMax 授权未返回完整凭据")
        expires_in = int(body.get("expires_in") or 3600)
        return {
            "accessToken": str(access),
            "refreshToken": str(refresh),
            "expiresAtMs": time.time() * 1000 + expires_in * 1000,
            "clientId": OAUTH_CLIENT_ID,
            "scopes": [OAUTH_SCOPE],
            "audience": OAUTH_AUDIENCE,
        }

    def close(self) -> None:
        self._client.close()


def _redact(text: object, limit: int = 400) -> str:
    """截断响应文本并抹掉可能的 token（debug/日志用）。"""
    out = str(text)[:limit]
    for marker in ("mmoat_", "mmort_"):
        start = 0
        while True:
            idx = out.find(marker, start)
            if idx < 0:
                break
            end = idx + len(marker)
            while end < len(out) and (out[end].isalnum() or out[end] in "-_"):
                end += 1
            out = out[:idx] + marker + "***" + out[end:]
            start = idx + len(marker) + 3
    return out


def _signed_request(path: str, token: str, method: str = "GET",
                    body: str = "", query: dict | None = None,
                    timeout: float = 20.0) -> tuple[int, dict]:
    """按 MiniMax 客户端签名协议发请求，返回 (http_code, json_dict)。"""
    ms = int(time.time() * 1000)
    sec = ms // 1000
    params = [
        ("device_platform", "web"), ("biz_id", "3"), ("app_id", "3001"),
        ("version_code", "22201"), ("unix", str(ms)), ("timezone_offset", "28800"),
        ("is_desktop", "1"), ("desktop_version", DESKTOP_VERSION),
        ("sys_language", "zh"), ("lang", "zh"),
        ("uuid", "null"), ("device_id", "48372915"), ("os_name", "macOS"),
        ("browser_name", "Chrome"), ("browser_language", "zh-CN"),
        ("browser_platform", "MacIntel"), ("user_id", "0"),
        ("op_ticket", "undefined"), ("screen_width", "1512"), ("screen_height", "982"),
        ("client", "desktop"),
        ("unix", str(ms)), ("token", token),
    ]
    full = f"{path}?{urllib.parse.urlencode(params)}"
    yy = hashlib.md5((
        f"{urllib.parse.quote(full)}_{body}"
        f"{hashlib.md5(str(ms).encode()).hexdigest()}ooui"
    ).encode()).hexdigest()
    xsig = hashlib.md5(f"{sec}{_SIGN_SALT}{body}".encode()).hexdigest()
    headers = {
        "Content-Type": "application/json",
        "x-timestamp": str(sec), "x-signature": xsig, "yy": yy,
        "Origin": API_BASE, "Referer": API_BASE + "/",
        "Accept": "application/json, text/plain, */*",
        "Authorization": "Bearer " + token,
        "User-Agent": (
            "MiniMaxAgent Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            f"MiniMax/{DESKTOP_VERSION} Chrome/148.0.7778.280 Safari/537.36"
        ),
    }
    try:
        with httpx.Client(timeout=timeout) as client:
            if method.upper() == "POST":
                resp = client.post(API_BASE + full, headers=headers,
                                   content=body.encode())
            else:
                resp = client.get(API_BASE + full, headers=headers)
    except Exception:
        return -1, {"error": "network"}
    if resp.status_code >= 500:
        return resp.status_code, {}
    try:
        data = resp.json()
    except Exception:
        data = {}
    return resp.status_code, data if isinstance(data, dict) else {}


