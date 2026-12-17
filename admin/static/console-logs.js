/* ==========================================================================
   用量日志（服务端分页 + 按账号查询）
   --------------------------------------------------------------------------
   本次的三处改进（都对应原来真实的「慢 / 查不到」问题）：

   1. **按账号下拉**：只列「窗口内真的产生过请求」的账号，并带上请求数与
      最近使用时间。原来是一个自由文本框 + datalist，用户选中一个从没被
      用过的号会筛出空结果，以为功能坏了。
   2. **名称模糊匹配不再丢记录**：后端已改成返回完整 id 集合
      （原来 `.scalar()` 只取第一条），前端这次也把筛选值从「名称文本」
      换成「账号 id」，避免重名再一次造成歧义。
   3. **快速翻页**：日志量大时 `COUNT(*)` 本身就是一次完整索引扫描。
      关掉总数统计后，走 keyset 游标（`before_id`）翻页 ——
      `WHERE id < N ORDER BY id DESC LIMIT n` 只走主键索引，
      不再有 `OFFSET 100000` 那种「先扫掉十万行再丢弃」的开销。
   ========================================================================== */
let _logPage = 1, _logPageSize = 20;
let _logOpts = { accounts: [] };
let _logBeforeId = null;      // keyset 游标
let _logSelReady = false;
let _logLoadSeq = 0, _logActivityBusy = false;
let _logUsageRevision = null, _logUsageDirty = false, _logUsageBusy = false, _logUsageAt = 0;
let _logActivityEpoch = 0;
let _logSummaryDirty = true, _logSummaryAt = 0, _logSummaryBusy = false, _logSummarySeq = 0;
const _logFolded = {activity:false, summary:false};
function applyLogCard(name) {
  const activity = name === 'activity';
  const body = $(activity ? '#requestActivityContent' : '#logSummary');
  const button = $(activity ? '#requestActivityToggle' : '#logSummaryToggle');
  if (body) body.hidden = _logFolded[name];
  if (button) {
    button.setAttribute('aria-expanded', String(!_logFolded[name]));
    button.querySelector('[data-fold-label]').textContent = _logFolded[name] ? '展开 ▾' : '收起 ▴';
  }
  // 折叠 = 不看 = 立刻断开推送连接。连接不断，服务端每帧仍要采样，
  // 折叠后这些开销全是白烧的。
  if (activity) syncLogActivityStream();
}
function toggleLogCard(name) {
  if (!(name in _logFolded)) return;
  _logFolded[name] = !_logFolded[name];
  try { localStorage.setItem('wb_log_fold_'+name, String(_logFolded[name])); } catch(e) {}
  applyLogCard(name);
  if (!_logFolded[name]) {
    if (name === 'activity') startLogActivity();
    else loadLogSummary();
  }
}
function logFilterSignature() {
  return JSON.stringify(['logModel','logKey','logIp','logStart','logEnd','logResult'].map(id=>$('#'+id)?.value || '').concat([uiSelectValue('logDaysSel'),uiSelectValue('logAccountSel')]));
}

function stopLogActivity() {
  ++_logActivityEpoch;
  stopLogActivityStream();
}
function requestPhaseLabel(phase) {
  if (/gateway_wait_concurrent/.test(phase)) return '等待此 Key 的并发空位';
  if (/gateway_wait_requests_per_minute/.test(phase)) return '等待此 Key 的频率额度';
  if (/send_request_body/.test(phase)) return '上传到上游';
  if (/receive_response_headers/.test(phase)) return '等待上游首响应';
  if (/receive_response_body/.test(phase)) return '接收上游响应';
  if (/read_request_body|client_upload/.test(phase)) return '接收客户端请求';
  if (/select_account/.test(phase)) return '选择账号';
  if (/account_session|headers_for_attempt/.test(phase)) return '准备账号';
  if (/backoff/.test(phase)) return '等待重试';
  if (/admission/.test(phase)) return '检查请求准入';
  if (/record_usage/.test(phase)) return '记录用量';
  return '处理中';
}
function requestActivityRow(r, active) {
  const reason = r.reason || '';
  const label = active ? requestPhaseLabel(r.phase || '') :
    reason === 'concurrent_requests' ? '并发已满' :
    reason === 'requests_per_minute' ? '频率超限' :
    r.outcome === 'disconnected' ? '客户端提前结束' :
    r.outcome === 'completed' ? '已结束' : r.outcome === 'http_error' ? '请求失败' : '请求中断';
  const color = active || r.outcome === 'disconnected' ? 'var(--warn)' : r.outcome === 'completed' ? 'var(--ok)' : 'var(--danger)';
  // 在途请求的「已耗时」由浏览器本地走表：若让服务端每秒为它推一帧，
  // 一条长连接就退化成 1 秒轮询，正好是这次要消灭的开销。
  const elapsed = active
    ? `<span data-start="${esc(r.started_at || '')}">${(Number(r.elapsed_ms || 0)/1000).toFixed(1)}s</span>`
    : `${(Number(r.elapsed_ms || 0)/1000).toFixed(1)}s`;
  return `<tr><td class="text-xs whitespace-nowrap">${fmtTime(r.started_at)}</td>
    <td class="text-xs">${esc(r.key_name || '—')}</td><td class="font-mono text-xs">${esc(r.model || '尚未读取模型')}</td>
    <td class="text-xs whitespace-nowrap" style="color:${color}" title="${esc(r.outcome === 'disconnected' ? '客户端在完整响应结束前关闭连接；HTTP 200 仅表示响应头已发送，并非上游报错。' : reason)}">${esc(label)}${!active && r.status ? ' · HTTP '+Number(r.status) : ''}</td>
    <td class="text-xs whitespace-nowrap">${elapsed}</td>
    <td class="text-xs">${Number(r.upstream_attempts || 0)} 次</td><td class="text-xs font-mono" title="${esc(r.path || '')}">${esc((r.request_id || '').slice(0,12))}</td></tr>`;
}

