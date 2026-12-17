/* ==================== 分组管理 ==================== */
let _groupData = [];

async function loadGroups() {
  try {
    const r = await api("/api/groups");
    const { ok, data: d } = await safeJson(r);
    if (!ok) { toast("加载分组失败: " + (d.detail || ""), "err"); return; }
    _groupData = d.items || [];
    renderGroups();
  } catch (e) { toast("加载分组异常: " + e.message, "err"); }
}

function renderGroups() {
  const body = $("#groupBody");
  if (!body) return;
  if (!_groupData.length) {
    body.innerHTML = `<tr><td colspan="5" class="px-4 py-8 text-center text-slate-400">还没有分组，点「新建分组」创建</td></tr>`;
    return;
  }
  body.innerHTML = _groupData.map(g => {
    // 有效模型数 < 模型数 说明组内有模型被禁用了，提示一下
    const stale = g.effective_count < g.model_count;
    return `
    <tr class="border-t hover:bg-slate-50">
      <td class="px-4 py-3 font-medium">${esc(g.name)}</td>
      <td class="px-4 py-3">
        ${g.model_count} 个
        ${stale ? `<span class="ml-1 text-[10px] px-1.5 py-0.5 rounded bg-amber-100 text-amber-700" title="部分模型已被禁用，实际可用 ${g.effective_count} 个">${g.effective_count} 可用</span>` : ""}
      </td>
      <td class="px-4 py-3">${g.key_count > 0 ? `<span class="text-wb font-medium">${g.key_count}</span>` : `<span class="text-slate-300">0</span>`}</td>
      <td class="px-4 py-3 text-slate-500 text-xs">${esc(g.note || "-")}</td>
      <td class="px-4 py-3 text-right whitespace-nowrap">
        <button onclick="openGroupEditor(${g.id})" class="text-blue-600 hover:text-blue-700 mr-3" title="编辑"><i class="fa-solid fa-pen"></i></button>
        <button onclick="deleteGroup(${g.id}, '${esc(g.name)}')" class="text-red-500 hover:text-red-600" title="删除"><i class="fa-solid fa-trash"></i></button>
      </td>
    </tr>`;
  }).join("");
}

/* 新建 / 编辑分组：多选模型列表 */
let _geModels = [];   // 全部模型配置（可选池）
let _geSelected = new Set();
let _geEditId = 0;

async function openGroupEditor(gid) {
  _geEditId = gid || 0;
  // 拉全部模型配置作为候选（只列启用的，禁用模型选进来没意义）
  try {
    const r = await api("/api/models/configs");
    const { ok, data: d } = await safeJson(r);
    if (!ok) { toast("加载模型列表失败", "err"); return; }
    _geModels = (d.items || []).filter(m => m.enabled);
  } catch (e) { toast("加载模型列表异常: " + e.message, "err"); return; }

  let g = null;
  if (_geEditId) {
    g = _groupData.find(x => x.id === _geEditId);
    if (!g) { toast("分组不存在", "err"); return; }
  }
  _geSelected = new Set(g ? (g.models || []) : []);

  openModal(`
    <h3 class="font-bold mb-1"><i class="fa-solid fa-layer-group mr-1"></i> ${_geEditId ? "编辑分组" : "新建分组"}</h3>
    <p class="text-xs text-slate-400 mb-3">选择该分组允许使用的模型，并起一个名字。</p>
    <div class="grid gap-3">
      <div>
        <label class="text-xs text-slate-500">分组名称 <span class="text-red-500">*</span></label>
        <input id="geName" class="w-full border rounded-lg px-3 py-2 text-sm mt-1" placeholder="例如：便宜模型组"
               value="${g ? esc(g.name) : ""}" />
      </div>
      <div>
        <label class="text-xs text-slate-500">备注</label>
        <input id="geNote" class="w-full border rounded-lg px-3 py-2 text-sm mt-1" placeholder="可选"
               value="${g ? esc(g.note || "") : ""}" />
      </div>
      <div>
        <div class="flex items-center justify-between mb-1">
          <label class="text-xs text-slate-500">模型列表 <span class="text-red-500">*</span>（已选 <span id="geCount">0</span> 个）</label>
          <div class="flex gap-2 text-xs">
            <button onclick="geSelectAll(true)" class="text-wb hover:underline">全选</button>
            <button onclick="geSelectAll(false)" class="text-slate-400 hover:underline">清空</button>
          </div>
        </div>
        <input id="geFilter" oninput="renderGeModels()" placeholder="搜索模型 ID" class="w-full border rounded-lg px-3 py-1.5 text-sm mb-2" />
        <div id="geModelList" class="border rounded-lg max-h-64 overflow-auto p-2 grid gap-1"></div>
      </div>
    </div>
    <div class="flex justify-end gap-2 mt-4">
      <button onclick="closeModal()" class="px-3 py-1.5 rounded-lg border text-sm">取消</button>
      <button onclick="saveGroup()" class="px-3 py-1.5 rounded-lg btn-primary text-sm">保存</button>
    </div>`);
  renderGeModels();
}

