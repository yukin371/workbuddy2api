"""纯协议辅助：上游错误归一化、SSE 判定与用量聚合。

这些函数只依赖响应文本/状态码，不访问号池、数据库或配置；从 proxy.py
拆出后便于单测，也让协议入口只保留调度与重试状态机。
"""
from __future__ import annotations

import json
import logging
import os
import re
import time

from admin import upstream_errors

_logger = logging.getLogger("proxy")


_HARD_CREDIT_MARKERS = [
    "insufficient credit", "no credit", "credit exhausted", "out of credit",
    "quota exceeded", "quota exhaust", "payment required", "credit not enough",
    "not enough credit",
    "积分不足", "额度不足", "余额不足", "积分用完", "额度用尽", "没有积分",
]
_SESSION_DEAD_MARKERS = ["Offline user session not found", "12153", "session not found", "invalid session"]

#: 账号级授权/配额故障：不是余额问题，也不是限流，而是「这个号当前不允许调」。
#:   * 11140 "request illegal" —— 账号级授权风控；
#:   * 14017 "trial not activated" —— 试用未激活/注册未完成；
#:   * 14015 "license expired" —— 授权到期；
#:   * 14016 "enterprise not activated" —— 企业未开通。
#: 都应当**换号并冷却**，而不是无限重试同一个号；也不能误判成 429 软限流
#: （14017 常带 429 状态码），否则会把一个长期不可用的号当「等一会就好」处理。
#:
#: 注：14015/14016 **不在**上游 `isQuotaExhaustedError` 集合里，语义是「授权态问题」
#: 而非「额度用完」，所以走 account_fault（30 分钟冷却）而不是 hard_credit（额度限制）。
_ACCOUNT_FAULT_CODES = ("11140", "11142", "14017", "14015", "14016")
_ACCOUNT_FAULT_MARKERS = ("request illegal from an unapproved channel",
                          "trial version is not yet activated",
                          "trial not activated",
                          "license expired",
                          "enterprise not activated")

# ---------------------------------------------------------------------------
# 上游限流错误码族（6000–6008）
#
# 依据：官方客户端 CLI bundle 里的权威枚举 `ServerErrorCode`（我们原先**只知道 6004**，
# 整族其余 7 个码全部漏判 —— 而它们恰恰就是「限速限流」本身）：
#
#     6000 CraftRateLimit   限流基值（未细化）
#     6001 CraftRateTPSLimit  每秒 token 数
#     6002 CraftRateTPMLimit  每分钟 token 数
#     6003 CraftRateTPHLimit  每小时 token 数
#     6004 CraftRateTPDLimit  每天 token 数   ← 原先唯一处理的
#     6005 CraftRateRPSLimit  每秒请求数
#     6006 CraftRateRPMLimit  每分钟请求数
#     6007 CraftRateRPHLimit  每小时请求数
#     6008 CraftRateRPDLimit  每天请求数
#
# 客户端的判定（bundle 内 `isTransientRateLimitBusinessCode` / `isCraftDailyQuotaBusinessCode`）：
#     e_ = {6004, 6008}                  → 日额度，**不重试**（换号也没用，当天用完了）
#     6000–6008 且 ∉ e_                 → 瞬时限流，**重试**（等一会/换号就能过）
#
# 对本网关的含义（比客户端更细，因为我们是号池）：
#   * 秒/分/时级（6000–6003、6005–6007）是**账号级**额度 → 换号立刻可用 → soft_rate；
#   * 日级（6004、6008）是**该账号×该模型**的日额度 → 换号可用、同号换模型也可用
#     → model_rate（只冷却这一对）。
#
# 为什么必须按码判定而不是只看 429：上游会把限流包在 **HTTP 200** 或 **400** 里返回。
# 此时旧逻辑会落到最后 `status >= 400 → "client"`（**不可重试**）或 `"transport"`，
# 于是「限流了却不换号」—— 正是用户反馈的「接口直接报错，没有切换其它账号」。
_ACCOUNT_RATE_CODES = frozenset({"6000", "6001", "6002", "6003",
                                "6005", "6006", "6007"})
#: 该账号对该模型的**日**额度：只冷这一对，换模型/换号都可解。
_MODEL_RATE_CODES = frozenset({"6004", "6008"})
#: 全族并集，仅用于自检与文档（分类走上面两个子集）。
_RATE_LIMIT_CODES = _ACCOUNT_RATE_CODES | _MODEL_RATE_CODES