// 在途行的耗时本地刷新（1 秒一次，纯文本改动，不重建表格）。
let _activityElapsedTimer = null;
function tickRequestActivityElapsed() {
  const box = $('#requestActivity');
  if (!box || document.hidden) return;
  const now = Date.now();
  box.querySelectorAll('span[data-start]').forEach(span => {
    const started = Date.parse(span.dataset.start);
    if (!isFinite(started)) return;
    span.textContent = ((now - started) / 1000).toFixed(1) + 's';
  });
}
function ensureActivityElapsedTicker() {
  if (_activityElapsedTimer) return;
  _activityElapsedTimer = setInterval(tickRequestActivityElapsed, 1000);
}

/* ==========================================================================
   「请求动态」的推送通道（SSE），替代原来的「每 3 秒轮询」
   --------------------------------------------------------------------------
   轮询的代价不只是「一次 HTTP」：一个开着的日志面板每小时 1200 次请求，
   每次都带完整请求头、走鉴权、进线程池、做一次 SQL 采样、再序列化 JSON，
   而绝大多数时候什么都没变。它不会堵死 /v1/chat（那边是独立 async 流式
   端点），但会持续占用线程池与数据库连接的份额。

   现在：一条长连接，没变化只发一行心跳，有变化才推一帧；折叠卡片/切走面板/
   标签页隐藏 → 直接 abort，服务端同步停止采样。

   为什么不是 WebSocket：数据是单向事件流，SSE 足够；WebSocket 还要求
   uvicorn 装 ws 库、反向代理显式转发 Upgrade/Connection，漏一条就是
   「连不上」。SSE 就是普通 HTTP GET，还能继续用请求头鉴权。
   ========================================================================== */
let _logActivityStream = null;      // 当前 EventSource
let _logActivityStreamKey = null;   // 当前连接所带的 Key 筛选（变了要重连）
let _logActivityOpening = null;     // 正在换票据/建连的 Key（防重入建双连接）
let _logActivityPollTimer = null;   // 兜底轮询（推送不可用时）
let _logActivityRetryAt = 0;

function logActivityWanted() {
  return !_logFolded.activity
    && document.documentElement.dataset.activeTab === 'logs'
    && !document.hidden
    && !!TOKEN;
}

function stopLogActivityStream() {
  if (_logActivityStream) { try { _logActivityStream.close(); } catch (e) {} }
  _logActivityStream = null;
  _logActivityStreamKey = null;
  _logActivityOpening = null;
  if (_logActivityPollTimer) { clearTimeout(_logActivityPollTimer); _logActivityPollTimer = null; }
  if (_activityElapsedTimer) { clearInterval(_activityElapsedTimer); _activityElapsedTimer = null; }
}

/** 按当前状态决定：该连、该断、还是该换（Key 筛选变了）。 */
function syncLogActivityStream() {
  const key = ($('#logKey') ? $('#logKey').value : '').trim();
  if (!logActivityWanted()) { stopLogActivityStream(); return; }
  if (_logActivityStream && _logActivityStreamKey === key) return;
  // 换票据是异步的：期间若又触发 sync（activateTab + applyLogCard 连续调用），
  // 必须认准同一个在建连接，否则会同时建两条流。
  if (_logActivityOpening === key) return;
  stopLogActivityStream();
  // 推送刚失败过（代理不转发 SSE / 连接数满）→ 先用低频轮询顶上，
  // 过一会儿再试推送。不无限重连：连续失败会把浏览器和服务端一起拖住。
  if (Date.now() < _logActivityRetryAt) { scheduleLogActivityPoll(); return; }
  openLogActivityStream(key);
}

