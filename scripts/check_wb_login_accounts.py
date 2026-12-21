"""Regression checks for OneID step-8 account resolution (new phones must auto-register).

Run: python scripts/check_wb_login_accounts.py
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from types import SimpleNamespace
from unittest import mock

from admin import wb_login, wb_login_accounts as flow  # noqa: E402


class FakeResponse:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status
        self.text = json.dumps(payload, ensure_ascii=False)

    def json(self):
        return self._payload


class FakeClient:
    """Route by (method, path-suffix) and record every request."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def _do(self, method, url, **kw):
        path = "/" + url.split("://", 1)[1].split("/", 1)[1]
        self.calls.append((method, path, kw))
        for (m, suffix), reply in self.routes.items():
            if m == method and path.endswith(suffix):
                return FakeResponse(*reply) if isinstance(reply, tuple) else FakeResponse(reply)
        raise AssertionError(f"unexpected upstream call {method} {path}")

    def get(self, url, **kw):
        return self._do("GET", url, **kw)

    def post(self, url, **kw):
        return self._do("POST", url, **kw)


class FakeSession:
    def __init__(self, routes):
        self.client = FakeClient(routes)
        self.sid = "a" * 32
        self.sms_state_token = "tok-1"

    def _headers(self, extra=None, referer=None):
        return dict(extra or {})


class AccountFlowTests(unittest.TestCase):
    def test_existing_account_code_needs_no_extra_calls(self):
        sess = FakeSession({("GET", "/v1/auth/accounts"): {"code": "auth-code", "accounts": [{"id": "u1"}]}})
        self.assertEqual(flow.fetch_authorization_code(sess), "auth-code")
        self.assertEqual([c[0] for c in sess.client.calls], ["GET"])

    def test_new_phone_auto_creates_personal_account(self):
        sess = FakeSession({
            ("GET", "/v1/auth/accounts"): {"accounts": []},
            ("POST", "/authz/v1/authn/accounts"): {"code": "new-code", "state_token": "tok-2"},
        })
        self.assertEqual(flow.fetch_authorization_code(sess), "new-code")
        method, path, kw = sess.client.calls[-1]
        self.assertEqual((method, path), ("POST", "/authz/v1/authn/accounts"))
        self.assertEqual(kw["json"], {"account_type": 2, "app": "codebuddy",
                                      "state_token": "tok-1"})
        self.assertEqual(sess.sms_state_token, "tok-2")

    def test_create_without_code_refetches_with_new_token(self):
        sess = FakeSession({
            ("GET", "/v1/auth/accounts"): {"accounts": []},
            ("POST", "/authz/v1/authn/accounts"): {"state_token": "tok-2"},
        })
        # 第二次 GET 需要按调用次序返回不同响应：手动打补丁
        calls = {"n": 0}
        original_get = sess.client.get

        def get(url, **kw):
            calls["n"] += 1
            if calls["n"] == 1:
                return FakeResponse({"accounts": []})
            self.assertEqual(kw["params"]["state_token"], "tok-2")
            return FakeResponse({"code": "after-create"})

        sess.client.get = get
        self.assertEqual(flow.fetch_authorization_code(sess), "after-create")
        self.assertEqual(calls["n"], 2)

    def test_real_account_id_used_when_list_has_no_code(self):
        sess = FakeSession({
            ("GET", "/v1/auth/accounts"): {"accounts": [
                {"id": "ent-1", "type": 1}, {"id": "per-2", "type": 2}]},
            ("POST", "/v1/auth/select_account"): {"code": "picked"},
        })
        self.assertEqual(flow.fetch_authorization_code(sess), "picked")
        payload = sess.client.calls[-1][2]["json"]
        self.assertEqual(payload["account_id"], "per-2")
        self.assertNotIn("codebuddy@", json.dumps(payload))

    def test_banned_upstream_error_is_surfaced_as_blocked(self):
        sess = FakeSession({("GET", "/v1/auth/accounts"): (
            {"errCode": "E0010344", "errMessage": "账号已被管理员封禁"}, 400)})
        with self.assertRaises(flow.AccountFlowError) as ctx:
            flow.fetch_authorization_code(sess)
        self.assertEqual(ctx.exception.reason, "account_blocked")
        self.assertIn("封禁", ctx.exception.message)
        self.assertIn("E0010344", ctx.exception.message)
        # 上游明确报错时不应再调 select_account 用占位 id 重试
        self.assertEqual(len(sess.client.calls), 1)

    def test_expired_token_has_clear_retry_message(self):
        sess = FakeSession({("GET", "/v1/auth/accounts"): (
            {"errCode": "E0010072", "errMessage": "无效的token"}, 400)})
        with self.assertRaises(flow.AccountFlowError) as ctx:
            flow.fetch_authorization_code(sess)
        self.assertEqual(ctx.exception.reason, "session_expired")
        self.assertIn("重新获取验证码", ctx.exception.message)


