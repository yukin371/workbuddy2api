let _confirmResolve = null;

function uiConfirm(opts) {
  opts = opts || {};
  const mask = $("#confirmMask");
  if (!mask) return Promise.resolve(window.confirm(opts.message || "确认？")); // 兜底

  const danger = opts.danger !== false; // 默认按危险操作处理（多为删除/覆盖）
  const kind = opts.kind || (danger ? "danger" : "info");
  const icons = { danger: "fa-triangle-exclamation", warn: "fa-circle-exclamation", info: "fa-circle-question" };
  const tones = { danger: "danger", warn: "warn", info: "info" };

  $("#confirmIco").className = "confirm-ico " + (tones[kind] || "danger");
  $("#confirmIco").innerHTML = `<i class="fa-solid ${icons[kind] || icons.danger}"></i>`;
  $("#confirmTitle").textContent = opts.title || "确认操作";
  $("#confirmMsg").textContent = opts.message || "";   // textContent：不解析 HTML，防注入
  const okBtn = $("#confirmOk");
  okBtn.textContent = opts.okText || "确认";
  okBtn.className = "px-3.5 py-1.5 rounded-lg text-sm " +
    (kind === "danger" ? "bg-red-600 hover:bg-red-700 text-white" : "btn-primary");

  mask.classList.add("show");
  setTimeout(() => okBtn.focus(), 30);

  return new Promise(resolve => { _confirmResolve = resolve; });
}

function _confirmClose(val) {
  const mask = $("#confirmMask");
  if (mask) mask.classList.remove("show");
  if (_confirmResolve) { const r = _confirmResolve; _confirmResolve = null; r(val); }
}

document.addEventListener("DOMContentLoaded", () => {
  const ok = $("#confirmOk"), cancel = $("#confirmCancel"), mask = $("#confirmMask");
  if (ok) ok.onclick = () => _confirmClose(true);
  if (cancel) cancel.onclick = () => _confirmClose(false);
  // 点击遮罩空白处 = 取消（点 .confirm-box 内部不关闭）
  if (mask) mask.addEventListener("click", e => {
    if (e.target === mask) _confirmClose(false);
  });
  document.addEventListener("keydown", e => {
    if (!mask || !mask.classList.contains("show")) return;
    if (e.key === "Escape") { e.stopPropagation(); _confirmClose(false); }
    if (e.key === "Enter") { e.stopPropagation(); _confirmClose(true); }
  }, true); // capture：抢在全局 Esc 关 modal 之前处理
});

/* ==================== 自研下拉组件（替换原生 select）====================
 * 原生 select 的弹出层由操作系统绘制，无法套用主题样式，因此自研。
 * 用法：
 *   <div class="ui-select" id="mySel"></div>
 *   uiSelect('#mySel', { value, options:[{value,label}], onChange(v), placeholder })
 * 也提供 uiSelectHTML(id, opts) 直接生成 HTML 字符串（用于弹窗内嵌）。
 */
const _uiSelectMap = new Map();  // id -> {options, value, onChange}

function uiSelectHTML(id, opts) {
  opts = opts || {};
  const options = opts.options || [];
  const val = opts.value != null ? String(opts.value) : (options[0] ? String(options[0].value) : "");
  _uiSelectMap.set(id, { options, value: val, onChange: opts.onChange || null });

  const cur = options.find(o => String(o.value) === val);
  const label = cur ? cur.label : (opts.placeholder || "请选择");
  const cls = opts.class || "border rounded-lg px-3 py-2 text-sm";

  return `<div class="ui-select" id="${id}">
    <div class="ui-select-btn ${cls}" onclick="uiSelectToggle('${id}', event)">
      <span class="ui-select-label truncate">${esc(label)}</span>
      <i class="fa-solid fa-chevron-down ui-select-arrow"></i>
    </div>
    <div class="ui-select-panel">
      ${options.map(o => `
        <div class="ui-select-opt ${String(o.value) === val ? "sel" : ""}"
             data-value="${esc(String(o.value))}" onclick="uiSelectPick('${id}',this.dataset.value,event)">
          <span class="truncate">${esc(o.label)}</span>
          ${String(o.value) === val ? '<i class="fa-solid fa-check"></i>' : ""}
        </div>`).join("") || '<div class="ui-select-opt text-slate-400">无可选项</div>'}
    </div>
  </div>`;
}

