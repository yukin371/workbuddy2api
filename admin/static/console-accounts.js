/* ==================== 账号 ==================== */
/**
 * 账号行的「积分到期」单元格 —— **压成一行**。
 *
 * 之前这里渲染 2 个积分包完整明细（名称 + 数量 chip + 进度条），
 * 每包约 50px，把行高撑到 142px，一屏只能看 4 行（原先能看 20 行）。
 * 表格该用来横向扫读对比，明细应去弹窗/积分面板看。
 *
 * 现在：徽标（快到期额度）+ 最近到期的包名与日期 + 包数，全部一行内；
 * 完整逐包明细挂到 `title`，鼠标悬停即可见 —— 信息没丢，只是不占版面。
 */
function accExpiryCell(a) {
  const soon = Number(a.credits_expiring_soon || 0);
  const next = a.credits_next_expiring || [];
  if (!a.credits_synced_at) {
    return `<span class="acc-exp">
      <span class="exp-badge ever">未采集</span>
      <span class="acc-exp-note">点「重新采集」</span></span>`;
  }
  const badge = soon > 0
    ? `<span class="exp-badge soon"><i class="fa-solid fa-fire"></i>${fmtCredit(soon)}</span>`
    : (a.credits_soonest_expire_at
        ? expiryBadge(a.credits_soonest_days_left, false, false)
        : `<span class="exp-badge ever">长期有效</span>`);
  const first = next[0];
  const note = first
    ? `${esc((first.display_name || "积分包").slice(0, 8))} ${esc(first.expire_date || "")}`
    : "无剩余包";
  const cnt = `<span class="acc-exp-note">· ${a.credits_active_package_count || next.length} 包</span>`;
  // 悬停看前 3 个包的完整信息（信息不丢，只不占版面）
  const tip = next.slice(0, 3)
    .map(p => `${p.display_name} 剩 ${fmtCreditExact(p.remaining)}/${fmtCreditExact(p.total)}`
              + `，${p.expired ? "已到期" : p.expire_label}`)
    .join("\n");
  const tipAttr = tip ? ` title="${esc(tip)}"` : "";
  return `<span class="acc-exp"${tipAttr}>${badge}
    <span class="acc-exp-note">${note}</span>${cnt}</span>`;
}

function consoleIcon(name) {
  const paths = {"fa-user-group": "<circle cx=\"9\" cy=\"7\" r=\"3\"/><path d=\"M3 21v-3a6 6 0 0 1 12 0v3m2-17a3 3 0 0 1 0 6m2 4a5 5 0 0 1 2 4v3\"/>", "fa-hourglass-half": "<path d=\"M6 2h12M6 22h12M7 2v5l10 10v5M17 2v5L7 17v5\"/>", "fa-chart-pie": "<path d=\"M21 12a9 9 0 1 1-9-9v9Zm-5-9a9 9 0 0 1 5 5h-5Z\"/>", "fa-key": "<circle cx=\"8\" cy=\"8\" r=\"5\"/><path d=\"m12 12 9 9m-5-5 3-3m-1 5 3-3\"/>", "fa-cubes": "<path d=\"m12 3 8 4v10l-8 4-8-4V7Zm-8 4 8 4 8-4M12 11v10\"/>", "fa-layer-group": "<path d=\"m12 3 10 5-10 5L2 8Zm-9 10 9 5 9-5M3 18l9 5 9-5\"/>", "fa-clock-rotate-left": "<path d=\"M3 4v5h5m-5 0a9 9 0 1 1 0 7M12 7v5l3 2\"/>", "fa-list": "<path d=\"M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01\"/>", "fa-fingerprint": "<path d=\"M4 12a8 8 0 0 1 16 0m-13 5v-5a5 5 0 0 1 10 0v3m-7 5v-8a2 2 0 0 1 4 0v5m-1 5a12 12 0 0 0 4-4M3 16v-1\"/>", "fa-cloud-arrow-up": "<path d=\"M6 18a5 5 0 1 1 1-10 6 6 0 0 1 11 1 4 4 0 0 1 0 8m-6 4V11m-4 4 4-4 4 4\"/>", "fa-gear": "<path d=\"m10 3-1 3-3 1-2 3 2 2v3l2 2 3-1 2 2 3-1 1-3 3-1 1-3-3-2V7l-3-2-2 1Z\"/><circle cx=\"12\" cy=\"12\" r=\"3\"/>", "fa-seedling": "<path d=\"M12 21v-9M12 16C5 16 3 11 3 7c6 0 9 3 9 9Zm0-4c0-6 3-9 9-9 0 6-3 9-9 9Z\"/>", "fa-cat": "<path d=\"m5 9-1-6 6 3h4l6-3-1 6a8 8 0 1 1-14 0Zm4 4h.01M15 13h.01m-4 4h2\"/>", "fa-list-ul": "<path d=\"M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01\"/>", "fa-chart-line": "<path d=\"M3 3v18h18M6 15l4-5 4 3 6-7\"/>", "fa-right-to-bracket": "<path d=\"M14 3h6v18h-6M3 12h12m-4-4 4 4-4 4\"/>", "fa-rotate": "<path d=\"M20 7v5h-5M4 17v-5h5M6 7a7 7 0 0 1 12-1l2 3M4 15l2 3a7 7 0 0 0 12-1\"/>", "fa-file-export": "<path d=\"M12 3H4v18h12v-5M9 10h12m-4-4 4 4-4 4\"/>", "fa-power-off": "<path d=\"M12 2v10M6 5a9 9 0 1 0 12 0\"/>", "fa-trash": "<path d=\"M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7M14 10v7\"/>"};
  return paths[name] ? `<svg class="ui-icon" viewBox="0 0 24 24" aria-hidden="true">${paths[name]}</svg>` : '';
}

function accountActionDescription(title) {
  const descriptions = {
    '成长任务':'查看任务进度，完成任务并领取奖励',
    '猫猫旅行':'查看旅行状态，派出或领取奖励',
    '积分明细（逐包到期日）':'查看积分包余额、有效期与到期风险',
    '请求用量':'查看该账号的上游请求与消耗明细',
    '注入本机客户端':'将该账号登录态写入本机客户端',
    '刷新余额与到期快照':'同步最新余额及积分包到期信息',
    '导出登录态':'下载该账号凭据，供备份或重新导入',
    '启用/禁用':'控制该账号是否参与网关调度',
    '删除':'从账号池移除该账号'
  };
  return descriptions[title] || '';
}
function accountLimitBadge(a) {
  const limits = (a.model_limits || []).filter(l => !l.until || Date.parse(l.until) > Date.now());
  const reasons = {hard_credit:'账号额度耗尽', soft_rate:'账号请求限流', account_fault:'账号授权或风控限制',
    breaker:'连续失败熔断', degraded:'连续失败退避', waf:'请求被网关拦截', not_found:'接口暂不可用', upstream_internal:'上游暂时故障'};
  const until = a.gateway_until;
  const cooling = a.gateway_state === 'cooling' && (!until || Date.parse(until) > Date.now());
  const reason = reasons[a.gateway_reason] || '账号暂时冷却';
  const gateway = cooling
    ? `<button type="button" class="gateway-chip" onclick="clearAccountCooldown(${a.id})" data-tooltip="${esc(reason)} · 点击解除" data-tooltip-description="${esc('影响该账号全部模型；本地冷却至：' + fmtTime(until) + '。点击立即清除该账号冷却，使其重新参与调度。')}">账号冷却</button>` : '';
  if (!limits.length) return gateway;
  const kinds = {model_daily:'日额度耗尽', model_rate:'短时限流', model_queue:'上游排队', model_block:'模型不可用'};
  const detail = limits.map(l => `${l.model} · ${kinds[l.kind] || '暂时受限'} · ${modelLimitDeadlineLabel(l)} ${fmtTime(l.until)}`).join('\n');
  const scope = cooling ? '另有账号级限制，当前全部模型暂不可调度' : '仅以下模型冷却，其他模型仍可调度';
  return gateway + `<button class="limit-chip" onclick="openModelLimits(${a.id})" data-tooltip="${limits.length} 个模型冷却" data-tooltip-description="${esc(scope + '\n' + detail)}" aria-label="查看模型冷却列表">${limits.length} 模型冷却</button>`;
}
function modelLimitDeadlineLabel(entry) {
  return {upstream:'上游重置时间',client_midnight:'按客户端规则，次日零点可重试',queue_retry:'上游建议重试时间',estimated:'本地保守冷却至',backoff:'本地退避至'}[entry.reset_source] || '本地冷却至';
}

function upstreamEvidenceHtml(info) {
  if (!info || (!info.raw && !info.http_status && !info.code)) return '<small>尚无上游错误原文</small>';
  const display = typeof info.display_message === 'string' ? info.display_message : JSON.stringify(info.display_message || {});
  return `<details><summary>上游 HTTP ${esc(info.http_status ?? '未记录')} / code ${esc(info.code ?? '未返回')}</summary>
    ${info.client_message ? `<p>客户端解释：${esc(info.client_message)} ${esc(info.client_description || '')}</p>` : ''}
    ${info.message != null ? `<p>上游 message：${esc(info.message)}</p>` : ''}
    ${info.display_message ? `<p>上游 displayMsg：${esc(display)}</p>` : ''}
    <pre style="white-space:pre-wrap;overflow-wrap:anywhere;max-width:560px;max-height:220px;overflow:auto">${esc(info.raw)}</pre></details>`;
}