class SigninFlowTests(unittest.TestCase):
    def test_new_signin_flow_exchanges_code_and_finalizes_tokens(self):
        calls = []

        class Client:
            def get(self, url, **kw):
                path = "/" + url.split("://", 1)[1].split("/", 1)[1]
                calls.append((path, kw.get("params")))
                if path.endswith("/signin/phone/login"):
                    return FakeResponse({"session_state": "ss-1", "request_id": "r1"})
                if path.endswith("/signin/oneid/exchange"):
                    return FakeResponse({"status": "ready_to_login", "ticket": "tk-1"})
                if path.endswith("/signin/finalize"):
                    return FakeResponse({
                        "status": "ready_to_login", "access_token": "access-1",
                        "refresh_token": "refresh-1", "expires_in": 3600,
                        "refresh_expires_in": 7200, "token_type": "Bearer",
                        "domain": "www.workbuddy.cn", "enterprise_id": "personal"})
                raise AssertionError(path)

        sess = SimpleNamespace(plugin_state="st-1", client=Client(),
                               _headers=lambda extra=None, referer=None: dict(extra or {}))
        cred = wb_login._exchange_signin_tokens(sess, "oneid-code")
        self.assertEqual(cred["accessToken"], "access-1")
        self.assertEqual(cred["refreshToken"], "refresh-1")
        self.assertEqual(cred["enterpriseId"], "")
        self.assertEqual(cred["sessionState"], "ss-1")
        self.assertEqual([c[0] for c in calls], [
            "/auth-v2/realms/copilot/signin/phone/login",
            "/auth-v2/realms/copilot/signin/oneid/exchange",
            "/auth-v2/realms/copilot/signin/finalize",
        ])
        self.assertEqual(calls[0][1], {
            "platform": "app",
            "redirect_uri": "https://www.workbuddy.cn/login/signin-callback?platform=workbuddy",
            "state": "st-1"})
        self.assertEqual(calls[1][1], {"session_state": "ss-1", "code": "oneid-code"})
        self.assertEqual(calls[2][1], {"ticket": "tk-1", "response_type": "token",
                                       "session_state": "ss-1", "require_seat": "true"})

    def test_new_signin_flow_surfaces_upstream_error(self):
        class Client:
            def get(self, url, **kw):
                if url.endswith("/phone/login"):
                    return FakeResponse({"session_state": "ss-1"})
                return FakeResponse({"error": "invalid_grant",
                                     "error_description": "code expired"}, 400)

        sess = SimpleNamespace(plugin_state="st-1", client=Client(),
                               _headers=lambda extra=None, referer=None: dict(extra or {}))
        with self.assertRaises(wb_login.WbLoginError) as ctx:
            wb_login._exchange_signin_tokens(sess, "bad")
        self.assertEqual(ctx.exception.step, "signin_exchange")
        self.assertIn("code expired", ctx.exception.message)

    def test_second_verify_with_used_code_never_leaks_state_token(self):
        sess = SimpleNamespace(sms_verified=True, lock=None)
        with self.assertRaises(wb_login.WbLoginError) as ctx:
            wb_login._verify_sms_locked(sess, "123456")
        self.assertEqual(ctx.exception.reason, "session_expired")
        self.assertIn("重新获取验证码", ctx.exception.message)

    def test_verify_error_with_invalid_token_is_mapped(self):
        def post(url, **kw):
            return FakeResponse({"errCode": "E0010072", "errMessage": "无效的tokens!secret-value"}, 400)
        sess = SimpleNamespace(sms_verified=False, client=SimpleNamespace(post=post),
                               sms_state_token="tok", _headers=lambda *a, **k: {})
        with self.assertRaises(wb_login.WbLoginError) as ctx:
            wb_login._verify_sms_locked(sess, "123456")
        self.assertEqual(ctx.exception.reason, "session_expired")
        self.assertIn("重新获取验证码", ctx.exception.message)
        self.assertNotIn("secret-value", ctx.exception.message)


