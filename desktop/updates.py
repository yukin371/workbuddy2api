from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import threading
import time
import zipfile
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from packaging.version import InvalidVersion, Version

from desktop.common import METADATA, REPOSITORY, RELEASES_URL, VERSION, atomic_json
from desktop.runtime import download, open_url

CHANNELS = ("stable", "beta")
ATOM_URL = f"https://github.com/{REPOSITORY}/releases.atom"
_ATOM = {"atom": "http://www.w3.org/2005/Atom"}


def normalize_channel(value) -> str:
    return "beta" if str(value or "").strip().lower() in ("beta", "test", "testing", "prerelease") else "stable"


def is_beta_version(version: str) -> bool:
    try:
        return Version(str(version)).is_prerelease
    except InvalidVersion:
        return False


def _is_beta(release: dict) -> bool:
    # The tag is authoritative for channel isolation; the GitHub prerelease
    # flag alone must not turn a formal release into a test build.
    try:
        return Version(str(release.get("tag", "")).lstrip("vV")).is_prerelease
    except InvalidVersion:
        return bool(release.get("prerelease"))


def channel_allows(release: dict | None, channel: str = "stable") -> bool:
    """Whether a release belongs to the selected channel.

    Stable releases are only offered on the stable channel. Test builds must not
    jump to a stable release merely because its version sorts higher: a beta
    (1.14.20-beta.18) stays on the prerelease line until it explicitly switches
    back to stable (or the user changes the channel).
    """
    if release is None:
        return False
    beta = _is_beta(release)
    if normalize_channel(channel) == "beta":
        return beta
    return not beta


def newer(tag: str, current: str | None = None, channel: str = "stable") -> bool:
    current = VERSION if current is None else current
    try:
        candidate = Version(str(tag).lstrip("vV"))
    except InvalidVersion:
        return False
    normalized = normalize_channel(channel)
    if candidate.is_prerelease and normalized != "beta":
        return False
    try:
        current_version = Version(str(current).lstrip("vV"))
    except InvalidVersion:
        return False
    if normalized == "beta" and current_version.is_prerelease and not candidate.is_prerelease:
        # A prerelease build never auto-upgrades across the stable boundary.
        return False
    return candidate > current_version


def newest_release(releases) -> dict | None:
    """Highest valid release in a channel, even when it is not newer than the running build."""
    best = None
    for release in releases or []:
        try:
            version = Version(str(release.get("tag", "")).lstrip("vV"))
        except InvalidVersion:
            continue
        if best is None or version > best[0]:
            best = (version, release)
    return best[1] if best else None


def release_url(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme != "https" or parsed.netloc != "github.com" or
            not parsed.path.startswith(f"/{REPOSITORY}/releases/")):
        raise ValueError("更新地址必须来自本项目 GitHub Releases")
    return url


def parse_atom(body: bytes, asset_pattern: str) -> list[dict]:
    """Read the releases Atom feed when the REST API is rate-limited (60 req/h per IP)."""
    root = ET.fromstring(body)
    releases = []
    for entry in root.findall("atom:entry", _ATOM):
        link = next((item.get("href") or "" for item in entry.findall("atom:link", _ATOM)
                     if item.get("rel") == "alternate"), "")
        marker = f"/{REPOSITORY}/releases/tag/"
        tag = link.split(marker, 1)[1].strip("/") if marker in link else ""
        try:
            version = Version(tag.lstrip("vV"))
            release_url(link)
        except (InvalidVersion, ValueError):
            continue
        filename = asset_pattern.format(version=tag.lstrip("vV"))
        asset_url = f"https://github.com/{REPOSITORY}/releases/download/{tag}/{filename}"
        releases.append({
            "id": int(hashlib.sha256(tag.encode("utf-8")).hexdigest()[:8], 16),
            "tag": tag, "name": entry.findtext("atom:title", default=tag, namespaces=_ATOM) or tag,
            "body": (entry.findtext("atom:content", default="", namespaces=_ATOM) or "")[:100000],
            "date": entry.findtext("atom:updated", default="", namespaces=_ATOM) or "",
            "url": link, "asset": {"name": filename, "browser_download_url": asset_url},
            "checksum": {"name": filename + ".sha256", "browser_download_url": asset_url + ".sha256"},
            "prerelease": version.is_prerelease, "installable": True})
    return releases


