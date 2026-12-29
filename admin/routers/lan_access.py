"""局域网设备配对与撤销：手机/平板只通过本机程序使用号池，不复制官方登录态。"""
from __future__ import annotations

import os
import secrets
import threading
import time
import urllib.parse

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from admin.security import create_lan_token, require_admin, verify_lan_token

router = APIRouter(prefix="/api/lan", tags=["lan"])

_PAIR_TTL = 10 * 60
_pair_fails: dict[str, list[float]] = {}
_pair_lock = threading.Lock()


def _is_private_client(host: str) -> bool:
    """配对码只在局域网/本机来源接受，避免 0.0.0.0 监听暴露给公网。"""
    import ipaddress
    try:
        ip = ipaddress.ip_address((host or "").split("%")[0])
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local


def _check_pair_rate(ip: str) -> None:
    now = time.time()
    with _pair_lock:
        hits = [stamp for stamp in _pair_fails.get(ip, []) if now - stamp < 600]
        if len(hits) >= 8:
            raise HTTPException(429, detail="配对尝试过于频繁，请稍后再试",
                                headers={"Retry-After": "600"})
        _pair_fails[ip] = hits


def _current_pair() -> tuple[str, int]:
    return (str(os.getenv("WB_LAN_PAIR_CODE") or ""), int(os.getenv("WB_LAN_PAIR_EXPIRES") or 0))


@router.get("/status")
def lan_status(_: bool = Depends(require_admin)):
    code, expires = _current_pair()
    return {
        "available": bool(code) and expires > time.time(),
        "expires_at": expires,
        "code": code if code and expires > time.time() else "",
    }


@router.post("/pair")
def lan_pair(request: Request, body: dict = None):
    client = getattr(request, "client", None)
    host = getattr(client, "host", "") or ""
    if not _is_private_client(host):
        raise HTTPException(403, detail="局域网配对只允许本机或内网设备访问")
    # 经反向代理时以可信首跳为准；直连时就是 client.host。
    forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    ip = forwarded or host or "unknown"
    if not _is_private_client(ip):
        raise HTTPException(403, detail="局域网配对只允许本机或内网设备访问")
    _check_pair_rate(ip)
    code, expires = _current_pair()
    supplied = str((body or {}).get("code") or "").strip().upper()
    if not code or expires <= time.time():
        raise HTTPException(401, detail="配对码已失效，请在本机重新生成")
    if not supplied or not secrets.compare_digest(supplied, code.upper()):
        with _pair_lock:
            hits = [stamp for stamp in _pair_fails.get(ip, []) if time.time() - stamp < 600]
            hits.append(time.time())
            _pair_fails[ip] = hits
        raise HTTPException(401, detail="配对码无效")
    # 配对成功后立即作废：一个码只能换一台设备，其他设备需本机重新生成。
    os.environ["WB_LAN_PAIR_CODE"] = ""
    os.environ["WB_LAN_PAIR_EXPIRES"] = "0"
    return {"ok": True, "token": create_lan_token(), "expires_at": expires}


@router.post("/revoke")
def lan_revoke(_: bool = Depends(require_admin)):
    """本机撤销局域网配对：清除配对码，已签发的 LAN 令牌由调用方丢弃。"""
    os.environ["WB_LAN_PAIR_CODE"] = ""
    os.environ["WB_LAN_PAIR_EXPIRES"] = "0"
    return {"ok": True}


class TokenIn(BaseModel):
    token: str


@router.post("/validate")
def lan_validate(body: TokenIn):
    return {"valid": verify_lan_token(body.token)}
