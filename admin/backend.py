"""WorkBuddy / CodeBuddy Provider 兼容门面（实现已迁入 admin/providers/workbuddy/）。"""
import json
import os
import re
import sys
import time
import uuid
import unicodedata
from contextlib import contextmanager

import httpx

_lazy_converter = None


def _converter():
    """惰性导入 converter：只有真正发起后端请求时才加载协议层，缩短启动导入。"""
    global _lazy_converter
    if _lazy_converter is None:
        import converter  # 复用既有后端鉴权 / 刷新 / 模型 / 额度逻辑
        _lazy_converter = converter
    return _lazy_converter


def __getattr__(name):
    """兼容旧引用：`backend.BACKEND` / `backend.CredentialManager` 首次访问时才加载。"""
    if name in ("BACKEND", "CredentialManager"):
        return getattr(_converter(), name)
    raise AttributeError(name)

#: 项目根加入 sys.path，便于导入根目录的 wb_install（与 converter 同级）。
#: admin 包可能在 `uvicorn admin.server:app` 下被导入，此时根目录不一定在
#: sys.path 里，所以显式补一次。
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from wb_install import WB  # noqa: E402  安装位置 / 版本号 / 风控配置自动发现
from admin import client_profile as cprofile  # noqa: E402  客户端参数档案（可后台配置/同步）

# ---------------------------------------------------------------------------
# Ardot 画布（create_canvas）—— 真实 id 的解析口径
# ---------------------------------------------------------------------------
# 全部取自官方客户端源码（app.asar.unpacked 内 ardot 遥测模块实测）：
#   * 成功结果的 fileId 来自 MCP CallToolResult 的 structuredContent.fileId；
#   * 文本兜底形如 `Created Ardot design file: <name>, fileId <id>, url <url>`；
#   * 打开形如 `Opening Ardot editor for file <id>`；
#   * **fileId 是纯数字**（`\bfileId\s+(\d+)\b`，路径 `/file/(\d+)`）。
#
# 最后这条是判据关键：既然真实 id 必须是纯数字，任何形如
# `ardot-file-<8位>「或」wb-<毫秒>` 的字符串都**不可能**是真实画布 id，
# 后端核对必然失败。所以本模块只接受纯数字 id，拿不到就如实返回失败 ——
# 绝不自造一个「看起来像」的 id 去骗过计数。
ARDOT_CREATED_RE = re.compile(
    r"Created Ardot design file:\s*(.+?),\s*fileId\s+(\d+),\s*url\s+(https?://[^\s\"'\\]+)", re.I)
ARDOT_FILE_ID_RE = re.compile(r"\bfileId\s+(\d+)\b", re.I)
ARDOT_FILE_IN_PATH_RE = re.compile(r"/file/(\d+)/?$")

#: Ardot 画布分享/打开 URL 的 origin（与官方 resolveArdotEndpoint 的 prod 一致）。
ARDOT_BASE = "https://ardot.tencent.com"
#: Ardot MCP 端点。实测无凭据时返回 `401 {"error":"missing bearer token"}`；
#: 带上 fetch_ardot_token() 换来的 token 即可 initialize / tools/list / tools/call。
ARDOT_MCP_URL = ARDOT_BASE + "/mcp"
#: create_design 的入参只有可选的 fileName（实测 tools/list 的 inputSchema）。
#: 画布内容由 MCP 侧生成，我们不需要（也无法）传 design DSL。
ARDOT_DEFAULT_FILE_NAME = "WorkBuddy 设计画布"


def _extract_ardot_file_id(result: object) -> str:
    """从 Ardot MCP 的工具结果里提取真实 fileId（必须是纯数字）。

    解析顺序（对齐官方 tool-result-artifact-manager 的取值口径）：
      1. 结构化字段 `structuredContent.fileId` / `file_id`
      2. 结果对象自身的 `fileId` / `file_id`
      3. `content[].text` 里的
         `Created Ardot design file: <name>, fileId <id>, url <url>`
      4. 文本里的 `fileId <id>`
      5. 文本里的 `/file/<id>` 路径

    **只接受纯数字**：官方 fileId 口径就是数字（`\\bfileId\\s+(\\d+)\\b`、
    `/file/(\\d+)`）。非数字一律丢弃 —— 这正是「不自造 id」的落点：宁可这个
    任务不完成，也不往上游上报一个不存在的画布对象。
    """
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