function uiSelectToggle(id, ev) {
  if (ev) ev.stopPropagation();
  const el = $("#" + id);
  if (!el) return;
  const wasOpen = el.classList.contains("open");
  // 同时只开一个，避免面板互相重叠
  document.querySelectorAll(".ui-select.open").forEach(x => { if (x.id !== id) x.classList.remove("open"); });
  el.classList.toggle("open", !wasOpen);
}

function uiSelectPick(id, value, ev, notify = true) {
  if (ev) ev.stopPropagation();
  const st = _uiSelectMap.get(id);
  const el = $("#" + id);
  if (!st || !el) return;
  st.value = value;
  const o = st.options.find(x => String(x.value) === value);
  const lab = el.querySelector(".ui-select-label");
  if (lab && o) lab.textContent = o.label;
  el.querySelectorAll(".ui-select-opt").forEach(opt => {
    const on = opt.dataset.value === value;
    opt.classList.toggle("sel", on);
    // 重建勾选图标
    const old = opt.querySelector(".fa-check");
    if (on && !old) opt.insertAdjacentHTML("beforeend", '<i class="fa-solid fa-check"></i>');
    if (!on && old) old.remove();
  });
  el.classList.remove("open");
  if (notify && st.onChange) st.onChange(value, o);
}

function uiSelectValue(id) {
  const st = _uiSelectMap.get(id);
  return st ? st.value : "";
}
function uiSelectSet(id, value, notify = true) {
  uiSelectPick(id, String(value), null, notify);
}
const $ = (s) => document.querySelector(s);
const TOKEN_KEY = "wb_admin_token";
let TOKEN = localStorage.getItem(TOKEN_KEY) || "";
// 桌面托盘的「在浏览器中打开」会带一次性 JWT（?token=）：普通浏览器没有 pywebview 桥，
// ?desktop=1 的免密通道走不通。取到即存 localStorage 并清掉参数，避免 token 留在地址栏/历史里。
(() => {
  try {
    const t = new URLSearchParams(location.search).get("token");
    if (t) {
      TOKEN = t; localStorage.setItem(TOKEN_KEY, t);
      const u = new URL(location.href);
      u.searchParams.delete("token");
      history.replaceState(null, "", u.pathname + (u.search || "") + u.hash);
    }
  } catch (e) { /* 老浏览器兜底：忽略，走登录表单 */ }
})();

/* 时间格式化：数据库存的是 UTC，统一 +8 展示为北京时间（与服务器时区无关） */
function fmtTime(s, withSec = true) {
  if (!s) return "-";
  const m = String(s).replace("T", " ").match(/(\d{4})-(\d{2})-(\d{2})[ ](\d{2}):(\d{2}):(\d{2})/);
  if (!m) return String(s).replace("T", " ");
  const Y = +m[1], Mo = +m[2], D = +m[3], H = +m[4], Mi = +m[5], S = +m[6];
  const total = Date.UTC(Y, Mo - 1, D, H, Mi, S) + 8 * 3600 * 1000;
  const d = new Date(total);
  const p = (n) => String(n).padStart(2, "0");
  const out = `${d.getUTCFullYear()}-${p(d.getUTCMonth() + 1)}-${p(d.getUTCDate())} ${p(d.getUTCHours())}:${p(d.getUTCMinutes())}`;
  return withSec ? out + ":" + p(d.getUTCSeconds()) : out;
}
function fmtK(n) {
  n = Number(n) || 0;
  if (n >= 1_000_000) return (n / 1_000_000).toFixed(2) + "M";
  if (n >= 1_000) return (n / 1_000).toFixed(1) + "K";
  return String(n);
}

