"""WorkBuddy 单账号会话（原 admin/backend.py 的 AccountSession）。

账号凭据存于数据库；会话在内存中读取与刷新，用完写回数据库。
迁移规则：此模块只允许依赖 admin.providers.workbuddy.* 与本文件显式导入的模块。
"""
from __future__ import annotations

import json
import re
import time
import uuid
import unicodedata
from contextlib import contextmanager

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
from admin.providers.workbuddy.credential import CredentialManager
from admin.providers.workbuddy.ardot import _ArdotMixin  # noqa: E402


class AccountSession(_ArdotMixin):
    """把一个账号的 auth_json 包成可用的后端会话。"""

    def __init__(self, auth_json: str):
        self._http = None
        self.cm = CredentialManager.from_json(auth_json)

    @contextmanager
    def http_client(self, timeout=15):
        """Reuse TLS connections throughout one account's task run."""
        if self._http is None:
            self._http = httpx.Client(timeout=timeout, limits=HTTP_LIMITS)
        self._http.timeout = httpx.Timeout(timeout)
        yield self._http

    def get_headers(self, extra: dict | None = None) -> dict:
        return self.cm.get_headers(extra=extra)

    def _compensation_request(self, operation: str) -> dict:
        """Official website billing endpoints; both use an empty JSON body."""
        paths = {"status": "/billing/meter/compensation-status",
                 "claim": "/billing/meter/claim-compensation"}
        headers = self.get_headers({"Origin": WEB_BASE,
                                    "Referer": WEB_BASE + "/profile/plans-usage?action=addon"})
        with self.http_client(timeout=15) as client:
            response = client.post(WEB_BASE + paths[operation], headers=headers, json={})
        try:
            payload = response.json()
        except ValueError:
            return {"ok": False, "http": response.status_code, "code": None, "data": {}}
        if not isinstance(payload, dict):
            return {"ok": False, "http": response.status_code, "code": None, "data": {}}
        data = payload.get("data")
        safe = {key: data[key] for key in ("active", "claimed", "credit_num", "validity_period", "end_time")
                if isinstance(data, dict) and key in data and isinstance(data[key], (str, int, float, bool, type(None)))}
        code = payload.get("code")
        code = code if type(code) is int else None
        return {"ok": response.status_code == 200 and code == 0,
                "http": response.status_code, "code": code, "data": safe}

    def compensation_status(self) -> dict:
        return self._compensation_request("status")

    def claim_compensation(self) -> dict:
        return self._compensation_request("claim")

    def fetch_models(self) -> list:
        return self.cm.fetch_models()

    def fetch_model_busy(self, models: list[str]) -> dict:
        """Official desktop endpoint: at most 50 models, five-second timeout."""
        with httpx.Client(timeout=5) as client:
            response = client.post(f"{_converter().BACKEND}/v2/chat/busy", json={"models": models},
                                   headers=self.get_headers(cprofile.risk_headers()))
        response.raise_for_status()
        return response.json()

    def fetch_balance(self) -> dict:
        return self.cm.fetch_balance()

    def fetch_account_profile(self) -> dict:
        """用**上游**取这个凭证对应的真实账号信息（uid / 昵称 / 手机号）。

        用途：验证上传的凭证是不是伪造的。打 5.13+ 的
        `/auth-v2/realms/copilot/accounts/list`：返回账号完全由 Bearer 令牌决定，
        与声明 uid 无关，拿到真实 uid 后可与凭证里的 account.uid 交叉比对。
        """
        from admin.wb_login_cloud import account_from_auth_list
        data = self.cm._request_backend("GET", "/auth-v2/realms/copilot/accounts/list")
        acc = account_from_auth_list(data.get("data") or {})
        if not acc.get("uid"):
            return {}
        return {
            "uid": acc.get("uid") or "",
            "nickname": acc.get("nickname") or "",
            "uin": acc.get("uin") or "",
            "type": acc.get("type") or "",
            "phoneNumber": acc.get("phoneNumber") or "",
            "enterpriseId": acc.get("enterpriseId") or "",
            "enterpriseName": acc.get("enterpriseName") or "",
        }

    def fetch_credit_details(self) -> list[dict]:
        """获取积分明细（每个积分包的总量/剩余/到期时间）。

        通过 summary/paid/free 独立采集与旧接口兼容回退，返回的 list
        附带 metadata。来源不完整时由快照写入层保留上次完整结果。

        对应截图中的「版本基础用量」「权益赠送包」等条目。

        **原样返回上游字段**，不做改名、不做取值决策：
        上游用 `CycleCapacityRemainPrecise`（字符串小数）与
        `CycleCapacityRemain`（整数）两套字段表达同一语义，
        到底该信哪个、`DeductionEndTime`（可能是 2034/2049 的占位值）
        与 `CycleEndTime` 谁是真实到期时间 —— 这些口径判断全部收拢在
            `admin/credits.py::resource_summary`，本方法只负责「把数据取回来」。

        为什么必须这样分层：这里一旦把字段改名成 `remain`/`deduction_end`，
        口径判断就被锁死在取值现场了 —— 而 2034 占位值这个问题正是
        「在取值现场只看 DeductionEndTime」造成的。原来这里还做了一层
        改名，导致 `admin/credits.py` 按上游原名读取时**一个字段都匹配不上**，
        所有包都被判成「无到期时间 / 剩余 0」，调度依据静默失效。
        """
        from admin.billing import collect_billing
        return collect_billing(self.cm._request_backend)

    def fetch_request_usage(self, start_time: str, end_time: str, page_num: int = 1, page_size: int = 10) -> dict:
        """获取模型请求用量（对接 WorkBuddy 已有接口，不自建日志）。"""
        return self.cm._request_backend("POST", "/billing/meter/get-user-request-usage", {
            "startTime": start_time,
            "endTime": end_time,
            "pageNum": page_num,
            "pageSize": page_size,
        })

    # -----------------------------------------------------------------------
    # 每日签到领取 100 积分（Buddy 加油站活动）
    # -----------------------------------------------------------------------

    def get_checkin_status(self) -> dict:
        """查询当前账号的签到活动状态。

        返回后端 data 字段（含 active / today_checked_in / end_time / activity_name 等）。
        end_time 即活动结束时间，是「下次停止领取」配置的依据。
        """
        data = self.cm._request_backend_soft("POST", "/v2/billing/meter/checkin-activity-status", {})
        return data.get("data") or {}

    def claim_daily_checkin(self) -> dict:
        """执行每日签到领取。

        成功返回 {"ok": True, "credit": int, "streak_days": int}；
        业务失败（已领/无资格/活动结束）返回 {"ok": False, "code": int, "status": str}。
        """
        data = self.cm._request_backend_soft("POST", "/v2/billing/meter/daily-checkin", {})
        code = data.get("code")
        payload = data.get("data") or {}
        if code and code != 0:
            return {"ok": False, "code": code, "status": _map_checkin_status(code), "msg": data.get("msg")}
        credit = payload.get("credit")
        if credit is None:
            credit = data.get("credit")
        streak = payload.get("streak_days")
        if streak is None:
            streak = data.get("streak_days")
        return {"ok": True, "credit": credit or 0, "streak_days": streak or 0}

    # -----------------------------------------------------------------------
    # 猫猫旅行（/activity/growth/buddy/*）
    #
    # 流程：同意协议 → 首次领养（+300 积分）→ 派出 → 到站领奖。
    # 域为 chatBase（CN = copilot.tencent.com，不带 /v2 前缀），与 billing 域不同。
    # -----------------------------------------------------------------------

    #: 领养门槛未达标的业务错误关键词（HTTP 400 时出现），属预期而非失败。
    BUDDY_TASK_INCOMPLETE_MARKER = "first_buddy task not completed yet"

    def _growth(self, method: str, path: str, body: dict | None = None) -> dict:
        """发 growth 域请求；返回 {ok, status, code, msg, data}，不抛异常。

        与 billing 域的 `_request_backend_soft` 不同：growth 域的「门槛未达」
        等业务失败走 HTTP 400，需要调用方读取 msg 判定，故这里把结果结构化返回。
        """
        headers = self.cm.get_headers()
        url = f"{_converter().BACKEND}{path}"
        try:
            with self.http_client(timeout=15) as c:
                if method.upper() == "GET":
                    r = c.get(url, headers=headers)
                else:
                    r = c.post(url, headers=headers, json=body if body is not None else {})
        except Exception as e:
            return {"ok": False, "status": 0, "code": None, "msg": f"网络失败: {e}", "data": {}}
        try:
            payload = r.json()
        except Exception:
            return {
                "ok": False, "status": r.status_code, "code": None,
                "msg": f"非 JSON 响应 HTTP {r.status_code}: {r.text[:200]}", "data": {},
            }
        code = payload.get("code")
        ok = r.status_code == 200 and code == 0
        return {
            "ok": ok,
            "status": r.status_code,
            "code": code,
            "msg": payload.get("msg") or "",
            "data": payload.get("data") or {},
        }

    def buddy_info(self) -> dict | None:
        """查询当前猫档案；None 表示无猫（data.buddy 为 null），即尚未领养。"""
        res = self._growth("GET", "/activity/growth/buddy/info")
        if not res["ok"]:
            raise RuntimeError(f"查询猫档案失败: {res['msg']}")
        buddy = res["data"].get("buddy")
        return buddy if isinstance(buddy, dict) and buddy else None

    def buddy_agreement(self) -> dict:
        """同意活动协议（幂等，重复调用无副作用）。"""
        return self._growth("POST", "/activity/growth/buddy/agreement", {"agree": True})

    def buddy_first(self) -> dict:
        """首次领养。成功即发放 300 积分。"""
        return self._growth("POST", "/activity/growth/buddy/first", {})

    def travel_status(self) -> dict:
        """查询猫猫旅行状态：state(idle/traveling/arrived) / record_id / reward_credit。"""
        res = self._growth("GET", "/activity/growth/buddy/travel/status")
        if not res["ok"]:
            raise RuntimeError(f"查询旅行状态失败: {res['msg']}")
        return res["data"] or {}

    def travel_depart(self, location_id: int = 4) -> dict:
        """派出猫旅行。4 个地点收益/时长区间完全相同，固定用 4（古镇客栈）。"""
        return self._growth("POST", "/activity/growth/buddy/travel/depart", {"location_id": location_id})

    def travel_claim(self, record_id: int | None = None) -> dict:
        """领取到站奖励；新接口只接受空 JSON，保留参数兼容旧调用方。"""
        # record_id 曾经是旧接口的必填字段。新版按当前账号唯一的未领取旅程
        # 结算，携带旧字段会被部分网关拒绝，因此统一发空对象。
        return self._growth("POST", "/activity/growth/buddy/travel/claim", {})

    # ------------------------------------------------------------------
    # 成长计划的轻量接口。它们全部复用当前 AccountSession，调度器逐号
    # 直接调用，不经过账号池选号（否则长期低权重账号永远不会活跃）。
    # ------------------------------------------------------------------

    def growth_buddy_quota(self) -> dict:
        return self._growth("GET", "/activity/growth/buddy/quota")

    def growth_buddy_open(self, count: int = 1) -> dict:
        return self._growth("POST", "/activity/growth/buddy/open", {"count": max(1, int(count))})

    def growth_heatmap(self) -> dict:
        """读取活跃地图；data.today.is_active 才代表当天已使用。"""
        return self._growth("GET", "/activity/growth/heatmap")

    def growth_streak(self) -> dict:
        return self._growth("GET", "/activity/growth/streak")

    def growth_redeem(self, tier: str, client_token: str) -> dict:
        return self._growth("POST", "/activity/growth/redeem",
                            {"tier": tier, "client_token": client_token})

    def growth_lottery_chances(self) -> dict:
        return self._growth("GET", "/activity/growth/lottery/chances")

    def growth_lottery_draw(self, client_token: str) -> dict:
        return self._growth("POST", "/activity/growth/lottery/draw",
                            {"client_token": client_token})

    def _is_threshold_not_met(self, res: dict) -> bool:
        """判定「领养门槛未达标」：HTTP 400 + first_buddy 关键词。"""
        return (
            res.get("status") == 400
            and self.BUDDY_TASK_INCOMPLETE_MARKER in str(res.get("msg", "")).lower()
        )

    #: 领养门槛所需的最小对话次数。服务端原文为
    #: "first_buddy task not completed yet (need at least one conversation)"，
    #: 实测发 1 次 chat_request_send 事件即可让 first_buddy 变为 completed。
    BUDDY_GATE_CHATS = 1

    def _clear_buddy_gate(self) -> tuple[bool, str]:
        """尝试清除领养门槛（first_buddy 任务）。

        实测结论：发一次带 chat_request_send 的对话事件，first_buddy 即从
        not_accepted 直接变为 completed，无需先调 accept。事件走的是正常的
        /v2/chat/completions（免费模型 + max_tokens=1，HTTP 200，成本为 0）。

        Returns:
            (是否已达标, 说明文字)
        """
        # A re-login may already have finished the conversation prerequisite.
        try:
            if any(t.get("task_code") == "first_buddy" and
                   t.get("accept_status") in ("completed", "claimed") for t in self.growth_tasks()):
                return True, "首次对话门槛已达标"
        except Exception:
            pass
        for i in range(self.BUDDY_GATE_CHATS):
            try:
                r = self.growth_fire_event(["chat_request_send"])
            except Exception as e:
                return False, f"触发对话异常：{e}"
            if not r.get("ok"):
                return False, f"触发对话失败：{r.get('msg') or r.get('status')}"
            if i + 1 < self.BUDDY_GATE_CHATS:
                time.sleep(1.5)

        # Poll the actual unlock; one fixed 1.5s wait misses delayed onboarding.
        deadline = time.monotonic() + 12
        message = "未找到 first_buddy 任务"
        while True:
            try:
                for t in self.growth_tasks():
                    if t.get("task_code") != "first_buddy":
                        continue
                    if t.get("accept_status") in ("completed", "claimed"):
                        return True, "已完成首次对话，门槛达标"
                    pr = t.get("progress") or {}
                    message = f"对话后仍未达标（{pr.get('current')}/{pr.get('target')}）"
            except Exception:
                message = "首次对话门槛状态查询失败"
            if time.monotonic() >= deadline:
                return False, message
            time.sleep(.5)

    def run_cat_travel(self, location_id: int = 4) -> dict:
        """执行一趟猫猫旅行，返回结构化分步结果（供前端逐步提示）。

        步骤语义：
          - agreement : 无猫时才做，同意活动协议
          - gate      : 无猫且门槛未达标时，补一次对话以解锁领养
          - adopt     : 无猫时才做，首次领养，成功 +300 积分
          - depart    : 空闲时派出
          - claim     : 到站时领奖，reward 为实发积分

        领养门槛：领养要求 first_buddy 任务完成，该任务的条件是
        「至少一次对话」。本流程会自动补上这次对话（免费模型、成本 0），
        因此新手账号也能一次跑通，不需要人工先去聊一句。
        """
        steps: list[dict] = []
        credits = 0

        def add(step: str, ok: bool, message: str, reward: int = 0, skipped: bool = False):
            nonlocal credits
            credits += reward
            steps.append({
                "step": step, "ok": ok, "skipped": skipped,
                "reward": reward, "message": message,
            })

        # ── 1) 查猫档案 ────────────────────────────────────────────────
        try:
            buddy = self.buddy_info()
        except Exception as e:
            add("info", False, str(e))
            return {"ok": False, "credits": credits, "steps": steps,
                    "summary": "查询猫档案失败", "outcome": "error"}

        # ── 2) 无猫则领养 ──────────────────────────────────────────────
        if buddy is None:
            agr = self.buddy_agreement()
            if not agr["ok"]:
                add("agreement", False, f"同意协议失败：{agr['msg'] or agr['status']}")
                return {"ok": False, "credits": credits, "steps": steps,
                        "summary": "同意协议失败", "outcome": "error"}
            add("agreement", True, "已同意活动协议")

            first = self.buddy_first()

            # 门槛未达标：自动补一次对话后再试，避免新手账号必然失败
            if not first["ok"] and self._is_threshold_not_met(first):
                add("gate", True, "领养门槛未达标，自动补一次对话以解锁")
                gate_ok, gate_msg = self._clear_buddy_gate()
                add("gate", gate_ok, gate_msg, skipped=not gate_ok)
                if gate_ok:
                    first = self.buddy_first()

            if first["ok"]:
                # 领养成功发放 300 积分；上游在 data 里回传实际到账值
                data = first.get("data") or {}
                got = int(data.get("credit") or 0)
                energy = int(data.get("energy") or 0)
                reward = got if got > 0 else 300
                msg = f"领养成功，已发放 {reward} 积分"
                if energy:
                    msg += f" + {energy} 能量"
                badge = (data.get("badge") or {}).get("name")
                if badge:
                    msg += f"，解锁徽章「{badge}」"
                add("adopt", True, msg, reward=reward)
                return {"ok": True, "credits": credits, "steps": steps,
                        "summary": msg, "outcome": "adopted"}
            if self._is_threshold_not_met(first):
                add("adopt", True, "本次无法领养：对话门槛未达标", skipped=True)
                return {"ok": True, "credits": credits, "steps": steps,
                        "summary": "本次无法领养（对话门槛未达标）",
                        "outcome": "gate_blocked"}
            add("adopt", False, f"领养失败：{first['msg'] or first['status']}")
            return {"ok": False, "credits": credits, "steps": steps,
                    "summary": "领养失败", "outcome": "error"}

        add("adopt", True, f"已有猫：{buddy.get('name') or buddy.get('id')}", skipped=True)

        # ── 3) 查旅行状态 ──────────────────────────────────────────────
        try:
            st = self.travel_status()
        except Exception as e:
            add("status", False, str(e))
            return {"ok": False, "credits": credits, "steps": steps,
                    "summary": "查询旅行状态失败", "outcome": "error"}

        state = str(st.get("state") or "").strip()
        record_id = int(st.get("record_id") or 0)

        # ── 4) 到站领奖 / 空闲派出 ─────────────────────────────────────
        if state == "arrived":
            cl = self.travel_claim()
            if cl["ok"]:
                reward = int((cl["data"] or {}).get("reward_credit") or 0)
                add("claim", True, f"领奖成功，获得 {reward} 积分", reward=reward)
                outcome = "travel_claimed" if reward > 0 else "travel_none"
            else:
                add("claim", False, f"领奖失败：{cl['msg'] or cl['status']}")
                return {"ok": False, "credits": credits, "steps": steps,
                        "summary": "领奖失败", "outcome": "error"}
        elif state == "idle":
            outcome = "travel_none"
            if st.get("daily_limit_reached"):
                add("depart", True, "今日已派出过，明日 00:00 后可再次派出", skipped=True)
            else:
                dp = self.travel_depart(location_id)
                if dp["ok"]:
                    add("depart", True, "已派出猫咪旅行，到站后可领奖")
                else:
                    add("depart", False, f"派出失败：{dp['msg'] or dp['status']}")
                    return {"ok": False, "credits": credits, "steps": steps,
                            "summary": "派出失败", "outcome": "error"}
        elif state == "traveling":
            outcome = "traveling"
            add("depart", True, f"猫咪正在旅行中（record={record_id}），到站后可领奖",
                skipped=True)
        else:
            outcome = "unknown"
            add("status", True, f"未知旅行状态 {state!r}，未执行动作", skipped=True)

        total = sum(s["reward"] for s in steps)
        if total > 0:
            summary = f"完成，共获得 {total} 积分"
        else:
            summary = "完成，本次无新增积分"
        return {"ok": True, "credits": credits, "steps": steps,
                "summary": summary, "outcome": outcome}

    # -----------------------------------------------------------------------
    # 成长计划任务（/v2/activity/growth/tasks*）
    #
    # 与猫猫旅行同域（chatBase）。完整流程：
    #   拉列表 → 参与(accept) → 触发行为 → 领奖(claim)
    #
    # 关键机制（逆向得出）：任务进度由「请求体里的 extra_vars.growthEvent」
    # 驱动，而非独立的上报接口。事件形如：
    #   extra_vars.growthEvent = '[{"eventCode":"chat_request_send","id":"<会话ID>"}]'
    # 服务端只按 eventCode 记账，不校验模型是否真的被调用。
    # -----------------------------------------------------------------------

    def growth_tasks(self) -> list[dict]:
        """拉取成长任务列表（含进度与状态）。"""
        res = self._growth("GET", "/v2/activity/growth/tasks")
        if not res["ok"]:
            raise RuntimeError(f"拉取任务列表失败: {res['msg']}")
        return res["data"].get("tasks") or []

    def growth_accept(self, task_codes: list[str]) -> dict:
        """批量参与任务。

        未参与（not_accepted）的任务不会累计进度，必须先 accept。

        返回 `{task_code: status}`，status 为 `accepted` / `already_accepted` /
        `error`。

        ⚠️ **失败不抛异常**：上游在 HTTP 200 的信封里回
        `{"status": "error", "message": "..."}`。所以调用方**必须**检查
        status，只看有没有抛异常会把「参与失败」当成功 —— 后面照样发事件、
        照样报成功，实际一个都没计入。

        上游的 `message` 是排查的关键（实测它会直接告诉你原因，例如
        `prerequisite not met: first_buddy (no buddy instance found)`），
        这里顺手缓存下来供 `last_accept_message()` 取用。
        """
        res = self._growth("POST", "/v2/activity/growth/tasks/accept",
                           {"task_codes": list(task_codes)})
        if not res["ok"]:
            raise RuntimeError(f"参与任务失败: {res['msg']}")
        out: dict[str, str] = {}
        self._accept_msgs = {}
        for r in (res["data"].get("results") or []):
            code = r.get("task_code")
            out[code] = r.get("status")
            if r.get("message"):
                self._accept_msgs[code] = str(r["message"])
        return out

    def last_accept_message(self, task_code: str) -> str:
        """取上一次 `growth_accept` 里该任务的失败原因（没有则空串）。"""
        return getattr(self, "_accept_msgs", {}).get(task_code, "")

    def growth_claim(self, task_code: str) -> dict:
        """领取单任务奖励。

        注意路径形态与其它 growth 接口不同：是 /activity/growth/tasks/{code}/claim
        （无 v2 前缀，任务码在路径中，POST 空体）。
        """
        return self._growth("POST", f"/activity/growth/tasks/{task_code}/claim")

    def growth_profile(self) -> dict:
        """成长档案（等级 / 已完成数等）。"""
        res = self._growth("GET", "/v2/activity/growth/profile")
        return res["data"] if res["ok"] else {}

    def growth_fire_event(self, event_codes: list[str], model: str = "hy3",
                          event_id: str | None = None,
                          conversation_id: str | None = None) -> dict:
        """通过带 growthEvent 的模型请求触发任务进度。

        发的是一个「完全合法」的请求（正常响应 200），避免在上游留下
        异常日志：真实模型 + max_tokens=1，只取最小输出。
        默认用免费 0 倍率模型（hy3），成本为零。

        Args:
            event_codes: 事件名列表，如 ["chat_request_send"]。
            model: 使用的模型，默认免费模型。
            event_id: 事件 id（会写入 growthEvent）。
            conversation_id: 会话 id，用于服务端去重与归因。
        """
        # 会话 id 必须每个账号、每次调用都不同。
        # 之前这里是一个硬编码的假 UUID，导致所有账号共用同一个会话 id ——
        # 这种「多账号同会话」是很容易被批量识别的特征，也影响服务端归因。
        conv = conversation_id or event_id or str(uuid.uuid4())
        events = [{"eventCode": c, "id": conv} for c in event_codes]
        body = {
            "model": model,
            "stream": True,
            "max_tokens": 1,  # 最小输出：只为触发记账，不需要真实内容
            "messages": [{"role": "user", "content": "hi"}],
            "extra_vars": {"growthEvent": json.dumps(events, ensure_ascii=False)},
        }
        headers = self.cm.get_headers()
        headers["Content-Type"] = "application/json"
        try:
            with self.http_client(timeout=httpx.Timeout(10, connect=5)) as c:
                with c.stream("POST", f"{_converter().BACKEND}/v2/chat/completions",
                              headers=headers, json=body) as r:
                    status = r.status_code
                    # 读完（或读到足够判断的量）后关闭，避免连接悬挂
                    if status != 200:
                        return {"ok": False, "status": status, "msg": f"HTTP {status}"}
                    deadline = time.monotonic() + 20
                    completed = False
                    for line in r.iter_lines():
                        if time.monotonic() >= deadline:
                            return {"ok": False, "status": status, "msg": "任务对话超时"}
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            completed = True
                            break
                        try:
                            chunk = json.loads(data)
                        except (TypeError, ValueError):
                            continue
                        if chunk.get("error"):
                            return {"ok": False, "status": status, "msg": "任务对话返回上游错误"}
                        if any(c.get("finish_reason") for c in chunk.get("choices", [])):
                            completed = True
                            break
                    if not completed:
                        return {"ok": False, "status": status, "msg": "任务对话未完整返回"}
        except Exception as e:
            return {"ok": False, "status": 0, "msg": f"网络失败: {e}"}
        return {"ok": status == 200, "status": status,
                "msg": "" if status == 200 else f"HTTP {status}"}

    # ------------------------------------------------------------------
    # 事件上报（POST /v2/report）
    # ------------------------------------------------------------------
    # 有一部分成长任务不吃 chat/completions 的 growthEvent，而是要求客户端
    # 上报**真实业务事件**。这类事件必须带上与对应客户端一致的指纹头，
    # 否则要么不计数，要么被当成异常客户端。
    #
    # 三个域各有一套形状，不能混用：
    #   billing (codebuddy.cn)     常规业务事件（灵感案例等）
    #   chat    (copilot.tencent.com) 桌面端事件
    #   web     (workbuddy.cn)     浏览器行为（资料库等）
    # ------------------------------------------------------------------

    def _sess_auth(self) -> dict:
        return (self.cm._session() or {}).get("auth") or {}

    def _sess_acct(self) -> dict:
        return (self.cm._session() or {}).get("account") or {}

    def _uid(self) -> str:
        return str(self._sess_acct().get("uid") or "")

    def _nick(self) -> str:
        return str(self._sess_acct().get("nickname") or "")

    def _domain(self) -> str:
        return self._sess_auth().get("domain") or "copilot.tencent.com"

    def _billing_headers(self) -> dict:
        """billing 域头：CLI 形状。"""
        return {
            "Authorization": "Bearer " + (self._sess_auth().get("accessToken") or ""),
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "CLI/2.63.2 CodeBuddy/2.63.2",
            "Origin": BILL_BASE,
            "Referer": BILL_BASE + "/",
            "X-User-Id": self._uid(),
            "X-Domain": self._domain(),
        }

    def _web_headers(self, page_url: str) -> dict:
        """web 域头：浏览器形状。

        X-Domain 必须显式覆盖成 web 域：auth 里的 domain 可能是
        copilot.tencent.com，发往 www.workbuddy.cn 会造成跨域不一致。
        """
        return {
            "Authorization": "Bearer " + (self._sess_auth().get("accessToken") or ""),
            "Accept": "application/json",
            "Content-Type": "application/json",
            "x-client-platform": "web",
            "Origin": WEB_BASE,
            "Referer": page_url,
            "User-Agent": WEB_UA,
            "X-User-Id": self._uid(),
            "X-Domain": WEB_BASE,
        }

    def report_billing_event(self, events: list[dict]) -> dict:
        """向 billing 域上报业务事件。"""
        uid = self._uid()
        arr = []
        for e in events:
            m = dict(e)
            m.setdefault("userId", uid)
            arr.append(m)
        return self._post_report(BILL_BASE + "/v2/report",
                                 self._billing_headers(), arr)

    def report_web_event(self, event_code: str, page_url: str,
                         element_id: str, element_name: str) -> dict:
        """向 web 域上报一次浏览器元素点击（资料库任务用）。"""
        now = int(time.time() * 1000)
        uid = self._uid()
        ev = {
            "eventCode": event_code, "timestamp": now, "reportDelay": 0,
            "pageURL": page_url, "elementId": element_id,
            "elementName": element_name,
            "os": "Win32", "arch": "", "osVersion": "10.0", "userAgent": WEB_UA,
            "machineId": stable_device_id(uid, "webmachine"),
            "userId": uid, "userNickname": self._nick(),
        }
        return self._post_report(WEB_BASE + "/v2/report",
                                 self._web_headers(page_url), [ev])

    def _post_report(self, url: str, headers: dict, events: list[dict]) -> dict:
        """上报事件；返回 {ok, status, code, msg}，不抛异常。"""
        try:
            with self.http_client(timeout=20) as c:
                r = c.post(url, headers=headers, json=events)
        except Exception as e:
            return {"ok": False, "status": 0, "code": None,
                    "msg": f"网络失败: {e}"}
        try:
            payload = r.json()
        except Exception:
            payload = {}
        code = payload.get("code") if isinstance(payload, dict) else None
        ok = r.status_code == 200 and code == 0
        return {"ok": ok, "status": r.status_code, "code": code,
                "msg": "" if ok else f"HTTP {r.status_code} code={code}"}

    def fire_playbook_prompt(self) -> dict:
        """灵感案例任务：上报一次「使用官方案例提示词」。

        事件必须带齐 skills/expertId 等业务字段——上游按内容判断是不是
        真实使用案例，只发一个空壳事件不计数。
        """
        now = int(time.time() * 1000)
        uid = self._uid()
        cid = str(uuid.uuid4())
        ev = {
            "eventCode": "playbook_prompt_send", "timestamp": now,
            "reportDelay": 0, "id": f"pb-{now}", "name": "playbook",
            "type": "other", "promptLength": 12, "isOfficial": 1,
            "skills": "", "skillNames": "", "expertId": "", "expertName": "",
            "categoryId": "", "categoryName": "", "query": "",
            "source": "discover", "conversationId": cid,
            "requestId": f"{cid}-{now}", "ext1": "discover", "userId": uid,
        }
        return self.report_billing_event([ev])

    def fire_library_read(self) -> dict:
        """资料库任务：上报一次资料库介绍页的点击。"""
        return self.report_web_event(
            "web_element_click", LIBRARY_DOC_URL,
            "library_doc_intro_click", "WorkBuddy资料库介绍")

    def _chat_headers(self) -> dict:
        """chat 域头：市场/场景等接口用（CLI 形状，X-Domain 走账号自己的域）。"""
        return {
            "Authorization": "Bearer " + (self._sess_auth().get("accessToken") or ""),
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "CLI/2.63.2 CodeBuddy/2.63.2",
            "Origin": BILL_BASE,
            "Referer": BILL_BASE + "/",
            "X-User-Id": self._uid(),
            "X-Domain": self._domain(),
        }

    def _chat_json(self, path: str, body: dict | None = None) -> dict:
        """向 chat 域发请求并返回 data 段；失败返回 {}。"""
        url = _converter().BACKEND.rstrip("/") + path
        try:
            with self.http_client(timeout=25) as c:
                if body is None:
                    r = c.get(url, headers=self._chat_headers())
                else:
                    r = c.post(url, headers=self._chat_headers(), json=body)
            if r.status_code != 200:
                return {}
            return (r.json() or {}).get("data") or {}
        except Exception:
            return {}

    # ------------------------------------------------------------------
    # 真实对象来源（全部只读；绝不编造 id）
    # ------------------------------------------------------------------
    # 这些任务要求事件里带「真实存在的对象 id」。id 一律从官方接口现拉，
    # 拉不到就放弃该任务，绝不退化成自造 id —— 伪造业务对象一旦被后端
    # 核对就会暴露。
    # ------------------------------------------------------------------

    def _next_index(self, n: int) -> int:
        """返回 0..n-1 的轮转下标，每次调用递增。

        同一个任务要跑 N 次，必须每次用**不同的**对象 id ——
        服务端按 id 去重，重复报同一个 id 只算一次
        （实测 team 任务连报 3 次同一个专家，进度只 +2）。
        用实例计数器而不是时间片，保证连续调用一定取到不同值。
        """
        if n <= 0:
            return 0
        i = getattr(self, "_rotor", 0)
        self._rotor = i + 1
        return i % n

    def fetch_experts(self, team_only: bool = False,
                      keyword: str | None = None, limit: int = 6) -> list[dict]:
        """真实专家列表（市场接口）。team_only 只取专家团。"""
        body: dict = {"page": 1, "page_size": 50}
        if team_only:
            # 市场支持按 expert_type 过滤；不带该参数时 400 个专家里只有 1 个 team
            body["expert_type"] = "team"
        if keyword:
            body["keyword"] = keyword
        data = self._chat_json("/v2/operation-platform/market/expert/list", body)
        out = []
        for e in data.get("experts") or []:
            eid = e.get("expert_id") or e.get("source_id")
            if not eid:
                continue
            etype = e.get("expert_type") or "agent"
            if team_only and etype != "team":
                continue
            out.append({
                "id": eid, "expertType": etype,
                "name": e.get("display_name_zh") or e.get("profession_zh") or eid,
                "category": (e.get("categories") or [""])[0] or "",
                "version": e.get("version") or "",
            })
            if len(out) >= limit:
                break
        return out

    def fetch_scenes(self, limit: int = 6) -> list[dict]:
        """真实场景（模板）列表。"""
        data = self._chat_json("/console/as/support/scenes?locale=zh-CN")
        out = []
        for s in data.get("scenes") or []:
            if s.get("id") is None:
                continue
            out.append({"id": str(s["id"]), "name": s.get("name") or ""})
            if len(out) >= limit:
                break
        return out

    def fetch_appearance_themes(self, keyword: str = "和平精英") -> list[dict]:
        """真实外观主题资源（走 billing 域）。"""
        url = BILL_BASE + "/v2/operation-platform/appearance/resources"
        body = {"platform": "client", "kind": "theme", "version": "2.63.2",
                "lang": "zh-CN"}
        try:
            with self.http_client(timeout=25) as c:
                r = c.post(url, headers=self._chat_headers(), json=body)
            if r.status_code != 200:
                return []
            data = (r.json() or {}).get("data") or {}
        except Exception:
            return []
        out = []
        for x in data.get("resources") or []:
            nm = x.get("name") or ""
            if keyword and keyword not in nm and keyword.lower() not in nm.lower():
                continue
            if not x.get("id"):
                continue
            out.append({"id": x["id"], "name": nm,
                        "vipLevel": x.get("vip_level") or "free",
                        "series": x.get("series") or "craft"})
        return out

    # ------------------------------------------------------------------
    # 具体任务触发器
    # ------------------------------------------------------------------

    def fire_expert_use(self, team_only: bool = False, keyword: str | None = None) -> dict:
        """召唤专家任务：用真实专家 id 上报 expert_actual_use。

        每次调用取一个不同专家（按 uid 轮转，避免永远只报第一个）。
        target 次数由调用方循环完成。
        """
        teams = team_only
        experts = self.fetch_experts(team_only=teams, keyword=keyword, limit=50 if keyword else 12)
        if keyword:
            def normalized(name):
                return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(name))).casefold()
            matches = {str(e["id"]): e for e in experts
                       if normalized(e["name"]) == normalized(keyword)}
            if len(matches) != 1:
                return {"ok": False, "status": 0,
                        "msg": f"指定专家「{keyword}」精确匹配 {len(matches)} 个，未上报，留待下次"}
            experts = list(matches.values())
        if not experts:
            return {"ok": False, "status": 0,
                    "msg": "取不到真实专家 id，跳过（不自造）"}
        e = experts[self._next_index(len(experts))]
        now = int(time.time() * 1000)
        cid = str(uuid.uuid4())
        ev = {
            "eventCode": "expert_actual_use", "timestamp": now, "reportDelay": 0,
            "mode": "CLOUD", "id": e["id"], "name": e["name"],
            "expertTitle": e["name"], "type": e["category"],
            "expertType": "team" if teams else (e["expertType"] or "agent"),
            "source": "builtin", "version": e["version"], "cost": 0,
            "characterCount": 12, "conversationId": cid,
            "requestId": f"{cid}-{now}", "messageId": f"{cid}-{now}",
            "requestModelId": "deepseek-v4-flash",
            "requestModelName": "DeepSeek V4 Flash", "userId": self._uid(),
        }
        result = self.report_billing_event([ev])
        return {**result, "expert_id": e["id"], "expert_name": e["name"]}

    def fire_expert_team(self) -> dict:
        """召唤专家团任务：只取 expert_type=team 的真实团队。"""
        return self.fire_expert_use(team_only=True)

    def fire_template_use(self) -> dict:
        """使用模板任务：用真实场景 id 上报 agent_task_created_with_template。"""
        scenes = self.fetch_scenes(limit=12)
        if not scenes:
            return {"ok": False, "status": 0, "msg": "取不到真实场景 id，跳过"}
        s = scenes[self._next_index(len(scenes))]
        now = int(time.time() * 1000)
        cid = str(uuid.uuid4())
        ev = {
            "eventCode": "agent_task_created_with_template", "timestamp": now,
            "reportDelay": 0, "isCustomModel": True, "id": s["id"],
            "name": s["name"], "requestId": f"{cid}-{now}",
            "conversationId": cid, "userId": self._uid(),
        }
        return self.report_billing_event([ev])

    def fire_lighthouse_expert(self) -> dict:
        """轻量云专家任务：关键词筛出真实轻量云专家后上报。"""
        for kw in ("lighthouse", "轻量云"):
            experts = self.fetch_experts(keyword=kw, limit=5)
            for e in experts:
                name = e["name"] or ""
                if any(k in (e["id"] + name).lower()
                       for k in ("lighthouse", "轻量", "light")):
                    now = int(time.time() * 1000)
                    cid = str(uuid.uuid4())
                    ev = {
                        "eventCode": "expert_actual_use", "timestamp": now,
                        "reportDelay": 0, "mode": "CLOUD", "id": e["id"],
                        "name": name, "expertTitle": name, "type": e["category"],
                        "expertType": e["expertType"] or "agent",
                        "source": "builtin", "version": e["version"], "cost": 0,
                        "characterCount": 12, "conversationId": cid,
                        "requestId": f"{cid}-{now}", "messageId": f"{cid}-{now}",
                        "requestModelId": "deepseek-v4-flash",
                        "requestModelName": "DeepSeek V4 Flash",
                        "userId": self._uid(),
                    }
                    return self.report_billing_event([ev])
        return {"ok": False, "status": 0, "msg": "未找到轻量云专家，跳过"}

    def fire_appearance_skin(self) -> dict:
        """和平精英主题任务：用真实主题 resourceKey 上报换肤。"""
        themes = self.fetch_appearance_themes()
        if not themes:
            return {"ok": False, "status": 0, "msg": "取不到真实主题 id，跳过"}
        t = themes[0]
        now = int(time.time() * 1000)
        ev = {
            "eventCode": "appearance_skin_apply", "timestamp": now,
            "reportDelay": 0, "action": "apply", "source": "settings_close",
            "id": t["id"], "vipLevel": t["vipLevel"], "series": t["series"],
            "type": "unknown", "name": t["name"], "userId": self._uid(),
        }
        return self.report_billing_event([ev])

    # ------------------------------------------------------------------
    # 桌面端事件链（走 chat 域 /v2/report + 桌面指纹）
    # ------------------------------------------------------------------
    # 这几个任务（发现应用 / 企鹅教师助手 / 桌面端对话）上游按「桌面客户端
    # 行为」判定。任务说明里写的「需升级到 5.5.3+」是**客户端侧**的门槛，
    # 服务端只认事件本身，实测直接上报事件链即可完成，无需真的装桌面端。
    # 事件必须带桌面指纹，否则不会被识别为桌面端来源。
    # ------------------------------------------------------------------

    def _desktop_headers(self) -> dict:
        """chat 域桌面指纹请求头。"""
        return {
            "Accept": "application/json, text/plain, */*",
            "Content-Type": "application/json;charset=UTF-8",
            "User-Agent": _desktop_ua(),
            "X-Domain": self._domain(),
            "X-Product": "SaaS",
            "X-Request-ID": stable_device_id(self._uid(), "req")
                            + str(time.time_ns() % 1000000),
            "X-User-Id": self._uid(),
            "Authorization": "Bearer " + (self._sess_auth().get("accessToken") or ""),
        }

    def _desktop_fingerprint(self) -> dict:
        """桌面客户端公共指纹（注入每个事件，覆盖同名业务键）。

        machineId / sessionId 由 uid 稳定派生：同一账号每次上报都是同一台
        「设备」，不要每次随机 —— 频繁换设备反而是异常信号。

        其余字段来自**客户端参数档案**（可后台配置并同步到线上），
        所以线上实例也能报出与真实客户端一致的指纹。
        """
        uid = self._uid()
        now = int(time.time() * 1000)
        fp = cprofile.fingerprint(
            uid,
            machine_id=stable_device_id(uid, "machine"),
            session_id=stable_device_id(uid, "session"),
        )
        fp.update({
            "userId": uid,
            "username": self._nick(),
            "userNickname": self._nick(),
            "timestamp": now,
            "presentAt": now,
        })
        return fp

    def report_desktop_events(self, events: list[dict]) -> dict:
        """向 chat 域批量上报桌面事件（每个事件注入桌面指纹）。"""
        fp = self._desktop_fingerprint()
        arr = []
        for e in events:
            m = dict(e)
            m.update(fp)
            arr.append(m)
        url = _converter().BACKEND.rstrip("/") + "/v2/report"
        try:
            with self.http_client(timeout=25) as c:
                r = c.post(url, headers=self._desktop_headers(), json=arr)
        except Exception as e:
            return {"ok": False, "status": 0, "code": None, "msg": f"网络失败: {e}"}
        try:
            payload = r.json()
        except Exception:
            payload = {}
        code = payload.get("code") if isinstance(payload, dict) else None
        ok = r.status_code == 200 and code == 0
        return {"ok": ok, "status": r.status_code, "code": code,
                "msg": "" if ok else f"HTTP {r.status_code} code={code}"}

    def fire_buddy_app(self) -> dict:
        """发现应用 / 企鹅教师助手：上报五连「进入 Buddy 应用」事件。

        一组事件同时满足 Buddy_App 与 Buddy_App_QQ 两个任务。
        """
        bid, bname = BUDDY_QQ_APP
        ev = []

        def mk(code, extra=None):
            e = {"eventCode": code, "mode": "LOCAL", "buddyId": bid,
                 "buddyName": bname}
            if extra:
                e.update(extra)
            ev.append(e)

        mk("buddyapp_discover_click")
        mk("buddyapp_show", {"elementId": bid, "elementName": bname, "position": 2})
        mk("buddyapp_enter_click", {"elementId": bid, "elementName": bname,
                                    "position": 2, "isFirstPage": "1"})
        mk("buddyapp_auth_confirm_click", {"elementId": bid, "elementName": bname})
        mk("buddyapp_bindaccount_skip_click", {"elementId": bid, "elementName": bname})
        return self.report_desktop_events(ev)

    def fire_desktop_chat(self) -> dict:
        """桌面端对话任务：上报 6 连「桌面端成功对话」事件链。"""
        now = int(time.time() * 1000)
        conv = f"wb-run-rm-{now}"
        reqid = f"{conv}-req"
        return self.report_desktop_events(self._desktop_chat_chain(conv, reqid))

    def fire_design_canvas(self) -> dict:
        """完成 create_canvas：发一条真实设计请求，取**真实**画布 id 后上报遥测。

        为什么不能照抄参考项目
        ----------------------
        `workbuddy2api-panel` 的 runCreateCanvas 是这么做的::

            conv := fmt.Sprintf("wb2api-canvas-%d", ms)
            req  := fmt.Sprintf("wb2api-canvas-req-%d", ms)
            events := DesktopDesignCanvasSequence(conv, req)
            // 其中 open 事件的 id 是：
            "id": "ardot-file-" + requestID[len(requestID)-8:]

        它把一个自造字符串当成画布 id 上报。但官方源码给出的真实 id 口径是
        **纯数字**（`\\bfileId\\s+(\\d+)\\b`，URL 路径 `/file/(\\d+)`）——
        详见本模块顶部的 ARDOT_* 正则。所以 `ardot-file-xxxxxxxx` 在形状上就
        不可能是真实画布 id。

        同一个参考项目自己在专家任务里明确写过：「expert_actual_use 的 id 必须
        是平台上真实存在的专家（编造 id 不计数）」「requestId 必须是服务端返回
        的 id —— 自造 UUID 不计数」。它在画布上却自造 id，属于自相矛盾的取巧：
        即便某次因为口径宽松而计了分，也是在往上游灌伪造业务对象，账号风险
        由使用者承担。本项目不做这种事。

        正确做法（本实现，已实测打通）
        ------------------------------
        官方 ardot 遥测源码里的 appId 是 `ardot/create_design` —— 它对应的是
        **Ardot MCP 工具** `create_design`。工具由 MCP Host（Agent CLI）执行，
        而不是 chat/completions 服务端：官方 mcp-app-policy 明确
        「Host 不再 bootstrap tools/call」。所以真实 fileId 只能来自我们自己
        调 Ardot MCP：

          1. `fetch_ardot_token()` 用账号凭据换 Ardot access token
             （实测 `https://www.workbuddy.cn/v2/as/connector/oauth/ardot/
             accesstoken` → `{"code":0,"data":{"access_token":...}}`，
             不需要交互式授权）；
          2. `initialize` + `tools/call create_design`（实测该端点
             `https://ardot.tencent.com/mcp` 可用，26 个工具含 create_design）；
          3. 取回**真实**的纯数字 fileId；
          4. 用这个真实 id 上报 wbx_design_canvas_task_create / _open。

        拿不到真实 id 时如实返回失败（**绝不补一个假的**）。

        Returns:
            {"ok": bool, "file_id": str, "url": str, "conversation_id": str,
             "msg": str, "events": dict}
            file_id 为空即表示未能取得真实画布 id（未上报画布事件）。
        """
        conv = f"wb-conv-{int(time.time() * 1000)}"
        req_id = f"wb-req-{int(time.time_ns())}"
        out: dict = {"ok": False, "file_id": "", "url": "",
                     "conversation_id": conv, "msg": "", "events": {}}

        # -- 1) 通过 Ardot MCP 真正创建画布，拿真实 fileId --
        try:
            file_id, file_url = self.create_ardot_canvas(ARDOT_DEFAULT_FILE_NAME)
        except Exception as e:
            out["msg"] = f"未能创建真实画布，已跳过上报（不自造 id）：{e}"
            return out
        if not file_id:
            out["msg"] = "未取得真实画布 id，已跳过上报（不自造 id）"
            return out
        out["file_id"] = file_id
        out["url"] = file_url or f"{ARDOT_BASE}/file/{file_id}"

        # -- 2) 用真实 id 上报画布遥测 --
        # 事件体字段与官方 reportArdotDesignToolResult 对齐：
        #   task_create: conversationId/requestId/source/name/inputLength/id/cost/isSuccessful
        #   open:        conversationId/requestId/id/source/type/cost/isSuccessful
        events = self._desktop_chat_chain(conv, req_id,
                                          input_length=len(ARDOT_CANVAS_PROMPT))
        events.append({
            "eventCode": "wbx_design_canvas_task_create",
            "conversationId": conv, "requestId": req_id,
            "source": "summon_keyword", "isCustomModel": False,
            "name": ARDOT_DEFAULT_FILE_NAME,
            "inputLength": len(ARDOT_CANVAS_PROMPT),
            "id": file_id, "cost": 12000, "isSuccessful": True,
        })
        events.append({
            "eventCode": "wbx_design_canvas_open",
            "conversationId": conv, "requestId": req_id,
            "id": file_id, "source": "summon_keyword", "type": "page",
            "cost": 13000, "isSuccessful": True,
        })
        res = self.report_desktop_events(events)
        out["events"] = res
        out["ok"] = bool(res.get("ok"))
        out["msg"] = (f"已创建真实画布 id={file_id} 并上报遥测"
                      if out["ok"] else
                      f"画布已创建（id={file_id}）但遥测上报失败：{res.get('msg')}")
        return out

    def updated_json(self) -> str:
        return self.cm.export_json()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        if self._http is not None:
            self._http.close()
            self._http = None
