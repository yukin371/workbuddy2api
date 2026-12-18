"""登录收尾：为新凭证完成 WorkBuddy 云账号注册并补齐账号信息。

现象：新手机号经 OneID 建号、换到 plugin 凭证后，
`GET /v2/plugin/accounts` 返回 403（APISIX 的 HTML 错误页），
登录在「拉账号信息」一步失败。
原因：OneID 个人账号只是统一账号，WorkBuddy 云侧还没有它的用户记录。
官方网页端在拿到登录态后会调用 `GET /auth-v2/realms/copilot/user/register`
（`Authorization: Bearer <accessToken>`）建档；之后账号接口才正常返回。

本模块只做三件事，全部失败时返回空结构而不抛错，由调用方决定如何提示：
  1. `register_cloud_account`：云账号注册（新号建档；老号返回 already_registered）；
  2. `fetch_plugin_account`：拉取插件账号信息（uid / 昵称 / 手机号）；
  3. `fetch_console_account`：兜底从 `/console/accounts` 取个人账号基础信息。
"""
from __future__ import annotations

import logging
import urllib.parse

log = logging.getLogger("admin.wb_login")

REGISTER_PATH = "/auth-v2/realms/copilot/user/register"
PLUGIN_ACCOUNTS_PATH = "/v2/plugin/accounts"
CONSOLE_ACCOUNTS_PATH = "/console/accounts"


def _json(resp) -> dict | None:
    try:
        obj = resp.json()
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _domain(credential: dict, host: str) -> str:
    return str(credential.get("domain") or urllib.parse.urlparse(host).netloc)


def _auth_headers(headers_fn, credential: dict, host: str, extra: dict | None = None) -> dict:
    h = {
        "Authorization": "Bearer " + str(credential.get("accessToken") or ""),
        "X-Domain": _domain(credential, host),
    }
    h.update(extra or {})
    return headers_fn(h)


def register_cloud_account(client, credential: dict, host: str, headers_fn) -> dict:
    """用新凭证在 WorkBuddy 云侧建档（幂等；老账号返回 already_registered）。"""
    try:
        r = client.get(host + REGISTER_PATH,
                       headers=_auth_headers(headers_fn, credential, host))
    except Exception as exc:
        log.warning("wb_login: 云账号注册请求失败：%s", exc)
        return {"ok": False, "status": 0, "error": str(exc), "body": None}
    obj = _json(r) or {}
    code = obj.get("code")
    ok = r.status_code < 400 and code in (0, 200, None)
    state = str(obj.get("state") or "")
    msg = str(obj.get("msg") or obj.get("error_description") or obj.get("error") or "")
    if ok:
        log.info("wb_login: 云账号注册完成 status=%s state=%s msg=%s",
                 r.status_code, state or "-", msg or "-")
    else:
        log.warning("wb_login: 云账号注册未成功 status=%s body=%s",
                    r.status_code, r.text[:200])
    return {"ok": ok, "status": r.status_code, "state": state,
            "message": msg, "body": obj or None}


def fetch_plugin_account(client, credential: dict, host: str, headers_fn) -> dict:
    """`GET /v2/plugin/accounts`：403/非 JSON/业务失败都返回 `{}`（不炸登录流程）。"""
    headers = _auth_headers(headers_fn, credential, host, {
        "X-No-User-Id": "true",
        "X-No-Enterprise-Id": "true",
        "X-No-Department-Info": "true",
    })
    try:
        r = client.get(host + PLUGIN_ACCOUNTS_PATH, headers=headers)
    except Exception as exc:
        log.warning("wb_login: 拉取账号信息失败：%s", exc)
        return {}
    obj = _json(r)
    if obj is None:
        log.warning("wb_login: 账号接口返回非 JSON status=%s body=%s",
                    r.status_code, r.text[:120])
        return {}
    if obj.get("code") not in (0, None):
        log.warning("wb_login: 账号接口返回 code=%s msg=%s",
                    obj.get("code"), obj.get("msg"))
        return {}
    accounts = (obj.get("data") or {}).get("accounts") or []
    return accounts[0] if accounts else {}


def fetch_console_account(client, credential: dict, host: str, headers_fn) -> dict:
    """兜底：`GET /console/accounts` 取个人账号（uid / uin / 昵称 / 手机号）。"""
    try:
        r = client.get(host + CONSOLE_ACCOUNTS_PATH,
                       headers=_auth_headers(headers_fn, credential, host))
    except Exception as exc:
        log.warning("wb_login: 拉取控制台账号列表失败：%s", exc)
        return {}
    obj = _json(r) or {}
    accounts = (obj.get("data") or {}).get("accounts") or []
    personal = [a for a in accounts
                if str(a.get("type") or "").lower() in ("personal", "2")]
    return (personal or accounts or [{}])[0]