let _localSessionPromise = null, _localSessionReady = false;
async function ensureLocalSession(force = false) {
  if (_localSessionReady && !force) return;
  if (!_localSessionPromise) _localSessionPromise = (async () => {
    const token = window.pywebview?.api ? (await pywebview.api.desktop_login()).token : await WBAndroid.sessionToken();
    if (!token) throw new Error('本地连接凭据未准备好');
    TOKEN = token; localStorage.setItem(TOKEN_KEY, token); _localSessionReady = true;
  })().finally(() => { _localSessionPromise = null; });
  return _localSessionPromise;
}
async function api(path, opts = {}) {
  const localShell = window.pywebview?.api || window.WBAndroid?.sessionToken;
  // Prepare the non-expiring shell credential before the first request;
  // concurrent panel loads share one bridge call and never need a login form.
  if (localShell) await ensureLocalSession();
  opts.headers = Object.assign({ "X-Admin-Token": TOKEN }, opts.headers || {});
  let response = await fetch(path, opts);
  if (response.status === 401 && localShell) {
    try {
      await ensureLocalSession(true);
      opts.headers['X-Admin-Token'] = TOKEN;
      response = await fetch(path, opts);
    } catch (_) {}
  }
  return response;
}
async function safeJson(r) {
  /* 容错解析：后端偶发返回非 JSON（如 500 明文）时，避免报 "Unexpected token" 崩溃 */
  const t = await r.text();
  try { return { ok: r.ok, status: r.status, data: t ? JSON.parse(t) : {} }; }
  catch (e) { return { ok: false, status: r.status, data: { detail: t || ("HTTP " + r.status), _parse_error: true } }; }
}
function toast(msg, type = "ok") {
  const c = type === "ok" ? "bg-emerald-600" : "bg-red-600";
  const el = document.createElement("div");
  el.className = `text-white text-sm px-4 py-2 rounded-lg shadow ${c} fade-in`;
  el.textContent = msg;
  $("#toasts").appendChild(el);
  setTimeout(() => el.remove(), 3200);
}
function openModal(html, widthClass) {
  $('#modal').dataset.closeOnly = '';
  const box = $("#modalBox");
  window.WBDateTimePicker?.destroyWithin(box);
  // Reset every previous size, including the phone-login max-w-md class.
  [...box.classList].filter(name => /^max-w-/.test(name)).forEach(name => box.classList.remove(name));
  box.classList.add(widthClass || "max-w-6xl");
  const sizes = {"max-w-sm":400,"max-w-md":480,"max-w-lg":640,"max-w-xl":720,
    "max-w-2xl":800,"max-w-3xl":900,"max-w-4xl":1000,"max-w-6xl":1120};
  box.style.setProperty("--modal-width", (sizes[widthClass] || 1120) + "px");
  box.setAttribute("role", "dialog"); box.setAttribute("aria-modal", "true");
  box.innerHTML = '<button type="button" class="modal-close-button" onclick="closeModal()" aria-label="关闭弹窗">×</button>' + html;
  box.scrollTop = 0;
  $("#modal").classList.remove("hidden");
  $("#modal").classList.add("flex");
}
function closeModal() { window.WBPhone?.closeRegion(); window.WBPhone?.closeSuggest?.(); window.WBDateTimePicker?.close(); $("#modal").classList.add("hidden"); $("#modal").classList.remove("flex"); }
async function copyText(sel){
  const source = $(sel); if(!source) return;
  const text = source.value ?? source.textContent ?? '';
  try {
    if (!navigator.clipboard) throw new Error('Clipboard unavailable');
    await navigator.clipboard.writeText(text);
    toast('已复制'); return;
  } catch (_) {}
  const previous = document.activeElement;
  const field = document.createElement('textarea');
  field.value = text; field.readOnly = true;
  field.style.cssText = 'position:fixed;top:0;left:0;width:1px;height:1px;opacity:0';
  document.body.append(field); field.select(); field.setSelectionRange(0, text.length);
  let copied = false;
  try { copied = document.execCommand('copy'); } catch (_) {}
  finally { field.remove(); previous?.focus?.({preventScroll:true}); }
  toast(copied ? '已复制' : '复制失败，请选中文字复制', copied ? 'ok' : 'err');
}

document.addEventListener("DOMContentLoaded", () => {
  $("#modal")?.addEventListener("click", (e) => { if (e.target === $("#modal") && !$('#modal').dataset.closeOnly) closeModal(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$('#modal').dataset.closeOnly) closeModal(); });

  // 登录页回车提交（用户名 / 密码框内按 Enter）
  ["username", "password"].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.addEventListener("keydown", e => {
      if (e.key === "Enter") { e.preventDefault(); doLogin(); }
    });
  });
});

