"""Regression tests: proxy/direct fallback in desktop.runtime.open_url."""
import unittest
from unittest.mock import MagicMock, patch

from desktop import runtime


class _Body:
    def __init__(self, payload=b"ok"):
        self.payload = payload

    def read(self, size=-1):
        return self.payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class UpdateProxyFallbackTests(unittest.TestCase):
    def test_open_url_prefers_proxy_for_loopback_hosts(self):
        import socket
        import urllib.request

        response = _Body()
        request = urllib.request.Request("https://release-assets.githubusercontent.com/x")
        proxy = MagicMock(return_value=response)
        infos = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]
        with patch.object(runtime.socket, "getaddrinfo", return_value=infos), \
             patch.object(runtime.urllib.request, "getproxies", return_value={"https": "http://p"}), \
             patch.object(runtime.urllib.request, "urlopen", proxy), \
             patch.object(runtime.urllib.request, "build_opener") as build:
            with runtime.open_url(request, start_direct=True) as got:
                self.assertIs(got, response)
        proxy.assert_called_once()
        build.assert_not_called()

    def test_open_url_keeps_direct_first_for_normal_host(self):
        import urllib.request

        response = _Body()
        direct = MagicMock()
        direct.open.return_value = response
        with patch.object(runtime, "_loopback_host", return_value=False), \
             patch.object(runtime.urllib.request, "urlopen") as urlopen, \
             patch.object(runtime.urllib.request, "build_opener", return_value=direct):
            with runtime.open_url(urllib.request.Request("https://github.com/x"),
                                  start_direct=True) as got:
                self.assertIs(got, response)
        urlopen.assert_not_called()
        direct.open.assert_called_once()


if __name__ == "__main__":
    unittest.main()