class UpdateService:
    def __init__(self, base: Path, platform: str | None = None, channel: str = "stable"):
        self.base = base
        self.platform = platform or ("android" if METADATA["asset"].endswith(".apk") else "windows")
        if self.platform not in ("windows", "android"):
            raise ValueError("Unsupported update platform")
        suffix = "android-arm64.apk" if self.platform == "android" else "windows-x64.zip"
        self.asset_pattern = "WorkBuddy2API-{version}-" + suffix
        self.cache = base / f"releases-cache-{self.platform}.json"
        self.lock = threading.Lock()
        self.channel = normalize_channel(channel)
        self.releases = []
        self.etag = ""
        self.error = ""
        self.checked = False
        self.checked_at = ""
        self._load_cache()

    def _load_cache(self):
        try:
            cached = json.loads(self.cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(cached, dict):
            return
        self.releases = cached.get("releases") or []
        self.etag = cached.get("etag", "")
        self.checked_at = cached.get("checked_at", "")
        self.checked = bool(self.checked_at)
        self.error = cached.get("error", "")

    def _save_cache(self):
        try:
            self.base.mkdir(parents=True, exist_ok=True)
            atomic_json(self.cache, {"etag": self.etag, "releases": self.releases,
                                     "checked_at": self.checked_at, "error": self.error})
        except OSError:
            pass

    def cached(self, channel: str | None = None) -> dict:
        """Return the last persisted snapshot without touching the network."""
        with self.lock:
            self._load_cache()
            return self.snapshot(channel)

    def snapshot(self, channel: str | None = None) -> dict:
        channel = normalize_channel(channel or self.channel)
        visible = [r for r in self.releases if channel_allows(r, channel)]
        candidates = [r for r in visible if newer(r["tag"], channel=channel) and self.matches_asset(r)]
        latest = max(candidates, key=lambda r: Version(r["tag"].lstrip("vV")), default=None)
        return {"version": VERSION, "platform": self.platform, "channel": channel,
                "releases": visible, "latest": latest, "available": latest is not None,
                "error": self.error, "checked": self.checked, "checked_at": self.checked_at,
                "releases_url": RELEASES_URL}

    def matches_asset(self, release: dict) -> bool:
        expected = self.asset_pattern.format(version=release["tag"].lstrip("vV"))
        return (release.get("asset") or {}).get("name") == expected

    def check(self, channel: str | None = None) -> dict:
        channel = normalize_channel(channel or self.channel)
        self.channel = channel
        with self.lock:
            self._load_cache()
            error = self._check_api()
            self.error = "" if not error or self._check_feed() else error
            self.checked = True
            self.checked_at = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
            self._save_cache()
            return self.snapshot(channel)

    def _check_api(self) -> str:
        try:
            # Paginated history is bounded to 100 releases, newest first; no startup blocking.
            headers = {"User-Agent": "WorkBuddy2API-Desktop", "Accept": "application/vnd.github+json"}
            if self.etag:
                headers["If-None-Match"] = self.etag
            request = urllib.request.Request(
                f"https://api.github.com/repos/{REPOSITORY}/releases?per_page=100", headers=headers)
            with open_url(request, timeout=15) as response:
                rows = json.load(response)
                self.etag = response.headers.get("ETag", "")
            releases = []
            for row in rows:
                if row.get("draft"):
                    continue
                tag = str(row.get("tag_name", ""))
                filename = self.asset_pattern.format(version=tag.lstrip("vV"))
                assets = {a["name"]: a for a in row.get("assets", [])}
                asset = assets.get(filename)
                checksum = assets.get(filename + ".sha256")
                digest = (asset or {}).get("digest", "") or ""
                beta_tag = False
                try:
                    beta_tag = Version(tag.lstrip("vV")).is_prerelease
                except InvalidVersion:
                    pass
                releases.append({"id": row["id"], "tag": tag, "name": row.get("name") or tag,
                                 "body": (row.get("body") or "暂无更新说明")[:100000],
                                 "date": row.get("published_at", ""),
                                 "url": release_url(row["html_url"]), "asset": asset,
                                 "checksum": checksum,
                                 "prerelease": bool(row.get("prerelease")) or beta_tag,
                                 "installable": bool(asset and (checksum or digest.startswith("sha256:")))})
            self.releases = releases
            return ""
        except urllib.error.HTTPError as exc:
            if exc.code == 304:
                return ""
            return self._http_message(exc)
        except Exception as exc:
            return f"检查更新失败：{exc}"

    def _check_feed(self) -> bool:
        """Fallback to the public Atom feed; it is not bound to the API rate limit."""
        try:
            request = urllib.request.Request(ATOM_URL, headers={"User-Agent": "WorkBuddy2API-Desktop"})
            with open_url(request, timeout=15, attempts=3) as response:
                releases = parse_atom(response.read(), self.asset_pattern)
            if not releases:
                return False
            self.releases = releases
            return True
        except Exception:
            return False

    @staticmethod
    def _http_message(exc: urllib.error.HTTPError) -> str:
        detail = ""
        try:
            detail = json.loads(exc.read(4096).decode("utf-8", "replace")).get("message", "")
        except Exception:
            pass
        if exc.code == 429 or (exc.code == 403 and "rate limit" in detail.lower()):
            return "检查更新失败：GitHub API 限流（HTTP %d），已尝试备用发布源" % exc.code
        return f"检查更新失败（HTTP {exc.code}），稍后可重试"

    def installed_name(self, release_id: int) -> str:
        """File name the installed EXE should take, matching the release asset name."""
        release = next((r for r in self.releases if r["id"] == int(release_id)), None)
        if not release or not self.matches_asset(release):
            return ""
        return release["asset"]["name"]

    def stage(self, release_id: int, progress=None, channel: str | None = None) -> Path:
        # A caller passes a release ID, never a URL or executable path.
        channel = normalize_channel(channel or self.channel)
        release = next((r for r in self.releases if r["id"] == int(release_id)), None)
        allowed = (release is not None and self.matches_asset(release) and release["installable"]
                   and channel_allows(release, channel)
                   and newer(release["tag"], channel=channel))
        if self.platform != "windows" or not allowed:
            raise ValueError("该版本没有可校验的 Windows 更新包")
        asset = release["asset"]
        expected = (asset.get("digest") or "").removeprefix("sha256:")
        if release["checksum"]:
            request = urllib.request.Request(release_url(release["checksum"]["browser_download_url"]),
                                             headers={"User-Agent": "WorkBuddy2API-Desktop"})
            try:
                with open_url(request, timeout=20, attempts=6) as response:
                    expected = response.read(4096).decode("utf-8").strip().split()[0]
            except Exception as exc:
                raise ValueError(f"更新校验文件不可用，请稍后重试或前往 Releases 下载：{exc}") from exc
        if len(expected) != 64 or any(c not in "0123456789abcdefABCDEF" for c in expected):
            raise ValueError("更新包 SHA256 无效")
        directory = self.base / "updates"
        directory.mkdir(exist_ok=True)
        target = directory / f"{int(release_id)}.zip"
        partial = target.with_suffix(".part")
        try:
            actual = download(release_url(asset["browser_download_url"]), partial, progress)
            if actual.lower() != expected.lower():
                raise ValueError("更新文件校验失败，已保留当前版本")
            if not zipfile.is_zipfile(partial):
                raise ValueError("更新文件不是有效的 zip 安装包")
            partial.replace(target)
            target.with_suffix(".sha256").write_text(
                f"{expected.lower()}  {asset['name']}\n", encoding="utf-8")
            return target
        finally:
            partial.unlink(missing_ok=True)

    def installed_folder(self, release_id: int) -> str:
        """Top-level directory name the release zip contains (the installed folder name)."""
        name = self.installed_name(release_id)
        return name[:-4] if name.endswith(".zip") else ""

    def extract(self, zip_path: Path, install_root: Path, folder: str | None = None,
                progress=None, staging_root: Path | None = None) -> Path:
        """Unpack into an isolated staging folder and return the EXE path."""
        return extract_bundle(Path(zip_path), Path(install_root), folder=folder, progress=progress,
                             staging_root=staging_root)


_FOLDER_RE = re.compile(r"^WorkBuddy2API-[0-9A-Za-z.\-]+-windows-x64$")
#: Flat installs unpack the next release beside the running EXE (same volume)
#: so the hand-off can rename `_internal` into place almost instantly.
STAGING_DIR_NAME = "_update"


def is_install_folder(name: str) -> bool:
    return bool(_FOLDER_RE.match(str(name or "")))


def warmup_install(exe: Path, fast: float = 6.0, attempts: int = 3) -> None:
    """Run the freshly unpacked EXE until a launch is fast, while the old version still serves.

    A newly extracted folder is scanned by security software on its first launches
    (12-14s on Windows), so one warm run is not enough. Repeating until a run finishes
    quickly pulls the scanning into the download phase and leaves the restart handoff
    with a warm start.
    """
    exe = Path(exe)
    if not exe.is_file():
        return
    for _ in range(max(1, attempts)):
        started = time.perf_counter()
        try:
            result = subprocess.run(
                [str(exe), "--warmup"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=120, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception:
            return
        if result.returncode == 0 and time.perf_counter() - started < fast:
            return


def extract_bundle(zip_path: Path, install_root: Path, folder: str | None = None,
                   progress=None, staging_root: Path | None = None) -> Path:
    """Extract into ``install_root/_update`` (flat install staging); members must stay inside."""
    folder = str(folder or zip_path.stem)
    if not is_install_folder(folder):
        raise ValueError("更新包命名无效")
    staging = Path(staging_root) if staging_root is not None else install_root / STAGING_DIR_NAME
    staging.mkdir(parents=True, exist_ok=True)
    temp = staging.parent / (staging.name + ".extracting")
    shutil.rmtree(temp, ignore_errors=True)
    try:
        with zipfile.ZipFile(zip_path) as archive:
            files = [info for info in archive.infolist() if not info.is_dir()]
            total = sum(info.file_size for info in files) or 1
            done = 0
            for info in files:
                name = info.filename.replace("\\", "/")
                parts = PurePosixPath(name).parts
                if not parts or parts[0] != folder or any(p in ("..", "") for p in parts) or ":" in name:
                    raise ValueError("更新包目录结构无效")
                if len(parts) == 1:
                    continue
                destination = temp.joinpath(*parts[1:])
                destination.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as source, destination.open("wb") as output:
                    while True:
                        chunk = source.read(1024 * 1024)
                        if not chunk:
                            break
                        output.write(chunk)
                        done += len(chunk)
                        if progress:
                            progress(min(done, total), total)
        executable = temp / f"{folder}.exe"
        if not executable.is_file() or not (temp / "_internal").is_dir():
            raise ValueError("更新包内容不完整")
        if (temp / "WorkBuddy2API.exe").is_file(): (temp / "_entry.exe").write_bytes((temp / "WorkBuddy2API.exe").read_bytes())
        if staging.exists(): shutil.rmtree(staging)
        temp.replace(staging)
        return staging / executable.name
    except Exception:
        shutil.rmtree(temp, ignore_errors=True)
        raise
