"""登录收尾：为新凭证完成 WorkBuddy 云账号注册并补齐账号信息。

现象：新手机号经 OneID 建号、换到 plugin 凭证后，
`GET /v2/plugin/accounts` 返回 403 `code=10000 enterprise not found`（新号不再有旧版企业记录），
登录在「拉账号信息」一步失败。
原因：OneID 个人账号只是统一账号，WorkBuddy 云侧还没有它的用户记录。
官方网页端在拿到登录态后会调用 `GET /auth-v2/realms/copilot/user/register`
（`Authorization: Bearer <accessToken>`）建档；之后 `accounts/list` 才返回账号。

WorkBuddy 5.13+ 客户端改用 `/auth-v2/realms/copilot/accounts/list` 获取账号，
本模块按新接口优先、旧接口兜底的顺序取 uid / 昵称：
  1. `register_cloud_account`：云账号注册（新号建档；老号返回 already_registered）；
  2. `fetch_auth_list_account`：5.13+ 账号列表（含 uid / enterpriseId / member 资料）；
  3. `fetch_plugin_account`：旧 `/v2/plugin/accounts` 兜底；
  4. `fetch_console_account`：最后兜底 `/console/accounts`。
"""
from __future__ import annotations

import logging
import socket
import urllib.parse

log = logging.getLogger("admin.wb_login")


def login_device_headers() -> dict:
    """与官方桌面端一致的登录设备头（X-Device-Id 等）。

    官方在 `/auth/state` 与 `/signin/*/login` 上附带本机 `~/.workbuddy/device-id`：
    签发的桌面令牌里的 `device_id` 声明就来自它。缺这些头拿到的是无设备绑定
    的网页/无主会话，数据面一用就容易被官方判为盗用并吊销整组会话。
    """
    try:
        from wb_auth_storage import client_config_dir
        dev = (client_config_dir() / "device-id").read_text(encoding="utf-8").strip()
    except Exception:
        dev = ""
    if not dev:
        return {}
    h = {"X-Device-Id": dev, "X-Channel-Device-Id": dev}
    try:
        name = socket.gethostname().strip()
        if name:
            h["X-Device-Name"] = urllib.parse.quote("".join(list(name)[:64]), safe="")
    except Exception:
        pass
    return h

REGISTER_PATH = "/auth-v2/realms/copilot/user/register"
AUTH_ACCOUNTS_LIST_PATH = "/auth-v2/realms/copilot/accounts/list"
SWITCH_COMMIT_PATH = "/auth-v2/realms/copilot/signin/switch/commit"
LOGIN_ENTERPRISE_PATH = "/console/login/enterprise"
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


def login_enterprise(client, state: str, host: str, headers_fn,
                     platform: str = "workbuddy",
                     enterprise_id: str = "") -> dict:
    """POST `/console/login/enterprise[/{id}]?state=` 绑定个人/企业上下文。

    官方 Web 账号列表 `/console/accounts` 对个人账号不给 enterpriseId，
    因此路径不带 id、随后 switch 传 `{}`；企业账号才带真实企业 id。
    """
    extra = {"X-Domain": urllib.parse.urlparse(host).netloc,
             "X-Product-Code": platform}
    try:
        from admin.turing_token import get_device_token
        token = get_device_token()
        if token:
            extra["X-Device-Token"] = token
    except Exception:
        pass
    path = LOGIN_ENTERPRISE_PATH + (f"/{enterprise_id}" if enterprise_id else "")
    try:
        r = client.post(host + path,
                        params={"state": state}, headers=headers_fn(extra),
                        follow_redirects=True)
    except Exception as exc:
        log.warning("wb_login: 绑定账号上下文请求失败：%s", exc)
        return {"ok": False, "status": 0, "error": str(exc), "body": None}
    parsed = _json(r)
    obj = parsed or {}
    code = obj.get("code")
    ok = parsed is not None and r.status_code < 400 and code in (0, None)
    msg = str(obj.get("msg") or obj.get("error") or "")
    if not ok:
        log.warning("wb_login: 绑定账号上下文未成功 status=%s body=%s",
                    r.status_code, r.text[:200])
        return {"ok": False, "status": r.status_code, "code": code,
                "message": msg, "body": obj or None}
    return switch_login_account(client, host, headers_fn, enterprise_id=enterprise_id)