function renderGeModels() {
  const box = $("#geModelList");
  if (!box) return;
  const term = (($("#geFilter") || {}).value || "").trim().toLowerCase();
  const list = _geModels.filter(m => !term || (m.model_id || "").toLowerCase().includes(term));
  if (!list.length) { box.innerHTML = `<div class="text-xs text-slate-400 p-2">无匹配模型</div>`; }
  else {
    box.innerHTML = list.map(m => `
      <label class="flex items-center gap-2 px-2 py-1 rounded hover:bg-slate-50 cursor-pointer text-sm">
        <input type="checkbox" ${_geSelected.has(m.model_id) ? "checked" : ""}
               onchange="geToggle('${esc(m.model_id)}', this.checked)" />
        <span class="font-mono text-xs">${esc(m.model_id)}</span>
        ${m.is_free ? `<span class="text-[10px] px-1.5 py-0.5 rounded bg-emerald-100 text-emerald-700">免费</span>`
                    : `<span class="text-[10px] px-1.5 py-0.5 rounded bg-slate-100 text-slate-500">x${m.credit_multiplier}</span>`}
      </label>`).join("");
  }
  const c = $("#geCount"); if (c) c.textContent = _geSelected.size;
}

function geToggle(mid, on) {
  if (on) _geSelected.add(mid); else _geSelected.delete(mid);
  const c = $("#geCount"); if (c) c.textContent = _geSelected.size;
}
function geSelectAll(on) {
  // 全选只作用于当前筛选结果，避免误勾到看不见的模型
  const term = (($("#geFilter") || {}).value || "").trim().toLowerCase();
  const list = _geModels.filter(m => !term || (m.model_id || "").toLowerCase().includes(term));
  for (const m of list) { if (on) _geSelected.add(m.model_id); else _geSelected.delete(m.model_id); }
  renderGeModels();
}