async function doLogin() {
  const fd = new URLSearchParams({ username: $("#username").value, password: $("#password").value });
  const btn = $("#loginBtn");
  if (btn) { btn.disabled = true; btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin mr-1"></i> 登录中...'; }
  const showErr = (m) => {
    const el = $("#loginErr");
    if (el) { el.textContent = m; el.classList.remove("hidden"); }
  };
  try {
    const r = await fetch("/api/login", { method: "POST", body: fd });
    if (!r.ok) {
      // 尽量给出真实原因，而不是笼统的"登录失败"
      let msg = "登录失败";
      try {
        const j = await r.json();
        if (j && j.detail) {
          msg = typeof j.detail === "string" ? j.detail
              : (Array.isArray(j.detail) ? (j.detail[0] && j.detail[0].msg) || "参数错误" : JSON.stringify(j.detail));
        }
      } catch (e) { /* 非 JSON 响应，沿用默认文案 */ }
      if (r.status === 401) msg = "用户名或密码错误";
      showErr(msg);
      return;
    }
    const d = await r.json();
    TOKEN = d.token; localStorage.setItem(TOKEN_KEY, TOKEN);
    enterApp();
  } catch (e) {
    showErr("网络异常：" + (e && e.message ? e.message : e));
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "登录"; }
  }
}
async function lanGeneratePairCode() {
  const err = $("#lanPairErr"), hint = $("#lanHostHint");
  try {
    if (!window.pywebview?.api?.lan_pair_code) throw new Error("请在本机桌面客户端内操作");
    const j = await pywebview.api.lan_pair_code();
    const input = $("#lanPairCode");
    if (input) input.value = j.code || "";
    try {
      const net = await (await api("/api/app/network")).json();
      const ips = net.lan_ips || [];
      const port = location.port || net.port || "";
      if (hint) {
        hint.textContent = ips.length
          ? "手机访问：http://" + ips[0] + (port ? ":" + port : "") + "/admin（配对码 " + (j.code || "") + "，10 分钟内有效）"
          : "未检测到内网 IPv4，请检查 Wi-Fi 或有线连接";
        hint.classList.remove("hidden");
      }
    } catch (_) {}
    if (err) err.classList.add("hidden");
  } catch (e) {
    if (err) { err.textContent = String(e.message || e); err.classList.remove("hidden"); }
  }
}

async function lanPairLogin() {
  const input = $("#lanPairCode"), btn = $("#lanPairBtn"), err = $("#lanPairErr");
  const code = (input?.value || "").trim().toUpperCase();
  if (!code) { if (err) { err.textContent = "请输入配对码"; err.classList.remove("hidden"); } return; }
  if (btn) { btn.disabled = true; btn.textContent = "配对中..."; }
  try {
    const r = await fetch("/api/lan/pair", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code })
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error((j && (j.detail || j.message)) || "配对失败");
    TOKEN = j.token; localStorage.setItem(TOKEN_KEY, TOKEN);
    _localSessionReady = false;
    enterApp();
  } catch (e) {
    if (err) { err.textContent = String(e.message || e); err.classList.remove("hidden"); }
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "配对并登录"; }
  }
}

function logout() { localStorage.removeItem(TOKEN_KEY); location.reload(); }
function enterApp() {
  $("#login").classList.add("hidden"); $("#app").classList.remove("hidden");
  $("#proxyUrl").textContent = location.origin + "/v1";
  // 首屏只拉「概览 + 账号池 + 侧栏角标」需要的数据。
  // 日志（loadLogs）**有意不在这里调**：它要额外打 3 个请求（选项/汇总/列表），
  // 而用户可能根本不打开日志面板 —— 让首屏为它付代价是纯浪费，
  // 改成切到该面板时由 openLogsPanel() 按需加载。
  loadAccounts(); loadKeys(); loadModels(); loadSchedules(); loadSyncConfig(); loadWebdavConfig(); loadNoKeySetting(); loadShareInfo();
  // 还原地址栏里的面板（刷新后停在原页面，而不是跳回「账号」首页）。
  // updateUrl:false —— 地址栏本来就是这个值，不必再写一次。
  activateTab(_tabFromUrl(), { updateUrl: false });
}

// Tabs
// 面板清单与默认面板：默认面板不写进 URL（保持地址栏干净）。
const TABS = ["journal","accounts","credits","usage","keys","models","groups","schedules","growth","logs","client","sync","settings"];
const TAB_DEFAULT = "accounts";
/** 从地址栏读当前应显示的面板；非法/缺失一律回落到默认面板。 */
function _tabFromUrl() {
  let t = null;
  try { t = new URLSearchParams(location.search).get("tab"); } catch (e) { /* 老浏览器兜底 */ }
  if (t === "maintenance") t = "settings";
  return TABS.includes(t) ? t : TAB_DEFAULT;
}

