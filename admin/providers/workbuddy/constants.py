"""WorkBuddy 共享常量与纯函数（原 admin/backend.py 顶层区域）。

这些值同时被 `admin/backend.py`（兼容门面）和对话主链引用，故意保持模块级
常量形态以免 import 期产生变化。新代码请直接引用本模块。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys

import httpx

#: 项目根加入 sys.path，便于导入根目录的 wb_install（与 converter 同级）。
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from wb_install import WB  # noqa: E402
from admin import client_profile as cprofile  # noqa: E402
from admin.providers.workbuddy.meta import (  # noqa: E402,F401
    CLI_VERSION,
    DESKTOP_VERSION,
    USER_AGENT,
    _PROFILE_AT_IMPORT,
    _desktop_ua,
    cli_version,
    client_user_agent,
    describe_client,
    desktop_version,
)

#: 出站后端地址（兼容旧配置变量 ADMIN_BACKEND）。
BACKEND = (os.getenv("WB_PROVIDER_BACKEND")
           or os.getenv("ADMIN_BACKEND")
           or "https://copilot.tencent.com")
DEFAULT_DOMAIN = "www.codebuddy.cn"

# 连接池：减少 TLS 握手，与 Go 项目 MaxIdleConnsPerHost=20 对齐。
HTTP_LIMITS = httpx.Limits(max_connections=100, max_keepalive_connections=20)

#: 各域名与 UA（成长任务在不同域上报，头形状必须与对应客户端一致）
WEB_BASE = "https://www.workbuddy.cn"      # web 域：资料库等浏览器行为
BILL_BASE = "https://www.codebuddy.cn"     # billing 域：常规业务上报
WEB_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
          "(KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36")

DESKTOP_UA = _PROFILE_AT_IMPORT["user_agent"]

# ---------------------------------------------------------------------------
# Ardot 画布（create_canvas）—— 真实 id 的解析口径
# ---------------------------------------------------------------------------
ARDOT_CREATED_RE = re.compile(
    r"Created Ardot design file:\s*(.+?),\s*fileId\s+(\d+),\s*url\s+(https?://[^\s\"'\\]+)", re.I)
ARDOT_FILE_ID_RE = re.compile(r"\bfileId\s+(\d+)\b", re.I)
ARDOT_FILE_IN_PATH_RE = re.compile(r"/file/(\d+)/?$", re.I)

ARDOT_BASE = "https://ardot.tencent.com"
ARDOT_MCP_URL = ARDOT_BASE + "/mcp"
ARDOT_DEFAULT_FILE_NAME = "WorkBuddy 设计画布"

#: 「创建设计画布」的真实意图 prompt。
ARDOT_CANVAS_PROMPT = (
    "请帮我设计一个产品落地页的画布（web 页面），包含首屏标题、三个卖点区块和底部行动按钮。"
)

#: 资料库介绍页（Library_read 的 pageURL，必须是真实可访问的文档页）
LIBRARY_DOC_URL = f"{WEB_BASE}/space/d/o0KWYeynteVv06UnAZqIFm"

#: 企鹅教师助手 Buddy 应用 id。
BUDDY_QQ_APP = ("cb_y5Dy46tPQGGWtueMxXbe", "企鹅教师助手")


def _extract_ardot_file_id(result: object) -> str:
    """从 Ardot MCP 的工具结果里提取真实 fileId（必须是纯数字）。"""
    texts: list[str] = []
    direct: list[str] = []

    def _walk(obj: object, depth: int = 0) -> None:
        if depth > 5 or not isinstance(obj, dict):
            return
        for key in ("fileId", "file_id"):
            v = obj.get(key)
            if isinstance(v, (str, int)) and str(v).strip():
                direct.append(str(v).strip())
        sc = obj.get("structuredContent")
        if isinstance(sc, dict):
            _walk(sc, depth + 1)
        for item in (obj.get("content") or []):
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                texts.append(item["text"])
        for key in ("result", "data", "output", "artifact"):
            inner = obj.get(key)
            if isinstance(inner, dict):
                _walk(inner, depth + 1)

    _walk(result)
    for c in direct:
        if c.isdigit():
            return c
    blob = "\n".join(texts)
    for rx, grp in ((ARDOT_CREATED_RE, 2), (ARDOT_FILE_ID_RE, 1),
                    (ARDOT_FILE_IN_PATH_RE, 1)):
        m = rx.search(blob)
        if m:
            return m.group(grp)
    return ""


def stable_device_id(uid: str, salt: str) -> str:
    """由 uid 稳定派生设备标识（machineId / sessionId 用）。

    取 master 项目 deriveID 同款算法（md5(salt:uid) 截 36 位），
    不参与任何业务逻辑，仅用于事件指纹。
    """
    return hashlib.md5(f"{salt}:{uid}".encode()).hexdigest()[:36]


def parse_auth_meta(auth_json: str) -> dict:
    """从 .info 原文里抽取账号元信息（uid / enterpriseId / domain / 昵称）。"""
    try:
        data = json.loads(auth_json)
    except Exception:
        return {}
    auth = data.get("auth") or {}
    acct = data.get("account") or {}
    return {
        "uid": str(acct.get("uid") or ""),
        "enterprise_id": str(acct.get("enterpriseId") or ""),
        "domain": str(auth.get("domain") or ""),
        # An encrypted wrapper is not a nickname and must never reach the UI.
        "nickname": acct.get("nickname") if isinstance(acct.get("nickname"), str) else "",
    }


def _map_checkin_status(code: int) -> str:
    """后端签到业务码 → 语义状态。"""
    return {
        1001: "already_claimed",   # 今日已领取
        1002: "not_eligible",      # 无领取资格
        1003: "event_ended",       # 活动已结束
    }.get(code, "unknown")
