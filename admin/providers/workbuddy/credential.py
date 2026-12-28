"""WorkBuddy 凭据管理（原 converter.py 中的实现，迁移为 Provider 模块）。

包含：凭据读取 / 自动刷新 / 回写；模型目录与额度查询。
所有行为与原 `converter.py` 保持一致，仅路由常量与 UA 改为从 Provider
内部模块读取（新增环境变量 `WB_PROVIDER_BACKEND` 供调用方按需覆盖）。
"""
from __future__ import annotations

import base64
import json
import os
import re
import threading
import time
from pathlib import Path

import httpx

from admin.providers.workbuddy.constants import HTTP_LIMITS as _HTTP_LIMITS
from admin.providers.workbuddy.meta import client_user_agent
from admin.upstream_errors import UpstreamError

#: 出站后端地址。保留旧变量名 `ADMIN_BACKEND` 以兼容既有部署配置，
#: 新 Provider 配置推荐用 `WB_PROVIDER_BACKEND`。
BACKEND = (os.getenv("WB_PROVIDER_BACKEND")
           or os.getenv("ADMIN_BACKEND")
           or "https://copilot.tencent.com")
DEFAULT_DOMAIN = "www.codebuddy.cn"


def auth_dirs() -> list[Path]:
    """Candidate auth directories, current 5.13+ layout first then legacy ones."""
    if os.getenv("WORKBUDDY_ANDROID") == "1":
        return []
    env_dir = os.environ.get("CODEBUDDY_AUTH_DIR")
    if env_dir:
        return [Path(env_dir)]
    from wb_auth_storage import candidate_auth_dirs
    dirs = candidate_auth_dirs()
    # 与原 converter.py 保持一致：自定义 provider 模块下多一级目录，但约定路径不变
    dirs.append(Path(__file__).resolve().parents[3] / "auth")
    dirs.append(Path("/opt/workbuddy2api/auth"))
    return dirs


def find_auth_file() -> Path | None:
    for d in auth_dirs():
        if not d.is_dir():
            continue
        # 优先用桌面端实时登录文件（无时间戳后缀），避免被历史备份按字典序抢走
        live = d / "workbuddy-desktop.info"
        if live.is_file():
            return live
        files = sorted(d.glob("*.info"))
        if files:
            return files[0]
    return None


def _get_turing_device_token() -> str | None:
    """延迟取本机设备风控 Token；失败返回 None（不影响主流程）。"""
    try:
        from admin.turing_token import get_device_token
        return get_device_token()
    except Exception:
        return None


class CredentialError(RuntimeError):
    """Invalid local credentials; fixed messages contain no token values."""