/**
 * 激活某个面板：切 class、按需拉数据，并把面板写进 `?tab=`。
 *
 * 为什么要写 URL：面板状态原先只活在内存里，刷新/被踢回登录后再进来、
 * 或把地址发给别人，都会一律跳回「账号」首页 —— 在「客户端参数」「日志」
 * 这种深层面板上反复操作时尤其烦。
 *
 * 用 `replaceState` 而不是 `pushState`：切面板不该在历史栈里堆一长串，
 * 浏览器「后退」应当离开本页，而不是在面板之间来回跳。
 */
let _tabGeneration = 0;

async function activateTab(name, opts) {
  if (name === "maintenance") name = "settings";
  if (!TABS.includes(name)) name = TAB_DEFAULT;
  const generation = ++_tabGeneration;
  if (name !== 'logs') stopLogActivity();
  document.documentElement.dataset.activeTab = name;
  window.WBDateTimePicker?.close();
  window.WBFilterCombobox?.close();
  // 侧栏导航：active 由 .side-item.active 表达
  document.querySelectorAll(".side-item").forEach(x => {
    x.classList.toggle("active", x.dataset.tab === name);
  });
  TABS.forEach(t => { const el = $(`#panel-${t}`); if (el) el.classList.toggle("hidden", t !== name); });

  // 移动端顶栏的「当前面板名」：抽屉收起时用户也得知道自己停在哪。
  // 用 data-label / 首个文本节点，而**不是** textContent —— 后者会把
  // 「积分到期」旁边的角标数字一起读进去（实测变成 "积分到期 3"）。
  const cur = $("#sideCurrent");
  if (cur) cur.textContent = _sideTabLabel(name);
  const topTitle = $("#topbarTitle");
  if (topTitle) topTitle.textContent = _sideTabLabel(name);

  if (!opts || opts.updateUrl !== false) {
    try {
      const u = new URL(location.href);
      if (name === TAB_DEFAULT) u.searchParams.delete("tab");
      else u.searchParams.set("tab", name);
      history.replaceState(null, "", u);
    } catch (e) { /* 非 http 环境（file://）下忽略即可 */ }
  }

  scheduleModelBusy();

  // 可选面板在首次进入时再加载资源；切换过快时丢弃过期的加载结果。
  if (name === "journal" || name === "settings") {
    try { await WBLazy.review(); } catch (error) { toast(error.message, "err"); }
  } else if (name === "growth") {
    try { await WBLazy.growth(); } catch (error) { toast(error.message, "err"); }
  } else if (name === "usage" || name === "logs") {
    try { await WBLazy.dateTimePicker(); } catch (error) { /* 日期控件不可用时仍可手动输入 */ }
  }
  if (generation !== _tabGeneration) return;

  // 切到这几个面板时按需拉数据（图表/分组列表/客户端参数不必在首屏就请求）
  if (name === "journal") window.WBReview?.loadJournal(1);
  if (name === "groups") loadGroups();
  if (name === "usage") loadUsageStats();
  if (name === "credits") loadCreditStats();
  if (name === "logs") openLogsPanel();
  if (name === "client") loadClientProfile();
  if (name === "settings") { window.WBReview?.loadUpdate(); loadAppSource(); }
  if (name === "models") loadModels();
  if (name === "growth") window.WBGrowthCenter?.enter();
}

async function reviewAction(method, ...args) {
  try {
    await WBLazy.review();
    window.WBReview?.[method]?.(...args);
  } catch (error) { toast(error.message || "资源加载失败", "err"); }
}

async function claimBenefits() {
  try { await WBLazy.benefits(); }
  catch (error) { toast(error.message || "资源加载失败", "err"); }
}

/* ==========================================================================
   移动端导航抽屉
   --------------------------------------------------------------------------
   桌面是固定侧栏，移动端折叠成汉堡菜单（样式见 <style> 的 @media 段落）。
   这里只管开合状态，**不写死断点/宽度** —— 否则「什么时候该折叠」
   会同时存在 CSS 与 JS 两处判断，迟早不一致。
   ========================================================================== */

