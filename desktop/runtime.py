"""Private, cached Node runtime. Python and all application dependencies are frozen."""
from __future__ import annotations

import hashlib
import os
import subprocess
import tempfile
import time
import socket
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

NODE_VERSION = "22.14.0"
NODE_ARCHIVE = f"node-v{NODE_VERSION}-win-x64.zip"
# Pinned from nodejs.org/dist/v22.14.0/SHASUMS256.txt; mirrors cannot change the binary.
NODE_SHA256 = "55b639295920b219bb2acbcfa00f90393a2789095b7323f79475c9f34795f217"
NODE_SOURCES = [f"https://npmmirror.com/mirrors/node/v{NODE_VERSION}/{NODE_ARCHIVE}",
                f"https://mirrors.huaweicloud.com/nodejs/v{NODE_VERSION}/{NODE_ARCHIVE}",
                f"https://nodejs.org/dist/v{NODE_VERSION}/{NODE_ARCHIVE}"]


def _connection_failure(exc) -> bool:
    reason = getattr(exc, "reason", exc)
    if isinstance(reason, (ConnectionError, TimeoutError)):
        return True
    if getattr(reason, "winerror", None) in (10051, 10054, 10060, 10061):
        return True
    message = str(reason).lower()
    return "tunnel connection failed" in message or "proxy" in message


def _loopback_host(url: str) -> bool:
    """True when the host resolves only to loopback, e.g. a hosts/DNS block.

    Local DNS filters often point GitHub redirect hosts such as
    release-assets.githubusercontent.com at 127.0.0.1/::1. A direct
    connection then fails with WinError 10061/timeout while the system proxy
    can still fetch the asset, so prefer the proxy for these hosts.
    """
    try:
        parsed = urllib.parse.urlsplit(url)
        host = parsed.hostname
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if not host:
            return False
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, ValueError):
        return False
    addresses = [info[4][0] for info in infos if info[4]]
    return bool(addresses) and all(
        address in ("127.0.0.1", "::1") or address.startswith("127.") for address in addresses)


def _copy_request(request):
    return urllib.request.Request(
        request.full_url, data=request.data, headers=dict(request.header_items()),
        origin_req_host=request.origin_req_host, unverifiable=request.unverifiable,
        method=request.get_method())


def open_url(request, timeout=30, attempts=4, start_direct=False):
    """Open an HTTP request, alternating proxy and direct until one succeeds.

    Desktop processes can inherit short-lived HTTP(S)_PROXY variables (local
    tooling proxies); when such a proxy closes, every request dies with
    WinError 10061 even though a direct GitHub connection works. Retry a few
    times because GitHub asset delivery can also drop or time out transiently.
    """
    last = None
    # A hosts/DNS block can point a redirect host at loopback. The system
    # proxy resolves the name itself, so prefer it when that happens.
    proxy_first = _loopback_host(request.full_url) and bool(urllib.request.getproxies())
    for attempt in range(max(1, attempts)):
        try:
            use_proxy = (attempt % 2 == 0) != bool(start_direct)
            if proxy_first:
                use_proxy = not use_proxy
            if use_proxy:
                return urllib.request.urlopen(_copy_request(request), timeout=timeout)
            direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            # A failed proxy attempt mutates Request.host/_tunnel_host, so never reuse it.
            return direct.open(_copy_request(request), timeout=timeout)
        except urllib.error.HTTPError as exc:
            if exc.code < 500 or attempt + 1 >= attempts:
                raise
            last = exc
        except (urllib.error.URLError, OSError) as exc:
            if not _connection_failure(exc) or attempt + 1 >= attempts:
                raise
            last = exc
        time.sleep(min(0.8, 0.2 * (attempt + 1)))
    raise last