#: 额度彻底耗尽（客户端 `isQuotaExhaustedError` 的精确集合）。
#: 这组是**持久**失败：当天的额度真的用完了，等几分钟不会恢复，
#: 换号也未必有额度 —— 采用明确恢复时间或本地保守退避，避免每次请求都白转一轮。
#:   14001 UsageLimitExceeded            个人用量超限
#:   14012 UsageLimitExceededEnterprise  企业用量超限
#:   14013 UsageLimitExceededTencent     腾讯侧用量超限
#:   14014 UsageLimitEnterpriseExhausted 企业额度用尽
#:   14018 UsageLimitUserExhausted       个人额度用尽
#: （14002 ConversationChatTooMany / 10105 ConversationLimitExceeded 是**会话数**限制，
#:   不是额度，语义不同，故不并入这里。）
_QUOTA_EXHAUSTED_CODES = frozenset({"14001", "14012", "14013", "14014", "14018", "14019"})

#: 「纯请求速率」限流：code 14003。
#:
#: 官方枚举里它叫 `RateLimitError`（`codebuddy.js` @2842 附近的 ServerErrorCode），
#: `classifyErrorDetail` 给它的归类是 `{category:"quota", subcategory:"quota_request_limit"}`
#: —— 注意与 `quota_balance_exhausted`（14001/14002/14012/… 余额耗尽）是**不同**
#: 的 subcategory：14003 是「发得太快」，不是「额度没了」。
#: 上游文案：`{"code":14003,"msg":"too many requests","displayMsg":{"zh":"请求过于频繁，请稍后重试。"}}`；
#: 官方 UI 把它渲染成「当前模型请求繁忙，请切换模型或稍后重试」。
#:
#: **作用域是「模型」，不是「账号」**（线上实测：同一个号对
#: deepseek-v4.1-flash 报 14003，换别的模型立刻可用）。所以它归类到
#: `model_rate` —— 只冷「该账号×该模型」这一对，账号本身**完全不动**。
#: 早期版本把它当账号级 soft_rate，后果是一个模型抖动会把整个号池摘空
#: （xx 个号 76 秒内全部被冷，期间所有请求 503），而其它模型其实都好着。
#:
#: 冷却时长走 REQUEST_RATE_SECONDS（秒级），不走配额型的 600 秒档。
_REQUEST_RATE_CODES = frozenset({"14003"})
# Capacity queue is scoped to the requested model, never the whole account.
_QUEUE_CODES = frozenset({"6020", "6021", "6022"})
_INBAND_FAILURE_CODES = (_RATE_LIMIT_CODES | _REQUEST_RATE_CODES | _QUEUE_CODES |
                        _QUOTA_EXHAUSTED_CODES | frozenset(_ACCOUNT_FAULT_CODES) | {"11141", "11102", "12153", "3004"})

#: Non-rate transient failures eligible for a last-resort candidate.
#: Explicit rate limits are never bypassed before their recovery time.
#:
#: 为什么需要兜底：这些状态本来就是「等一会就好」。当**整池**都落在这种状态时，
#: `_select_account` 直接返回 None 会让一次瞬时抖动升级成硬停摆 ——
#: 所有请求拿到 503「无可用账号」，而实际上没有一个号被禁用、也没有一个号额度耗尽。
#: （2026-09-23 线上事故即为此：上游 14003 在 76 秒内命中全部 xx 个号，
#: 每个号被软冷却 600 秒，期间请求全部 503。）
#:
#: 明确**不包含** hard_credit / account_fault / session_dead / waf：
#: 那些是持久失败或终态（额度耗尽、需重新登录、出口 IP 被拦），
#: 兜底重试只会白烧一次上游调用，还可能加重风控。
_TRANSIENT_COOL_KINDS = frozenset({"not_found", "upstream_internal"})

#: 模型级限流：code 6004/6008「该模型的使用量超限」。只冷却**这一个模型**，
#: 该账号对其他模型仍可用 —— 否则「切个模型就能继续用」的号会被整体摘出池子。
#: 该后端无此模型：code 11102。这是确定性答复，重试无意义，只能换模型/换号。
_MODEL_BLOCK_CODE = "11102"
_MODEL_BLOCK_MARKERS = ("service info not found",)

