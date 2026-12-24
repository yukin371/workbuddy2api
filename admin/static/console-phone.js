/* ==================== 手机号登录（全自动授权换凭证） ====================
 * 与「批量上传」的区别：这里不需要用户手上有 .info 文件，
 * 应用户手机号 + 验证码，由**服务端**完成整条 auth 授权并把凭证直接入库。
 * 全程不需要安装 WorkBuddy 客户端，手机浏览器也能走完。
 */
let _plSid = "", _plTimer = null, _plCountdown = 0, _plBusy = false, _plRetryUntil = 0, _plRestoring = false, _plMobile = "";
function plSave() {
  WBPhone.save('wb_admin_phone', {sid:_plSid,
    country:$('#plCountry')?.value || '86', retryUntil:_plRetryUntil,
    codeSent:!$('#plStep2')?.classList.contains('hidden')});
}
function plRenderPresets(){
  const box = $('#plPresets'); if(!box) return;
  const list = (WBPhone.history?.() || []).slice(0, 5);
  box.replaceChildren();
  if(!list.length){ box.hidden = true; return; }
  const label = document.createElement('span');
  label.className = 'text-xs text-slate-400 self-center'; label.textContent = '最近使用';
  box.append(label);
  list.forEach(item => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'px-2 py-1 rounded-full border text-xs font-mono';
    btn.title = '填入此手机号';
    btn.textContent = (item.country === '86' ? '' : '+' + item.country + ' ') + WBPhone.mask(item.country, item.number);
    btn.addEventListener('click', () => {
      const sel = $('#plCountry'), inp = $('#plMobile');
      sel.value = ['86','852','853'].includes(item.country) ? item.country : '86';
      WBPhone.syncRegion(sel);
      inp.value = item.number; _plMobile = item.number;
      inp.dispatchEvent(new Event('input', {bubbles:true})); inp.focus();
    });
    box.append(btn);
  });
  const clear = document.createElement('button');
  clear.type = 'button'; clear.className = 'text-xs text-slate-400 underline underline-offset-2 self-center';
  clear.textContent = '清除记录';
  clear.onclick = () => { WBPhone.clearHistory?.(); plRenderPresets(); };
  box.append(clear); box.hidden = false;
}