class CredentialManager:
    """从 auth 文件读取凭据；token 临近过期时自动刷新并回写。"""

    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        self._cached: dict | None = None
        self._mtime: float = 0.0

    @classmethod
    def from_json(cls, raw: str):
        """Database-backed sessions need no intermediate credential file."""
        manager = cls(None)
        try:
            manager._cached = json.loads(raw)
        except (TypeError, ValueError):
            raise CredentialError('账号凭证不是有效 JSON，请重新导入或授权登录') from None
        manager._validate_auth(manager._cached)
        return manager

    @staticmethod
    def _validate_auth(session: dict) -> dict:
        auth = session.get('auth') if isinstance(session, dict) else None
        if not isinstance(auth, dict):
            raise CredentialError('账号凭证缺少 auth，请重新导入或授权登录')
        for field in ('accessToken', 'refreshToken'):
            value = auth.get(field)
            if (not isinstance(value, str) or not value or not value.isascii()
                    or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value)):
                raise CredentialError(f'账号凭证 {field} 缺失或格式无效，请重新导入或授权登录')
        return auth

    def export_json(self) -> str:
        with self._lock:
            return json.dumps(self._session(), ensure_ascii=False)

    def _read_raw(self) -> dict:
        with open(self.path, "r", encoding="utf-8") as f:
            return json.load(f)

    def _load_if_stale(self):
        """若文件 mtime 变了（外部刷新过），重新加载缓存。"""
        if self.path is None:
            return
        try:
            mt = self.path.stat().st_mtime
        except OSError:
            return
        if self._cached is None or mt != self._mtime:
            self._cached = self._read_raw()
            self._mtime = mt

    def _session(self) -> dict:
        self._load_if_stale()
        if self._cached is None:
            raise RuntimeError(f"无法读取 auth 文件：{self.path}")
        return self._cached

    def _is_expired(self) -> bool:
        s = self._session()
        auth = self._validate_auth(s)
        try:
            expires_at = float(auth.get("expiresAt") or 0)
        except (TypeError, ValueError):
            expires_at = 0
        if 0 < expires_at < 100_000_000_000:
            expires_at *= 1000
        if not expires_at:
            # The login validator accepts a JWT expiry without expiresAt. Use
            # the same scheduling hint here instead of refreshing every call.
            # This does not authenticate the JWT; the upstream still verifies it.
            try:
                import jwt
                claims = jwt.decode(auth.get('accessToken') or '',
                                    options={'verify_signature': False})
                expires_at = float(claims.get('exp') or 0) * 1000
            except Exception:
                expires_at = 0
        # 提前 60s 判定过期
        return time.time() * 1000 >= (expires_at - 60_000)

    def _refresh(self):
        """调后端刷新 token，写回 auth 文件与缓存。"""
        s = self._session()
        auth = self._validate_auth(s)
        headers = self._build_headers_from(auth, s.get("account") or {})
        headers["X-Refresh-Token"] = auth.get("refreshToken", "")
        headers["X-Auth-Refresh-Source"] = "plugin"
        url = f"{BACKEND}/v2/plugin/auth/token/refresh"
        try:
            with httpx.Client(timeout=15, limits=_HTTP_LIMITS) as c:
                r = c.post(url, headers=headers, json={})
            data = r.json()
        except Exception as e:
            raise RuntimeError(f"刷新 token 网络失败：{e}")
        if data.get("code") != 0 or not data.get("data"):
            raise RuntimeError(f"刷新 token 失败：{data.get('msg', data)}")
        payload = data["data"]
        if not isinstance(payload, dict):
            raise CredentialError('刷新令牌返回了无效凭证，已保留原凭证，请稍后重试或授权登录')
        new_auth = dict(payload)
        # Upstream may retain the refresh token instead of rotating it. Never
        # replace a usable stored credential with a partial successful payload.
        if 'refreshToken' not in new_auth:
            new_auth['refreshToken'] = auth['refreshToken']
        try:
            self._validate_auth({'auth': new_auth})
        except CredentialError:
            raise CredentialError('刷新令牌返回了不完整凭证，已保留原凭证，请稍后重试或授权登录') from None
        # 继承部分字段
        new_auth["domain"] = new_auth.get("domain") or auth.get("domain")
        new_auth["lastRefreshTime"] = int(time.time() * 1000)
        # 计算 expiresAt（若后端没直接给）
        if not new_auth.get("expiresAt") and new_auth.get("expiresIn"):
            new_auth["expiresAt"] = int(time.time() * 1000) + new_auth["expiresIn"] * 1000
        if not new_auth.get("refreshExpiresAt") and new_auth.get("refreshExpiresIn"):
            new_auth["refreshExpiresAt"] = int(time.time() * 1000) + new_auth["refreshExpiresIn"] * 1000
        s["auth"] = new_auth
        if self.path is None:
            self._cached = s
            return
        # 原子写回
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(s, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)
        self._cached = s
        self._mtime = self.path.stat().st_mtime

    def _build_headers_from(self, auth: dict, account: dict) -> dict:
        self._validate_auth({'auth': auth})
        domain = auth.get("domain") or DEFAULT_DOMAIN
        h = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": f"Bearer {auth.get('accessToken','')}",
            "X-User-Id": account.get("uid", ""),
            "X-Enterprise-Id": account.get("enterpriseId", ""),
            "X-Tenant-Id": account.get("enterpriseId", ""),
            "X-Domain": domain,
            "User-Agent": client_user_agent(),
        }
        # 风控设备头：与桌面端 Turing Shield 一致，缺失会被上游识别为异常客户端。
        # 取不到（桌面端未安装 / SDK 不支持）时优雅降级为不带该头，不影响主流程。
        tok = _get_turing_device_token()
        if tok:
            h["X-Device-Token"] = tok
        # 官方客户端身份头（对应桌面端 runIdentityHeaders）：令牌来自
        # token_source=enterprise_switch 时，请求必须带 X-Auth-Method /
        # X-Userinfo；缺失会让上游把数据面请求视为非官方会话。
        claims: dict = {}
        try:
            seg = str(auth.get("accessToken") or "").split(".")[1]
            seg += "=" * (-len(seg) % 4)
            obj = json.loads(base64.urlsafe_b64decode(seg))
            claims = obj if isinstance(obj, dict) else {}
        except Exception:
            claims = {}
        method = str(claims.get("token_source") or "")
        uid = str(account.get("uid") or "")
        id_source = str(account.get("idSource") or account.get("id_source") or "")
        if method:
            h["X-Auth-Method"] = method
        if id_source:
            h["X-Id-Source"] = id_source
        if uid and (account.get("enterpriseId") or id_source or method):
            info = {"uin": uid}
            if account.get("enterpriseId"):
                info["owner_uin"] = str(account["enterpriseId"])
            if id_source:
                info["id_source"] = id_source
            if method:
                info["token_source"] = method
            h["X-Userinfo"] = base64.b64encode(
                json.dumps(info, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            ).decode("ascii")
        return h

    def get_headers(self, extra: dict | None = None) -> dict:
        """返回带最新 token 的后端请求 header；必要时先刷新。"""
        with self._lock:
            if self._is_expired():
                self._refresh()
            s = self._session()
            h = self._build_headers_from(s.get("auth") or {}, s.get("account") or {})
            if extra:
                h.update(extra)
            return h

    def summary(self) -> dict:
        s = self._session()
        auth = s.get("auth") or {}
        acct = s.get("account") or {}
        exp = auth.get("expiresAt", 0)
        return {
            "uid": acct.get("uid"),
            "nickname": acct.get("nickname"),
            "enterpriseName": acct.get("enterpriseName"),
            "token_expires_at": exp,
            "token_expired": self._is_expired(),
        }

    # -----------------------------------------------------------------------
    # 后端资源查询（模型列表、额度）
    # -----------------------------------------------------------------------

    def _request_backend(self, method: str, path: str, json_body: dict | None = None) -> dict:
        """向后端发一个同步请求，返回 {code, msg, requestId, data} 或抛异常。"""
        url = f"{BACKEND}{path}"
        client_options = {}
        request_options = {}
        timeout = 15
        if os.getenv("WORKBUDDY_ANDROID") == "1":
            from admin import upstream_http, request_metrics
            client_options['verify'] = upstream_http.ssl_context()
            request_options['extensions'] = {'trace': request_metrics.network_trace()}
            if path.endswith('/models'):
                timeout = httpx.Timeout(connect=3, read=4, write=4, pool=2)
            with request_metrics.measure('metadata_credentials'):
                headers = self.get_headers()
        else:
            headers = self.get_headers()
        if path == '/v3/config':
            from admin.client_profile import risk_headers
            headers.update(risk_headers())
        try:
            with httpx.Client(timeout=timeout, limits=_HTTP_LIMITS, **client_options) as c:
                if method.upper() == "GET":
                    r = c.get(url, headers=headers, **request_options)
                else:
                    r = c.post(url, headers=headers, json=json_body or {}, **request_options)
        except Exception as e:
            raise RuntimeError(f"后端请求网络失败 {method} {path}: {e}")
        try:
            data = r.json()
        except Exception as e:
            raise UpstreamError(f"后端返回非 JSON {method} {path}", r.status_code, r.text) from e
        if r.status_code != 200 or data.get("code") != 0:
            raise UpstreamError(f"后端请求失败 {method} {path}", r.status_code, r.text)
        return data

    def _request_backend_soft(self, method: str, path: str, json_body: dict | None = None) -> dict:
        """同 `_request_backend`，但后端返回业务 code!=0 时**不抛异常**，原样返回解析后的 dict。"""
        headers = self.get_headers()
        url = f"{BACKEND}{path}"
        try:
            with httpx.Client(timeout=15, limits=_HTTP_LIMITS) as c:
                if method.upper() == "GET":
                    r = c.get(url, headers=headers)
                else:
                    r = c.post(url, headers=headers, json=json_body or {})
        except Exception as e:
            raise RuntimeError(f"后端请求网络失败 {method} {path}: {e}")
        try:
            return r.json()
        except Exception as e:
            raise UpstreamError(f"后端返回非 JSON {method} {path}", r.status_code, r.text) from e

    def _enterprise_path_key(self) -> str:
        """返回模型列表 endpoint 里的 enterprise 段：personal 或 enterpriseId。"""
        s = self._session()
        acct = s.get("account") or {}
        if acct.get("type") == "personal":
            return "personal"
        eid = acct.get("enterpriseId")
        return eid if eid else "personal"

    @staticmethod
    def _parse_credit_multiplier(credits) -> float | None:
        """把 'x0.05' / 'x0.00 credits' 解析成浮点倍率，解析不出返回 None。"""
        if not credits:
            return None
        m = re.search(r"x\s*([0-9]+(?:\.[0-9]+)?)", str(credits))
        return float(m.group(1)) if m else None

    def fetch_models(self) -> list[dict]:
        """获取后端真实模型列表（含 id/name/credits 等元信息）。"""
        data = self.fetch_models_raw()
        payload = data.get("data", {})
        models = payload.get("models")
        if isinstance(models, list) and models:
            return models
        # 兜底：从 agents 里收集模型名
        collected: list[dict] = []
        for a in payload.get("agents", []) or []:
            for m in a.get("models", []) or []:
                if isinstance(m, dict) and m.get("id"):
                    collected.append(m)
                elif isinstance(m, str) and m:
                    collected.append({"id": m})
        seen = set()
        result: list[dict] = []
        for m in collected:
            mid = m.get("id")
            if mid and mid not in seen:
                seen.add(mid)
                result.append(m)
        if not result:
            raise RuntimeError("后端模型列表格式异常：缺少 data.models 且 agents 中无模型")
        return result

    def fetch_models_raw(self) -> dict:
        """取后端模型目录的**原始响应**（保留 models 全字段 + agents 名单）。"""
        eid = self._enterprise_path_key()
        raw = self._request_backend("GET", f"/v2/enterprises/{eid}/models")
        # Product config supplies official descriptions, promotions and routing
        # modes. A metadata outage must not take the entitled catalog offline.
        from model_metadata import merge_product_catalog
        try:
            product = self._request_backend("GET", "/v3/config").get("data") or {}
            return merge_product_catalog(raw, product)
        except Exception:
            return raw

    def generate_image(self, body: dict, timeout: float = 300.0) -> dict:
        """调后端生图接口 /v2/images/generations（同步返回）。"""
        headers = self.get_headers()
        url = f"{BACKEND}/v2/images/generations"
        try:
            with httpx.Client(timeout=timeout, limits=_HTTP_LIMITS) as c:
                r = c.post(url, headers=headers, json=body)
        except Exception as e:
            raise RuntimeError(f"生图请求网络失败：{e}")
        try:
            data = r.json()
        except Exception:
            raise RuntimeError(f"生图返回非 JSON HTTP {r.status_code}: {r.text[:200]}")
        if r.status_code != 200 or data.get("code") != 0:
            raise RuntimeError(f"生图失败 HTTP {r.status_code} / {data.get('msg', data)}")
        return data

    def fetch_balance(self) -> dict:
        """获取当前账号积分汇总，仅返回总量与剩余（可用积分）。"""
        data = self._request_backend("POST", "/v2/billing/meter/get-user-resource", {})
        resp = data.get("data", {}).get("Response", {}).get("Data", {}) or {}
        total = 0
        total_size = 0
        for a in resp.get("Accounts") or []:
            if a.get("CapacityUnit") != "credits":
                continue
            # 当前周期剩余才是真实可用额度
            total += a.get("CycleCapacityRemain") or 0
            total_size += a.get("CapacitySize") or 0
        return {
            "total": total_size,    # 总积分
            "remain": total,        # 可用积分（当前周期剩余额度）
        }
