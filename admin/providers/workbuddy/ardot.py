"""WorkBuddy Ardot 设计画布交互（原 AccountSession 的 Ardot 部分）。"""
from __future__ import annotations

import base64
import json
import os
import re
import time
import uuid
import unicodedata
from pathlib import Path

import httpx

from admin import client_profile as cprofile
from admin.providers.workbuddy.constants import (
    ARDOT_BASE,
    ARDOT_CANVAS_PROMPT,
    ARDOT_CREATED_RE,
    ARDOT_DEFAULT_FILE_NAME,
    ARDOT_FILE_ID_RE,
    ARDOT_FILE_IN_PATH_RE,
    ARDOT_MCP_URL,
    BILL_BASE,
    BUDDY_QQ_APP,
    DESKTOP_UA,
    HTTP_LIMITS,
    LIBRARY_DOC_URL,
    WEB_BASE,
    WEB_UA,
    _PROFILE_AT_IMPORT,
    _desktop_ua,
    _extract_ardot_file_id,
    parse_auth_meta,
    stable_device_id,
)

class _ArdotMixin:
    def _ardot_mcp_call(self, token: str, method: str, params: dict | None = None,
                        rid: int = 1) -> dict:
        """向 Ardot MCP 端点发一次 JSON-RPC 调用，返回解析后的响应 dict。

        Ardot MCP 是 streamable HTTP：响应可能是 event: message + data: {...}
        的 SSE 形态，也可能是裸 JSON。两种都要能吃下（实测返回 SSE）。
        """
        headers = {
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": "2025-06-18",
        }
        body: dict = {"jsonrpc": "2.0", "id": rid, "method": method}
        if params is not None:
            body["params"] = params
        with self.http_client(timeout=httpx.Timeout(25, connect=5)) as c:
            with c.stream("POST", ARDOT_MCP_URL, headers=headers, json=body) as r:
                if r.status_code >= 400:
                    raise RuntimeError(f"Ardot MCP HTTP {r.status_code}")
                if "text/event-stream" not in r.headers.get("content-type", ""):
                    obj = json.loads(r.read())
                    if isinstance(obj, dict) and obj.get("id") == rid:
                        return obj
                    raise RuntimeError("Ardot MCP 响应 id 不匹配")
                # MCP may keep the SSE connection alive after the RPC result.
                # Return on our matching result rather than waiting for EOF.
                deadline = time.monotonic() + 30
                data = []
                for line in r.iter_lines():
                    if time.monotonic() >= deadline:
                        raise RuntimeError("Ardot MCP 等待结果超时")
                    if line.startswith("data:"):
                        data.append(line[5:].lstrip())
                    elif not line and data:
                        try:
                            obj = json.loads("\n".join(data))
                        except ValueError:
                            obj = None
                        data = []
                        if isinstance(obj, dict) and obj.get("id") == rid:
                            return obj
                if data:
                    try:
                        obj = json.loads("\n".join(data))
                    except ValueError:
                        obj = None
                    if isinstance(obj, dict) and obj.get("id") == rid:
                        return obj
                raise RuntimeError("Ardot MCP 未返回匹配的调用结果")

    def create_ardot_canvas(self, file_name: str = "") -> tuple[str, str]:
        r"""通过 Ardot MCP 真正创建一个画布，返回 (file_id, file_url)。

        这是 create_canvas 的**唯一**正确来源，依据全部来自官方源码 + 实测：

          1. ``ensure_ardot_connected()`` 确保账号已绑定 Ardot（未绑定的账号
             取不到 token，见 ``connect_ardot`` 的文档）；
          2. ``fetch_ardot_token()`` 换 Ardot access token（官方
             access-token.ts 的 /v2/as/connector/oauth/ardot/accesstoken）；
          3. ``initialize`` + ``tools/call create_design``（实测工具存在，
             入参只有可选的 ``fileName``）；
          4. 从返回结果里取**真实**的纯数字 fileId。

        为什么不能像参考项目那样自造 id：官方源码的 id 口径是纯数字
        （``\bfileId\s+(\d+)\b``、URL 路径 ``/file/(\d+)``），
        ``ardot-file-xxxxxxxx`` 形状上就不可能是真实画布。
        拿不到真实 id 时本函数**抛异常**，由调用方如实记为失败，绝不伪造。

        Returns:
            (file_id, file_url)，如 ``("693499159567438",
            "https://ardot.tencent.com/file/693499159567438")``。
        """
        token = self.fetch_ardot_token()
        if not token:
            # 未绑定的账号（实测 15 个里有 10 个）先建立 Ardot 绑定再重试一次。
            # 不这么做的话，这些账号的 create_canvas 会永远失败。
            state = self.ardot_status()
            res = self.connect_ardot()
            token = self.fetch_ardot_token()
            if not token:
                raise RuntimeError(
                    "未能换取 Ardot access token"
                    f"（绑定态={state or '未知'}；connect={res.get('msg')}）")
            raise RuntimeError("未能换取 Ardot access token")
        # initialize：建立 MCP 会话（无状态端点，这里不需要回传 session id）
        self._ardot_mcp_call(token, "initialize", {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "workbuddy2api", "version": "1.0"},
        }, rid=1)
        args: dict = {}
        if file_name:
            args["fileName"] = file_name
        resp = self._ardot_mcp_call(token, "tools/call", {
            "name": "create_design", "arguments": args,
        }, rid=2)
        if resp.get("error"):
            raise RuntimeError(f"create_design 失败: {resp['error']}")
        result = resp.get("result") or {}
        if result.get("isError") is True:
            raise RuntimeError(f"create_design 报错: {result}")

        # 解析真实 fileId：结构化字段优先，其次文本形态
        file_id = _extract_ardot_file_id(result)
        if not file_id:
            raise RuntimeError(f"create_design 未返回可识别的 fileId: {str(result)[:300]}")
        return file_id, f"{ARDOT_BASE}/file/{file_id}"


    def _desktop_chat_chain(self, conv: str, req_id: str,
                            input_length: int = 24) -> list[dict]:
        """构造 6 连桌面对话事件链（对话任务与画布任务共用同一形状）。

        画布的 task_create / open 事件在官方实现里是与对话链一同上报的
        （DesktopDesignCanvasSequence 开头就调 DesktopChatSequence），
        所以这里复用同一形状，保证事件包完整、可归因到同一次对话。

        Args:
            input_length: chat_request_send 里声称的输入长度。对话任务沿用
                原实现的 24；画布任务传画布 prompt 的真实长度，避免事件体
                自相矛盾（声称 24 却发了几十字的 prompt）。
        """
        now = int(time.time() * 1000)
        msgid = f"{conv}-user"
        mid = "fast-model"
        ev: list[dict] = []

        def mk(code: str, extra: dict) -> None:
            e = {"eventCode": code}
            e.update(extra)
            ev.append(e)

        mk("agent_task_created", {
            "source": "LOCAL", "name": "working", "task_target": "local",
            "mode": "craft", "requestModelId": mid, "requestModelName": mid,
            "has_repo": False, "repo_type": "none", "workspace_type": "empty",
            "has_connector": False, "connector_types": [], "has_mention": False,
            "mention_types": [], "has_template": False, "action": "",
            "template_name": "", "has_expert": False, "expert_id": "",
            "expert_name": "", "expert_industry_id": "", "has_skill": False,
            "skill_names": [], "conversationId": conv, "messageId": msgid,
            "buddyId": "", "buddyName": ""})
        mk("chat_message_send", {
            "messageId": msgid + "-assistant", "historyCount": 0,
            "isContextTruncated": False, "currentStepCount": 1, "traceId": req_id,
            "rootRequestId": req_id, "parentConversationId": conv,
            "agentName": "cli", "agentType": "main"})
        mk("chat_request_send", {
            "inputLength": input_length, "isPlan": False,
            "isAutoExecuteTerminal": False, "isAutoModify": False,
            "codebaseEnable": False, "maxToken": 0, "maxSteps": 500,
            "temperature": 0, "maxRetries": 0, "mentionContexts": [],
            "knowledgeId": [], "knowledgeName": [], "codebaseId": "",
            "mentionContextCount": 0, "command": "", "recommendId": "",
            "skillId": "", "skillCount": 0, "totalCount": 0, "traceId": req_id,
            "rootRequestId": req_id, "parentConversationId": conv,
            "agentName": "cli", "agentType": "main",
            "codebuddy.session_id": conv,
            "codebuddy.conversation_request_id": req_id})
        mk("chat_message_response", {
            "messageId": msgid + "-assistant", "responseModelId": mid,
            "inputToken": 120, "outputToken": 80, "totalToken": 200,
            "cachedTokens": 0, "cachedWriteTokens": 0, "cachedMissTokens": 0,
            "isSuccessful": True, "messageErrorCode": "", "finishReason": "stop",
            "firstTokenAt": now, "traceId": req_id, "conversationId": conv,
            "rootRequestId": req_id, "parentConversationId": conv,
            "agentName": "cli", "agentType": "main",
            "codebuddy.session_id": conv,
            "codebuddy.conversation_request_id": req_id})
        mk("chat_message_status", {
            "messageId": msgid + "-assistant", "messageErrorCode": "0",
            "traceId": req_id, "rootRequestId": req_id,
            "parentConversationId": conv, "agentName": "cli", "agentType": "main"})
        mk("chat_request_response", {
            "mode": "craft", "toolCallCount": 1, "inputToken": 120,
            "outputToken": 80, "totalToken": 200, "cachedTokens": 0,
            "cachedWriteTokens": 0, "cachedMissTokens": 0, "isSuccessful": True,
            "messageErrorCode": "", "finishReason": "stop",
            "rootRequestId": req_id, "parentConversationId": conv})
        return ev

    def _ardot_connector_headers(self) -> dict:
        """调 connector/oauth 接口所需的头（账号自身凭据 + 业务域）。"""
        return {
            "Authorization": "Bearer " + (self._sess_auth().get("accessToken") or ""),
            "Accept": "application/json",
            "Content-Type": "application/json",
            "X-Domain": self._domain() or "www.workbuddy.cn",
            "X-Product": "SaaS",
            "X-User-Id": self._uid(),
            "User-Agent": _desktop_ua(),
            "x-codebuddy-request": "1",
        }

    def _ardot_connector_bases(self) -> list[str]:
        """候选基址：账号业务域优先，再回落 copilot 域（与官方同序）。"""
        domain = self._domain() or "www.workbuddy.cn"
        bases = [f"https://{domain}"]
        if _converter().BACKEND not in bases:
            bases.append(_converter().BACKEND)
        return bases

    def ardot_status(self) -> str:
        """查当前账号在 Ardot 上的连接态：connected / expired / not_connected。"""
        headers = self._ardot_connector_headers()
        for base in self._ardot_connector_bases():
            path = "/v2/as/connector/oauth/ardot/status"
            try:
                with self.http_client(timeout=20) as c:
                    r = c.get(base + path, headers=headers)
                if r.status_code != 200:
                    continue
                obj = r.json()
            except Exception:
                continue
            if isinstance(obj, dict) and obj.get("code") == 0:
                return str((obj.get("data") or {}).get("status") or "")
        return ""

    def connect_ardot(self) -> dict:
        """为账号建立 Ardot 绑定（官方术语：「影子账号」授权）。

        依据官方源码 packages/workbuddy-server/src/ardot/ardot-manager.ts::

            async postConnect(apiDeps, route) {
              return callConnectorOauthApi("POST",
                `/${route}/as/connector/oauth/ardot/connect`, apiDeps,
                { code: "shadow_account_grant" });
            }
            async connectShadowAccount(apiDeps) {
              const r = await this.postConnect(apiDeps, "v2");
              if (r?.code === 0 || isAlreadyConnected(r)) return r;
              return this.postConnect(apiDeps, "console");   // v2 不可用回落
            }
            async revokeShadowAccount(apiDeps) {
              await callConnectorOauthApi("POST",
                `/v2/as/connector/oauth/ardot/revoke`, apiDeps);
            }

        **两个必须踩对的细节**（实测踩过）：

          1. `callConnectorOauthApi(method, path, deps, query, body, ...)` 的
             第 4 个参数是 **query 而不是 body**。`{code: "shadow_account_grant"}`
             会被拼成 `?code=shadow_account_grant`。当成 JSON body 发会拿到
             302 → `code=10001, msg=authorization code empty`，绑定建立不起来。
          2. 「半失效态」自愈：服务端 `t_user_connector` 里还有记录但凭证已失效时，
             `/connect` 会返回 `409 user already connect`（302 回跳到 callback），
             重试多少次都走同一分支 —— 只有先 `/revoke` 清掉记录才能重新绑定。
             官方刻意把判据放在「取票失败」之后：`already connect` 本身不代表
             凭证坏了，记录在且票能取到就该原样放过，此时 revoke 等于白删好绑定。

        Returns:
            {"ok": bool, "msg": str, "status": str, "http": int}
        """
        if not (self._sess_auth().get("accessToken") or ""):
            return {"ok": False, "msg": "账号无 accessToken", "status": "", "http": 0}
        headers = self._ardot_connector_headers()

        def _post(path: str) -> tuple[int, dict, str]:
            for base in self._ardot_connector_bases():
                try:
                    with self.http_client(timeout=25) as c:
                        r = c.post(base + path, headers=headers, json={})
                except Exception as e:
                    last = (0, {}, f"{type(e).__name__}: {e}")
                    continue
                loc = r.headers.get("location", "")
                try:
                    obj = r.json()
                except Exception:
                    obj = {}
                last = (r.status_code, obj if isinstance(obj, dict) else {}, loc)
                # code==0 是真成功；带 location 的 3xx 交由调用方判 already connect
                if r.status_code == 200 and last[1].get("code") == 0:
                    return last
            return last

        def _already_connected(code: int, obj: dict, loc: str) -> bool:
            blob = f"{obj.get('msg') or ''} {loc}"
            return "already connect" in blob or obj.get("code") == 10096

        # 1) 先试 v2
        http, obj, loc = _post(
            "/v2/as/connector/oauth/ardot/connect?code=shadow_account_grant")
        if http == 200 and obj.get("code") == 0:
            return {"ok": True, "msg": "connect 成功", "status": "connected",
                    "http": http}
        # 2) v2 不可用回落 console（already connect 不回落，换路由只有同一个 409）
        if not _already_connected(http, obj, loc):
            http2, obj2, loc2 = _post(
                "/console/as/connector/oauth/ardot/connect?code=shadow_account_grant")
            if http2 == 200 and obj2.get("code") == 0:
                return {"ok": True, "msg": "connect 成功(console)",
                        "status": "connected", "http": http2}
            http, obj, loc = http2, obj2, loc2

        # 3) 半失效态：记录在但票取不到 -> revoke 后重绑
        if _already_connected(http, obj, loc) and not self.fetch_ardot_token():
            try:
                with self.http_client(timeout=25) as c:
                    for base in self._ardot_connector_bases():
                        c.post(base + "/v2/as/connector/oauth/ardot/revoke",
                               headers=headers, json={})
            except Exception:
                pass
            http, obj, loc = _post(
                "/v2/as/connector/oauth/ardot/connect?code=shadow_account_grant")
            if http == 200 and obj.get("code") == 0:
                return {"ok": True, "msg": "revoke 后重绑成功",
                        "status": "connected", "http": http}
            return {"ok": False, "msg": f"重绑失败: {obj.get('msg') or loc or http}",
                    "status": "", "http": http}

        return {"ok": False,
                "msg": f"connect 失败: {obj.get('msg') or loc or f'HTTP {http}'}",
                "status": "", "http": http}

    def ensure_ardot_connected(self) -> bool:
        """确保账号已绑定 Ardot，返回是否可用。

        流程：已 connected 直接放行 → 否则先 connect → 仍不行则判定不可用。
        这是 create_canvas 能落地的前提：未绑定的账号取不到 token。
        """
        st = self.ardot_status()
        if st == "connected" and self.fetch_ardot_token():
            return True
        res = self.connect_ardot()
        if res.get("ok"):
            return bool(self.fetch_ardot_token())
        return bool(self.fetch_ardot_token())

    def fetch_ardot_token(self) -> str:
        """用账号凭据换取 Ardot 的 access token（用于调 Ardot MCP）。

        依据官方源码 packages/workbuddy-server/src/ardot/access-token.ts::

            async function fetchArdotAccessToken(apiDeps, connectError) {
              let response = await callConnectorOauthApi(
                "GET", `/v2/as/connector/oauth/ardot/accesstoken`, apiDeps);
              if (response?.code !== 0) response = await callConnectorOauthApi(
                "GET", `/console/as/connector/oauth/ardot/accesstoken`, apiDeps);
              const accessToken = response?.data?.access_token ?? response?.data?.token;
              ...
            }

        实测（本机真实账号）：`https://www.workbuddy.cn/v2/as/connector/oauth/
        ardot/accesstoken` 返回 `{"code":0,...,"data":{"access_token":"<JWT>",
        "expire_at":...}}` —— 说明**不需要**交互式授权。

        **但绑定是按账号存在的**：只有少数账号天然已绑定，其余多数
        返回 `422 {"code":10101,"msg":"access token not found"}`，必须先调
        `connect_ardot()` 建立绑定（见该方法的文档）。若在这里直接失败即返回空串，
        那些未绑定账号的 create_canvas 会永远做不了。

        返回空串表示换取失败（调用方应放弃去拿真实画布 id，绝不伪造）。
        """
        headers = self._ardot_connector_headers()
        # 与官方一致的降级顺序：先 /v2/ 再 /console/
        paths = ("/v2/as/connector/oauth/ardot/accesstoken",
                 "/console/as/connector/oauth/ardot/accesstoken")
        for base in self._ardot_connector_bases():
            for path in paths:
                try:
                    with self.http_client(timeout=20) as c:
                        r = c.get(base + path, headers=headers)
                    if r.status_code != 200:
                        continue
                    obj = r.json()
                except Exception:
                    continue
                if not isinstance(obj, dict) or obj.get("code") != 0:
                    continue
                data = obj.get("data") or {}
                at = data.get("access_token") or data.get("token")
                if isinstance(at, str) and at:
                    return at
        return ""
