/* ==========================================================================
   积分到期面板（这是「快到期的先用完」这条策略的观察窗）
   --------------------------------------------------------------------------
   借鉴参考项目 workbuddy-switch 的两处：
     * 「近期到期」——把最近要作废的积分包直接摊开，而不是只给一个总额
     * 「积分总览 / 账号消耗构成」——把存量（还剩多少、多久到期）与
       流量（谁在烧）放在一起看，才能判断「调度到底有没有把快过期的用掉」

   关键设计：**排序与后端调度共用同一套分级**（admin/credits.urgency_rank）。
   界面上排第一的账号就是下一个会被选中的账号 —— 两处口径一旦不一致，
   用户会认为调度坏了，而实际只是排序不同。
   ========================================================================== */

async function loadCreditStats(sync) {
  if (sync) {
    if (_creditSyncing) { toast("正在采集中，请稍候", "err"); return; }
    _creditSyncing = true;
    const btn = $("#creditSyncBtn");
    const old = btn ? btn.innerHTML : "";
    if (btn) { btn.disabled = true; btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin mr-1"></i> 采集中...'; }
    try {
      // 逐号串行采集，账号多时会到几十秒 —— 给明确的等待提示，
      // 而不是让界面静默卡住（用户会以为点坏了）。
      toast("开始重新采集全部账号的积分到期快照…");
      const r = await api("/api/accounts/credits/sync", { method: "POST" });
      const { ok, data } = await safeJson(r);
      if (!ok) { toast("采集失败: " + (data.detail || ""), "err"); return; }
      const failed = data.failed || 0;
      toast(`采集完成：成功 ${data.refreshed}/${data.total}`
        + (failed ? `，${failed} 个失败` : "")
        + (data.credits_expiring_soon ? `，7 天内到期 ${data.credits_expiring_soon}` : ""));
      loadAccounts();   // 概览卡与侧栏角标同步刷新
    } catch (e) {
      toast("采集异常: " + (e && e.message ? e.message : e), "err");
    } finally {
      _creditSyncing = false;
      if (btn) { btn.disabled = false; btn.innerHTML = old; }
    }
  }

  const includeDisabled = $("#creditShowDisabled") ? $("#creditShowDisabled").checked : false;
  const r = await api("/api/credits/expiry?include_disabled=" + (includeDisabled ? "true" : "false"));
  const { ok, data } = await safeJson(r);
  if (!ok) { toast("加载积分到期失败: " + (data.detail || ""), "err"); return; }
  _creditStats = data;
  renderCreditOverview(data);
  renderCreditRisk(data);
  renderCreditPackages(data);
  renderCreditUsage(data);
  renderCreditAccounts(data);
}

/** 概览卡：存量 + 风险 + 最紧迫账号。 */
function renderCreditOverview(d) {
  const s = d.summary;
  const box = $("#creditOverview");
  if (!box) return;
  const atRisk = Number(s.at_risk_ratio || 0) * 100;
  // 概览卡用**余额口径**的可用积分（与账号面板「可用积分」一致）。
  // 快照口径只覆盖采集过到期数据的号，拿它当「总剩余」会偏小，
  // 于是同一块屏上两个面板显示两个不同的总数。
  const avail = Number(s.available_remaining != null ? s.available_remaining : s.total_remaining);
  const snapAcc = Number(s.snapshot_accounts || s.accounts || 0);
  box.innerHTML = `
    ${statCard("可用积分", fmtCredit(avail), {
        icon:"fa-wallet", iconColor:"text-slate-400", tone:"brand",
        sub:`${s.accounts} 个启用账号 · ${s.expiring_packages} 个快到期包` })}
    ${statCard(`${d.expiring_soon_days} 天内到期`, fmtCredit(s.expiring_soon_remaining), {
        icon:"fa-fire", iconColor:"text-orange-500",
        tone: s.expiring_soon_remaining > 0 ? "warn" : "brand",
        sub: s.expiring_soon_remaining > 0
          ? `占全部剩余 ${atRisk.toFixed(1)}% · 不用完会作废`
          : "暂无即将作废的额度" })}
    ${statCard("长期有效", fmtCredit(s.evergreen_remaining), {
        icon:"fa-infinity", iconColor:"text-slate-400", tone:"brand",
        sub:"没有作废风险，留到最后用" })}
    ${statCard("最紧迫账号", s.soonest_account_name || "无", {
        icon:"fa-hourglass-half", iconColor:"text-slate-400",
        tone: s.expiring_soon_remaining > 0 ? "warn" : "brand",
        sub: s.soonest_days_left != null
          ? `${s.soonest_days_left < 1
              ? Math.max(1, Math.round(s.soonest_days_left * 24)) + " 小时内到期"
              : Math.floor(s.soonest_days_left) + " 天后到期"}`
          : "全部长期有效" })}
    ${s.expired_remaining > 0 ? `<div style="grid-column:1/-1" class="fs-11-5 px-1"
        style="color:var(--danger)"><i class="fa-solid fa-triangle-exclamation mr-1"></i>
        有 ${fmtCredit(s.expired_remaining)} 积分已过期但账面仍有剩余（上游扣减延迟），建议核对。</div>` : ""}`;
}

/** 到期风险分布：把各时间档要作废的额度画成一条堆叠条 + 图例。 */
function renderCreditRisk(d) {
  const box = $("#creditRiskBar");
  const hint = $("#creditRiskHint");
  if (!box) return;
  const wins = (d.windows || []).filter(w => w.amount > 0);
  const total = Number(d.summary.total_remaining || 0);
  const evergreen = Number(d.summary.evergreen_remaining || 0);
  // 如实标注覆盖范围：分档条只统计「已采集到期快照」的账号
  // （`total_remaining` 是快照口径），没采集的号不在其中。
  // 不写清楚的话，用户会拿它跟上面的「可用积分」对比，觉得数字对不上。
  const _snapN = Number(d.summary.snapshot_accounts || 0);
  const _allN = Number(d.summary.accounts || 0);
  const _cover = _snapN && _allN && _snapN < _allN
    ? `（已采集 ${_snapN}/${_allN} 个账号）` : "";
  if (hint) hint.textContent = total > 0
    ? `共 ${fmtCredit(total)} 积分，按到期时间分档${_cover}` : "";
  if (!wins.length) {
    box.innerHTML = `<div class="empty">没有任何即将到期的额度 —— 全部积分包都是长期有效或已清空。</div>`;
    return;
  }
  const colors = ["var(--danger)", "var(--warn-bar)", "#f59e0b", "#84cc16", "var(--c1)"];
  // windows 是**累计**金额（≤1 天 / ≤3 天 / …），画堆叠条要取增量才不重叠。
  // 各段之和必然 ≤ total，但可能不等于 total：
  //   * 30 天以外的有限期额度（有到期日但很远）既不在任何档里，也
  //     不属于「长期有效」—— 用一个中性灰段把它显示出来，
  //     否则条形图会「看起来少了一截」而没有任何解释。
  let prev = 0;
  const segs = wins.map((w, i) => {
    const delta = Math.max(0, w.amount - prev);
    prev = w.amount;
    const pct = total > 0 ? Math.max(0.6, delta / total * 100) : 0;
    return `<span style="width:${pct}%;background:${colors[i % colors.length]}"
      title="≤${w.days} 天到期：${fmtCredit(delta)} 积分（${w.packages} 个包）"></span>`;
  }).join("");
  const rest = Math.max(0, total - prev - evergreen);
  const everPct = total > 0 ? Math.max(0, evergreen / total * 100) : 0;
  const restPct = total > 0 ? Math.max(0, rest / total * 100) : 0;
  box.innerHTML = `
    <div class="risk-bar mb-3">${segs}${
      restPct > 0.4 ? `<span style="width:${restPct}%;background:var(--c8)"
        title="30 天以外到期：${fmtCredit(rest)} 积分"></span>` : ""}${
      everPct > 0.4 ? `<span style="width:${everPct}%;background:var(--surface-3)"
        title="长期有效：${fmtCredit(evergreen)} 积分"></span>` : ""}</div>
    <div class="flex flex-wrap gap-x-4 gap-y-1-5 fs-11-5" style="color:var(--fg-muted)">
      ${wins.map((w, i) => `<span class="flex items-center gap-1.5">
        <span style="display:inline-block;width:8px;height:8px;border-radius:2px;background:${colors[i % colors.length]}"></span>
        ≤${w.days} 天：<b class="tnum" style="color:var(--fg)">${fmtCredit(w.amount)}</b>
        <span style="color:var(--fg-subtle)">（${w.packages} 个包）</span></span>`).join("")}
      ${rest > 0 ? `<span class="flex items-center gap-1.5">
        <span style="display:inline-block;width:8px;height:8px;border-radius:2px;background:var(--c8)"></span>
        30 天以外：<b class="tnum" style="color:var(--fg)">${fmtCredit(rest)}</b></span>` : ""}
      <span class="flex items-center gap-1.5">
        <span style="display:inline-block;width:8px;height:8px;border-radius:2px;background:var(--surface-3)"></span>
        长期有效：<b class="tnum" style="color:var(--fg)">${fmtCredit(evergreen)}</b></span>
    </div>`;
}

/** 「最近快到期的积分包」：逐包平铺、按到期升序，**分页 + 滚动到底自动加载**。
 *
 * 后端一页只给 60 条（总包数实测 400+ 且会随账号数继续长）。
 * 已加载的页累积在 `_creditPkgLoaded`，用户滚到接近底部时自动取下一页 ——
 * 不用手动点按钮（手点很烦），也不会把整页拉成无限长（那会越用越卡）。
 */
let _creditPkgLoaded = [];      // 已加载的包（按到期升序拼接）
let _creditPkgLoading = false;  // 防重入：一次只发一个续页请求
let _creditPkgScrollBound = false;

function renderCreditPackages(d) {
  const box = $("#creditPackages");
  const hint = $("#creditPkgHint");
  if (!box) return;
  _creditPkgLoaded = d.packages || [];     // 重新加载面板时重置为第一页
  _creditPkgLoading = false;
  const total = Number(d.packages_total || _creditPkgLoaded.length);
  if (hint) {
    hint.textContent = total
      ? `按到期升序 · 已显示 ${_creditPkgLoaded.length}/${total} 个`
      : "";
  }
  if (!_creditPkgLoaded.length) {
    box.innerHTML = `<div class="empty">没有仍有剩余的积分包。<br>点右上「重新采集」从上游拉取最新明细。</div>`;
    updateCreditPkgMore(false);
    return;
  }
  box.innerHTML = _creditPkgLoaded.map(p => pkgRowHtml(p)).join("");
  box.scrollTop = 0;
  updateCreditPkgMore(!!d.has_more);
  bindCreditPkgScroll();
}

/**
 * 绑定「滚动到底自动续页」。
 *
 * 为什么用 `scroll` 事件 + 阈值而不是 IntersectionObserver：
 * 容器固定高度、滚动的是容器本身（不是 window），scroll 事件最直观可靠，
 * 且不需要维护观察者生命周期。**只绑一次**（`_creditPkgScrollBound` 守卫），
 * 否则每次重新渲染都会叠加一个监听器，滚动一次触发 N 次请求。
 */
function bindCreditPkgScroll() {
  const box = $("#creditPackages");
  if (!box || _creditPkgScrollBound) return;
  _creditPkgScrollBound = true;
  box.addEventListener("scroll", () => {
    if (_creditPkgLoading) return;
    // 距底部 120px 内就预取下一页 —— 等真正见底再加载会有一段空白等待
    const nearBottom = box.scrollTop + box.clientHeight >= box.scrollHeight - 120;
    if (!nearBottom) return;
    const total = Number((_creditStats && _creditStats.packages_total) || 0);
    if (total && _creditPkgLoaded.length >= total) return;   // 已取完
    loadMoreCreditPackages();
  }, { passive: true });
}

/**
 * 续页提示行的显隐。
 *
 * `loading=true` 时才显示「正在加载更多」。
 * 注意**不能**用「has_more 就显示」—— 滚动加载的场景下，绝大多数时间
 * 都不是在加载，一直挂个转圈会让用户以为卡住了（这正是第一版的 bug）。
 * 全部取完后 `has_more=false`，此时也不显示。
 */
function updateCreditPkgMore(hasMore, loading) {
  const wrap = $("#creditPkgMore");
  if (!wrap) return;
  wrap.classList.toggle("hidden", !loading);
}

/** 取下一页积分包并**追加**到列表（不重建整页，滚动位置不跳）。 */
async function loadMoreCreditPackages() {
  if (_creditPkgLoading) return;
  _creditPkgLoading = true;
  updateCreditPkgMore(true, true);
  try {
    const r = await api(`/api/credits/expiry?package_offset=${_creditPkgLoaded.length}&package_limit=60`);
    const { ok, data } = await safeJson(r);
    if (!ok) { toast("加载失败：" + (data.detail || ""), "err"); return; }
    const box = $("#creditPackages");
    const add = data.packages || [];
    if (box && add.length) {
      // 追加而不是整体重建：避免滚动位置跳回顶部（用户正在往下翻）
      box.insertAdjacentHTML("beforeend", add.map(p => pkgRowHtml(p)).join(""));
    }
    _creditPkgLoaded = _creditPkgLoaded.concat(add);
    if (_creditStats) {           // 让「总数」与后续判断保持一致
      _creditStats.packages_total = data.packages_total;
      _creditStats.has_more = data.has_more;
    }
    const hint = $("#creditPkgHint");
    const total = Number(data.packages_total || _creditPkgLoaded.length);
    if (hint) {
      hint.textContent = `按到期升序 · 已显示 ${_creditPkgLoaded.length}/${total} 个`
        + (data.has_more ? "" : " · 已全部加载");
    }
  } catch (e) {
    toast("加载异常：" + (e && e.message ? e.message : e), "err");
  } finally {
    _creditPkgLoading = false;
    updateCreditPkgMore(false, false);   // 加载结束即隐藏转圈
  }
}

/** 账号消耗构成：谁在烧积分（数据源 usage_logs 的积分聚合）。 */
async function renderCreditUsage(d) {
  const box = $("#creditUsage");
  const hint = $("#creditUsageHint");
  if (!box) return;
  box.innerHTML = `<div class="fs-12-5 py-4 text-center" style="color:var(--fg-subtle)">加载中...</div>`;
  try {
    const r = await api("/api/credits/usage?days=7&top=12");
    const { ok, data } = await safeJson(r);
    if (!ok) { box.innerHTML = `<div class="empty">加载失败：${esc(data.detail || "")}</div>`; return; }
    const rows = (data.accounts || []).filter(x => x.credits > 0);
    const maxC = Math.max(1, ...rows.map(x => x.credits));
    if (hint) hint.textContent = `近 ${data.range_days} 天 · 合计 ${fmtCredit(data.total_credits)} 积分`;
    if (!rows.length) {
      box.innerHTML = `<div class="empty">近 ${data.range_days} 天没有产生积分消耗。</div>`;
      return;
    }
    box.innerHTML = `<div class="flex flex-col gap-2.5">${rows.map(x => {
      const w = Math.max(2, x.credits / maxC * 100);
      const soonTag = x.expiring_soon_remaining > 0
        ? `<span class="exp-badge soon">${fmtCredit(x.expiring_soon_remaining)} 将到期</span>` : "";
      return `<div>
        <div class="flex items-center justify-between gap-2 fs-12-5">
          <span class="truncate font-medium">${esc(x.account_name)}</span>
          <span class="shrink-0 tnum" style="color:var(--fg-muted)">
            <b style="color:var(--fg)">${fmtCredit(x.credits)}</b> 积分
            <span style="color:var(--fg-subtle)">· ${x.requests} 次</span></span>
        </div>
        <div class="pkg-track" style="margin-top:4px"><i style="width:${w}%"></i></div>
        <div class="flex items-center gap-2 fs-10-5 mt-1" style="color:var(--fg-subtle)">
          <span>剩余 ${fmtCredit(x.remaining)}</span>${soonTag}
        </div>
      </div>`;
    }).join("")}</div>`;
  } catch (e) {
    box.innerHTML = `<div class="empty">加载异常：${esc(String(e && e.message || e))}</div>`;
  }
}

/** 账号到期排行：与调度同序（最紧迫的在最前）。 */
function renderCreditAccounts(d) {
  const body = $("#creditBody");
  const hint = $("#creditAccHint");
  if (!body) return;
  const rows = d.accounts || [];
  if (hint) hint.textContent = `${rows.length} 个账号 · ${d.selection_mode === 'manual' ? '手动优先级' : '自动按到期排序'} · 调整将影响真实账号使用顺序`;
  if ($('#creditAutoOrder')) $('#creditAutoOrder').disabled = d.selection_mode !== 'manual';
  if (!rows.length) {
    body.innerHTML = `<tr><td colspan="9"><div class="empty">没有账号。先在「账号池」里添加。</div></td></tr>`;
    return;
  }
  body.innerHTML = rows.map((a, i) => {
    const soon = Number(a.expiring_soon_remaining || 0);
    const expired = Number(a.expired_remaining || 0);
    const rank = i + 1;
    // 前三名给「快到期」的视觉权重 —— 这三个人就是接下来会被优先使用的号
    const rankHtml = soon > 0 && rank <= 3
      ? `<span class="exp-badge soon" data-tooltip="优先级 ${rank}"
           data-tooltip-description="调度会优先使用这个账号：它还有 7 天内到期、不用完就会作废的额度。排名越靠前，越早被选中。">${rank}</span>`
      : `<span class="tnum" style="color:var(--fg-subtle)">${rank}</span>`;
    const next = (a.next_expiring || []).slice(0, 2)
      .map(p => pkgRowHtml(p, { showAccount: false })).join("");
    const disabled = a.status !== "active"
      ? `<span class="fs-10-5" style="color:var(--fg-subtle)">（不参与调度）</span>` : "";
    return `<tr>
      <td class="align-top">${rankHtml}</td>
      <td class="align-top">
        <div class="font-medium">${esc(a.account_name)}</div>
        <div class="fs-10-5 font-mono" style="color:var(--fg-subtle)">${esc(a.uid || "-")}</div>
      </td>
      <td class="align-top">${badge(a.status)}${disabled}</td>
      <td class="align-top text-right tnum font-medium">${fmtCredit(a.total_remaining)}</td>
      <td class="align-top text-right tnum" style="color:${soon > 0 ? 'var(--warn)' : 'var(--fg-subtle)'};font-weight:${soon > 0 ? 600 : 400}">
        ${soon > 0 ? fmtCredit(soon) : "—"}</td>
      <td class="align-top text-right tnum" style="color:var(--fg-muted)">${fmtCredit(a.evergreen_remaining)}</td>
      <td class="align-top">${expiryBadge(a.soonest_days_left, expired > 0 && a.soonest_expire_at === null, a.expiring_soon)}
        ${a.synced_at ? `<div class="text-[10px] mt-0.5" style="color:var(--fg-subtle)">${fmtTime(new Date(a.synced_at).toISOString().replace('T',' ').slice(0,19), false)} 采集</div>` : ""}</td>
      <td class="align-top" style="min-width:230px">${next || `<span class="text-[11px]" style="color:var(--fg-subtle)">没有仍有剩余的积分包</span>`}</td>
      <td class="align-top text-right whitespace-nowrap credit-ops">
        <!-- 操作提示统一走系统的 actionTooltip（data-tooltip / data-tooltip-description）：
             title 属性是浏览器原生气泡，延迟 1~2 秒才出现、样式不可控、鼠标一动就消失，
             而这张表里「上移/下移会改变真实选号顺序」必须说清楚，误点代价不小。
             排序按钮加浅色底：它们是这个表格里唯一会改变系统行为的操作，
             不能和「查看明细」「重新采集」这种只读操作长得一样。 -->
        <button type="button" class="console-btn quiet credit-sort-btn" onclick="moveCreditAccount(${a.account_id},-1)"
                aria-label="上移账号 ${esc(a.account_name)}"
                data-tooltip="上移 · 提高真实使用优先级"
                data-tooltip-description="${esc('把「' + a.account_name + '」与上一名对调。保存后立刻影响真实选号顺序，在途请求继续执行；只有手动排序模式下才会生效。')}"
                ${i === 0 ? 'disabled' : ''}><i class="fa-solid fa-arrow-up"></i></button>
        <button type="button" class="console-btn quiet credit-sort-btn" onclick="moveCreditAccount(${a.account_id},1)"
                aria-label="下移账号 ${esc(a.account_name)}"
                data-tooltip="下移 · 降低真实使用优先级"
                data-tooltip-description="${esc('把「' + a.account_name + '」与下一名对调。保存后立刻影响真实选号顺序，在途请求继续执行；只有手动排序模式下才会生效。')}"
                ${i === rows.length - 1 ? 'disabled' : ''}><i class="fa-solid fa-arrow-down"></i></button>
        <button type="button" class="console-btn quiet credit-op-btn" onclick="viewCreditDetails(${a.account_id},'${esc(a.account_name)}')"
                aria-label="查看 ${esc(a.account_name)} 的全部积分包"
                data-tooltip="积分明细 · 逐包到期日"
                data-tooltip-description="查看该账号全部积分包的余额、总额度与到期日（按到期升序，排最前的最先作废）。默认读库内快照，秒开；要最新数据请在弹窗里点「重新采集」。"
                style="color:var(--warn)"><i class="fa-solid fa-list-ul"></i></button>
        <button type="button" class="console-btn quiet credit-op-btn" onclick="refreshAcc(${a.account_id}).then(loadCreditStats)"
                aria-label="重新采集 ${esc(a.account_name)} 的积分与到期快照"
                data-tooltip="重新采集该账号"
                data-tooltip-description="只对这一个账号真实调用上游（余额 + 逐包到期快照，约 0.4~2 秒）。全部账号请用右上角「重新采集」。"
                style="color:var(--brand-ink)"><i class="fa-solid fa-rotate"></i></button>
      </td>
    </tr>`;
  }).join("");
}

let _creditOrderSaving = false;
async function saveCreditOrder(mode, ids, description) {
  if (_creditOrderSaving || !_creditStats) return;
  _creditOrderSaving = true;
  const expected = [...(_creditStats.selection_order || [])];
  try {
    if (!await uiConfirm({title:'确认调整真实账号优先级', danger:true,
      message:description + '这会改变实际被优先使用的账号，下一次选号即生效。停用、额度限制、冷却和账号独享绑定仍然有效；在途请求继续执行。是否确认？', okText:'确认调整'})) return;
    const response = await api('/api/credits/selection-order', {method:'POST',
      headers:{'Content-Type':'application/json'}, body:JSON.stringify({mode, ids, expected_ids:expected, confirm:true})});
    const result = await safeJson(response);
    if (!result.ok) { toast(result.data.detail || '保存排序失败', 'err'); await loadCreditStats(); return; }
    toast(mode === 'manual' ? '真实账号优先级已更新' : '已恢复自动按到期排序');
    await loadCreditStats();
  } catch (error) { toast('保存排序失败：' + error.message, 'err'); }
  finally { _creditOrderSaving = false; }
}
async function moveCreditAccount(accountId, direction) {
  const visible = _creditStats?.accounts || [];
  const index = visible.findIndex(a => a.account_id === accountId);
  const other = visible[index + direction];
  if (index < 0 || !other || ![-1, 1].includes(direction)) return;
  const ids = [...(_creditStats.selection_order || [])];
  const from = ids.indexOf(accountId), to = ids.indexOf(other.account_id);
  if (from < 0 || to < 0) return;
  [ids[from], ids[to]] = [ids[to], ids[from]];
  await saveCreditOrder('manual', ids, `将「${visible[index].account_name}」从第 ${index + 1} 位移至第 ${index + direction + 1} 位。`);
}
async function resetCreditOrder() {
  await saveCreditOrder('automatic', [], '恢复按积分到期紧迫度自动排序，清除手动优先级。');
}