def download(url: str, target: Path, progress=None, max_bytes=300 * 1024 * 1024, attempts=3) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "WorkBuddy2API-Desktop"})
    last = None
    for attempt in range(max(1, attempts)):
        digest = hashlib.sha256()
        done = 0
        try:
            with open_url(request, timeout=45, attempts=4, start_direct=bool(attempt % 2)) as response, \
                    target.open("wb") as out:
                total = int(response.headers.get("Content-Length", 0))
                if total > max_bytes:
                    raise ValueError("下载文件超出大小限制")
                while chunk := response.read(256 * 1024):
                    done += len(chunk)
                    if done > max_bytes:
                        raise ValueError("下载文件超出大小限制")
                    out.write(chunk)
                    digest.update(chunk)
                    if progress:
                        progress(done, total)
            return digest.hexdigest()
        except urllib.error.HTTPError as exc:
            if exc.code < 500:
                raise
            last = exc
        except (urllib.error.URLError, OSError) as exc:
            # Stalled streams are retried from scratch (partial file is overwritten).
            last = exc
        if attempt + 1 >= max(1, attempts):
            raise last
        time.sleep(0.8)
    raise last


def node_dir(base: Path) -> Path:
    return base / "runtime" / f"node-{NODE_VERSION}"


def configure_node(base: Path) -> bool:
    directory = node_dir(base)
    if (directory / "node.exe").is_file():
        os.environ["PATH"] = str(directory) + os.pathsep + os.environ.get("PATH", "")
        return True
    return False


def ensure_node(base: Path, status) -> Path:
    destination = node_dir(base)
    if (destination / "node.exe").is_file():
        return destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    errors = []
    with tempfile.TemporaryDirectory(dir=destination.parent) as work:
        archive = Path(work) / "node.zip"
        for url in NODE_SOURCES:
            try:
                status("正在从镜像准备 Node.js（首次启动）")
                actual = download(url, archive, lambda n, total: status(
                    f"准备 Node.js：{n / 1048576:.1f} / {total / 1048576:.1f} MB"))
                if actual != NODE_SHA256:
                    raise ValueError("Node.js SHA256 校验失败")
                # The helper uses only node:* built-ins. npm and its dependency tree are unnecessary.
                with zipfile.ZipFile(archive) as z:
                    executable = z.read(f"node-v{NODE_VERSION}-win-x64/node.exe")
                    staged = Path(work) / "ready"
                    staged.mkdir()
                    (staged / "node.exe").write_bytes(executable)
                    for name in ("LICENSE", "README.md"):
                        (staged / name).write_bytes(z.read(f"node-v{NODE_VERSION}-win-x64/{name}"))
                subprocess.run([str(staged / "node.exe"), "--version"], check=True,
                               capture_output=True, timeout=10,
                               creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
                staged.replace(destination)
                return destination
            except Exception as exc:
                errors.append(str(exc))
    raise RuntimeError("Node.js 自动准备失败，可在版本窗口重试：" + "; ".join(errors))


def ensure_webview2(base: Path) -> None:
    if has_webview2():
        return
    # Microsoft distributes the evergreen bootstrapper from this canonical link.
    # It installs per-user silently; never replace it with an unsigned third-party mirror.
    installer = base / "runtime" / "MicrosoftEdgeWebview2Setup.exe"
    installer.parent.mkdir(parents=True, exist_ok=True)
    download("https://go.microsoft.com/fwlink/p/?LinkId=2124703", installer, max_bytes=10*1048576)
    os.environ["WB_WEBVIEW_INSTALLER"] = str(installer)
    command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
               "$s=Get-AuthenticodeSignature -LiteralPath $env:WB_WEBVIEW_INSTALLER; "
               "if($s.Status -ne 'Valid' -or $s.SignerCertificate.Subject -notmatch 'Microsoft Corporation'){exit 1}"]
    subprocess.run(command, check=True, capture_output=True, timeout=30,
                   creationflags=subprocess.CREATE_NO_WINDOW)
    subprocess.run([str(installer), "/silent", "/install"], check=True, timeout=300,
                   creationflags=subprocess.CREATE_NO_WINDOW)
    if not has_webview2():
        raise RuntimeError("WebView2 安装未完成，请检查网络后再次双击 EXE")


def has_webview2() -> bool:
    import winreg
    key = r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
            try:
                with winreg.OpenKey(hive, key, 0, winreg.KEY_READ | view) as handle:
                    version, _ = winreg.QueryValueEx(handle, "pv")
                    if int(version.split(".")[0]) >= 86:
                        return True
            except (OSError, ValueError):
                pass
    return False
