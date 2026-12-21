"""自定义 WebDAV 多设备同步（默认推荐坚果云）。

数据快照加密后上传到 WebDAV：`<dir>/workbuddy2api-sync.enc`。
密钥复用「同步密钥」(`sync_secret`)；多设备填同一个同步密钥即可互相同步。
双向同步按 `updated_at` 取较新记录合并（账号 / 模型配置 / 分组 / API Key）。
"""
from __future__ import annotations

import base64
import hashlib
import json
import time
import urllib.parse
import zlib
from datetime import datetime
from typing import Any

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from sqlalchemy.orm import Session

from admin import client_profile as cprofile
from admin.models import (Account, ApiKey, ModelConfig, ModelGroup,
                          ModelGroupItem, SystemSetting)

FILE_NAME = "workbuddy2api-sync.enc"
DEFAULT_DIR = "/workbuddy2api"
DEFAULT_URL = "https://dav.jianguoyun.com/dav/"
_K = {"url": "webdav_url", "user": "webdav_username", "pass": "webdav_password",
      "dir": "webdav_dir", "secret": "sync_secret"}


def _get(db: Session, key: str) -> str:
    row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
    return row.value if row and row.value else ""


def _set(db: Session, key: str, value: str) -> None:
    row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
    if row:
        row.value = value
    else:
        db.add(SystemSetting(key=key, value=value))
    db.commit()


def _secret(db: Session) -> str:
    secret = _get(db, _K["secret"])
    if not secret:
        import secrets as _secrets
        secret = _secrets.token_hex(32)
        _set(db, _K["secret"], secret)
    return secret


def _fernet(secret: str) -> Fernet:
    key = base64.urlsafe_b64encode(hashlib.sha256(secret.encode("utf-8")).digest())
    return Fernet(key)


def encrypt_payload(payload: dict, secret: str) -> bytes:
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return _fernet(secret).encrypt(zlib.compress(raw, 6))


def decrypt_payload(blob: bytes, secret: str) -> dict:
    try:
        raw = zlib.decompress(_fernet(secret).decrypt(blob))
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("bad payload")
        return data
    except InvalidToken:
        raise HTTPException(400, "同步密钥不匹配，无法解密远程同步文件") from None
    except Exception:
        raise HTTPException(400, "远程同步文件损坏或格式不正确") from None


def get_config(db: Session) -> dict:
    url = _get(db, _K["url"]) or ""
    return {"url": url, "username": _get(db, _K["user"]),
            "password": _get(db, _K["pass"]),
            "dir": _get(db, _K["dir"]) or DEFAULT_DIR,
            "configured": bool(url and _get(db, _K["user"]) and _get(db, _K["pass"]))}


def save_config(db: Session, url: str, username: str, password: str, dir_: str) -> dict:
    url = (url or "").strip()
    if url and not url.lower().startswith(("http://", "https://")):
        raise HTTPException(400, "WebDAV 地址必须以 http:// 或 https:// 开头")
    _set(db, _K["url"], url)
    _set(db, _K["user"], (username or "").strip())
    if password is not None and password != "":
        _set(db, _K["pass"], password.strip())
    _set(db, _K["dir"], (dir_ or DEFAULT_DIR).strip() or DEFAULT_DIR)
    return get_config(db)


def _base(cfg: dict) -> str:
    return str(cfg.get("url") or "").rstrip("/") + "/"


def _client(cfg: dict) -> httpx.Client:
    return httpx.Client(auth=(cfg.get("username") or "", cfg.get("password") or ""),
                        timeout=httpx.Timeout(25, connect=8), follow_redirects=True,
                        headers={"User-Agent": "WorkBuddy2API-WebDAV/1.0"})


def _require(cfg: dict) -> None:
    if not cfg.get("configured"):
        raise HTTPException(400, "请先填写并保存 WebDAV 地址、账号与应用密码")


def _quote_path(path: str) -> str:
    return "/".join(urllib.parse.quote(part, safe="") for part in path.split("/") if part)