#: 上游把「内部错误」包在 **HTTP 200** 响应体里返回时，HTTP 层完全看不出来。
#: 判据来自真实故障：桌面端 10000 的底层是 JSON-RPC -32603 "Internal error"，
#: 以及 ENOSPC 这类磁盘写满的运维级瞬时故障。这类失败**必须换号重试**，
#: 否则用户看到的就是「接口直接报错了，但没有切换其它账号」。
_UPSTREAM_INTERNAL_MARKERS = (
    "-32603", "internal error", "internal server error",
    '"category":"internal"', '"category": "internal"',
    "enospc", "no space left on device",
)

#: 可重试（换号 / 换模型）的错误分类白名单。
#: 集中定义一处，避免 5 个轮转循环各自内联一份而逐渐漂移 ——
#: 任何一处漏掉一个分类，那条路径就会「报错但不重试」。
_RETRYABLE_KINDS = frozenset({
    "hard_credit", "session_dead", "soft_rate", "model_rate", "model_block",
    "account_fault", "not_found", "server", "waf", "upstream_internal",
})

# 11102 只证明当前账号/后端的模型不可用，不能据此跳过其它账号。
# 所有可重试错误先尝试同模型的剩余账号，再由外层考虑其它模型；
# 账号归属、tried_ids、MAX_ROTATE 和共享重试预算仍限制尝试范围。

#: `/v1/models` 的最大换号次数。刻意小于 MAX_ROTATE：
#: 列模型只是元数据，不值得让客户端等几分钟；上游卡住时早报错更有用。
_MODELS_MAX_TRY = 3

#: 提交前探测缓冲上限：超过它就直接转发，避免为了等错误而无限期憋住正常流。
_INBAND_PROBE_MAX = 64 * 1024


def _json_code(body: str) -> str | None:
    """Read error envelopes without mistaking generated content for a code."""
    return upstream_errors.error_info(body)['code']


def _looks_like_inband_error(body: str) -> bool:
    """响应体（可能是 SSE 文本）里是否含「上游错误」信封。

    上游有两类必须识别的失败，**HTTP 状态码都是 200**：

    1. JSON-RPC 信封：``{"code":-32603,"message":"Internal error",...}``
       —— 客户端报的 Error Code 10000 底层就是它；
    2. error 字段/事件：``{"error":{...}}`` 或 SSE ``event: error``。

    判定**基于解析后的结构**（error 字段 / 负 code / message 文本），
    而不是对原始字节做 substring —— 否则模型正常回答里恰好出现
    "internal error" 这几个字就会被误判成失败并触发换号。
    """
    if not body:
        return False

    def _err_text(obj) -> str:
        """从候选错误对象里取出可匹配的文案。"""
        if isinstance(obj, str):
            return obj
        if not isinstance(obj, dict):
            return ""
        parts = []
        for k in ("message", "msg", "detail", "details", "reason", "error_description"):
            v = obj.get(k)
            if isinstance(v, str):
                parts.append(v)
        # data 里还可能再嵌一层 {"data":{"details":"ENOSPC ..."}}
        d = obj.get("data")
        if isinstance(d, dict):
            parts.append(_err_text(d))
        err = obj.get("error")
        if isinstance(err, (dict, str)):
            parts.append(_err_text(err))
        return " ".join(parts)

    def _is_error_obj(obj) -> bool:
        if not isinstance(obj, dict):
            return False
        # 显式 error 字段
        if isinstance(obj.get("error"), (dict, str)):
            err = obj["error"]
            if err not in (None, "", {}, []):
                return True
        # JSON-RPC 负 code（-32603 等）；正数是业务码，不算
        c = obj.get("code")
        # Business failures can be returned as HTTP 200 JSON/SSE envelopes.
        # Do not inspect codes embedded in model-generated choices/content.
        if "choices" not in obj and str(c) in _INBAND_FAILURE_CODES:
            return True
        if ('choices' not in obj and c is not None and str(c) not in ('0', '200')
                and any(isinstance(obj.get(k), str) for k in ('msg', 'message'))):
            return True
        if isinstance(c, int) and c < 0:
            return True
        if isinstance(c, str) and c.startswith("-") and c[1:].isdigit():
            return True
        # status/category 明确 internal
        for k in ("category", "type", "status"):
            v = obj.get(k)
            if isinstance(v, str) and "internal" in v.lower():
                return True
        return False

    def _markers_hit(text: str) -> bool:
        low = (text or "").lower()
        return bool(low) and any(m in low for m in _UPSTREAM_INTERNAL_MARKERS)

    seen_any = False
    for candidate in _iter_json_objects(body):
        seen_any = True
        if _is_error_obj(candidate):
            return True
        if _markers_hit(_err_text(candidate)):
            return True
    # 有 data: 行但一行都没解析成功（截断/非 JSON）时，
    # 只剩「整段就是错误信封」这一种可能，做一次保守的尾部匹配。
    if not seen_any and body.lstrip().startswith("{"):
        return _markers_hit(body)
    return False


