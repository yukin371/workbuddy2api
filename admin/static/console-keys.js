/* ==========================================================================
   账号导出
   --------------------------------------------------------------------------
   单账号为官方加密 .info，批量为加密凭证集合或明文备份。
   ========================================================================== */

/** 触发浏览器下载一个文本文件。 */
async function downloadText(filename, text, mime = "application/json") {
  if(window.WBMobile?.saveText) return WBMobile.saveText(filename, text, mime);
  if(window.pywebview?.api?.save_text) {
    const result = await pywebview.api.save_text(filename, text, mime);
    if (!result?.ok) throw new Error(result?.cancelled ? '已取消保存' : result?.error || '文件未保存');
    return;
  }
  if (window.pywebview?.api || document.documentElement.classList.contains('native-window'))
    throw new Error('当前安装包缺少文件保存功能，请更新 EXE');
  const blob = new Blob([text], { type: mime + ";charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = filename;
  document.body.appendChild(a); a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** 导出时间戳，形如 20260914-1530。 */
function exportStamp() {
  const d = new Date(), p = n => String(n).padStart(2, "0");
  return `${d.getFullYear()}${p(d.getMonth()+1)}${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}`;
}

function openExport() {
  const list = _accData || [];
  const act = list.filter(a => a.status === "active").length;
  openModal(`
    <h3 class="font-bold mb-3"><i class="fa-solid fa-file-export mr-1 text-sky-600"></i> 批量导出账号</h3>
    <div class="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800 mb-3">
      <i class="fa-solid fa-triangle-exclamation mr-1"></i>
      导出内容包含登录 token，等同账号凭据，请勿外传或提交到代码仓库。
    </div>
    <label class="block text-sm mb-3">导出格式
      <select id="expFormat" class="w-full border rounded-lg px-3 py-2 mt-2">
        ${window.WBMobile ? '' : '<option value="client">官方新版加密凭证集（.jsonl）</option>'}
        <option value="backup">系统明文备份（.jsonl）</option>
      </select>
    </label>
    <label class="flex items-center gap-2 text-sm mb-3">
      <input id="expIncludeDisabled" type="checkbox" class="rounded" />
      包含已禁用的账号
    </label>
    <div class="text-sm text-slate-600 mb-3">
      当前账号 <b>${list.length}</b> 个，其中可用 <b>${act}</b> 个
    </div>
    <div class="flex justify-between gap-2 mt-4">
      <button onclick="copyExport()" class="px-3 py-1.5 rounded-lg border text-sm"><i class="fa-solid fa-copy mr-1"></i>复制到剪贴板</button>
      <div class="flex gap-2">
        <button onclick="closeModal()" class="px-3 py-1.5 rounded-lg border text-sm">取消</button>
        <button onclick="doExport()" class="px-3 py-1.5 rounded-lg btn-primary"><i class="fa-solid fa-download mr-1"></i>下载文件</button>
      </div>
    </div>`);
}

async function _fetchExport() {
  const inc = $("#expIncludeDisabled")?.checked;
  const r = await api("/api/accounts/export", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ids: [], include_disabled: !!inc, format: $('#expFormat')?.value || 'client' })
  });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) { toast("导出失败：" + (d.detail || r.status), "err"); return null; }
  if (!d.items || !d.items.length) { toast("没有可导出的账号", "err"); return null; }
  return d;
}

async function doExport() {
  try {
    const d = await _fetchExport();
    if (!d) return;
    // Each line is independently importable as an account backup.
    const text = d.items.map(x => JSON.stringify(JSON.parse(x))).join("\n");
    await downloadText(`workbuddy-accounts-${d.format === 'client' ? 'encrypted' : 'backup'}-${exportStamp()}.jsonl`, text, 'application/x-ndjson');
    closeModal();
    toast(`已导出 ${d.count} 个账号${d.skipped ? `（跳过 ${d.skipped} 个无效凭据）` : ""}`, "ok");
  } catch(error) { toast(error.message || '文件未保存', 'err'); }
}

