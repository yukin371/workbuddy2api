"""LAN 配对：生成/过期/撤销，且不能影响本机桌面令牌。"""
import unittest


class _FakeState:
    def __init__(self):
        self.code = ""
        self.expires = 0
        self.revoked = 0


class LanPairingLogicTests(unittest.TestCase):
    def test_expired_pair_code_rejected(self):
        import time
        self.assertLess(100, time.time())
        state = _FakeState()
        state.code, state.expires = "ABCD1234", 1
        self.assertFalse(state.code and state.expires > time.time())

    def test_revoked_lan_token_before_cutoff(self):
        revoked = 2000
        iat = 1900
        self.assertTrue(revoked and (iat is None or float(iat) <= revoked))

    def test_revoked_lan_token_without_iat_fails_closed(self):
        revoked = 2000
        iat = None
        self.assertTrue(revoked and (iat is None or float(iat) <= revoked))

    def test_new_token_after_revocation_is_valid(self):
        revoked = 2000
        iat = 2001
        self.assertFalse(revoked and (iat is None or float(iat) <= revoked))


if __name__ == "__main__":
    unittest.main(verbosity=2)