def _iter_json_objects(body: str):
    """依次产出 body 里可解析的 JSON 对象（裸 JSON 或 SSE data: 行）。"""
    stripped = body.lstrip()
    if stripped.startswith("{"):
        try:
            obj = json.loads(stripped)
        except Exception:
            obj = None
        if isinstance(obj, dict):
            yield obj
    for line in body.splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload in ("", "[DONE]"):
            continue
        try:
            obj = json.loads(payload)
        except Exception:
            continue
        if isinstance(obj, dict):
            yield obj


def _sse_has_error_event(body: str) -> bool:
    """SSE 里是否出现 ``event: error`` 行（与 data 信封独立的一种信号）。"""
    for line in body.splitlines():
        s = line.strip()
        if s.startswith("event:") and "error" in s.lower():
            return True
    return False


#: 匹配**非空**的 finish_reason 值。
#: 只认带引号的值：流式分片里 ``"finish_reason": null`` 是常态，
#: 用这个正则天然把它排除（null 不带引号）。
_FINISH_REASON_RE = re.compile(r'"finish_reason"\s*:\s*"([^"]*)"')


def _sse_has_finish_reason(body: str) -> bool:
    """SSE 里是否出现过**非空** finish_reason（流式协议的正常收尾标志）。"""
    for m in _FINISH_REASON_RE.finditer(body or ""):
        if (m.group(1) or "").strip():
            return True
    return False


def _sse_is_truncated(body: str) -> bool:
    """流是否**被截断**：有内容，却没有任何终止标志。

    OpenAI 流式协议要求以 ``finish_reason`` 收尾（实践中还会补一个
    ``data: [DONE]``）。上游偶尔会直接断掉连接，两者都没有 ——
    客户端于是报「Stream ended without finish_reason」并**反复重试**。

    这一类响应必须单独识别出来：
      * 不能记成 success（否则坏号永不受罚，客户端每次重试都再命中它）；
      * 若尚未把字节发给客户端，应换号重试；
      * 若已发出，至少要补一个终止帧，让客户端正常收尾而不是报错重试。
    """
    if not body:
        return False
    return not _sse_has_finish_reason(body) and "[DONE]" not in body


def _sse_terminal_stub(model: str) -> str:
    """补一个最小可用的终止帧（``finish_reason=stop`` + ``data: [DONE]``）。

    用在「内容已经发给客户端、但上游没给终止帧」的场合：改不了已发出的字节，
    但可以让客户端**正常结束**这次流式读取，而不是判定失败并重试。

    这里如实发 ``stop`` 而不是伪装成 ``tool_calls``：截断时无法知道本该是什么，
    发 ``stop`` 语义最中性，也不会诱导客户端去执行一个不完整的工具调用。
    """
    chunk = {
        "id": "chatcmpl-gateway-truncated",
        "object": "chat.completion.chunk",
        "created": int(time.time()),
        "model": model or "",
        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
    }
    return ("data: " + json.dumps(chunk, ensure_ascii=False) + "\n\n"
            "data: [DONE]\n\n")


#: 各种协议里「真实正文增量」的字段名。只有看到其中之一，才认为这条流是健康的。
_CONTENT_FIELDS = ("content", "reasoning_content", "text", "thinking", "tool_calls")


