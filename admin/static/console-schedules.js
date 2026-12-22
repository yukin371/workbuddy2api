/* ==================== 设置 ==================== */
async function changePassword(){
  const oldP=$("#oldPwd").value, np=$("#newPwd").value, np2=$("#newPwd2").value;
  if(np.length<6){ toast("新密码至少6位","err"); return; }
  if(np!==np2){ toast("两次输入不一致","err"); return; }
  const r=await api("/api/admin/password",{method:"PATCH",headers:{"Content-Type":"application/json"},body:JSON.stringify({old_password:oldP,new_password:np})});
  if(r.ok){ toast("密码已修改，下次登录生效"); $("#oldPwd").value=$("#newPwd").value=$("#newPwd2").value=""; }
  else { const d=await r.json().catch(()=>({})); toast("修改失败: "+(d.detail||""),"err"); }
}

/* ==================== 定时任务 ==================== */
let _schedules = [];
let _schedulePollTimer = null;
const _scheduleRequests = new Set();

// 任务类型 -> 人话名称。结果里有 summary 就用它，这样每个任务都统一可读。
// keepalive_tokens 是既有任务（保活）但两张表都漏了它，显得像"未知任务"。
const TASK_LABELS = {
  claim_benefits: "检查并领取权益",
  daily_checkin: "签到领取积分",
  refresh_balances: "刷新平台总积分",
  refresh_credits: "更新积分到期快照",
  sync_models: "同步模型列表",
  refresh_growth_tasks: "更新成长任务列表",
  run_growth_tasks: "自动做成长任务",
  run_growth_plan: "WorkBuddy 成长计划巡检",
  keepalive_tokens: "token 保活刷新",
};

function scheduleResultSummary(s){
  const raw = s.last_result || "";
  if(!raw) return '<span class="text-slate-400">尚未运行</span>';
  let obj = null;
  try { obj = JSON.parse(raw); } catch(e) {}
  // 解析失败：多半是历史数据（旧版会截断 JSON）。如实说明，别假装是数据。
  if(!obj) {
    return `<span class="text-amber-600" title="历史结果格式已不可解析">
      <i class="fa-solid fa-triangle-exclamation mr-1"></i>历史结果（旧格式，点详情查看）</span>`;
  }
  if(obj.no_account){
    const detail = obj.error || obj.msg || "";
    return `<span class="text-amber-600" title="${esc(String(detail))}">
      <i class="fa-solid fa-clock mr-1"></i>${esc(String(obj.summary || "暂无可用账号，稍后自动重试"))}</span>`;
  }
  if(obj.error) return `<span class="text-red-500">失败：${esc(String(obj.error))}</span>`;
  if(obj.skipped) return `<span class="text-slate-500">已跳过：${esc(String(obj.skipped))}</span>`;

  // 后端已经给出人话摘要 —— 优先用它，避免前后端两套口径不一致
  if(obj.summary){
    const bad = (obj.detail||[]).filter(x=>!x.ok).length;
    const cls = bad ? "text-amber-700" : "text-slate-600";
    const elapsed = obj.elapsed_s ? `<span class="text-slate-400 ml-1">${obj.elapsed_s}s</span>` : "";
    return `<span class="${cls}">${esc(String(obj.summary))}</span>${elapsed}`;
  }

  // 兜底：老数据没有 summary 时，按类型拼
  let parts = [];
  if(s.task === "daily_checkin"){
    if(obj.claimed) parts.push(`新领 ${obj.claimed}`);
    if(obj.credit) parts.push(`<span class="text-amber-600 font-medium">+${obj.credit} 积分</span>`);
    parts.push(`已领 ${obj.skipped_already||0}`);
    if(obj.failed) parts.push(`<span class="text-red-500">失败 ${obj.failed}</span>`);
  } else if(s.task === "refresh_balances"){
    parts.push(`刷新 ${obj.refreshed||0}`);
    if(obj.failed) parts.push(`<span class="text-red-500">失败 ${obj.failed}</span>`);
  } else if(s.task === "sync_models"){
    parts.push(`新增 ${obj.added||0}`);
    parts.push(`更新 ${obj.updated||0}`);
    parts.push(`共 ${obj.total_in_db||0}`);
  } else if(s.task === "refresh_growth_tasks"){
    parts.push(`任务 ${obj.total||0}`);
    parts.push(`可自动 ${obj.actionable||0}`);
  } else if(s.task === "run_growth_tasks"){
    parts.push(`账号 ${obj.accounts||0}`);
    if(obj.tasks_done) parts.push(`完成 ${obj.tasks_done}`);
    if(obj.credit) parts.push(`<span class="text-amber-600 font-medium">+${obj.credit} 积分</span>`);
    if(obj.energy) parts.push(`+${obj.energy} 能量`);
    if(!obj.tasks_done) parts.push("无待做");
  } else if(s.task === "keepalive_tokens"){
    parts.push(`成功 ${obj.alive||0}/${obj.total||0}`);
    if(obj.disabled) parts.push(`<span class="text-red-500">禁用 ${obj.disabled}</span>`);
  } else {
    parts.push(esc(raw.slice(0,120)));
  }
  const fmt = obj.elapsed_s ? `<span class="text-slate-400 ml-1">${obj.elapsed_s}s</span>` : "";
  return `<span class="text-slate-600">${parts.join(" · ")}</span>${fmt}`;
}