function openLogActivityStream(key) {
  if (!window.EventSource) { scheduleLogActivityPoll(); return; }
  _logActivityOpening = key;
  const epoch = _logActivityEpoch;
  // EventSource 不能自定义请求头，而管理员 JWT 绝不能进 URL（会进访问日志）。
  // 所以先用普通请求（带 X-Admin-Token）换一张 2 分钟、只读的一次性票据。
  api('/api/logs/requests/ticket').then(r => safeJson(r)).then(({ok, data}) => {
    if (_logActivityOpening !== key) return;    // 期间被取消或换了筛选
    _logActivityOpening = null;
    if (epoch !== _logActivityEpoch || !logActivityWanted()) return;
    if (!ok || !data.ticket) throw new Error(data.detail || '票据获取失败');
    const qs = new URLSearchParams({limit: '40', ticket: data.ticket});
    if (key) qs.set('key', key);
    const source = new EventSource('/api/logs/requests/stream?' + qs.toString());
    _logActivityStream = source;
    _logActivityStreamKey = key;
    source.addEventListener('activity', ev => {
      if (epoch !== _logActivityEpoch || !logActivityWanted()) return;
      let payload;
      try { payload = JSON.parse(ev.data); } catch (e) { return; }
      renderRequestActivity(payload);
    });
    // 服务端到点收尾前会先发这一帧：票据已过期，必须换新的再连。
    source.addEventListener('reauth', () => {
      if (epoch !== _logActivityEpoch) return;
      _logActivityRetryAt = 0;
      stopLogActivityStream();
      if (logActivityWanted()) syncLogActivityStream();
    });
    source.onerror = () => {
      if (epoch !== _logActivityEpoch) return;
      // 浏览器在 CONNECTING 时会自己重连（服务端 30 分钟收尾即为此）；
      // 只有彻底 closed 才退到低频轮询，且 60 秒后再试推送。
      if (source.readyState === 2) {
        _logActivityRetryAt = Date.now() + 60000;
        stopLogActivityStream();
        if (logActivityWanted()) {
          const hint = $('#requestActivityHint');
          if (hint) hint.textContent = '实时推送不可用，已切换为低频刷新';
          scheduleLogActivityPoll();
        }
      }
    };
  }).catch(() => {
    _logActivityOpening = null;
    if (epoch !== _logActivityEpoch) return;
    _logActivityRetryAt = Date.now() + 60000;
    scheduleLogActivityPoll();
  });
}

/** 兜底：推送通道不可用时的低频轮询（15 秒，比原来的 3 秒省 80%）。 */
function scheduleLogActivityPoll() {
  if (_logActivityPollTimer) clearTimeout(_logActivityPollTimer);
  if (!logActivityWanted()) return;
  _logActivityPollTimer = setTimeout(async () => {
    _logActivityPollTimer = null;
    if (!logActivityWanted()) return;
    await loadRequestActivity();
    if (Date.now() >= _logActivityRetryAt) syncLogActivityStream();
    else scheduleLogActivityPoll();
  }, 15000);
}

/** 进入日志面板：建立推送（或兜底轮询）并拉一次当前数据。 */
function startLogActivity() {
  if (!logActivityWanted()) return;
  syncLogActivityStream();
  loadRequestActivity();
}

// 标签页切后台/回来都按「还看不看」重新决定连接：后台没人看却仍每帧采样
// 是纯浪费，且浏览器可能已把那条连接节流到半死 —— 重建更干净。
document.addEventListener('visibilitychange', syncLogActivityStream);

/** 渲染一帧请求动态（推送与兜底轮询共用，保证两处口径一致）。 */
function renderRequestActivity(data) {
  const box = $('#requestActivity'), hint = $('#requestActivityHint');
  if (!box || _logFolded.activity) return;
  const active = data.active || [], recent = data.recent || [];
  if (hint) {
    hint.textContent = `正在处理 ${data.active_count || 0} 路 · 最近 ${recent.length} 条结果`
      + (data.degraded ? ' · 数据源暂时不可用' : '') + ` · ${new Date().toLocaleTimeString()}`;
  }
  const html = active.length || recent.length
    ? `<table class="tbl" style="min-width:820px"><thead><tr><th>开始时间</th><th>Key</th><th>模型</th><th>状态 / 当前阶段</th><th>已耗时</th><th>上游尝试</th><th>请求编号</th></tr></thead><tbody>${active.map(x=>requestActivityRow(x,true)).join('')}${recent.map(x=>requestActivityRow(x,false)).join('')}</tbody></table>`
    : '<div class="empty">当前没有在途请求或近期请求结果。结束记录从此功能启用后开始保存。</div>';
  // 只在内容真的变了才写 DOM：每帧重建整张表会让滚动条一直跳。
  if (box.dataset.sig !== html) {
    box.innerHTML = html;
    box.dataset.sig = html;
  }
  ensureActivityElapsedTicker();
  if (_logUsageRevision !== null && data.usage_revision !== _logUsageRevision) {
    _logUsageDirty = true;
    _logSummaryDirty = true;
  }
  if (data.usage_revision != null) _logUsageRevision = data.usage_revision;
  if ((_logUsageDirty || Date.now()-_logUsageAt >= 15000) && _logPage === 1 && !_logUsageBusy && _logSelReady) {
    _logUsageBusy = true;
    Promise.resolve(loadLogs(1, true)).finally(() => { _logUsageBusy = false; });
  }
  if (_logSummaryDirty && !_logFolded.summary && Date.now()-_logSummaryAt >= 30000) loadLogSummary(true);
}

