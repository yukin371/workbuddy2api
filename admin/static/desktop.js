/* Release Markdown is rendered locally and sanitized before insertion. */
window.WBDesktop = (() => {
  let native = false, initialized = false, checking = false, releases = null, dialog, poll, startupPrompt = false, startupRequested = false, installRequested = false;
  const prompted = new Set();
  const versionButton = () => document.getElementById('appVersion');
  const side = document.getElementById('appSide');
  const footer = side.querySelector('.side-foot');
  const navigation = document.getElementById('sideNav');
  const compactSidebar = matchMedia('(max-width:900px)');
  function positionFooter() {
    if (compactSidebar.matches) {
      navigation.appendChild(footer);
    } else {
      side.appendChild(footer);
    }
  }
  compactSidebar.addEventListener('change', positionFooter);
  positionFooter();
  const element = (tag, text, className) => {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent = text; if (className) el.className = className;
    return el;
  };
  const button = (text, action, primary = false) => {
    const el = element('button', text, primary ? 'primary' : '');
    el.type = 'button'; el.addEventListener('click', action); return el;
  };
  const link = (text, url) => {
    const el = element('a', text);
    const base = (releases?.releases_url || '').replace(/\/$/, '');
    if (url && base && (url === base || url.startsWith(`${base}/`))) {
      el.href = url; el.target = '_blank'; el.rel = 'noopener noreferrer';
    }
    return el;
  };
  function label() {
    if (!releases) return;
    versionButton().textContent = `v${releases.version} · ${releases.available ? '发现新版本' : '检查更新'}`;
    versionButton().classList.toggle('has-update', !!releases.available);
  }
  async function check(auto = false, cached = false) {
    startupRequested ||= auto;
    if (checking) return;
    checking = true;
    try {
      if (native) releases = await pywebview.api.check_updates(!auto && !cached);
      else {
        const response = await api('/api/app/releases' + (cached ? '?refresh=0' : '?refresh=1'));
        if (!response.ok) throw new Error(`检查失败（HTTP ${response.status}）`);
        releases = await response.json();
      }
      label();
      if (dialog?.open) render();
      if (!cached && startupRequested && !releases.startup_prompt_handled && releases.available && releases.latest) {
        const tag = releases.latest.tag;
        if (native && releases.auto_update && releases.latest.installable && !prompted.has(`auto:${tag}`)) {
          prompted.add(`auto:${tag}`);
          showUpdates(true);
          autoInstall(releases.latest);
        } else if (!prompted.has(tag)) {
          prompted.add(tag);
          showUpdates(true);
        }
      }
    } catch (error) {
      if (releases) releases.error = error.message;
      else releases = {version:'—', releases:[], error:error.message};
      if (dialog?.open) render();
    } finally { checking = false; startupRequested = false; }
  }
  function render() {
    dialog.replaceChildren();
    const header = element('div', undefined, 'wb-update-header');
    header.append(element('h2', startupPrompt ? '发现新版本' : '版本与更新'), button('关闭', () => dialog.close()));
    dialog.append(header, element('p', `当前版本 v${releases?.version || '…'} · 更新由你决定`, 'wb-update-meta'));
    if (releases?.error) dialog.append(element('p', releases.error, 'wb-update-meta'));
    if (native) {
      const toggle = element('label', undefined, 'wb-update-toggle');
      const box = element('input'); box.type = 'checkbox'; box.checked = !!releases?.auto_update;
      box.addEventListener('change', async () => {
        try {
          const result = await pywebview.api.set_auto_update(box.checked);
          if (releases) releases.auto_update = !!result.auto_update;
        } catch (error) { box.checked = !box.checked; }
      });
      toggle.append(box, element('span', '自动更新：启动时及每 5 小时自动检查、下载并安装新版本'));
      dialog.append(toggle);
      if (releases?.autostart_available) {
        const auto = element('label', undefined, 'wb-update-toggle'), abox = element('input');
        abox.type = 'checkbox'; abox.checked = !!releases?.autostart;
        abox.addEventListener('change', async () => { try { const r = await pywebview.api.set_autostart(abox.checked); if (r.error) throw new Error(r.error); if (releases) releases.autostart = !!r.autostart; } catch (error) { abox.checked = !abox.checked; document.getElementById('wbUpdateStatus').textContent = error.message; } });
        auto.append(abox, element('span', '开机自启：登录 Windows 后自动在托盘运行本地服务')); dialog.append(auto);
      }
      if (releases?.portable_sync_available) {
        const portable = element('label', undefined, 'wb-update-toggle');
        const pbox = element('input'); pbox.type = 'checkbox'; pbox.checked = !!releases?.portable_sync;
        pbox.addEventListener('change', async () => {
          const status = document.getElementById('wbUpdateStatus');
          try {
            const result = await pywebview.api.set_portable_sync(pbox.checked);
            if (result.error) throw new Error(result.error);
            if (releases) releases.portable_sync = !!result.portable_sync;
            if (status) status.textContent = result.portable_sync
              ? '已开启便携数据备份：账号与配置会同步到 EXE 同目录 data/，请勿上传或分享该文件夹'
              : '已关闭便携数据备份：不再写入 data/；已有文件如需清除请手动删除';
          } catch (error) {
            pbox.checked = !pbox.checked;
            if (status) status.textContent = error.message;
          }
        });
        portable.append(pbox, element('span', '便携数据备份：同步账号与配置到 EXE 同目录 data/（含敏感凭据，复制文件夹可迁移）'));
        dialog.append(portable);
      }
      const channels = element('div', undefined, 'wb-update-channels');
      channels.append(element('span', '更新渠道', 'wb-update-meta'));
      for (const [value, text, hint] of [['stable', '稳定版', '只接收正式版'], ['beta', '测试版', '包含预发布版本']]) {
        const active = (releases?.channel || 'stable') === value;
        const choice = button(text, async () => {
          if (active) return;
          try {
            const result = await pywebview.api.set_update_channel(value);
            if (result.error) throw new Error(result.error);
            if (releases) releases.channel = result.channel;
            await check(false, true);
          } catch (error) {
            const status = document.getElementById('wbUpdateStatus');
            if (status) status.textContent = error.message;
          }
        });
        choice.classList.toggle('active', active); choice.setAttribute('aria-pressed', String(active)); choice.title = hint;
        channels.append(choice);
      }
      dialog.append(channels, element('p', '稳定版仅推送正式版，减少更新打扰；测试版提前接收预发布版本。', 'wb-update-meta'));
    }
    const actions = element('div', undefined, 'wb-update-actions');
    actions.append(button('重新检查', () => check()), link('打开 Releases', releases?.releases_url || ''));
    const latest = releases?.latest;
    if (!native && latest?.asset) {
      actions.append(link(startupPrompt ? '立即更新' : window.WBMobile ? '下载最新版 APK' : '下载最新版 EXE', latest.asset.browser_download_url));
    }
    if (native && latest?.installable) {
      const download = button(startupPrompt ? '立即更新' : '下载最新版', async () => {
        download.disabled = true;
        try {
          installRequested = startupPrompt;
          const result = await pywebview.api.download_update(latest.id);
          if (result.error) { installRequested = false; status.textContent = result.error; }
          else watchDownload();
        } catch (error) { installRequested = false; status.textContent = error.message; }
        finally { download.disabled = false; }
      }, true);
      actions.append(download);
    } else if (latest && !latest.installable) {
      dialog.append(element('p', window.WBMobile ? '该版本尚未提供 Android APK 或校验文件，可在 Releases 查看。' : '该版本尚未提供 Windows EXE 或校验文件，可在 Releases 查看。', 'wb-update-meta'));
    }
    dialog.append(actions);
    if (startupPrompt && latest) {
      const defer = element('div', undefined, 'wb-update-actions');
      defer.append(button('暂不更新', () => dialog.close()));
      dialog.append(defer);
      dialog.append(element('p', native ? '立即更新将下载并校验安装包，然后重启客户端。' : '立即更新将打开安装包下载，安装由系统确认。', 'wb-update-meta'));
    }
    const status = element('p', releases?.update?.message || '', 'wb-update-meta');
    status.id = 'wbUpdateStatus'; dialog.append(status);
    const install = button('重启并安装更新', async () => {
      install.disabled = true;
      try {
        const result = await pywebview.api.apply_update();
        if (result.error) status.textContent = result.error;
      } catch (error) { status.textContent = error.message; }
      finally { install.disabled = false; }
    }, true);
    install.id = 'wbUpdateInstall'; install.hidden = !native || !releases?.update?.ready; dialog.append(install);
    if (latest) dialog.append(releaseNotes(latest, '最新版本'));
    const history = element('div', undefined, 'wb-update-history');
    history.append(element('h3', '历史版本'));
    for (const row of releases?.releases || []) {
      if (row.id !== latest?.id) history.append(releaseNotes(row));
    }
    if (!releases?.releases?.length) history.append(element('p', '暂无已发布版本。', 'wb-update-meta'));
    if (native && releases?.rollback_versions?.length) {
      const rollbackBox = element('div', undefined, 'wb-update-history');
      rollbackBox.append(element('h3', '本机可回滚版本'));
      for (const item of releases.rollback_versions) {
        const line = element('div', undefined, 'wb-update-actions');
        line.append(element('span', `v${item.version} · ${item.saved_at ? new Date(item.saved_at).toLocaleString() : '已保留'}`));
        const go = button('回滚到此版本', async () => { go.disabled = true; try { const r = await pywebview.api.rollback_update(item.version); if (r?.error) throw new Error(r.error); status.textContent = '正在重启并回滚到 v' + item.version + '…'; } catch (e) { go.disabled = false; status.textContent = e.message; } });
        line.append(go); rollbackBox.append(line);
      }
      dialog.append(rollbackBox);
    }
    dialog.append(history);
    if (native) {
      const runtime = element('p', releases?.runtime || '运行环境正在准备…', 'wb-update-meta');
      runtime.id = 'wbRuntimeStatus'; dialog.append(runtime);
      dialog.append(button('重试准备运行环境', () => pywebview.api.retry_runtime()));
      watchDownload();
    }
  }
  function releaseNotes(row, heading) {
    const item = element('section', undefined, 'wb-update-release');
    const notes = element('div', undefined, 'wb-release-markdown');
    if (window.WBReleaseNotes) WBReleaseNotes.render(notes, row.body);
    else notes.textContent = row.body || '暂无更新说明';
    item.append(element('h3', `${heading ? heading + ' · ' : ''}${row.name || row.tag}`),
      element('p', `${row.tag} · ${row.date ? new Date(row.date).toLocaleString() : ''}`, 'wb-update-meta'),
      notes, link('查看此版本', row.url));
    return item;
  }
  async function autoInstall(latest) {
    installRequested = true;
    try {
      const result = await pywebview.api.download_update(latest.id);
      if (result.error) {
        installRequested = false;
        const status = document.getElementById('wbUpdateStatus');
        if (status) status.textContent = result.error;
      } else watchDownload();
    } catch (error) {
      installRequested = false;
      const status = document.getElementById('wbUpdateStatus');
      if (status) status.textContent = error.message;
    }
  }
  function watchDownload() {
    clearInterval(poll);
    let polling = false;
    poll = setInterval(async () => {
      if (!dialog?.open && !installRequested) { clearInterval(poll); return; }
      if (polling) return;
      polling = true;
      try {
        const result = await pywebview.api.update_status();
        document.getElementById('wbUpdateStatus').textContent = result.message;
        document.getElementById('wbRuntimeStatus').textContent = result.runtime;
        document.getElementById('wbUpdateInstall').hidden = !result.ready;
        if (releases) releases.update = result;
        if (installRequested && result.ready) {
          installRequested = false;
          const applied = await pywebview.api.apply_update();
          if (applied.error) document.getElementById('wbUpdateStatus').textContent = applied.error;
        } else if (!result.busy && !result.ready) installRequested = false;
      } catch (_) {
        const status = document.getElementById('wbUpdateStatus');
        if (status) status.textContent = '更新状态暂不可用，请稍后重试';
      } finally { polling = false; }
    }, 1000);
  }
  async function ensureReleaseNotes() {
    if (window.WBReleaseNotes) return;
    try { await window.WBLazy?.releaseNotes(); } catch (_) { /* 回退为纯文本更新说明 */ }
  }
  async function showUpdates(auto = false) { startupPrompt = auto; await ensureReleaseNotes();
    if (!dialog) {
      dialog = element('dialog', undefined, 'wb-update-dialog');
      dialog.setAttribute('aria-label', '版本与更新'); document.body.append(dialog); dialog.addEventListener('click', e => { if (e.target === dialog) dialog.close(); });
      dialog.addEventListener('close', () => { installRequested = false; clearInterval(poll); });
    }
    render(); if (!dialog.open) dialog.showModal();
  }
  async function openUpdates() { await showUpdates(); await check(false, true); }
  let surfaceTimer; function syncSurface() { if (native) Promise.resolve(pywebview.api.sync_surface?.()).catch(() => {}); }
  function scheduleSurface() { clearTimeout(surfaceTimer); surfaceTimer = setTimeout(syncSurface, 80); }
  addEventListener('resize', scheduleSurface); addEventListener('focus', scheduleSurface); document.addEventListener('visibilitychange', () => { if (!document.hidden) scheduleSurface(); });
  async function initializeNative() {
    if (initialized) return; initialized = true; native = true;
    document.documentElement.classList.add('native-window'); scheduleSurface(); setTimeout(scheduleSurface, 350);
    const controls = element('div', undefined, 'window-controls');
    for (const [action, text, label] of [['minimize','−','最小化'], ['maximize','□','最大化或还原'], ['close','×','关闭窗口']]) {
      const control = button(text, () => { pywebview.api.window_action(action); scheduleSurface(); setTimeout(scheduleSurface, 260); });
      control.setAttribute('aria-label', label);
      controls.append(control);
    }
    if (!document.querySelector('.window-controls')) document.querySelector('.topbar-actions').append(controls);
    if (!document.querySelector('.window-resize')) for (const edge of ['top','right','bottom','left','top-left','top-right','bottom-left','bottom-right']) {
      const handle = element('div', undefined, `window-resize resize-${edge}`);
      handle.setAttribute('aria-hidden', 'true');
      handle.addEventListener('mousedown', event => { if (event.button === 0) { event.preventDefault(); pywebview.api.window_action(`resize-${edge}`); scheduleSurface(); } });
      document.body.append(handle);
    }
    try {
      await ensureLocalSession();
      // Existing persisted token may already have entered the application.
      if (document.getElementById('app').classList.contains('hidden')) enterApp();
      document.getElementById('localBoot')?.remove();
      document.getElementById('topbarMode').textContent = '本地运行';
    } catch (error) {
      document.getElementById('localBootStatus').textContent = `本地连接失败：${error.message}`;
      initialized = false;
    }
    check(true);
  }
  fetch('/api/app/version').then(r => r.json()).then(data => { if (!releases) { releases = {...data, releases:[]}; label(); } }).catch(() => {});
  window.addEventListener('pywebviewready', initializeNative);
  document.getElementById('sideNav').addEventListener('click', event => {
    const item = event.target.closest('[data-tab]'); if (item) document.getElementById('topbarTitle').textContent = [...item.childNodes] .filter(node => node.nodeType === Node.TEXT_NODE).map(node => node.textContent).join('').trim();
  });
  if (window.pywebview?.api) initializeNative();
  return {openUpdates, retryLocal: initializeNative, checkUpdatesAtStartup: () => check(true)};
})();