async function copyExport() {
  const d = await _fetchExport();
  if (!d) return;
  const text = d.items.map(x => JSON.stringify(JSON.parse(x))).join("\n");
  try {
    await navigator.clipboard.writeText(text);
    toast(`已复制 ${d.count} 个账号到剪贴板`, "ok");
  } catch (e) {
    // 非 HTTPS / 无权限时降级：把内容放进文本框让用户手动复制
    openModal(`
      <h3 class="font-bold mb-3">手动复制（剪贴板不可用）</h3>
      <textarea class="w-full border rounded-lg p-2 text-xs h-60 font-mono">${esc(text)}</textarea>
      <div class="flex justify-end mt-3">
        <button onclick="closeModal()" class="px-3 py-1.5 rounded-lg border text-sm">关闭</button>
      </div>`);
  }
}

/** 导出单个账号。 */
async function exportAcc(id, name) {
  try {
    const r = await api(`/api/accounts/${id}/export?format=${window.WBMobile ? 'backup' : 'client'}`);
    const d = await r.json().catch(() => ({}));
    if (!r.ok) { toast("导出失败：" + (d.detail || r.status), "err"); return; }
    const safe = String(name || d.name || d.uid || id).replace(/[\\/:*?"<>|]/g, "_").slice(0, 40);
    await downloadText(`${safe || "account"}-${id}.info`, JSON.stringify(JSON.parse(d.item), null, 2));
    toast(`已导出账号「${name || d.name || id}」`, "ok");
  } catch(error) { toast(error.message || '文件未保存', 'err'); }
}

function openReauthAccount(id) {
  openModal(`<h3 class="font-bold mb-2">重新登录 · 账号 #${Number(id)}</h3>
    <p class="text-sm mb-4">验证通过后更新原账号凭证，保留排序、Key 绑定与历史记录。模型日限不会因重登而重置。</p>
    <button class="console-btn mb-3" onclick="openPhoneLogin(${Number(id)})">手机号验证码登录</button>
    <label class="block text-sm mb-2">上传凭证或备份文件 <input id="reauthFile" type="file" /></label>
    <p class="text-xs text-slate-500 mb-2">支持新版加密、旧版明文及 .info.bak-时间戳备份；将验证凭证是否仍可用、是否属于原账号。</p>
    <textarea id="reauthJson" class="w-full border rounded-lg p-2 text-xs h-40 font-mono" placeholder="或粘贴最新账号凭证"></textarea>
    <div class="flex gap-2 mt-3"><button id="reauthSubmit" class="console-btn" onclick="submitReauthAccount(${Number(id)})">验证并更新原账号</button><button class="console-btn quiet" onclick="closeModal()">取消</button></div>`);
  $('#reauthFile').onchange = async e => {
    const file = e.target.files[0];
    if (!file) return;
    if (file.size > 1024 * 1024) { toast('凭证文件过大', 'err'); return; }
    $('#reauthJson').value = await file.text();
  };
}
async function submitReauthAccount(id) {
  const button = $('#reauthSubmit');
  const auth_json = $('#reauthJson').value.trim();
  if (!auth_json) { toast('请上传或粘贴最新凭证', 'err'); return; }
  button.disabled = true;
  try {
    const {ok, data} = await safeJson(await api('/api/accounts/' + Number(id) + '/reauth', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({auth_json})}));
    if (!ok) { toast(typeof data.detail === 'string' ? data.detail : data.detail?.message || '验证失败，原凭证未修改', 'err'); return; }
    closeModal(); toast(data.message); loadAccounts();
  } catch (_) { toast('更新失败，请检查连接后重试', 'err'); }
  finally { button.disabled = false; }
}

function openAddAccount(){
  openModal(`
    <h3 class="font-bold mb-3"><i class="fa-solid fa-plus mr-1"></i> 添加单个账号</h3>
    <input id="accName" class="w-full border rounded-lg px-3 py-2 mb-2 text-sm" placeholder="名称（可选）" />
    <textarea id="accJson" class="w-full border rounded-lg p-2 text-xs h-40 font-mono" placeholder='粘贴单个 .info JSON'></textarea>
    <div class="flex justify-end gap-2 mt-4">
      <button onclick="closeModal()" class="px-3 py-1.5 rounded-lg border text-sm">取消</button>
      <button onclick="submitAddAccount()" class="px-3 py-1.5 rounded-lg btn-primary">添加</button>
    </div>`);
}
async function submitAddAccount(){
  const auth_json = $("#accJson").value.trim();
  if(!auth_json){ toast("请粘贴 JSON","err"); return; }
  const r = await api("/api/accounts",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({name:$("#accName").value||"",auth_json})});
  const d = await r.json().catch(()=>({}));
  closeModal();
  if(!r.ok){ toast("添加失败", "err"); return; }
  // 按 uid 去重：已存在时不再新增记录，并明确告诉用户
  if(d.duplicated){ toast(d.message || "该账号已存在，未重复添加", "err"); return; }
  toast("已添加", "ok"); loadAccounts();
}