async function loadRequestActivity() {
  if (_logActivityBusy || document.hidden || document.documentElement.dataset.activeTab !== 'logs') return;
  _logActivityBusy = true;
  const epoch = _logActivityEpoch;
  const hint = $('#requestActivityHint');
  const key = ($('#logKey')?.value || '').trim();
  try {
    const r = await api('/api/logs/requests?' + new URLSearchParams({key, limit:'40', include_history:'true'}));
    const {ok, data} = await safeJson(r);
    if (!ok) throw new Error('请求动态读取失败');
    if (epoch !== _logActivityEpoch || document.hidden || document.documentElement.dataset.activeTab !== 'logs' || key !== ($('#logKey')?.value || '').trim()) return;
    renderRequestActivity(data);
  } catch(e) {
    if (hint && epoch === _logActivityEpoch) hint.textContent = '实时更新暂时失败，稍后自动重试';
  } finally { _logActivityBusy = false; }
}

/** 只渲染一次：账号与时间范围两个下拉。 */
function initLogSelects() {
  if (_logSelReady) return;
  fillLogFilterOptions();
  const daysBox = $("#logDaysSel");
  if (daysBox) daysBox.outerHTML = uiSelectHTML("logDaysSel", {
    value: "1",
    options: [
      { value: "1", label: "近 1 天" }, { value: "3", label: "近 3 天" },
      { value: "7", label: "近 7 天" }, { value: "30", label: "近 30 天" },
      { value: "0", label: "不限时间" },
    ],
    onChange: () => { loadLogAccounts(); loadLogSummary(); loadLogs(1); },
  });
  _logSelReady = true;
}

/** 按账号下拉：选项来自 /api/logs/accounts（窗口内有记录的账号）。 */
async function loadLogAccounts() {
  const days = parseInt(uiSelectValue("logDaysSel") || "1", 10) || 1;
  let items = [];
  try {
    const r = await api(`/api/logs/accounts?days=${days}`);
    const { ok, data } = await safeJson(r);
    if (ok) items = data.items || [];
  } catch (e) { /* 选项拉取失败不阻塞列表 */ }
  _logOpts.accounts = items;

  const cur = uiSelectValue("logAccountSel") || "";
  const vals = items.map(x => String(x.id));
  const keep = (cur && vals.includes(cur)) ? cur : "";
  const box = $("#logAccountSel");
  if (box) {
    box.outerHTML = uiSelectHTML("logAccountSel", {
      value: keep,
      options: [{ value: "", label: `全部账号（${items.length} 个有记录）` }].concat(
        items.map(x => ({
          value: String(x.id),
          // 选项里直接带上「请求数 · 积分」，让用户**选之前**就知道值不值得点
          label: `${x.name} · ${x.requests} 次 · ${fmtCredit(x.credits)} 积分`,
        }))),
      onChange: () => loadLogs(1),
    });
  }
}

/** 当前筛选 → query string，并生成一句人话提示。 */
function _logQuery() {
  const days = parseInt(uiSelectValue("logDaysSel") || "1", 10) || 0;
  const accountId = uiSelectValue("logAccountSel") || "";
  const model = ($("#logModel") ? $("#logModel").value : "").trim();
  const key = ($("#logKey") ? $("#logKey").value : "").trim();
  const ip = ($("#logIp") ? $("#logIp").value : "").trim();
  const start = ($("#logStart") ? $("#logStart").value : "").trim();
  const end = ($("#logEnd") ? $("#logEnd").value : "").trim();
  const fast = $("#logFastMode") ? $("#logFastMode").checked : false;

  const p = new URLSearchParams({ page: _logPage, page_size: _logPageSize });
  if ($("#logResult")?.value) p.set("result", $("#logResult").value);
  if (accountId) p.set("account_id", accountId);
  if (model) p.set("model", model);
  if (key) p.set("key", key);
  if (ip) p.set("client_ip", ip);
  // 时间范围：显式日期优先，否则用「近 N 天」自动算起点（0 = 不限）
  if (start) p.set("start", start + " 00:00:00");
  else if (days > 0) {
    const d0 = new Date(Date.now() - days * 86400000);
    p.set("start", d0.toISOString().slice(0, 19).replace("T", " "));
  }
  if (end) p.set("end", end + " 23:59:59");
  if (fast) {
    p.set("with_total", "false");
    if (_logBeforeId) p.set("before_id", _logBeforeId);
  }

  const acc = (_logOpts.accounts || []).find(x => String(x.id) === accountId);
  const conds = [];
  if (acc) conds.push(`账号=${acc.name}`);
  if (model) conds.push(`模型=${model}`);
  if (key) conds.push(`Key=${key}`);
  if (ip) conds.push(`IP=${ip}`);
  if (start || end) conds.push(`日期=${start || "…"}~${end || "…"}`);
  else if (days > 0) conds.push(`近 ${days} 天`);
  if (fast) conds.push("快速翻页");
  return { qs: p.toString(), conds };
}