// One fixed tooltip avoids clipping by scroll containers and supports keyboard focus.
let _actionTipTarget = null;
let _actionTipTimer = null;
let _actionTipHideTimer = null;
function hideActionTooltip() {
  clearTimeout(_actionTipTimer);
  clearTimeout(_actionTipHideTimer);
  const tip = document.getElementById('actionTooltip');
  if (tip) tip.hidden = true;
  if (_actionTipTarget) _actionTipTarget.removeAttribute('aria-describedby');
  _actionTipTarget = null;
}
function showActionTooltip(target, immediate = false) {
  clearTimeout(_actionTipHideTimer);
  if (_actionTipTarget === target) return;
  hideActionTooltip();
  _actionTipTarget = target;
  _actionTipTimer = setTimeout(() => {
    if (!target.isConnected) return hideActionTooltip();
    let tip = document.getElementById('actionTooltip');
    if (!tip) {
      tip = document.createElement('div'); tip.id = 'actionTooltip'; tip.role = 'tooltip';
      tip.addEventListener('pointerenter', () => clearTimeout(_actionTipHideTimer));
      tip.addEventListener('pointerleave', scheduleActionTooltipHide);
      document.body.appendChild(tip);
    }
    const model=_modelData.find(m=>m.model_id===target.dataset.modelTooltip);
    const info=model?WBModelMetadata.display(model):null;
    tip.innerHTML = info ? `<strong class="model-tooltip-title">${esc(info.name)} ${modelPromotionBadges(info)}</strong><span>${esc(info.description||'上游暂未提供模型描述')}</span>${info.footer?`<div class="model-promotion-footer">${esc(info.footer)}</div>`:''}`
      : `<strong>${esc(target.dataset.tooltip)}</strong><span>${esc(target.dataset.tooltipDescription || '')}</span>`;
    tip.hidden = false;
    target.setAttribute('aria-describedby', 'actionTooltip');
    const r = target.getBoundingClientRect(), t = tip.getBoundingClientRect();
    tip.style.left = Math.max(8, Math.min(innerWidth - t.width - 8, r.left + r.width / 2 - t.width / 2)) + 'px';
    tip.style.top = Math.max(8, Math.min(innerHeight - t.height - 8, r.top > t.height + 12 ? r.top - t.height - 8 : r.bottom + 8)) + 'px';
  }, immediate ? 0 : 200);
}
function scheduleActionTooltipHide() {
  clearTimeout(_actionTipHideTimer);
  _actionTipHideTimer = setTimeout(() => {
    const tip = document.getElementById('actionTooltip');
    if (tip?.matches(':hover') || _actionTipTarget?.matches(':hover')) return;
    const selection = getSelection();
    if (selection && !selection.isCollapsed && tip?.contains(selection.anchorNode)) return;
    hideActionTooltip();
  }, 300);
}
document.addEventListener('pointerover', e => {
  if (e.pointerType === 'touch') return;
  const target = e.target.closest('[data-tooltip]');
  if (target && !target.contains(e.relatedTarget)) showActionTooltip(target);
});
document.addEventListener('pointerout', e => {
  if (_actionTipTarget?.contains(e.target) && !_actionTipTarget.contains(e.relatedTarget)) scheduleActionTooltipHide();
});
document.addEventListener('focusin', e => {
  const target = e.target.closest('[data-tooltip]');
  if (target) showActionTooltip(target, true);
});
document.addEventListener('focusout', e => {
  if (!document.getElementById('actionTooltip')?.contains(e.relatedTarget)) scheduleActionTooltipHide();
});
document.addEventListener('scroll', e => {
  if (!document.getElementById('actionTooltip')?.contains(e.target)) hideActionTooltip();
}, true);
document.addEventListener('click', e => {
  if (!document.getElementById('actionTooltip')?.contains(e.target) && !_actionTipTarget?.contains(e.target)) hideActionTooltip();
});
document.addEventListener('keydown', e => { if (e.key === 'Escape') hideActionTooltip(); });
window.addEventListener('resize', hideActionTooltip);

async function openModelLimits(accountId = null) {
  openModal(`<div class="section-head"><h3>模型额度与冷却</h3><button onclick="closeModal()" class="console-btn quiet" aria-label="关闭">关闭</button></div><div id="modelLimitsContent" class="limit-note">正在读取限额台账…</div>`, 'max-w-6xl');
  try {
    const [r, healthResponse] = await Promise.all([api('/api/accounts/model-limits'), api('/api/stats/model-health')]);
    const healthResult = await safeJson(healthResponse);
    const result = await safeJson(r);
    const container = document.getElementById('modelLimitsContent');
    if (!container) return;
    if (!result.ok) { container.textContent = '读取失败，请稍后重试'; return; }
    const d = result.data;
    const limitPriority = {model_block:0, model_daily:1, model_rate:2, model_queue:3};
    const entries = (d.items || []).filter(e => accountId == null || e.account_id === accountId).sort((a, b) =>
      (limitPriority[a.kind] ?? 4) - (limitPriority[b.kind] ?? 4)
      || String(a.model || '').localeCompare(String(b.model || ''))
      || Number(a.account_id) - Number(b.account_id));
    const healthItems = (healthResult.ok ? healthResult.data.items || [] : []).slice().sort((a, b) =>
      Number(Number(a.available_accounts) > 0) - Number(Number(b.available_accounts) > 0)
      || Number(b.limited_accounts || 0) - Number(a.limited_accounts || 0)
      || String(a.model || '').localeCompare(String(b.model || '')));
    const kind = {model_daily:'模型日限额已触发',model_rate:'短时限流',model_queue:'上游排队',model_block:'上游模型服务不存在 / 未配置'};
    const source = {upstream:'上游明确重置时间',client_midnight:'客户端 6008 规则：次日零点重置（北京时间）',queue_retry:'上游 retry_after（重试间隔，不是排队结束时间）',estimated:'上游未给重置时间，本地保守冷却（默认 24 小时）',backoff:'本地退避策略，不代表上游已恢复'};
    const risk = healthResult.ok ? healthResult.data.risk : null;
    const observations = risk?.observations || {};
    const riskCount = reason => Number(observations[reason]?.requests || 0);
    const backgroundSkips = Object.values(risk?.maintenance?.skipped_since_start || {}).reduce((sum, n) => sum + Number(n), 0);
    container.innerHTML = `<p class="limit-note">积分余额与模型每日额度分别计算，0 倍率模型也会触发日限额。6004 = 每日 Token 上限；6008 = 每日请求数上限，客户端说明次日零点重置。上游未提供每日限额数值时显示“未知”，不能用本网关用量推算官方剩余额度。冷却到期仅恢复重试资格。</p>
      ${d.waf_remaining_seconds > 0 ? `<p class="limit-note">出口 IP 保护已触发，约 ${d.waf_remaining_seconds} 秒后解除本地保护，是否可用仍需上游确认。</p>` : ''}
      ${risk ? `<p class="limit-note">近 ${Number(risk.window_minutes)} 分钟网关观测：WAF ${riskCount('waf')} 次，账号限流 ${riskCount('soft_rate')} 次，模型限流 / 排队 ${riskCount('model_rate')} 次，授权限制 ${riskCount('account_fault')} 次，登录失效 ${riskCount('session_dead')} 次。后台当前预留 ${Number(risk.maintenance.reserved_accounts)} 个账号，本进程启动以来累计保护跳过 ${backgroundSkips} 次；这是本网关观测，不代表官方风控评分。</p>` : ''}
      <h4 class="health-title">当前模型限制 · 不可用优先</h4>
      <div class="overflow-x-auto"><table class="tbl model-limit-table"><thead><tr><th>账号</th><th>模型</th><th>本网关判断 / 上游依据</th><th>重置 / 重试 / 本地冷却截止（北京时间）</th><th>时间依据</th><th>官方日限额 / 剩余</th><th>本网关今日成功 / 请求 · Token</th><th>操作</th></tr></thead><tbody>${entries.map(e => `<tr><td>${esc(e.account_name)}</td><td>${esc(e.model)}</td><td>${e.upstream_code === '6004' ? '每日 Token 已达上限' : e.upstream_code === '6008' ? '每日请求数已达上限' : kind[e.kind] || esc(e.kind)}${upstreamEvidenceHtml(e.upstream_error)}</td><td>${modelLimitDeadlineLabel(e)}<br>${fmtTime(e.until)}</td><td>${source[e.reset_source] || '本地退避策略'}</td><td>${esc(e.quota_total ?? '未知')} / ${esc(e.quota_remaining ?? '未知')}</td><td>${e.successes_today ?? '—'} / ${e.requests_today ?? 0}<br>Token：${e.tokens_today == null ? '未记录' : fmtK(e.tokens_today)}</td><td><button class="console-btn quiet" onclick="clearModelLimit(${e.account_id},${esc(JSON.stringify(e.model))})">解除冷却</button></td></tr>`).join('') || '<tr><td colspan="8" class="account-empty">当前没有模型冷却记录</td></tr>'}</tbody></table></div>
      <details class="limit-note"><summary>最近账号错误原文（${(d.account_errors || []).filter(e => accountId == null || e.account_id === accountId).length} 条，历史记录不代表当前不可用）</summary>${(d.account_errors || []).filter(e => accountId == null || e.account_id === accountId).map(e => `<div><b>${esc(e.account_name)}</b>${upstreamEvidenceHtml(e.upstream_error)}</div>`).join('')}</details>
      <h4 class="health-title">模型健康 · 近 24 小时（无可选账号优先）</h4>
      <div class="overflow-x-auto"><table class="tbl health-table"><thead><tr><th>模型</th><th>可选 / 受限账号</th><th>成功 / 请求</th><th>失败率</th><th>首响应 P50 / P95</th><th>总耗时 P95</th><th>最早冷却截止</th></tr></thead><tbody>${healthResult.ok ? healthItems.map(m => `<tr><td><b>${esc(m.model)}</b>${m.free ? '<small class="health-free">免费</small>' : ''}</td><td>${m.available_accounts} / ${m.limited_accounts}</td><td>${m.successes} / ${m.requests}</td><td>${m.failure_rate == null ? '—' : (m.failure_rate * 100).toFixed(1) + '%'}</td><td>${m.ttfb_ms.p50 == null ? '—' : m.ttfb_ms.p50 + ' ms'} / ${m.ttfb_ms.p95 == null ? '—' : m.ttfb_ms.p95 + ' ms'}</td><td>${m.latency_ms.p95 == null ? '—' : m.latency_ms.p95 + ' ms'}</td><td>${m.earliest_model_recovery ? fmtTime(m.earliest_model_recovery) : '—'}</td></tr>`).join('') || '<tr><td colspan="7" class="account-empty">暂无模型观测</td></tr>' : '<tr><td colspan="7" class="account-empty">健康统计暂时不可用</td></tr>'}</tbody></table></div>
      <p class="limit-note">延迟取最近最多 2000 条成功记录；账号可选数包含当前进程在途占用和出口保护。冷却截止只表示可再次尝试，不保证上游模型或账号已恢复可用。</p>
`;
  } catch(e) {
    const container = document.getElementById('modelLimitsContent');
    if (container) container.textContent = '读取失败，请稍后重试';
  }
}
async function clearModelLimit(accountId, model) {
  if (!await uiConfirm({title:'解除模型冷却',message:'仅清除本地冷却记录，不会重置官方额度；再次触发限额后将重新冷却。',danger:false})) return;
  const r = await api('/api/accounts/' + accountId + '/model-limits/clear', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({model})});
  if (!r.ok) { toast('解除失败','err'); return; }
  toast('已解除本地冷却'); loadAccounts(); openModelLimits();
}
async function clearAccountCooldown(accountId) {
  if (!await uiConfirm({title:'解除账号冷却',message:'仅清除该账号的本地冷却 / 熔断 / 降权状态，不会重置官方额度，也不影响模型级冷却；再次触发后将重新冷却。',danger:false})) return;
  const r = await api('/api/accounts/' + accountId + '/cooldown/clear', {method:'POST'});
  const { ok, data } = await safeJson(r);
  if (!ok) { toast('解除失败' + (data && data.detail ? '：' + data.detail : ''), 'err'); return; }
  toast(data && data.cleared ? '已解除账号冷却' : '该账号当前不在冷却中');
  loadAccounts();
}

async function accountLimitDialog(id) {
  try {
    await WBLazy.review();
    WBReview.accountLimit(id);
  } catch (error) { toast(error.message || "资源加载失败", "err"); }
}

