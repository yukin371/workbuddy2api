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

from admin import wb_login_accounts as flow  # noqa: E402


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


class SourceGuardTests(unittest.TestCase):
    def test_no_placeholder_account_id_remains(self):
        source = (ROOT / "admin" / "wb_login.py").read_text(encoding="utf-8")
        self.assertNotIn("codebuddy@", source)
        self.assertIn("fetch_authorization_code", source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
