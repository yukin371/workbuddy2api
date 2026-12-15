"""WorkBuddy 原生协议多账号聚合网关（供 WorkBuddy 客户端/原生工具直接接入）。

设计目的
--------
把号池里的多个 WorkBuddy 账号聚合为与官方后端同形的 ``/v2`` 接口，让
WorkBuddy 本身直接复用号池，而不是只服务于 OpenAI / Anthropic 兼容客户端：

  * ``POST /v2/chat/completions``
      原生对话入口。请求/响应不做协议转换，直接使用上游的 SSE 形状；
      选号、会话粘性、在途租约、冷却、失败换号与「提交前缓冲」全部复用
      ``/v1`` 网关的同一套策略，避免两套状态机漂移。
  * 其他 ``/v2/*``
      透明透传给上游：账号信息、模型目录、事件上报等由客户端自身身份完成；
      对话请求才由号池聚合承担。透传使用客户端原 Bearer 时不会切号，
      使用后台 API Key 时借用号池健康账号的凭据。

鉴权
----
  * 后台 API Key（``Authorization: Bearer <key>`` 或 ``X-API-Key``）：
      沿用 Key 的绑定账号 / 公共号池范围与配额检查；
  * 号池中某个启用账号的 accessToken（官方客户端登录态）：
      仅作为「客户端身份」通过鉴权，对话请求使用公共号池中的**其他**账号；
      客户端自己的账号不参与对话选号（避免网关刷新它导致客户端登录态失效），
      其自身接口（如 ``/v2/plugin/accounts``）仍以原令牌透传。

负载均衡与「不中途切号」
------------------------
  * 会话键优先取原生请求体的 conversationId / chatId / sessionId / threadId，
    其次才是首条 user 消息签名；整段对话绑定同一账号并滚动续期。
  * 绑定账号只是并发占满时，选号层等待其租约释放（受请求等待期限约束），
    不会因为瞬时满载把对话切到别的账号；只有账号确实冷却/禁用/模型受限
    或等待超时才回退换号。
  * 流式响应在确认出现真实正文之前只缓冲、不向客户端提交字节，因此提交前
    的账号级失败可以无感换号重试；一旦开始向客户端输出，绝不切换账号，
    上游中途断开时以协议错误事件收尾并如实记账。
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session

from admin import backend, request_metrics, upstream_http
from admin.account_binding import scope_accounts
from admin.config import settings
from admin.db import SessionLocal, get_db
from admin.models import Account
from admin import pool as pool_mod
from admin.pool import POOL
from admin.request_scheduling import SweepBudget, pool_budget, release_connection
from admin.routers import proxy
from admin.security import check_quota, get_key_row
from upstream_compat import StreamCommitBuffer

_logger = logging.getLogger("wd_native")

router = APIRouter(tags=["wd-native"])

#: 透传时从客户端原样带上的头（官方客户端自己的鉴权/指纹/追踪头）。
_PASSTHROUGH_SKIP = frozenset({
    "host", "content-length", "connection", "transfer-encoding",
    "accept-encoding", "keep-alive", "proxy-connection", "upgrade",
})
#: 回给客户端的上游响应头白名单（其余如编码/长度由本响应重算）。
_RESPONSE_HEADERS = ("content-type", "cache-control", "request-id", "x-request-id")


def _error(status: int, message: str, kind: str = "invalid_request_error",
           code: int | None = None) -> JSONResponse:
    code_val = status if code is None else code
    return JSONResponse(status_code=status, content={
        "error": {"message": message, "type": kind, "code": code_val},
        "code": code_val,
        "msg": message,
    })


def _bearer_token(request: Request) -> str:
    auth = request.headers.get("authorization") or ""
    if auth[:7].lower() == "bearer ":
        token = auth[7:].strip()
    else:
        token = (request.headers.get("x-api-key") or "").strip()
    return token


def _access_token(auth_json: str) -> str:
    try:
        data = json.loads(auth_json or "")
    except Exception:
        return ""
    auth = data.get("auth") if isinstance(data, dict) else None
    token = auth.get("accessToken") if isinstance(auth, dict) else None
    return token if isinstance(token, str) else ""


class _Identity:
    """一次原生请求解析出的调用方身份。"""

    __slots__ = ("kind", "key", "account")

    def __init__(self, kind: str, key=None, account=None) -> None:
        self.kind = kind          # "key" | "account" | "disabled"
        self.key = key            # ApiKey | None
        self.account = account    # Account | None（原生客户端自己的账号）

    @property
    def usage_key_id(self) -> int:
        return int(self.key.id) if self.key is not None else 0

    def scope_kwargs(self) -> dict:
        if self.kind == "key" and self.key is not None:
            return {"account_id": getattr(self.key, "account_id", None), "key_id": self.key.id}
        return {}


def _resolve_identity(db: Session, request: Request) -> _Identity | None:
    token = _bearer_token(request)
    if not token:
        return None
    key = get_key_row(db, token)
    if key is not None:
        return _Identity("disabled" if key.status != "active" else "key", key=key)
    # 原生客户端：用号池中某个启用账号的 accessToken 作为客户端登录态。
    for row in db.query(Account).filter(Account.status == "active").all():
        if _access_token(row.auth_json) == token:
            return _Identity("account", account=row)
    return None


def _identity_error(identity: _Identity | None) -> JSONResponse:
    if identity is None:
        return _error(401, "无效或缺失的 WorkBuddy 凭据或 API Key", "auth_error", 401)
    return _error(403, "API Key 已停用", "auth_error", 403)


def _check_identity_quota(identity: _Identity) -> JSONResponse | None:
    if identity.kind != "key" or identity.key is None:
        return None
    try:
        check_quota(identity.key)
    except Exception as exc:
        status = int(getattr(exc, "status_code", 403) or 403)
        detail = getattr(exc, "detail", None)
        if isinstance(detail, dict) and isinstance(detail.get("error"), dict):
            message = detail["error"].get("message") or "API Key 不可用"
            kind = detail["error"].get("type") or "auth_error"
            return _error(status, message, kind, status)
        return _error(status, str(detail or "API Key 不可用"), "auth_error", status)
    return None


def _client_account_exclusions(db: Session, identity: _Identity) -> set[int]:
    """原生客户端自己的账号（及同 uid 记录）不参与对话选号。"""
    if identity.kind != "account" or identity.account is None:
        return set()
    own = identity.account
    ids = {int(own.id)}
    if own.uid:
        ids.update(int(row[0]) for row in db.query(Account.id).filter(Account.uid == own.uid).all())
    return ids


async def _sweep_budget(db: Session, identity: _Identity, model: str) -> SweepBudget:
    if identity.kind == "key" and identity.key is not None:
        return await proxy._blocking_call(pool_budget, db, identity.key, [model])

    def _count() -> int:
        count = (scope_accounts(db.query(Account), None, None)
                 .filter(Account.status == "active").count())
        release_connection(db)
        return count

    return SweepBudget(max(1, await proxy._blocking_call(_count)), 1)


def _prepare_native_body(payload: dict) -> tuple[dict, bool]:
    """保持原生字段不动，只补齐网关需要的「始终向上游要 SSE 与 usage」。"""
    body = dict(payload)
    client_wants_stream = bool(body.get("stream", False))
    body["stream"] = True
    opts = body.get("stream_options")
    opts = dict(opts) if isinstance(opts, dict) else {}
    opts["include_usage"] = True
    body["stream_options"] = opts
    return body, client_wants_stream


def _upstream_error_event(status: int, text: str, kind: str) -> str:
    return json.dumps({"error": {
        "message": text,
        "type": "upstream_error",
        "code": status,
        **proxy._failure_evidence(kind, text, status),
    }}, ensure_ascii=False)


@router.post("/v2/chat/completions")
async def native_chat_completions(request: Request, db: Session = Depends(get_db)):
    """WorkBuddy 原生 chat/completions：号池聚合、会话粘性、提交前换号重试。"""
    identity = _resolve_identity(db, request)
    if identity is None or identity.kind == "disabled":
        return _identity_error(identity)
    denied = _check_identity_quota(identity)
    if denied is not None:
        return denied

    try:
        payload = await proxy._request_json(request)
    except Exception:
        return _error(400, "请求体不是有效 JSON", "invalid_request", 400)
    if not isinstance(payload, dict):
        return _error(400, "请求体必须是 JSON 对象", "invalid_request", 400)

    body, client_wants_stream = _prepare_native_body(payload)
    model = str(body.get("model") or "auto")

    if identity.kind == "key" and identity.key is not None:
        allowed = await proxy._blocking_call(proxy._key_allowed_models, db, identity.key)
        if allowed is not None and model not in ("auto", "") and model not in allowed:
            return _error(403, f"当前 API Key 不允许使用模型 {model}", "model_not_allowed", 403)

    sticky_key = pool_native_session_key(body)
    session_hdr = proxy._session_headers(body, "")
    scope_kwargs = identity.scope_kwargs()
    client_excluded = _client_account_exclusions(db, identity)
    url = f"{settings.BACKEND}/v2/chat/completions"

    async def _stream(aggregate: bool = False):
        db2 = SessionLocal()
        held_uid = ""
        sess_i = None
        try:
            final_model = model
            final_acc_id = 0
            delivered = False
            status_out = 503
            last_err_kind = ""
            last_err_msg = ""
            last_err_status = 0
            rotate_idx = 0
            tried_accounts = 0
            started = time.perf_counter()
            retry_budget = await _sweep_budget(db2, identity, model)
            tried_ids: set[int] = set(client_excluded)

            async with upstream_http.client(request, proxy._stream_timeout(),
                                            backend.HTTP_LIMITS, retry_budget=retry_budget) as client:
                while retry_budget.available():
                    if POOL.waf.active():
                        last_err_kind = "waf"
                        last_err_msg = f"出口 IP 被 WAF 拦截，剩余 {POOL.waf.remaining()}s"
                        break
                    acc_i = await proxy._select_account_with_wait(
                        db2, exclude_ids=tried_ids, min_balance=1, model=model,
                        sticky_key=sticky_key, **scope_kwargs)
                    if acc_i is None:
                        break
                    if not POOL.acquire_account(acc_i):
                        tried_ids.add(acc_i.id)
                        continue
                    tried_accounts += 1
                    tried_ids.add(acc_i.id)
                    held_uid = acc_i.uid or ""
                    retry_budget.consume()
                    request_metrics.mark_attempt(acc_i.id, model)
                    sess_i = await proxy._account_session_async(db2, acc_i)
                    if sess_i is None:
                        POOL.release(held_uid)
                        held_uid = ""
                        continue
                    extra = await proxy._blocking_call(proxy._upstream_extra_headers, request)
                    extra.update(session_hdr)
                    if acc_i.uid:
                        extra["X-Machine-ID"] = backend.stable_device_id(acc_i.uid, "machine")
                        extra["X-Session-ID"] = backend.stable_device_id(acc_i.uid, "session")
                    headers_i = await proxy._blocking_call(proxy._headers_for_attempt, sess_i, extra)
                    try:
                        async with client.stream("POST", url, headers=headers_i, json=body) as r:
                            if r.status_code >= 400:
                                detail = await r.aread()
                                text = (detail[:65536].decode(errors="ignore")
                                        if isinstance(detail, bytes) else str(detail)[:65536])
                                kind = proxy._classify_error(r.status_code, text)
                                await proxy._blocking_call(
                                    proxy._apply_account_policy, db2, acc_i, kind, r.status_code, text,
                                    model=model, reset_at=proxy._error_reset_at(getattr(r, "headers", None), text))
                                await proxy._blocking_call(proxy._maybe_degrade, db2, acc_i)
                                sess_i.close()
                                POOL.release(held_uid)
                                held_uid = ""
                                if kind in proxy._RETRYABLE_KINDS:
                                    last_err_kind, last_err_msg, last_err_status = kind, text, r.status_code
                                    await pool_mod.rotate_backoff_async(min(rotate_idx, 1))
                                    rotate_idx += 1
                                    continue
                                event = _upstream_error_event(r.status_code, text, kind)
                                if aggregate:
                                    yield event
                                else:
                                    yield f"data: {event}\n\n"
                                return

                            final_model = model
                            final_acc_id = acc_i.id
                            buf = StreamCommitBuffer(None)
                            probe = ""
                            collected: list[str] = []
                            committed = False
                            ttfb_at = None
                            async for chunk in r.aiter_text():
                                collected.append(chunk)
                                clean = buf.feed_text(chunk)
                                if buf.committed:
                                    if not aggregate and clean:
                                        ttfb_at = ttfb_at or time.perf_counter()
                                        yield clean
                                    continue
                                probe += chunk
                                # 确认拿到真实正文（而不是 200 包着的错误信封）后才提交；
                                # 提交之后字节已经写给客户端，绝不再切换账号。
                                if proxy._sse_has_content(probe) or len(probe) >= proxy._INBAND_PROBE_MAX:
                                    committed = True
                                    delivered = True
                                    if not aggregate:
                                        head = buf.commit()
                                        if head:
                                            ttfb_at = ttfb_at or time.perf_counter()
                                            yield head
                                    else:
                                        buf.commit()
                                    probe = ""
                            if not aggregate:
                                tail = buf.flush()
                                if tail:
                                    yield tail

                            text = "".join(collected)
                            stream_is_error = bool(text) and (
                                proxy._looks_like_inband_error(text) or proxy._sse_has_error_event(text))
                            can_retry = aggregate or not committed
                            truncated = (not aggregate and not stream_is_error
                                         and proxy._sse_is_truncated(text))

                            if truncated and can_retry:
                                kind = "upstream_internal"
                                await proxy._blocking_call(
                                    proxy._apply_account_policy, db2, acc_i, kind, 200, text[:500], model=model)
                                await proxy._blocking_call(proxy._maybe_degrade, db2, acc_i)
                                sess_i.close()
                                POOL.release(held_uid)
                                held_uid = ""
                                last_err_kind = kind
                                last_err_msg = "上游流被截断（无 finish_reason 与 [DONE]）"
                                _logger.warning(
                                    "原生上游流被截断且尚未提交，换号重试 acc=%s model=%s body=%.160s",
                                    acc_i.uid, model, text)
                                collected.clear()
                                delivered = False
                                await pool_mod.rotate_backoff_async(min(rotate_idx, 1))
                                rotate_idx += 1
                                continue

                            if stream_is_error:
                                kind = proxy._classify_error(200, text)
                                if can_retry:
                                    await proxy._blocking_call(
                                        proxy._apply_account_policy, db2, acc_i, kind, 200, text[:65536],
                                        model=model, reset_at=proxy._error_reset_at(getattr(r, "headers", None), text))
                                    await proxy._blocking_call(proxy._maybe_degrade, db2, acc_i)
                                    sess_i.close()
                                    POOL.release(held_uid)
                                    held_uid = ""
                                    last_err_kind, last_err_msg, last_err_status = kind, text, r.status_code
                                    collected.clear()
                                    delivered = False
                                    if kind in proxy._RETRYABLE_KINDS:
                                        await pool_mod.rotate_backoff_async(min(rotate_idx, 1))
                                        rotate_idx += 1
                                        continue
                                    event = _upstream_error_event(502, text[:2000], kind)
                                    if aggregate:
                                        yield event
                                    else:
                                        yield f"data: {event}\n\n"
                                    return
                                # 已经提交给客户端：收不回字节，不切号，如实记失败并收尾。
                                latency_ms = int((time.perf_counter() - started) * 1000)
                                await proxy._blocking_call(
                                    proxy._apply_account_policy, db2, acc_i, kind, 200, text[:500], model=model)
                                await proxy._blocking_call(
                                    proxy._record_usage, identity.usage_key_id, acc_i.id, model, 0.0, None,
                                    use_case="wd-native", latency_ms=latency_ms,
                                    error_kind=kind)
                                sess_i.close()
                                POOL.release(held_uid)
                                held_uid = ""
                                return

                            if not committed and not aggregate:
                                tail = buf.take_pending()
                                if tail or probe:
                                    ttfb_at = ttfb_at or time.perf_counter()
                                    delivered = True
                                    yield tail if tail else probe
                                    probe = ""

                            if truncated:
                                kind = "upstream_internal"
                                await proxy._blocking_call(
                                    proxy._apply_account_policy, db2, acc_i, kind, 200, text[:500], model=model)
                                await proxy._blocking_call(proxy._maybe_degrade, db2, acc_i)
                                latency_ms = int((time.perf_counter() - started) * 1000)
                                await proxy._blocking_call(
                                    proxy._record_usage, identity.usage_key_id, acc_i.id, model, 0.0, None,
                                    use_case="wd-native", latency_ms=latency_ms,
                                    error_kind=kind)
                                sess_i.close()
                                POOL.release(held_uid)
                                held_uid = ""
                                _logger.warning(
                                    "原生上游流被截断且已提交，补发终止帧 acc=%s model=%s body=%.160s",
                                    acc_i.uid, model, text)
                                # 不切号；补一个标准终止帧让原生客户端正常结束本次流。
                                yield proxy._sse_terminal_stub(final_model)
                                return

                            acc_i.last_used_at = datetime.utcnow()
                            await proxy._blocking_call(proxy._note_success, db2, acc_i)
                            usage = proxy._parse_usage(text)
                            if sticky_key and held_uid:
                                POOL.sticky.bind(sticky_key, held_uid)
                            updated = sess_i.updated_json()
                            sess_i.close()
                            POOL.release(held_uid)
                            held_uid = ""
                            status_out = 200
                            latency_ms = int((time.perf_counter() - started) * 1000)
                            if aggregate:
                                ttfb_at = time.perf_counter()
                            ttfb_ms = int((ttfb_at - started) * 1000) if ttfb_at else None
                            await proxy._blocking_call(
                                proxy._record_usage, identity.usage_key_id, final_acc_id, final_model,
                                usage["credits"], updated,
                                persist_auth=not getattr(sess_i, "_gateway_auth_persisted", False),
                                client_ip=proxy._client_ip(request), use_case="wd-native",
                                prompt_tokens=usage["prompt_tokens"],
                                completion_tokens=usage["completion_tokens"],
                                total_tokens=usage["total_tokens"],
                                cached_tokens=usage["cached_tokens"],
                                ttfb_ms=ttfb_ms, latency_ms=latency_ms,
                                error_kind="success")
                            if aggregate:
                                yield json.dumps(proxy._aggregate_chat_sse(text), ensure_ascii=False)
                            return
                    except asyncio.CancelledError:
                        raise
                    except Exception as e:
                        if delivered:
                            _exc = proxy._exc_text(e)
                            request_metrics.mark_stream_error()
                            latency_ms = int((time.perf_counter() - started) * 1000)
                            await proxy._blocking_call(
                                proxy._apply_account_policy, db2, acc_i, "transport", 0, _exc, model=model)
                            await proxy._blocking_call(
                                proxy._record_usage, identity.usage_key_id, acc_i.id, model, 0.0, None,
                                use_case="wd-native", latency_ms=latency_ms,
                                error_kind="transport")
                            sess_i.close()
                            POOL.release(held_uid)
                            held_uid = ""
                            # 已经输出过字节：绝不中途换号；用协议错误事件明确结束。
                            event = json.dumps({"error": {
                                "message": "上游流中断，请重试", "type": "server_error",
                                "code": "upstream_stream_interrupted"}}, ensure_ascii=False)
                            if aggregate:
                                yield event
                            else:
                                yield f"data: {event}\n\n"
                            return
                        _exc = proxy._exc_text(e)
                        kind = proxy._classify_error(0, _exc)
                        await proxy._blocking_call(
                            proxy._apply_account_policy, db2, acc_i, kind, 0, _exc, model=model)
                        await proxy._blocking_call(proxy._maybe_degrade, db2, acc_i)
                        last_err_kind = kind
                        last_err_msg = _exc
                        last_err_status = proxy._extract_http_status(_exc)
                        sess_i.close()
                        POOL.release(held_uid)
                        held_uid = ""
                        await pool_mod.rotate_backoff_async(min(rotate_idx, 1))
                        rotate_idx += 1
                        continue

            latency_ms = int((time.perf_counter() - started) * 1000)
            err_kind = last_err_kind or ("no_account" if not last_err_msg else "transport")
            await proxy._blocking_call(
                proxy._record_usage, identity.usage_key_id, 0, final_model, 0.0, None,
                use_case="wd-native", latency_ms=latency_ms, error_kind=err_kind)
            err_msg = proxy._exhaustion_message(
                err_kind, last_err_msg, tried_accounts, 1, last_err_status)
            payload_err = {"error": {
                "message": err_msg, "type": "server_error", "code": "service_unavailable",
                **proxy._failure_evidence(err_kind, last_err_msg, last_err_status),
            }, "code": 503, "msg": err_msg}
            if aggregate:
                yield json.dumps(payload_err, ensure_ascii=False)
            else:
                yield f"data: {json.dumps(payload_err, ensure_ascii=False)}\n\n"
        finally:
            if held_uid:
                POOL.release(held_uid)
            if sess_i is not None:
                sess_i.close()
            await proxy._blocking_call(db2.close)

    if client_wants_stream:
        return await proxy._stream_response(_stream())

    agg_out = ""
    async for chunk in _stream(aggregate=True):
        agg_out = chunk
    if not agg_out:
        return _error(503, "号池暂时没有可用账号", "service_unavailable", 503)
    try:
        out = json.loads(agg_out)
    except Exception:
        return _error(502, "网关聚合响应失败", "upstream_error", 502)
    if isinstance(out, dict) and out.get("error"):
        err = out.get("error") or {}
        code = err.get("code")
        status = code if isinstance(code, int) and 400 <= code < 600 else 503
        headers = {"Retry-After": "3"} if status in (429, 502, 503, 504) else {}
        return JSONResponse(status_code=status, content=out, headers=headers)
    return JSONResponse(content=out)


def pool_native_session_key(body: dict) -> str:
    """独立成函数便于单测替换/复用 pool 的原生会话键提取。"""
    return pool_mod.extract_native_session_key(body)


@router.api_route("/v2/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def native_passthrough(rest: str, request: Request, db: Session = Depends(get_db)):
    """其他 WorkBuddy 原生接口透传：客户端自身身份优先，API Key 借用号池账号。"""
    if rest == "chat/completions":
        return _error(405, "请使用 POST /v2/chat/completions", "invalid_request", 405)
    if (not rest or rest.startswith("/") or "\\" in rest or "\x00" in rest
            or any(part in ("..", ".") for part in rest.split("/"))):
        return _error(400, "无效的上游路径", "invalid_request", 400)

    identity = _resolve_identity(db, request)
    if identity is None or identity.kind == "disabled":
        return _identity_error(identity)
    denied = _check_identity_quota(identity)
    if denied is not None:
        return denied

    url = f"{settings.BACKEND}/v2/{rest}"
    if request.url.query:
        url = f"{url}?{request.url.query}"
    body = await request.body() if request.method not in ("GET", "HEAD") else None

    if identity.kind == "account":
        headers = {k: v for k, v in request.headers.items() if k.lower() not in _PASSTHROUGH_SKIP}
        try:
            async with upstream_http.client(request, proxy._stream_timeout(),
                                            backend.HTTP_LIMITS) as client:
                resp = await client.request(request.method, url, headers=headers, content=body)
        except httpx.HTTPError as exc:
            return _error(502, f"上游连接失败：{proxy._exc_text(exc)}", "upstream_error", 502)
        # 客户端自行刷新令牌时把新凭据回写到号池记录，避免客户端身份失配。
        if (rest == "plugin/auth/token/refresh" and resp.status_code == 200
                and identity.account is not None):
            await proxy._blocking_call(
                _persist_refreshed_client_auth, db, int(identity.account.id), resp.content)
    else:
        acc = await proxy._select_account_with_wait(
            db, min_balance=0, model="", sticky_key="", **identity.scope_kwargs())
        if acc is None:
            return _error(503, "号池暂时没有可用账号", "service_unavailable", 503)
        if not POOL.acquire_account(acc):
            return _error(503, "账号繁忙，请稍后重试", "service_unavailable", 503)
        uid = acc.uid or ""
        sess = None
        try:
            sess = await proxy._account_session_async(db, acc)
            if sess is None:
                return _error(502, "账号凭据不可用", "upstream_error", 502)
            extra = await proxy._blocking_call(proxy._upstream_extra_headers, request)
            headers = await proxy._blocking_call(proxy._headers_for_attempt, sess, extra)
            if request.headers.get("content-type"):
                headers["content-type"] = request.headers["content-type"]
            try:
                async with upstream_http.client(request, proxy._stream_timeout(),
                                                backend.HTTP_LIMITS) as client:
                    resp = await client.request(request.method, url, headers=headers, content=body)
            except httpx.HTTPError as exc:
                return _error(502, f"上游连接失败：{proxy._exc_text(exc)}", "upstream_error", 502)
        finally:
            if sess is not None:
                sess.close()
            POOL.release(uid)

    out_headers = {k: resp.headers[k] for k in _RESPONSE_HEADERS if k in resp.headers}
    return Response(content=resp.content, status_code=resp.status_code, headers=out_headers)


def _persist_refreshed_client_auth(db: Session, account_id: int, raw: bytes) -> None:
    """把原生客户端刷新得到的 token 写回账号记录（仅在响应确实含新令牌时）。"""
    try:
        payload = json.loads(raw.decode("utf-8", "ignore"))
    except Exception:
        return
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        return
    new_access = data.get("accessToken")
    if not isinstance(new_access, str) or not new_access:
        return
    row = db.query(Account).filter(Account.id == account_id).first()
    if row is None:
        return
    try:
        stored = json.loads(row.auth_json or "")
    except Exception:
        return
    auth = stored.get("auth")
    if not isinstance(auth, dict):
        return
    next_auth = dict(auth)
    next_auth.update({k: v for k, v in data.items() if isinstance(v, (str, int, float, bool))})
    if "refreshToken" not in data and auth.get("refreshToken"):
        next_auth["refreshToken"] = auth["refreshToken"]
    stored["auth"] = next_auth
    row.auth_json = json.dumps(stored, ensure_ascii=False)
    db.commit()