async function loadLogs(page, silent = false) {
  const loadSeq = ++_logLoadSeq;
  initLogSelects();
  if (!_logSelReady) return;
  if (!_logOpts.accounts.length) await loadLogAccounts();
  if (loadSeq !== _logLoadSeq) return;
  _logPage = page || 1;
  if (_logPage === 1) _logBeforeId = null;   // 回到第一页即重置游标

  const { qs, conds } = _logQuery();
  const filterSignature = logFilterSignature();
  const revision = _logUsageRevision;
  const params = new URLSearchParams(qs);
  if (silent) params.set('with_total', 'false');
  const hint = $("#logFilterHint");
  if (hint) {
    if (conds.length) {
      hint.classList.remove("hidden");
      hint.innerHTML = `<i class="fa-solid fa-filter mr-1"></i>已筛选：${esc(conds.join("，"))}`;
    } else hint.classList.add("hidden");
  }

  const body = $("#logBody");
  if (body && !silent) body.innerHTML = `<tr><td colspan="9" class="px-4 py-8 text-center" style="color:var(--fg-subtle)">加载中...</td></tr>`;
  let d;
  try {
    const r = await api("/api/logs?" + params);
    const { ok, data } = await safeJson(r);
    if (loadSeq !== _logLoadSeq || filterSignature !== logFilterSignature()) return;
    if (!ok) {
      if (body && !silent) body.innerHTML = `<tr><td colspan="9" class="px-4 py-8 text-center text-red-500">加载失败：${esc(data.detail || "")}</td></tr>`;
      return;
    }
    d = data;
  } catch (e) {
    if (loadSeq !== _logLoadSeq) return;
    if (body && !silent) body.innerHTML = `<tr><td colspan="9" class="px-4 py-8 text-center text-red-500">加载异常：${esc(String(e && e.message || e))}</td></tr>`;
    return;
  }
  fillLogFilterOptions();
  const stats = d.stats;
  if (revision === _logUsageRevision) _logUsageDirty = false;
  _logUsageAt = Date.now();
  $('#logStats').textContent = stats ? `当前筛选 · 共 ${stats.total} 次 · 成功 ${stats.success} 次 · 错误 ${stats.error} 次` : silent ? '用量记录已实时更新 · 总数统计请点击查询' : '快速翻页未统计总数';
  if (_logPage === 1 && !silent) loadLogSummary();

  const fast = $("#logFastMode") ? $("#logFastMode").checked : false;
  const total = d.total;              // null = 本次未统计
  const totalPages = total != null
    ? Math.max(1, Math.ceil(total / _logPageSize))
    : (d.has_more ? _logPage + 1 : _logPage);
  // 游标推进：本页最后一条的 id 就是下一页的起点
  if (fast && d.next_before_id) _logBeforeId = d.next_before_id;

  $("#logBody").innerHTML = (d.items||[]).map(logRow).join("") ||
    `<tr><td colspan="9"><div class="empty">${
      conds.length ? "当前筛选条件下没有记录，试试放宽时间范围或清除筛选" : "还没有请求记录（代理产生调用后这里会出现）"
    }</div></td></tr>`;

  $("#logPager").innerHTML = total != null
    ? pagerHtml(total, _logPage, totalPages, "loadLogs")
    : `<span>${fast ? "快速翻页模式（未统计总数）· " : ""}第 ${_logPage} 页${
        d.has_more ? "" : " · 已到末尾"}</span>
       <span class="flex gap-1">
         <button class="pg-btn px-2 py-1 rounded border text-xs ${_logPage<=1?'opacity-40 pointer-events-none':''} hover:bg-slate-50" onclick="loadLogs(${_logPage-1})"><i class="fa-solid fa-chevron-left"></i></button>
         <button class="pg-btn px-2 py-1 rounded border text-xs ${d.has_more?'':'opacity-40 pointer-events-none'} hover:bg-slate-50" onclick="loadLogs(${_logPage+1})"><i class="fa-solid fa-chevron-right"></i></button>
       </span>`;
}