def _sse_has_content(body: str) -> bool:
    """SSE 里是否已经出现**真实正文增量**。

    流式模式下只要把字节提交给客户端，就再也无法换号重试了。所以提交前
    必须确认「这确实是正文，而不是一个 200 包着的错误信封」。
    注意 ``delta.role`` 之类只有元信息的帧不算正文。
    """
    for line in body.splitlines():
        s = line.strip()
        if not s.startswith("data:"):
            continue
        payload = s[5:].strip()
        if payload in ("", "[DONE]"):
            continue
        try:
            obj = json.loads(payload)
        except Exception:
            continue
        if not isinstance(obj, dict):
            continue
        # Anthropic 形态：content_block_delta {"delta":{"type":"text_delta","text":"..."}}
        # OpenAI chat：choices[].delta.content
        choices = obj.get("choices")
        if isinstance(choices, list):
            for ch in choices:
                if not isinstance(ch, dict):
                    continue
                for holder in (ch.get("delta"), ch.get("message")):
                    if isinstance(holder, dict):
                        for f in _CONTENT_FIELDS:
                            v = holder.get(f)
                            if v:
                                return True
                # Responses API：output 数组里的文本
                if ch.get("text"):
                    return True
        # Responses / Anthropic 顶层 delta
        for holder in (obj.get("delta"), obj.get("content_block")):
            if isinstance(holder, dict):
                for f in _CONTENT_FIELDS:
                    if holder.get(f):
                        return True
                if holder.get("type") == "text_delta" and holder.get("text"):
                    return True
        if isinstance(obj.get("delta"), str) and obj["delta"]:
            return True
        # 非流式的完整消息（聚合模式会用到）
        if obj.get("content") or obj.get("output_text"):
            return True
    return False


_EXHAUSTION_HINTS = {
    "hard_credit": "上游返回用量或积分限制，恢复时间以上游为准",
    "soft_rate": "上游限流中，请稍后重试",
    "model_rate": "该模型当前不可用（账号对该模型的额度用尽，或上游模型繁忙）",
    "model_behavior": "上游模型行为策略拒绝了本次请求",
    "model_block": "上游没有这个模型（该后端不提供）",
    "account_fault": "账号授权或使用权限受限（请检查上游提示）",
    "session_dead": "上游账号凭据被拒绝或会话失效，请核对上游提示",
    "upstream_internal": "上游返回错误信封，具体原因见上游原文",
    "server": "上游服务异常",
    "waf": "上游拒绝请求，本网关正在执行出口保护",
    "not_found": "上游返回 404，模型或接口不存在",
    "transport": "与上游的网络连接异常",
    "no_account": "号池里没有可用账号（余额或状态均不满足）",
}


def _exhaustion_message(kind: str, last_msg: str, tried_accounts: int,
                        tried_models: int, upstream_status: int = 0) -> str:
    """Present gateway interpretation, client explanation and upstream evidence."""
    hint = _EXHAUSTION_HINTS.get(kind or "", "未知错误")
    tried = f"账号调用尝试 {tried_accounts} 次 / 候选模型 {tried_models} 个"
    base = f"本网关判断：{hint}；{tried}"
    if not last_msg and not upstream_status:
        return base + '；本次没有取得上游错误响应。'
    info = upstream_errors.error_info(last_msg, upstream_status)
    client = f"；客户端解释：{info['client_message']}" if info['client_message'] else ''
    code = info['code'] if info['code'] is not None else '未返回'
    status = info['http_status'] or '未记录'
    return f"{base}{client}；上游 HTTP：{status}；上游 code：{code}；上游原文：{last_msg}"


def _failure_evidence(kind: str, body: str, status: int = 0) -> dict:
    return {'gateway_kind': kind, 'upstream': upstream_errors.error_info(body, status) if body or status else None}


def _extract_http_status(msg: str) -> int:
    """从异常文本里抠出 HTTP 状态码；抠不到返回 0。

    为什么需要：分类器 `_classify_error(status, body)` 靠 **status** 判断
    401/403（权威的登录态失效）。但 `backend.py` 抛出的异常只有一句话：

        RuntimeError: 后端返回非 JSON GET /v2/... HTTP 401: <html>...

    调用方（保活、非流式路径）拿不到 status 对象，只能把它当 0 传进去 ——
    于是 401 被归成 `transport`（网络抖动），既不禁用也不计数。
    这正是「xx 个号失效了保活却报全好」的最后一环。

    这里把文本里的状态码抠出来，让分类器能按真实语义判定。
    """
    return upstream_errors.http_status(msg)