// 详情弹窗：把 JSON 变成「概览 + 逐账号表格 + 原因」，而不是一坨 JSON
function showScheduleResult(id){
  const s = (_schedules||[]).find(x => x.id === id);
  if(!s) return;
  const raw = s.last_result || "";
  let obj = null;
  try { obj = JSON.parse(raw); } catch(e) {}

  const title = esc(TASK_LABELS[s.task] || s.name || "任务");
  const head = `<h3 class="font-bold mb-3"><i class="fa-solid fa-circle-info mr-1"></i>
      上次运行结果 — ${esc(s.name)}</h3>`;

  if(!obj){
    // 旧格式：给出原文，并说明为什么不能结构化展示
    openModal(`${head}
      <p class="text-xs text-amber-600 mb-2">该结果由旧版本写入（JSON 被截断，无法解析），
      仅能显示原文；下次运行后即为可读格式。</p>
      <pre class="text-xs bg-slate-50 rounded-lg p-3 overflow-auto max-h-[60vh] whitespace-pre-wrap">${esc(raw||"（无）")}</pre>
      <div class="flex justify-end mt-3"><button onclick="closeModal()" class="px-3 py-1.5 rounded-lg border text-sm">关闭</button></div>`);
    return;
  }

  // 概览行：把标量字段挑出来展示（跳过 detail/errors 这类复杂字段）
  const skip = new Set(["detail","errors","failed_accounts","task"]);
  const kv = Object.entries(obj).filter(([k,v]) =>
      !skip.has(k) && (typeof v !== "object" || v === null));
  const ovHtml = kv.length ? `<div class="grid grid-cols-2 md:grid-cols-3 gap-2 mb-3">
      ${kv.map(([k,v]) => `<div class="bg-slate-50 rounded-lg px-3 py-2">
        <div class="text-[11px] text-slate-400">${esc(k)}</div>
        <div class="text-sm font-medium text-slate-700">${esc(String(v))}</div>
      </div>`).join("")}
    </div>` : "";

  // 摘要单独突出显示
  const sumHtml = obj.summary
    ? `<div class="mb-3 text-sm bg-emerald-50 text-emerald-800 rounded-lg px-3 py-2">
         ${esc(String(obj.summary))}</div>` : "";

  // 逐账号明细表（签到/成长任务最关键的信息）
  let detailHtml = "";
  if(Array.isArray(obj.detail) && obj.detail.length){
    const rows = obj.detail.map(d => {
      const ok = d.ok;
      const icon = ok
        ? '<i class="fa-solid fa-circle-check text-emerald-500"></i>'
        : '<i class="fa-solid fa-circle-xmark text-red-500"></i>';
      const credit = d.credit ? `<span class="text-amber-600 font-medium">+${d.credit}</span>` : "—";
      return `<tr class="border-t">
        <td class="py-1.5 pr-2">${icon}</td>
        <td class="py-1.5 pr-3 text-slate-700">${esc(String(d.account ?? d.account_id ?? ""))}</td>
        <td class="py-1.5 pr-3">${credit}</td>
        <td class="py-1.5 text-slate-600">${esc(String(d.reason ?? ""))}</td>
      </tr>`;
    }).join("");
    const trunc = obj.detail_truncated
      ? `<p class="text-[11px] text-slate-400 mt-1">明细过长，仅显示前 ${obj.detail.length} 条。</p>` : "";
    detailHtml = `<div class="mb-2">
      <div class="text-xs font-semibold text-slate-500 mb-1">逐账号结果</div>
      <div class="max-h-64 overflow-auto rounded-lg border">
        <table class="w-full text-xs"><tbody>${rows}</tbody></table>
      </div>${trunc}</div>`;
  }

  // 失败账号名单（成长任务用它，没有 detail 时也有信息）
  let failHtml = "";
  if(Array.isArray(obj.failed_accounts) && obj.failed_accounts.length && !detailHtml){
    failHtml = `<div class="mb-2 text-xs"><span class="text-slate-500">失败账号：</span>
      <span class="text-red-500">${obj.failed_accounts.map(esc).join("、")}</span></div>`;
  }
  let errHtml = "";
  if(Array.isArray(obj.errors) && obj.errors.length){
    errHtml = `<details class="mb-2"><summary class="text-xs text-slate-500 cursor-pointer">
      错误明细（${obj.errors.length}）</summary>
      <pre class="text-[11px] bg-slate-50 rounded-lg p-2 mt-1 overflow-auto max-h-40 whitespace-pre-wrap">${esc(obj.errors.join("\n"))}</pre>
      </details>`;
  }

  // 原始 JSON 收进折叠区：需要时才看，不占主视觉
  const rawHtml = `<details class="mt-2"><summary class="text-xs text-slate-400 cursor-pointer">原始 JSON</summary>
      <pre class="text-[11px] bg-slate-50 rounded-lg p-2 mt-1 overflow-auto max-h-40 whitespace-pre-wrap">${esc(JSON.stringify(obj,null,2))}</pre>
    </details>`;

  openModal(`${head}${sumHtml}${ovHtml}${detailHtml}${failHtml}${errHtml}${rawHtml}
    <div class="flex justify-end mt-3"><button onclick="closeModal()" class="px-3 py-1.5 rounded-lg border text-sm">关闭</button></div>`);
}
async function loadSchedules(){
  const r = await api("/api/schedules"); if(!r.ok) return; const d = await r.json();
  const previous = new Map(_schedules.map(row => [row.id, row.last_result]));
  _schedules = d.items||[];
  if (_schedules.some(row => previous.has(row.id) && previous.get(row.id) !== row.last_result)) loadAccounts();
  clearTimeout(_schedulePollTimer);
  if(_schedules.some(s => { try { return JSON.parse(s.last_result||"{}").running; } catch(e) { return false; } })){
    _schedulePollTimer = setTimeout(() => loadSchedules(), 4000);
  }
  $("#scheduleBody").innerHTML = (_schedules).map(s => `
    <tr class="border-t hover:bg-slate-50">
      <td class="px-4 py-3 whitespace-nowrap">${esc(s.display_name || s.name)}</td>
      <td class="px-4 py-3 text-slate-500 whitespace-nowrap">${esc(s.task_label)}</td>
      <td class="px-4 py-3 text-slate-500">${esc(s.cycle_label || ('每 '+s.interval_minutes+' 分钟'))}</td>
      <td class="px-4 py-3 text-xs text-slate-400 whitespace-nowrap">${fmtTime(s.next_run_at)}</td>
      <td class="px-4 py-3 text-xs align-top">
        <div class="flex items-start gap-1">
          <span class="flex-1 min-w-0">${scheduleResultSummary(s)}</span>
          <button onclick="showScheduleResult(${s.id})" class="shrink-0 text-sky-600 hover:text-sky-800" title="查看完整结果"><i class="fa-solid fa-magnifying-glass-plus"></i></button>
        </div>
        ${s.stop_after?`<div class="text-rose-400 mt-0.5">停止于 ${fmtTime(s.stop_after)}</div>`:''}
      </td>
      <td class="px-4 py-3 col-status">${s.enabled?'<span class="badge bg-emerald-100 text-emerald-700">启用</span>':'<span class="badge bg-slate-100 text-slate-500">禁用</span>'}</td>
      <td class="px-4 py-3 text-right whitespace-nowrap">
        <button onclick="runSchedule(${s.id})" class="text-emerald-600 hover:text-emerald-800 mr-1" title="立即运行"><i class="fa-solid fa-play"></i></button>
        <button onclick="toggleSchedule(${s.id})" class="text-indigo-600 hover:text-indigo-800 mr-1" title="启停"><i class="fa-solid fa-power-off"></i></button>
        <button onclick="editSchedule(${s.id})" class="text-slate-500 hover:text-slate-800 mr-1" title="编辑"><i class="fa-solid fa-pen"></i></button>
        <button onclick="delSchedule(${s.id})" class="text-red-500 hover:text-red-700" title="删除"><i class="fa-solid fa-trash"></i></button>
      </td>
    </tr>`).join("") || `<tr><td colspan="7" class="px-4 py-8 text-center text-slate-400">还没有定时任务</td></tr>`;
}
async function runSchedule(id){
  if(_scheduleRequests.has(id)) return;
  _scheduleRequests.add(id);
  toast("正在启动任务...","ok");
  try {
    const r=await api("/api/schedules/"+id+"/run",{method:"POST"});
    const d=await r.json().catch(()=>({}));
    if(r.ok){ toast(d.result?.running ? "任务在后台执行，结果会自动刷新" : "运行完成"); }
    else { toast("运行失败: "+(d.detail||""),"err"); }
    await loadSchedules();
    await loadAccounts();
  } finally { _scheduleRequests.delete(id); }
}
async function toggleSchedule(id){ await api("/api/schedules/"+id+"/toggle",{method:"POST"}); loadSchedules(); }
async function delSchedule(id){ if(!await uiConfirm({message:"确认删除该任务？", title:"删除定时任务"}))return; const r=await api("/api/schedules/"+id,{method:"DELETE"}); toast(r.ok?"已删除":"失败",r.ok?"ok":"err"); if(r.ok) loadSchedules(); }
function scheduleTimingHTML(data){
  const timing = data.timing || {mode:'preset', time:'09:00', weekdays:[0], monthday:1};
  const modes = [['preset','系统预设'],['interval','固定间隔'],['daily','每天'],['weekly','每周'],['monthly','每月']];
  const minutes = data.interval_minutes || 60;
  const unit = [10080,1440,60,1].find(value => minutes % value === 0);
  return `<div class="schedule-field"><label id="scCycleLabel">执行周期</label>
    ${uiSelectHTML('scCycle', {value:timing.mode, options:modes.map(([value,label])=>({value,label})), onChange:onScheduleCycleChange})}</div>
    <div id="scIntervalWrap" ${['preset','interval'].includes(timing.mode)?'':'hidden'}>
      <div class="schedule-field"><label for="scIv">执行间隔</label><div class="schedule-interval"><input aria-label="执行间隔" id="scIv" type="number" min="1" max="5256000" value="${minutes/unit}">
      ${uiSelectHTML('scUnit', {value:String(unit), options:[[1,'分钟'],[60,'小时'],[1440,'天'],[10080,'周']].map(([value,label])=>({value:String(value),label}))})}</div></div>
    </div>
    <div id="scCalendarWrap" ${['daily','weekly','monthly'].includes(timing.mode)?'':'hidden'}>
      <div class="schedule-field"><label for="scTimeButton">执行时间 <span class="schedule-zone">北京时间 · UTC+8</span></label>
      <input id="scTime" aria-label="执行时间" data-timezone="北京时间 · UTC+8" type="time" value="${esc(timing.time||'09:00')}"></div>
      <div id="scWeekWrap" class="schedule-field" ${timing.mode==='weekly'?'':'hidden'}><span id="scWeekLabel">执行日</span><div class="schedule-weekdays" role="group" aria-labelledby="scWeekLabel">${[...'一二三四五六日'].map((day,i)=>`<label class="schedule-weekday"><input type="checkbox" name="scWeekday" value="${i}" ${(timing.weekdays||[0]).includes(i)?'checked':''}><span>周${day}</span></label>`).join('')}</div></div>
      <div id="scMonthWrap" class="schedule-field" ${timing.mode==='monthly'?'':'hidden'}><label for="scMonthday">每月几号</label><input id="scMonthday" aria-describedby="scMonthHint" type="number" min="1" max="31" value="${Number(timing.monthday)||1}"><p id="scMonthHint" class="schedule-hint">当月没有该日期时，在当月最后一天执行。</p></div>
    </div>
    <p id="scPresetHint" class="schedule-hint" ${timing.mode==='preset'?'':'hidden'}>沿用系统现有间隔；token 保活沿用系统配置的整点时间。选择其他周期可自定义。</p>`;
}
function onScheduleCycleChange(){
  window.WBDateTimePicker?.close();
  const mode = uiSelectValue('scCycle');
  $('#scIntervalWrap').hidden = !['preset','interval'].includes(mode);
  $('#scCalendarWrap').hidden = !['daily','weekly','monthly'].includes(mode);
  $('#scWeekWrap').hidden = mode !== 'weekly';
  $('#scMonthWrap').hidden = mode !== 'monthly';
  $('#scPresetHint').hidden = mode !== 'preset';
}
async function scheduleForm(title, data){
  try { await WBLazy.dateTimePicker(); }
  catch (error) { toast(error.message || "资源加载失败", "err"); return; }
  data = data || {};
  const tasks = Object.entries(TASK_LABELS);
  const taskOpts = tasks.map(t => ({ value: String(t[0]), label: t[1] }));
  const saVal = (data.stop_after||"").slice(0,16); // 适配 <input type="datetime-local">
  const isCheckin = data.task==="daily_checkin";
  openModal(`
    <div class="schedule-form">
    <header class="schedule-form-head"><span class="schedule-form-icon"><i class="fa-regular fa-clock" aria-hidden="true"></i></span><div><h3>${title}</h3><p>设置任务内容与执行周期</p></div></header>
    <div class="schedule-field"><label for="scName">任务名称 <span class="schedule-zone">可选</span></label>
    <input id="scName" placeholder="留空按执行周期自动命名" value="${esc(data.display_name && data.display_name!==data.name ? '' : (data.name||''))}" /></div>
    <div class="schedule-field"><label id="scTaskLabel">任务类型</label>
    ${uiSelectHTML("scTask", { value: String(data.task || (tasks[0] && tasks[0][0]) || ""),
        options: taskOpts, onChange: () => onTaskChange() })}</div>
    ${scheduleTimingHTML(data)}
    <details class="schedule-help"><summary><i class="fa-regular fa-circle-question" aria-hidden="true"></i>成长计划执行说明</summary><p>成长计划建议每 60 分钟巡检：逐账号补每日活跃、签到、领取旅行礼物、兑换连登奖励并使用免费抽奖次数。每天最多一次成功活跃对话；每日最多开启一批盲盒（5个以内，消耗已有能量）、抽奖5次。进度持久化，重复运行会跳过已完成项。</p></details>
    <div id="scStopWrap" class="${isCheckin?'':'hidden'}">
      <div class="schedule-field"><label for="scStopButton">停止领取时间 <span class="schedule-zone">可选 · 本地时间</span></label>
      <input id="scStop" aria-label="停止领取时间" type="datetime-local" value="${saVal}" />
      <p class="schedule-hint">到达该时间后停止自动领取。留空不限制，活动结束会自动停止。</p></div>
    </div>
    <div class="schedule-enabled"><div><label for="scEnabled">启用任务</label><p>按设置的周期自动执行</p></div><label class="schedule-switch"><input id="scEnabled" type="checkbox" role="switch" aria-label="启用任务" ${data.enabled?'checked':''} /><span></span></label></div>
    <footer class="schedule-form-actions">
      <button type="button" onclick="closeModal()" class="console-btn">取消</button>
      <button type="button" onclick="submitSchedule(${data.id||0})" class="console-btn primary">保存任务</button>
    </footer></div>`, 'max-w-lg');
  WBDateTimePicker.attach('scTime');
  WBDateTimePicker.attach('scStop');
  initScheduleSelects();
}
function initScheduleSelects(){
  initUISelects([['scTask','任务类型'],['scCycle','执行周期'],['scUnit','间隔单位']]);
}
function initUISelects(entries){
  for(const [id,label] of entries){
    const select = document.getElementById(id), trigger = select.querySelector('.ui-select-btn');
    trigger.tabIndex = 0; trigger.setAttribute('role','combobox');
    trigger.setAttribute('aria-label',label); trigger.setAttribute('aria-haspopup','listbox');
    trigger.setAttribute('aria-expanded','false'); trigger.setAttribute('aria-controls',id+'Options');
    const panel = select.querySelector('.ui-select-panel');
    panel.id = id+'Options'; panel.setAttribute('role','listbox'); panel.setAttribute('aria-label',label);
    select.querySelectorAll('.ui-select-opt').forEach((option,index)=>{
      option.id = id+'Option'+index; option.setAttribute('role','option');
      option.setAttribute('aria-selected',String(option.classList.contains('sel')));
    });
    select.addEventListener('keydown',event=>{
      const options = [...select.querySelectorAll('.ui-select-opt')];
      const keys = ['ArrowDown','ArrowUp','Home','End','Enter',' ','Escape','Tab'];
      if(!keys.includes(event.key)) return;
      if(!options.length) return;
      const opened = select.classList.contains('open');
      if(event.key==='Tab'){ select.classList.remove('open'); return; }
      if(event.key==='Escape'){
        if(opened){event.preventDefault();event.stopPropagation();select.classList.remove('open');}
        return;
      }
      event.preventDefault();
      if(!opened){uiSelectToggle(id); if(event.key==='Enter'||event.key===' ') return;}
      let index = options.findIndex(option=>option.id===trigger.getAttribute('aria-activedescendant'));
      if(index<0) index = Math.max(0,options.findIndex(option=>option.classList.contains('sel')));
      if(event.key==='Enter'||event.key===' '){ uiSelectPick(id,options[index].dataset.value); return; }
      if(event.key==='Home') index=0;
      else if(event.key==='End') index=options.length-1;
      else index=(index+(event.key==='ArrowDown'?1:-1)+options.length)%options.length;
      options.forEach((option,i)=>option.classList.toggle('active',i===index));
      trigger.setAttribute('aria-activedescendant',options[index].id);
      options[index].scrollIntoView({block:'nearest'});
    });
    new MutationObserver(()=>{
      trigger.setAttribute('aria-expanded',String(select.classList.contains('open')));
      if(!select.classList.contains('open')){
        trigger.removeAttribute('aria-activedescendant');
        select.querySelectorAll('.ui-select-opt').forEach(option=>{option.classList.remove('active'); option.setAttribute('aria-selected',String(option.classList.contains('sel')));});
      }
    }).observe(select,{attributes:true,attributeFilter:['class']});
  }
}
function onTaskChange(){
  window.WBDateTimePicker?.close();
  const v = uiSelectValue("scTask");
  const wrap = document.getElementById("scStopWrap");
  if(wrap) wrap.classList.toggle("hidden", v!=="daily_checkin");
}
function openAddSchedule(){ scheduleForm("新建定时任务", {enabled:1, interval_minutes:60, task:"refresh_balances"}); }
function editSchedule(id){ const s=_schedules.find(x=>x.id===id); if(!s) return; scheduleForm("编辑定时任务", s); }
async function submitSchedule(id){
  const stopRaw = ($("#scStop") ? $("#scStop").value : "").trim();
  const body = { name:$("#scName").value, task:uiSelectValue("scTask"), interval_minutes:Number($("#scIv").value)*Number(uiSelectValue("scUnit")), enabled:$("#scEnabled").checked?1:0, stop_after: stopRaw || null,
    timing:{mode:uiSelectValue("scCycle"), time:$("#scTime").value || '09:00', monthday:Number($("#scMonthday").value), weekdays:[...document.querySelectorAll('[name=scWeekday]:checked')].map(el=>Number(el.value))} };
  if(!body.timing.weekdays.length && body.timing.mode === 'weekly'){ toast('请至少选择一周中的一天','err'); return; }
  if(!body.timing.weekdays.length) body.timing.weekdays = [0];
  if(body.timing.mode === 'monthly' && !$('#scMonthday').reportValidity()) return;
  if(body.timing.mode !== 'monthly') body.timing.monthday = 1;
  if(!Number.isInteger(body.interval_minutes) || body.interval_minutes < 1 || body.interval_minutes > 5256000){
    if(['preset','interval'].includes(body.timing.mode)){ toast('请输入有效的执行间隔','err'); return; }
    body.interval_minutes = 60;
  }
  let r;
  if(id){ r = await api("/api/schedules/"+id,{method:"PATCH",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)}); }
  else { r = await api("/api/schedules",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)}); }
  if(r.ok){ closeModal(); loadSchedules(); toast("已保存"); }
  else { const d=await r.json().catch(()=>({})); toast("保存失败: "+(d.detail||""),"err"); }
}