def _file_url(cfg: dict) -> str:
    directory = str(cfg.get("dir") or DEFAULT_DIR).strip("/")
    return _base(cfg) + (_quote_path(directory) + "/" if directory else "") + FILE_NAME


def _ensure_dir(client: httpx.Client, cfg: dict) -> None:
    directory = str(cfg.get("dir") or DEFAULT_DIR).strip("/")
    if not directory:
        return
    prefix = ""
    for part in directory.split("/"):
        prefix += ("/" if prefix else "") + part
        try:
            r = client.request("MKCOL", _base(cfg) + _quote_path(prefix) + "/")
        except Exception as exc:
            raise HTTPException(502, f"连接 WebDAV 失败：{exc}") from None
        if r.status_code in (401, 403):
            raise HTTPException(400, "WebDAV 账号或应用密码错误（坚果云需使用应用密码）")
        if r.status_code not in (200, 201, 204, 301, 405, 409):
            raise HTTPException(502, f"创建 WebDAV 目录失败（HTTP {r.status_code}）")


def test_connection(db: Session) -> dict:
    cfg = get_config(db)
    _require(cfg)
    with _client(cfg) as client:
        try:
            r = client.request("PROPFIND", _base(cfg), headers={"Depth": "0"})
        except Exception as exc:
            raise HTTPException(502, f"连接 WebDAV 失败：{exc}") from None
        if r.status_code in (401, 403):
            raise HTTPException(400, "WebDAV 账号或应用密码错误（坚果云需使用应用密码）")
        if r.status_code >= 400:
            raise HTTPException(502, f"WebDAV 返回 HTTP {r.status_code}")
        _ensure_dir(client, cfg)
    return {"ok": True, "url": cfg["url"], "dir": cfg["dir"]}


def _ts(dt: datetime | None) -> int:
    if not dt:
        return 0
    return int(dt.replace(tzinfo=None).timestamp()) if dt.tzinfo is None else int(dt.timestamp())


def _parse_ts(value: Any) -> datetime | None:
    try:
        return datetime.utcfromtimestamp(float(value)) if value else None
    except Exception:
        return None


def build_snapshot(db: Session) -> dict:
    accounts = [{"uid": a.uid, "name": a.name or "", "enterprise_id": a.enterprise_id or "",
                 "domain": a.domain or "", "status": a.status or "active",
                 "auth_json": a.auth_json, "balance_total": int(a.balance_total or 0),
                 "balance_remain": int(a.balance_remain or 0),
                 "updated_at": _ts(a.updated_at), "created_at": _ts(a.created_at)}
                for a in db.query(Account).all()]
    models = [{"level": m.level or "system", "model_id": m.model_id,
               "enabled": int(m.enabled or 0), "note": m.note or "",
               "credit_multiplier": float(m.credit_multiplier or 0),
               "credits_raw": m.credits_raw or "", "description": m.description or "",
               "upstream_metadata": m.upstream_metadata or "{}",
               "updated_at": _ts(m.updated_at)} for m in db.query(ModelConfig).all()]
    groups = []
    for g in db.query(ModelGroup).all():
        ids = [i.model_id for i in db.query(ModelGroupItem).filter(
            ModelGroupItem.group_id == g.id).all()]
        groups.append({"name": g.name, "note": g.note or "", "models": ids,
                       "updated_at": _ts(g.updated_at)})
    keys = []
    for k in db.query(ApiKey).all():
        group_name = ""
        if k.group_id:
            g = db.query(ModelGroup).filter(ModelGroup.id == k.group_id).first()
            group_name = g.name if g else ""
        keys.append({"name": k.name or "", "key_hash": k.key_hash, "key_prefix": k.key_prefix or "",
                     "key_full": k.key_full or "", "credit_limit": float(k.credit_limit or 0),
                     "unlimited": int(k.unlimited or 0), "max_concurrent": k.max_concurrent,
                     "rate_per_minute": k.rate_per_minute, "status": k.status or "active",
                     "note": k.note or "", "group": group_name,
                     "updated_at": _ts(k.updated_at)})
    eff = cprofile.effective(db)
    prof = {k: eff.get(k) for k in (
        "desktop_version", "cli_version", "user_agent", "ide_name", "ide_type", "product",
        "fp_product", "ext_name", "os", "arch", "os_version", "cpu_cores", "memory_size",
        "timezone", "report_delay", "commit", "release_date_ms", "turing_channel_id",
        "turing_product_name") if eff.get(k) not in (None, "", 0)}
    if eff.get("headers"):
        prof["headers"] = eff.get("headers")
    return {"version": 1, "source": "workbuddy2api-webdav", "updated_at": int(time.time()),
            "accounts": accounts, "models": models, "groups": groups, "keys": keys,
            "client_profile": prof}