function accRow(a) {
  const soon = Number(a.credits_expiring_soon || 0);
  // 图标操作按钮抽成数组：顺序/配色一处可调，比 9 个 button 平铺更好维护
  const ops = [
    [`accountLimitDialog(${a.id})`, "fa-sliders", "text-indigo-600", "账号并发上限"],
    [`openReauthAccount(${a.id})`, "fa-key", "text-emerald-600", "重新登录"],
    [`growthTasks(${a.id},'${esc(a.name||'')}')`, "fa-seedling", "text-emerald-600", "成长任务"],
    [`catTravel(${a.id})`, "fa-cat", "text-pink-600", "猫猫旅行"],
    [`viewCreditDetails(${a.id},'${esc(a.name||'')}')`, "fa-list-ul", "text-amber-600", "积分明细（逐包到期日）"],
    [`viewRequestUsage(${a.id},'${esc(a.name||'')}')`, "fa-chart-line", "text-blue-600", "请求用量"],
    [`injectAcc(${a.id})`, "fa-right-to-bracket", "text-violet-600", "注入本机客户端"],
    [`refreshAcc(${a.id})`, "fa-rotate", "text-indigo-600", "刷新余额与到期快照"],
    [`exportAcc(${a.id},'${esc(a.name||'')}')`, "fa-file-export", "text-sky-600", "导出登录态"],
    [`toggleAcc(${a.id},'${a.status==='active'?'disabled':'active'}')`, "fa-power-off", "text-slate-500", "启用/禁用"],
    [`delAcc(${a.id})`, "fa-trash", "text-red-500", "删除"],
  ];
  // data-label 是给**窄屏卡片形态**用的字段名（见 CSS 里的移动端段落）：
  // 窄屏下表格变成卡片，靠 `td::before { content: attr(data-label) }`
  // 在每行左边补出「总积分 / 剩余 / 积分到期」这些标签，
  // 这样同一份 DOM 既能当表格又能当卡片，不必写两套渲染逻辑。
  return `<tr>
    <td class="c-name">
      <div class="nm">
        <b title="${esc(a.name || "未命名")}">${esc(a.name || "未命名")}</b>
        <span class="c-uid" title="${esc(a.uid || "")}">${esc(a.uid || "-")}</span>
        ${a.bound_key_id ? `<small class="text-indigo-600">Key 独占：${esc(a.bound_key_name || ("#" + a.bound_key_id))}</small>` : ''}
        ${a.post_login_automation ? `<small style="color:var(--fg-muted)" title="${esc((a.post_login_automation.result?.errors || []).join('；'))}">${esc(({queued:'自动任务排队中',running:'自动任务执行中',completed:'自动任务已完成',failed:'部分自动任务未完成'})[a.post_login_automation.status] || '')}</small>` : ''}
          ${a.resource_initialization && a.resource_initialization.status !== 'completed' ? `<small style="color:var(--fg-muted)" title="${esc((a.resource_initialization.errors || []).join('；'))}">${esc(({queued:'余额与模型初始化排队中',running:'正在初始化余额与模型',failed:'初始化未完成，可刷新余额或同步模型',invalid_credential:'账号凭证不完整，请重新导入或授权登录'})[a.resource_initialization.status] || '')}</small>` : ''}
      </div>
    </td>
    <td class="col-status" data-label="状态">${badge(a.status)}${accountLimitBadge(a)}</td>
    <td class="tnum text-right" data-label="总积分" style="color:var(--fg-muted)">${a.balance_total}</td>
    <td class="tnum text-right font-medium" data-label="剩余" style="color:${a.balance_remain>0?'var(--ok,#059669)':'var(--danger)'}">
      ${a.balance_remain}${soon > 0 ? `<span class="fs-10-5" style="color:var(--warn)"> (${fmtCredit(soon)})</span>` : ""}
    </td>
    <td data-label="积分到期">${accExpiryCell(a)}${a.credits_collection ? `<small class="billing-state" data-tooltip="账单采集状态" data-tooltip-description="${esc((a.credits_collection.compatibility_fallback ? '兼容接口快照' : a.credits_collection.snapshot_preserved ? '保留上次完整快照' : '三路完整快照') + ' · ' + (a.credits_collection.failed_sources || []).join(' / ') + (a.credits_collection.remaining_difference == null ? '' : ' · 对账差值 ' + a.credits_collection.remaining_difference))}">${a.credits_collection.snapshot_preserved ? '采集不完整' : a.credits_collection.compatibility_fallback ? '兼容快照' : a.credits_collection.remaining_difference ? '账单有差异' : '三路已核对'}</small>` : ''}</td>
    <td class="c-ops" data-label="操作">${ops.map(([fn, ic, col, ttl]) =>
      `<button onclick="${fn}" class="${col}" data-tooltip="${ttl}" data-tooltip-description="${esc(accountActionDescription(ttl))}" aria-label="${ttl}">${consoleIcon(ic)}</button>`).join("")}</td>
  </tr>`;
}

let _accountResourceTimer = null;
let _accountPage = 1;
let _overviewRefreshing = false;
setInterval(async () => {
  if (document.hidden || !TOKEN || $('#app').classList.contains('hidden') || _overviewRefreshing) return;
  _overviewRefreshing = true;
  try { await loadAccounts(); } catch (_) {}
  finally { _overviewRefreshing = false; }
}, 30000);
async function loadAccounts() {
  clearTimeout(_accountResourceTimer);
  const r = await api("/api/accounts"); if (!r.ok) return;
  const d = await r.json();
  const s = d.summary;
  const soon = Number(s.credits_expiring_soon || 0);
  const soonest = s.soonest_expire_at
    ? expiryBadge((s.soonest_expire_at - Date.now()) / 86400000, false, true) : "";
  $("#overview").innerHTML = `
    ${statCard("账号总数", s.total, { icon:"fa-users", iconColor:"text-slate-400",
        sub: `启用 ${s.active} · 可用 ${s.available}`
             + (s.disabled ? ` · 已禁用 ${s.disabled}` : "") })}
    ${statCard("可用积分", fmtCredit(s.balance_remain), { icon:"fa-wallet", iconColor:"text-slate-400",
        tone: soon > 0 ? "warn" : "brand",
        // 口径必须写明：这里**只算启用中的账号**。
        // 已禁用（登录失效等）的号余额用不到，单独列出来，
        // 否则用户会看到「号少了但积分没少」。
        sub: `启用账号合计（总额度 ${fmtCredit(s.balance_total)}）`
             + (s.disabled_balance_remain
                 ? ` · 另有 ${fmtCredit(s.disabled_balance_remain)} 在已禁用号上（未计入）` : "") })}
    ${statCard("7 天内到期", fmtCredit(soon), { icon:"fa-fire", iconColor:"text-orange-500",
        tone: soon > 0 ? "warn" : "brand",
        sub: soon > 0 ? `${s.expiring_accounts} 个账号 · 不用完会作废` : "暂无即将作废的额度" })}
    ${statCard("最紧迫账号", s.expiring_accounts ? s.expiring_accounts + " 个待烧" : "无",
        { icon:"fa-hourglass-half", iconColor:"text-slate-400",
          tone: s.expiring_accounts ? "brand" : "",
          sub: soonest ? `最近 ${soonest.replace(/<[^>]+>/g, "")}` : "全部长期有效" })}`;
  const headCount = $("#accHeadCount");
  if (headCount) headCount.textContent = s.total;
  // 括号里补上「启用 / 禁用」，避免「共 xx 个」被误读成「xx 个都能用」
  const headBreak = $("#accHeadBreak");
  if (headBreak) {
    headBreak.textContent = `（启用 ${s.active}`
      + (s.disabled ? ` · 已禁用 ${s.disabled}` : "") + `）`;
  }
  _accData = d.items || [];
  if (_accData.some(a => ['queued','running'].includes(a.resource_initialization?.status) || ['queued','running'].includes(a.post_login_automation?.status))) {
    _accountResourceTimer = setTimeout(async () => { await loadAccounts(); await loadModels(); }, 2000);
  }
  _accSummary = s;
  renderAccPage(_accountPage);
  // 侧栏角标：没打开积分面板也能看到「有额度要作废」
  const dot = $("#sideExpiringDot");
  if (dot) {
    const n = Number(s.expiring_accounts || 0);
    dot.classList.toggle("hidden", n <= 0);
    dot.textContent = n;
    dot.title = `${n} 个账号有 7 天内到期的积分`;
  }
}
let _accountFilter = "all";
function closeAccountMenu() {
  document.getElementById("accountBatchMenu").open = false;
}
function setAccountFilter(status) {
  _accountFilter = status;
  document.querySelectorAll("[data-account-filter]").forEach(button => {
    button.setAttribute("aria-pressed", String(button.dataset.accountFilter === status));
  });
  renderAccPage(1);
}
document.addEventListener("click", event => {
  const menu = document.getElementById("accountBatchMenu");
  if (menu && menu.open && !menu.contains(event.target)) closeAccountMenu();
});
document.addEventListener("keydown", event => {
  const menu = document.getElementById("accountBatchMenu");
  if (event.key === "Escape" && menu && menu.open) {
    closeAccountMenu();
    menu.querySelector("summary").focus();
  }
});
function renderAccPage(p) {
  const term = (_accTerm = ($("#accSearch") ? $("#accSearch").value : "").trim().toLowerCase());
  const data = _accData.filter(a => (_accountFilter === "all" || a.status === _accountFilter)
    && (!term || (a.name||"").toLowerCase().includes(term) || (a.uid||"").toLowerCase().includes(term)));
  $("#filterAllCount").textContent = _accData.length;
  $("#filterActiveCount").textContent = _accData.filter(a => a.status === "active").length;
  $("#filterDisabledCount").textContent = _accData.filter(a => a.status === "disabled").length;
  const total = data.length, totalPages = Math.max(1, Math.ceil(total / PS));
  p = Math.min(Math.max(1, p), totalPages);
  _accountPage = p;
  const slice = data.slice((p - 1) * PS, p * PS);
  $("#accBody").innerHTML = slice.map(accRow).join("") ||
    `<tr><td colspan="6"><div class="account-empty"><strong>${term || _accountFilter !== "all" ? "没有匹配的账号" : "添加第一个账号"}</strong>${term || _accountFilter !== "all" ? "试试其他关键词，或切换账号状态筛选。" : "通过手机号登录，或导入已有账号备份即可开始。"}</div></td></tr>`;
  $("#accPager").innerHTML = pagerHtml(total, p, totalPages, "renderAccPage");
}
async function refreshAcc(id){
  const r = await api("/api/accounts/"+id+"/refresh",{method:"POST"});
  const { ok, data } = await safeJson(r);
  if (r.ok) {
    // 刷新现在会一并更新积分到期快照（后端 with_expiry 默认开），
    // 所以提示里带上「7 天内到期」的数字 —— 这才是用户刷新想确认的事。
    const soon = Number((data && data.credits_expiring_soon) || 0);
    toast(data?.warnings?.length ? '余额已刷新，到期快照未完整更新' : soon > 0 ? `已刷新：${soon} 积分将在 7 天内到期` : "余额与积分到期快照已刷新");
  } else {
    const detail = data?.detail;
    toast(typeof detail === 'object' ? detail.message : '刷新失败' + (detail ? '：' + detail : ''), 'err');
    if (detail?.upstream) openModal(`<h3>账号余额刷新失败</h3><p class="limit-note">本网关记录的上游响应如下：</p>${upstreamEvidenceHtml(detail.upstream)}`, 'max-w-3xl');
  }
  if (r.ok && data?.warnings?.length) openModal(`<h3>余额已刷新，到期快照未完整更新</h3>${data.warnings.map(upstreamEvidenceHtml).join('')}`, 'max-w-3xl');
  if (r.ok) { loadAccounts(); if (_creditStats) loadCreditStats(); }
}
async function toggleAcc(id,st){ await api("/api/accounts/"+id,{method:"PATCH",headers:{"Content-Type":"application/json"},body:JSON.stringify({status:st})}); loadAccounts(); }
async function delAcc(id){ if(!await uiConfirm({message:"确认删除该账号？", title:"删除账号"}))return; const r=await api("/api/accounts/"+id,{method:"DELETE"}); toast(r.ok?"已删除":"删除失败",r.ok?"ok":"err"); if(r.ok) loadAccounts(); }
async function injectAcc(id){
  if(!await uiConfirm({kind:"warn", danger:false, title:"注入本机客户端",
      message:"确认把该账号注入到本机 WorkBuddy 客户端？\n会先自动备份当前活动登录态（*.bak-时间戳）。", okText:"确认注入"})) return;
  const r = await api("/api/accounts/"+id+"/inject",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({confirm:true})});
  const d = await r.json().catch(()=>({}));
  if(r.ok){ toast(`已注入到本机客户端（备份: ${d.backup?d.backup.split(/[\\/]/).pop():"无"}）`); }
  else { toast("注入失败: "+(d.detail||""), "err"); }
}