class CloudRegisterTests(unittest.TestCase):
    """新号登录收尾：先云注册，再拉账号信息（修复 /v2/plugin/accounts 403）。"""

    CRED = {"accessToken": "jwt.token.value", "domain": "www.workbuddy.cn"}

    def _session(self, routes):
        return FakeSession(routes)

    def _auth_list(self, uid):
        acct = {"uid": uid, "enterpriseId": "personal", "accountType": "personal",
                "enterprise": {"oneidAccountId": "personal", "name": "未知"},
                "member": {"name": "未知"}, "wb": {"pluginEnabled": True}}
        return {"code": 0, "data": {"current": {"uid": uid, "enterpriseId": "personal"},
                                    "accounts": [acct]}}

    def test_register_uses_bearer_and_domain(self):
        sess = self._session({("GET", "/auth-v2/realms/copilot/user/register"): (
            {"code": 200, "msg": "register success", "state": "registered"}, 200)})
        from admin import wb_login_cloud as cloud
        res = cloud.register_cloud_account(sess.client, self.CRED, wb_login.HOST, sess._headers)
        self.assertTrue(res["ok"])
        self.assertEqual(res["state"], "registered")
        _m, path, kw = sess.client.calls[-1]
        self.assertEqual(path, "/auth-v2/realms/copilot/user/register")
        self.assertEqual(kw["headers"]["Authorization"], "Bearer jwt.token.value")
        self.assertEqual(kw["headers"]["X-Domain"], "www.workbuddy.cn")

    def test_prepare_account_registers_before_fetching(self):
        register = ("GET", "/auth-v2/realms/copilot/user/register")
        sess = self._session({register: ({"code": 200, "state": "registered"}, 200),
                              ("GET", "/auth-v2/realms/copilot/accounts/list"): self._auth_list("uid-new")})
        sess.mobile = "18612343215"
        account = wb_login._prepare_account(sess, self.CRED)
        self.assertEqual((account["uid"], account["type"], account["enterpriseId"]),
                         ("uid-new", "personal", ""))
        self.assertEqual(account["phoneNumber"], "186****3215")
        paths = [c[1] for c in sess.client.calls]
        self.assertEqual(paths, ["/auth-v2/realms/copilot/user/register",
                                 "/auth-v2/realms/copilot/accounts/list"])

    def test_already_registered_new_account_uses_auth_account_list(self):
        # 复现截图错误：register already_registered + plugin 403 enterprise not found。
        def get(url, **kw):
            if url.endswith("/auth-v2/realms/copilot/user/register"):
                return FakeResponse({"code": 200, "msg": "register success",
                                     "state": "already_registered"})
            if url.endswith("/auth-v2/realms/copilot/accounts/list"):
                return FakeResponse(self._auth_list("uid-list"))
            if url.endswith("/v2/plugin/accounts"):
                return FakeResponse({"code": 10000, "msg": "enterprise not found"}, 403)
            raise AssertionError(url)

        sess = SimpleNamespace(client=SimpleNamespace(
            get=get, post=lambda *a, **k: None), mobile="186****3215",
            _headers=lambda extra=None, referer=None: dict(extra or {}))
        account = wb_login._prepare_account(sess, self.CRED)
        self.assertEqual(account["uid"], "uid-list")
        self.assertEqual(account["accountType"], "personal")

    def test_plugin_403_html_is_not_fatal_and_console_account_fills_in(self):
        class HtmlResponse(FakeResponse):
            def json(self):
                raise ValueError("not json")

        def get(url, **kw):
            if url.endswith("/v2/plugin/accounts"):
                return HtmlResponse({}, 403)
            if url.endswith("/auth-v2/realms/copilot/user/register"):
                return FakeResponse({"code": 200, "state": "registered"})
            if url.endswith("/auth-v2/realms/copilot/accounts/list"):
                return FakeResponse({"code": 10000, "msg": "enterprise not found"}, 403)
            if url.endswith("/console/accounts"):
                return FakeResponse({"code": 0, "data": {"accounts": [
                    {"uid": "uid-console", "nickname": "180****7513", "uin": "9",
                     "type": "personal"}]}})
            raise AssertionError(url)

        sess = SimpleNamespace(client=SimpleNamespace(get=get, post=lambda *a, **k: None),
                               _headers=lambda extra=None, referer=None: dict(extra or {}))
        account = wb_login._prepare_account(sess, self.CRED)
        self.assertEqual(account["uid"], "uid-console")

    def test_unregistered_account_gives_clear_error(self):
        class HtmlResponse(FakeResponse):
            def json(self):
                raise ValueError("not json")

        sess = SimpleNamespace(client=SimpleNamespace(get=None, post=lambda *a, **k: None),
                               _headers=lambda extra=None, referer=None: dict(extra or {}))
        def get(url, **kw):
            if url.endswith("/v2/plugin/accounts") or url.endswith("/console/accounts"):
                return HtmlResponse({}, 403)
            return FakeResponse({"code": 401, "msg": "missing Bearer token"}, 401)
        sess.client.get = get
        with self.assertRaises(wb_login.WbLoginError) as ctx:
            wb_login._prepare_account(sess, self.CRED)
        err = ctx.exception
        self.assertEqual(err.reason, "account_register_failed")
        self.assertIn("账号初始化未完成", err.message)
        self.assertIn("401", err.message)
        self.assertNotIn("jwt.token.value", err.message)


class SourceGuardTests(unittest.TestCase):
    def test_no_placeholder_account_id_remains(self):
        source = (ROOT / "admin" / "wb_login.py").read_text(encoding="utf-8")
        self.assertNotIn("codebuddy@", source)
        self.assertIn("fetch_authorization_code", source)
        self.assertIn("_prepare_account", source)
        self.assertIn("register_cloud_account", source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