def merge_snapshot(db: Session, remote: dict) -> dict:
    counts = {"accounts": 0, "models": 0, "groups": 0, "keys": 0}
    for row in remote.get("groups") or []:
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        g = db.query(ModelGroup).filter(ModelGroup.name == name).first()
        if g and _ts(g.updated_at) >= int(row.get("updated_at") or 0):
            continue
        if not g:
            g = ModelGroup(name=name)
            db.add(g)
            db.flush()
        g.note = row.get("note") or g.note or ""
        db.query(ModelGroupItem).filter(ModelGroupItem.group_id == g.id).delete()
        for mid in row.get("models") or []:
            if mid:
                db.add(ModelGroupItem(group_id=g.id, model_id=str(mid)))
        counts["groups"] += 1
    db.flush()
    for row in remote.get("accounts") or []:
        uid = str(row.get("uid") or "").strip()
        if not uid or not row.get("auth_json"):
            continue
        a = db.query(Account).filter(Account.uid == uid).order_by(Account.id.asc()).first()
        if a and _ts(a.updated_at) >= int(row.get("updated_at") or 0):
            continue
        if not a:
            a = Account(uid=uid)
            db.add(a)
        a.auth_json = row["auth_json"]
        a.name = row.get("name") or a.name or uid
        a.enterprise_id = row.get("enterprise_id") or ""
        a.domain = row.get("domain") or ""
        # 同步过来的账号视为可用：清掉旧登录态错误标记，避免被选号层永久排除。
        a.status = row.get("status") or "active"
        a.balance_total = int(row.get("balance_total") or 0)
        a.balance_remain = int(row.get("balance_remain") or 0)
        a.last_err_msg = ""
        a.last_err_at = None
        a.last_upstream_error = ""
        a.cool_until = None
        a.cool_kind = ""
        a.breaker_until = None
        a.breaker_fails = 0
        a.degrade_until = None
        counts["accounts"] += 1
    for row in remote.get("models") or []:
        mid = str(row.get("model_id") or "").strip()
        if not mid:
            continue
        m = db.query(ModelConfig).filter(ModelConfig.model_id == mid).first()
        if m and _ts(m.updated_at) >= int(row.get("updated_at") or 0):
            continue
        if not m:
            m = ModelConfig(model_id=mid)
            db.add(m)
        m.level = row.get("level") or "system"
        m.enabled = int(row.get("enabled", 1))
        m.note = row.get("note") or ""
        m.credit_multiplier = float(row.get("credit_multiplier") or 0)
        m.credits_raw = row.get("credits_raw") or ""
        m.description = row.get("description") or m.description or ""
        m.upstream_metadata = row.get("upstream_metadata") or "{}"
        counts["models"] += 1
    db.flush()
    for row in remote.get("keys") or []:
        kh = str(row.get("key_hash") or "")
        if not kh:
            continue
        k = db.query(ApiKey).filter(ApiKey.key_hash == kh).first()
        if k and _ts(k.updated_at) >= int(row.get("updated_at") or 0):
            continue
        if not k:
            k = ApiKey(key_hash=kh)
            db.add(k)
        gid = 0
        if row.get("group"):
            g = db.query(ModelGroup).filter(ModelGroup.name == row["group"]).first()
            gid = g.id if g else 0
        k.name = row.get("name") or k.name or ""
        k.key_prefix = row.get("key_prefix") or k.key_prefix or ""
        k.key_full = row.get("key_full") or k.key_full or ""
        k.credit_limit = float(row.get("credit_limit") or 0)
        k.unlimited = int(row.get("unlimited") or 0)
        k.max_concurrent = row.get("max_concurrent")
        k.rate_per_minute = row.get("rate_per_minute")
        k.status = row.get("status") or "active"
        k.note = row.get("note") or ""
        k.group_id = gid
        counts["keys"] += 1
    prof = remote.get("client_profile")
    if isinstance(prof, dict) and prof:
        cprofile.save(prof, new_source=cprofile.SOURCE_SAVED, db=db, merge=False)
    db.commit()
    return counts


