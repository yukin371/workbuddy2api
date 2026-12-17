"""Startup splash screen HTML shown before the console is ready."""
from __future__ import annotations

from desktop.common import VERSION

SPLASH = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>
*{box-sizing:border-box}body{margin:0;background:linear-gradient(135deg,#e6f6f0,#f5f7fa 55%,#e8effa);color:#172b29;font:15px 'Segoe UI','Microsoft YaHei',sans-serif;display:grid;place-items:center;min-height:100vh}
main{width:min(480px,90vw);padding:40px;background:#fffffff0;border:1px solid white;border-radius:28px;box-shadow:0 20px 70px #163c3020}.tag{color:#148665;font-size:12px;letter-spacing:2px}h1{font-size:28px;margin:10px 0 26px}p{color:#657670;line-height:1.8}.bar{height:5px;background:#e6f5ed;border-radius:6px;overflow:hidden}.bar:after{content:'';display:block;width:40%;height:100%;background:#148665;animation:load 1.3s infinite}@keyframes load{to{transform:translateX(260%)}}
button{padding:11px 16px;border:0;border-radius:10px;cursor:pointer;background:#e8f5ef;color:#146e55;margin:4px 6px 4px 0}.hint{font-size:12px;color:#8a9792}textarea{width:100%;height:190px;border:1px solid #d7e4dd;border-radius:10px;padding:12px;resize:vertical}
</style><div class="pywebview-drag-region" style="position:fixed;top:0;left:0;right:100px;height:36px"></div><div style="position:fixed;top:0;right:0"><button aria-label="最小化" onclick="pywebview.api.window_action('minimize')">−</button><button aria-label="关闭窗口" onclick="pywebview.api.window_action('close')">×</button></div><main><div class="tag">你的本地 AI 网关</div><h1>WorkBuddy2API</h1><p class="hint">v__VERSION__</p><p id="status">正在启动本地服务…</p><div class="bar" id="bar"></div><p class="hint">就绪后自动进入工作台，无需登录管理台。<br>首次运行可能稍慢，请保留账号数据。</p>
<button onclick="pywebview.api.retry_start()">重试启动</button><button id="diagnosticButton" hidden onclick="showDiagnostic()">启动诊断</button><section id="diagnostic" hidden><p>服务尚未启动也可复制或导出诊断。</p><textarea id="report" readonly aria-label="启动诊断"></textarea><button onclick="copyReport()">复制诊断</button><button onclick="downloadReport()">导出诊断</button></section></main>
<script>
const began=Date.now();let reading=false;
async function showDiagnostic(){try{const r=await pywebview.api.startup_diagnostic();document.getElementById('report').value=r.report;document.getElementById('diagnostic').hidden=false}catch(e){document.getElementById('status').textContent='诊断暂不可用，请重试'}}
function copyReport(){const r=document.getElementById('report');r.select();document.execCommand('copy')}
function downloadReport(){const u=URL.createObjectURL(new Blob([document.getElementById('report').value],{type:'text/plain;charset=utf-8'}));const a=document.createElement('a');a.href=u;a.download='workbuddy-startup-diagnostic.txt';a.click();setTimeout(()=>URL.revokeObjectURL(u),1000)}
setInterval(async()=>{if(reading||!window.pywebview?.api)return;reading=true;try{const s=await pywebview.api.startup_status();document.getElementById('status').textContent=s.message;document.getElementById('diagnosticButton').hidden=!(s.failed||Date.now()-began>30000);document.getElementById('bar').hidden=s.failed}catch(e){}finally{reading=false}},1000);
</script></html>""".replace("__VERSION__", VERSION)
