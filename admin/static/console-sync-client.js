/* ==================== 线上同步设置 ==================== */
function toggleSecret(){ const i=$("#syncSecret"); if(i) i.type = i.type==="password"?"text":"password"; }
async function loadSyncConfig(){
  const r = await api("/api/sync/config"); if(!r.ok) return; const d = await r.json();
  if($("#syncUrl")) $("#syncUrl").value = d.remote_url || "";
  if($("#syncSecret")) $("#syncSecret").value = d.secret || "";
  $("#syncStatus").innerHTML = `当前：远程 URL ${d.remote_url ? '<span class="text-emerald-600">已配置</span>' : '<span class="text-slate-400">未配置</span>'} · 密钥 ${d.secret ? '已生成'+(d.is_auto_generated?'（基于本机特征自动生成）':'（自定义）') : '<span class="text-slate-400">未设置</span>'}<span id="syncDirty" class="ml-2 text-amber-500 hidden">· <i class="fa-solid fa-circle-exclamation"></i> 有未保存改动</span>`;
  _bindSyncDirty();
}
async function saveSyncConfig(){
  const body = { remote_url: $("#syncUrl").value.trim(), secret: $("#syncSecret").value };
  const r = await api("/api/sync/config",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
  toast(r.ok?"已保存同步配置":"保存失败", r.ok?"ok":"err");
  if(r.ok){
    _syncMarkClean();
    loadSyncConfig();
  }
}
function _syncMarkDirty(){
  // 用户改了表单里任意字段 -> 露出「有未保存改动」标记
  $("#syncDirty")?.classList.remove("hidden");
}
function _syncMarkClean(){
  $("#syncDirty")?.classList.add("hidden");
}
function _bindSyncDirty(){
  const u=$("#syncUrl"), s=$("#syncSecret");
  if(u && !u.dataset.syncDirtyBound){ u.addEventListener("input", _syncMarkDirty); u.dataset.syncDirtyBound="1"; }
  if(s && !s.dataset.syncDirtyBound){ s.addEventListener("input", _syncMarkDirty); s.dataset.syncDirtyBound="1"; }
}
async function regenSecret(){
  if(!await uiConfirm({kind:"warn", danger:false, title:"重新生成同步密钥",
      message:"确认重新生成同步密钥？生成后需同步到线上实例才能继续接收。", okText:"重新生成"})) return;
  const secret = Array.from(crypto.getRandomValues(new Uint8Array(16))).map(b=>b.toString(16).padStart(2,"0")).join("");
  if($("#syncSecret")) $("#syncSecret").value = secret;
  toast("已生成新密钥，记得点「保存配置」");
}
async function pushToOnline(){
  if(!await uiConfirm({kind:"warn", danger:false, title:"推送到线上",
      message:"确认把本地账号与模型配置推送到配置的线上地址？", okText:"推送"})) return;
  toast("正在推送...","ok");
  try{
    // 把当前输入框里未保存的最新值先带过去，避免漏点「保存配置」导致 DB 没数据
    const body = {
      remote_url: $("#syncUrl").value.trim(),
      secret: $("#syncSecret").value,
    };
    const r = await api("/api/sync/push",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
    const d = await r.json();
    if(!r.ok){ $("#syncStatus").innerHTML = `<span class="text-red-500">推送失败: ${esc(d.detail||"")}</span>`; toast("推送失败","err"); return; }
    const rr = d.remote_result || {};
    const acc = (rr.accounts||{}); const md = (rr.models||{});
    const cp = rr.client_profile;
    // 客户端参数的应用结果（线上是否成功钉住同步过去的 UA/版本号）
    let cpTxt = "";
    if(cp && typeof cp === "object"){
      cpTxt = cp.applied
        ? ` · 客户端参数 <span class="text-emerald-600">已同步 ${(cp.fields||[]).length} 项</span>`
        : `<span class="text-amber-600"> · 客户端参数未同步${cp.errors?.length?"（"+esc(cp.errors.join("；"))+"）":""}</span>`;
    } else if(d.client_profile === false){
      cpTxt = ` · <span class="text-amber-600">客户端参数为空</span>`;
    }
    $("#syncStatus").innerHTML = `<span class="text-emerald-600">推送成功</span> · 账号 +${acc.added||0}/~${acc.updated||0} · 模型 +${md.added||0}/~${md.updated||0}${cpTxt}`;
    toast("已推送到线上");
    // 推送成功后清理脏标记，并刷新显示（DB 现在已与当前值一致）
    _syncMarkClean();
    loadSyncConfig();
  }catch(e){ toast("推送异常: "+e.message,"err"); }
}

/* ==================== 客户端参数（UA / 版本号 / 风控头） ====================
   这些值决定我们的出站请求「像不像官方客户端」。它们可以：
     1. 现场探测（本机装了 WorkBuddy 就能读到真实版本号/风控配置）
     2. 在后台手动改（改完立即生效，不必重启进程）
     3. 随「同步到线上」一起推给线上实例
   线上服务器没装客户端、探测不到东西，所以它必须用 saved 策略钉住同步过去的值。
*/
let _clientProfile = null;

// 输入框分组定义：键 -> [标签, 类型, 说明]
const _CP_FIELDS = [
  ["desktop_version", "桌面端版本", "text", "X-IDE-Version 与 UA 都用它"],
  ["cli_version",     "内嵌 CLI 版本", "text", "UA 第三段"],
  ["ide_name",        "IDE 名称", "text", "X-IDE-Name"],
  ["ide_type",        "IDE 类型", "text", "X-IDE-Type"],
  ["product",         "产品头(X-Product)", "text", "官方取部署形态 deploymentType（WorkBuddy 为 SaaS），不是产品名"],
  ["application_name", "UA 产品名", "text", "UA 前后两段（官方取 applicationName）"],
  ["turing_channel_id", "风控 channelId", "int", "天御 SDK 渠道号"],
  ["turing_product_name", "风控产品名", "text", "天御 SDK productName"],
  ["commit",          "commit", "text", "安装包提交号"],
  ["release_date_ms", "发布日期(ms)", "int", "安装包构建时间戳"],
];
const _CP_FP_FIELDS = [
  ["fp_product",   "指纹 product", "text", "遥测里的产品形态（官方为 SaaS），与请求头 X-Product 不同"],
  ["ext_name",     "扩展名", "text", "extName"],
  ["os",           "操作系统", "text", "官方 Windows 端为 win32"],
  ["arch",         "架构", "text", "x64 / arm64"],
  ["os_version",   "系统版本", "text", "osVersion"],
  ["cpu_cores",    "CPU 核数", "int", ""],
  ["memory_size",  "内存(GB)", "int", ""],
  ["timezone",     "时区", "text", ""],
  ["report_delay", "上报延迟(ms)", "int", ""],
];

function _cpInput(id, label, type, hint, val){
  const it = type === "int" ? "number" : "text";
  return `<label class="block mb-2">
      <span class="block text-xs text-slate-500 mb-1">${esc(label)}${hint?` <span class="text-slate-300">· ${esc(hint)}</span>`:""}</span>
      <input id="${id}" type="${it}" value="${val===undefined||val===null?"":esc(String(val))}"
             class="w-full border rounded-lg px-3 py-1.5 text-sm font-mono" />
    </label>`;
}

async function loadClientProfile(){
  const r = await api("/api/client-profile");
  if(!r.ok){
    // 404 = 运行中的后端还是旧代码（新增接口需重启服务）。
    // 静态页是即改即生效的，所以很容易出现「页面有新面板、接口还没有」的组合，
    // 这里明确提示，否则用户只会看到一个空白面板。
    if($("#clientHint")) $("#clientHint").innerHTML = r.status === 404
      ? `<span class="text-amber-600"><i class="fa-solid fa-triangle-exclamation mr-1"></i>后端尚未加载客户端参数接口（HTTP 404）。请重启服务后刷新本页。</span>`
      : `<span class="text-red-500">加载失败（HTTP ${r.status}）</span>`;
    return;
  }
  const d = await r.json(); _clientProfile = d;
  const eff = d.effective || {}, sav = d.saved || {}, det = d.detected || {};
  const src = d.sources || {};

  // 生效中的 UA
  if($("#clientUa")) $("#clientUa").textContent = eff.user_agent || "（未知）";

  // 提示条：说明当前策略与「本机是否装了客户端」
  const hasClient = !!d.has_client;
  const mode = d.source === "saved" ? "钉住已保存值" : "优先现场探测";
  if($("#clientHint")) $("#clientHint").innerHTML = `
    <div class="flex flex-wrap gap-x-6 gap-y-1">
      <span>取值策略：<b class="${d.source==="saved"?"text-amber-600":"text-emerald-600"}">${esc(mode)}</b></span>
      <span>本机客户端：${hasClient
        ? `<b class="text-emerald-600">已探测到</b>（${Object.keys(det).length} 项）`
        : `<b class="text-slate-400">未探测到</b>`}</span>
      <span>已保存字段：<b>${Object.keys(sav).length}</b></span>
    </div>
    <div class="mt-2 text-slate-400">${
      hasClient
        ? "本机装了客户端，现场探测会优先给出真实版本号；改动版本后无需重启进程即刻生效。"
        : "本机未探测到客户端（线上服务器属正常）。线上实例请用「钉住已保存值」，否则会退化成内置兜底版本号。"
    }</div>
    ${d.source!=="saved" && !hasClient
      ? `<div class="mt-1 text-amber-600"><i class="fa-solid fa-triangle-exclamation mr-1"></i>建议切换到「钉住已保存值」，否则本机探测不到时会用兜底值。</div>`
      : ""}`;

  // 字段：显示生效值，并在悬浮提示里标出来源
  const render = (defs, mount) => {
    const el = $(mount); if(!el) return;
    el.innerHTML = defs.map(([k,label,type,hint]) => {
      const v = eff[k] !== undefined ? eff[k] : "";
      const s = src[k] || "";
      const cls = s.startsWith("环境变量") ? "text-amber-600"
                : (s === "内置兜底" ? "text-slate-400"
                : (s === "已保存" ? "text-sky-600" : "text-emerald-600"));
      return `<div title="来源：${esc(s)}">${_cpInput("cp_"+k, label, type,
        (hint?hint+" · ":"") + s, v)}</div>`;
    }).join("");
  };
  render(_CP_FIELDS, "#clientFields");
  render(_CP_FP_FIELDS, "#clientFpFields");

  // 风控头：默认头 + 保存头 合并后的结果，可直接编辑
  const hs = eff.headers || {};
  const hEl = $("#clientHeaders");
  if(hEl){
    hEl.innerHTML = Object.keys(hs).sort().map((k,i) => `
      <div class="flex gap-2 mb-2 items-center cp-hrow">
        <input class="cp-hk w-1/3 border rounded-lg px-2 py-1 text-xs font-mono" value="${esc(k)}" />
        <input class="cp-hv flex-1 border rounded-lg px-2 py-1 text-xs font-mono" value="${esc(String(hs[k]))}" />
        <button onclick="this.parentNode.remove()" class="px-2 py-1 rounded border text-xs text-red-500" title="删除"><i class="fa-solid fa-xmark"></i></button>
      </div>`).join("") +
      `<button onclick="_cpAddHeader()" class="text-xs px-2 py-1 rounded border hover:bg-slate-50 mt-1"><i class="fa-solid fa-plus mr-1"></i>添加请求头</button>`;
  }

  // 来源表（排障）
  const sEl = $("#clientSources");
  if(sEl){
    sEl.innerHTML = Object.keys(src).sort()
      .map(k => `<div><span class="text-slate-400">${esc(k)}</span> <span class="${String(src[k]).startsWith("环境变量")?"text-amber-600":"text-slate-600"}">${esc(src[k])}</span></div>`)
      .join("");
  }
}

function _cpAddHeader(){
  const el = $("#clientHeaders"); if(!el) return;
  const row = document.createElement("div");
  row.className = "flex gap-2 mb-2 items-center cp-hrow";
  row.innerHTML = `<input class="cp-hk w-1/3 border rounded-lg px-2 py-1 text-xs font-mono" placeholder="Header-Name" />
    <input class="cp-hv flex-1 border rounded-lg px-2 py-1 text-xs font-mono" placeholder="值" />
    <button onclick="this.parentNode.remove()" class="px-2 py-1 rounded border text-xs text-red-500"><i class="fa-solid fa-xmark"></i></button>`;
  el.insertBefore(row, el.lastElementChild);
  row.querySelector(".cp-hk").focus();
}

function _cpCollect(){
  const p = {};
  _CP_FIELDS.concat(_CP_FP_FIELDS).forEach(([k,,type]) => {
    const el = $("#cp_"+k); if(!el) return;
    const raw = (el.value||"").trim();
    if(raw === "") return;                 // 留空 = 不改这一项
    p[k] = type === "int" ? (parseInt(raw,10) || 0) : raw;
  });
  const hs = {};
  document.querySelectorAll("#clientHeaders .cp-hrow").forEach(row => {
    const k = row.querySelector(".cp-hk").value.trim();
    const v = row.querySelector(".cp-hv").value.trim();
    if(k) hs[k] = v;
  });
  if(Object.keys(hs).length) p.headers = hs;
  return p;
}

async function saveClientProfile(){
  const profile = _cpCollect();
  if(!Object.keys(profile).length){ toast("没有要保存的改动","err"); return; }
  const r = await api("/api/client-profile",{method:"PUT",
    headers:{"Content-Type":"application/json"},
    body:JSON.stringify({profile, merge:true})});
  const d = await r.json().catch(()=>({}));
  if(!r.ok){ toast("保存失败: "+(d.detail||""),"err"); return; }
  toast("已保存，新值立即生效");
  if(d.errors?.length) console.warn("客户端参数提示:", d.errors);
  loadClientProfile();
}

async function resetClientProfile(){
  if(!await uiConfirm({kind:"warn", danger:true, title:"重置客户端参数",
      message:"清空后台保存的值，回到「优先现场探测 + 内置兜底」。确认重置？", okText:"重置"})) return;
  const r = await api("/api/client-profile/reset",{method:"POST"});
  if(r.ok){ toast("已重置"); loadClientProfile(); } else toast("重置失败","err");
}

async function detectClient(){
  toast("正在探测本机客户端...","ok");
  const r = await api("/api/client-profile/detect",{method:"POST"});
  const d = await r.json().catch(()=>({}));
  if(!r.ok){ toast("探测失败","err"); return; }
  const det = d.detected || {};
  const n = Object.keys(det).length;
  const el = $("#clientStatus");
  if(el){
    el.innerHTML = n
      ? `<span class="text-emerald-600">探测到 ${n} 项</span>：<code class="text-xs">${esc(JSON.stringify(det))}</code>
         <div class="text-xs text-slate-400 mt-1">点「保存」可把探测结果钉住（线上同步时会带过去）。</div>`
      : `<span class="text-amber-600">未探测到本机客户端</span>：${esc(d.message||"")}`;
  }
  // 探测到就把值填进表单，方便一键保存
  if(n){
    _CP_FIELDS.forEach(([k]) => {
      const inp = $("#cp_"+k);
      if(inp && det[k] !== undefined) inp.value = det[k];
    });
  }
  toast(n ? `探测到 ${n} 项` : "未探测到本机客户端", n ? "ok" : "err");
}

async function toggleClientSource(){
  const cur = _clientProfile?.source || "auto";
  const next = cur === "saved" ? "auto" : "saved";
  const isSaved = next === "saved";
  if(!await uiConfirm({kind:"warn", danger:false,
      title:isSaved?"切换为「钉住已保存值」":"切换为「优先现场探测」",
      message:isSaved
        ? "保存的值将优先于现场探测。线上实例应选这个（它探测不到客户端）。"
        : "现场探测的值将优先于保存值。本机装了客户端时用它，版本升级后会自动跟上。",
      okText:"切换"})) return;
  const r = await api("/api/client-profile",{method:"PUT",
    headers:{"Content-Type":"application/json"},
    body:JSON.stringify({profile:{}, source:next, merge:true})});
  if(r.ok){ toast("已切换为 "+(isSaved?"钉住已保存值":"优先现场探测")); loadClientProfile(); }
  else toast("切换失败","err");
}

/* ==================== 逆向产物（开发/测试工具） ====================
   从本机客户端 app.asar 解出源码。全量实测 2242 个文件 / 225MB / 约 14 秒，
   所以走后台任务 + 轮询进度，避免请求挂死、界面「点了没反应」。
   生产环境用 ADMIN_DEV_TOOLS=0 整体关闭（接口 404，本区域自动隐藏）。
*/
let _unpackTimer = null;
let _appSource = null;

function _fmtBytes(n){
  n = Number(n)||0;
  if(n < 1024) return n + " B";
  if(n < 1024*1024) return (n/1024).toFixed(1) + " KB";
  if(n < 1024*1024*1024) return (n/1024/1024).toFixed(1) + " MB";
  return (n/1024/1024/1024).toFixed(2) + " GB";
}
function _fmtTime(ts){
  if(!ts) return "—";
  try { return new Date(ts*1000).toLocaleString(); } catch(e){ return "—"; }
}

async function loadAppSource(){
  const r = await api("/api/app-source/status");
  if(!r.ok){
    // 404 = 该功能被 ADMIN_DEV_TOOLS=0 关闭；整块隐藏，不给用户看死按钮
    if(r.status === 404){ $("#appSourceBlock")?.classList.add("hidden"); return; }
    if($("#appSourceStatus")) $("#appSourceStatus").innerHTML =
      `<span class="text-red-500">加载失败（HTTP ${r.status}）</span>`;
    return;
  }
  const d = await r.json();
  if(!d.dev_tools){ $("#appSourceBlock")?.classList.add("hidden"); return; }
  $("#appSourceBlock")?.classList.remove("hidden");
  _appSource = d;

  const st = d.source_stat || {};
  if($("#installDirInput")) $("#installDirInput").value = d.install_dir || "";
  if($("#sourceDirInput")) $("#sourceDirInput").value = d.source_dir || "";

  const ok = !!d.install_dir;
  $("#appSourceStatus").innerHTML = `
    <div class="grid md:grid-cols-2 gap-x-6 gap-y-1">
      <div>安装目录：${ok
        ? `<b class="text-emerald-600">${esc(d.install_dir)}</b>`
        : `<b class="text-amber-600">未找到</b>`}</div>
      <div>app.asar：${d.asar
        ? `<span class="text-slate-600">${_fmtBytes(d.asar_size)}</span>`
        : `<span class="text-slate-400">无</span>`}</div>
      <div>产物目录：<span class="text-slate-600">${esc(d.source_dir||"")}</span></div>
      <div>产物状态：${st.files
        ? `<b class="text-emerald-600">已产出</b> · ${st.files} 个文件 · ${_fmtBytes(st.bytes)}
           ${st.extracted_at?` · ${_fmtTime(st.extracted_at)}`:""}`
        : `<span class="text-slate-400">尚未产出</span>`}</div>
    </div>
    <div class="mt-1 text-slate-400">
      路径来源 — 安装目录：${esc(d.paths_config?.sources?.install_dir||"—")}
      · 产物目录：${esc(d.paths_config?.sources?.source_dir||"—")}
      · 解包环境：Python ${esc(d.python||"")}${d.node?` / Node ${esc(d.node)}（非必需）`:""}
    </div>
    ${!ok ? `<div class="mt-1 text-amber-600"><i class="fa-solid fa-triangle-exclamation mr-1"></i>
      未找到客户端安装目录。请在下方手动填入安装路径（例如 D:\\WorkBuddy），
      或把安装盘符加进 <code>WORKBUDDY_DRIVES</code>。</div>` : ""}`;

  if(st.files) $("#unpackBtn").innerHTML = '<i class="fa-solid fa-rotate mr-1"></i>补齐产物';
  else $("#unpackBtn").innerHTML = '<i class="fa-solid fa-box-open mr-1"></i>一键拆包';
}

async function detectInstall(){
  toast("正在扫描本机安装目录...","ok");
  const r = await api("/api/app-source/detect",{method:"POST"});
  const d = await r.json().catch(()=>({}));
  if(!r.ok){ toast("扫描失败","err"); return; }
  await loadAppSource();
  toast(d.install_dir ? "已找到安装目录" : "未找到安装目录，请手动指定",
        d.install_dir ? "ok" : "err");
}

async function locateInstall(){
  const v = ($("#installDirInput")?.value || "").trim();
  if(!v){ toast("请先填写安装目录","err"); return; }
  const r = await api("/api/app-source/locate",{method:"POST",
    headers:{"Content-Type":"application/json"},
    body:JSON.stringify({install_dir:v, save:true})});
  const d = await r.json().catch(()=>({}));
  if(!r.ok){ toast("校验失败: "+(d.detail||""),"err"); $("#appSourceMsg").innerHTML =
    `<span class="text-red-500">${esc(d.detail||"")}</span>`; return; }
  // 回填规范化后的路径：用户填的是 resources/ 或 app.asar 时能看到被纠正成什么
  const v2 = d.validated || {};
  $("#appSourceMsg").innerHTML = `<span class="text-emerald-600">已保存并立即生效</span>
    <div class="text-xs text-slate-400 mt-1">安装目录规范化为 <code>${esc(v2.install_dir||"")}</code>
    （你填的是 <code>${esc(v2.input||"")}</code>）</div>`;
  toast("安装目录已更新");
  await loadAppSource();
}

async function locateSourceDir(){
  const v = ($("#sourceDirInput")?.value || "").trim();
  if(!v){ toast("请填写产物输出目录","err"); return; }
  const r = await api("/api/app-source/locate",{method:"POST",
    headers:{"Content-Type":"application/json"},
    body:JSON.stringify({source_dir:v, save:true})});
  const d = await r.json().catch(()=>({}));
  if(!r.ok){ toast("设置失败: "+(d.detail||""),"err"); return; }
  toast("输出目录已更新");
  await loadAppSource();
}

async function unpackPlan(){
  const r = await api("/api/app-source/unpack/plan",{method:"POST"});
  const d = await r.json().catch(()=>({}));
  if(!r.ok){ toast("预检失败: "+(d.detail||""),"err"); return; }
  const p = d.plan||{}, e = d.existing||{};
  $("#appSourceMsg").innerHTML = `
    <div class="card p-3 bg-slate-50">
      <div class="text-xs">本次将处理 <b>${p.files||0}</b> 个文件、约 <b>${_fmtBytes(p.bytes)}</b>；
        其中 <b>${p.unpacked||0}</b> 个来自 <code>app.asar.unpacked</code>。</div>
      <div class="text-xs mt-1">输出到 <code>${esc(d.dest||"")}</code></div>
      ${e.files ? `<div class="text-xs mt-1 text-slate-400">已存在 ${e.files} 个文件（${_fmtBytes(e.bytes)}），
        拆包会<b>跳过已存在文件</b>、只补缺失的。</div>` : ""}
      ${p.missing ? `<div class="text-xs mt-1 text-amber-600">${p.missing} 个 unpacked 文件在磁盘上缺失，无法抽取。</div>` : ""}
    </div>`;
  // 顺带把预检结果作为确认框内容，让用户对「写 225MB」有预期
  if(await uiConfirm({kind:"info", danger:false, title:"确认拆包",
      message:`将写入约 ${_fmtBytes(p.bytes)}（${p.files} 个文件）到\n${d.dest}\n\n已存在的文件会被跳过。继续？`,
      okText:"开始拆包"})){
    doUnpack();
  }
}

async function doUnpack(){
  const btn = $("#unpackBtn");
  if(btn) btn.disabled = true;
  const r = await api("/api/app-source/unpack",{method:"POST",
    headers:{"Content-Type":"application/json"}, body:JSON.stringify({})});
  const d = await r.json().catch(()=>({}));
  if(!r.ok){
    if(btn) btn.disabled = false;
    toast("拆包失败: "+(d.detail||""),"err"); return;
  }
  if(d.already_running) toast("已有拆包任务在运行");
  else toast("已开始拆包");
  $("#unpackProgress")?.classList.remove("hidden");
  _pollUnpack();
}

function _pollUnpack(){
  if(_unpackTimer) clearInterval(_unpackTimer);
  const tick = async () => {
    const r = await api("/api/app-source/unpack/progress");
    if(!r.ok) return;
    const d = await r.json();
    if(!d.exists){ _stopUnpackPoll(); return; }
    const pct = d.total ? Math.floor((d.done||0)/d.total*100) : 0;
    if($("#unpackBar")) $("#unpackBar").style.width = pct + "%";
    if($("#unpackPct")) $("#unpackPct").textContent = pct + "%";
    if($("#unpackPhase")) $("#unpackPhase").textContent =
      d.status === "running" ? (d.phase||"进行中") : (d.status === "finished" ? "完成" : "失败");
    if($("#unpackDetail")) $("#unpackDetail").textContent =
      `${d.done||0}/${d.total||0}  ${d.current||""}`;

    if(d.status !== "running"){
      _stopUnpackPoll();
      const btn = $("#unpackBtn"); if(btn) btn.disabled = false;
      const res = d.result || {};
      if(d.status === "failed"){
        toast("拆包失败","err");
        $("#appSourceMsg").innerHTML = `<span class="text-red-500">失败：${esc(d.error||"")}</span>`;
      } else {
        toast("拆包完成");
        $("#appSourceMsg").innerHTML = `<span class="text-emerald-600">拆包完成</span>
          <div class="text-xs text-slate-400 mt-1">
            新增 ${res.written||0} 个文件（${_fmtBytes(res.bytes)}）·
            跳过已存在 ${res.skipped_exists||0} 个 ·
            缺失 ${res.skipped_missing||0} 个
            ${res.dest?`<br>输出目录：<code>${esc(res.dest)}</code>`:""}
          </div>`;
      }
      await loadAppSource();
    }
  };
  tick();
  _unpackTimer = setInterval(tick, 700);
}
function _stopUnpackPoll(){
  if(_unpackTimer){ clearInterval(_unpackTimer); _unpackTimer = null; }
}

async function removeSource(){
  if(!await uiConfirm({kind:"warn", danger:true, title:"删除逆向产物",
      message:"删除已解出的源码目录？只删本工具产出的那个目录（不含 .extracted 标记或名字不是 app_source 时会拒绝）。",
      okText:"删除"})) return;
  const r = await api("/api/app-source/remove",{method:"POST"});
  const d = await r.json().catch(()=>({}));
  if(!r.ok){ toast("删除失败: "+(d.detail||""),"err"); return; }
  toast(d.removed ? "已删除" : "目录不存在");
  $("#srcSearchResult").innerHTML = "";
  await loadAppSource();
}

async function searchSource(){
  const q = ($("#srcSearchInput")?.value || "").trim();
  if(!q){ toast("请输入关键字","err"); return; }
  const el = $("#srcSearchResult");
  el.innerHTML = '<span class="text-slate-400">检索中...</span>';
  const r = await api(`/api/app-source/search?q=${encodeURIComponent(q)}&limit=50`);
  const d = await r.json().catch(()=>({}));
  if(!r.ok){ el.innerHTML = `<span class="text-red-500">${esc(d.detail||"检索失败")}</span>`; return; }
  if(!d.ok){ el.innerHTML = `<span class="text-amber-600">${esc(d.reason||"")}</span>`; return; }
  if(!d.hits?.length){
    el.innerHTML = `<span class="text-slate-400">未找到「${esc(q)}」（已扫描 ${d.scanned||0} 个文件）</span>`;
    return;
  }
  el.innerHTML = `<div class="text-slate-400 mb-1">${d.hits.length} 处命中（已扫描 ${d.scanned} 个文件）</div>` +
    d.hits.map(h => `<div class="mb-1 border-b border-slate-100 pb-1">
        <span class="text-sky-600">${esc(h.file)}:${h.line}</span>
        <div class="text-slate-500 break-all">${esc(h.text)}</div>
      </div>`).join("");
}

/* ==================== WebDAV 多设备同步（默认推荐坚果云） ==================== */
function fillJianguoyun(){
  if($("#wdUrl") && (!$("#wdUrl").value.trim())) $("#wdUrl").value = "https://dav.jianguoyun.com/dav/";
  if($("#wdDir") && !$("#wdDir").value.trim()) $("#wdDir").value = "/workbuddy2api";
  $("#wdUser")?.focus();
  toast("已填入坚果云 WebDAV 地址；账号填坚果云邮箱，密码填应用密码");
}
async function loadWebdavConfig(){
  const r = await api("/api/sync/webdav/config"); if(!r.ok) return;
  const d = await r.json();
  if($("#wdUrl")) $("#wdUrl").value = d.url || "";
  if($("#wdUser")) $("#wdUser").value = d.username || "";
  if($("#wdPass")) $("#wdPass").value = d.password || "";
  if($("#wdDir")) $("#wdDir").value = d.dir || "/workbuddy2api";
  if($("#wdStatus")) $("#wdStatus").innerHTML = `当前：${d.configured
    ? '<span class="text-emerald-600">已配置</span>' : '<span class="text-slate-400">未配置</span>'}
    · 文件：<code>${esc((d.dir || "/workbuddy2api").replace(/\/+$/,""))}/workbuddy2api-sync.enc</code>`;
}
async function saveWebdavConfig(){
  const body = { url:$("#wdUrl").value.trim(), username:$("#wdUser").value.trim(),
    password:$("#wdPass").value, dir:$("#wdDir").value.trim() || "/workbuddy2api" };
  const r = await api("/api/sync/webdav/config",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
  const d = await r.json().catch(()=>({}));
  if(!r.ok){ toast((d.detail && (d.detail.message || d.detail)) || "保存失败","err"); return; }
  toast("WebDAV 配置已保存"); loadWebdavConfig();
}
async function webdavAction(path, label, confirmText){
  if(confirmText && !await uiConfirm({kind:"warn", danger:false, title:label, message:confirmText, okText:label})) return;
  toast("正在" + label + "...","ok");
  const r = await api("/api/sync/webdav/" + path,{method:"POST"});
  const d = await r.json().catch(()=>({}));
  if(!r.ok){
    const msg = (d.detail && (d.detail.message || d.detail)) || (label + "失败");
    if($("#wdStatus")) $("#wdStatus").innerHTML = `<span class="text-red-500">${esc(String(msg))}</span>`;
    toast(String(msg),"err"); return;
  }
  let text = "";
  if(path === "test") text = "连接正常，目录已就绪";
  else if(path === "push") text = `上传成功（${d.accounts||0} 个账号 / ${d.models||0} 个模型 / ${d.keys||0} 个 Key）`;
  else if(path === "pull") text = d.empty ? "云端暂无同步文件" : `已合并云端数据：账号 +${d.accounts||0} / 模型 +${d.models||0} / 分组 +${d.groups||0} / Key +${d.keys||0}`;
  else text = `双向同步完成：账号 +${d.accounts||0} / 模型 +${d.models||0} / 分组 +${d.groups||0} / Key +${d.keys||0}`;
  if($("#wdStatus")) $("#wdStatus").innerHTML = `<span class="text-emerald-600">${esc(text)}</span>`;
  toast(text);
  if(path !== "test"){
    try{ loadAccounts?.(); loadModels?.(); loadKeys?.(); loadSyncConfig(); }catch(_){}
  }
}

/* ==================== 无 API Key 本地访问 ==================== */
async function loadNoKeySetting(){
  const r = await api("/api/maintenance/no-key"); if(!r.ok) return;
  const d = await r.json();
  if($("#noKeyToggle")) $("#noKeyToggle").checked = !!d.enabled;
  if($("#noKeyStatus")) $("#noKeyStatus").innerHTML = d.enabled
    ? '<span class="text-emerald-600">已开启</span>：/v1/models 与对话接口不携带 Key 也可直接访问。'
    : '<span class="text-slate-400">已关闭</span>：/v1/* 必须提供有效 API Key。';
}
async function saveNoKeySetting(enabled){
  const r = await api("/api/maintenance/no-key",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({enabled:!!enabled})});
  const d = await r.json().catch(()=>({}));
  if(!r.ok){ toast((d.detail && (d.detail.message || d.detail)) || "保存失败","err"); loadNoKeySetting(); return; }
  toast(enabled ? "已允许无 Key 访问" : "已关闭无 Key 访问");
  loadNoKeySetting();
}