def push(db: Session, cfg: dict | None = None) -> dict:
    cfg = cfg or get_config(db)
    _require(cfg)
    payload = build_snapshot(db)
    blob = encrypt_payload(payload, _secret(db))
    with _client(cfg) as client:
        _ensure_dir(client, cfg)
        try:
            r = client.put(_file_url(cfg), content=blob,
                           headers={"Content-Type": "application/octet-stream"})
        except Exception as exc:
            raise HTTPException(502, f"上传 WebDAV 失败：{exc}") from None
        if r.status_code in (401, 403):
            raise HTTPException(400, "WebDAV 账号或应用密码错误（坚果云需使用应用密码）")
        if r.status_code not in (200, 201, 204):
            raise HTTPException(502, f"上传 WebDAV 失败（HTTP {r.status_code}）")
    return {"ok": True, "url": cfg["url"], "dir": cfg["dir"],
            "size": len(blob), "accounts": len(payload["accounts"]),
            "models": len(payload["models"]), "keys": len(payload["keys"])}


def pull_merge(db: Session, cfg: dict | None = None) -> dict:
    cfg = cfg or get_config(db)
    _require(cfg)
    with _client(cfg) as client:
        try:
            r = client.get(_file_url(cfg))
        except Exception as exc:
            raise HTTPException(502, f"读取 WebDAV 失败：{exc}") from None
        if r.status_code == 404:
            return {"ok": True, "empty": True, "accounts": 0, "models": 0,
                    "groups": 0, "keys": 0}
        if r.status_code in (401, 403):
            raise HTTPException(400, "WebDAV 账号或应用密码错误（坚果云需使用应用密码）")
        if r.status_code >= 400:
            raise HTTPException(502, f"读取 WebDAV 失败（HTTP {r.status_code}）")
        remote = decrypt_payload(r.content, _secret(db))
    counts = merge_snapshot(db, remote)
    return {"ok": True, "empty": False, **counts}


def sync_now(db: Session, cfg: dict | None = None) -> dict:
    cfg = cfg or get_config(db)
    _require(cfg)
    with _client(cfg) as client:
        try:
            r = client.get(_file_url(cfg))
        except Exception as exc:
            raise HTTPException(502, f"读取 WebDAV 失败：{exc}") from None
        if r.status_code in (401, 403):
            raise HTTPException(400, "WebDAV 账号或应用密码错误（坚果云需使用应用密码）")
        counts = {"accounts": 0, "models": 0, "groups": 0, "keys": 0}
        if r.status_code == 200 and r.content:
            counts = merge_snapshot(db, decrypt_payload(r.content, _secret(db)))
        elif r.status_code not in (200, 404):
            raise HTTPException(502, f"读取 WebDAV 失败（HTTP {r.status_code}）")
        payload = build_snapshot(db)
        blob = encrypt_payload(payload, _secret(db))
        _ensure_dir(client, cfg)
        up = client.put(_file_url(cfg), content=blob,
                        headers={"Content-Type": "application/octet-stream"})
        if up.status_code not in (200, 201, 204):
            raise HTTPException(502, f"上传 WebDAV 失败（HTTP {up.status_code}）")
    return {"ok": True, **counts, "uploaded": len(blob)}