/* 猫猫旅行：同意协议 → 首次领养(+300) → 派猫 → 领奖。逐步展示结果。 */
function catStepRow(s) {
  const icon = s.skipped ? '<i class="fa-solid fa-minus-circle text-slate-400"></i>'
             : s.ok      ? '<i class="fa-solid fa-circle-check text-emerald-500"></i>'
                         : '<i class="fa-solid fa-circle-xmark text-red-500"></i>';
  const name = { agreement:"同意协议", adopt:"首次领养", status:"查询状态",
                 depart:"派出旅行", claim:"领取奖励", info:"查询猫档案" }[s.step] || s.step;
  const rw = s.reward > 0 ? `<span class="ml-2 font-semibold text-amber-600">+${s.reward} 积分</span>` : "";
  return `<div class="flex items-start gap-2 py-1.5 border-b last:border-0">
    <span class="mt-0.5">${icon}</span>
    <div class="flex-1 text-sm">
      <span class="font-medium text-slate-700">${name}</span>
      <span class="text-slate-500 ml-1">${esc(s.message||"")}</span>${rw}
    </div></div>`;
}
function catResultHtml(d) {
  const steps = (d.steps || []).map(catStepRow).join("");
  const head = d.credits > 0
    ? `<div class="mb-2 text-emerald-600 font-semibold"><i class="fa-solid fa-gift mr-1"></i>${esc(d.summary||"")}</div>`
    : `<div class="mb-2 ${d.ok?'text-slate-500':'text-red-500'} font-semibold">${esc(d.summary||"")}</div>`;
  const bal = d.balance_remain !== undefined
    ? `<div class="mt-3 text-xs text-slate-400">当前剩余积分：${d.balance_remain}</div>` : "";
  return head + `<div class="rounded-lg border bg-slate-50 px-3 py-1">${steps}</div>` + bal;
}
async function catTravel(id) {
  const name = (accById(id) || {}).name || id;
  openModal(`<h3 class="font-bold mb-1"><i class="fa-solid fa-cat mr-1 text-pink-600"></i> 猫猫旅行 — ${esc(name)}</h3>
    <p class="text-xs text-slate-400 mb-3">正在执行：同意协议 → 首次领养 → 派出 → 领奖...</p><div id="catBody"></div>
    <div class="flex justify-end mt-4"><button onclick="closeModal()" class="px-3 py-1.5 rounded-lg border text-sm">关闭</button></div>`);
  try {
    const r = await api("/api/accounts/" + id + "/cat-travel", { method: "POST" });
    const { ok, data: d } = await safeJson(r);
    if (!r.ok) { $("#catBody").innerHTML = `<p class="text-red-500 text-sm">执行失败: ${esc(d.detail||"未知错误")}</p>`; return; }
    $("#catBody").innerHTML = catResultHtml(d);
    /* 关键：领取成功必须有明确提示，不能只体现在积分明细里 */
    if (d.credits > 0) toast(`领取成功，获得 ${d.credits} 积分`, "ok");
    else if (d.ok)      toast("执行完成，本次无新增积分", "ok");
    else                toast("执行失败：" + (d.summary || ""), "err");
    loadAccounts();
  } catch (e) {
    $("#catBody").innerHTML = `<p class="text-red-500 text-sm">执行异常: ${esc(String(e))}</p>`;
  }
}

/* ==========================================================================
   后台任务进度（批量做任务 / 猫猫旅行）
   --------------------------------------------------------------------------
   这类批量是串行 + 限速的，一个账号要好几秒，全量跑完可能几分钟。
   同步等会让 nginx 先超时（默认 60s）→ 504。所以：
     1. 请求只负责「提交」，立即拿到 job_id；
     2. 弹窗每 1.5 秒轮询一次进度，实时追加已完成账号；
     3. 关掉弹窗不会中断后台执行（线程还在跑），重新点按钮能看到进度。
   ========================================================================== */
let _jobTimer = null;
let _accountActionBusy = false;
let _accountJob = null;

function syncAccountBatchButtons() {
  const busy = _accountActionBusy || !!_accountJob;
  document.querySelectorAll('[data-account-batch]').forEach(button => {
    if (busy && !button.dataset.batchLocked) {
      button.dataset.batchWasDisabled = button.disabled ? '1' : '0';
      button.dataset.batchLocked = '1';
      button.disabled = true;
    } else if (!busy && button.dataset.batchLocked) {
      button.disabled = button.dataset.batchWasDisabled === '1';
      delete button.dataset.batchLocked;
    }
    button.setAttribute('aria-busy', String(busy));
  });
  const status = document.getElementById('accountJobStatus');
  if (status) {
    status.hidden = !busy;
    status.disabled = !_accountJob;
    status.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> ' + (_accountJob ? '执行中 · 查看进度' : '准备中…');
  }
}
async function accountBatchAction(action) {
  if (_accountJob) { showAccountJob(); return; }
  if (_accountActionBusy) return;
  _accountActionBusy = true;
  syncAccountBatchButtons();
  try { await action(); }
  catch (error) { toast('批量操作失败：' + esc(String(error.message || error)), 'err'); }
  finally { _accountActionBusy = false; syncAccountBatchButtons(); }
}
function showAccountJob() {
  if (!_accountJob) return;
  openModal(`<h3 class="font-bold mb-2">${esc(_accountJob.opts.title)}</h3>
    <div id="jobHead" class="text-sm">正在提交，请稍候…</div>
    <div id="jobList" class="rounded-lg border bg-slate-50 px-3 py-1 max-h-72 overflow-auto text-sm"></div>
    <p class="text-xs mt-3" style="color:var(--fg-muted)">关闭弹窗后任务继续执行，可点击“查看进度”重新打开。</p>
    <div class="flex justify-end mt-4"><button onclick="closeModal()" class="console-btn">关闭</button></div>`);
  if (_accountJob.snapshot) updateJobProgress(_accountJob.snapshot, _accountJob.opts);
}

/** Only stop polling when the task finishes; closing the modal keeps it alive. */
function stopJobPoll() {
  if (_jobTimer) { clearInterval(_jobTimer); _jobTimer = null; }
}

/** 进度头部（文字 + 进度条 + 汇总）。**不含**账号列表。 */
function jobProgressHtml(d, opts) {
  const pct = d.percent || 0;
  const done = d.status !== "running";
  // 细粒度进度：当前账号已完成几个任务。
  // 一个账号要跑十几个任务、几分钟，只有账号级进度时界面会长时间不动，
  // 用户以为卡死了 —— 所以要显示「本账号已完成 N 个任务」。
  const taskBit = (!done && d.task_done)
    ? ` <span class="text-slate-400 font-normal text-xs">· 本账号已完成 ${d.task_done} 个任务</span>`
    : "";

  const head = done
    ? `<div class="mb-2 font-semibold ${d.status === "failed" ? "text-red-500" : "text-emerald-600"}">
         ${d.status === "failed" ? "执行失败：" + esc(d.error || "") : esc(opts.doneText(d))}</div>`
    : `<div class="mb-2 text-slate-600 font-semibold">
         <i class="fa-solid fa-spinner fa-spin mr-1"></i>
         ${esc(d.phase || "执行中")} ${d.done}/${d.total}
         <span class="text-slate-400 font-normal text-xs ml-1">已用 ${d.elapsed_s}s</span>
       </div>
       ${d.current ? `<div class="text-xs text-slate-500 mb-2">
           <i class="fa-solid fa-circle-notch fa-spin mr-1 text-sky-500"></i>
           正在处理 <b class="text-slate-700">${esc(d.current)}</b>${taskBit}
           ${d.task_current ? `<div class="mt-1">${esc(d.task_current)}</div>` : ""}
         </div>` : ""}`;

  return `${head}
    <div class="h-2 rounded-full bg-slate-100 overflow-hidden mb-2">
      <div class="h-full rounded-full transition-all duration-300 ${done ? "bg-emerald-500" : "bg-sky-500"}"
           style="width:${pct}%"></div>
    </div>
    ${done ? `<div class="text-xs text-slate-500 mb-2">${opts.summaryHtml ? opts.summaryHtml(d) : ""}</div>` : ""}`;
}

/** 已完成账号列表（**单独一块**，便于局部更新、不整块闪烁）。 */
function jobProgressRows(d, opts) {
  return (d.items || []).map(x => {
    const label = opts.label(x);
    const detail = opts.detail(x);
    const amount = opts.amount(x);
    const icon = opts.icon(x);
    return `<div class="flex items-center gap-2 py-1.5 border-b last:border-0">
      ${icon}
      <span class="flex-1 truncate">${esc(label)}</span>
      <span class="text-slate-500 text-xs truncate maxw-45">${esc(detail)}</span>
      ${amount}
    </div>`;
  }).join("") || `<div class="text-slate-400 text-xs py-2">等待第一个账号完成...</div>`;
}

/**
 * 局部更新进度：**只替换真正变了的那部分**。
 *
 * 为什么不能用 `innerHTML = jobProgressHtml(...)`：那样每 1.5 秒把整块
 * DOM（含滚动位置、hover 状态、CSS 过渡）全部销毁重建，视觉上就是
 * 「卡片一直在闪」。这里把头部与列表拆成两个固定容器，分别比对内容，
 * 只有内容真的变了才写 —— 列表没变就完全不动它，滚动条也不会跳回顶部。
 */
function updateJobProgress(d, opts) {
  const head = $("#jobHead");
  const list = $("#jobList");
  if (!head || !list) return;
  const headHtml = jobProgressHtml(d, opts);
  if (head.dataset.sig !== headHtml) {
    head.innerHTML = headHtml;
    head.dataset.sig = headHtml;
  }
  const listHtml = jobProgressRows(d, opts);
  if (list.dataset.sig !== listHtml) {
    list.innerHTML = listHtml;
    list.dataset.sig = listHtml;
  }
}