def _classify_error(status: int, body: str) -> str:
    """按 HTTP 状态码 + 业务 code + body 关键词返回错误分类。

    分层顺序**很重要**，每层都要先于「更宽泛」的层判定：
      1. 11102 模型不存在 —— 明确业务码优先于 HTTP 状态。
      2. session 死亡（12153）—— 终态，需要人工重登。它可能与 "rate limit"
         文案混排，若被 429 先判会误当软冷却，让死号留在池里反复被选中。
      3. 账号级授权故障（11140/14017）—— 常带 429 状态码，必须先于限流判定。
      4. 6004 模型级限流 —— 只冷却该模型，不能污染账号级冷却。
      5. **余额/额度耗尽的明确标记** —— 必须先于通用 429。这类错误是**持久**
         失败（积分 / 额度何时恢复取决于上游），若误判成「限流、等一会就好」，
         这个号会在整天的每一次请求里都被选中并失败，白烧一次轮转 + 增加
         所有用户的延迟。宁可保守地把它按日冷却（误判代价：一个健康号当天
         少用；反向误判代价：每次请求都多一次必败重试）。
       6. 429 / 限流文案。
       7. 404 / 5xx / WAF 403 / 其它 4xx。
       8. **HTTP 200 但体内是错误信封**（JSON-RPC -32603 / ENOSPC / error 字段）
          —— 放在最后，具体业务码优先；上游确实会把内部错误塞进 200 响应，
          这类失败必须换号重试，否则用户看到的就是「报错了但没切换账号」。
    """
    status = status or upstream_errors.http_status(body)
    if not status and not body:
        return "transport"
    body_l = (body or "").lower()
    code = _json_code(body)

    # 未获上游批准的通道请求不能靠换号解决；保留原始错误交给调用方，
    # 不重放同一请求，也不将账号标记为冷却或故障。
    if code == "11128":
        return "client"

    # 1. 该后端无此模型（确定性，重试无意义）
    if code == _MODEL_BLOCK_CODE:
        return "model_block"
    for m in _MODEL_BLOCK_MARKERS:
        if status in (400, 404) and m in body_l:
            return "model_block"

    # 2. session 死亡（终态，连续计数后才禁用）
    if code in ('401', '402', '3004', '12153'):
        return 'session_dead'
    for m in _SESSION_DEAD_MARKERS:
        if not code and m.lower() in body_l:
            return "session_dead"

    # 3. 账号级授权/配额故障（可能带 429，必须先判）
    if code in _ACCOUNT_FAULT_CODES:
        return "account_fault"
    # Official 5.8.1 classifier: model_service/model_behavior_error, not IP WAF.
    if code == "11141":
        return "model_behavior"
    if status == 403:
        for m in _ACCOUNT_FAULT_MARKERS:
            if m in body_l:
                return "account_fault"

    # 4. 上游限流码族 6000–6008（客户端权威枚举 ServerErrorCode）。
    #     必须在「通用 429」和「其余 4xx」之前 —— 上游会把限流包在 200/400 里返回，
    #     落到后面就会被判成 client（不可重试）或 transport，于是「限流却不换号」。
    #     日级（6004/6008）只冷该模型；秒/分/时级（其余）是账号级，换号即可。
    if code in _MODEL_RATE_CODES:
        return "model_rate"
    # 4a. 14003 RateLimitError：**模型**繁忙，不是账号的问题。
    #     线上实测：同一个号对 deepseek-v4.1-flash 报 14003，换别的模型立刻可用；
    #     官方 UI 对它的文案也是「当前模型请求繁忙，请**切换模型**或稍后重试」。
    #     所以必须走 model_rate（只冷「该账号×该模型」），**绝不能冷账号** ——
    #     否则一个模型抖动就会把整个号池摘空，而其它模型其实都是好的。
    if code in _REQUEST_RATE_CODES or code in _QUEUE_CODES:
        return "model_rate"
    if code in _ACCOUNT_RATE_CODES:
        return "soft_rate"
    # 4b. 额度彻底耗尽（14001/14012/14013/14014/14018）：持久失败，
    #     优先采用上游恢复时间。必须先于通用 429 —— 这些码常带 429 状态码。
    if code in _QUOTA_EXHAUSTED_CODES:
        return "hard_credit"

    # 5. 余额/额度不足（恢复时间以上游为准）—— 必须在通用限流之前
    if status == 402 and not code:
        # A bare HTTP status is not a business quota code. The current official
        # UI maps 402 to rejected credentials; explicit 140xx codes above win.
        return 'session_dead'
    if status == 412:
        return "hard_credit"
    for m in _HARD_CREDIT_MARKERS:
        if m.lower() in body_l or m in body:
            return "hard_credit"

    # 6. 通用限流
    if status == 429:
        return "soft_rate"
    for m in ("rate limit", "rate-limit", "too many requests",
              "限流", "请求过于频繁", "频率过高"):
        if m in body_l or m in body:
            return "soft_rate"

    # 7. 其余
    if status == 404:
        return "not_found"
    if status >= 500:
        return "server"
    # 408 请求超时 / 425 Too Early：瞬时，换号重试即可，绝不能算客户端错误。
    if status in (408, 425):
        return "server"
    # 401 上游鉴权失效：通常是该账号 token 过期/被吊销。
    # 换号能立刻恢复服务，因此归入可重试，而不是把 401 透传给客户端。
    if status == 401:
        return "session_dead"
    if status == 403:
        if code:
            # A business rejection is not evidence of an IP/WAF block.
            return 'client'
        # 走到这里说明 403 但**没有业务信封** —— 典型是 APISIX/WAF 拦截页或空体。
        # 账号级软冷却 + fail-fast（多号同时命中则判定出口 IP 被拦）。
        return "waf"
    if status >= 400:
        return "client"
    # 8. HTTP 200 但体内是上游错误信封（JSON-RPC -32603 / ENOSPC / error 字段）。
    #    放在最后：具体业务码（6004/11102/12153…）优先级更高，只有它们都不匹配
    #    时才按「上游内部故障」处理。真实故障：客户端 10000 的底层就是这个。
    if status == 200 and body and _looks_like_inband_error(body):
        return "upstream_internal"
    if status == 200 and body and _sse_has_error_event(body):
        return "upstream_internal"
    return "transport"  # 网络层/无响应状态