let _plAccountId = null;
async function openPhoneLogin(accountId = null){
  try { await WBLazy.phone(); }
  catch (error) { toast(error.message || "资源加载失败", "err"); return; }
  const sameTarget = _plAccountId === accountId;
  _plAccountId = accountId;
  if (sameTarget && $('#plMobile') && $('#plStep3').classList.contains('hidden')) {
    $('#modal').classList.remove('hidden'); $('#modal').classList.add('flex');
    $('#modal').dataset.closeOnly = '1'; return;
  }
  const saved = WBPhone.read('wb_admin_phone');
  _plSid = saved.sid || '';
  openModal(`
    <h3 class="font-bold mb-1"><i class="fa-solid fa-mobile-screen-button mr-1 text-emerald-600"></i> 手机号登录</h3>
    <p class="text-xs text-slate-500 mb-2">${accountId ? `正在重新登录账号 #${Number(accountId)}，只接受原身份，保留历史与绑定。` : ""}</p>
    <p class="text-xs text-slate-500 mb-4">输入手机号获取验证码。登录成功后系统会自动完成授权，把凭证加入账号池；<b>无需安装客户端</b>。</p>

    <div id="plStep1">
      <label class="text-xs text-slate-500">手机号</label>
      <div class="flex gap-2 mt-1">
        <select id="plCountry" aria-label="地区" onchange="plSave()">
          <option value="86">+86 中国大陆</option><option value="852">+852 中国香港</option><option value="853">+853 中国澳门</option>
        </select>
        <input id="plMobile" type="tel" inputmode="numeric" maxlength="11" placeholder="11 位手机号"
               oninput="_plMobile=this.value.replace(/\\D/g,'');plSave()" class="flex-1 min-w-0 border rounded-lg px-3 py-2 text-sm font-mono" />
      </div>
      <div id="plPresets" class="flex flex-wrap gap-2 mt-2" hidden></div>
      <div class="flex justify-end gap-2 mt-4">
        <button onclick="closeModal()" class="px-3 py-1.5 rounded-lg border text-sm">取消</button>
        <button id="plSendBtn" onclick="plSend()" class="px-3 py-1.5 rounded-lg btn-primary">获取验证码</button>
      </div>
    </div>

    <div id="plStep2" class="hidden">
      <label class="text-xs text-slate-500">验证码</label>
      <div class="flex gap-2 mt-1">
        <input id="plCode" type="tel" inputmode="numeric" maxlength="6" placeholder="6 位验证码"
               class="flex-1 border rounded-lg px-3 py-2 text-sm font-mono tracking-widest" />
        <button id="plResendBtn" onclick="plSend()" class="px-3 py-1.5 rounded-lg border text-sm shrink-0 whitespace-nowrap" disabled>重新获取</button>
      </div>
      <p id="plHint" class="text-xs text-slate-400 mt-2"></p>
      <div class="flex justify-end gap-2 mt-4">
        <button onclick="closeModal()" class="px-3 py-1.5 rounded-lg border text-sm">取消</button>
        <button id="plVerifyBtn" onclick="plVerify()" class="px-3 py-1.5 rounded-lg btn-primary">登录并上传</button>
      </div>
    </div>

    <div id="plStep3" class="hidden text-center py-4">
      <div id="plResultIcon" class="text-4xl mb-2"></div>
      <div id="plResultMsg" class="text-sm"></div>
      <div class="flex justify-center gap-2 mt-4">
        <button onclick="closeModal()" class="px-3 py-1.5 rounded-lg border text-sm">关闭</button>
      </div>
    </div>
    <div class="phone-login-footer">
      <a href="/join" target="_blank" rel="noopener noreferrer" onclick="watchJoinAuthorization()"><i class="fa-solid fa-arrow-up-right-from-square mr-1" aria-hidden="true"></i>授权页面</a>
      <span>在浏览器完成授权后自动加入账号池</span>
    </div>`, "max-w-md");
  $('#modal').dataset.closeOnly = '1';
  _plMobile = '';
  $('#plCountry').value = ['86','852','853'].includes(saved.country) ? saved.country : '86';
  WBPhone.mountRegion($('#plCountry'), $('#plMobile'));
  $('#plMobile').maxLength = $('#plCountry').value === '86' ? 11 : 8;
  plRenderPresets();
  _plRetryUntil = saved.retryUntil || 0;
  _plRestoring = !!_plSid;
  plStartCountdown(Math.max(0, Math.ceil((_plRetryUntil-Date.now())/1000)));
  if (_plSid) {
    try {
      const response = await api('/api/login/status/' + encodeURIComponent(_plSid));
      if (!response.ok) throw new Error('无法恢复登录会话');
      const state = await response.json();
      if (state.alive && !state.consumed && state.code_sent) {
        _plMobile = state.mobile; $('#plMobile').value = ''; $('#plCountry').value = state.country_code;
        WBPhone.syncRegion($('#plCountry'));
        $('#plStep1').classList.add('hidden'); $('#plStep2').classList.remove('hidden');
        $('#plHint').textContent = '验证码已发送至 +' + state.country_code + ' ' + WBPhone.mask(state.country_code, state.mobile);
        plStartCountdown(Math.max(state.retry_after || 0, Math.ceil((_plRetryUntil-Date.now())/1000)));
      } else if (!state.alive || state.consumed) { _plSid = ''; WBPhone.clear('wb_admin_phone'); }
    } catch (e) { toast(e.message, 'err'); }
    finally {
      _plRestoring = false;
      if ($('#plSendBtn')) $('#plSendBtn').disabled = _plBusy || Date.now() < _plRetryUntil;
      if ($('#plResendBtn')) $('#plResendBtn').disabled = _plBusy || Date.now() < _plRetryUntil;
    }
  }
  setTimeout(() => { const el = $("#plMobile"); if(el) el.focus(); }, 60);
}

let _joinRefreshPending = false;
function watchJoinAuthorization(){ _joinRefreshPending = true; }
function refreshAfterJoin(){
  if(!_joinRefreshPending || document.visibilityState === "hidden") return;
  _joinRefreshPending = false;
  loadAccounts();
}
window.addEventListener("focus", refreshAfterJoin);
window.addEventListener("wb-shell-resume", refreshAfterJoin);
document.addEventListener("visibilitychange", refreshAfterJoin);

/* 发起会话（拿 sid）。发码前必须先有 sid —— 整条授权链绑定在它上面。 */
async function plStart(){
  const r = await api("/api/login/start", { method: "POST" });
  const { ok, data } = await safeJson(r);
  if(!ok || !data.sid){
    throw new Error((data.detail && (data.detail.message || data.detail)) || "发起登录失败");
  }
  _plSid = data.sid;
  plSave();
  return data.sid;
}
function plStartCountdown(sec){
  _plRetryUntil = Date.now() + Math.max(0, sec) * 1000;
  const btn = $("#plResendBtn");
  if(_plTimer) clearInterval(_plTimer);
  const tick = () => {
    _plCountdown = Math.max(0, Math.ceil((_plRetryUntil - Date.now()) / 1000));
    const b = $("#plResendBtn");
    if(!b) { clearInterval(_plTimer); return; }
    if(_plCountdown <= 0){
      clearInterval(_plTimer); _plTimer = null;
      b.disabled = _plBusy || _plRestoring; b.textContent = "重新获取";
      if ($('#plSendBtn')) { $('#plSendBtn').disabled = _plBusy || _plRestoring; $('#plSendBtn').textContent = '获取验证码'; }
      return;
    }
    b.disabled = true; b.textContent = _plCountdown + "s";
    if ($('#plSendBtn')) { $('#plSendBtn').disabled = true; $('#plSendBtn').textContent = _plCountdown + 's'; }
  };
  tick();
  if (_plCountdown > 0) _plTimer = setInterval(tick, 1000);
  plSave();
}
function plEnsureSendable(){
  const off = _plBusy || _plRestoring || Date.now() < _plRetryUntil; [['#plSendBtn','获取验证码'], ['#plResendBtn','重新获取']].forEach(([s, t]) => { const b = $(s); if (b) { b.disabled = off; if (!off) b.textContent = t; } })
}
async function plSend(){
  if (_plBusy || _plRestoring || Date.now() < _plRetryUntil) return;
  const mobile = ($("#plMobile").value || _plMobile || "").replace(/\D/g, "");
  const country_code = $('#plCountry').value;
  if(!WBPhone.valid(country_code, mobile)){ toast("请输入所选地区的有效手机号", "err"); return; }
  _plBusy = true;
  const btn = $("#plSendBtn") || $("#plResendBtn");
  if(btn) btn.disabled = true;
  try {
    if(!_plSid) await plStart();
    const r = await api("/api/login/send", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sid: _plSid, mobile, country_code })
    });
    const { ok, data } = await safeJson(r);
    if(!ok){
      const d = data.detail;
      const msg = (d && (d.message || d)) || "发送失败";
      // 会话可能已过期（超时/已消费）→ 清掉，下次点击自动重开
      if(d && d.step === "session") _plSid = "";
      toast(String(msg), "err");
      // 仅 5xx/结果未知或 429 才锁冷却；被本地安全软件拦截或 4xx 未发出时可立即重试。
      const st = Number(r.status || 0), retry = Number(r.headers.get('Retry-After')) || 0;
      if (st >= 500 || (d && d.reason === 'sending_unknown')) plStartCountdown(retry || 60);
      else if (st === 429 && retry > 0) plStartCountdown(retry); else plEnsureSendable();
      return;
    }
    _plMobile = mobile; $("#plMobile").value = "";
    $("#plStep1").classList.add("hidden"); window.WBPhone?.closeSuggest?.();
    $("#plStep2").classList.remove("hidden");
    $("#plHint").textContent = "验证码已发送至 +" + country_code + ' ' + WBPhone.mask(country_code, mobile) + "，请查看短信";
    plStartCountdown(data.retry_after || 60);
    setTimeout(() => { const el = $("#plCode"); if(el) el.focus(); }, 60);
  } catch(e){
    // fetch 失败（如被卡巴斯基拦截）：验证码未发出，不进入冷却，保留会话可立即重试。
    toast(String(e.message || e), "err");
  } finally { _plBusy = false; plEnsureSendable(); }
}

async function plVerify(){
  if (_plBusy) return;
  const code = ($("#plCode").value || "").replace(/\D/g, "");
  if(code.length !== 6){ toast("请输入 6 位验证码", "err"); return; }
  if(!_plSid){ toast("会话已失效，请重新获取验证码", "err"); return; }
  _plBusy = true;
  const btn = $("#plVerifyBtn");
  if(btn){ btn.disabled = true; btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin mr-1"></i> 登录中…'; }
  try {
    const r = await api("/api/login/verify", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sid: _plSid, code, account_id: _plAccountId })
    });
    const { ok, data } = await safeJson(r);
    if(ok){
      $('#plStep2').classList.add('hidden'); $('#plStep3').classList.remove('hidden');
      _plSid = ''; _plMobile = ''; WBPhone.clear('wb_admin_phone');
      // 上游验证结果一并展示：既证明凭证真实可用，也让「积分/账号名」
      // 直接来自腾讯侧的事实（而不是凭证里那个可能被改过的 account 字段）
      const ck = data.check || {};
      $("#plResultIcon").innerHTML = '<i class="fa-solid fa-circle-check text-emerald-500"></i>';
      $("#plResultMsg").innerHTML = `<div class="font-medium text-emerald-700">${esc(data.message || "登录成功")}</div>
        <div class="text-slate-500 mt-1 text-xs">账号：${esc((data.account && data.account.name) || "-")}${data.uid ? " · UID " + esc(data.uid) : ""}</div>
        ${ck.live_message ? `<div class="text-emerald-600 mt-1 text-xs"><i class="fa-solid fa-shield-halved mr-1"></i>${esc(ck.live_message)}</div>` : ""}`;
      if(_plTimer){ clearInterval(_plTimer); _plTimer = null; }
      loadAccounts();
    } else {
      const d = data.detail;
      const msg = (d && (d.message || d)) || "登录失败";
      toast(esc(String(msg)), 'err');
    }
  } catch(e){
    toast(esc(String(e.message || e)), 'err');
  } finally {
    _plBusy = false;
    if(btn){ btn.disabled = false; btn.textContent = '登录并上传'; }
  }
}

/* 批量上传 */
function openUpload(){
  openModal(`
    <h3 class="font-bold mb-3"><i class="fa-solid fa-file-import mr-1"></i> 批量上传账号</h3>
    <p class="text-xs text-slate-500 mb-2">粘贴 WorkBuddy 登录态，支持单个 JSON、JSON 数组或每行一个 JSON。也可选择多个凭证文件：新版加密、旧版明文及 .info.bak-时间戳备份均支持，按文件内容验证。</p>
    <p class="text-xs text-amber-600 mb-2"><i class="fa-solid fa-shield-halved mr-1"></i>每条都会调真实上游接口验证是否可用，<b>伪造的凭证会被拒收</b>（因此上传略慢，属正常）。</p>
    <textarea id="upText" class="w-full border rounded-lg p-2 text-xs h-40 font-mono" placeholder='{"auth":{...},"account":{...}}'></textarea>
    <input id="upFile" type="file" multiple class="upload-file-input" aria-label="选择账号凭证或备份文件" />
    <div id="upResult" class="upload-result hidden" role="status" aria-live="polite"></div>
    <div class="upload-footer">
      <button id="upSubmit" type="button" onclick="submitUpload()" class="console-btn primary upload-submit"><svg class="ui-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v12m-4-4 4 4 4-4M4 16v4h16v-4"/></svg><span>确认导入</span></button>
      <span class="upload-footer-note">支持多文件，重复账号会更新凭证</span>
      <button type="button" onclick="closeModal()" class="console-btn upload-cancel">取消</button>
    </div>`, "max-w-2xl");
}
async function submitUpload(){
  const submit = $("#upSubmit");
  if(submit?.disabled) return;
  const text = $("#upText").value.trim();
  const files = $("#upFile").files;
  if(!text && !files.length){ toast("内容为空","err"); return; }

  // 去掉 BOM，避免 Windows 生成的 .info 文件解析失败
  function stripBOM(s){ return s.replace(/^\uFEFF/, ''); }
  function tryParse(s){
    s = stripBOM(s).trim();
    if(!s) return null;
    try { return JSON.parse(s); } catch { return null; }
  }

  let allItems = [];

  // 1) 解析文本域：支持 JSON 数组 / 单个 JSON 对象 / JSONL 每行一个对象
  if(text){
    const j = tryParse(text);
    if(j){ allItems = Array.isArray(j) ? j : [j]; }
    else {
      for(const line of text.split("\n")){
        const t = line.trim(); if(!t) continue;
        const o = tryParse(t); if(o) allItems.push(o);
      }
    }
  }

  // 2) 逐个解析文件，避免多文件拼接后格式混乱
  for(const f of files){
    try {
      const s = await f.text();
      const j = tryParse(s);
      if(j){ allItems = allItems.concat(Array.isArray(j) ? j : [j]); }
      else {
        for(const line of s.split("\n")){
          const t = line.trim(); if(!t) continue;
          const o = tryParse(t); if(o) allItems.push(o);
        }
      }
    } catch(e) {
      console.warn("文件读取失败:", f.name, e);
    }
  }

  if(!allItems.length){ toast("未解析出任何账号凭证","err"); return; }
  const body = { items: allItems.map(x => ({ name: [x.account?.nickname, x.name].find(v => typeof v === "string" && v.trim()) || "", auth_json: JSON.stringify(x) })) };
  const result = $("#upResult");
  const showResult = message => { result.textContent = message; result.classList.remove("hidden"); };
  const previous = submit.innerHTML;
  submit.disabled = true;
  submit.setAttribute("aria-busy", "true");
  submit.innerHTML = '<i class="fa-solid fa-spinner fa-spin" aria-hidden="true"></i><span>正在导入…</span>';
  showResult(`正在验证并导入 ${allItems.length} 份凭证，请稍候…`);
  try {
    const r = await api("/api/accounts/batch",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
    const d = await r.json().catch(()=>({}));
    if(r.ok){
      const parts = [`已添加 ${d.added||0} 个账号`];
      if(d.skipped) parts.push(`更新 ${d.skipped} 个已有账号`);
      if(d.errors && d.errors.length) parts.push(`${d.errors.length} 个失败`);
      const message = parts.join("，");
      showResult(message + (d.errors?.length ? "\n" + d.errors.join("\n") : ""));
      toast(message, d.errors?.length ? "err" : "ok");
      loadAccounts();
    } else {
      const detail = d.detail;
      const message = typeof detail === "string" ? detail : (detail?.message || "导入失败，请检查凭证格式");
      showResult(message);
      toast(message, "err");
    }
  } catch(e) {
    showResult("导入请求失败，请检查服务连接后重试。");
    toast("导入请求失败", "err");
  } finally {
    submit.disabled = false;
    submit.removeAttribute("aria-busy");
    submit.innerHTML = previous;
  }
}
