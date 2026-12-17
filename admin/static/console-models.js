/* ==================== 模型配置 ==================== */
const MODEL_BUSY_LABELS = {idle:'空闲', normal:'空闲', busy:'轻微拥堵', congested:'极度拥堵', unavailable:'不可用', unknown:'未知'};
let _modelBusy = {}, _modelBusyTimer = null, _modelBusyLoading = false;
let _modelHealth = {}, _modelProbes = {}, _modelProbeBusy = false;
let _modelHealthLoading = null;
async function loadModelHealth(manual = false) {
  const button = $('#modelHealthRefresh');
  if (manual && button) { button.disabled = true; button.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i>正在刷新…'; }
  try {
    if (!_modelHealthLoading) _modelHealthLoading = fetchModelHealth();
    await _modelHealthLoading;
    if (manual) toast('模型健康状态已刷新（最近 24 小时统计）');
  } catch (error) { toast(error.message, 'err'); }
  finally {
    _modelHealthLoading = null;
    if (manual && button) { button.disabled = false; button.innerHTML = '<i class="fa-solid fa-rotate"></i>刷新健康状态'; }
  }
}
async function fetchModelHealth() {
  try {
    const response = await api('/api/stats/model-health');
    if (!response.ok) throw new Error('无法读取模型健康状态');
    const result = await response.json();
    _modelHealth = Object.fromEntries((result.items || []).map(row => [row.model, row]));
    renderModelPage(_modelPage);
  } catch (error) { throw error; }
}
async function loadModelDescriptions() {
  try {
    const response = await api('/api/models/descriptions');
    if (!response.ok) return;
    const result = await response.json();
    const descriptions = new Map((result.items || []).map(m=>[m.model_id,m]));
    _modelData.forEach(m=>{ if(descriptions.has(m.model_id)) Object.assign(m,descriptions.get(m.model_id)); });
    renderModelPage(_modelPage);
  } catch (_) {}
}
function modelHealthCell(model) {
  const row = _modelHealth[model] || {}, probe = _modelProbes[model];
  const ms = value => value == null ? '—' : Math.round(value) + ' ms';
  const ttft = row.ttfb_ms || {};
  const health = row.requests ? `成功 ${(100 * row.success_rate).toFixed(1)}% · ${row.requests} 次` : '暂无调用样本';
  return `<div class="model-health-cell"><span>${health}</span>
    <small title="最近 24 小时成功调用首字延迟，包含网络、上游排队与推理耗时">首字 P50 ${ms(ttft.p50)} / P95 ${ms(ttft.p95)}</small>
    <small title="P95 与 P50 的差值，反映请求延迟波动，不等同于网络 RTT 抖动">延迟波动 ${ms(ttft.p95 == null ? null : ttft.p95 - ttft.p50)} · 可用 ${row.available_accounts ?? '—'} 账号</small>
    ${probe ? `<small title="${esc(fmtTime(probe.observed_at))}">检测：${ms(probe.ttft_ms)} · 响应头 ${ms(probe.headers_ms)}</small><small title="增量到达间隔的标准差，包含模型生成与网络传输">输出间隔波动 ${ms(probe.inter_delta_jitter_ms)}</small>` : ''}</div>`;
}
function applyModelDisplay(options) {
  $('#modelShowMultiplier').checked = options.show_multiplier;
  $('#modelShowBusy').checked = options.show_busy;
  const parts = ['model-id'];
  if (options.show_multiplier) parts.push('×1.25');
  if (options.show_busy) parts.push('空闲');
  $('#modelNamePreview').textContent = 'name: ' + parts.join(' · ');
}
async function saveModelDisplay() {
  const fields = [$('#modelShowMultiplier'), $('#modelShowBusy')];
  const options = {show_multiplier:fields[0].checked, show_busy:fields[1].checked};
  fields.forEach(field => { field.disabled = true; });
  try {
    const response = await api('/api/models/display', {method:'PUT', headers:{'Content-Type':'application/json'}, body:JSON.stringify(options)});
    if (!response.ok) throw new Error('展示设置保存失败');
    applyModelDisplay(await response.json());
  } catch (error) { toast(error.message, 'err'); }
  finally { fields.forEach(field => { field.disabled = false; }); }
}
function modelBusyBadge(m) {
  const state = _modelBusy[m.model_id] || {};
  const level = Object.prototype.hasOwnProperty.call(MODEL_BUSY_LABELS, state.busy_level) ? state.busy_level : 'unknown';
  const tip = state.observed_at ? `上游采集：${fmtTime(state.observed_at)}${state.stale ? '（刷新失败，显示上次结果）' : ''}` : '尚未获取上游繁忙程度';
  return `<span class="model-busy ${level}" title="${esc(tip)}">${MODEL_BUSY_LABELS[level]}${state.stale && state.observed_at ? ' · 缓存' : ''}</span>`;
}
function scheduleModelBusy() {
  clearTimeout(_modelBusyTimer);
  _modelBusyTimer = null;
  if (document.hidden || !TOKEN || $('#panel-models').classList.contains('hidden')) return;
  _modelBusyTimer = setTimeout(async () => { await loadModelBusy(); scheduleModelBusy(); }, 50000);
}
async function loadModelBusy() {
  if (_modelBusyLoading || document.hidden || !TOKEN || $('#panel-models').classList.contains('hidden')) return;
  _modelBusyLoading = true;
  try {
    const r = await api('/api/models/busy');
    if (!r.ok) throw new Error('busy fetch failed');
    const d = await r.json();
    _modelBusy = Object.fromEntries((d.items || []).map(m => [m.model_id, {...m, observed_at:d.observed_at, stale:d.stale}]));
    renderModelPage(_modelPage);
  } catch(e) {
    Object.values(_modelBusy).forEach(m => { m.stale = true; });
    renderModelPage(_modelPage);
  } finally { _modelBusyLoading = false; }
}
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) loadModelBusy();
  scheduleModelBusy();
});
function modelPromotionBadges(info) {
  return info.badges.map(b=>{
    const color=/^#[0-9a-f]{6}$/i.test(b.color||'')?b.color:'var(--brand-ink)';
    const label=b.shortLabel||b.label;
    const icon=String(b.label).includes('夜间')?'fa-moon':String(b.label).includes('免费')||String(b.label).includes('限免')?'fa-gift':'fa-tag';
    return `<span class="model-promotion-badge" style="--promotion-color:${color}"><i class="fa-solid ${icon}" aria-hidden="true"></i>${esc(label)}</span>`;
  }).join('');
}
// Re-evaluate on minute boundaries, including when a hidden window resumes.
function refreshModelPromotions(){
  if(!document.hidden&&_modelData.length&&!$('#panel-models').classList.contains('hidden')) renderModelPage(_modelPage);
}
function schedulePromotionRefresh(){
  setTimeout(()=>{refreshModelPromotions();schedulePromotionRefresh();},60000-Date.now()%60000+50);
}
schedulePromotionRefresh();
window.addEventListener('focus',refreshModelPromotions);
window.addEventListener('pageshow',refreshModelPromotions);
document.addEventListener('visibilitychange',refreshModelPromotions);
function modelRow(m) {
  const info=WBModelMetadata.display(m);
  const isFree = info.price === 0;
  const mult = info.price;
  const multDisplay = isFree ? '<span class="px-1.5 py-0.5 rounded text-[10px] font-bold bg-emerald-100 text-emerald-700">FREE</span>'
    : `<span class="text-amber-600 font-medium">${mult==null?'未知':'×'+mult.toFixed(2)}</span>`;
  const original=info.discountMode==='strikethrough'&&info.base!=null&&info.base!==mult?`<del class="model-original-price">×${info.base.toFixed(2)}</del>`:'';
  return `
    <tr class="border-t hover:bg-slate-50">
      <td class="px-4 py-3 font-mono text-xs"><span tabindex="0" class="model-id-description" data-model-tooltip="${esc(m.model_id)}" data-tooltip="${esc(m.model_id)}" data-tooltip-description="${esc(info.description || '上游暂未提供模型描述')}">${esc(m.model_id)}</span><div class="model-promotion-row">${modelPromotionBadges(info)}</div></td>
      <td class="px-4 py-3">${m.level==='system'?'<span class="px-2 py-0.5 rounded text-[10px] bg-blue-100 text-blue-700">系统</span>':'<span class="px-2 py-0.5 rounded text-[10px] bg-purple-100 text-purple-700">用户</span>'}</td>
      <td class="px-4 py-3 model-mult-column">${original}${multDisplay}</td>
      <td class="px-4 py-3 whitespace-nowrap model-busy-column">${modelBusyBadge(m)}</td>
      <td class="px-4 py-3">${modelHealthCell(m.model_id)}</td>
      <td class="px-4 py-3 text-slate-400 text-xs">${esc(m.note||'-')}</td>
      <td class="px-4 py-3 col-status">${m.enabled?'<span class="badge bg-emerald-100 text-emerald-700">启用</span>':'<span class="badge bg-slate-100 text-slate-500">禁用</span>'}</td>
      <td class="px-4 py-3 text-right whitespace-nowrap">
        <button onclick="speedTestModel(${esc(JSON.stringify(m.model_id))}, this)" class="text-sky-600 hover:text-sky-800 text-sm mr-2" title="检测模型延迟与健康（真实请求，可能消耗少量积分）"><i class="fa-solid fa-gauge-high"></i></button>
        <button onclick="toggleModel(${m.id},${!m.enabled})" class="${m.enabled?'text-amber-600 hover:text-amber-800':'text-emerald-600 hover:text-emerald-800'} text-sm mr-2" title="${m.enabled?'禁用':'启用'}"><i class="fa-solid ${m.enabled?'fa-ban':'fa-check'}"></i></button>
        <button onclick="deleteModelConfig(${m.id})" class="text-red-500 hover:text-red-700" title="移除"><i class="fa-solid fa-trash"></i></button>
      </td>
    </tr>`;
}
const MODEL_SORT_FIELDS = ['id','level','mult','busy','success','requests','p50','p95','jitter','accounts','note','enabled'];
function toggleModelSort(field = 'mult'){
  if(!MODEL_SORT_FIELDS.includes(field)) return;
  _modelSort = _modelSort === field+'_asc' ? field+'_desc' : _modelSort === field+'_desc' ? 'default' : field+'_asc';
  try { localStorage.setItem('wb_model_sort',_modelSort); } catch(_) {}
  updateModelSortIcon(); renderModelPage(1);
}
function updateModelSortIcon(){
  document.querySelectorAll('[data-model-sort]').forEach(button=>{
    const field=button.dataset.modelSort, active=_modelSort.startsWith(field+'_');
    const direction=active?(_modelSort.endsWith('_asc')?'ascending':'descending'):'none';
    button.classList.toggle('active',active);
    button.setAttribute('aria-label',button.textContent.trim()+'，'+(direction==='none'?'未排序':direction==='ascending'?'升序':'降序'));
    button.querySelector('i').className='fa-solid '+(active?(direction==='ascending'?'fa-sort-up':'fa-sort-down'):'fa-sort');
    button.closest('th').setAttribute('aria-sort',direction);
  });
  // The health column offers several independent sort fields.
  const selected=document.querySelector('[data-model-sort].active');
  if(selected) selected.closest('th').setAttribute('aria-sort',_modelSort.endsWith('_asc')?'ascending':'descending');
}
function sortModelData(list){
  if(_modelSort === 'default') return list;
  const [field,order]=_modelSort.split('_'), dir=order==='asc'?1:-1;
  const value=m=>{
    const health=_modelHealth[m.model_id]||{}, ttft=health.ttfb_ms||{};
    switch(field){
      case 'id':return m.model_id||'';
      case 'level':return m.level==='system'?0:1;
      case 'mult':return WBModelMetadata.display(m).price;
      case 'busy':return ({idle:0,normal:0,busy:1,congested:2,unavailable:3})[_modelBusy[m.model_id]?.busy_level] ?? null;
      case 'success':return health.requests ? health.success_rate : null;
      case 'requests':return health.requests ?? 0;
      case 'p50':return ttft.p50 ?? null;
      case 'p95':return ttft.p95 ?? null;
      case 'jitter':return ttft.p95==null||ttft.p50==null?null:ttft.p95-ttft.p50;
      case 'accounts':return health.available_accounts ?? null;
      case 'note':return m.note||'';
      case 'enabled':return Number(Boolean(m.enabled));
      default:return null;
    }
  };
  return list.slice().sort((a,b)=>{
    const av=value(a),bv=value(b);
    // Missing observations stay at the end in both directions.
    if(av==null&&bv!=null) return 1;
    if(bv==null&&av!=null) return -1;
    const delta=av==null?0:typeof av==='string'?av.localeCompare(bv,'zh-CN',{numeric:true}):av-bv;
    return delta*dir||(a.model_id||'').localeCompare(b.model_id||'')||a.id-b.id;
  });
}
async function loadModels(){
  const r = await api("/api/models/configs"); if(!r.ok) return;
  const d = await r.json();
  try {
    const display = await api('/api/models/display');
    if (display.ok) applyModelDisplay(await display.json());
  } catch (_) {}
  loadModelHealth();
  _modelData = d.items || [];
  // 恢复上次停留的页码与排序（浏览器刷新 / 操作后保持）
  try { _modelPage = parseInt(localStorage.getItem("wb_model_page") || "1") || 1; } catch(e) {}
  try {
    const s = localStorage.getItem("wb_model_sort");
    if(s === 'default' || MODEL_SORT_FIELDS.some(field=>s===field+'_asc'||s===field+'_desc')) _modelSort = s;
  } catch(e) {}
  updateModelSortIcon();
  renderModelPage(_modelPage);
  loadModelBusy().finally(loadModelDescriptions);
}
function renderModelPage(p) {
  const term = (_modelTerm = ($("#modelSearch") ? $("#modelSearch").value : "").trim().toLowerCase());
  const filtered = term ? _modelData.filter(m => (m.model_id||"").toLowerCase().includes(term) || (m.note||"").toLowerCase().includes(term)) : _modelData;
  const data = sortModelData(filtered);
  const total = data.length, totalPages = Math.max(1, Math.ceil(total / PS));
  p = Math.min(Math.max(1, p), totalPages);
  _modelPage = p;  // 记住当前页，供后续操作 / 刷新恢复
  try { localStorage.setItem("wb_model_page", String(p)); } catch(e) {}
  const slice = data.slice((p - 1) * PS, p * PS);
  $("#modelBody").innerHTML = slice.map(modelRow).join("") ||
    `<tr><td colspan="8" class="px-4 py-8 text-center text-slate-400">${term ? "无匹配的模型" : "还没有模型配置，点击「从后端同步模型」拉取可用模型列表"}</td></tr>`;
  $("#modelPager").innerHTML = pagerHtml(total, p, totalPages, "renderModelPage");
}
async function syncModels(){
  toast("正在从后端同步模型列表...","ok");
  try{
    const r = await api("/api/models/sync",{method:"POST"});
    const d = await r.json();
    if(!r.ok){ toast(`同步失败: ${d.detail||""}`,"err"); return; }
    toast(`同步完成: 新增 ${d.added} 个，更新倍率 ${d.updated} 个，共 ${d.total_in_db} 个（${d.enabled} 个启用）`);
    loadModels();
  } catch(e){ toast("同步异常: "+e.message,"err"); }
}
async function toggleModel(id, enabled){
  const r = await api("/api/models/"+id,{method:"PATCH",headers:{"Content-Type":"application/json"},body:JSON.stringify({enabled})});
  toast(r.ok?(enabled?"已启用":"已禁用"):"操作失败", r.ok?"ok":"err");
  if(r.ok) loadModels();
}
async function deleteModelConfig(id){ if(!await uiConfirm({message:"确认移除该模型配置？移除后该模型将被过滤。", title:"移除模型配置"}))return; const r=await api("/api/models/"+id,{method:"DELETE"}); toast(r.ok?"已移除":"失败",r.ok?"ok":"err"); if(r.ok) loadModels(); }
async function enableAllModels(enabled){
  if (_modelBatchBusy) return;
  if (!await uiConfirm({title:enabled?'全部启用模型':'全部禁用模型', message:enabled?'启用全部系统模型？':'禁用后所有系统模型将无法被调用。继续？', danger:!enabled})) return;
  _modelBatchBusy = true;
  try {
  const r = await api("/api/models/batch-toggle",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({enabled,level:"system"})});
  const d = await r.json().catch(()=>({}));
  toast(`${enabled?'启用':'禁用'}了 ${d.updated||0} 个模型`, r.ok?"ok":"err");
  if(r.ok) loadModels();
  } catch(e) { toast(e.message, 'err'); }
  finally { _modelBatchBusy = false; }
}
let _modelBatchBusy = false;
async function speedTestModel(modelId, btn){
  if(_modelProbeBusy || (btn && btn.disabled)) return;
  _modelProbeBusy = true;
  const old = btn ? btn.innerHTML : "";
  if(btn){ btn.disabled = true; btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i>'; }
  try{
    const r = await api("/api/models/speed-test",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({model:modelId})});
    const d = await r.json();
    if(!r.ok){ toast(`测速失败(${modelId}): ${esc(d.detail||"")}`,"err"); return; }
    _modelProbes[modelId] = d;
    await loadModelHealth();
    const ttft = d.ttft_ms!=null ? d.ttft_ms+"ms" : "—";
    const sp = d.speed_tps!=null ? d.speed_tps+" t/s" : "—";
    const comp = d.completion_tokens!=null ? d.completion_tokens : (d.total_tokens??0);
    const prompt = d.prompt_tokens!=null ? d.prompt_tokens : "—";
    toast(`<b>${esc(modelId)}</b> 测速：首字 ${ttft} · 提示 ${prompt} / 补全 ${comp} tok · ${sp}` + (d.account?` · 账号 ${esc(d.account)}`:""), "ok");
  }catch(e){ toast("测速异常: "+e.message,"err"); }
  finally{ _modelProbeBusy = false; if(btn){ btn.disabled=false; btn.innerHTML = old; } }
}