_CREDIT_RE = re.compile(r"x\s*([0-9]+(?:\.[0-9]+)?)")


def _aggregate_chat_sse(sse_text: str) -> dict:
    """把上游 chat SSE 聚合成一个非流式 `chat.completion` 对象。

    上游 `/v2/chat/completions` 只支持流式，所以 `stream: false` 的客户端
    必须在网关内部聚合。**这个函数是必需的，不是优化**：若直接把 SSE 原样
    返回给 `stream: false` 的调用方，OpenAI SDK 会拿到 `text/event-stream`
    去做 `json.loads`，直接抛 JSONDecodeError —— 非流式调用 100% 失败。

    合并规则与 `converter._collect_stream` 保持一致（两边必须同源，否则
    直连网关与后台网关对同一请求会给出不同的响应形状）：

      * `delta.content` 拼接为 `message.content`
      * `delta.reasoning_content` 拼接为 `message.reasoning_content`
        （思维链不能丢，见 converter.py 的同类注释）
      * `delta.tool_calls` 按 `index` 聚合、`arguments` 分片拼接
      * `usage` 取最后一个出现的事件
      * 兼容上游偶发回 `message` 而非 `delta` 的形态
    """
    content_parts: list[str] = []
    reasoning_parts: list[str] = []
    tool_calls: dict[int, dict] = {}
    model: str | None = None
    finish_reason: str | None = None
    usage: dict | None = None
    saw_content_delta = False
    created = None
    resp_id = ""

    for line in sse_text.splitlines():
        line = line.strip()
        if not line or not line.startswith("data:"):
            continue
        payload = line[len("data:"):].strip()
        if payload in ("", "[DONE]"):
            continue
        try:
            chunk = json.loads(payload)
        except Exception:
            continue
        if not isinstance(chunk, dict):
            continue
        model = chunk.get("model") or model
        resp_id = chunk.get("id") or resp_id
        created = chunk.get("created") or created
        if isinstance(chunk.get("usage"), dict):
            usage = chunk["usage"]
        for choice in (chunk.get("choices") or []):
            if not isinstance(choice, dict):
                continue
            if choice.get("finish_reason"):
                finish_reason = choice["finish_reason"]
            delta = choice.get("delta") or {}
            if delta.get("content"):
                content_parts.append(delta["content"])
                saw_content_delta = True
            if delta.get("reasoning_content"):
                reasoning_parts.append(delta["reasoning_content"])
            msg = choice.get("message") or {}
            if not saw_content_delta and msg.get("content"):
                content_parts.append(msg["content"])
            if not reasoning_parts and msg.get("reasoning_content"):
                reasoning_parts.append(msg["reasoning_content"])
            for tc in (delta.get("tool_calls") or msg.get("tool_calls") or []):
                if not isinstance(tc, dict):
                    continue
                idx = tc.get("index", 0)
                slot = tool_calls.setdefault(
                    idx, {"id": None, "name": None, "arguments": ""})
                if tc.get("id"):
                    slot["id"] = tc["id"]
                fn = tc.get("function") or {}
                if fn.get("name"):
                    slot["name"] = fn["name"]
                if fn.get("arguments"):
                    slot["arguments"] += fn["arguments"]

    tcs = None
    if tool_calls:
        tcs = [
            {"id": v["id"], "type": "function",
             "function": {"name": v["name"], "arguments": v["arguments"]}}
            for _, v in sorted(tool_calls.items())
        ]
        finish_reason = finish_reason or "tool_calls"

    message: dict = {"role": "assistant",
                     "content": "".join(content_parts) or None}
    if reasoning_parts:
        message["reasoning_content"] = "".join(reasoning_parts)
    if tcs:
        message["tool_calls"] = tcs

    out: dict = {
        "id": resp_id or f"chatcmpl-{os.urandom(12).hex()}",
        "object": "chat.completion",
        "created": created or int(time.time()),
        "model": model or "",
        "choices": [{"index": 0, "message": message,
                     "finish_reason": finish_reason or "stop",
                     "logprobs": None}],
    }
    if usage is not None:
        out["usage"] = usage
    return out