async function saveGroup() {
  const name = ($("#geName").value || "").trim();
  if (!name) { toast("请填写分组名称", "err"); return; }
  if (!_geSelected.size) { toast("请至少选择一个模型", "err"); return; }
  const payload = { name, note: ($("#geNote").value || "").trim(), models: [..._geSelected] };
  try {
    const r = await api(_geEditId ? `/api/groups/${_geEditId}` : "/api/groups", {
      method: _geEditId ? "PUT" : "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const { ok, data: d } = await safeJson(r);
    if (!ok) { toast("保存失败: " + (d.detail || "未知错误"), "err"); return; }
    closeModal();
    toast(_geEditId ? "分组已更新" : `分组「${name}」已创建`);
    loadGroups();
  } catch (e) { toast("保存异常: " + e.message, "err"); }
}

async function deleteGroup(gid, name) {
  if (!await uiConfirm({title:"删除分组",
      message:`确认删除分组「${name}」？\n绑定了该分组的 Key 会自动变为「不限制模型」`})) return;
  try {
    const r = await api(`/api/groups/${gid}`, { method: "DELETE" });
    const { ok, data: d } = await safeJson(r);
    if (!ok) { toast("删除失败: " + (d.detail || ""), "err"); return; }
    toast(d.unbound_keys > 0 ? `已删除分组，${d.unbound_keys} 个 Key 已自动解除限制` : "分组已删除");
    loadGroups(); loadKeys();
  } catch (e) { toast("删除异常: " + e.message, "err"); }
}

/* ==================== 使用记录统计 ==================== */
const _PIE_COLORS = ["#3b82f6","#22c55e","#f59e0b","#ef4444","#8b5cf6","#06b6d4","#ec4899","#84cc16"];

function fmtNum(n) {
  n = Number(n) || 0;
  if (n >= 1e9) return (n / 1e9).toFixed(2) + "B";
  if (n >= 1e6) return (n / 1e6).toFixed(2) + "M";
  if (n >= 1e3) return (n / 1e3).toFixed(1) + "K";
  return String(Math.round(n));
}
/* 注意：`fmtCredit` 定义在上面（组件区），**不要在这里再定义一次** ——
 * 之前这里有一份 `return n.toFixed(2)` 的重复实现，因为声明在后，
 * 直接把上面那版覆盖掉，于是「积分不保留小数」的改动完全没生效。
 * 函数声明会提升，同名后者胜出，属于最难察觉的一类覆盖。 */

/* 纯 SVG 环形图 + 图例表格（不引第三方图表库，保持单文件零依赖）
 * tooltip：原生 <title> 有 ~1s 延迟且样式不可控，故自绘跟随鼠标的浮层。
 */
function donutChart(rows, valueKey, title) {
  const items = (rows || []).filter(r => (r.requests || 0) > 0 || (r[valueKey] || 0) > 0);
  if (!items.length) return `<div class="text-xs text-slate-400 py-8 text-center">暂无数据</div>`;

  const total = items.reduce((s, r) => s + (r[valueKey] || 0), 0);
  const countsOnly = items.every(r => r.credits === undefined);
  const R = 60, SW = 26, C = 2 * Math.PI * R;
  let offset = 0;
  const arcs = items.map((r, i) => {
    if (!(r[valueKey] > 0)) return '';
    const frac = (r[valueKey] || 0) / total;
    const len = frac * C;
    const pct = (frac * 100).toFixed(1);
    const tip = `<b>${esc(r.label)}</b><br>${valueKey === 'requests' ? '请求 '+fmtNum(r.requests) : '积分 '+fmtCredit(r.credits)}（${pct}%）${countsOnly ? '' : '<br>请求 '+fmtNum(r.requests)+' · Token '+fmtNum(r.tokens)}`;
    const seg = `<circle class="chart-hit" cx="80" cy="80" r="${R}" fill="none"
        stroke="${_PIE_COLORS[i % _PIE_COLORS.length]}" stroke-width="${SW}"
        stroke-dasharray="${len} ${C - len}" stroke-dashoffset="${-offset}"
        transform="rotate(-90 80 80)"
        onmousemove="showTip(event, '${tip.replace(/'/g, "&#39;")}')" onmouseleave="hideTip()"></circle>`;
    offset += len;
    return seg;
  }).join("");

  const legend = items.map((r, i) => {
    const frac = total ? ((r[valueKey] || 0) / total * 100).toFixed(1) : "0.0";
    return `
    <tr class="border-t hover:bg-slate-50">
      <td class="py-1.5 pr-2">
        <span class="inline-block w-2.5 h-2.5 rounded-sm mr-1.5" style="background:${_PIE_COLORS[i % _PIE_COLORS.length]}"></span>
        <span class="text-xs">${esc(r.label)}</span>
      </td>
      <td class="py-1.5 px-2 text-right text-xs text-slate-500">${fmtNum(r.requests)}</td>
      ${countsOnly ? '' : `<td class="py-1.5 px-2 text-right text-xs text-slate-500">${fmtNum(r.tokens)}</td>`}
      <td class="py-1.5 px-2 text-right text-xs text-slate-400">${frac}%</td>
      ${countsOnly ? '' : `<td class="py-1.5 pl-2 text-right text-xs font-medium text-amber-600">${fmtCredit(r.credits)}</td>`}
    </tr>`;
  }).join("");

  return `
    <div class="flex items-center gap-3">
      <svg viewBox="0 0 160 160" class="w-32 h-32 shrink-0">${arcs}</svg>
      <div class="flex-1 min-w-0 max-h-56 overflow-auto">
        <table class="w-full">
          <thead><tr class="text-[10px] text-slate-400">
            <th class="text-left font-normal pb-1">名称</th>
            <th class="text-right font-normal pb-1">请求</th>
            ${countsOnly ? '' : '<th class="text-right font-normal pb-1">Token</th>'}
            <th class="text-right font-normal pb-1">占比</th>
            ${countsOnly ? '' : '<th class="text-right font-normal pb-1">积分</th>'}
          </tr></thead>
          <tbody>${legend}</tbody>
        </table>
      </div>
    </div>`;
}

/* Token 趋势：输入/输出 双折线 + 面积；每个数据点可 hover 看当点明细 */
function trendChart(rows) {
  if (!rows || !rows.length) return `<div class="text-xs text-slate-400 py-8 text-center">暂无数据</div>`;
  const W = 560, H = 200, PAD = 34;
  const n = rows.length;
  const maxV = Math.max(1, ...rows.map(r => Math.max(r.prompt_tokens, r.completion_tokens)));
  const x = i => PAD + (n === 1 ? (W - PAD * 2) / 2 : (i * (W - PAD * 2)) / (n - 1));
  const y = v => H - PAD - (v / maxV) * (H - PAD * 2);

  const line = (key, color) => {
    const pts = rows.map((r, i) => `${x(i)},${y(r[key])}`).join(" ");
    const area = `${PAD},${H - PAD} ${pts} ${x(n - 1)},${H - PAD}`;
    return `<polyline points="${pts}" fill="none" stroke="${color}" stroke-width="2" pointer-events="none"></polyline>
            <polygon points="${area}" fill="${color}" opacity="0.10" pointer-events="none"></polygon>`;
  };

  const grid = [0, 0.25, 0.5, 0.75, 1].map(f => {
    const v = maxV * f, yy = y(v);
    return `<line x1="${PAD}" y1="${yy}" x2="${W - PAD}" y2="${yy}" stroke="#e2e8f0" stroke-width="1" pointer-events="none"></line>
            <text x="${PAD - 6}" y="${yy + 3}" text-anchor="end" font-size="9" fill="#94a3b8" pointer-events="none">${fmtNum(v)}</text>`;
  }).join("");

  const step = Math.max(1, Math.ceil(n / 6));
  const xlabels = rows.map((r, i) => (i % step === 0 || i === n - 1)
    ? `<text x="${x(i)}" y="${H - PAD + 14}" text-anchor="middle" font-size="9" fill="#94a3b8" pointer-events="none">${esc(String(r.bucket).slice(5))}</text>`
    : "").join("");

  // 每个点画一个透明的较大命中圆，便于悬停
  const hits = rows.map((r, i) => {
    const tip = `<b>${esc(r.bucket)}</b><br>输入 ${fmtNum(r.prompt_tokens)} · 输出 ${fmtNum(r.completion_tokens)}<br>请求 ${fmtNum(r.requests)} · 积分 ${fmtCredit(r.credits)}`;
    const cx = x(i);
    const dots = `
      <circle cx="${cx}" cy="${y(r.prompt_tokens)}" r="2.5" fill="#3b82f6" pointer-events="none"></circle>
      <circle cx="${cx}" cy="${y(r.completion_tokens)}" r="2.5" fill="#22c55e" pointer-events="none"></circle>`;
    return `<g class="chart-hit" onmousemove="showTip(event, '${tip.replace(/'/g, "&#39;")}')" onmouseleave="hideTip()">
      ${dots}
      <circle cx="${cx}" cy="${H / 2}" r="${Math.max(8, (W - PAD * 2) / Math.max(1, n) / 2)}" fill="transparent"></circle>
    </g>`;
  }).join("");

  return `
    <div>
      <div class="flex gap-3 text-xs mb-1">
        <span class="flex items-center gap-1"><span class="inline-block w-3 h-0.5" style="background:#3b82f6"></span> 输入</span>
        <span class="flex items-center gap-1"><span class="inline-block w-3 h-0.5" style="background:#22c55e"></span> 输出</span>
      </div>
      <svg viewBox="0 0 ${W} ${H}" class="w-full">
        ${grid}
        ${line("prompt_tokens", "#3b82f6")}
        ${line("completion_tokens", "#22c55e")}
        ${hits}
        ${xlabels}
      </svg>
    </div>`;
}

/* 使用记录工具栏的下拉：首次进入时渲染一次；
 * Key/模型/端点三个筛选下拉的选项来自「窗口内真实出现过的值」。 */
let _usageSelReady = false;
let _usageFilterReady = false;
let _usageLoadGeneration = 0;
// 筛选下拉的选项缓存。声明必须在使用它的 _usageQuery / loadUsageFilterOptions
// **之前**：虽是顶层 let（会被提升到 TDZ），但函数可能在任何位置被调用，
// 声明靠后容易踩「Cannot access before initialization」。放前面最省心。
let _usageOpts = { keys: [], models: [], use_cases: [], accounts: [] };

function initUsageSelects() {
  if (_usageSelReady) return;
  _usageSelReady = true;
  const daysBox = $("#usageDaysSel");
  if (daysBox) daysBox.outerHTML = uiSelectHTML("usageDaysSel", {
    // 默认近 1 天 + 按小时：最常见的诉求是「今天怎么样」，
    // 默认 14 天会把当天异常稀释进两周曲线里
    value: "1",
    options: [
      { value: "1", label: "近 1 天" },
      { value: "3", label: "近 3 天" },
      { value: "7", label: "近 7 天" },
      { value: "14", label: "近 14 天" },
      { value: "30", label: "近 30 天" },
      { value: "90", label: "近 90 天" },
      { value: "custom", label: "自定义日期" },
    ],
    onChange: async value => {
      if (value === "custom") return;
      for (const id of ["usageStart", "usageEnd"]) { $("#" + id).value = ""; window.WBDateTimePicker?.sync(id); }
      _usageFilterReady = false;
      await loadUsageFilterOptions(); loadUsageStats();
    },
  });
  const gBox = $("#usageGrainSel");
  if (gBox) gBox.outerHTML = uiSelectHTML("usageGrainSel", {
    value: "hour",
    options: [
      { value: "hour", label: "按小时" },
      { value: "day", label: "按天" },
    ],
    onChange: () => loadUsageStats(),
  });
  for (const id of ["usageStart", "usageEnd"]) {
    $("#" + id).addEventListener("change", () => {
      _usageFilterReady = false;
      if ($("#usageStart").value || $("#usageEnd").value) uiSelectSet("usageDaysSel", "custom");
      else uiSelectSet("usageDaysSel", "1");
    });
  }
}

function _usageDatesValid() {
  const start = $("#usageStart").value, end = $("#usageEnd").value;
  return !start || !end || start <= end;
}
function _usageTimeParams() {
  const start = $("#usageStart").value, end = $("#usageEnd").value;
  const params = new URLSearchParams();
  if (start || end) {
    if (start) params.set("start", new Date(start + "T00:00:00").toISOString());
    if (end) params.set("end", new Date(end + "T23:59:59.999").toISOString());
  } else params.set("days", String(Number(uiSelectValue("usageDaysSel")) || 1));
  return params;
}
async function applyUsageDates() {
  if (!_usageDatesValid()) return toast("开始日期不能晚于结束日期", "err");
  _usageFilterReady = false;
  await loadUsageFilterOptions();
  await loadUsageStats();
}

// 渲染 Key/模型/端点筛选下拉。
// 选项只列窗口内真实出现过的值 —— 否则下拉里塞满从没用过的模型，
// 选中后筛出空结果，用户会以为"功能坏了"。
async function loadUsageFilterOptions() {
  if (!_usageDatesValid()) return;
  const windowQuery = _usageTimeParams().toString();
  let opts = { models: [], use_cases: [], keys: [] };
  try {
    const r = await api('/api/stats/usage/options?' + windowQuery);
    const { ok, data } = await safeJson(r);
    if (ok) opts = data || opts;
  } catch (e) { /* 选项拉取失败不阻塞统计展示 */ }
  if (windowQuery !== _usageTimeParams().toString()) return;
  _usageOpts = opts;

  // 保留当前选择；但若该值本次不在选项里（换了时间窗后消失），
  // 必须回落到"全部"，否则会出现「标签写着全部、实际仍在筛选」的假象。
  const keep = (id, val, list) =>
    (val && list.some(x => String(x) === val)) ? val : "";

  const curKey = uiSelectValue("usageKeySel") || "";
  const curModel = uiSelectValue("usageModelSel") || "";
  const curCase = uiSelectValue("usageCaseSel") || "";
  const curAccount = uiSelectValue("usageAccountSel") || "";
  const keyVals = (opts.keys || []).map(k => String(k.id));

  const keyBox = $("#usageKeySel");
  if (keyBox) {
    keyBox.outerHTML = uiSelectHTML("usageKeySel", {
      value: keep("usageKeySel", curKey, keyVals),
      options: [{ value: "", label: "全部 Key" }].concat(
        (opts.keys || []).map(k => ({ value: String(k.id), label: k.name || ("#" + k.id) }))),
      onChange: () => loadUsageStats(),
    });
  }
  const mBox = $("#usageModelSel");
  if (mBox) {
    mBox.outerHTML = uiSelectHTML("usageModelSel", {
      value: keep("usageModelSel", curModel, opts.models || []),
      options: [{ value: "", label: "全部模型" }].concat(
        (opts.models || []).map(m => ({ value: m, label: m }))),
      onChange: () => loadUsageStats(),
    });
  }
  const aBox = $("#usageAccountSel");
  if (aBox) aBox.outerHTML = uiSelectHTML("usageAccountSel", {
    value: keep("usageAccountSel", curAccount, (opts.accounts || []).map(a => String(a.id))),
    options: [{value:"", label:"全部账号"}].concat((opts.accounts || []).map(a => ({value:String(a.id), label:`${a.name} · #${a.id}`}))),
    onChange: () => loadUsageStats(),
  });
  const cBox = $("#usageCaseSel");
  if (cBox) {
    cBox.outerHTML = uiSelectHTML("usageCaseSel", {
      value: keep("usageCaseSel", curCase, opts.use_cases || []),
      options: [{ value: "", label: "全部端点" }].concat(
        (opts.use_cases || []).map(c => ({ value: c, label: c }))),
      onChange: () => loadUsageStats(),
    });
  }
  _usageFilterReady = true;
}

function resetUsageFilters() {
  // 必须走 uiSelectSet：下拉的真实状态在 _uiSelectMap 里，
  // 直接改 DOM 的 dataset 只会让标签变了、筛选值还在。
  uiSelectSet("usageKeySel", "", false);
  uiSelectSet("usageModelSel", "", false);
  uiSelectSet("usageCaseSel", "", false);
  uiSelectSet("usageAccountSel", "", false);
  uiSelectSet("usageDaysSel", "1", false);
  for (const id of ["usageStart", "usageEnd"]) { $("#" + id).value = ""; window.WBDateTimePicker?.sync(id); }
  _usageFilterReady = false;
  loadUsageStats();
}

/* 当前筛选条件 -> query string，并生成一句人话提示 */
function _usageQuery() {
  const grain = uiSelectValue("usageGrainSel") || "hour";
  const key = uiSelectValue("usageKeySel") || "";
  const model = uiSelectValue("usageModelSel") || "";
  const cs = uiSelectValue("usageCaseSel") || "";
  const account = uiSelectValue("usageAccountSel") || "";
  const qs = _usageTimeParams();
  qs.set("granularity", grain);
  if (key) qs.set("key_id", key);
  if (model) qs.set("model", model);
  if (cs) qs.set("use_case", cs);
  if (account) qs.set("account_id", account);

  const keyName = ((_usageOpts.keys || []).find(k => String(k.id) === key) || {}).name || key;
  const conds = [];
  const start = $("#usageStart").value, end = $("#usageEnd").value;
  if (start || end) conds.push("日期=" + (start || "…") + " ~ " + (end || "…"));
  if (key) conds.push(`Key=${keyName}`);
  if (model) conds.push(`模型=${model}`);
  if (cs) conds.push(`端点=${cs}`);
  if (account) conds.push(`账号=${(_usageOpts.accounts || []).find(a=>String(a.id)===account)?.name || account}`);
  return { qs: qs.toString(), conds };
}

// 空结果说明：区分「本来就没量」和「被筛选条件筛没了」，
// 后者要提示清除筛选，否则用户会以为数据丢了。
function _usageEmpty(conds) {
  const tip = conds.length
    ? `当前筛选条件（${esc(conds.join("，"))}）下没有记录，试试放宽时间范围或
       <a href="javascript:resetUsageFilters()" class="text-emerald-600 underline">清除筛选</a>`
    : "该时间范围内没有任何请求记录";
  return `<div class="text-sm text-slate-400 py-8 text-center">${tip}</div>`;
}

async function loadUsageStats() {
  initUsageSelects();
  const generation = ++_usageLoadGeneration;
  if (!_usageDatesValid()) return toast("开始日期不能晚于结束日期", "err");
  if (!_usageFilterReady) await loadUsageFilterOptions();
  if (generation !== _usageLoadGeneration) return;

  const { qs, conds } = _usageQuery();
  const ov = $("#usageOverview");
  const hint = $("#usageFilterHint");
  if (ov) ov.innerHTML = `<div class="col-span-4 text-sm text-slate-400">加载中...</div>`;
  if (hint) {
    if (conds.length) {
      hint.classList.remove("hidden");
      hint.innerHTML = `<i class="fa-solid fa-filter mr-1"></i>已筛选：${esc(conds.join("，"))}（下方所有图表与卡片均限于此条件）`;
    } else {
      hint.classList.add("hidden");
    }
  }
  try {
    const r = await api(`/api/stats/usage?${qs}`);
    const { ok, data: d } = await safeJson(r);
    if (generation !== _usageLoadGeneration) return;
    if (!ok) { if (ov) ov.innerHTML = `<div class="col-span-4 text-sm text-red-500">加载失败: ${esc(d.detail || "")}</div>`; return; }

    const o = d.overview || {};
    const accountBox = $('#usageAccountModels');
    accountBox.classList.toggle('hidden', !d.filters?.account_id);
    const limitLabels = {model_daily:'日限额', model_rate:'模型限流', model_queue:'排队限制'};
    const sourceLabels = {upstream:'上游返回', estimated:'估算', queue_retry:'上游重试时间', backoff:'本地退避'};
    accountBox.innerHTML = `<h3 class="text-sm font-semibold mb-2">所选账号 · 模型用量与限额</h3><p class="text-xs text-slate-400 mb-3">用量为所选日期内经过本网关的记录；限额为当前观测状态，上游未提供总额度和剩余额度时不推算。</p>
      <div class="overflow-x-auto"><table class="tbl min-w"><thead><tr><th>模型</th><th>请求 / 成功 / 失败</th><th>Token</th><th>积分</th><th>当前限制</th><th>恢复时间</th></tr></thead><tbody>${(d.account_models||[]).map(m=>`<tr><td class="font-mono text-xs">${esc(m.model||'未知')}</td><td>${fmtNum(m.requests)} / ${fmtNum(m.successes)} / ${fmtNum(m.failures)}</td><td>${fmtNum(m.tokens)}</td><td>${fmtCredit(m.credits)}</td><td>${m.limit ? `${esc(limitLabels[m.limit.kind]||m.limit.kind)}${m.limit.upstream_code ? ' · '+esc(m.limit.upstream_code) : ''}` : '未观测到限制'}</td><td>${m.limit ? `${fmtTime(m.limit.until)} · ${esc(sourceLabels[m.limit.reset_source]||m.limit.reset_source)}` : '—'}</td></tr>`).join('') || '<tr><td colspan="6">当前筛选下无模型用量或限制记录</td></tr>'}</tbody></table></div>`;
    $('#usageAccountChart').innerHTML = (d.by_account || []).length ? donutChart(d.by_account, 'requests') : _usageEmpty(conds);
    $('#usageResultChart').innerHTML = (d.by_result || []).length ? donutChart(d.by_result, 'requests') : _usageEmpty(conds);
    const failTip = o.failed_requests ? `（含失败 ${fmtNum(o.failed_requests)}）` : "";
    if (ov) ov.innerHTML = `
      ${card("总请求数", fmtNum(o.requests) + failTip, "fa-paper-plane", "text-indigo-600")}
      ${card("总 Token", fmtNum(o.total_tokens), "fa-cube", "text-amber-600")}
      ${card("总消费", fmtCredit(o.credits), "fa-coins", "text-emerald-600")}
      ${card("平均耗时", (o.avg_latency_ms ? (o.avg_latency_ms / 1000).toFixed(2) : "0.00") + "s", "fa-stopwatch", "text-violet-600")}`;

    // 空结果时明确说明，而不是留一片空白让人以为没加载出来
    const empty = !(d.trend || []).length;
    if (empty) {
      $("#usageModelChart").innerHTML = _usageEmpty(conds);
      $("#usageKeyChart").innerHTML = _usageEmpty(conds);
      $("#usageEndpointChart").innerHTML = _usageEmpty(conds);
      $("#usageTrendChart").innerHTML = _usageEmpty(conds);
      return;
    }

    for (const [id, rows] of [['usageModelChart', d.by_model], ['usageKeyChart', d.by_key], ['usageEndpointChart', d.by_endpoint]]) {
      const metric = (rows || []).some(r => r.credits > 0) ? 'credits' : 'requests';
      const chart = $('#' + id);
      chart.previousElementSibling.querySelector('span').textContent = metric === 'credits' ? '按积分' : '按成功请求数';
      chart.innerHTML = donutChart(rows, metric);
    }
    $("#usageTrendChart").innerHTML = trendChart(d.trend);
  } catch (e) {
    if (generation !== _usageLoadGeneration) return;
    if (ov) ov.innerHTML = `<div class="col-span-4 text-sm text-red-500">加载异常: ${esc(e.message)}</div>`;
  }
}