/** 提交后台任务并开始轮询进度。 */
async function runJob(opts) {
  if (_accountJob) { showAccountJob(); return; }
  stopJobPoll();
  // 两个**固定容器**：轮询时只更新它们的内容，不重建整块 DOM。
  // 整块重建会让列表每 1.5 秒消失再出现 —— 就是「卡片闪来闪去」的原因。
  _accountJob = {opts, snapshot:null};
  syncAccountBatchButtons();
  showAccountJob();

  let d;
  try {
    const r = await api(opts.submitUrl, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(opts.body || {}),
    });
    const j = await safeJson(r);
    if (!r.ok || !j.ok || !j.data?.job_id) {
      showAccountJob();
      $("#jobHead").innerHTML = `<span class="text-red-500">提交失败: ${esc(j.data?.detail || "未知错误")}</span>`;
      _accountJob = null; syncAccountBatchButtons();
      return;
    }
    d = j.data;
  } catch (e) {
    showAccountJob();
    $("#jobHead").innerHTML = `<span class="text-red-500">提交异常: ${esc(String(e))}</span>`;
    _accountJob = null; syncAccountBatchButtons();
    return;
  }

  if (d.reused) toast("已有批量任务在执行，显示其进度", "ok");
  _accountJob.snapshot = d;
  updateJobProgress(d, opts);

  let polling = false;
  _jobTimer = setInterval(async () => {
    if (polling) return;
    polling = true;
    try {
      const r = await api(`/api/growth/job/${d.job_id}`);
      const j = await safeJson(r);
      if (!r.ok || !j.data) return;
      const cur = j.data;
      if (_accountJob) _accountJob.snapshot = cur;
      updateJobProgress(cur, opts);
      if (cur.status !== "running") {
        stopJobPoll();
        showAccountJob();
        _accountJob = null; syncAccountBatchButtons();
        if (cur.status === "failed") toast("批量执行失败：" + esc(cur.error || ""), "err");
        else toast(esc(opts.doneToast(cur)), "ok");
        opts.onFinish && opts.onFinish(cur);
      }
    } catch (e) {
      if ($("#jobHead")) $("#jobHead").textContent = '进度连接暂时中断，正在重试；请勿重复提交。';
    } finally { polling = false; }
  }, 1500);
}

/* 猫猫旅行：批量执行 */
async function catTravelBatch() {
  const list = _accData.filter(a => a.status === "active");
  if (!list.length) { toast("没有可执行的账号", "err"); return; }
  if (!await uiConfirm({kind:"info", danger:false, title:"批量猫猫旅行",
      message:`确认对 ${list.length} 个账号执行猫猫旅行？\n流程：同意协议 → 首次领养(+300) → 派出 → 领奖`, okText:"开始执行"})) return;

  await runJob({
    title: "批量猫猫旅行",
    iconHtml: '<i class="fa-solid fa-cat mr-1 text-pink-600"></i>',
    submitUrl: "/api/accounts/cat-travel/batch-async",
    body: {},
    label: x => x.account || x.id,
    detail: x => x.summary || "",
    amount: x => x.credits > 0 ? `<span class="font-semibold text-amber-600 shrink-0">+${x.credits}</span>` : "",
    icon: x => x.credits > 0 ? '<i class="fa-solid fa-circle-check text-emerald-500 shrink-0"></i>'
             : x.ok ? '<i class="fa-solid fa-minus-circle text-slate-400 shrink-0"></i>'
                    : '<i class="fa-solid fa-circle-xmark text-red-500 shrink-0"></i>',
    doneText: d => {
      const b = (d.result && d.result.buckets) || {};
      const tot = (d.result && d.result.credits) || 0;
      return `完成，共 ${d.total} 个账号，合计获得 ${tot} 积分`;
    },
    summaryHtml: d => {
      const b = (d.result && d.result.buckets) || {};
      const parts = [];
      if (b.adopted) parts.push(`首次领养 <b class="text-emerald-600">${b.adopted}</b> 个（+${b.adopt_credits}）`);
      if (b.travel_claimed) parts.push(`旅行返现 <b class="text-amber-600">${b.travel_claimed}</b> 个（+${b.travel_credits}）`);
      if (b.travel_none) parts.push(`无新增 ${b.travel_none} 个`);
      if (b.traveling) parts.push(`旅行中 ${b.traveling} 个`);
      if (b.gate_blocked) parts.push(`<span class="text-orange-600">门槛未达标 ${b.gate_blocked} 个</span>`);
      if (b.error) parts.push(`<span class="text-red-600">失败 ${b.error} 个</span>`);
      return parts.join(" · ") || "";
    },
    doneToast: d => {
      const b = (d.result && d.result.buckets) || {};
      const tot = (d.result && d.result.credits) || 0;
      return tot > 0 ? `批量完成，共获得 ${tot} 积分` : "批量完成，无新增积分";
    },
    onFinish: () => loadAccounts(),
  });
}

/* ==========================================================================
   成长任务
   --------------------------------------------------------------------------
   任务进度由「模型请求体里的 extra_vars.growthEvent」驱动，走的是与正常
   对话完全相同的接口，因此不需要客户端参与、可全自动完成。
   已实测可自动完成的任务见后端 admin/growth_plans.py 的策略表；其余任务
   在面板上标为「复杂」，仍可点击尝试，失败会自动说明原因。
   ========================================================================== */

/* 难度标签样式 */
function growthLevelBadge(level, label){
  const cls = {
    auto:  "bg-emerald-50 text-emerald-700 border-emerald-200",
    multi: "bg-sky-50 text-sky-700 border-sky-200",
    manual:"bg-amber-50 text-amber-700 border-amber-200",
    skip:  "bg-slate-100 text-slate-500 border-slate-200",
  }[level] || "bg-slate-100 text-slate-500 border-slate-200";
  return `<span class="text-xs px-1.5 py-0.5 rounded border ${cls} whitespace-nowrap">${esc(label||level)}</span>`;
}

/* 任务状态标签 */
function growthStatusBadge(status){
  const map = {
    claimed:      ["已领取", "text-slate-400"],
    completed:    ["待领取", "text-amber-600 font-semibold"],
    in_progress:  ["进行中", "text-sky-600"],
    accepted:     ["已参与", "text-slate-500"],
    not_accepted: ["未参与", "text-slate-400"],
  };
  const [label, cls] = map[status] || [status || "-", "text-slate-400"];
  return `<span class="text-xs ${cls}">${esc(label)}</span>`;
}

/* 单账号任务弹窗 */
async function growthTasks(id, name){
  openModal(
    `<h3 class="font-bold mb-1"><i class="fa-solid fa-seedling mr-1 text-emerald-600"></i> 成长任务 — ${esc(name)}</h3>
     <p class="text-xs text-slate-400 mb-3">加载中...</p>
     <div id="growthBody" class="text-sm"></div>`, "max-w-4xl");

  try {
    const r = await api("/api/growth/accounts/" + id + "/tasks");
    const { ok, data: d } = await safeJson(r);
    if (!r.ok) {
      $("#growthBody").innerHTML =
        `<p class="text-red-500">获取失败: ${esc(d.detail || "未知错误")}</p>
         <div class="flex justify-end mt-4"><button onclick="closeModal()" class="px-3 py-1.5 rounded-lg border text-sm">关闭</button></div>`;
      return;
    }
    window._growthTaskAccount = id;
    renderGrowthTasks(d);
  } catch (e) {
    $("#growthBody").innerHTML = `<p class="text-red-500">请求异常: ${esc(String(e))}</p>`;
  }
}

function renderGrowthTasks(d){
  const s = d.summary || {};
  const tasks = d.tasks || [];
  // 可执行 = 标为可自动 且 未领取
  const runnable = tasks.filter(t => t.actionable && t.accept_status !== "claimed");
  const claimable = tasks.filter(t => t.accept_status === "completed");

  const rows = tasks.map(t => {
    const pr = t.progress || {};
    const prog = (pr.target != null) ? `${pr.current || 0}/${pr.target}` : "-";
    const canRun = t.actionable && t.accept_status !== "claimed";
    const canClaim = t.accept_status === "completed";
    return `<tr class="border-b hover:bg-slate-50">
      <td class="px-3 py-2">
        <div class="font-medium">${esc(t.title || t.task_code)}</div>
        <div class="text-xs text-slate-400">${esc(t.task_code)}</div>
      </td>
      <td class="px-3 py-2">${growthLevelBadge(t.level, t.level_label)}</td>
      <td class="px-3 py-2">${growthStatusBadge(t.accept_status)}</td>
      <td class="px-3 py-2 text-slate-500 text-xs">${esc(prog)}</td>
      <td class="px-3 py-2 text-amber-600 font-medium">${t.reward_credit || 0}</td>
      <td class="px-3 py-2 text-xs text-slate-400 max-w-[16rem]">${esc(t.strategy || "")}</td>
      <td class="px-3 py-2 text-right whitespace-nowrap">
        ${canClaim ? `<button onclick="growthDoClaim(${d.account_id},'${esc(t.task_code)}',this)" class="text-xs px-2 py-1 rounded border border-amber-300 text-amber-700 hover:bg-amber-50">领奖</button>` : ""}
        ${canRun ? `<button onclick="growthDoRun(${d.account_id},'${esc(t.task_code)}',this)" class="text-xs px-2 py-1 rounded border border-emerald-300 text-emerald-700 hover:bg-emerald-50 ml-1">完成</button>` : ""}
      </td>
    </tr>`;
  }).join("");

  $("#growthBody").innerHTML = `
    <div class="grid grid-cols-2 sm:grid-cols-4 gap-2 mb-3">
      <div class="rounded-lg border px-3 py-2"><div class="text-xs text-slate-400">总任务</div><div class="font-semibold">${s.total || 0}</div></div>
      <div class="rounded-lg border px-3 py-2"><div class="text-xs text-slate-400">已完成</div><div class="font-semibold text-emerald-600">${s.done || 0}</div></div>
      <div class="rounded-lg border px-3 py-2"><div class="text-xs text-slate-400">待领取</div><div class="font-semibold text-amber-600">${s.claimable || 0}</div></div>
      <div class="rounded-lg border px-3 py-2"><div class="text-xs text-slate-400">可领积分</div><div class="font-semibold text-amber-600">${s.claimable_credit || 0}</div></div>
    </div>
    <div class="text-xs text-slate-400 mb-2">
      等级 ${(d.profile && d.profile.level) || "-"} · 已自动完成 ${s.actionable || 0} 个可自动化任务
    </div>
    <div class="flex flex-wrap gap-2 mb-3">
      <button onclick="growthDoRun(${d.account_id},null,this)" ${runnable.length ? "" : "disabled"}
        class="text-sm px-3 py-1.5 rounded-lg border border-emerald-300 text-emerald-700 hover:bg-emerald-50 disabled:opacity-40 disabled:cursor-not-allowed">
        <i class="fa-solid fa-bolt mr-1"></i> 完成可自动化任务 (${runnable.length})</button>
      <button onclick="growthDoClaim(${d.account_id},null,this)" ${claimable.length ? "" : "disabled"}
        class="text-sm px-3 py-1.5 rounded-lg border border-amber-300 text-amber-700 hover:bg-amber-50 disabled:opacity-40 disabled:cursor-not-allowed">
        <i class="fa-solid fa-gift mr-1"></i> 领取全部奖励 (${claimable.length})</button>
      <button onclick="growthTasks(${d.account_id},'${esc(d.name || "")}')" class="text-sm px-3 py-1.5 rounded-lg border hover:bg-slate-50">
        <i class="fa-solid fa-rotate mr-1"></i> 刷新</button>
    </div>
    <div class="card overflow-auto max-h-[55vh]">
      <table class="w-full text-sm">
        <thead class="bg-slate-50 text-slate-500 text-left sticky top-0">
          <tr>
            <th class="px-3 py-2">任务</th><th class="px-3 py-2">难度</th>
            <th class="px-3 py-2">状态</th><th class="px-3 py-2">进度</th>
            <th class="px-3 py-2">积分</th><th class="px-3 py-2">说明</th>
            <th class="px-3 py-2"></th>
          </tr>
        </thead>
        <tbody>${rows}</tbody>
      </table>
    </div>
    <div class="flex justify-between items-center mt-3">
      <p class="text-xs text-slate-400">「完成」只对已实测可自动化的任务开放；标为「复杂」的任务需在客户端手动完成。<br>
        执行按「参与 → 等待落库 → 触发 → 复查」串行进行，请勿中途并行操作同一账号。</p>
      <button onclick="closeModal()" class="px-3 py-1.5 rounded-lg border text-sm">关闭</button>
    </div>`;
}