def switch_login_account(client, host: str, headers_fn,
                         enterprise_id: str = "") -> dict:
    """POST `/console/account/switch`：把 console 会话切到目标账号/企业上下文。

    只调 `/console/login/enterprise` 拿到的仍是 `token_source=oneid_login`
    令牌；官方网页在选账号后会再切一次会话，令牌才是
    `token_source=enterprise_switch`，新版账号接口才不再报 10000。
    """
    domain = urllib.parse.urlparse(host).netloc
    body = {"target_enterprise_id": enterprise_id} if enterprise_id else {}
    headers = headers_fn({"Content-Type": "application/json", "X-Domain": domain})
    try:
        r = client.post(host + "/console/account/switch", json=body, headers=headers)
    except Exception as exc:
        log.warning("wb_login: 切换账号上下文请求失败：%s", exc)
        return {"ok": False, "status": 0, "error": str(exc), "body": None}
    obj = _json(r) or {}
    data = obj.get("data") if isinstance(obj.get("data"), dict) else {}
    ok = (r.status_code < 400 and obj.get("code") in (0, None)
          and data.get("switched") is True)
    if not ok:
        log.warning("wb_login: 切换账号上下文未成功 status=%s body=%s",
                    r.status_code, r.text[:200])
    return {"ok": ok, "status": r.status_code, "code": obj.get("code"),
            "message": str(obj.get("msg") or ""), "body": obj or None}


def switch_commit_account(client, credential: dict, account: dict, host: str,
                          headers_fn) -> dict:
    """POST `/auth-v2/realms/copilot/signin/switch/commit` 升级登录令牌。

    signin/finalize 直接发的只是 `token_source=oneid_login`、`terminal_type=web`
    的「网页未选账号」令牌；官方桌面端选完账号后会再 commit 一次，换到
    `token_source=enterprise_switch` 的正式会话。缺少这一步时令牌在网页侧
    看似可用，但用于桌面端数据面会被官方判定异常并吊销。
    """
    uid = str(account.get("uid") or "")
    if not uid:
        return {"ok": False, "status": 0, "message": "缺少 uid，无法切换账号"}
    ent = str(account.get("enterpriseId") or "")
    if ent == "personal":
        ent = ""
    # 官方 switchTo 的 commit body 只有 uid/enterprise_id/response_type，
    # 不带 session_state：带一个不匹配的 session_state 会让上游原样返回旧令牌。
    body: dict = {"uid": uid, "enterprise_id": ent, "response_type": "token"}
    headers = _auth_headers(headers_fn, credential, host,
                            {"Content-Type": "application/json"})
    try:
        r = client.post(host + SWITCH_COMMIT_PATH, json=body, headers=headers)
    except Exception as exc:
        log.warning("wb_login: 切换账号会话请求失败：%s", exc)
        return {"ok": False, "status": 0, "message": str(exc), "body": None}
    obj = _json(r) or {}
    access = str(obj.get("access_token") or "")
    refresh = str(obj.get("refresh_token") or "")
    ok = r.status_code < 400 and bool(access and refresh)
    if not ok:
        log.warning("wb_login: 切换账号会话未成功 status=%s body=%s",
                    r.status_code, r.text[:200])
        return {"ok": False, "status": r.status_code,
                "message": str(obj.get("error_description") or obj.get("error")
                               or obj.get("msg") or ""),
                "body": obj or None}
    tokens = {
        "accessToken": access,
        "refreshToken": refresh,
        "expiresIn": int(obj.get("expires_in") or 0),
        "refreshExpiresIn": int(obj.get("refresh_expires_in") or 0),
        "tokenType": str(obj.get("token_type") or "Bearer"),
        "enterpriseId": "" if str(obj.get("enterprise_id") or "") in ("", "personal")
                        else str(obj.get("enterprise_id")),
    }
    if obj.get("domain"):
        tokens["domain"] = str(obj["domain"])
    log.info("wb_login: 账号会话已切换（switch/commit）")
    return {"ok": True, "status": r.status_code, "tokens": tokens}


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