/** 单条日志行（抽出来便于与汇总区共用配色）。 */
function logRow(l) {
  const tokenHtml = (l.prompt_tokens!=null || l.completion_tokens!=null)
    ? `<div class="leading-tight text-[11px] tnum">
         <div><i class="fa-solid fa-arrow-down text-emerald-500 text-[10px]"></i> ${fmtK(l.prompt_tokens||0)}
              <i class="fa-solid fa-arrow-up text-amber-500 text-[10px] ml-1"></i> ${fmtK(l.completion_tokens||0)}</div>
         <div style="color:var(--fg-subtle)"><i class="fa-solid fa-memory text-[9px] mr-0.5"></i> ${fmtK(l.cached_tokens||0)}</div>
       </div>`
    : `<span class="text-xs" style="color:var(--fg-subtle)">—</span>`;
  const credHtml = l.credits>0
    ? `<span class="text-emerald-600 font-semibold tnum">${Number(l.credits).toFixed(4)}</span>`
    : `<span style="color:var(--fg-subtle)">—</span>`;
  const ttfbColor = ms => ms==null ? 'var(--fg-subtle)' : ms<=3000 ? 'var(--ok)' : ms<=8000 ? '#d97706' : ms<=20000 ? 'var(--warn)' : 'var(--danger)';
  const totalColor = ms => ms==null ? 'var(--fg-subtle)' : ms<=15000 ? 'var(--ok)' : ms<=30000 ? '#d97706' : ms<=60000 ? 'var(--warn)' : 'var(--danger)';
  const latencyBar = ms => ms==null ? 0 : Math.min(100, Math.max(4, Math.log10(ms/100+1)*22)).toFixed(1);
  const latS = l.latency_ms!=null ? (l.latency_ms/1000).toFixed(2)+'s' : '—';
  const ttfbS = l.ttfb_ms!=null ? (l.ttfb_ms/1000).toFixed(2)+'s' : '—';
  const latencyHtml = l.ttfb_ms!=null || l.latency_ms!=null
    ? `<div class="leading-tight text-[11px] tnum">
         <div class="flex items-center gap-1"><span style="color:var(--fg-subtle)" title="从收到请求到首次转发正文、思考或工具增量；最终答案可能更晚出现">首响应</span><span class="font-medium" style="color:${ttfbColor(l.ttfb_ms)}">${ttfbS}</span></div>
         <div class="flex items-center gap-1 mt-0.5"><span class="w-7" style="color:var(--fg-subtle)">总</span>
           <div class="pkg-track" style="width:48px;margin:0"><i style="width:${latencyBar(l.latency_ms)}%;background:${totalColor(l.latency_ms)}"></i></div>
           <span class="font-medium" style="color:${totalColor(l.latency_ms)}">${latS}</span></div>
       </div>`
    : `<span class="text-xs" style="color:var(--fg-subtle)">—</span>`;
  const ok = !l.error_kind || l.error_kind === 'success';
  const statusHtml = ok
    ? `<span class="inline-flex items-center justify-center w-6 h-6 rounded-full bg-emerald-100 text-emerald-600 text-xs" title="成功"><i class="fa-solid fa-check"></i></span>`
    : `<span class="text-[10px] px-1.5 py-0.5 rounded bg-amber-100 text-amber-700" title="${esc(l.error_kind||'')}">${esc((l.error_kind||'失败').slice(0,6))}</span>`;
  return `<tr title="IP: ${esc(l.client_ip||'—')} | Seq: ${l.seq||'—'}">
    <td class="text-xs whitespace-nowrap tnum" style="color:var(--fg-subtle)">${fmtTime(l.created_at)}</td>
    <td class="text-xs font-mono" title="${esc(l.key_name)}">${esc((l.key_name||'').slice(0,10))}</td>
    <td class="text-xs" title="${esc(l.account_name)}">${esc((l.account_name||'').slice(0,14))}</td>
    <td class="font-mono text-[11px] whitespace-nowrap" title="${esc(l.model)}">${esc((l.model||'').slice(0,24))}<small class="block mt-1" style="color:var(--fg-muted)" title="客户端请求的思考强度；空值表示请求未指定或历史日志未记录">思考：${esc(l.reasoning_effort || '默认 / 未记录')}</small></td>
    <td>${tokenHtml}</td>
    <td class="text-xs text-right">${credHtml}</td>
    <td>${latencyHtml}</td>
    <td class="text-xs" style="color:var(--fg-muted)" title="透传给上游的 X-Agent-Purpose">${esc((l.use_case||'—').slice(0,14))}</td>
    <td><button type="button" class="console-btn quiet" onclick="openUsageDetail(${Number(l.id)})" title="查看调用详情">${statusHtml} 详情</button></td>
  </tr>`;
}

function renderMobileRuntime(d) {
  if (!d || (!d.android_runtime && !d.event_loop_stalls?.length && !(d.event_loop_lag_ms >= 1000))) return '';
  const a = d.android_runtime;
  return `<div class="limit-note"><p><b>手机服务运行状态</b></p>
    <p>事件循环最大延迟：${((d.event_loop_lag_ms || 0)/1000).toFixed(3)} 秒${d.event_loop_lag_ms >= 1000 ? '（本地处理曾停顿，不能仅凭此判定为上游超时）' : ''}</p>
    ${a ? `<p>${esc(a.manufacturer || '')} ${esc(a.device_model || '')} · Android SDK ${Number(a.android_sdk) || '—'} · 服务代次 ${Number(a.service_revision) || '—'}</p>
    <p>电池优化：${a.battery_unrestricted ? '已允许不受限制' : '未豁免'} · 后台限制：${a.background_restricted ? '已限制' : '系统未报告限制'} · 屏幕：${a.interactive ? '亮屏' : '息屏'}</p>
    <p>省电模式：${a.power_save ? '开启' : '关闭'} · 系统休眠：${a.device_idle ? '是' : '否'} · CPU 保活：${a.wake_lock ? '持有' : '未持有'}</p>
    <p>网络：${a.wifi ? 'Wi-Fi' : a.cellular ? '移动网络' : a.network_available ? '其他网络' : '未连接'} · 系统联网校验：${a.network_validated ? '通过' : '未通过'}</p>` : ''}
    ${(d.event_loop_stalls || []).map(s => `<details><summary>停顿采样：${(Number(s.paused_ms)/1000).toFixed(3)} 秒 · 期间进程 CPU ${(Number(s.process_cpu_ms)/1000).toFixed(3)} 秒</summary><pre class="whitespace-pre-wrap break-all">${esc((s.stack || []).join('\n'))}</pre></details>`).join('')}</div>`;
}