/* ==========================================================================
   按钮「加载中」态（防呆 + 让用户知道要等）
   --------------------------------------------------------------------------
   之前的问题：点「执行」后按钮**毫无变化**，也没有防重复点击。
   而单账号跑一轮要几分钟 —— 用户只能对着一个没反应的按钮猜，
   于是以为卡死，还会反复点（叠出更多请求）。
   这里统一：立刻禁用 + 转圈 + 显示已用秒数。
   ========================================================================== */

/** 按钮进入「加载中」，返回一个 restore 函数（务必在 finally 里调用）。 */
function btnBusy(btn, text) {
  if (!btn) return () => {};
  const html = btn.innerHTML;
  const wasDisabled = btn.disabled;
  btn.dataset.busy = "1";
  btn.disabled = true;
  btn.classList.add("opacity-60", "cursor-not-allowed");
  const t0 = Date.now();
  const render = () => {
    const s = Math.floor((Date.now() - t0) / 1000);
    // 显示秒数：用户能看出「在动」，也能大致判断还要等多久
    btn.innerHTML = `<i class="fa-solid fa-spinner fa-spin mr-1"></i>${esc(text)}${s ? " " + s + "s" : ""}`;
  };
  render();
  const timer = setInterval(render, 1000);
  return () => {
    clearInterval(timer);
    btn.dataset.busy = "";
    btn.disabled = wasDisabled;
    btn.classList.remove("opacity-60", "cursor-not-allowed");
    btn.innerHTML = html;
  };
}

/** 是否正在忙（防呆：重复点击直接忽略）。 */
function btnIsBusy(btn) {
  return !!(btn && btn.dataset && btn.dataset.busy === "1");
}

/* 执行任务（taskCode 为空 = 全部可自动化任务）
   走**异步接口 + 进度弹窗**：单账号十几个任务要跑几分钟，
   同步接口只会让用户对着一个没有反馈的按钮干等，还会撞 nginx 60s 超时。 */
async function growthDoRun(id, taskCode, btn){
  if (btnIsBusy(btn)) return;          // 防呆：已在执行就别再点一次
  const label = taskCode ? `任务 ${taskCode}` : "全部可自动化任务";
  if (!await uiConfirm({kind:"info", danger:false, title:"执行成长任务",
      message:`确认对账号执行「${label}」？\n将自动参与并触发完成，随后自动领奖。\n（单账号可能需要几分钟，可关闭弹窗，后台继续执行）`,
      okText:"开始执行"})) return;

  const restore = btnBusy(btn, "执行中");
  try {
    await runJob({
      title: "执行成长任务",
      iconHtml: '<i class="fa-solid fa-seedling mr-1 text-emerald-600"></i>',
      submitUrl: "/api/growth/run-async",
      body: { account_ids: [id], task_codes: taskCode ? [taskCode] : null },
      label: x => x.name || x.account_id,
      detail: x => {
        if (!x.ok) return x.skipped || x.msg || "失败";
        if (x.noop) return x.noop_reason || "无可做任务";
        const done = (x.tasks || []).filter(t => t.ok && !t.skipped).length;
        const skipped = (x.tasks || []).filter(t => t.skipped).length;
        return done ? `完成 ${done} 个任务` + (skipped ? `，跳过 ${skipped}` : "")
                    : `跳过 ${skipped} 个`;
      },
      amount: x => (x.credit > 0)
        ? `<span class="font-semibold text-amber-600 shrink-0">+${x.credit}</span>` : "",
      icon: x => (x.credit > 0)
        ? '<i class="fa-solid fa-circle-check text-emerald-500 shrink-0"></i>'
        : x.ok ? '<i class="fa-solid fa-minus-circle text-slate-400 shrink-0"></i>'
               : '<i class="fa-solid fa-circle-xmark text-red-500 shrink-0"></i>',
      doneText: d => {
        const r = (d.items || [])[0] || {};
        const c = r.credit || 0;
        return c > 0 ? `完成，获得 ${c} 积分` : "执行完成";
      },
      summaryHtml: d => {
        const r = (d.items || [])[0] || {};
        const parts = [];
        const done = (r.tasks || []).filter(t => t.ok && !t.skipped).length;
        if (done) parts.push(`完成 <b>${done}</b> 个任务`);
        if (r.credit) parts.push(`<b class="text-amber-600">+${r.credit} 积分</b>`);
        if (r.energy) parts.push(`+${r.energy} 能量`);
        if (r.balance_remain != null) {
          parts.push(`余额 <b>${r.balance_remain}/${r.balance_total}</b>`);
        }
        // 跳过/失败要说清原因，否则只有「完成 0 个」像执行失败
        const blocked = (r.tasks || []).filter(t => !t.ok && !t.skipped);
        if (blocked.length) {
          parts.push(`<span class="text-red-600">${blocked.length} 个未完成</span>`);
        }
        return parts.join(" · ") || "执行完成";
      },
      doneToast: d => {
        const r = (d.items || [])[0] || {};
        return r.credit > 0 ? `执行完成，获得 ${r.credit} 积分` : "执行完成";
      },
      // 完成后刷新列表（余额）**并**刷新任务弹窗 —— 用户反馈「完成之后没刷新」
      onFinish: () => {
        loadAccounts();
        const cur = window._growthTaskAccount;
        if (cur === id) growthTasks(id, "");
      },
    });
  } finally {
    restore();
  }
}

/* 领取奖励（taskCode 为空 = 所有已完成待领取） */
async function growthDoClaim(id, taskCode, btn){
  if (btnIsBusy(btn)) return;
  const restore = btnBusy(btn, "领取中");
  try {
    const r = await api("/api/growth/claim", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ account_ids: [id], task_codes: taskCode ? [taskCode] : null }),
    });
    const { ok, data: d } = await safeJson(r);
    if (!r.ok) { toast("领取失败: " + (d.detail || "未知错误"), "err"); return; }
    const a = (d.results || [])[0] || {};
    const got = a.total_credit || 0;
    if (got > 0) {
      // 带上刷新后的余额，用户能立刻看到「积分确实到账了」
      const bal = (a.balance_remain != null)
        ? `，当前余额 ${a.balance_remain}/${a.balance_total}` : "";
      toast(`领取成功，获得 ${got} 积分${bal}`, "ok");
    }
    else if ((a.claimed || []).length && (a.claimed || []).every(c => c.already))
      toast("奖励此前已领取", "ok");
    else toast("没有可领取的奖励", "ok");
    loadAccounts();
    // 刷新弹窗内容（列表里的状态/余额要跟着变）
    const cur = window._growthTaskAccount;
    if (cur === id) growthTasks(id, "");
  } catch (e) {
    toast("领取异常: " + String(e), "err");
  } finally {
    restore();
  }
}

/* 批量做任务：所有 active 账号，逐个执行 + 领奖 */
async function growthRunBatch(){
  const r0 = await api("/api/accounts");
  if (!r0.ok) { toast("获取账号列表失败", "err"); return; }
  const d0 = await r0.json();
  const list = (d0.accounts || d0.items || []).filter(a => a.status === "active");
  if (!list.length) { toast("没有可用账号", "err"); return; }

  if (!await uiConfirm({kind:"warn", danger:true, title:"批量做成长任务",
      message:`确认对 ${list.length} 个账号批量执行？\n流程：自动参与 → 触发完成 → 自动领取。\n仅处理已实测可自动化的任务，其余跳过。`,
      okText:"开始执行"})) return;

  // 交给后台线程串行跑，前端只轮询进度：
  // 原先前端逐个账号发两轮请求（run + claim），xx 个账号要 6 分钟以上，
  // nginx 默认 60s 就超时，体感是「点了没反应」。现在点完立刻有进度条。
  await runJob({
    title: "批量做成长任务",
    iconHtml: '<i class="fa-solid fa-seedling mr-1 text-emerald-600"></i>',
    submitUrl: "/api/growth/run-async",
    body: { account_ids: [], task_codes: null },
    label: x => x.name || x.account_id,
    detail: x => {
      if (!x.ok) return x.msg || "失败";
      if (x.noop) return x.noop_reason || "无可做任务";
      const done = (x.tasks || []).filter(t => t.ok && !t.skipped).length;
      return done ? `完成 ${done} 个任务` : "无可做任务";
    },
    amount: x => (x.credit > 0)
      ? `<span class="font-semibold text-amber-600 shrink-0">+${x.credit}</span>` : "",
    icon: x => (x.credit > 0)
      ? '<i class="fa-solid fa-circle-check text-emerald-500 shrink-0"></i>'
      : x.ok ? '<i class="fa-solid fa-minus-circle text-slate-400 shrink-0"></i>'
             : '<i class="fa-solid fa-circle-xmark text-red-500 shrink-0"></i>',
    doneText: d => {
      const r = d.result || {};
      return `完成，共 ${r.accounts || d.total} 个账号，合计获得 ${r.credit || 0} 积分`;
    },
    summaryHtml: d => {
      const r = d.result || {};
      const items = d.items || [];
      const noopN = items.filter(x => x.noop).length;
      const parts = [`完成任务 <b>${r.tasks_done || 0}</b> 个`];
      if (r.credit) parts.push(`<b class="text-amber-600">+${r.credit} 积分</b>`);
      if (r.energy) parts.push(`+${r.energy} 能量`);
      // 全部无可做时要说清原因，否则只有一句「完成 0 个」看着像执行失败
      if (noopN) {
        parts.push(noopN === d.total
          ? `<span class="text-slate-600">${noopN} 个账号的任务已全部领完，本次无新任务</span>`
          : `${noopN} 个账号无可做任务`);
      }
      if (r.failed && r.failed.length) parts.push(`<span class="text-red-600">失败 ${r.failed.length} 个账号</span>`);
      return parts.join(" · ");
    },
    doneToast: d => {
      const r = d.result || {};
      const noopN = (d.items || []).filter(x => x.noop).length;
      if (r.credit > 0) return `批量完成，共获得 ${r.credit} 积分`;
      if (noopN && noopN === d.total) return `批量完成：${noopN} 个账号的任务均已领完，无新任务`;
      return "批量完成，无新增积分";
    },
    onFinish: () => loadAccounts(),
  });
}