/**
 * 取某个面板的**纯文字**名称（用于移动端顶栏）。
 *
 * 为什么不用 `el.textContent`：导航项里可能夹着角标数字
 * （「积分到期」右边有个待处理数），textContent 会把数字一起读进来，
 * 顶栏就显示成「积分到期 3」。这里只取**第一个文本节点**。
 */
function _sideTabLabel(name) {
  const el = document.querySelector(`.side-item[data-tab="${name}"]`);
  if (!el) return name;
  for (const node of el.childNodes) {
    if (node.nodeType === Node.TEXT_NODE) {
      const t = (node.textContent || "").trim();
      if (t) return t;
    }
  }
  return name;
}
function toggleSideMenu(ev) {
  if (ev) ev.stopPropagation();
  const shell = document.querySelector(".app-shell");
  const aside = $("#appSide");
  const btn = $("#sideToggle");
  if (!shell || !aside) return;
  const open = !aside.classList.contains("open");
  aside.classList.toggle("open", open);
  shell.classList.toggle("menu-open", open);
  if (btn) btn.setAttribute("aria-expanded", open ? "true" : "false");
}

function closeSideMenu() {
  const shell = document.querySelector(".app-shell");
  const aside = $("#appSide");
  const btn = $("#sideToggle");
  if (aside) aside.classList.remove("open");
  if (shell) shell.classList.remove("menu-open");
  if (btn) btn.setAttribute("aria-expanded", "false");
}

// 顶栏吸顶偏移：移动端（<=900px）侧栏条本身固定在视口顶部，顶栏需紧贴其下，
// 否则会被侧栏盖住一截。把侧栏实际高度同步到 --app-side-h，供 desktop.css 使用。
(function syncTopbarOffset(){
  const side = document.getElementById("appSide");
  if (!side) return;
  const compact = window.matchMedia("(max-width:900px)");
  const apply = () => {
    const h = compact.matches ? side.offsetHeight : 0;
    document.documentElement.style.setProperty("--app-side-h", h + "px");
  };
  if (window.ResizeObserver) new ResizeObserver(apply).observe(side);
  window.addEventListener("resize", apply);
  compact.addEventListener?.("change", apply);
  apply();
})();

// 导航项：带 data-tab 的是面板切换（「退出登录」没有 data-tab，走自己的 onclick）。
// 用 data-tab 存在性判断，比维护类名白名单更不容易漏。
document.querySelectorAll(".side-item").forEach(b => {
  b.addEventListener("click", () => {
    if (b.dataset.tab) activateTab(b.dataset.tab);
    closeSideMenu();          // 点任意项后都收起抽屉
  });
});

// 前进/后退（含手改地址栏后回车）时同步面板。replaceState 不产生历史项，
// 所以这只在用户真的跨页面前进/后退时触发。
window.addEventListener("popstate", () => activateTab(_tabFromUrl(), { updateUrl: false }));

// 窄→宽切换时清掉抽屉状态：从手机转到桌面后若还留着 open/menu-open，
// 桌面侧栏会带上移动端的展开态（遮罩也可能残留）。
window.addEventListener("resize", () => {
  if (window.innerWidth > 900) closeSideMenu();
});

// Esc 关闭抽屉（与关闭弹窗同键，行为一致）
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") closeSideMenu();
});

function esc(s){ return (s==null?"":String(s)).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c])); }
function card(t, v, ic, col) {
  return `<div class="card p-4"><div class="text-slate-400 text-xs">${t}</div>
    <div class="mt-1 flex items-center gap-2"><i class="fa-solid ${ic} ${col}"></i><span class="text-2xl font-bold">${v}</span></div></div>`;
}
function badge(st) {
  const m = st === "active" ? ["bg-emerald-100 text-emerald-700","正常"] : ["bg-slate-100 text-slate-500","禁用"];
  return `<span class="badge ${m[0]}">${m[1]}</span>`;
}

/* ==========================================================================
   新版视觉组件（借鉴 workbuddy-switch 的设计系统）
   --------------------------------------------------------------------------
   旧函数 card()/badge() 保留不动：它们被十几处调用，逐个改的风险远大于收益。
   新面板与重点区域统一用下面这几个，视觉上更接近参考项目：
     * 数值等宽对齐（tabular-nums）—— 表格里数字不等宽会显得很廉价
     * 语义色只用三档：橙=7 天内到期、红=已到期、灰=长期有效
     * 卡片只用极淡的 slate 双层阴影，靠边框分隔而不是靠投影
   ========================================================================== */

