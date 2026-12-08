(function () {
  'use strict';

  const el = (id) => document.getElementById(id);
  const state = {
    locked: false,
    dragging: false,
    volume: { level: 0, muted: false, available: false },
    items: []
  };

  function toast(message, bad) {
    const node = el('toast');
    node.textContent = message;
    node.className = 'toast show' + (bad ? ' bad' : '');
    clearTimeout(toast._timer);
    toast._timer = setTimeout(() => { node.className = 'toast'; }, 2600);
  }

  async function api(path, options) {
    const opts = Object.assign({ headers: { 'Content-Type': 'application/json' } }, options || {});
    const response = await fetch(path, opts);
    if (response.status === 401) {
      location.href = '/login';
      throw new Error('unauthorized');
    }
    let data = null;
    try { data = await response.json(); } catch (e) { data = { ok: false, message: '响应解析失败' }; }
    if (!response.ok && data && data.message) throw new Error(data.message);
    return data;
  }

  function setFill(value) {
    const range = el('vol-range');
    range.style.setProperty('--fill', value + '%');
    range.value = String(value);
  }

  function renderVolume(data) {
    state.volume = data;
    const range = el('vol-range');
    if (!state.dragging) setFill(data.level);
    range.disabled = !data.available || state.locked;

    const big = el('vol-big');
    if (big) big.textContent = data.available ? String(data.level) : '--';

    const text = data.available
      ? (data.muted ? '静音 · ' + data.level + '%' : data.level + '%')
      : '不可用';
    el('volume-state').textContent = text;
    el('volume-state').className = 'state' + (data.available ? '' : ' warn');

    el('vol-mute').textContent = data.muted ? '取消静音' : '静音';
    el('vol-mute').classList.toggle('active', !!data.muted);

    const lock = el('vol-lock');
    lock.textContent = state.locked ? '解除锁定' : '锁定 0%';
    lock.classList.toggle('active', state.locked);

    el('vol-note').textContent = state.locked
      ? '音量已锁定，界面与系统音量条均会被强制归零。'
      : (data.available ? '' : ('音量接口错误：' + (data.error || '未知')));
  }

  function describe(node, win) {
    if (!win) {
      node.innerHTML = '<p class="placeholder">无</p>';
      return;
    }
    node.innerHTML =
      '<p class="title"></p>' +
      '<p class="meta"></p>';
    node.querySelector('.title').textContent = win.title || '(无标题)';
    node.querySelector('.meta').textContent =
      win.process + ' · PID ' + win.pid + ' · ' + (win['class'] || win.cls || '') + (win.protected ? ' · 受保护' : '');
  }

  function renderWindows(data) {
    el('fg-state').textContent = data.available ? (data.count + ' 个窗口') : '不可用';
    el('fg-state').className = 'state' + (data.available ? '' : ' warn');
    el('list-state').textContent = data.available ? (data.count + ' 个') : (data.error || '不可用');
    el('stack-state').textContent = data.top ? data.top.process : '--';

    describe(el('fg-detail'), data.foreground);
    describe(el('stack-top'), data.top);
    describe(el('stack-bottom'), data.bottom);

    const rows = el('win-rows');
    state.items = data.items || [];
    if (!state.items.length) {
      rows.innerHTML = '<tr><td colspan="4" class="placeholder">没有可管理的窗口</td></tr>';
      return;
    }
    rows.innerHTML = '';
    state.items.forEach((win) => {
      const tr = document.createElement('tr');

      const tdTitle = document.createElement('td');
      tdTitle.className = 'cell-title';
      tdTitle.textContent = win.title || '(无标题)';
      tdTitle.title = win.title || '';

      const tdProc = document.createElement('td');
      tdProc.className = 'cell-proc';
      tdProc.textContent = win.process + (win.foreground ? ' · 前台' : '');

      const tdPid = document.createElement('td');
      tdPid.className = 'num';
      tdPid.textContent = String(win.pid);

      const tdAct = document.createElement('td');
      tdAct.className = 'act';
      const button = document.createElement('button');
      button.className = 'mini';
      button.textContent = '关闭';
      button.disabled = !!win.protected;
      button.addEventListener('click', () => closeWindow({ hwnd: win.hwnd }));
      tdAct.appendChild(button);

      tr.appendChild(tdTitle);
      tr.appendChild(tdProc);
      tr.appendChild(tdPid);
      tr.appendChild(tdAct);
      rows.appendChild(tr);
    });
  }

  async function refresh() {
    try {
      const data = await api('/api/state');
      state.locked = !!data.locked;
      renderVolume(data.volume);
      renderWindows(data.windows);
      el('server-info').textContent = data.server.host + ':' + data.server.port;
    } catch (err) {
      if (err.message !== 'unauthorized') {
        el('volume-state').textContent = '连接中断';
        el('volume-state').className = 'state warn';
      }
    }
  }

  async function closeWindow(payload) {
    try {
      const data = await api('/api/window/close', {
        method: 'POST',
        body: JSON.stringify(payload)
      });
      toast(data.message || (data.ok ? '已执行' : '操作失败'), !data.ok);
      setTimeout(refresh, 400);
    } catch (err) {
      toast(err.message, true);
    }
  }

  async function closePosition(position, force) {
    await closeWindow({ position: position, force: !!force });
  }

  async function setVolume(level) {
    try {
      const data = await api('/api/volume', { method: 'POST', body: JSON.stringify({ level: level }) });
      if (data.ok && data.volume) renderVolume(data.volume);
    } catch (err) {
      toast(err.message, true);
      refresh();
    }
  }

  // ---- 事件绑定 ----
  const range = el('vol-range');
  range.addEventListener('input', function () {
    state.dragging = true;
    setFill(parseInt(range.value, 10));
    el('volume-state').textContent = range.value + '%';
  });
  range.addEventListener('change', function () {
    const value = parseInt(range.value, 10);
    state.dragging = false;
    setVolume(value);
  });

  el('vol-up').addEventListener('click', () => setVolume(Math.min(100, (state.volume.level || 0) + 5)));
  el('vol-down').addEventListener('click', () => setVolume(Math.max(0, (state.volume.level || 0) - 5)));

  el('vol-mute').addEventListener('click', async () => {
    try {
      const data = await api('/api/volume', {
        method: 'POST',
        body: JSON.stringify({ muted: !state.volume.muted })
      });
      if (data.volume) renderVolume(data.volume);
    } catch (err) { toast(err.message, true); }
  });

  el('vol-lock').addEventListener('click', async () => {
    try {
      const data = await api('/api/volume/lock', {
        method: 'POST',
        body: JSON.stringify({ enabled: !state.locked })
      });
      state.locked = !!data.locked;
      if (data.volume) renderVolume(data.volume);
      toast(state.locked ? '音量已锁定为 0%' : '已解除音量锁定');
    } catch (err) { toast(err.message, true); }
  });

  el('close-fg').addEventListener('click', () => closePosition('foreground', false));
  el('close-force').addEventListener('click', () => closePosition('foreground', true));
  el('close-top').addEventListener('click', () => closePosition('top', false));
  el('close-bottom').addEventListener('click', () => closePosition('bottom', false));

  el('logout').addEventListener('click', async () => {
    try { await api('/api/logout', { method: 'POST' }); } catch (e) { /* ignore */ }
    location.href = '/login';
  });

  refresh();
  setInterval(() => { if (!state.dragging) refresh(); }, 2500);
})();