/* 积分明细（全部积分包，按到期升序）
 *
 * 优先用库内快照（秒开）；点「重新采集」才真调上游。这是本次的性能取向：
 * 打开弹窗时再打一次上游，每个号要等 0.4s，用户只是想看一眼而已。
 * 到期口径由后端 admin/credits.py 统一处理，前端只负责展示 ——
 * 之前前端自己用 `new Date(p.deduction_end)` 判过期，踩的就是
 * 2034 占位值被当成真实到期日的坑（那个包永远显示「未过期」）。 */
async function viewCreditDetails(id, name, force){
  openModal(`<h3 class="font-bold mb-1"><i class="fa-solid fa-list-ul mr-1"></i> 积分明细 — ${esc(name)}</h3>
    <div class="flex items-center justify-between mb-3 gap-2">
      <p class="text-xs m-0" style="color:var(--fg-muted)">按到期时间升序 —— 排最前的就是最先作废的包。</p>
      <button onclick="viewCreditDetails(${id},'${esc(name)}',true)" id="cdReloadBtn"
              class="text-xs px-2-5 py-1.5 rounded-lg border hover:bg-slate-50 whitespace-nowrap">
        <i class="fa-solid fa-cloud-arrow-down mr-1"></i>重新采集</button>
    </div>
    <div id="creditDetailBody"><p class="text-sm" style="color:var(--fg-subtle)">加载中...</p></div>
    <div class="flex justify-end mt-4"><button onclick="closeModal()" class="px-3 py-1.5 rounded-lg border text-sm">关闭</button></div>`);
  try {
    const r = await api("/api/accounts/"+id+"/credit-details" + (force ? "?refresh=true" : ""));
    const { ok, data:d } = await safeJson(r);
    if(!r.ok){ $("#creditDetailBody").innerHTML = `<p class="text-red-500 text-sm">获取失败: ${esc(d.detail||"未知错误")}</p>`; return; }
    const c = d.credits || {};
    // 「积分明细」要看**全量**（含已用完的，用户需要确认某个包确实用完了），
    // 而且后端已按到期升序排好 —— 前端不再自己排，避免两处排序口径漂移。
    const rs = c.all_resources || c.resources || [];
    const active = rs.filter(p => Number(p.remaining) > 0);
    const usedUp = rs.filter(p => Number(p.remaining) <= 0);
    const soon = Number(c.expiring_soon_remaining || 0);
    const stale = d.source === "cache"
      ? `<span class="exp-badge ever"><i class="fa-solid fa-clock-rotate-left"></i>本地快照</span>` : "";

    $("#creditDetailBody").innerHTML = `
      <div class="modal-stat-grid gap-3 mb-3">
        ${statCard("当前剩余", fmtCredit(c.total_remaining),
            { icon:"fa-wallet", iconColor:"text-slate-400", sub:`总额度 ${fmtCredit(c.total_capacity)}` })}
        ${statCard(`${c.expiring_soon_days || 7} 天内到期`, fmtCredit(soon),
            { icon:"fa-fire", iconColor:"text-orange-500", tone: soon > 0 ? "warn" : "",
              sub: soon > 0 ? "不用完会作废" : "暂无即将作废" })}
        ${statCard("最近到期", c.soonest_days_left != null
              ? (c.soonest_days_left < 1
                  ? Math.max(1, Math.round(c.soonest_days_left * 24)) + " 小时内"
                  : Math.floor(c.soonest_days_left) + " 天后")
              : "长期有效",
            { icon:"fa-hourglass-half", iconColor:"text-slate-400",
              tone: soon > 0 ? "warn" : "", sub: esc(c.soonest_expire_at
                  ? fmtTime(new Date(c.soonest_expire_at).toISOString().replace('T',' ').slice(0,19)) : "") })}
        ${statCard("积分包", `${active.length} / ${rs.length}`,
            { icon:"fa-boxes-stacked", iconColor:"text-slate-400",
              sub: active.length < rs.length ? `已用完 ${rs.length - active.length} 个` : "全部仍有剩余" })}
      </div>
      ${d.error ? `<div class="mb-3 fs-11-5" style="color:var(--danger)">
        <i class="fa-solid fa-triangle-exclamation mr-1"></i>上游采集失败（显示的是本地快照）：${esc(d.error)}</div>` : ""}
      <div class="flex items-center gap-2 mb-2 text-[11px]">${stale}
        <span style="color:var(--fg-subtle)">${d.source === "live" ? "本次已从上游采集" : "来自本地快照，可点「重新采集」更新"}</span>
        <span style="color:var(--fg-subtle)">· 按到期时间升序</span></div>
      <div class="card p-3">
        ${active.length ? active.map(p => pkgDetailRow(p)).join("")
          : `<div class="empty">该账号没有仍有剩余的积分包。</div>`}
        ${usedUp.length ? `
          <details class="mt-2">
            <summary class="cursor-pointer fs-11-5 select-none py-1"
                     style="color:var(--fg-muted)">已用完的 ${usedUp.length} 个包（点击展开）</summary>
            <div class="mt-1">${usedUp.map(p => pkgDetailRow(p)).join("")}</div>
          </details>` : ""}
      </div>`;
  } catch(e) { $("#creditDetailBody").innerHTML = `<p class="text-red-500 text-sm">请求异常: ${esc(e.message)}</p>`; }
}

/* 请求用量（服务端分页） */
let _ruState = { id:0, name:"", page:1, size:20, total:0, start:"", end:"" };
const _RU_FIELD_MAP = {
  requestId:"请求ID", credit:"积分消耗", model:"模型",
  client:"客户端", requestTime:"请求时间",
  inputTrunc:"输入(截断)", input:"输入(完整)", agentPurpose:"用途",
};
async function viewRequestUsage(id, name){
  const today = new Date().toISOString().slice(0,10);
  _ruState = { id, name, page:1, size:20, total:0, start:today, end:today };
  openModal(`
    <h3 class="font-bold mb-1"><i class="fa-solid fa-chart-line mr-1"></i> 请求用量 — ${esc(name)}</h3>
    <div class="flex gap-2 mb-3 flex-wrap">
      <input id="ruStart" type="date" class="border rounded px-2 py-1 text-sm" value="${today}" />
      <input id="ruEnd" type="date" class="border rounded px-2 py-1 text-sm" value="${today}" />
      <button onclick="_ruState.start=$('#ruStart').value;_ruState.end=$('#ruEnd').value;doLoadRequestUsage(1)" class="px-3 py-1 bg-wb text-white rounded text-sm">查询</button>
    </div>
    <div id="ruBody" class="text-sm text-slate-400">点击「查询」加载用量数据（来自 WorkBuddy 后端 API）</div>
    <div class="flex justify-end mt-4"><button onclick="closeModal()" class="px-3 py-1.5 rounded-lg border text-sm">关闭</button></div>`);
}
async function doLoadRequestUsage(page){
  _ruState.page = page || 1;
  const start = (_ruState.start || "") + " 00:00:00";
  const end = (_ruState.end || "") + " 23:59:59";
  const body = $("#ruBody"); if(body) body.innerHTML = "查询中...";
  try {
    const r = await api(`/api/accounts/${_ruState.id}/request-usage?start_time=${encodeURIComponent(start)}&end_time=${encodeURIComponent(end)}&page_num=${_ruState.page}&page_size=${_ruState.size}`);
    const { ok, data:d } = await safeJson(r);
    if(!r.ok){ if(body) body.innerHTML = `<p class="text-red-500">查询失败: ${esc(d.detail||"")}</p>`; return; }
    const wrapper = d.data || {};
    const items = wrapper.data || wrapper.list || wrapper.records || [];
    const arr = Array.isArray(items) ? items : (items ? [items] : []);
    const total = wrapper.total || arr.length;
    _ruState.total = total;
    if(!arr.length){ if(body) body.innerHTML = `<p class="text-slate-400">该时间段无请求数据</p>`; return; }

    const allKeys = new Set();
    for(const it of arr){ for(const k of Object.keys(it)) allKeys.add(k); }
    const keyOrder = ["requestTime","model","credit","client","agentPurpose","inputTrunc","input","requestId"];
    const sortedKeys = [...allKeys].sort((a,b) => {
      const ia = keyOrder.indexOf(a), ib = keyOrder.indexOf(b);
      if(ia>=0 && ib>=0) return ia-ib; if(ia>=0) return -1; if(ib>=0) return 1; return a.localeCompare(b);
    });
    const trunc = (s, len=80) => !s ? '' : (String(s).length > len ? String(s).slice(0,len)+'...' : s);
    const table = `
      <div class="rounded-lg border overflow-x-auto">
        <table class="w-full text-xs min-w"><thead class="bg-slate-50 text-slate-500 sticky top-0"><tr>${
          sortedKeys.map(k => `<th class="px-2 py-1.5 text-left whitespace-nowrap">${_RU_FIELD_MAP[k]||k}</th>`).join('')
        }</tr></thead><tbody>${arr.map(it => `<tr class="border-t hover:bg-slate-50">${
          sortedKeys.map(k => {
            let v = it[k];
            if(k === 'credit') return `<td class="px-2 py-1 ${v>0?'text-amber-600 font-medium':'text-slate-400'}">${v}</td>`;
            const sv = String(v ?? '');
            if(sv.length > 60) return `<td class="px-2 py-1 max-w-[260px]" title="${esc(sv)}">${esc(trunc(sv))}</td>`;
            return `<td class="px-2 py-1 whitespace-nowrap">${esc(sv||'-')}</td>`;
          }).join('')
        }</tr>`).join('')}</tbody></table>
      </div>`;
    const totalPages = Math.max(1, Math.ceil(total / _ruState.size));
    const pager = totalPages > 1 ? `<div class="flex justify-between items-center mt-3 text-xs text-slate-500">
        <span>共 ${total} 条 · 第 ${_ruState.page}/${totalPages} 页</span>
        <span class="flex gap-1">
          <button class="pg-btn px-2 py-1 rounded border ${_ruState.page<=1?'opacity-40 pointer-events-none':''} hover:bg-slate-50" onclick="doLoadRequestUsage(${_ruState.page-1})"><i class="fa-solid fa-chevron-left"></i></button>
          <button class="pg-btn px-2 py-1 rounded border ${_ruState.page>=totalPages?'opacity-40 pointer-events-none':''} hover:bg-slate-50" onclick="doLoadRequestUsage(${_ruState.page+1})"><i class="fa-solid fa-chevron-right"></i></button>
        </span></div>` : `<div class="text-xs text-slate-400 mt-3">共 ${total} 条</div>`;
    if(body) body.innerHTML = table + pager;
  } catch(e){ if(body) body.innerHTML = `<p class="text-red-500">异常: ${esc(e.message)}</p>`; }
}