/** 指标卡：大号等宽数值 + 小号标签，支持 brand/warn/danger 状态色。 */
function statCard(label, value, opts) {
  opts = opts || {};
  const cls = opts.tone ? ` is-${opts.tone}` : "";
  const icon = opts.icon ? `<i class="fa-solid ${opts.icon} ${opts.iconColor || ''}"></i>` : "";
  const sub = opts.sub ? `<div class="stat-sub">${opts.sub}</div>` : "";
  return `<div class="stat${cls}">
    <div class="stat-label">${icon}${esc(label)}</div>
    <div class="stat-value">${value}</div>${sub}</div>`;
}

/**
 * 积分数值格式化。
 *
 * 分成两个函数，因为这两处的精度诉求**正好相反**：
 *
 *   `fmtCredit`      汇总/概览用 → **取整**。
 *       顶部卡片的 69475.00 看着又长又乱，末尾两位小数对「我还有多少积分」
 *       这个判断毫无信息量（对比 118030 的总额度，小数只是噪音）。
 *
 *   `fmtCreditExact` 单个积分包用 → 保留小数。
 *       包级别的 459.49 / 459 是真实差异（一个包用到只剩 0.49），
 *       抹成整数会让「这个包还剩多少」失真，对账时对不上。
 */
function fmtCredit(n) {
  return String(Math.round(Number(n) || 0));
}

/** 单个积分包的精确保留（最多两位小数，整数不补 .00）。 */
function fmtCreditExact(n) {
  n = Number(n) || 0;
  return Number.isInteger(n) ? String(n) : n.toFixed(2);
}

/**
 * 到期徽标。三档语义色与参考项目一致（那边 expiryClass 用
 * orange-600 / destructive / muted）：橙=7 天内、红=已到期、灰=长期有效。
 * 「7 天内」用橙色而不是黄色，是因为它与「一般警告」不是一回事 ——
 * 黄色在整套配色里已经用于「注意」，用它会稀释紧迫感。
 */
function expiryBadge(daysLeft, expired, expiringSoon) {
  if (expired) return `<span class="exp-badge dead"><i class="fa-solid fa-circle-exclamation"></i>已到期</span>`;
  if (daysLeft == null) return `<span class="exp-badge ever">长期有效</span>`;
  const txt = daysLeft < 1 ? `${Math.max(1, Math.round(daysLeft * 24))} 小时内`
                           : `${Math.floor(daysLeft)} 天后`;
  return `<span class="exp-badge ${expiringSoon ? 'soon' : 'ever'}">${
    expiringSoon ? '<i class="fa-solid fa-fire"></i>' : ''}${txt}</span>`;
}

/**
 * 积分明细弹窗里的单行（比 pkgRowHtml 多显示总量与已用量）。
 * 抽成独立函数是为了让「仍有剩余」与「已用完」两组共用同一份渲染 ——
 * 两处各写一遍很容易在改动时只改一处，出现同一种包两种样式的割裂。
 */
function pkgDetailRow(p) {
  const low = Number(p.remaining) <= 0;
  const color = p.expired ? 'var(--danger)' : (p.expiringSoon ? 'var(--warn)' : 'var(--fg-muted)');
  const dateTxt = p.expired ? "已到期"
    : (p.expireDate && p.expireDate !== "长期有效" ? p.expireDate + " 到期" : p.expireLabel);
  return `<div class="pkg-row"${low ? ' style="opacity:.55"' : ''}>
    <div class="pkg-line">
      <span class="pkg-amt">${fmtCreditExact(p.remaining)}</span>
      <span class="truncate" style="color:var(--fg-muted)">
        ${esc(p.displayName || "积分包")}
        <span style="color:var(--fg-subtle)">/ ${fmtCreditExact(p.total)} · 已用 ${fmtCreditExact(p.used)}</span>${
          low ? '<span style="color:var(--fg-subtle)"> · 已用完</span>' : ""}</span>
      <span class="tnum" style="color:${color};font-weight:${p.expiringSoon || p.expired ? 600 : 400}">
        ${esc(dateTxt)}</span>
    </div>
    <div class="pkg-track"><i class="${p.expired ? 'dead' : (p.expiringSoon ? 'soon' : '')}"
      style="width:${p.total > 0 ? Math.min(100, Math.max(0, p.remaining / p.total * 100)) : 0}%"></i></div>
  </div>`;
}