/* ==================== Keys ==================== */
function keyRow(k) {
  return `
    <tr class="border-t hover:bg-slate-50">
      <td class="px-4 py-3">${esc(k.name||"未命名")}<div class="text-xs text-slate-400 mt-1">${k.account_id ? `独占账号：${esc(k.account_name || ("#" + k.account_id))}` : "公共账号池"}</div></td>
      <td class="px-4 py-3 font-mono text-xs text-slate-500">${esc(k.masked)}</td>
      <td class="px-4 py-3">${k.unlimited?"∞":k.credit_limit}</td>
      <td class="px-4 py-3 ${k.credit_used>=k.credit_limit&&!k.unlimited?'text-red-500':''}">${k.credit_used}</td>
      <td class="px-4 py-3" title="同一个 Key 的所有对话共享并发和每分钟请求额度">${k.max_concurrent===0?'不限':(k.max_concurrent==null?'全局':k.max_concurrent)}<div class="text-xs text-slate-400">${k.rate_per_minute===0?'不限频率':(k.rate_per_minute==null?'频率随全局':k.rate_per_minute+' 次/分')}</div></td>
      <td class="px-4 py-3">${k.group_name
          ? `<span class="badge bg-indigo-100 text-indigo-700" title="仅可用该分组内模型">${esc(k.group_name)}</span>`
          : `<span class="text-xs text-slate-300" title="不限制，可用全部启用模型">全部模型</span>`}</td>
      <td class="px-4 py-3 col-status">${k.status==="active"?'<span class="badge bg-emerald-100 text-emerald-700">正常</span>':'<span class="badge bg-slate-100 text-slate-500">已吊销</span>'}</td>
      <td class="px-4 py-3 text-right whitespace-nowrap">
        <button onclick="viewKeyUsage(${k.id},'${esc(k.name||'')}')" class="text-blue-600 hover:text-blue-800 mr-1" title="查看用量"><i class="fa-solid fa-chart-pie"></i></button>
        <button onclick="viewKeyFull(${k.id},'${esc(k.name||'')}')" class="text-violet-600 hover:text-violet-800 mr-1" title="查看完整Key"><i class="fa-solid fa-eye"></i></button>
        <button onclick="editKey(${k.id})" class="text-indigo-600 hover:text-indigo-800 mr-1" title="调整"><i class="fa-solid fa-sliders"></i></button>
        <button onclick="deleteKey(${k.id})" class="text-red-500 hover:text-red-700" title="删除"><i class="fa-solid fa-trash"></i></button>
      </td>
    </tr>`;
}
async function loadKeys(){
  const r = await api("/api/keys"); if(!r.ok) return; const d = await r.json();
  _keyData = d.items || [];
  renderKeyPage(1);
}
/* 对外对接信息：暴露 baseurl + 启用模型列表，供把 Key 共享给外部使用 */
async function loadShareInfo() {
  const selected = uiSelectValue('shareAddress');
  const choices = new Map([[location.origin, '当前访问 · ' + location.host]]);
  let status = '';
  try {
    const response = await api('/api/app/network');
    if (!response.ok) throw new Error('无法读取内网地址');
    const network = await response.json();
    const port = location.port || (['localhost', '127.0.0.1'].includes(location.hostname) ? network.port : '');
    const suffix = port ? ':' + port : '';
    choices.set('http://127.0.0.1' + suffix, '本机 · 127.0.0.1' + suffix);
    for (const ip of network.lan_ips || []) choices.set('http://' + ip + suffix, '局域网 · ' + ip + suffix);
    if (!(network.lan_ips || []).length) status = '未检测到内网 IPv4，请检查 Wi-Fi 或有线网络连接。';
  } catch (_) { status = '内网地址读取失败，可点击刷新重试。'; }
  const picker = $('#shareAddressWrap');
  if (picker) {
    const value = choices.has(selected) ? selected : location.origin;
    picker.innerHTML = uiSelectHTML('shareAddress', {value, options:[...choices].map(([value,label])=>({value,label})), onChange:renderShareAddress});
    initUISelects([['shareAddress','连接地址']]);
    renderShareAddress(value);
  }
  if ($('#shareNetworkStatus')) $('#shareNetworkStatus').textContent = status;
  try {
    const r = await api("/api/models/configs");
    const { ok, data } = await safeJson(r);
    if (!ok) return;
    const models = (data.items || []).filter(m => m.enabled).map(m => m.model_id);
    const box = $("#shareModels");
    if (box) {
      $("#shareModelCount").textContent = models.length;
      box.innerHTML = models.length
        ? models.map(m => `<span class="px-2 py-0.5 rounded-full text-[11px] bg-emerald-50 text-emerald-700 border border-emerald-100 font-mono">${esc(m)}</span>`).join("")
        : '<span class="text-xs text-slate-400">未配置模型白名单（放行全部模型）</span>';
    }
  } catch (e) {}
}
function renderShareAddress(origin) {
  // 两个 SDK 对 base_url 的约定不同，必须分别给出：
  //   OpenAI 系    -> origin + "/v1"（SDK 自己拼 /chat/completions）
  //   Anthropic 系 -> origin        （SDK 自己拼 /v1/messages，再带 /v1 会变成 /v1/v1/messages）
  // 两者共用同一批 Key 与配额。
  const base = origin + "/v1";
  if ($("#shareBaseUrl")) $("#shareBaseUrl").textContent = base;
  if ($("#shareBaseUrlClaude")) $("#shareBaseUrlClaude").textContent = origin;
  if ($('#shareCurlAudio')) $('#shareCurlAudio').textContent = [
    `curl "${base}/audio/transcriptions"`,
    '  -H "Authorization: Bearer <你的 Key>"',
    '  -F "file=@recording.webm"',
    '  -F "model=workbuddy-asr"',
    '  -F "response_format=json"'
  ].join(' \\\n');
  if ($('#sharePythonAudio')) $('#sharePythonAudio').textContent = [
    'from openai import OpenAI',
    `client = OpenAI(api_key="<你的 Key>", base_url="${base}")`,
    'with open("recording.webm", "rb") as audio:',
    '    result = client.audio.transcriptions.create(model="workbuddy-asr", file=audio)',
    'print(result.text)'
  ].join('\n');
  if ($("#shareCurl")) {
    $("#shareCurl").textContent =
      "curl " + base + "/chat/completions \\\n" +
      '  -H "Authorization: Bearer <你的 Key>" \\\n' +
      '  -H "Content-Type: application/json" \\\n' +
      "  -d '{\"model\":\"auto\",\"messages\":[{\"role\":\"user\",\"content\":\"你好\"}]}'";
  }
  if ($("#shareCurlClaude")) {
    $("#shareCurlClaude").textContent =
      "curl " + origin + "/v1/messages \\\n" +
      '  -H "x-api-key: <你的 Key>" \\\n' +
      '  -H "anthropic-version: 2023-06-01" \\\n' +
      '  -H "Content-Type: application/json" \\\n' +
      "  -d '{\"model\":\"claude-sonnet-4-5-20250929\",\"max_tokens\":1024," +
      "\"messages\":[{\"role\":\"user\",\"content\":\"你好\"}]}'";
  }
}
function renderKeyPage(p) {
  const term = (_keyTerm = ($("#keySearch") ? $("#keySearch").value : "").trim().toLowerCase());
  const data = term ? _keyData.filter(k => (k.name||"").toLowerCase().includes(term)) : _keyData;
  const total = data.length, totalPages = Math.max(1, Math.ceil(total / PS));
  p = Math.min(Math.max(1, p), totalPages);
  const slice = data.slice((p - 1) * PS, p * PS);
  $("#keyBody").innerHTML = slice.map(keyRow).join("") ||
    `<tr><td colspan="6" class="px-4 py-8 text-center text-slate-400">${term ? "无匹配的 Key" : "还没有 Key，点「创建 Key」"}</td></tr>`;
  $("#keyPager").innerHTML = pagerHtml(total, p, totalPages, "renderKeyPage");
}
async function keyAccountOptions(key) {
  const r = await api("/api/accounts");
  const { ok, data } = await safeJson(r);
  if (!ok) throw new Error("账号列表加载失败，请重试");
  const options = [{ value: "0", label: "不绑定（使用公共账号池）" }].concat(
    (data.items || []).filter(a => !a.bound_key_id || a.bound_key_id === key?.id)
      .map(a => ({ value: String(a.id), label: `${a.name || a.uid || "账号"} #${a.id} · ${a.balance_remain} 积分${a.status !== "active" ? " · 已禁用" : ""}` })));
  if (key?.account_id && !options.some(o => o.value === String(key.account_id)))
    options.push({ value: String(key.account_id), label: `原绑定账号 #${key.account_id}（不存在）` });
  return options;
}
function keyAccountSelect(id, options, value = 0) {
  return `<div class="mb-3"><label class="text-xs text-slate-500">独占绑定账号（可选）</label>
    <div class="mt-1">${uiSelectHTML(id, { value: String(value || 0), options })}</div>
    <p class="text-[11px] text-slate-400 mt-1">绑定后公共池跳过该账号；此 Key 仅使用该账号的积分和模型权益，账号不可用时不会换到其他账号。停用 Key 保留绑定，解绑或删除 Key 释放账号。</p></div>`;
}
async function openAddKey(){
  let accountOptions;
  try { accountOptions = await keyAccountOptions(); } catch(e) { toast(e.message, "err"); return; }
  // 拉一次分组列表填下拉；失败不阻塞创建（下拉退化为「不限制」）
  let groups = [];
  try {
    const r = await api("/api/groups");
    const { ok, data } = await safeJson(r);
    if (ok) groups = data.items || [];
  } catch (e) { /* 忽略：无分组时仍可创建不限制的 Key */ }


  openModal(`
    <h3 class="font-bold mb-3"><i class="fa-solid fa-key mr-1"></i> 创建 API Key</h3>
    <input id="kName" class="w-full border rounded-lg px-3 py-2 mb-2 text-sm" placeholder="名称（可选）" />
    <label class="flex items-center gap-2 text-sm mb-2"><input id="kUnlimited" type="checkbox" checked onchange="if(this.checked) document.getElementById('kLimit').value=''" /> 不限额（∞，默认）</label>
    <input id="kLimit" type="number" min="0" class="w-full border rounded-lg px-3 py-2 mb-2 text-sm" placeholder="留空不限额；填写 0 表示零额度" oninput="document.getElementById('kUnlimited').checked=this.value.trim()===''" />
    <input id="kMaxConcurrent" type="number" min="0" class="w-full border rounded-lg px-3 py-2 mb-1 text-sm" placeholder="并发上限（空=全局，0=不限）" title="key 并发≠账号在途上限（ADMIN_POOL_MAX_IN_FLIGHT）" />
    <p class="text-[11px] text-slate-400 mb-2">并发：空=全局默认；0=不限；N=此 Key 所有对话合计最多 N 个在途请求，每个对话可同时发出多个请求。</p>
    <input id="kRatePerMinute" type="number" min="0" class="w-full border rounded-lg px-3 py-2 mb-1 text-sm" placeholder="每分钟请求数（空=全局，0=不限）" />
    <p class="text-[11px] text-slate-400 mb-2">频率与并发独立。提高并发不会提高每分钟请求额度；积分不限额也不会解除流量限制。</p>
    <div class="mb-2">
      <label class="text-xs text-slate-500">模型分组（可选）</label>
      <div class="mt-1">${uiSelectHTML("kGroup", {
        value: "0",
        options: [{ value: "0", label: "不限制（全部可用模型）" }].concat(
          groups.map(g => ({ value: String(g.id), label: `${g.name}（${g.effective_count} 个模型）` }))),
      })}</div>
      <p class="text-[11px] text-slate-400 mt-1">选择后该 Key 只能调用组内模型，调用组外模型返回 403。</p>
    </div>
    ${keyAccountSelect("kAccount", accountOptions)}
    <input id="kNote" class="w-full border rounded-lg px-3 py-2 mb-2 text-sm" placeholder="备注（可选）" />
    <div class="flex justify-end gap-2 mt-2">
      <button onclick="closeModal()" class="px-3 py-1.5 rounded-lg border text-sm">取消</button>
      <button onclick="submitAddKey()" class="px-3 py-1.5 rounded-lg btn-primary">创建</button>
    </div>`);
}
async function submitAddKey(){
  const unlimited = $("#kUnlimited").checked || $("#kLimit").value.trim() === "";
  const mcRaw = $("#kMaxConcurrent").value;
  const rpmRaw = $("#kRatePerMinute").value;
  const body = { name:$("#kName").value||"", unlimited, credit_limit: Number($("#kLimit").value||0), note:$("#kNote").value||"", group_id: Number(uiSelectValue("kGroup")||0), account_id: Number(uiSelectValue("kAccount")||0),
    max_concurrent: mcRaw === "" ? null : Number(mcRaw), rate_per_minute: rpmRaw === "" ? null : Number(rpmRaw) };
  const r = await api("/api/keys",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
  const d = await r.json().catch(()=>({}));
  if(r.ok){
    openModal(`<h3 class="font-bold mb-3 text-emerald-600"><i class="fa-solid fa-check mr-1"></i> Key 已创建</h3>
      <p class="text-xs text-slate-500 mb-2">可随时在列表中点击「眼睛」图标再次查看：</p>
      <div class="flex gap-2"><input id="newKey" readonly class="w-full border rounded-lg px-2 py-2 text-xs font-mono" value="${esc(d.key)}"><button onclick="copyText('#newKey')" class="px-3 bg-wb text-white rounded-lg text-sm">复制</button></div>
      <div class="flex justify-end mt-4"><button onclick="closeModal();loadKeys()" class="px-3 py-1.5 rounded-lg border text-sm">完成</button></div>`);
  } else { toast("创建失败：" + (d.detail || "未知错误"),"err"); }
}
async function viewKeyFull(id, name){
  openModal(`<h3 class="font-bold mb-1"><i class="fa-solid fa-eye mr-1"></i> 查看 Key — ${esc(name)}</h3><p class="text-xs text-slate-400 mb-3">加载中...</p><div id="keyFullBody"></div>
    <div class="flex justify-end mt-4"><button onclick="closeModal()" class="px-3 py-1.5 rounded-lg border text-sm">关闭</button></div>`);
  try{
    const r = await api("/api/keys/"+id+"/view");
    const { ok, data:d } = await safeJson(r);
    if(!r.ok){ $("#keyFullBody").innerHTML=`<p class="text-red-500 text-sm">读取失败: ${esc(d.detail||"")}</p>`; return; }
    $("#keyFullBody").innerHTML = `
      <div class="mb-2 text-xs text-slate-400">创建于 ${fmtTime(d.created_at)}</div>
      <div class="flex gap-2"><input readonly id="fullKeyValue" class="w-full border rounded-lg px-3 py-2 text-sm font-mono bg-slate-50" value="${esc(d.key)}"><button onclick="copyText('#fullKeyValue')" class="px-3 bg-wb text-white rounded-lg text-sm shrink-0">复制</button></div>`;
  } catch(e){ $("#keyFullBody").innerHTML=`<p class="text-red-500 text-sm">异常: ${esc(e.message)}</p>`; }
}
async function viewKeyUsage(id, name){
  openModal(`<h3 class="font-bold mb-1"><i class="fa-solid fa-chart-pie mr-1"></i> Key 用量 — ${esc(name)}</h3><p class="text-xs text-slate-400 mb-3">加载中...</p><div id="keyUsageBody"></div>
    <div class="flex justify-end mt-4"><button onclick="closeModal()" class="px-3 py-1.5 rounded-lg border text-sm">关闭</button></div>`);
  try{
    const r = await api("/api/keys/"+id+"/usage");
    const { ok, data:d } = await safeJson(r);
    if(!ok){ $("#keyUsageBody").innerHTML=`<p class="text-red-500 text-sm">读取失败: ${esc(d.detail||"")}</p>`; return; }
    const pct = d.usage_percent ?? null;
    const barColor = d.unlimited ? 'bg-emerald-500' : (pct >= 90 ? 'bg-red-500' : pct >= 60 ? 'bg-amber-500' : 'bg-emerald-500');
    $("#keyUsageBody").innerHTML = `
      <div class="grid grid-cols-2 gap-3 mb-4">
        <div class="p-3 bg-slate-50 rounded-lg"><div class="text-xs text-slate-400">限额</div><div class="text-lg font-bold">${d.unlimited?'∞（无限制）':d.credit_limit}</div></div>
        <div class="p-3 bg-slate-50 rounded-lg"><div class="text-xs text-slate-400">已用</div><div class="text-lg font-bold">${d.credit_used}</div></div>
        <div class="p-3 bg-slate-50 rounded-lg"><div class="text-xs text-slate-400">剩余</div><div class="text-lg font-bold ${d.unlimited?'text-emerald-600':Number(d.credit_remaining)<=0?'text-red-500':'text-emerald-600'}">${d.unlimited?'∞':d.credit_remaining}</div></div>
        <div class="p-3 bg-slate-50 rounded-lg"><div class="text-xs text-slate-400">使用率</div><div class="text-lg font-bold">${pct!==null?pct+'%':'N/A'}</div></div>
      </div>
      ${!d.unlimited ? `<div class="mb-2"><div class="w-full h-3 bg-slate-200 rounded-full overflow-hidden"><div class="h-full ${barColor} transition-all" style="width:${Math.min(pct||0,100)}%"></div></div></div>` : ''}
      <div class="text-xs text-slate-400">状态: ${d.status==='active'?'<span class="text-emerald-600">正常</span>':'<span class="text-red-500">已吊销</span>'} · 创建: ${fmtTime(d.created_at)}</div>`;
  } catch(e){ $("#keyUsageBody").innerHTML=`<p class="text-red-500 text-sm">异常: ${esc(e.message)}</p>`; }
}
/* 编辑 Key：名称 / 分组 / 限额 / 重置已用 */
async function editKey(id){
  const k = _keyData.find(x => x.id === id);
  if (!k) { toast("Key 不存在", "err"); return; }

  let accountOptions;
  try { accountOptions = await keyAccountOptions(k); } catch(e) { toast(e.message, "err"); return; }
  // 分组下拉数据；拉取失败也不阻塞编辑（退化为仅「不限制」）
  let groups = [];
  try {
    const r = await api("/api/groups");
    const { ok, data } = await safeJson(r);
    if (ok) groups = data.items || [];
  } catch (e) { /* 忽略 */ }

  const groupOpts = [{ value: "0", label: "不限制（全部可用模型）" }]
    .concat(groups.map(g => ({ value: String(g.id), label: `${g.name}（${g.effective_count} 个模型）` })));

  openModal(`<h3 class="font-bold mb-3"><i class="fa-solid fa-sliders mr-1"></i> 编辑 API Key</h3>
    <label class="block text-xs text-slate-500 mb-1">名称</label>
    <input id="ekName" class="w-full border rounded-lg px-3 py-2 mb-3 text-sm" placeholder="名称" value="${esc(k.name || '')}" />

    <label class="block text-xs text-slate-500 mb-1">模型分组</label>
    <div class="mb-3">${uiSelectHTML("ekGroup", {
      value: String(k.group_id || 0), options: groupOpts,
    })}</div>
    <p class="text-[11px] text-slate-400 -mt-2 mb-3">不限制 = 可用全部启用模型；选了分组则只能调用组内模型。</p>

    ${keyAccountSelect("ekAccount", accountOptions, k.account_id)}
    <label class="block text-xs text-slate-500 mb-1">积分限额（credits）</label>
    <input id="ekLimit" type="number" min="0" class="w-full border rounded-lg px-3 py-2 mb-3 text-sm" value="${k.unlimited ? "" : k.credit_limit}" placeholder="留空不限额；填写 0 表示零额度" oninput="document.getElementById('ekUnlimited').checked=this.value.trim()===''" />
    <label class="flex items-center gap-2 text-sm mb-1"><input id="ekUnlimited" type="checkbox" onchange="if(this.checked) document.getElementById('ekLimit').value=''" ${k.unlimited ? "checked" : ""} /> 不限额（∞）</label>
    <label class="flex items-center gap-2 text-sm mb-2"><input id="ekReset" type="checkbox" /> 重置已用额度（当前 ${k.credit_used}）</label>

    <label class="block text-xs text-slate-500 mb-1">并发上限</label>
    <input id="ekMaxConcurrent" type="number" min="0" class="w-full border rounded-lg px-3 py-2 mb-1 text-sm" value="${k.max_concurrent == null ? "" : k.max_concurrent}" placeholder="空=全局，0=不限" title="key 并发≠账号在途上限（ADMIN_POOL_MAX_IN_FLIGHT）" />
    <p class="text-[11px] text-slate-400 mb-2">空=全局默认；0=不限；N=此 Key 所有对话合计最多 N 个在途请求，每个对话可同时发出多个请求。</p>
    <label class="block text-xs text-slate-500 mb-1">每分钟请求数</label>
    <input id="ekRatePerMinute" type="number" min="0" class="w-full border rounded-lg px-3 py-2 mb-1 text-sm" value="${k.rate_per_minute == null ? "" : k.rate_per_minute}" placeholder="空=全局，0=不限" />
    <p class="text-[11px] text-slate-400 mb-2">频率与并发独立。提高并发不会提高每分钟请求额度；积分不限额也不会解除流量限制。</p>

    <div class="flex justify-end gap-2 mt-2"><button onclick="closeModal()" class="px-3 py-1.5 rounded-lg border text-sm">取消</button>
    <button onclick="submitEditKey(${id})" class="px-3 py-1.5 rounded-lg btn-primary">保存</button></div>`);
}

async function submitEditKey(id){
  const name = ($("#ekName").value || "").trim();
  if (!name) { toast("名称不能为空", "err"); return; }
  const mcRaw = $("#ekMaxConcurrent").value;
  const rpmRaw = $("#ekRatePerMinute").value;
  const body = {
    name,
    group_id: Number(uiSelectValue("ekGroup") || 0),
    account_id: Number(uiSelectValue("ekAccount") || 0),
    credit_limit: Number($("#ekLimit").value || 0),
    unlimited: $("#ekUnlimited").checked || $("#ekLimit").value.trim() === "",
    max_concurrent: mcRaw === "" ? null : Number(mcRaw),
    rate_per_minute: rpmRaw === "" ? null : Number(rpmRaw),
    reset_used: $("#ekReset").checked,
  };
  const r = await api("/api/keys/"+id,{method:"PATCH",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
  const { ok, data: d } = await safeJson(r);
  if (!ok) { toast("保存失败: " + (d.detail || "未知错误"), "err"); return; }
  closeModal(); toast("已保存"); loadKeys(); loadGroups(); loadAccounts();
}
async function deleteKey(id){ if(!await uiConfirm({message:"确认删除该 Key？此操作不可恢复。", title:"删除 API Key"}))return; const r=await api("/api/keys/"+id,{method:"DELETE"}); toast(r.ok?"已删除":"删除失败", r.ok?"ok":"err"); if(r.ok) loadKeys(); }
