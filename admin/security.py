"""安全：管理后台 JWT 登录 + API Key 校验与配额判断。"""
import base64
import hashlib
import hmac
import os
from datetime import datetime, timedelta

from fastapi import Header, HTTPException

from admin.config import settings
from admin.models import ApiKey, SystemSetting

NO_KEY_SETTING = "allow_no_key"


def no_key_default() -> bool:
    """Desktop/local installs allow keyless access by default; servers stay secure."""
    return (os.getenv("WORKBUDDY_DESKTOP") == "1"
            or os.getenv("ADMIN_ALLOW_NO_KEY", "0") == "1")


def allow_no_key(db) -> bool:
    """Whether /v1 endpoints may be called without an API Key (local personal use)."""
    row = db.query(SystemSetting).filter(SystemSetting.key == NO_KEY_SETTING).first()
    if row is not None:
        return str(row.value or "").strip().lower() in ("1", "true", "yes", "on")
    return no_key_default()


def set_allow_no_key(db, enabled: bool) -> None:
    row = db.query(SystemSetting).filter(SystemSetting.key == NO_KEY_SETTING).first()
    value = "1" if enabled else "0"
    if row is not None:
        row.value = value
    else:
        db.add(SystemSetting(key=NO_KEY_SETTING, value=value))
    db.commit()


def local_client_key() -> ApiKey:
    """Virtual unlimited key used for keyless local requests (never persisted)."""
    return ApiKey(id=0, name="本地无 Key", status="active", unlimited=1,
                  credit_limit=0, credit_used=0, group_id=0, account_id=None)


# ---------------------------------------------------------------------------
# 管理后台登录
# ---------------------------------------------------------------------------

def create_lan_token() -> str:
    """局域网配对会话令牌：可撤销、30 天有效，独立于桌面 local_shell 令牌。"""
    import jwt as _jwt
    from datetime import datetime, timedelta

    now = datetime.utcnow()
    return _jwt.encode({"sub": settings.ADMIN_USERNAME, "iat": int(now.timestamp()),
                        "exp": now + timedelta(days=30), "lan_access": True},
                       settings.JWT_SECRET, algorithm="HS256")


def verify_lan_token(token: str | None) -> bool:
    import jwt as _jwt

    if not token:
        return False
    try:
        payload = _jwt.decode(token, settings.JWT_SECRET, algorithms=["HS256"])
    except Exception:
        return False
    if payload.get("lan_access") is not True:
        return False
    if payload.get("sub") != settings.ADMIN_USERNAME:
        return False
    import os as _os
    revoked = int(_os.getenv("WB_LAN_REVOKED_AT") or 0)
    # JWT 若不含 iat（旧签发），无法证明早于撤销时间，按已撤销处理。
    iat = payload.get("iat")
    if revoked and (iat is None or float(iat) <= revoked):
        return False
    return True


def create_admin_token() -> str:
    import jwt  # 惰性导入：jwt/cryptography 仅在真正签发或校验令牌时加载

    exp = datetime.utcnow() + timedelta(hours=settings.JWT_EXPIRE_HOURS)
    return jwt.encode({"sub": settings.ADMIN_USERNAME, "exp": exp},
                      settings.JWT_SECRET, algorithm="HS256")


def verify_admin_token(token: str | None):
    import jwt

    if not token:
        raise HTTPException(status_code=401, detail="未登录")
    try:
        payload = jwt.decode(token, settings.JWT_SECRET, algorithms=["HS256"])
        local_runtime = os.getenv("WORKBUDDY_DESKTOP") == "1" or os.getenv("WORKBUDDY_ANDROID") == "1"
        if payload.get("lan_access") is True:
            revoked = int(os.getenv("WB_LAN_REVOKED_AT") or 0)
            iat = payload.get("iat")
            if revoked and (iat is None or float(iat) <= revoked):
                raise HTTPException(status_code=401, detail="局域网配对已撤销，请重新配对")
        if "exp" not in payload and not (local_runtime and payload.get("local_shell") is True):
            raise HTTPException(status_code=401, detail="无效令牌")
        if payload.get("sub") != settings.ADMIN_USERNAME:
            raise HTTPException(status_code=401, detail="无效令牌")
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="无效令牌")


def require_admin(x_admin_token: str = Header(default=None, alias="X-Admin-Token")):
    """FastAPI 依赖：校验管理后台令牌。"""
    verify_admin_token(x_admin_token)
    return True


# ---------------------------------------------------------------------------
# 管理后台密码（PBKDF2 哈希存储，杜绝明文泄漏）
# ---------------------------------------------------------------------------

_PBKDF2_ITER = 100_000


def hash_password(pw: str) -> str:
    """返回可持久化的哈希串：pbkdf2$<iter>$<salt_b64>$<dk_b64>。"""
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, _PBKDF2_ITER)
    return "pbkdf2$" + str(_PBKDF2_ITER) + "$" + \
        base64.b64encode(salt).decode() + "$" + base64.b64encode(dk).decode()


def verify_password(pw: str, stored: str) -> bool:
    """校验密码；兼容旧明文存储（首次读取时由 server 统一迁移为哈希）。"""
    if not stored:
        return False
    if not stored.startswith("pbkdf2$"):
        return hmac.compare_digest(pw, stored)  # 旧明文兜底
    try:
        _, iter_s, salt_b64, hash_b64 = stored.split("$", 3)
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(hash_b64)
        cand = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, int(iter_s))
        return hmac.compare_digest(cand, expected)
    except Exception:
        return False


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def get_key_row(db, api_key: str) -> ApiKey | None:
    return db.query(ApiKey).filter(ApiKey.key_hash == hash_key(api_key)).first()


def check_quota(key: ApiKey) -> None:
    """超额则直接拒绝，提示『积分已耗尽』。"""
    if key.status != "active":
        raise HTTPException(status_code=403, detail={"error": {"message": "API Key 已停用", "type": "key_disabled"}})
    if not key.unlimited and key.credit_used >= key.credit_limit:
        raise HTTPException(
            status_code=402,
            detail={"error": {"message": "当前 API Key 的额度已用完，请调整此 Key 的限额或联系管理员", "type": "quota_exceeded", "code": "key_quota_exceeded", "source": "gateway"}},
        )