async function openUsageDetail(id) {
  try {
    const response = await api('/api/logs/' + Number(id));
    const {ok, data} = await safeJson(response);
    if (!ok) { toast(data.detail || '读取详情失败', 'err'); return; }
    const d = data.diagnostic;
    const json = d ? JSON.stringify(d, null, 2) : '这条历史记录没有保存请求详情，无法恢复当时的上游响应。';
    openModal(`<h3 class="font-semibold text-lg mb-3">调用详情 · ${esc(data.model)}</h3>
      <p>账号：${esc(data.account_name)} · 网关分类：${esc(data.error_kind || '未记录')}</p>
      ${d?.gateway_error ? `<div class="limit-note"><p>网关本地拒绝（未请求上游）：</p><pre class="whitespace-pre-wrap break-all">${esc(d.gateway_error)}</pre></div>` : ""}
      ${d?.diagnostic_truncated ? '<p class="limit-note">诊断内容过长，部分消息已截断。</p>' : ''}
      ${renderMobileRuntime(d)}
      ${d ? `<p>请求编号：${esc(d.id || '—')} · 网关 HTTP：${Number(d.status) || '记账时尚未发送响应头'}</p><p>网关处理结果：${Number(d.gateway_result_status) || '—'}${d.status === 200 && d.error_kind && d.error_kind !== 'success' ? '（响应头已发送 200，随后处理失败）' : ''}</p>
      ${(d.account_policy_events || []).map(e => `<div class="limit-note"><p>账号 #${Number(e.account_id)} · ${esc(e.model || '')} · 网关分类：${esc(e.kind)}</p><p>上游 HTTP：${Number(e.http_status) || '未收到 HTTP 响应'} · 上游 code：${esc(e.upstream_code ?? '未提供')}</p><p>上游 msg：${esc(e.upstream_message ?? '未提供')}</p>${e.message_truncated || e.raw_truncated ? '<p>消息过长，以下内容已截断。</p>' : ''}${e.upstream_raw != null ? `<p>上游响应原文（凭据脱敏）：</p><pre class="whitespace-pre-wrap break-all">${esc(e.upstream_raw)}</pre>` : ''}</div>`).join('')}
      ${(d.network_errors || []).map(e => `<div class="limit-note"><p>本地网络异常 · 账号 #${Number(e.account_id) || '—'} · ${esc(e.phase || '')}</p><pre class="whitespace-pre-wrap break-all">${esc(e.message)}</pre><p>${e.http_status ? '已收到上游 HTTP ' + Number(e.http_status) + '，随后传输中断。' : '未收到响应，没有可展示的上游 HTTP / code / msg。'}</p></div>`).join('')}
      ${d.connection_recoveries ? `<p>已尝试新连接恢复：${Number(d.connection_recoveries)} 次</p>` : ''}` : ''}
      <details class="mt-3"><summary>完整诊断 JSON</summary><pre class="whitespace-pre-wrap break-all text-xs">${esc(json)}</pre></details>
      <textarea id="usageDiagnosticText" hidden></textarea><div class="flex gap-2 mt-3"><button class="console-btn quiet" onclick="copyText('#usageDiagnosticText')">复制详情</button><button class="console-btn quiet" onclick="closeModal()">关闭</button></div>`, 'max-w-3xl');
    document.getElementById('usageDiagnosticText').value = JSON.stringify(data, null, 2);
  } catch (error) { toast('读取详情失败', 'err'); }
}