def _parse_usage(sse_text: str) -> dict:
    """从 chat SSE 文本里找最后一个带 usage 的事件，解析 credits 与 token 明细。

    返回 {"credits", "prompt_tokens", "completion_tokens", "total_tokens", "cached_tokens"}。
    上游通常只在最后一个事件回传 usage（配合 stream_options.include_usage=True）。

    积分字段优先级：usage.credits > usage.credit > usage.cost，均缺失时返回 credits=None，
    由调用方按模型倍率估算（倍率单位为「每千 token」）。
    """
    credits = None
    prompt_tokens = completion_tokens = total_tokens = cached_tokens = None
    for line in sse_text.splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        payload = line[len("data:"):].strip()
        if payload in ("", "[DONE]"):
            continue
        try:
            obj = json.loads(payload)
        except Exception:
            continue
        usage = obj.get("usage")
        if not isinstance(usage, dict):
            continue
        # 桌面端源码读取 usage.credit / usage.credits；旧协议有 usage.cost，一并兼容。
        cred = usage.get("credits")
        if cred is None:
            cred = usage.get("credit")
        if cred is None and isinstance(usage.get("cost"), (int, float)):
            cred = usage.get("cost")
        if cred is not None:
            cred_str = str(cred).strip()
            # 兼容 "x 100" / "x100" 以及纯数字 "100" / "100.5"
            m = _CREDIT_RE.search(cred_str)
            if m:
                credits = float(m.group(1))
            else:
                try:
                    credits = float(cred_str)
                except ValueError:
                    pass
            _logger.debug("parse_usage credit raw=%r parsed=%s", cred, credits)
        if usage.get("prompt_tokens") is not None:
            prompt_tokens = usage["prompt_tokens"]
        if usage.get("completion_tokens") is not None:
            completion_tokens = usage["completion_tokens"]
        if usage.get("total_tokens") is not None:
            total_tokens = usage["total_tokens"]
        # 缓存命中 token：OpenAI 标准在 prompt_tokens_details.cached_tokens
        cached = None
        ptd = usage.get("prompt_tokens_details")
        if isinstance(ptd, dict):
            cached = ptd.get("cached_tokens")
        if cached is None and usage.get("cached_tokens") is not None:
            cached = usage["cached_tokens"]
        if cached is not None:
            cached_tokens = cached
    return {
        "credits": credits,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "cached_tokens": cached_tokens,
    }
