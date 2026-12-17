/* ==================== 自研确认框（替换原生 confirm）====================
 * 原生 confirm 有三大问题：样式无法控制、阻塞主线程、移动端样式丑陋。
 * 这里用 Promise 化实现：await uiConfirm({...}) 返回 true/false。
 * 用法：if (!await uiConfirm({ title, message, danger:true })) return;
 */


// 点击空白处收起所有下拉
document.addEventListener("click", () => {
  document.querySelectorAll(".ui-select.open").forEach(x => x.classList.remove("open"));
});


/* ==================== 图表 tooltip ==================== */
function _ensureTip() {
  let t = $("#chartTip");
  if (!t) {
    t = document.createElement("div");
    t.id = "chartTip";
    t.role = 'tooltip';
    t.addEventListener('pointerenter', () => clearTimeout(_chartTipTimer));
    t.addEventListener('pointerleave', hideTip);
    document.body.appendChild(t);
  }
  return t;
}
let _chartTipTimer = null;
function showTip(ev, html) {
  clearTimeout(_chartTipTimer);
  const t = _ensureTip();
  t.innerHTML = html;
  t.style.display = "block";
  const r = t.getBoundingClientRect();
  t.style.left = Math.max(8, Math.min(innerWidth - r.width - 8, ev.clientX - r.width / 2)) + 'px';
  t.style.top = Math.max(8, Math.min(innerHeight - r.height - 8, ev.clientY > r.height + 16 ? ev.clientY - r.height - 12 : ev.clientY + 12)) + 'px';
}
function dismissChartTip() {
  clearTimeout(_chartTipTimer);
  const t = $("#chartTip");
  if (t) t.style.display = "none";
}
function hideTip() {
  clearTimeout(_chartTipTimer);
  _chartTipTimer = setTimeout(() => {
    const t = $('#chartTip'), selection = getSelection();
    if (t?.matches(':hover') || selection && !selection.isCollapsed && t?.contains(selection.anchorNode)) return;
    dismissChartTip();
  }, 300);
}
document.addEventListener('click', e => {
  if (!e.target.closest('#chartTip, .chart-hit')) dismissChartTip();
});
document.addEventListener('keydown', e => { if (e.key === 'Escape') dismissChartTip(); });
document.addEventListener('scroll', e => { if (!$('#chartTip')?.contains(e.target)) dismissChartTip(); }, true);
window.addEventListener('resize', dismissChartTip);

// 启动：只有 401/403 才认定 token 失效；其它错误保留登录态，
// 否则任何一个接口偶发 500 都会把用户踢回登录页（且清掉 token）。
if (TOKEN && !new URLSearchParams(location.search).has("desktop")) {
  api("/api/accounts").then(r => {
    if (r.ok) { enterApp(); return; }
    if (r.status === 401 || r.status === 403) {
      if (window.WBAndroid || window.pywebview?.api) return;
      logout(); return;
    }
    // 其它状态：先进应用，由各面板自己提示错误
    enterApp();
    toast("部分数据加载失败（HTTP " + r.status + "），可稍后重试", "err");
  }).catch(e => {
    // 网络异常也不清 token，允许用户手动重试
    enterApp();
    toast("网络异常：" + (e && e.message ? e.message : e), "err");
  });
} else { /* 显示登录 */ }