def account_from_auth_list(data: dict) -> dict:
    """把 5.13+ `/accounts/list` 的 data 归一成旧账号 dict（含 uid/昵称）。"""
    if not isinstance(data, dict):
        return {}
    rows = [a for a in (data.get("accounts") or [])
            if isinstance(a, dict) and str(a.get("uid") or "").strip()]
    if not rows:
        return {}
    current = data.get("current") if isinstance(data.get("current"), dict) else {}
    cur_uid = str(current.get("uid") or "")
    acc = next((a for a in rows if str(a.get("uid")) == cur_uid), rows[0])
    ent = acc.get("enterprise") if isinstance(acc.get("enterprise"), dict) else {}
    member = acc.get("member") if isinstance(acc.get("member"), dict) else {}
    wb = acc.get("wb") if isinstance(acc.get("wb"), dict) else {}
    enterprise_id = str(acc.get("enterpriseId") or "")
    personal = (str(acc.get("accountType") or "").lower() == "personal"
                or enterprise_id == "personal")
    oneid = str(ent.get("oneidAccountId") or "")
    return {
        "uid": str(acc.get("uid")),
        "nickname": str(member.get("name") or ent.get("name") or "").strip(),
        "avatarUrl": str(member.get("avatar") or ent.get("logoUrl") or ""),
        "uin": "",
        "type": "personal" if personal else "enterprise",
        "accountType": "personal" if personal else str(acc.get("accountType") or "enterprise"),
        "enterpriseId": "" if personal or enterprise_id == "personal" else enterprise_id,
        "enterpriseName": "" if personal else str(ent.get("name") or ""),
        "oneidAccountId": "" if oneid == "personal" else oneid,
        "uniqueUserId": str(member.get("unionKey") or ""),
        "pluginEnabled": bool(wb.get("pluginEnabled", True)),
        "isCreator": bool(wb.get("isCreator", False)),
        "isAdmin": bool(wb.get("isAdmin", False)),
        "isCurrentOneIdPersonal": personal,
        "isFirstLogin": False,
        "sso": {"domain": "", "domainModifiedTimes": 0},
        "deployStatus": {"statusCode": 0, "statusMsg": "", "detailMsg": ""},
    }


def fetch_auth_list_account(client, credential: dict, host: str, headers_fn) -> dict:
    """5.13+ `GET /auth-v2/realms/copilot/accounts/list`（失败返回 {}）。"""
    headers = _auth_headers(headers_fn, credential, host, {
        "Accept": "application/json, text/plain, */*",
        "X-No-User-Id": "true",
        "X-No-Enterprise-Id": "true",
        "X-No-Department-Info": "true",
    })
    try:
        r = client.get(host + AUTH_ACCOUNTS_LIST_PATH, headers=headers)
    except Exception as exc:
        log.warning("wb_login: 拉取新版账号列表失败：%s", exc)
        return {}
    obj = _json(r)
    if obj is None:
        log.warning("wb_login: 新版账号列表返回非 JSON status=%s body=%s",
                    r.status_code, r.text[:120])
        return {}
    if r.status_code >= 400 or obj.get("code") not in (0, None):
        log.warning("wb_login: 新版账号列表返回 status=%s code=%s msg=%s",
                    r.status_code, obj.get("code"), obj.get("msg"))
        return {}
    return account_from_auth_list(obj.get("data") or {})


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


def fetch_best_account(client, credential: dict, host: str, headers_fn) -> dict:
    """按新版账号列表 → 旧 plugin 接口 → console 接口顺序取第一个有 uid 的账号。"""
    for fetch in (fetch_auth_list_account, fetch_plugin_account, fetch_console_account):
        account = fetch(client, credential, host, headers_fn)
        if account.get("uid"):
            return account
    return {}