/**
 * 单个积分包明细行（紧凑版：数量 chip + 包名 + 到期日 + 细进度条）。
 *
 * 结构本身就是参考项目 account-card.tsx 里 CreditResourceRow 的形态。
 * 这个布局比「一张多列表格」信息密度更高，也更容易一眼看出「哪个包快没了」。
 */
function pkgRowHtml(p, opts) {
  opts = opts || {};
  const remaining = Number(p.remaining || 0);
  const total = Number(p.total || 0);
  const ratio = total > 0 ? Math.min(100, Math.max(0, remaining / total * 100)) : 0;
  const tone = p.expired ? "dead" : (p.expiring_soon ? "soon" : "");
  const showAccount = opts.showAccount !== false && p.account_name;
  const dateTxt = p.expired ? "已到期" : (p.expire_date || "长期");
  const color = p.expired ? 'var(--danger)' : (p.expiring_soon ? 'var(--warn)' : 'var(--fg-muted)');
  // 提示统一走系统的 actionTooltip：原生 title 要悬停一两秒才出、样式不受控，
  // 而这一行本来就是「一眼看清这个包还剩多少、什么时候作废」。
  return `<div class="pkg-row" data-tooltip="${esc(p.display_name || '积分包')}"
    data-tooltip-description="${esc('剩余 ' + remaining + ' / ' + total + ' · ' + (p.expire_label || '长期有效'))}">
    <div class="pkg-line">
      <span class="pkg-amt">${fmtCreditExact(remaining)}</span>
      <span class="truncate" style="color:var(--fg-muted)">${esc(p.display_name || "积分包")}${
        showAccount ? ` <span style="color:var(--fg-subtle)">· ${esc(p.account_name)}</span>` : ""}</span>
      <span class="tnum" style="color:${color};font-weight:${p.expiring_soon || p.expired ? 600 : 400}">${esc(dateTxt)}</span>
    </div>
    <div class="pkg-track"><i class="${tone}" style="width:${ratio}%"></i></div>
  </div>`;
}

/* 列表分页大小。
 * 从 10 提到 20：账号表改成紧凑行（142px → ~44px）之后，一页 10 条
 * 显得太碎（翻页比滚动还频繁）。20 条在一屏内用内部滚动就能扫完。 */
const PS = 20;
let _accData = [], _keyData = [], _modelData = [];
/* 账号列表的 summary（含到期汇总）。积分到期面板直接复用它，
 * 避免为「侧栏角标 / 概览卡」再打一次接口。 */
let _accSummary = null;
/* 积分到期面板的最近一次数据。
 * 声明必须放在**使用它的函数之前**（这里是 refreshAcc）：
 * `let` 在声明语句执行前处于 TDZ，声明靠后会让先调用的函数抛
 * 「Cannot access before initialization」—— 同 _usageOpts 那条注释的坑。 */
let _creditStats = null;
let _creditSyncing = false;
/* 按 id 取账号（用于弹窗标题等展示，避免调用方重复传名称） */
function accById(id) { return _accData.find(a => a.id === id); }
let _accTerm = "", _keyTerm = "", _modelTerm = "";
let _modelPage = 1;  // 模型配置当前页：跨操作与浏览器刷新保持
// 模型列表排序：'default'(按 id) | 'mult_asc' | 'mult_desc'
let _modelSort = "default";
function pagerHtml(total, page, totalPages, fn) {
  if (totalPages <= 1) return `<span class="text-slate-400">共 ${total} 条</span>`;
  return `<span>共 ${total} 条 · 第 ${page}/${totalPages} 页</span>
    <span class="flex gap-1">
      <button class="pg-btn px-2 py-1 rounded border text-xs ${page<=1?'opacity-40 pointer-events-none':''} hover:bg-slate-50" onclick="${fn}(${page-1})"><i class="fa-solid fa-chevron-left"></i></button>
      <button class="pg-btn px-2 py-1 rounded border text-xs ${page>=totalPages?'opacity-40 pointer-events-none':''} hover:bg-slate-50" onclick="${fn}(${page+1})"><i class="fa-solid fa-chevron-right"></i></button>
    </span>`;
}