/** 按账号汇总表：回答「这个号用了多少」，不用翻几十页去数。 */
async function loadLogSummary(silent = false) {
  const box = $("#logSummary");
  const hint = $("#logSummaryHint");
  _logSummaryDirty = true;
  if (!box || _logFolded.summary || (silent && _logSummaryBusy)) return;
  const seq = ++_logSummarySeq;
  const filterSignature = logFilterSignature();
  _logSummaryBusy = true;
  _logSummaryAt = Date.now();
  const days = parseInt(uiSelectValue("logDaysSel") || "1", 10) || 1;
  const accountId = uiSelectValue("logAccountSel") || "";
  if (!silent) box.innerHTML = `<div class="fs-12 py-3" style="color:var(--fg-subtle)">加载中...</div>`;
  try {
    const filters = new URLSearchParams(_logQuery().qs);
    ['page','page_size','before_id','with_total'].forEach(k => filters.delete(k));
    filters.set('days', '0');
    const r = await api('/api/logs/summary?' + filters);
    const { ok, data } = await safeJson(r);
    if (seq !== _logSummarySeq || filterSignature !== logFilterSignature() || _logFolded.summary) return;
    if (!ok) { box.innerHTML = `<div class="empty">加载失败：${esc(data.detail || "")}</div>`; return; }
    const items = data.items || [];
    _logSummaryDirty = false;
    if (hint) hint.textContent = `当前筛选 · ${data.account_count} 个账号 · 成功 ${data.ok_requests} / 错误 ${data.failed_requests} · ${fmtCredit(data.total_credits)} 积分${data.unattributed_requests ? ` · ${data.unattributed_requests} 次未记录账号 / 未选号` : ""}`;
    if (!items.length) { box.innerHTML = `<div class="empty">该时间范围内没有账号产生请求。</div>`; return; }
    const maxC = Math.max(1, ...items.map(x => x.credits));
    box.innerHTML = `<table class="tbl" style="min-width:820px">
      <thead><tr>
        <th>账号</th><th class="text-right">请求数</th><th class="text-right">失败</th>
        <th class="text-right">积分</th><th class="text-right">Token</th>
        <th class="text-right">平均耗时</th><th>最近使用</th><th style="width:120px">积分占比</th>
      </tr></thead><tbody>${items.map(x => `
        <tr>
          <td class="font-medium">${esc(x.account_name)}</td>
          <td class="text-right tnum">${fmtNum(x.requests)}</td>
          <td class="text-right tnum" style="color:${x.failed_requests > 0 ? 'var(--danger)' : 'var(--fg-subtle)'}">${x.failed_requests}</td>
          <td class="text-right tnum font-medium" style="color:var(--warn)">${fmtCredit(x.credits)}</td>
          <td class="text-right tnum" style="color:var(--fg-muted)">${fmtK(x.total_tokens)}</td>
          <td class="text-right tnum" style="color:var(--fg-muted)">${x.avg_latency_ms ? (x.avg_latency_ms/1000).toFixed(2)+'s' : '—'}</td>
          <td class="text-xs" style="color:var(--fg-subtle)">${fmtTime(x.last_used_at, false)}</td>
          <td><div class="pkg-track" style="margin:0"><i style="width:${Math.max(2, x.credits/maxC*100)}%"></i></div></td>
        </tr>`).join("")}</tbody></table>`;
  } catch (e) {
    if (!silent && seq === _logSummarySeq) box.innerHTML = `<div class="empty">加载异常：${esc(String(e && e.message || e))}</div>`;
  } finally { if (seq === _logSummarySeq) _logSummaryBusy = false; }
}

function resetLogFilters() {
  WBFilterCombobox.close();
  uiSelectSet("logAccountSel", "");
  uiSelectSet("logDaysSel", "1");
  ["logModel", "logKey", "logIp", "logStart", "logEnd", "logResult"].forEach(id => {
    const el = document.getElementById(id); if (el) { el.value = ""; el.dispatchEvent(new Event('change', {bubbles:true})); }
  });
  const f = $("#logFastMode"); if (f) f.checked = false;
  _logBeforeId = null;
  loadLogAccounts().then(() => { loadLogSummary(); loadLogs(1); });
}

/** 进入日志面板时恢复折叠状态，后台只做轻量增量检查。 */
function openLogsPanel() {
  stopLogActivity();
  _logUsageRevision = null;
  _logUsageDirty = false;
  for (const name of Object.keys(_logFolded)) {
    try { _logFolded[name] = localStorage.getItem('wb_log_fold_'+name) === 'true'; } catch(e) {}
    applyLogCard(name);
  }
  // 折叠状态是持久化的，所以这里不能再无条件拉一次：
  // applyLogCard('activity') 已按折叠状态决定连不连推送。
  startLogActivity();
  _logBeforeId = null;
  loadLogAccounts().then(() => loadLogs(1));
}

function fillLogFilterOptions(){
  WBFilterCombobox.attach('logModel', _modelData.map(m => m.model_id));
  WBFilterCombobox.attach('logKey', _keyData.map(k => k.name));
}

async function exportLogs(diagnostics = false){
  const days = parseInt(uiSelectValue("logDaysSel") || "1", 10) || 0;
  const accountId = uiSelectValue("logAccountSel") || "";
  const model = ($("#logModel") ? $("#logModel").value : "").trim();
  const key = ($("#logKey") ? $("#logKey").value : "").trim();
  const ip = ($("#logIp") ? $("#logIp").value : "").trim();
  const start = ($("#logStart") ? $("#logStart").value : "").trim();
  const end = ($("#logEnd") ? $("#logEnd").value : "").trim();
  const params = [];
  if(accountId) params.push("account_id=" + encodeURIComponent(accountId));
  if(model) params.push("model=" + encodeURIComponent(model));
  if(key) params.push("key=" + encodeURIComponent(key));
  if(ip) params.push("client_ip=" + encodeURIComponent(ip));
  if(start) params.push("start=" + encodeURIComponent(start + " 00:00:00"));
  else if(days > 0) params.push("start=" + encodeURIComponent(
    new Date(Date.now() - days*86400000).toISOString().slice(0,19).replace("T"," ")));
  if(end) params.push("end=" + encodeURIComponent(end + " 23:59:59"));
  if ($('#logResult')?.value) params.push('result=' + encodeURIComponent($('#logResult').value));
  if (diagnostics) params.push('diagnostics=true&limit=1000');
  const qs = params.length ? ("?" + params.join("&")) : "";
  toast("正在导出 CSV...", "ok");
  try {
    const r = await api("/api/logs/export" + qs, { method: "GET" });
    if(!r.ok){ toast("导出失败", "err"); return; }
    await downloadText('usage_logs.csv', await r.text(), 'text/csv');
    toast("已导出 usage_logs.csv");
  } catch(e){ toast("导出异常: " + e.message, "err"); }
}