/* 扫描本机账号（已按 UID 去重 + 标记号池已有；解释「磁盘无文件但号池已有」的情况） */
async function scanLocal(){
  const r = await api("/api/accounts/scan-local"); const d = await r.json().catch(()=>({}));
  if(!r.ok){ toast("扫描失败","err"); return; }
  if(!d.exists){ openModal(`<h3 class="font-bold mb-3">扫描本机账号</h3><p class="text-sm text-slate-500">未找到登录目录：<br><code class="text-xs">${esc(d.dir||"")}</code></p><div class="flex justify-end mt-4"><button onclick="closeModal()" class="px-3 py-1.5 rounded-lg border text-sm">关闭</button></div>`); return; }
  // 交叉对比号池，标出「已在号池但本机无登录文件」的账号（如多设备导入的情况）
  let poolUids = new Set();
  try { const ar = await api("/api/accounts"); const ad = await ar.json(); poolUids = new Set((ad.items||[]).map(a=>a.uid)); } catch(e){}
  const scanUids = new Set((d.items||[]).map(it=>it.uid));
  const onlyInPool = [...poolUids].filter(u => u && !scanUids.has(u));
  const notePool = onlyInPool.length ? `<div class="mt-3 text-[11px] text-amber-700 bg-amber-50 rounded-lg px-3 py-2 border border-amber-100">提示：号池中还有 ${onlyInPool.length} 个账号（如 ${esc(onlyInPool.slice(0,3).join("、"))}${onlyInPool.length>3?' 等':''}）本机登录目录里找不到对应 .info 文件——它们通常是其它设备导入或登录态已清理，不会出现在下方扫描列表，属于正常情况。</div>` : "";
  const scanTotal = (d.items||[]).length;
  const currentCount = (d.items||[]).filter(it=>it.is_active).length;
  const poolExisting = (d.items||[]).filter(it=>poolUids.has(it.uid)).length;

  const makeExpLabel = (it) => {
    const expired = it.expires_ts && it.expires_ts < Date.now();
    let label = it.expires_at || '-';
    if (it.expires_at && !expired && it.expires_ts) {
      const days = Math.floor((it.expires_ts - Date.now()) / 86400000);
      if (days < 365) label += ` · ${days}天后`;
    }
    return { expired, label };
  };

  const desktopRows = (d.items||[]).map(it => {
    const inPool = poolUids.has(it.uid);
    const shortUid = (it.uid||"").length > 12 ? it.uid.slice(0,8)+"..."+it.uid.slice(-4) : (it.uid||"-");
    const fileName = it.file ? it.file.replace(/^.*[\\\\/]/,'') : "-";
    const { expired, label } = makeExpLabel(it);
    return `
    <tr class="border-b border-slate-100 last:border-0 hover:bg-slate-50">
      <td class="px-3 py-2.5">
        <div class="flex items-center gap-2">
          <div class="w-8 h-8 rounded-full bg-indigo-50 text-indigo-600 flex items-center justify-center text-xs font-bold shrink-0">${esc((it.nickname||"?").slice(0,1))}</div>
          <div class="min-w-0">
            <div class="text-sm font-medium text-slate-700 truncate" title="${esc(it.nickname)}">${esc(it.nickname||"-")}</div>
            <div class="text-[11px] text-slate-400 truncate max-w-[220px]" title="${esc(it.file)}">${esc(fileName)}</div>
            <div class="text-[11px] text-slate-400 font-mono truncate" title="${esc(it.uid)}">${esc(shortUid)} · ${esc(it.domain||"-")}</div>
          </div>
        </div>
      </td>
      <td class="px-3 py-2.5 text-xs ${expired?'text-red-500 font-medium':'text-slate-500'}"><span class="whitespace-nowrap">${label}</span>${it.credential_error?`<div class="text-amber-600 mt-1">${esc(it.credential_error)}</div>`:''}</td>
      <td class="px-3 py-2.5 text-right">
        <div class="flex flex-wrap items-center justify-end gap-1.5">
          ${it.is_active?'<span class="px-2 py-0.5 rounded-full text-[10px] bg-emerald-100 text-emerald-700">当前</span>':''}
          ${inPool?'<span class="px-2 py-0.5 rounded-full text-[10px] bg-indigo-100 text-indigo-700">号池已有</span>':''}
          <button onclick="importOne('${encodeURIComponent(it.file)}')" ${inPool?'disabled':''} class="${inPool?'text-slate-300 cursor-not-allowed border-slate-100 bg-slate-50':'text-indigo-600 hover:text-indigo-800 border-indigo-100 hover:bg-indigo-50'} text-xs font-medium px-2 py-1 rounded border"><i class="fa-solid ${inPool?'fa-check':'fa-download'} mr-1"></i>${inPool?'已导入':'导入'}</button>
        </div>
      </td>
    </tr>`;
  }).join("") || `<tr><td colspan="3" class="px-3 py-8 text-center text-slate-400 text-sm">未发现 .info 登录文件</td></tr>`;

  const mobileCards = (d.items||[]).map(it => {
    const inPool = poolUids.has(it.uid);
    const shortUid = (it.uid||"").length > 12 ? it.uid.slice(0,8)+"..."+it.uid.slice(-4) : (it.uid||"-");
    const fileName = it.file ? it.file.replace(/^.*[\\\\/]/,'') : "-";
    const { expired, label } = makeExpLabel(it);
    return `
    <div class="px-3 py-3 border-b border-slate-100 last:border-0">
      <div class="flex items-start gap-2.5">
        <div class="w-9 h-9 rounded-full bg-indigo-50 text-indigo-600 flex items-center justify-center text-xs font-bold shrink-0">${esc((it.nickname||"?").slice(0,1))}</div>
        <div class="flex-1 min-w-0">
          <div class="text-sm font-medium text-slate-700 truncate" title="${esc(it.nickname)}">${esc(it.nickname||"-")}</div>
          <div class="text-[11px] text-slate-400 truncate" title="${esc(it.file)}">${esc(fileName)}</div>
          <div class="text-[11px] text-slate-400 font-mono truncate">${esc(shortUid)} · ${esc(it.domain||"-")}</div>
          <div class="text-[11px] ${expired?'text-red-500 font-medium':'text-slate-500'} mt-0.5">Token 到期：${label}</div>
          ${it.credential_error?`<div class="text-[11px] text-amber-600 mt-1">${esc(it.credential_error)}</div>`:''}
          <div class="flex flex-wrap items-center gap-1.5 mt-2">
            ${it.is_active?'<span class="px-2 py-0.5 rounded-full text-[10px] bg-emerald-100 text-emerald-700">当前</span>':''}
            ${inPool?'<span class="px-2 py-0.5 rounded-full text-[10px] bg-indigo-100 text-indigo-700">号池已有</span>':''}
            <button onclick="importOne('${encodeURIComponent(it.file)}')" ${inPool?'disabled':''} class="${inPool?'text-slate-300 cursor-not-allowed border-slate-100 bg-slate-50':'text-indigo-600 hover:text-indigo-800 border-indigo-100 hover:bg-indigo-50'} text-xs font-medium px-2 py-1 rounded border"><i class="fa-solid ${inPool?'fa-check':'fa-download'} mr-1"></i>${inPool?'已导入':'导入'}</button>
          </div>
        </div>
      </div>
    </div>`;
  }).join("") || `<div class="px-3 py-8 text-center text-slate-400 text-sm">未发现 .info 登录文件</div>`;

  openModal(`
    <div class="flex flex-col md:flex-row md:items-start justify-between mb-3 gap-3">
      <div class="min-w-0">
        <h3 class="text-base font-bold text-slate-800 flex items-center gap-2"><i class="fa-solid fa-magnifying-glass text-indigo-500"></i> 扫描本机账号</h3>
        <p class="text-xs text-slate-500 mt-1 break-all">目录：<code class="bg-slate-100 px-1 rounded text-[11px]">${esc(d.dir)}</code>${d.active_uid?` · 当前 UID：<code class="bg-slate-100 px-1 rounded text-[11px]">${esc(d.active_uid.slice(0,12))}</code>`:''}</p>
      </div>
      <div class="flex flex-row flex-wrap gap-1.5 text-[10px] shrink-0">
        <span class="px-2 py-1 rounded-full bg-blue-50 text-blue-600 border border-blue-100">新发现 ${scanTotal}</span>
        <span class="px-2 py-1 rounded-full bg-emerald-50 text-emerald-600 border border-emerald-100">当前 ${currentCount}</span>
        <span class="px-2 py-1 rounded-full bg-indigo-50 text-indigo-600 border border-indigo-100">号池已有 ${poolExisting}</span>
      </div>
    </div>
    <div class="bg-white rounded-xl border border-slate-200 overflow-hidden">
      <div class="hidden md:block overflow-x-auto max-h-72">
        <table class="tbl">
          <thead class="bg-slate-50 text-slate-500 text-left sticky top-0 z-10 shadow-sm"><tr>
            <th class="px-3 py-2 text-xs font-medium">账号</th><th class="px-3 py-2 text-xs font-medium whitespace-nowrap">Token 到期</th><th class="px-3 py-2 text-xs font-medium text-right">状态 / 操作</th>
          </tr></thead>
          <tbody>${desktopRows}</tbody>
        </table>
      </div>
      <div class="md:hidden max-h-72 overflow-y-auto">${mobileCards}</div>
    </div>${notePool}
    <div class="flex flex-col md:flex-row justify-between items-stretch md:items-center mt-4 pt-3 border-t border-slate-100 gap-3">
      <span class="text-xs text-slate-400">导入后自动用真实昵称命名，并刷新余额；已导入账号会被跳过。</span>
      <div class="flex gap-2 justify-end">
        <button onclick="closeModal()" class="px-3 py-1.5 rounded-lg border text-sm hover:bg-slate-50">关闭</button>
        <button onclick="importAll()" class="px-3 py-1.5 rounded-lg btn-primary"><i class="fa-solid fa-download mr-1"></i>全部导入号池</button>
      </div>
    </div>`);
}
async function importOne(file){
  const r = await api("/api/accounts/import-local",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({files:[decodeURIComponent(file)]})});
  const d = await r.json().catch(()=>({}));
  if(r.ok){
    toast(d.skipped ? `该账号已在号池，已跳过` : `已导入 ${d.added||0} 个`,
          d.skipped ? "err" : "ok");
    closeModal(); loadAccounts();
  }
  else toast("导入失败","err");
}
async function importAll(){
  const r = await api("/api/accounts/import-local",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({all:true})});
  const d = await r.json().catch(()=>({}));
  if(r.ok){
    const parts = [`已导入 ${d.added||0} 个`];
    if(d.skipped) parts.push(`跳过 ${d.skipped} 个重复`);
    if(d.errors && d.errors.length) parts.push(`${d.errors.length} 个失败`);
    toast(parts.join("，"));
    closeModal(); loadAccounts();
  }
  else toast("导入失败","err");
  if(d.errors) console.warn(d.errors);
}
async function refreshAll(){
  await runJob({title:'刷新全部账号余额与到期快照', submitUrl:'/api/accounts/refresh-batch', body:{},
    label:item => item.account || item.account_id, detail:item => item.reason || '',
    amount:() => '', icon:item => item.ok ? '<i class="fa-solid fa-check text-emerald-500"></i>' : '<i class="fa-solid fa-clock text-amber-600"></i>',
    doneText:job => job.result?.summary || '刷新完成', summaryHtml:() => '',
    doneToast:job => job.result?.summary || '刷新完成',
    onFinish:() => { loadAccounts(); if (_creditStats) loadCreditStats(); }
  });
}
