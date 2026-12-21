window.WBPhone = (() => {
  const patterns = {'86': /^1[3-9][0-9]{9}$/, '852': /^[4-9][0-9]{7}$/, '853': /^6[0-9]{7}$/};
  function read(key) {
    try {
      const state = JSON.parse(sessionStorage.getItem(key));
      return state && Date.now() - state.savedAt < 20 * 60 * 1000 ? state : {};
    } catch (_) { return {}; }
  }
  function save(key, state) {
    try { sessionStorage.setItem(key, JSON.stringify({...state, savedAt: Date.now()})); } catch (_) {}
    const c = String(state?.country || '86'), m = String(state?.mobile || '').replace(/\D/g, '');
    if (valid(c, m)) remember(c, m);
  }
  function clear(key) { try { sessionStorage.removeItem(key); } catch (_) {} }
  function valid(country, mobile) { return !!patterns[country] && patterns[country].test(mobile); }
  const HISTORY_KEY = 'wb_phone_history_v1';
  function readHistory() {
    try {
      const list = JSON.parse(localStorage.getItem(HISTORY_KEY) || '[]');
      return Array.isArray(list) ? list.filter(x => x && typeof x.number === 'string' && x.number).slice(0, 10) : [];
    } catch (_) { return []; }
  }
  function remember(country, mobile) {
    try {
      const list = readHistory().filter(x => !(x.number === mobile && (x.country || '86') === country));
      list.unshift({country, number: mobile});
      localStorage.setItem(HISTORY_KEY, JSON.stringify(list.slice(0, 10)));
    } catch (_) {}
  }
  function mask(country, number) {
    const n = String(number || '').replace(/\D/g, '');
    if (!n) return '';
    const keep = (country === '86' ? 4 : 2);
    return n.length > keep + 2 ? n.slice(0, n.length - keep - 2) + '****' + n.slice(-keep)
      : n.slice(0, 1) + '****' + n.slice(-1);
  }
  function clearHistory() {
    try { localStorage.removeItem(HISTORY_KEY); } catch (_) {}
  }
  let active = null;
  function closeRegion() {
    if (!active) return;
    active.menu.hidden = true;
    active.root.append(active.menu);
    active.menu.classList.remove('wb-region-floating');
    active.menu.style.left = ''; active.menu.style.top = '';
    active.trigger.setAttribute('aria-expanded', 'false');
    active = null;
  }
  document.addEventListener('pointerdown', event => {
    if (active && !active.root.contains(event.target) && !active.menu.contains(event.target)) closeRegion();
    if (!event.target.closest?.('.wb-phone-suggest')) closeSuggest();
  });
  window.addEventListener('resize', closeRegion);
  document.addEventListener('scroll', closeRegion, true);
  function syncRegion(select) { select?._wbRegion?.render(); }
  function mountSuggest(select, input) {
    if (!input || input._wbSuggest) return;
    const menu = document.createElement('div');
    menu.className = 'wb-phone-suggest'; menu.hidden = true;
    menu.setAttribute('role', 'listbox'); menu.setAttribute('aria-label', '输入过的手机号');
    document.body.append(menu);
    let items = [], activeIndex = -1;
    const close = () => {
      if (menu.hidden && activeIndex < 0) return;
      menu.hidden = true; activeIndex = -1; input.setAttribute('aria-expanded', 'false');
    };
    const paint = () => {
      [...menu.children].forEach((btn, i) => {
        btn.classList.toggle('active', i === activeIndex);
        btn.setAttribute('aria-selected', String(i === activeIndex));
      });
    };
    const pick = item => {
      select.value = ['86','852','853'].includes(item.country) ? item.country : '86';
      select.dispatchEvent(new Event('change', {bubbles: true}));
      input.value = item.number;
      input.dispatchEvent(new Event('input', {bubbles: true}));
      close(); input.focus();
      try { input.setSelectionRange(item.number.length, item.number.length); } catch (_) {}
    };
    const show = () => {
      if (document.activeElement !== input) return;
      const country = select.value || '86';
      const q = (input.value || '').replace(/\D/g, '');
      const history = readHistory();
      const sameRegion = history.filter(x => (x.country || '86') === country);
      const pool = sameRegion.length ? sameRegion : history;
      const list = q ? pool.filter(x => x.number.includes(q)) : pool;
      if (!list.length || (list.length === 1 && q === list[0].number)) { close(); return; }
      items = list;
      menu.replaceChildren(...list.map((item, i) => {
        const btn = document.createElement('button');
        btn.type = 'button'; btn.className = 'wb-phone-option'; btn.tabIndex = -1;
        btn.setAttribute('role', 'option'); btn.setAttribute('aria-selected', 'false');
        const number = document.createElement('span'); number.textContent = mask(item.country, item.number);
        const code = document.createElement('span'); code.className = 'wb-phone-code';
        code.textContent = '+' + (item.country || '86');
        btn.append(number, code);
        btn.onpointerdown = event => { event.preventDefault(); activeIndex = i; pick(item); };
        btn.onmouseenter = () => { activeIndex = i; paint(); };
        return btn;
      }));
      const rect = input.getBoundingClientRect();
      menu.hidden = false; input.setAttribute('aria-expanded', 'true');
      menu.style.width = Math.max(rect.width, 180) + 'px';
      menu.style.left = Math.max(8, Math.min(rect.left, innerWidth - menu.offsetWidth - 8)) + 'px';
      menu.style.top = Math.min(rect.bottom + 4, innerHeight - menu.offsetHeight - 8) + 'px';
      paint();
    };
    input.autocomplete = 'off'; input.setAttribute('autocorrect', 'off');
    input.setAttribute('autocapitalize', 'off'); input.setAttribute('spellcheck', 'false');
    input.setAttribute('aria-autocomplete', 'list'); input.setAttribute('aria-expanded', 'false');
    input.addEventListener('focus', show);
    input.addEventListener('click', show);
    input.addEventListener('input', () => { activeIndex = -1; show(); });
    input.addEventListener('blur', () => setTimeout(close, 120));
    input.addEventListener('keydown', event => {
      if (menu.hidden || !items.length) return;
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        activeIndex = event.key === 'ArrowDown' ? (activeIndex + 1) % items.length
          : (activeIndex <= 0 ? items.length - 1 : activeIndex - 1);
        paint();
      } else if (event.key === 'Enter' && activeIndex >= 0) {
        event.preventDefault(); pick(items[activeIndex]);
      } else if (event.key === 'Escape') {
        event.stopPropagation(); close();
      }
    });
    document.addEventListener('scroll', close, true);
    window.addEventListener('resize', close);
    input._wbSuggest = {close, show};
  }
  function closeSuggest() {
    document.querySelectorAll('.wb-phone-suggest').forEach(menu => { menu.hidden = true; });
    document.querySelectorAll('[aria-autocomplete="list"]').forEach(el => el.setAttribute('aria-expanded', 'false'));
  }
  function mountRegion(select, input) {
    if (select._wbRegion) return syncRegion(select);
    const root = document.createElement('div'); root.className = 'wb-region';
    select.before(root); root.append(select);
    select.classList.add('wb-region-native'); select.tabIndex = -1; select.setAttribute('aria-hidden', 'true');
    const trigger = document.createElement('button'); trigger.type = 'button'; trigger.className = 'wb-region-trigger';
    trigger.setAttribute('aria-haspopup', 'listbox'); trigger.setAttribute('aria-expanded', 'false');
    const menu = document.createElement('div'); menu.className = 'wb-region-menu'; menu.hidden = true;
    menu.id = select.id + '-options'; menu.setAttribute('role', 'listbox'); menu.setAttribute('aria-label', '手机区号');
    trigger.setAttribute('aria-controls', menu.id);
    const names = {'86':'中国大陆', '852':'中国香港', '853':'中国澳门'};
    const options = [...select.options].map(option => {
      const button = document.createElement('button'); button.type = 'button'; button.className = 'wb-region-option';
      button.setAttribute('role', 'option'); button.dataset.value = option.value;
      const code = document.createElement('strong'); code.textContent = '+' + option.value;
      const region = document.createElement('span'); region.textContent = names[option.value];
      button.append(code, region); menu.append(button);
      button.onclick = () => {
        select.value = option.value; select.dispatchEvent(new Event('change', {bubbles:true}));
        closeRegion(); trigger.focus();
      };
      button.onkeydown = event => {
        const index = options.indexOf(button);
        const next = event.key === 'ArrowDown' ? (index + 1) % options.length
          : event.key === 'ArrowUp' ? (index + options.length - 1) % options.length
          : event.key === 'Home' ? 0 : event.key === 'End' ? options.length - 1 : -1;
        if (next >= 0) { event.preventDefault(); options[next].focus(); }
        if (event.key === 'Tab') closeRegion();
      };
      return button;
    });
    const render = () => {
      trigger.textContent = '+' + select.value;
      trigger.setAttribute('aria-label', '手机区号 +' + select.value + ' ' + names[select.value]);
      options.forEach(option => option.setAttribute('aria-selected', String(option.dataset.value === select.value)));
      if (input) { input.maxLength = select.value === '86' ? 11 : 8; input.placeholder = input.maxLength + ' 位手机号'; }
    };
    trigger.onclick = () => {
      const opening = menu.hidden; closeRegion();
      if (opening) {
        active = {root, trigger, menu}; menu.hidden = false; trigger.setAttribute('aria-expanded', 'true');
        const bounds = trigger.getBoundingClientRect();
        document.body.append(menu); menu.classList.add('wb-region-floating');
        const width = menu.offsetWidth, height = menu.offsetHeight;
        menu.style.left = Math.max(12, Math.min(bounds.left, innerWidth - width - 12)) + 'px';
        menu.style.top = Math.max(12, bounds.bottom + height + 6 <= innerHeight - 12
          ? bounds.bottom + 6 : bounds.top - height - 6) + 'px';
        options.find(option => option.dataset.value === select.value)?.focus();
      }
    };
    trigger.onkeydown = event => {
      if (['ArrowDown', 'ArrowUp'].includes(event.key)) { event.preventDefault(); if (menu.hidden) trigger.click(); }
    };
    const dismiss = event => {
      if (event.key === 'Escape' && !menu.hidden) { event.preventDefault(); event.stopPropagation(); closeRegion(); trigger.focus(); }
    };
    root.addEventListener('keydown', dismiss); menu.addEventListener('keydown', dismiss);
    root.append(trigger, menu); select.addEventListener('change', render);
    select._wbRegion = {render}; render(); mountSuggest(select, input);
  }
  return {read, save, clear, valid, mountRegion, syncRegion, closeRegion, closeSuggest,
          history: readHistory, mask, clearHistory};
})();
