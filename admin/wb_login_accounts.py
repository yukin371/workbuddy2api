"""OneID 第 8 步：用已校验的手机号换 OneID 授权码（含新手机号自动建号）。

为什么单独拆出来
================
`wb_login` 的旧实现只用 `GET /v1/auth/accounts` 取 `code`；拿不到时拿占位
`account_id="codebuddy@"` 去调 `select_account`。但从未注册过 WorkBuddy 的
新手机号在 OneID 下根本没有个人账号，accounts 不会返回 `code`，占位 id 被
上游拒绝并回一句“账号已被管理员封禁”—— 用户看到的就是一句莫名其妙的封禁。

官方独立登录页对“无个人账号”的手机号走的是另一条路：
`POST /authz/v1/authn/accounts`（`account_type=2` 个人版，`app=codebuddy`，
带同一个 `state_token`）自动创建个人账号，然后继续授权。

本模块负责第 8 步的完整编排：
  1. `GET /v1/auth/accounts` 一次；已有账号且直接给了 `code` → 完工；
  2. 没有 `code` 且没有账号 → 自动创建个人账号，再取 `code`；
  3. 有账号但没有 `code` → 用账号列表里的真实 `id` 选号换 `code`；
  4. 上游明确报错（封禁 / 停用 / 流程过期）→ 如实转达，不再用占位 id 重试。
"""
from __future__ import annotations

import logging

_logger = logging.getLogger("admin.wb_login")

OAUTH2 = "https://oauth2.account.tencent.com"
APP = "codebuddy"
#: OneID 账号类型：2 = 个人版（1 = 企业版）。
PERSONAL_ACCOUNT_TYPE = 2

#: 上游「账号被封禁 / 被停用」错误码。
_BLOCK_CODES = {"E0010344", "E0010035"}


class AccountFlowError(Exception):
    """第 8 步的可预期失败；由 wb_login 转成 WbLoginError 抛给路由层。"""

    def __init__(self, message: str, *, step: str = "sms_accounts",
                 reason: str = "", upstream=None):
        super().__init__(message)
        self.message = message
        self.step = step
        self.reason = reason
        self.upstream = upstream


def _json(resp) -> dict:
    try:
        obj = resp.json()
    except Exception:
        raise AccountFlowError("上游返回不是 JSON（可能被风控拦截）",
                               upstream=getattr(resp, "text", "")[:200]) from None
    return obj if isinstance(obj, dict) else {}


def _extract_code(obj: dict) -> str:
    """从上游响应里取 OneID 授权 code（顶层或 data 内）。"""
    if not isinstance(obj, dict):
        return ""
    for source in (obj, obj.get("data") if isinstance(obj.get("data"), dict) else {}):
        code = source.get("code")
        if isinstance(code, str) and code:
            return code
    return ""


def _error(obj: dict, default: str, *, step: str = "sms_accounts") -> AccountFlowError:
    """把 OneID 的 `{errCode, errMessage}` 转成面向用户的错误。"""
    code = str(obj.get("errCode") or "")
    raw = str(obj.get("errMessage") or "").strip()
    if code in _BLOCK_CODES:
        body = raw if any(w in raw for w in ("封禁", "停用")) else (
            f"该手机号对应的 WorkBuddy 账号已被限制：{raw}" if raw
            else "该手机号对应的 WorkBuddy 账号已被封禁或停用")
        tail = f"{body}（{code}）。这是上游账号状态，不是本服务的本地封禁；"
        return AccountFlowError(tail + "请更换手机号，或用官方客户端联系管理员申诉",
                                step=step, reason="account_blocked", upstream=obj)
    if code == "E0010072":
        return AccountFlowError("登录流程已过期，请重新获取验证码后再试",
                                step=step, reason="session_expired", upstream=obj)
    text = raw or default
    if code and code not in text:
        text = f"{text}（{code}）"
    return AccountFlowError(text, step=step, upstream=obj)


def _get_accounts(sess) -> dict:
    resp = sess.client.get(
        f"{OAUTH2}/v1/auth/accounts",
        params={"state_token": sess.sms_state_token},
        headers=sess._headers())
    obj = _json(resp)
    if obj.get("errCode"):
        _logger.warning("wb_login: accounts 返回 %s %s",
                        obj.get("errCode"), str(obj.get("errMessage") or "")[:160])
        raise _error(obj, "获取账号列表失败")
    return obj


def _accounts(obj: dict) -> list[dict]:
    return [a for a in (obj.get("accounts") or []) if isinstance(a, dict)]


def _create_personal_account(sess) -> str:
    """新手机号：按官方独立登录页的流程自动创建个人账号并换出授权码。"""
    resp = sess.client.post(
        f"{OAUTH2}/authz/v1/authn/accounts",
        json={"account_type": PERSONAL_ACCOUNT_TYPE, "app": APP,
              "state_token": sess.sms_state_token},
        headers=sess._headers({"Content-Type": "application/json",
                               "X-TOA-LANG": "zh-CN"}))
    obj = _json(resp)
    if obj.get("errCode"):
        code = str(obj.get("errCode"))
        # 手机号其实已有账号（例如另一端刚注册完）：转去正常取码，不算失败
        if code == "E0010061":
            return _refetch_code(sess)
        _logger.warning("wb_login: 自动创建个人账号失败 %s %s",
                        code, str(obj.get("errMessage") or "")[:160])
        raise _error(obj, "创建个人账号失败", step="account_create")
    token = obj.get("state_token")
    if isinstance(token, str) and token:
        sess.sms_state_token = token
    out = _extract_code(obj)
    if out:
        return out
    # 建号接口只回会话不回 code 时，用（新的）state_token 再取一次账号列表。
    return _refetch_code(sess)


def _refetch_code(sess) -> str:
    obj = _get_accounts(sess)
    code = _extract_code(obj)
    if code:
        return code
    accounts = _accounts(obj)
    if accounts:
        return _select_account(sess, accounts, obj)
    return ""


def _select_account(sess, accounts: list[dict], obj: dict) -> str:
    """账号列表里选一个真实账号换授权码（个人版优先）。"""
    target = next((a for a in accounts if str(a.get("type") or "") == "2"),
                  accounts[0])
    account_id = str(target.get("id") or "")
    if not account_id:
        raise AccountFlowError("账号列表缺少账号 ID", step="account_select",
                               upstream=obj)
    resp = sess.client.post(
        f"{OAUTH2}/v1/auth/select_account",
        json={"state_token": sess.sms_state_token, "account_id": account_id},
        headers=sess._headers({"Content-Type": "application/json",
                               "X-TOA-LANG": "zh-CN"}))
    res = _json(resp)
    if res.get("errCode"):
        raise _error(res, str(obj.get("errMessage") or "账号选择失败"),
                     step="account_select")
    return _extract_code(res)


def fetch_authorization_code(sess) -> str:
    """第 8 步：返回 OneID 授权 code；新手机号会自动创建个人账号。"""
    obj = _get_accounts(sess)
    accounts = _accounts(obj)
    code = _extract_code(obj)
    if not code and not accounts:
        _logger.info("wb_login: 手机号无 WorkBuddy 个人账号，走自动创建 sid=%s",
                     sess.sid[:8])
        code = _create_personal_account(sess)
    elif not code and accounts:
        code = _select_account(sess, accounts, obj)
    if not code:
        raise AccountFlowError("未能取得 OneID 授权码（上游可能已调整登录流程）",
                               step="account_select", upstream=obj)
    return code