#: 「创建设计画布」的真实意图 prompt。
#: 官方前端在 design craft 模式下把意图判定为 create 后，会下发
#: `<ardot_file_directive>` 指令让模型**只调用一次** create_design。
#: 这里用等价的自然语言设计请求来触发同一条路径（我们无法注入前端指令）。
ARDOT_CANVAS_PROMPT = (
    "请帮我设计一个产品落地页的画布（web 页面），包含首屏标题、三个卖点区块和底部行动按钮。"
)


# 连接池：减少 TLS 握手，与 Go 项目 MaxIdleConnsPerHost=20 对齐。
HTTP_LIMITS = httpx.Limits(max_connections=100, max_keepalive_connections=20)

#: 各域名与 UA（成长任务在不同域上报，头形状必须与对应客户端一致）
WEB_BASE = "https://www.workbuddy.cn"      # web 域：资料库等浏览器行为
BILL_BASE = "https://www.codebuddy.cn"     # billing 域：常规业务上报
WEB_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
          "(KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36")
#: 桌面客户端版本与内嵌 CLI 版本。
#:
#: **取值走「客户端参数档案」**（`admin/client_profile.py`），优先级：
#:     环境变量 > （现场探测 / 后台保存，取决于 source）> 内置兜底
#:
#: 为什么不直接读 wb_install：线上服务器没装桌面端，探测不到任何东西，
#: 只能退化成兜底值 —— 于是线上 UA 报的是一个「谁也不认识的版本」。
#: 而本地机器明明装得好好的。档案把这些值变成**可保存、可同步**的数据，
#: 本地探测一次推到线上，线上就能报出与真实客户端一致的版本。
#:
#: 下面两个模块级常量在导入时算一次（供静态引用）；**发请求请用函数版**，
#: 那样后台一改就立即生效，不必重启进程。
#:
#: 用 `effective_local()` 而不是 `effective()`：导入期**不查库**。
#: 否则没有 MySQL 的环境（standalone converter）会在 import 阶段白等几秒。
_PROFILE_AT_IMPORT = cprofile.effective_local()
DESKTOP_VERSION = _PROFILE_AT_IMPORT["desktop_version"]
CLI_VERSION = _PROFILE_AT_IMPORT["cli_version"]
DESKTOP_UA = _PROFILE_AT_IMPORT["user_agent"]


def _desktop_ua() -> str:
    """**实时的**三段式 UA：`WorkBuddy/<v> WorkBuddy/<v> CLI/<cli>`。

    与模块级 `DESKTOP_UA` 的区别：后者在进程启动时算好，前者每次调用都问
    档案（内部有 30 秒缓存，保存时立即失效）。所以后台改了版本号、
    或者运行期装了新客户端，都能立刻生效。
    """
    return cprofile.ua()


def desktop_version() -> str:
    """当前生效的桌面端版本（实时，带缓存）。"""
    return cprofile.desktop_version()


def cli_version() -> str:
    """当前生效的内嵌 CLI 版本（实时，带缓存）。"""
    return cprofile.cli_version()


def describe_client() -> str:
    """一行客户端诊断信息，供启动日志 / 自检使用。"""
    try:
        src = cprofile.source()
        mode = "钉住已保存值" if src == cprofile.SOURCE_SAVED else "优先现场探测"
        return (f"档案={mode}｜UA={cprofile.ua()}｜{WB.describe()}")
    except Exception:
        return WB.describe()

#: 资料库介绍页（Library_read 的 pageURL，必须是真实可访问的文档页）
LIBRARY_DOC_URL = f"{WEB_BASE}/space/d/o0KWYeynteVv06UnAZqIFm"

#: 企鹅教师助手 Buddy 应用 id。
#: 客户端「发现应用」入口里的应用标识，无公开列表接口（探测过 open-platform /
#: buddy 等路径均 404），只能从客户端内置清单取。一组 buddyapp 事件同时满足
#: 「发现应用」和「企鹅教师助手」两个任务。
BUDDY_QQ_APP = ("cb_y5Dy46tPQGGWtueMxXbe", "企鹅教师助手")


def stable_device_id(uid: str, salt: str) -> str:
    """由 uid 稳定派生设备标识（machineId / sessionId 用）。

    为什么必须稳定：同一账号在服务端眼里应当始终是**同一台设备**。
    每次随机 = 频繁换设备 = 明显异常；所有账号共用一个常量则更糟
    （多账号同一设备，是最容易被批量识别的特征）。

    取 master 项目 deriveID 同款算法（md5(salt:uid) 截 36 位），
    不参与任何业务逻辑，仅用于事件指纹。
    """
    import hashlib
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

from admin.providers.workbuddy.session import AccountSession  # noqa: F401,E402
from admin.providers.workbuddy.constants import _map_checkin_status  # noqa: F401,E402
