/* ============================================================
   EAgent Next — front-end logic (vanilla JS, no external deps)
   ============================================================ */
(function () {
  'use strict';

  const $ = (s, r) => (r || document).querySelector(s);
  const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));
  const esc = (s) => String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  const baseName = (p) => String(p || '').split(/[\\/]/).pop();
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  const S = {
    boot: null, cfg: {}, state: {}, diag: {}, prompt: {}, paths: {}, sites: [],
    mcats: [], mview: 'browse', mpage: 1, mloading: false, mtimer: null,
    mdsh: { available: false }, mdshPkgs: [], mprofile: '',
    messages: [], attachments: [], page: 'chat', session: null,
    approval: null, history: [], skills: [], logs: [], logFilter: 'all',
    selectedSession: null, diff: { added: [], removed: [], changed: [], total: 0 },
    inited: false, scrollPinned: true, draftTimer: null,
  };

  const TOKEN = new URLSearchParams(location.search).get('t') || '';

  async function py(name) {
    const args = Array.prototype.slice.call(arguments, 1);
    const resp = await fetch('/api/' + encodeURIComponent(name), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Token': TOKEN },
      body: JSON.stringify({ args: args }),
    });
    if (!resp.ok) throw new Error('HTTP ' + resp.status);
    const j = await resp.json();
    if (j && j.__wrapped) {
      if (!j.ok) throw new Error(j.error || (name + ' 调用失败'));
      return j.data;
    }
    return j;
  }

  function connectEvents() {
    try {
      const es = new EventSource('/events?t=' + encodeURIComponent(TOKEN));
      let openedOnce = false;
      es.onopen = function () {
        if (openedOnce && S.inited) resync();
        openedOnce = true;
      };
      es.onmessage = function (ev) {
        try {
          const m = JSON.parse(ev.data);
          window.__push(m.event, m.data);
        } catch (e) { /* ignore malformed */ }
      };
      es.onerror = function () { /* EventSource reconnects automatically */ };
    } catch (e) { /* ignore */ }
  }

  async function resync() {
    try {
      const b = await py('get_bootstrap');
      S.cfg = b.config; S.prompt = b.prompt; S.diag = b.diagnose; S.state = b.state; S.sites = b.sites || [];
      applyConfig(); applyDiagnose(); applyState();
      if (b.state && b.state.session_id) {
        const r = await py('get_session', b.state.session_id);
        if (r && r.ok && r.session) { S.session = r.session; S.messages = r.session.messages || []; renderAllMessages(); }
      }
    } catch (e) { /* ignore */ }
  }

  function startHeartbeat() {
    const beat = () => { fetch('/api/heartbeat?t=' + encodeURIComponent(TOKEN)).catch(() => {}); };
    beat();
    setInterval(beat, 5000);
  }

  /* ------------------------------------------------------------ toast */
  function toast(text, kind) {
    if (!text) return;
    const box = $('#toasts');
    const el = document.createElement('div');
    el.className = 'toast ' + (kind || 'info');
    el.textContent = text;
    box.appendChild(el);
    setTimeout(() => { el.classList.add('out'); setTimeout(() => el.remove(), 240); }, kind === 'error' ? 5200 : 3200);
    while (box.children.length > 5) box.firstChild.remove();
  }

  /* ------------------------------------------------------------ markdown */
  function mdInline(s) {
    s = s.replace(/`([^`\n]+)`/g, (m, c) => '<code>' + c + '</code>');
    s = s.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
    s = s.replace(/(^|[^*\w])\*([^*\n]+)\*(?!\*)/g, '$1<em>$2</em>');
    s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noreferrer">$1</a>');
    return s;
  }

  function mdToHtml(src) {
    src = String(src || '').replace(/\r\n/g, '\n');
    const lines = src.split('\n');
    const html = [];
    let para = [];
    const flush = () => {
      if (!para.length) return;
      html.push('<p>' + mdInline(esc(para.join('\n')).replace(/\n/g, '<br>')) + '</p>');
      para = [];
    };
    let i = 0;
    while (i < lines.length) {
      const line = lines[i];
      let m = line.match(/^\s*```(\S*)\s*$/);
      if (m) {
        flush();
        const lang = m[1] || 'text';
        const code = [];
        i++;
        while (i < lines.length && !/^\s*```\s*$/.test(lines[i])) { code.push(lines[i]); i++; }
        i++;
        const codeText = code.join('\n');
        html.push('<div class="codeblock"><div class="codeblock-head"><span>' + esc(lang) + '</span><button class="copy-btn" data-copy="' + encodeURIComponent(codeText) + '">复制</button></div><pre><code>' + esc(codeText) + '</code></pre></div>');
        continue;
      }
      m = line.match(/^(#{1,4})\s+(.*)$/);
      if (m) { flush(); const lv = m[1].length; html.push('<h' + lv + '>' + mdInline(esc(m[2])) + '</h' + lv + '>'); i++; continue; }
      if (/^\s*([-*_])\s*\1\s*\1[\s\-*_]*$/.test(line)) { flush(); html.push('<hr>'); i++; continue; }
      if (/^>\s?/.test(line)) {
        flush();
        const q = [];
        while (i < lines.length && /^>\s?/.test(lines[i])) { q.push(lines[i].replace(/^>\s?/, '')); i++; }
        html.push('<blockquote>' + mdInline(esc(q.join('\n')).replace(/\n/g, '<br>')) + '</blockquote>');
        continue;
      }
      if (line.indexOf('|') >= 0 && i + 1 < lines.length && /^\s*\|?[\s:|-]+\|[\s:|-]*$/.test(lines[i + 1]) && lines[i + 1].indexOf('-') >= 0) {
        flush();
        const cells = (r) => r.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((x) => mdInline(esc(x.trim())));
        const head = cells(line);
        let t = '<table><thead><tr>' + head.map((c) => '<th>' + c + '</th>').join('') + '</tr></thead><tbody>';
        i += 2;
        while (i < lines.length && lines[i].indexOf('|') >= 0 && lines[i].trim() !== '') {
          t += '<tr>' + cells(lines[i]).map((c) => '<td>' + c + '</td>').join('') + '</tr>';
          i++;
        }
        html.push(t + '</tbody></table>');
        continue;
      }
      if (/^\s*[-*+]\s+/.test(line) || /^\s*\d+[.)]\s+/.test(line)) {
        flush();
        const ordered = /^\s*\d/.test(line);
        const items = [];
        while (i < lines.length && (/^\s*[-*+]\s+/.test(lines[i]) || /^\s*\d+[.)]\s+/.test(lines[i]))) {
          items.push('<li>' + mdInline(esc(lines[i].replace(/^\s*(?:[-*+]|\d+[.)])\s+/, ''))) + '</li>');
          i++;
        }
        html.push((ordered ? '<ol>' : '<ul>') + items.join('') + (ordered ? '</ol>' : '</ul>'));
        continue;
      }
      if (/^\s*$/.test(line)) { flush(); i++; continue; }
      para.push(line);
      i++;
    }
    flush();
    return html.join('');
  }

  /* ------------------------------------------------------------ messages */
  function asstInner(m) {
    let html = '';
    if (m.thinking) {
      html += '<details class="thinking"' + (m.streaming ? ' open' : '') + '><summary>🧠 思考过程（' + m.thinking.length + ' 字）</summary><div class="think-body">' + esc(m.thinking) + '</div></details>';
    }
    const content = m.content || '';
    if (!content && m.streaming) {
      html += '<div class="typing"><i></i><i></i><i></i><span style="margin-left:8px;color:var(--muted);font-size:12.5px">正在思考，等待回复…</span></div>';
    } else {
      html += '<div class="md' + (m.streaming ? ' cursor-blink' : '') + '">' + mdToHtml(content) + '</div>';
    }
    return html;
  }

  const TOOL_ICONS = { ps: '⚡', upload: '📎', screenshot: '📷', zoom: '🔍', topmost: '📌', mouse: '🖱', keyboard: '⌨', open: '📂' };
  const TOOL_STATUS = { pending: '等待授权', running: '执行中', done: '已完成', error: '失败', denied: '已拒绝', cancelled: '已停止' };

  function msgHtml(m) {
    const t = (m.ts || '').slice(11);
    if (m.role === 'user') {
      const files = (m.files || []).map((f) => '<span class="attach-chip">📎<span>' + esc(baseName(f)) + '</span></span>').join('');
      return '<div class="msg user" data-id="' + m.id + '">' +
        '<div class="avatar">你</div>' +
        '<div class="msg-body">' +
        '<div class="msg-meta">' + (m.auto ? '<span class="auto-tag">自动回传</span>' : '') + '<b>你</b><span>' + esc(t) + '</span></div>' +
        '<div class="bubble">' + esc(m.content || '') + '</div>' +
        (files ? '<div class="attach-chips">' + files + '</div>' : '') +
        '</div></div>';
    }
    if (m.role === 'assistant') {
      return '<div class="msg assistant' + (m.stopped ? ' stopped' : '') + (m.error ? ' error-msg' : '') + '" data-id="' + m.id + '">' +
        '<div class="avatar">✦</div>' +
        '<div class="msg-body">' +
        '<div class="msg-meta"><b>助手</b><span>' + esc(t) + '</span>' + (m.streaming ? '<span class="auto-tag">生成中</span>' : '') +
        '<span class="msg-actions"><button class="msg-action" data-copy-msg="' + m.id + '">复制</button></span></div>' +
        '<div class="bubble">' + asstInner(m) + '</div>' +
        '</div></div>';
    }
    if (m.role === 'tool') {
      const tl = m.tool || {};
      const st = tl.status || 'pending';
      const collapsed = st === 'done' && !tl.image ? ' collapsed' : '';
      let summary = '';
      const firstLine = (tl.code || '').split('\n').filter((x) => x.trim() && !/^\s*#/.test(x))[0] || (tl.code || '').split('\n')[0] || '';
      summary = firstLine.trim().slice(0, 90);
      return '<div class="tool-card ' + st + collapsed + '" data-id="' + m.id + '">' +
        '<div class="tool-head">' +
        '<div class="tool-ico">' + (TOOL_ICONS[tl.kind] || '🛠') + '</div>' +
        '<div class="tool-title">' + esc(tl.label || '工具调用') + '</div>' +
        '<div class="tool-sub">' + esc(summary) + '</div>' +
        '<span class="pill ' + st + '">' + (TOOL_STATUS[st] || st) + '</span>' +
        '<svg class="tool-chevron" viewBox="0 0 24 24"><path d="M6 9l6 6 6-6"/></svg>' +
        '</div>' +
        '<div class="tool-body">' +
        '<div class="tool-code"><div class="tool-label">调用代码</div><pre>' + esc(tl.code || '') + '</pre></div>' +
        (tl.result ? '<div class="tool-result"><div class="tool-label">执行结果</div><pre>' + esc(tl.result) + '</pre></div>' : '') +
        (tl.image ? '<img class="tool-img" src="file:///' + esc(String(tl.image).replace(/\\/g, '/')) + '">' : '') +
        (tl.elapsed ? '<div class="tool-meta">耗时 ' + esc(tl.elapsed) + ' 秒</div>' : '') +
        '</div></div>';
    }
    return '';
  }

  function findMsg(id) { return S.messages.find((m) => m.id === id); }

  function replaceMsgEl(m) {
    const old = $('.msg[data-id="' + m.id + '"], .tool-card[data-id="' + m.id + '"]');
    const tmp = document.createElement('div');
    tmp.innerHTML = msgHtml(m);
    const node = tmp.firstElementChild;
    if (!node) return;
    if (old) old.replaceWith(node); else $('#messages').appendChild(node);
  }

  function addMessage(m) {
    if (!m || !m.id) return;
    if (findMsg(m.id)) { updateMessage(m.id, m); return; }
    S.messages.push(m);
    replaceMsgEl(m);
    afterMessagesChanged();
  }

  function updateMessage(id, patch) {
    const m = findMsg(id);
    if (!m) return;
    Object.assign(m, patch);
    if (m.role === 'tool' && patch.tool) m.tool = patch.tool;
    replaceMsgEl(m);
    afterMessagesChanged();
  }

  function renderAllMessages() {
    const box = $('#messages');
    box.innerHTML = '';
    S.messages.forEach((m) => {
      const tmp = document.createElement('div');
      tmp.innerHTML = msgHtml(m);
      if (tmp.firstElementChild) box.appendChild(tmp.firstElementChild);
    });
    afterMessagesChanged();
  }

  function afterMessagesChanged() {
    const started = S.state.started || S.messages.length > 0;
    $('#onboarding').classList.toggle('hidden', started);
    $('#chatEmpty').classList.toggle('hidden', !(started && S.messages.length === 0));
    if (S.scrollPinned) scrollToBottom(false);
  }

  function nearBottom() {
    const el = $('#chatScroll');
    return el.scrollHeight - el.scrollTop - el.clientHeight < 140;
  }
  function scrollToBottom(force) {
    const el = $('#chatScroll');
    if (force) S.scrollPinned = true;
    if (force || S.scrollPinned) requestAnimationFrame(() => { el.scrollTop = el.scrollHeight; });
  }

  /* ------------------------------------------------------------ state / config / diagnose */
  function applyTheme() {
    document.body.dataset.theme = (S.cfg.theme === 'light') ? 'light' : 'dark';
  }

  function applyConfig() {
    const c = S.cfg || {};
    applyTheme();
    renderPlatformOptions();
    renderSiteList();
    // engine segmented
    $$('#engineSeg button').forEach((b) => b.classList.toggle('active', b.dataset.engine === c.engine));
    $('#platformSelect').value = c.platform || 'DeepSeek';
    $('#platformRow').classList.toggle('hidden', c.engine === 'api');
    $('#engineFoot').textContent = c.engine === 'api'
      ? ('API 模式 · ' + ((c.api && c.api.model) || '未配置'))
      : ('网页版 · ' + (c.platform || 'DeepSeek'));
    $('#chkAutoExec').checked = !!c.auto_exec;
    $('#chkEnterSend').checked = !!c.enter_to_send;
    $('#sendKbd').textContent = c.enter_to_send ? 'Enter' : 'Ctrl+Enter';
    $('#input').placeholder = c.enter_to_send ? '给 AI 发送消息…（Enter 发送，Shift+Enter 换行）' : '给 AI 发送消息…（Ctrl+Enter 发送，Enter 换行）';
    // workdir labels
    const wd = c.workdir || '';
    $('#workdirLabel').textContent = wd ? baseName(wd) : '选择工作目录';
    $('#btnWorkdir').title = wd || '选择工作目录';
    $('#obWorkdir').textContent = wd || '尚未选择';
    $('#obWorkdir').className = 'step-path ' + (wd ? 'ok' : '');
    $('#setWorkdir').textContent = wd || '未选择';
    $('.step-card[data-step="1"]').classList.toggle('done', !!wd);
    // settings fields
    $$('input[name="engine"]').forEach((r) => { r.checked = r.value === c.engine; });
    $('#setPlatform').value = c.platform || 'DeepSeek';
    $('#rowPlatform').classList.toggle('hidden', c.engine === 'api');
    const api = c.api || {};
    $('#apiKey').value = api.key || '';
    $('#apiUrl').value = api.url || '';
    $('#apiModel').value = api.model || '';
    $('#apiReasoning').value = api.reasoning || 'high';
    $$('#apiPreset button').forEach((b) => b.classList.toggle('active', b.dataset.preset === (api.preset || 'deepseek')));
    $('#setAutoExec').checked = !!c.auto_exec;
    $('#setAutoKill').checked = !!c.auto_kill_ps;
    $('#setDelayEnabled').checked = !!c.delay_enabled;
    $('#setDelayMin').value = c.delay_min;
    $('#setDelayMax').value = c.delay_max;
    $('#setAutoDiff').checked = !!c.auto_diff;
    $('#setShowConsole').checked = !!c.show_console;
    $('#setEnterSend').checked = !!c.enter_to_send;
    $('#setAppendEvery').value = c.append_every;
    $('#setReplyTimeout').value = c.reply_timeout;
    $('#setBrowserPath').value = c.browser_path || '';
    $('#setPort').value = c.cdp_port;
    $$('#themeSeg button').forEach((b) => b.classList.toggle('active', b.dataset.theme === (c.theme || 'dark')));
    const dt = $('#draftText');
    if (dt && document.activeElement !== dt && !dt.dataset.dirty) dt.value = c.draft || '';
    renderPromptPreview();
    updateOnboardingState();
  }

  /* ------------------------------------------------------------ sites manager */
  const SEL_LABELS = {
    assistant: 'AI 回复元素（取最后一个）',
    user: '用户消息元素',
    input: '输入框元素',
    sendBtn: '发送按钮',
    stopBtn: '停止生成按钮',
    exclude: '排除的子元素（如按钮、图标）',
  };

  function renderPlatformOptions() {
    const list = (S.sites && S.sites.length) ? S.sites
      : [{ id: 'DeepSeek', name: 'DeepSeek', url: 'https://chat.deepseek.com' }];
    const html = list.map((s) => {
      let host = '';
      try { host = new URL(s.url).host; } catch (e) { /* ignore */ }
      const label = s.custom ? (s.name + '（自定义）') : (s.name + (host ? ' · ' + host : ''));
      return '<option value="' + esc(s.id) + '">' + esc(label) + '</option>';
    }).join('');
    const cur = (S.cfg && S.cfg.platform) || 'DeepSeek';
    ['#platformSelect', '#setPlatform'].forEach((sel) => {
      const el = $(sel);
      if (!el) return;
      if (el.innerHTML !== html) el.innerHTML = html;
      el.value = cur;
      if (!el.value && el.options.length) el.value = el.options[0].value;
    });
  }

  function renderSiteList() {
    const root = $('#siteList');
    if (!root) return;
    const cur = (S.cfg && S.cfg.platform) || 'DeepSeek';
    root.innerHTML = (S.sites || []).map((s) => {
      const badges = ['<span class="site-badge ' + (s.engine === 'script' ? 'script' : '') + '">' +
        (s.engine === 'script' ? '兼容脚本' : '原生流式') + '</span>'];
      if (s.custom) badges.push('<span class="site-badge custom">自定义</span>');
      if (s.overridden) badges.push('<span class="site-badge mod">已调整</span>');
      if (s.experimental) badges.push('<span class="site-badge">实验性</span>');
      const actions = [
        '<button class="btn small ghost" data-site-edit="' + esc(s.id) + '">选择器</button>',
        '<button class="btn small ghost" data-site-probe="' + esc(s.id) + '">探测</button>',
        s.custom
          ? '<button class="btn small danger-soft" data-site-del="' + esc(s.id) + '">删除</button>'
          : '<button class="btn small ghost" data-site-reset="' + esc(s.id) + '">恢复默认</button>',
      ].join('');
      return '<div class="site-item' + (s.id === cur ? ' active' : '') + '">' +
        '<div class="site-main">' +
          '<div class="site-name-row"><b>' + esc(s.name) + '</b>' + badges.join('') + '</div>' +
          '<div class="site-url">' + esc(s.url || '') + '</div>' +
          (s.note ? '<div class="site-note">' + esc(s.note) + '</div>' : '') +
        '</div>' +
        '<div class="site-actions">' + actions + '</div>' +
      '</div>';
    }).join('');
  }

  function openSiteEditor(site) {
    const selText = {};
    Object.keys(SEL_LABELS).forEach((k) => {
      selText[k] = ((site.selectors && site.selectors[k]) || []).join('\n');
    });
    const root = $('#modalRoot');
    root.innerHTML = '<div class="modal-mask"><div class="modal wide">' +
      '<div class="modal-head"><div class="mi info">⚙</div><div><h3>' + esc(site.name) + ' · 选择器与参数</h3>' +
      '<p>一行一个 CSS 选择器，按顺序回退匹配；留空表示不使用该项</p></div></div>' +
      '<div class="modal-body"><div class="site-editor">' +
        '<div class="row"><div style="flex:1"><label>主网址</label><input type="text" id="seUrl" value="' + esc(site.url || '') + '"></div>' +
        '<div style="flex:1"><label>新对话网址</label><input type="text" id="seNewUrl" value="' + esc(site.new_chat_url || '') + '"></div></div>' +
        '<div class="row"><div style="flex:1"><label>网址匹配（正则，用于定位已打开的标签页）</label><input type="text" id="seUrlMatch" value="' + esc(site.url_match || '') + '"></div>' +
        '<div style="width:180px"><label>发送方式</label><select id="seSendMode">' +
          '<option value="auto"' + (site.send_mode === 'auto' ? ' selected' : '') + '>点击发送按钮</option>' +
          '<option value="enter"' + (site.send_mode === 'enter' ? ' selected' : '') + '>按 Enter 发送</option>' +
        '</select></div></div>' +
        Object.keys(SEL_LABELS).map((k) => '<div class="site-sel-group"><b>' + esc(SEL_LABELS[k]) + '</b>' +
          '<textarea data-sel="' + k + '" placeholder="' + esc((site.selectors && site.selectors[k] && site.selectors[k][0]) || '留空则跳过') + '">' + esc(selText[k]) + '</textarea></div>').join('') +
        '<div class="probe-box" id="seProbe" style="display:none"></div>' +
      '</div></div>' +
      '<div class="modal-foot">' +
        '<button class="btn ghost left" id="seProbeBtn">探测当前页面</button>' +
        (site.custom ? '' : '<button class="btn ghost" id="seReset">恢复默认</button>') +
        '<button class="btn ghost" id="seCancel">取消</button>' +
        '<button class="btn primary" id="seSave">保存</button>' +
      '</div></div></div>';
    const collect = () => {
      const selectors = {};
      $$('[data-sel]', root).forEach((t) => {
        selectors[t.dataset.sel] = t.value.split('\n').map((x) => x.trim()).filter(Boolean);
      });
      return {
        url: $('#seUrl').value.trim(),
        new_chat_url: $('#seNewUrl').value.trim(),
        url_match: $('#seUrlMatch').value.trim(),
        send_mode: $('#seSendMode').value,
        selectors: selectors,
      };
    };
    $('#seSave').onclick = async () => {
      try {
        const r = await py('save_site', site.id, collect());
        if (r && r.ok) { S.sites = r.sites; closeModal(); applyConfig(); toast('已保存 ' + site.name + ' 配置', 'ok'); }
        else toast((r && r.error) || '保存失败', 'error');
      } catch (e) { toast('保存失败: ' + e.message, 'error'); }
    };
    $('#seCancel').onclick = closeModal;
    if ($('#seReset')) $('#seReset').onclick = async () => {
      const r = await py('reset_site', site.id);
      if (r && r.ok) { S.sites = r.sites; closeModal(); applyConfig(); toast('已恢复 ' + site.name + ' 默认配置', 'ok'); }
    };
    $('#seProbeBtn').onclick = async () => {
      const box = $('#seProbe');
      box.style.display = 'block'; box.className = 'probe-box'; box.textContent = '正在探测…';
      try {
        const r = await py('probe_site', site.id);
        const i = (r && r.info) || {};
        box.className = 'probe-box ' + (i.has_input ? 'ok' : 'bad');
        box.textContent = i.has_input
          ? ('探测成功：已检测到输入框（助手消息 ' + (i.assistants || 0) + ' 条），标题「' + (i.title || '') + '」')
          : ('未检测到输入框：' + (i.detail || i.launch_msg || '请先登录或调整选择器'));
      } catch (e) { box.className = 'probe-box bad'; box.textContent = '探测失败: ' + e.message; }
    };
  }

  function openAddSiteDialog() {
    const root = $('#modalRoot');
    root.innerHTML = '<div class="modal-mask"><div class="modal">' +
      '<div class="modal-head"><div class="mi info">+</div><div><h3>添加自定义网页平台</h3><p>接入任意可通过网页聊天的 AI 模型</p></div></div>' +
      '<div class="modal-body"><div class="site-editor">' +
        '<div><label>平台名称</label><input type="text" id="csName" placeholder="例如：通义千问"></div>' +
        '<div><label>聊天网址</label><input type="text" id="csUrl" placeholder="https://chat.qwen.ai/"></div>' +
        '<div><label>输入框选择器（一行一个）</label><textarea id="csInput" placeholder="textarea"></textarea></div>' +
        '<div><label>AI 回复选择器（一行一个）</label><textarea id="csAssistant"></textarea></div>' +
        '<div><label>发送按钮选择器（可选，留空则用 Enter 发送）</label><textarea id="csSend"></textarea></div>' +
      '</div></div>' +
      '<div class="modal-foot"><button class="btn ghost" id="csCancel">取消</button><button class="btn primary" id="csSave">添加</button></div>' +
      '</div></div>';
    $('#csCancel').onclick = closeModal;
    $('#csSave').onclick = async () => {
      const parse = (s) => s.split('\n').map((x) => x.trim()).filter(Boolean);
      const sels = {
        input: parse($('#csInput').value),
        assistant: parse($('#csAssistant').value),
        sendBtn: parse($('#csSend').value),
      };
      const body = {
        name: $('#csName').value.trim(),
        url: $('#csUrl').value.trim(),
        selectors: sels,
        send_mode: sels.sendBtn.length ? 'auto' : 'enter',
        note: '自定义网页平台',
      };
      try {
        const r = await py('add_custom_site', body);
        if (r && r.ok) { S.sites = r.sites; closeModal(); applyConfig(); toast('已添加平台 ' + body.name, 'ok'); }
        else toast((r && r.error) || '添加失败', 'error');
      } catch (e) { toast('添加失败: ' + e.message, 'error'); }
    };
  }

  /* ------------------------------------------------------------ DSH link (free token bridge) */
  async function loadDshLinkStatus() {
    try {
      const r = await py('dsh_link_status');
      renderDshLinkBox(r);
    } catch (e) { /* ignore */ }
  }

  function renderDshLinkBox(r) {
    const box = $('#dshLinkBox');
    if (!box || !r) return;
    const d = r.dsh || {}, b = r.bridge || {};
    const rows = [];
    if (d.available) {
      rows.push('<div><b style="color:var(--green)">● 已检测到 DeepSeek Harness</b> <span class="hint">' + esc(d.version || '') +
        ' · 联动使用 headless profile' + (r.can_run_headless ? '' : '（未找到，无法命令行联动）') + '</span></div>');
    } else {
      rows.push('<div><b style="color:var(--amber)">● 未检测到本机 DeepSeek Harness</b> <span class="hint">安装 DSH 后即可联动</span></div>');
    }
    rows.push(b.running
      ? '<div><b style="color:var(--green)">● 免费模型桥运行中</b> <span class="hint">' + esc(b.base_url || '') +
        ' · 平台：' + esc(b.platform || '') + ' · 已调用 ' + (b.calls || 0) + ' 次</span></div>'
      : '<div><b class="hint">○ 免费模型桥未启动</b></div>');
    rows.push('<div class="hint">网页模型平台：' + esc(r.platform || (S.cfg && S.cfg.platform) || 'DeepSeek') +
      ' · 登录状态：' + (r.login_ok ? '<b style="color:var(--green)">已登录</b>' : '<b style="color:var(--amber)">未登录</b>') +
      ' · ' + (r.browser_running ? '调试浏览器运行中' : '调试浏览器未启动') + '</div>');
    if (r.busy) rows.push('<div style="color:var(--accent)">⏳ DSH 正在执行任务…</div>');
    box.innerHTML = rows.join('');
  }

  function renderDshSteps(steps, state) {
    const box = $('#dshLinkSteps');
    if (!box) return;
    box.style.display = 'block';
    const items = (steps || []).map((s) => {
      const mark = s.ok ? '✓' : '✗';
      const color = s.ok ? 'var(--green)' : 'var(--red)';
      return '<div><b style="color:' + color + '">' + mark + '</b> ' + esc(s.name) +
        (s.detail ? ' <span class="hint">' + esc(s.detail) + '</span>' : '') + '</div>';
    }).join('');
    let head = '';
    if (state === 'running') head = '<div style="color:var(--accent)">⏳ 正在联动 DSH…</div>';
    else if (state === 'ok') head = '<div><b style="color:var(--green)">✓ 联动成功：DSH 免费 Token 链路已打通</b></div>';
    else if (state === 'fail') head = '<div><b style="color:var(--red)">✗ 联动未完成</b></div>';
    box.className = 'probe-box' + (state === 'ok' ? ' ok' : (state === 'fail' ? ' bad' : ''));
    box.innerHTML = head + items;
  }

  function bindDshLink() {
    const st = $('#dshBridgeStart');
    if (!st) return;
    const one = $('#dshOneClick');
    if (one) one.addEventListener('click', async () => {
      S.dshSteps = [];
      renderDshSteps([], 'running');
      const r = await py('dsh_one_click_link');
      if (!r || !r.ok) {
        renderDshSteps([{ name: '启动联动', ok: false, detail: (r && r.error) || '启动失败' }], 'fail');
        toast((r && r.error) || '联动启动失败', 'error');
      }
    });
    st.addEventListener('click', async () => {
      toast('正在启动免费模型桥…', 'info');
      const r = await py('dsh_bridge_start');
      renderDshLinkBox(r && r.status);
      toast(r && r.ok ? r.message : ((r && r.message) || '启动失败'), r && r.ok ? 'ok' : 'error');
    });
    $('#dshBridgeStop').addEventListener('click', async () => {
      const r = await py('dsh_bridge_stop');
      renderDshLinkBox(r && r.status);
      toast('已停止免费模型桥', 'info');
    });
    $('#dshLinkTest').addEventListener('click', async () => {
      const box = $('#dshTestResult');
      box.style.display = 'block'; box.className = 'probe-box'; box.textContent = '正在测试：启动桥接 → 驱动网页模型 → 调起 DSH headless…（首次约 10~30 秒）';
      try {
        const r = await py('dsh_bridge_test');
        renderDshLinkBox(r && r.status);
        box.className = 'probe-box ' + (r && r.ok ? 'ok' : 'bad');
        box.textContent = r && r.ok
          ? ('链路打通！DSH 通过免费网页模型回复：' + (r.stdout || '').slice(0, 200) + '（用时 ' + (r.elapsed || '?') + 's，模型 API 花费 0）')
          : ('未打通：' + ((r && (r.error || r.stderr)) || '未知原因') + '。若提示未登录，请先点「打开调试浏览器（登录模型）」登录网页版。');
      } catch (e) {
        box.className = 'probe-box bad'; box.textContent = '测试失败: ' + e.message;
      }
    });
    $('#dshOpenBrowser').addEventListener('click', () => { launchBrowser(); });
    const runBtn = $('#marketRunDshBtn');
    if (runBtn) runBtn.addEventListener('click', openDshRunDialog);
    loadDshLinkStatus();
  }

  function openDshRunDialog() {
    const root = $('#modalRoot');
    root.innerHTML = '<div class="modal-mask"><div class="modal">' +
      '<div class="modal-head"><div class="mi info">◈</div><div><h3>交给 DeepSeek Harness 执行（免费 Token）</h3>' +
      '<p>DSH 将用 EAgent Next 的免费网页模型思考，并可用 DSH 已装插件与工具</p></div></div>' +
      '<div class="modal-body"><textarea id="dshTaskText" rows="5" style="width:100%" placeholder="例如：用浏览器插件查一下今天的天气，整理成表格"></textarea></div>' +
      '<div class="modal-foot"><button class="btn ghost" id="dshRunCancel">取消</button>' +
      '<button class="btn primary" id="dshRunGo">开始执行</button></div></div></div>';
    $('#dshRunCancel').onclick = closeModal;
    $('#dshRunGo').onclick = async () => {
      const task = $('#dshTaskText').value.trim();
      if (!task) return toast('请输入任务内容', 'warn');
      const r = await py('dsh_run_task', task);
      if (r && r.ok) {
        closeModal(); go('chat');
        toast('已交给 DSH 执行（免费网页模型），结果稍后显示在对话里', 'ok');
        setTimeout(loadDshLinkStatus, 1000);
      } else {
        toast((r && r.error) || '启动失败', 'error');
      }
    };
  }

  function bindSites() {
    const root = $('#siteList');
    if (!root) return;
    root.addEventListener('click', async (e) => {
      const btn = e.target.closest('button[data-site-edit], button[data-site-probe], button[data-site-reset], button[data-site-del]');
      if (!btn) return;
      const id = btn.dataset.siteEdit || btn.dataset.siteProbe || btn.dataset.siteReset || btn.dataset.siteDel;
      const site = (S.sites || []).find((x) => x.id === id);
      if (btn.dataset.siteEdit && site) return openSiteEditor(site);
      if (btn.dataset.siteProbe) {
        toast('正在探测 ' + (site ? site.name : id) + '…', 'info');
        const r = await py('probe_site', id);
        const i = (r && r.info) || {};
        S.diag = i; applyDiagnose();
        toast(i.has_input ? ('探测成功：' + (i.title || '已检测到输入框'))
          : ('未检测到输入框：' + (i.detail || i.launch_msg || '请先登录')), i.has_input ? 'ok' : 'warn');
        return;
      }
      if (btn.dataset.siteReset) {
        const r = await py('reset_site', id);
        if (r && r.ok) { S.sites = r.sites; applyConfig(); toast('已恢复默认配置', 'ok'); }
        return;
      }
      if (btn.dataset.siteDel) {
        if (!await confirmDialog({ title: '删除自定义平台', text: '确定删除「' + (site ? site.name : id) + '」吗？', okText: '删除', danger: true })) return;
        const r = await py('delete_custom_site', id);
        if (r && r.ok) { S.sites = r.sites; if (r.platform) S.cfg.platform = r.platform; applyConfig(); toast('已删除自定义平台', 'ok'); }
      }
    });
    const add = $('#siteAddBtn');
    if (add) add.addEventListener('click', openAddSiteDialog);
  }

  function renderPromptPreview() {
    const p = S.prompt || {};
    const el = $('#promptPreview');
    if (el) el.textContent = (p.effective || '').slice(0, 600);
    const st = $('#promptState');
    if (st) st.textContent = p.is_custom ? '当前使用自定义提示词' : '使用内置默认提示词（兼容原版工具协议）';
  }

  function applyState() {
    const s = S.state || {};
    S.state = s;
    const busy = !!s.busy;
    $('#btnSend').classList.toggle('hidden', busy);
    $('#btnStop').classList.toggle('hidden', !busy);
    $('#input').disabled = false;
    const act = $('#activityText');
    if (busy) {
      act.innerHTML = '<span class="typing" style="height:auto;margin-right:4px"><i></i><i></i><i></i></span>' + esc(s.phase_label || '处理中');
      act.style.color = 'var(--accent)';
    } else {
      act.textContent = s.phase === 'stopped' ? '已停止' : '空闲';
      act.style.color = 'var(--faint)';
    }
    $('#composerCounter').textContent = (s.rounds || 0) + ' 轮 · ' + (s.steps || 0) + ' 步';
    const title = s.session_title ? (s.session_title + ' · ') : '';
    $('#pageSub').textContent = S.page === 'chat' ? (title + (s.workdir ? s.workdir : '未选择工作目录')) : $('#pageSub').textContent;
    document.title = (busy ? '● ' : '') + 'EAgent Next' + (s.session_title ? ' — ' + s.session_title : '');
    // delay bar
    const db = $('#delayBar');
    if (s.delay) {
      db.classList.remove('hidden');
      $('#delaySec').textContent = s.delay.remaining;
      $('#delayFill').style.width = (100 * s.delay.remaining / Math.max(1, s.delay.total)) + '%';
    } else {
      db.classList.add('hidden');
    }
    // approval sync
    if (s.approval && !S.approval) showApproval(s.approval);
    if (!s.approval && S.approval && !$('#approvalModal')) S.approval = null;
    updateOnboardingState();
    afterMessagesChanged();
  }

  function applyDiagnose() {
    const d = S.diag || {};
    const dot = $('#statusDot');
    dot.className = 'status-dot';
    let title = '未连接', sub = d.detail || '点击检测';
    const apiMode = (S.cfg.engine === 'api');
    if (apiMode) {
      const ready = !!(S.cfg.api && S.cfg.api.key);
      dot.classList.add(ready ? 'ok' : 'bad');
      title = ready ? 'API 已配置' : 'API 未配置';
      sub = ready ? ((S.cfg.api.model || '') + ' · ' + (S.cfg.api.url || '')) : '前往设置填写 Key';
    } else if (d.connected && d.logged_in) {
      dot.classList.add('ok'); title = '已连接 · 已登录'; sub = (d.browser ? d.browser.split('/')[0] + ' · ' : '') + '端口 ' + (d.port || '');
    } else if (d.browser_running) {
      dot.classList.add('warn'); title = '浏览器已启动 · 等待登录'; sub = d.detail || '请在浏览器窗口内登录';
    } else {
      dot.classList.add('bad'); title = '调试浏览器未启动'; sub = '点击「浏览器」启动';
    }
    $('#statusTitle').textContent = title;
    $('#statusSub').textContent = sub;
    const obDiag = $('#obDiag');
    if (obDiag) {
      if (apiMode) { obDiag.textContent = 'API 模式：' + (S.cfg.api && S.cfg.api.model ? '已配置 ' + S.cfg.api.model : '尚未配置，请到设置页填写'); obDiag.className = 'step-path ' + (S.cfg.api && S.cfg.api.key ? 'ok' : 'bad'); }
      else { obDiag.textContent = (d.connected && d.logged_in) ? (d.detail || '页面就绪') : (d.browser_running ? (d.detail || '请在浏览器窗口内登录') : '未启动，点击「启动浏览器」'); obDiag.className = 'step-path ' + (d.connected && d.logged_in ? 'ok' : (d.browser_running ? 'bad' : '')); }
    }
    $('.step-card[data-step="2"]').classList.toggle('done', apiMode ? !!(S.cfg.api && S.cfg.api.key) : !!(d.connected && d.logged_in));
    updateOnboardingState();
  }

  function updateOnboardingState() {
    const c = S.cfg || {};
    const apiMode = c.engine === 'api';
    const hasDir = !!c.workdir;
    const ready = apiMode ? !!(c.api && c.api.key && c.api.url && c.api.model) : !!(S.diag && S.diag.connected && S.diag.logged_in);
    const can = hasDir && ready && !(S.state && S.state.busy);
    const b1 = $('#obStartNew'), b2 = $('#obStartContinue');
    if (b1) b1.disabled = !can;
    if (b2) b2.disabled = !can;
    const hint = $('#obStartHint');
    if (hint) {
      if (!hasDir) hint.textContent = '① 请先选择工作目录';
      else if (!ready) hint.textContent = apiMode ? '② 请先在设置中配置 API' : '② 请先启动浏览器并登录';
      else hint.textContent = '✓ 一切就绪，可以开始对话了';
      hint.className = 'step-path ' + (can ? 'ok' : '');
    }
    $('.step-card[data-step="3"]').classList.toggle('done', can);
    const adm = $('#adminChip');
    if (adm && S.boot) {
      adm.textContent = S.boot.is_admin ? '管理员权限' : '普通权限';
      adm.classList.toggle('admin', !!S.boot.is_admin);
    }
  }

  /* ------------------------------------------------------------ approval modal */
  function showApproval(d) {
    if (S.approval && S.approval.id === d.id && $('#approvalModal')) return;
    S.approval = d;
    const root = $('#modalRoot');
    root.innerHTML = '<div class="modal-mask" id="approvalModal"><div class="modal wide">' +
      '<div class="modal-head"><div class="mi warn">⚠</div><div><h3>AI 请求执行 PowerShell</h3><p>请确认命令安全后再授权；拒绝后 AI 会收到「停下」指令。</p></div></div>' +
      '<div class="modal-body">' +
      '<div class="approval-warn"><span>⚠</span><span>以下脚本将以当前用户权限在本机真实执行。请勿授权你不理解的删除、格式化、下载后运行等操作。</span></div>' +
      '<div class="approval-code">' + esc(d.code || '') + '</div>' +
      '</div>' +
      '<div class="modal-foot">' +
      '<label class="mini-check left" style="margin-right:auto"><input type="checkbox" id="apAlways"><span class="switch"></span>记住选择，以后自动执行</label>' +
      '<button class="btn ghost" id="apDeny">拒绝并停止</button>' +
      '<button class="btn primary" id="apAllow">允许执行</button>' +
      '</div></div></div>';
    $('#apAllow').onclick = async () => {
      const always = $('#apAlways').checked;
      closeModal(); S.approval = null;
      await py('resolve_approval', true, always);
      if (always) toast('已开启「允许自动执行」，后续命令将不再询问', 'warn');
    };
    $('#apDeny').onclick = async () => {
      closeModal(); S.approval = null;
      await py('resolve_approval', false, false);
    };
  }

  function closeApproval(id) {
    if (S.approval && (!id || S.approval.id === id)) {
      if ($('#approvalModal')) closeModal();
      S.approval = null;
    }
  }

  function closeModal() { $('#modalRoot').innerHTML = ''; }

  function confirmDialog(opts) {
    return new Promise((resolve) => {
      const root = $('#modalRoot');
      root.innerHTML = '<div class="modal-mask"><div class="modal" style="width:min(520px,92vw)">' +
        '<div class="modal-head"><div class="mi ' + (opts.danger ? 'danger' : 'info') + '">' + (opts.icon || (opts.danger ? '⚠' : '?')) + '</div><div><h3>' + esc(opts.title || '确认') + '</h3></div></div>' +
        '<div class="modal-body"><div class="confirm-text">' + (opts.html || esc(opts.text || '')) + '</div></div>' +
        '<div class="modal-foot"><button class="btn ghost" id="cfNo">' + esc(opts.cancelText || '取消') + '</button><button class="btn ' + (opts.danger ? 'danger' : 'primary') + '" id="cfYes">' + esc(opts.okText || '确定') + '</button></div>' +
        '</div></div>';
      const done = (v) => { closeModal(); resolve(v); };
      $('#cfNo').onclick = () => done(false);
      $('#cfYes').onclick = () => done(true);
    });
  }

  /* ------------------------------------------------------------ log */
  function logLineHtml(e) {
    const lv = e.level || 'info';
    const label = { info: 'INFO', ok: 'OK', warn: 'WARN', error: 'ERROR', debug: 'DEBUG' }[lv] || lv.toUpperCase();
    return '<div class="log-line ' + lv + '" data-level="' + lv + '"><span class="lt">' + esc(e.t || '') + '</span><span class="ll">' + label + '</span><span class="lm">' + esc(e.msg || '') + '</span></div>';
  }
  function appendLogs(items) {
    const view = $('#logView');
    if (!view) return;
    const stick = view.scrollHeight - view.scrollTop - view.clientHeight < 60;
    items.forEach((e) => {
      S.logs.push(e);
      const tmp = document.createElement('div');
      tmp.innerHTML = logLineHtml(e);
      const node = tmp.firstElementChild;
      if (S.logFilter !== 'all' && e.level !== S.logFilter) node.style.display = 'none';
      view.appendChild(node);
    });
    while (view.children.length > 1500) view.firstChild.remove();
    if (stick) view.scrollTop = view.scrollHeight;
  }
  function applyLogFilter() {
    $$('#logView .log-line').forEach((n) => { n.style.display = (S.logFilter === 'all' || n.dataset.level === S.logFilter) ? '' : 'none'; });
  }

  /* ------------------------------------------------------------ diff */
  function applyDiff() {
    const d = S.diff || {};
    const added = d.added || [], removed = d.removed || [], changed = d.changed || [];
    $('#diffAddedN').textContent = added.length;
    $('#diffRemovedN').textContent = removed.length;
    $('#diffChangedN').textContent = changed.length;
    $('#diffTotalN').textContent = d.total != null ? d.total : (added.length + removed.length + changed.length);
    const fill = (sel, arr) => {
      const ul = $(sel);
      ul.innerHTML = '';
      arr.slice(0, 300).forEach((f) => { const li = document.createElement('li'); li.textContent = f; ul.appendChild(li); });
      if (arr.length > 300) { const li = document.createElement('li'); li.className = 'more'; li.textContent = '… 还有 ' + (arr.length - 300) + ' 个'; ul.appendChild(li); }
    };
    fill('#diffAddedList', added); fill('#diffRemovedList', removed); fill('#diffChangedList', changed);
    const meta = $('#diffMeta');
    if (d.note) meta.textContent = d.note;
    else meta.textContent = '当前工作目录：' + ((S.cfg && S.cfg.workdir) || '未选择') + ' ｜ 共 ' + (d.total || 0) + ' 项变更' + (d.total ? '，点击右上角「打开 HTML 报告」查看逐行差异' : '');
    $('#diffDot').classList.toggle('hidden', !(d.total > 0));
  }

  /* ------------------------------------------------------------ history */
  async function loadHistory() {
    try {
      const list = await py('list_history');
      S.history = list || [];
      $('#historyBadge').textContent = S.history.length;
      renderHistoryList();
    } catch (e) { /* ignore */ }
  }
  function renderHistoryList() {
    const q = ($('#historySearch').value || '').trim().toLowerCase();
    const box = $('#sessionList');
    box.innerHTML = '';
    const list = S.history.filter((s) => !q || (s.title + ' ' + s.preview + ' ' + s.workdir).toLowerCase().includes(q));
    if (!list.length) {
      box.innerHTML = '<div class="placeholder-box"><div class="empty-ico">🗂</div><b>暂无会话记录</b><span>开始对话后会自动保存在这里</span></div>';
      return;
    }
    list.forEach((s) => {
      const el = document.createElement('div');
      el.className = 'session-item' + (S.selectedSession === s.id ? ' active' : '');
      el.innerHTML = '<b>' + esc(s.title || '未命名') + '</b>' +
        '<p>' + esc(s.preview || '（暂无回复）') + '</p>' +
        '<div class="session-meta"><span class="tag ' + esc(s.engine) + '">' + (s.engine === 'api' ? 'API' : '网页') + ' · ' + esc(s.platform || '') + '</span>' +
        '<span>' + esc((s.updated || '').slice(5, 16)) + '</span><span>' + (s.rounds || 0) + ' 轮 ' + (s.steps || 0) + ' 步</span></div>';
      el.onclick = () => openHistory(s.id);
      box.appendChild(el);
    });
  }
  async function openHistory(id) {
    S.selectedSession = id;
    renderHistoryList();
    const res = await py('get_session', id);
    if (!res.ok) { toast('会话不存在', 'error'); return; }
    renderHistoryDetail(res.session);
  }
  function renderHistoryDetail(s) {
    const pane = $('#historyDetail');
    const msgs = s.messages || [];
    let body = '';
    msgs.forEach((m) => {
      if (m.role === 'tool') {
        const tl = m.tool || {};
        const collapsed = (tl.status === 'done' && !tl.image) ? ' collapsed' : '';
        body += '<div class="tool-card ' + (tl.status || '') + collapsed + '"><div class="tool-head"><div class="tool-ico">' + (TOOL_ICONS[tl.kind] || '🛠') + '</div><div class="tool-title">' + esc(tl.label || '工具') + '</div><div class="tool-sub"></div><span class="pill ' + (tl.status || '') + '">' + (TOOL_STATUS[tl.status] || tl.status || '') + '</span><svg class="tool-chevron" viewBox="0 0 24 24"><path d="M6 9l6 6 6-6"/></svg></div>' +
          '<div class="tool-body"><div class="tool-code"><div class="tool-label">调用代码</div><pre>' + esc(tl.code || '') + '</pre></div>' +
          (tl.result ? '<div class="tool-result"><div class="tool-label">执行结果</div><pre>' + esc(tl.result) + '</pre></div>' : '') + '</div></div>';
      } else if (m.role === 'assistant') {
        body += '<div class="msg assistant"><div class="avatar">✦</div><div class="msg-body"><div class="msg-meta"><b>助手</b><span>' + esc((m.ts || '').slice(11)) + '</span></div><div class="bubble">' + asstInner(m) + '</div></div></div>';
      } else if (m.role === 'user') {
        body += '<div class="msg user"><div class="avatar">你</div><div class="msg-body"><div class="msg-meta"><b>你</b><span>' + esc((m.ts || '').slice(11)) + '</span></div><div class="bubble">' + esc(m.content || '') + '</div></div></div>';
      }
    });
    pane.innerHTML = '<div class="detail-head"><div><h3>' + esc(s.title || '未命名') + '</h3><div class="meta">' + esc(s.created || '') + ' ｜ ' + (s.engine === 'api' ? 'API' : '网页版 · ' + (s.platform || '')) + ' ｜ ' + (s.rounds || 0) + ' 轮 ' + (s.steps || 0) + ' 步<br>工作目录：' + esc(s.workdir || '未设置') + '</div></div>' +
      '<div class="row gap8"><button class="btn small primary-soft" id="histExport">导出 Markdown</button><button class="btn small ghost" id="histOpenDir">打开导出目录</button><button class="btn small danger-soft" id="histDelete">删除</button></div></div>' +
      '<div class="detail-body selectable">' + (body || '<div class="placeholder-box"><b>这条会话没有内容</b></div>') + '</div>';
    $('#histExport').onclick = async () => { const r = await py('export_session', s.id); if (r.ok) { toast('已导出：' + r.path, 'ok'); await py('open_path', r.path); } else toast(r.error || '导出失败', 'error'); };
    $('#histOpenDir').onclick = () => py('open_path', S.paths.exports || '');
    $('#histDelete').onclick = async () => {
      if (await confirmDialog({ title: '删除会话', text: '确定删除这条会话记录吗？此操作不可恢复。', danger: true, okText: '删除' })) {
        await py('delete_session', s.id);
        if (S.selectedSession === s.id) { S.selectedSession = null; $('#historyDetail').innerHTML = '<div class="placeholder-box"><div class="empty-ico">🗂</div><b>选择左侧会话查看完整记录</b><span>所有对话与工具执行都会自动保存到本地。</span></div>'; }
        loadHistory();
      }
    };
  }

  /* ------------------------------------------------------------ skills */
  const SKILL_COLORS = ['#5b8cff', '#7c5cff', '#0ea5e9', '#10b981', '#f59e0b', '#ef4444', '#ec4899', '#14b8a6'];
  function renderSkills(list) {
    S.skills = list || [];
    $('#skillsBadge').textContent = S.skills.length;
    $('#skillCount').textContent = S.skills.length;
    const q = ($('#skillSearch').value || '').trim().toLowerCase();
    const box = $('#skillsGrid');
    box.innerHTML = '';
    const items = S.skills.filter((s) => !q || (s.id + ' ' + s.name + ' ' + s.description).toLowerCase().includes(q));
    if (!items.length) { box.innerHTML = '<div class="placeholder-box"><b>没有匹配的技能</b></div>'; return; }
    items.forEach((s, i) => {
      const color = SKILL_COLORS[(s.id.charCodeAt(0) + i) % SKILL_COLORS.length];
      const el = document.createElement('div');
      el.className = 'skill-card';
      el.innerHTML = '<div class="skill-top"><div class="skill-ico" style="background:linear-gradient(135deg,' + color + ',#1e293b)">' + esc((s.name || s.id).slice(0, 1).toUpperCase()) + '</div>' +
        '<div><div class="skill-name">' + esc(s.name || s.id) + '</div><div class="skill-id">' + esc(s.id) + '</div></div></div>' +
        '<div class="skill-desc">' + esc(s.description || '（该技能没有填写描述，AI 会直接读取 SKILL.md）') + '</div>' +
        '<div class="skill-foot"><span>' + s.files + ' 个文件</span><button class="btn tiny ghost">打开文件夹</button></div>';
      el.querySelector('button').onclick = () => py('open_skill', s.id);
      box.appendChild(el);
    });
  }
  async function loadSkills() {
    try { const r = await py('list_skills'); renderSkills(r.skills); } catch (e) { /* ignore */ }
  }

  /* ------------------------------------------------------------ DSH market */
  async function loadMarket(force) {
    if (S.mloading) return;
    S.mloading = true;
    if (!$('#marketGrid').children.length) $('#marketGrid').innerHTML = '<div class="market-empty">正在加载 DSH 插件目录…</div>';
    try {
      // DSH native status (cached on backend, fast)
      try {
        const dshR = await py('market_dsh_status');
        S.mdsh = (dshR && dshR.dsh) || { available: false };
        S.mcliProfiles = (dshR && dshR.cli_profiles) || [];
        S.mdshPkgs = (dshR && dshR.installed && dshR.installed.packages) || [];
        S.mprofile = (dshR && dshR.cli_profile) || S.mprofile || 'web';
        renderMarketDshBar();
      } catch (e) { S.mdsh = { available: false }; renderMarketDshBar(); }
      const catR = await py('market_categories');
      S.mcats = (catR && catR.categories) || [];
      renderMarketCategories();
      $('#marketCount').textContent = catR && catR.count ? catR.count.toLocaleString() : '…';
      $('#marketMeta').textContent = (catR && catR.offline ? '离线缓存 · ' : '') +
        '目录更新 ' + (catR && catR.updated ? catR.updated : '-');
      if (S.mview === 'installed') { await renderInstalledList(); return; }
      const r = await py('market_search', $('#marketSearch').value.trim(), $('#marketCategory').value,
        $('#marketSort').value, S.mpage, 24, !!force);
      renderMarket(r);
    } catch (e) {
      $('#marketGrid').innerHTML = '<div class="market-empty">加载插件目录失败：' + esc(e.message) + '</div>';
      $('#marketPager').innerHTML = '';
    } finally {
      S.mloading = false;
    }
  }

  function renderMarketDshBar() {
    const bar = $('#marketDshBar');
    if (!bar) return;
    const d = S.mdsh || {};
    if (!d.available) {
      bar.innerHTML = '<span class="hint">未检测到本机 DeepSeek Harness (DSH)：可用「装成技能」「复制 DSH 命令」「交给 AI 安装」三种方式。</span>';
      return;
    }
    const profs = S.mcliProfiles && S.mcliProfiles.length ? S.mcliProfiles : ['web'];
    if (!profs.includes(S.mprofile)) S.mprofile = profs[0];
    const opts = profs.map((p) =>
      '<option value="' + esc(p) + '"' + (p === S.mprofile ? ' selected' : '') + '>' + esc(p) + '</option>').join('');
    bar.innerHTML =
      '<span class="market-dsh-ok">● 已检测到本机 DSH ' + esc(d.version || '') + '</span>' +
      '<span class="hint">安装目标 profile</span>' +
      '<select id="marketProfile" class="mini-select">' + opts + '</select>' +
      '<span class="hint">已装 ' + (S.mdshPkgs || []).length + ' 个插件 · 可直接点「装到 DSH」原生安装</span>' +
      '<span class="hint" title="desktop profile 由 DeepSeek Harness 桌面端独占管理，命令行无法写入">（desktop 由桌面端管理，CLI 安装到 ' + esc(S.mprofile) + '）</span>';
    const sel = $('#marketProfile');
    if (sel) sel.addEventListener('change', (e) => {
      S.mprofile = e.target.value;
      try { py('set_config', { dsh_profile: S.mprofile }); } catch (err) { /* ignore */ }
    });
  }

  function renderMarketCategories() {
    const sel = $('#marketCategory');
    const cur = sel.value;
    sel.innerHTML = '<option value="">全部分类</option>' + S.mcats.map((c) =>
      '<option value="' + esc(c.id) + '">' + esc(c.name) + '</option>').join('');
    sel.value = cur;
  }

  function _fmtNum(n) {
    n = Number(n || 0);
    return n >= 10000 ? (n / 10000).toFixed(1) + '万' : String(n);
  }

  function _marketCardHtml(it) {
    const ico = it.icon
      ? '<img src="' + esc(it.icon) + '" alt="" onerror="this.style.display=\'none\'">'
      : esc((it.name || '?').slice(0, 1).toUpperCase());
    const dshOn = !!(S.mdsh && S.mdsh.available && it.npm);
    const inDsh = !!(it.npm && (S.mdshPkgs || []).indexOf(it.npm) >= 0);
    const tags = ['<span class="market-tag cat">' + esc(it.category_label || it.category || '插件') + '</span>'];
    if (inDsh) tags.push('<span class="market-tag ok">已装到 DSH</span>');
    if (it.installed) tags.push('<span class="market-tag ok">已装技能</span>');
    (it.capabilities || []).slice(0, 3).forEach((c) => tags.push('<span class="market-tag">' + esc(c) + '</span>'));
    const actions = [];
    if (dshOn) {
      actions.push(inDsh
        ? '<button class="btn tiny ghost" data-m-dsh-uninstall="' + esc(it.id) + '">从 DSH 卸载</button>'
        : '<button class="btn tiny primary" data-m-dsh-install="' + esc(it.id) + '">装到 DSH</button>');
    } else if (it.installed) {
      actions.push('<button class="btn tiny ghost" data-m-uninstall="' + esc(it.id) + '">卸载技能</button>');
    } else {
      actions.push('<button class="btn tiny primary-soft" data-m-install="' + esc(it.id) + '">装成技能</button>');
    }
    actions.push('<button class="btn tiny ghost" data-m-detail="' + esc(it.id) + '">详情</button>');
    return '<div class="market-card' + ((inDsh || it.installed) ? ' installed' : '') + '">' +
      '<div class="market-head"><div class="market-ico">' + ico + '</div><div class="market-title">' +
        '<b>' + esc(it.name) + '</b><span>' + esc(it.owner) + (it.npm ? ' · ' + esc(it.npm) : '') + '</span></div></div>' +
      '<div class="market-desc">' + esc(it.description || '暂无简介') + '</div>' +
      '<div class="market-tags">' + tags.join('') + '</div>' +
      '<div class="market-foot"><div class="market-stats"><span>★ ' + _fmtNum(it.stars) + '</span><span>↓ ' + _fmtNum(it.downloads) + '</span></div>' +
        '<div class="market-actions">' + actions.join('') + '</div></div>' +
      '</div>';
  }

  function renderMarket(r) {
    if (!r || !r.ok) return;
    const grid = $('#marketGrid');
    grid.innerHTML = (r.items && r.items.length)
      ? r.items.map(_marketCardHtml).join('')
      : '<div class="market-empty">没有匹配的插件，换个关键词试试</div>';
    const pager = $('#marketPager');
    if (!r.pages || r.pages <= 1) { pager.innerHTML = ''; return; }
    pager.innerHTML =
      '<button class="btn small ghost" data-m-page="' + Math.max(1, r.page - 1) + '"' + (r.page <= 1 ? ' disabled' : '') + '>上一页</button>' +
      '<span class="hint">第 ' + r.page + ' / ' + r.pages + ' 页 · 共 ' + (r.total || 0).toLocaleString() + ' 个</span>' +
      '<button class="btn small ghost" data-m-page="' + Math.min(r.pages, r.page + 1) + '"' + (r.page >= r.pages ? ' disabled' : '') + '>下一页</button>';
  }

  async function renderInstalledList() {
    const grid = $('#marketGrid');
    $('#marketPager').innerHTML = '';
    try {
      const r = await py('market_installed');
      const rows = (r && r.installed) || [];
      grid.innerHTML = rows.length ? rows.map((x) =>
        '<div class="market-card installed">' +
          '<div class="market-head"><div class="market-ico">✓</div><div class="market-title">' +
            '<b>' + esc(x.name) + '</b><span>' + esc(x.owner) + ' · 技能 ' + esc(x.skill_id) + '</span></div></div>' +
          '<div class="market-desc">' + esc(x.install || x.url || '') + '</div>' +
          '<div class="market-tags"><span class="market-tag ok">' +
            (x.present === false ? '技能目录缺失' : '已生效') + '</span><span class="market-tag">' + esc(x.installed_at || '') + '</span></div>' +
          '<div class="market-foot"><div class="market-stats"><span>' + esc(x.source || 'dsh-market') + '</span></div>' +
            '<div class="market-actions"><button class="btn tiny ghost" data-m-uninstall="' + esc(x.id) + '">卸载</button>' +
            '<button class="btn tiny ghost" data-m-skill="' + esc(x.skill_id) + '">打开技能目录</button></div></div>' +
        '</div>').join('') : '<div class="market-empty">还没有从 DSH 市场安装过插件技能</div>';
    } catch (e) { grid.innerHTML = '<div class="market-empty">读取已安装列表失败</div>'; }
  }

  function copyText(text, done) {
    const ok = () => { if (done) done(); };
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(ok).catch(() => {});
    else { const t = document.createElement('textarea'); t.value = text; document.body.appendChild(t); t.select(); document.execCommand('copy'); t.remove(); ok(); }
  }

  async function openMarketDetail(id) {
    try {
      const r = await py('market_detail', id);
      if (!r || !r.ok) { toast((r && r.error) || '读取详情失败', 'error'); return; }
      const it = r.item;
      const root = $('#modalRoot');
      const tags = (it.capabilities || []).map((c) => '<span class="market-tag">' + esc(c) + '</span>').join('');
      const dshOn = !!(S.mdsh && S.mdsh.available && it.npm);
      const inDsh = !!(it.npm && (S.mdshPkgs || []).indexOf(it.npm) >= 0);
      root.innerHTML = '<div class="modal-mask"><div class="modal">' +
        '<div class="modal-head"><div class="mi info">◈</div><div><h3>' + esc(it.name) + '</h3>' +
        '<p>' + esc(it.owner) + (it.npm ? ' · npm: ' + esc(it.npm) : '') + '</p></div></div>' +
        '<div class="modal-body"><div class="market-detail-meta">' +
          '<div><span class="market-tag cat">' + esc(it.category_label || it.category) + '</span> ' +
            (inDsh ? '<span class="market-tag ok">已装到 DSH</span>' : '') +
            (it.installed ? '<span class="market-tag ok">已装技能</span>' : '') + ' ' + tags + '</div>' +
          '<div>' + esc(it.description || '暂无简介') + '</div>' +
          '<div>Star ' + _fmtNum(it.stars) + ' · 下载 ' + _fmtNum(it.downloads) + ' · 收录 ' + esc(it.added || '-') + '</div>' +
          '<div>DSH 安装命令：<code>' + esc(it.install || '-') + '</code></div>' +
          '<div>仓库：<code>' + esc(it.url || '-') + '</code></div>' +
          '<div class="hint">检测到本机 DSH 时可「装到 DSH」原生安装；含 SKILL.md 的插件也可装成 EAgent Next 技能。否则复制命令或交给 AI 按 README 安装。</div>' +
        '</div></div>' +
        '<div class="modal-foot">' +
          '<button class="btn ghost left" id="mdUrl">打开仓库</button>' +
          '<button class="btn ghost" id="mdCopy">复制 DSH 命令</button>' +
          '<button class="btn ghost" id="mdAI">交给 AI 安装</button>' +
          (dshOn
            ? (inDsh
                ? '<button class="btn ghost" id="mdDshUninstall">从 DSH 卸载</button>'
                : '<button class="btn primary" id="mdDshInstall">装到 DSH</button>')
            : (it.installed
                ? '<button class="btn ghost" id="mdUninstall">卸载技能</button>'
                : '<button class="btn primary" id="mdInstall">装成技能</button>')) +
        '</div></div></div>';
      $('#mdUrl').onclick = () => py('open_url', it.url || it.page);
      $('#mdCopy').onclick = () => copyText(it.install, () => toast('已复制 DSH 安装命令', 'ok'));
      $('#mdAI').onclick = async () => {
        const p = await py('market_ai_prompt', id);
        if (p && p.ok) { closeModal(); go('chat'); await py('send_message', p.text); toast('已把安装任务交给 AI', 'ok'); }
      };
      if ($('#mdDshInstall')) $('#mdDshInstall').onclick = async () => {
        $('#mdDshInstall').disabled = true; $('#mdDshInstall').textContent = '安装中…';
        const res = await py('market_install_dsh', id, S.mprofile || undefined);
        closeModal();
        toast(res && res.ok ? res.message : ((res && res.error) || '安装失败'), res && res.ok ? 'ok' : 'error');
        if (res && res.ok && res.output) appendLogs([{ t: new Date().toTimeString().slice(0, 8), level: 'info', msg: 'DSH 安装 ' + res.package + ': ' + res.output.slice(-300) }]);
        loadMarket();
      };
      if ($('#mdDshUninstall')) $('#mdDshUninstall').onclick = async () => {
        const res = await py('market_uninstall_dsh', id, S.mprofile || undefined);
        closeModal(); toast(res && res.ok ? res.message : ((res && res.error) || '卸载失败'), res && res.ok ? 'ok' : 'error');
        loadMarket();
      };
      if ($('#mdInstall')) $('#mdInstall').onclick = async () => {
        $('#mdInstall').disabled = true; $('#mdInstall').textContent = '安装中…';
        const res = await py('market_install', id);
        closeModal();
        toast(res && res.ok ? res.message : ((res && res.error) || '安装失败'), res && res.ok ? 'ok' : 'error');
        loadMarket();
      };
      if ($('#mdUninstall')) $('#mdUninstall').onclick = async () => {
        await py('market_uninstall', id); closeModal(); toast('已卸载', 'ok'); loadMarket();
      };
    } catch (e) { toast('读取详情失败: ' + e.message, 'error'); }
  }

  async function doMarketInstall(id) {
    toast('正在下载并安装插件技能…', 'info');
    try {
      const res = await py('market_install', id);
      toast(res && res.ok ? res.message : ((res && res.error) || '安装失败'), res && res.ok ? 'ok' : 'error');
      loadMarket();
    } catch (e) { toast('安装失败: ' + e.message, 'error'); }
  }
  async function doMarketUninstall(id) {
    try {
      const res = await py('market_uninstall', id);
      toast(res && res.ok ? '已卸载插件技能' : ((res && res.error) || '卸载失败'), res && res.ok ? 'ok' : 'error');
      loadMarket();
    } catch (e) { toast('卸载失败: ' + e.message, 'error'); }
  }
  async function doMarketDshInstall(id) {
    toast('正在调用本机 DSH 安装插件…', 'info');
    try {
      const res = await py('market_install_dsh', id, S.mprofile || undefined);
      toast(res && res.ok ? res.message : ((res && res.error) || '安装失败'), res && res.ok ? 'ok' : 'error');
      if (res && res.ok && res.output) appendLogs([{ t: new Date().toTimeString().slice(0, 8), level: 'info', msg: 'DSH 安装 ' + res.package + ': ' + res.output.slice(-300) }]);
      loadMarket();
    } catch (e) { toast('安装失败: ' + e.message, 'error'); }
  }
  async function doMarketDshUninstall(id) {
    try {
      const res = await py('market_uninstall_dsh', id, S.mprofile || undefined);
      toast(res && res.ok ? res.message : ((res && res.error) || '卸载失败'), res && res.ok ? 'ok' : 'error');
      loadMarket();
    } catch (e) { toast('卸载失败: ' + e.message, 'error'); }
  }

  function bindMarket() {
    const grid = $('#marketGrid'), pager = $('#marketPager');
    grid.addEventListener('click', (e) => {
      const btn = e.target.closest('button[data-m-install], button[data-m-uninstall], button[data-m-detail], button[data-m-skill], button[data-m-dsh-install], button[data-m-dsh-uninstall]');
      if (!btn) return;
      if (btn.dataset.mDshInstall) return doMarketDshInstall(btn.dataset.mDshInstall);
      if (btn.dataset.mDshUninstall) return doMarketDshUninstall(btn.dataset.mDshUninstall);
      if (btn.dataset.mInstall) return doMarketInstall(btn.dataset.mInstall);
      if (btn.dataset.mUninstall) return doMarketUninstall(btn.dataset.mUninstall);
      if (btn.dataset.mDetail) return openMarketDetail(btn.dataset.mDetail);
      if (btn.dataset.mSkill) return py('open_skill', btn.dataset.mSkill);
    });
    pager.addEventListener('click', (e) => {
      const btn = e.target.closest('button[data-m-page]');
      if (btn && !btn.disabled) { S.mpage = parseInt(btn.dataset.mPage, 10) || 1; loadMarket(); }
    });
    $('#marketSearch').addEventListener('input', () => {
      clearTimeout(S.mtimer);
      S.mtimer = setTimeout(() => { S.mview = 'browse'; S.mpage = 1; loadMarket(); }, 350);
    });
    $('#marketCategory').addEventListener('change', () => { S.mview = 'browse'; S.mpage = 1; loadMarket(); });
    $('#marketSort').addEventListener('change', () => { S.mview = 'browse'; S.mpage = 1; loadMarket(); });
    $('#marketRefresh').addEventListener('click', () => {
      toast('正在刷新 DSH 插件目录…', 'info');
      S.mview = 'browse'; S.mpage = 1; loadMarket(true);
    });
    $('#marketInstalledBtn').addEventListener('click', () => {
      S.mview = S.mview === 'installed' ? 'browse' : 'installed';
      $('#marketInstalledBtn').classList.toggle('primary-soft', S.mview === 'browse');
      $('#marketInstalledBtn').classList.toggle('ghost', S.mview === 'installed');
      $('#marketInstalledBtn').textContent = S.mview === 'installed' ? '返回目录' : '已安装';
      loadMarket();
    });
  }

  /* ------------------------------------------------------------ settings actions */
  async function setCfg(patch) {
    try {
      const r = await py('set_config', patch);
      if (r && r.ok) { S.cfg = r.config; S.state = r.state; applyConfig(); applyState(); applyDiagnose(); }
    } catch (e) { toast('保存失败: ' + e.message, 'error'); }
  }

  async function chooseDir() {
    try {
      const r = await py('choose_workdir');
      if (r && r.ok) { toast('工作目录已设置为 ' + r.workdir, 'ok'); S.cfg.workdir = r.workdir; applyConfig(); }
      else if (r && r.error) toast(r.error, 'error');
    } catch (e) { toast('选择目录失败: ' + e.message, 'error'); }
  }

  async function launchBrowser() {
    toast('正在启动调试浏览器…', 'info');
    const r = await py('launch_browser');
    if (r && r.info) { S.diag = r.info; applyDiagnose(); }
    if (r && r.ok) toast('浏览器已就绪，请在弹出的窗口中登录账号', 'ok');
    else toast((r && r.message) || '启动失败', 'error');
  }

  async function diagnose() {
    try { const d = await py('diagnose'); S.diag = d; applyDiagnose(); } catch (e) { /* ignore */ }
  }

  async function startSession(mode) {
    if (S.state.busy) return;
    const r = await py('start_session', mode);
    if (!r || !r.ok) return;
    S.messages = []; renderAllMessages();
    if (r.session_id) S.session = r.session_id;
  }

  /* ------------------------------------------------------------ event wiring */
  window.__push = function (event, data) {
    try {
      switch (event) {
        case 'state': S.state = data; applyState(); break;
        case 'config_changed': S.cfg = data.config; applyConfig(); applyState(); applyDiagnose(); break;
        case 'diagnose': S.diag = data; applyDiagnose(); break;
        case 'session': S.session = data.session; S.messages = (data.session && data.session.messages) || []; renderAllMessages(); break;
        case 'message': addMessage(data.message); break;
        case 'message_update': updateMessage(data.id, data.patch); break;
        case 'delta': onDelta(data); break;
        case 'approval': showApproval(data); break;
        case 'approval_closed': closeApproval(data.id); break;
        case 'toast': toast(data.text, data.kind); break;
        case 'diff': S.diff = data; applyDiff(); break;
        case 'log': appendLogs(data); break;
        case 'skills': renderSkills(data.skills); break;
        case 'sites_changed': S.sites = data.sites; applyConfig(); break;
        case 'dsh_task_done': loadDshLinkStatus(); break;
        case 'dsh_link_step':
          S.dshSteps = (S.dshSteps || []).concat([{ name: data.name, ok: data.ok, detail: data.detail }]);
          renderDshSteps(S.dshSteps, 'running');
          break;
        case 'dsh_link_done':
          renderDshSteps((data && data.steps) || S.dshSteps || [], data && data.ok ? 'ok' : 'fail');
          if (data && data.status) renderDshLinkBox(data.status);
          break;
        case 'shutdown': showShutdown(); break;
      }
    } catch (e) { console.error('event error', event, e); }
  };

  function showShutdown() {
    const root = $('#modalRoot');
    if (!root) return;
    root.innerHTML = '<div class="modal-mask"><div class="modal" style="width:min(460px,90vw)"><div class="modal-body" style="text-align:center;padding:30px 20px">' +
      '<div class="empty-ico">👋</div><b style="font-size:15px">EAgent Next 已退出</b><p class="muted" style="margin:8px 0 0;line-height:1.7">本地服务已停止，可以关闭此窗口了。</p></div></div></div>';
  }

  function onDelta(d) {
    const m = findMsg(d.id);
    if (!m) return;
    m.content = d.text || '';
    if (d.thinking !== undefined) m.thinking = d.thinking || '';
    m.streaming = true;
    const el = $('.msg[data-id="' + d.id + '"]');
    if (el) {
      const b = el.querySelector('.bubble');
      if (b) b.innerHTML = asstInner(m);
    }
    if (S.scrollPinned) scrollToBottom(false);
  }

  /* ------------------------------------------------------------ page nav */
  const PAGE_TITLES = { chat: '对话', history: '历史记录', skills: '技能包', market: '插件市场', changes: '文件变更', logs: '运行日志', settings: '设置' };
  function go(page) {
    S.page = page;
    $$('#nav .nav-item').forEach((b) => b.classList.toggle('active', b.dataset.page === page));
    $$('.page').forEach((p) => p.classList.toggle('active', p.id === 'page-' + page));
    $('#pageTitle').textContent = PAGE_TITLES[page] || page;
    if (page === 'chat') {
      $('#pageSub').textContent = ((S.state.session_title ? S.state.session_title + ' · ' : '') + (S.cfg.workdir || '未选择工作目录'));
    } else if (page === 'history') { $('#pageSub').textContent = S.history.length + ' 条本地会话'; loadHistory(); }
    else if (page === 'skills') { $('#pageSub').textContent = S.skills.length + ' 个技能'; }
    else if (page === 'market') { $('#pageSub').textContent = 'DeepSeek Harness 社区插件目录'; loadMarket(); }
    else if (page === 'changes') { $('#pageSub').textContent = S.cfg.workdir || '未选择工作目录'; refreshDiff(false); }
    else if (page === 'logs') { $('#pageSub').textContent = '实时输出'; const v = $('#logView'); v.scrollTop = v.scrollHeight; }
    else if (page === 'settings') { $('#pageSub').textContent = '引擎 · 提示词 · 自动化 · 数据'; loadDshLinkStatus(); }
  }

  async function refreshDiff(reset) {
    try {
      const r = await py('refresh_diff', !!reset);
      if (r && r.ok) { S.diff = r; applyDiff(); if (reset) toast(r.note || '已重置基线', 'ok'); }
      else if (r && r.error) toast(r.error, 'error');
    } catch (e) { /* ignore */ }
  }

  /* ------------------------------------------------------------ composer */
  function autoGrow() {
    const ta = $('#input');
    ta.style.height = 'auto';
    ta.style.height = Math.min(190, ta.scrollHeight) + 'px';
  }
  function renderAttachments() {
    const box = $('#attachments');
    box.classList.toggle('hidden', S.attachments.length === 0);
    box.innerHTML = '';
    S.attachments.forEach((f, idx) => {
      const el = document.createElement('span');
      el.className = 'attach-chip';
      el.innerHTML = '<span title="' + esc(f) + '">📎 ' + esc(baseName(f)) + '</span><button title="移除">×</button>';
      el.querySelector('button').onclick = () => { S.attachments.splice(idx, 1); renderAttachments(); };
      box.appendChild(el);
    });
  }
  async function doSend() {
    if (S.state.busy) return;
    const ta = $('#input');
    const text = ta.value;
    const files = S.attachments.slice();
    if (!text.trim() && !files.length) return;
    const r = await py('send_message', text, files);
    if (r && r.ok) {
      ta.value = ''; autoGrow(); S.attachments = []; renderAttachments(); scrollToBottom(true);
      ta.focus();
    }
  }
  async function doAttach() {
    const r = await py('choose_files');
    if (r && r.ok && r.files) {
      r.files.forEach((f) => { if (!S.attachments.includes(f)) S.attachments.push(f); });
      renderAttachments();
    }
  }

  /* ------------------------------------------------------------ draft */
  function openDraft() {
    $('#draftDrawer').classList.remove('hidden');
    const dt = $('#draftText');
    dt.dataset.dirty = '';
    dt.focus();
  }
  function saveDraft() {
    const dt = $('#draftText');
    clearTimeout(S.draftTimer);
    S.draftTimer = setTimeout(async () => {
      await setCfg({ draft: dt.value });
      dt.dataset.dirty = '';
      $('#draftStatus').textContent = '已自动保存 ' + new Date().toTimeString().slice(0, 8);
    }, 600);
  }

  /* ------------------------------------------------------------ settings binding */
  function bindSettings() {
    $$('input[name="engine"]').forEach((r) => r.addEventListener('change', () => { if (r.checked) setCfg({ engine: r.value }); }));
    $('#setPlatform').addEventListener('change', (e) => setCfg({ platform: e.target.value }));
    $('#platformSelect').addEventListener('change', (e) => setCfg({ platform: e.target.value }));
    $$('#engineSeg button').forEach((b) => b.addEventListener('click', () => setCfg({ engine: b.dataset.engine })));
    $$('#themeSeg button').forEach((b) => b.addEventListener('click', () => setCfg({ theme: b.dataset.theme })));
    const bindCheck = (sel, key) => $(sel).addEventListener('change', (e) => setCfg({ [key]: e.target.checked }));
    bindCheck('#chkAutoExec', 'auto_exec');
    bindCheck('#chkEnterSend', 'enter_to_send');
    bindCheck('#setAutoExec', 'auto_exec');
    bindCheck('#setAutoKill', 'auto_kill_ps');
    bindCheck('#setDelayEnabled', 'delay_enabled');
    bindCheck('#setAutoDiff', 'auto_diff');
    bindCheck('#setShowConsole', 'show_console');
    bindCheck('#setEnterSend', 'enter_to_send');
    const bindNum = (sel, key) => $(sel).addEventListener('change', (e) => setCfg({ [key]: parseInt(e.target.value || '0', 10) }));
    bindNum('#setDelayMin', 'delay_min'); bindNum('#setDelayMax', 'delay_max');
    bindNum('#setAppendEvery', 'append_every'); bindNum('#setReplyTimeout', 'reply_timeout'); bindNum('#setPort', 'cdp_port');

    $('#advSave').addEventListener('click', async () => {
      await setCfg({ browser_path: $('#setBrowserPath').value.trim(), cdp_port: parseInt($('#setPort').value || '7891', 10) });
      toast('高级设置已保存', 'ok');
    });
    $('#setBrowserBrowse').addEventListener('click', async () => {
      const r = await py('choose_files');
      if (r && r.ok && r.files && r.files.length) { $('#setBrowserPath').value = r.files[0]; await setCfg({ browser_path: r.files[0] }); }
    });

    // API preset
    const PRESETS = {
      deepseek: { format: 'OpenAI', url: 'https://api.deepseek.com', model: 'deepseek-flash', reasoning: 'high' },
      openai: { format: 'OpenAI', url: 'https://api.openai.com', model: 'gpt-4o-mini', reasoning: 'high' },
      anthropic: { format: 'Anthropic', url: 'https://api.anthropic.com', model: 'claude-sonnet-4-20250514', reasoning: 'high' },
    };
    $$('#apiPreset button').forEach((b) => b.addEventListener('click', () => {
      const p = PRESETS[b.dataset.preset];
      $$('#apiPreset button').forEach((x) => x.classList.toggle('active', x === b));
      $('#apiUrl').value = p.url; $('#apiModel').value = p.model; $('#apiReasoning').value = p.reasoning;
      $('#apiPreset').dataset.format = p.format;
    }));
    const collectApi = () => ({
      preset: ($('#apiPreset button.active') || {}).dataset ? $('#apiPreset button.active').dataset.preset : 'deepseek',
      format: PRESETS[($('#apiPreset button.active') || { dataset: { preset: 'deepseek' } }).dataset.preset].format,
      key: $('#apiKey').value.trim(), url: $('#apiUrl').value.trim(), model: $('#apiModel').value.trim(), reasoning: $('#apiReasoning').value,
    });
    $('#apiSave').addEventListener('click', async () => {
      const r = await py('save_api', collectApi());
      if (r && r.ok) { toast('API 配置已保存', 'ok'); S.cfg.api = r.api; applyConfig(); applyDiagnose(); }
    });
    $('#apiTest').addEventListener('click', async () => {
      const el = $('#apiTestResult'); el.textContent = '测试中…'; el.className = 'test-result';
      const r = await py('test_api', collectApi());
      if (r && r.ok) { el.textContent = '✓ ' + r.message; el.className = 'test-result ok'; }
      else { el.textContent = '✗ ' + ((r && r.error) || '失败'); el.className = 'test-result bad'; }
    });
    $('#apiKeyEye').addEventListener('click', () => {
      const k = $('#apiKey'); k.type = k.type === 'password' ? 'text' : 'password';
    });
    bindSites();
  }

  /* ------------------------------------------------------------ prompt modal */
  function openPromptEditor() {
    const p = S.prompt || {};
    const root = $('#modalRoot');
    root.innerHTML = '<div class="modal-mask"><div class="modal wide">' +
      '<div class="modal-head"><div class="mi info">✎</div><div><h3>编辑系统提示词</h3><p>保持「识别头 / 识别尾」工具语法不变，AI 才能正确调用本地工具。</p></div></div>' +
      '<div class="modal-body">' +
      '<div class="field-label"><span>系统提示词（上传为「角色扮演.txt」发给 AI）</span><span>' + (p.is_custom ? '自定义' : '内置默认') + '</span></div>' +
      '<textarea id="pmSystem" rows="16" spellcheck="false"></textarea>' +
      '<div class="field-label"><span>每 N 轮自动附加的防漂移提示词</span><span>建议保持简短</span></div>' +
      '<input type="text" id="pmAppend" style="width:100%">' +
      '<div class="field-label"><span>自动附加间隔（轮）</span></div>' +
      '<input type="number" id="pmEvery" min="1" max="20" style="width:110px">' +
      '</div>' +
      '<div class="modal-foot"><button class="btn ghost left" id="pmReset">恢复内置默认</button><button class="btn ghost" id="pmCancel">取消</button><button class="btn primary" id="pmSave">保存</button></div>' +
      '</div></div>';
    $('#pmSystem').value = p.effective || '';
    $('#pmAppend').value = p.auto_append || '';
    $('#pmEvery').value = p.append_every || 3;
    $('#pmCancel').onclick = closeModal;
    $('#pmReset').onclick = async () => {
      if (await confirmDialog({ title: '恢复默认提示词', text: '将丢弃自定义提示词，恢复为内置默认版本（兼容原版 EAgent 工具协议）。', okText: '恢复默认' })) {
        const r = await py('reset_prompt');
        if (r && r.ok) { S.prompt = await py('get_prompt'); closeModal(); renderPromptPreview(); toast('已恢复内置默认提示词', 'ok'); }
      }
    };
    $('#pmSave').onclick = async () => {
      const r = await py('save_prompt', $('#pmSystem').value, $('#pmAppend').value, parseInt($('#pmEvery').value || '3', 10));
      if (r && r.ok) { S.prompt = await py('get_prompt'); closeModal(); renderPromptPreview(); toast('提示词已保存', 'ok'); }
    };
  }

  /* ------------------------------------------------------------ global events */
  function bindEvents() {
    // nav
    $$('#nav .nav-item').forEach((b) => b.addEventListener('click', () => go(b.dataset.page)));
    // topbar
    $('#btnWorkdir').addEventListener('click', chooseDir);
    $('#btnDock').addEventListener('click', async () => { const r = await py('dock_browser'); if (r && r.ok) toast(r.message, 'ok'); });
    $('#btnBrowser').addEventListener('click', async () => {
      const d = await py('diagnose'); S.diag = d; applyDiagnose();
      if (d.browser_running) { const r = await py('focus_browser'); if (r && r.ok) toast(r.message, 'ok'); }
      else launchBrowser();
    });
    $('#btnNewChat').addEventListener('click', async () => {
      if (S.state.busy) { toast('请先停止当前任务', 'warn'); return; }
      const r = await py('new_chat');
      if (r && r.ok) { S.messages = []; S.session = null; S.diff = { added: [], removed: [], changed: [], total: 0 }; renderAllMessages(); applyDiff(); go('chat'); }
    });
    // onboarding
    $('#obChooseDir').addEventListener('click', chooseDir);
    $('#obLaunch').addEventListener('click', launchBrowser);
    $('#obCheck').addEventListener('click', async () => { await diagnose(); toast('已重新检测连接状态', 'info'); });
    $('#obStartNew').addEventListener('click', () => startSession('new'));
    $('#obStartContinue').addEventListener('click', () => startSession('continue'));
    const obDsh = $('#obDshLink');
    if (obDsh) obDsh.addEventListener('click', async () => {
      go('settings');
      const one = $('#dshOneClick');
      if (one) one.click();
    });
    // status card
    $('#statusCard').addEventListener('click', async () => { const d = await py('diagnose'); S.diag = d; applyDiagnose(); toast(d.detail || '已重新检测', d.connected ? 'ok' : 'warn'); });
    // composer
    const ta = $('#input');
    ta.addEventListener('input', autoGrow);
    ta.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && e.ctrlKey) { e.preventDefault(); doSend(); return; }
      if (e.key === 'Enter' && !e.ctrlKey && !e.shiftKey && !e.altKey && S.cfg.enter_to_send && !e.isComposing) { e.preventDefault(); doSend(); }
    });
    $('#btnSend').addEventListener('click', doSend);
    $('#btnStop').addEventListener('click', async () => { await py('stop'); toast('已请求停止', 'warn'); });
    $('#btnSkipDelay').addEventListener('click', async () => { await py('skip_delay'); });
    $('#btnAttach').addEventListener('click', doAttach);
    $('#btnDraft').addEventListener('click', () => { const d = $('#draftDrawer'); if (d.classList.contains('hidden')) openDraft(); else d.classList.add('hidden'); });
    $('#draftClose').addEventListener('click', () => $('#draftDrawer').classList.add('hidden'));
    $('#draftInsert').addEventListener('click', () => { const v = $('#draftText').value; if (v) { ta.value = (ta.value ? ta.value + '\n' : '') + v; autoGrow(); ta.focus(); } $('#draftDrawer').classList.add('hidden'); });
    $('#draftText').addEventListener('input', () => { $('#draftText').dataset.dirty = '1'; $('#draftStatus').textContent = '输入中…'; saveDraft(); });
    // scroll pin
    $('#chatScroll').addEventListener('scroll', () => { S.scrollPinned = nearBottom(); });

    // delegated clicks: copy buttons, tool collapse, image/links
    document.addEventListener('click', (e) => {
      const copy = e.target.closest('.copy-btn');
      if (copy) {
        const text = decodeURIComponent(copy.dataset.copy || '');
        const done = () => { copy.textContent = '已复制'; setTimeout(() => { copy.textContent = '复制'; }, 1200); };
        if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(done).catch(() => {});
        else { const t = document.createElement('textarea'); t.value = text; document.body.appendChild(t); t.select(); document.execCommand('copy'); t.remove(); done(); }
        return;
      }
      const cm = e.target.closest('[data-copy-msg]');
      if (cm) {
        const m = findMsg(cm.dataset.copyMsg);
        if (m) { navigator.clipboard && navigator.clipboard.writeText(m.content || '').then(() => toast('已复制回复内容', 'ok')); }
        return;
      }
      const head = e.target.closest('.tool-head');
      if (head && !window.getSelection().toString()) {
        head.parentElement.classList.toggle('collapsed');
        return;
      }
      const a = e.target.closest('a[href^="http"]');
      if (a) { e.preventDefault(); py('open_url', a.href); }
    });

    // history toolbar
    $('#historyRefresh').addEventListener('click', loadHistory);
    $('#historySearch').addEventListener('input', renderHistoryList);
    // skills toolbar
    $('#skillSearch').addEventListener('input', () => renderSkills(S.skills));
    $('#skillOpenDir').addEventListener('click', () => py('open_path', S.paths.skills));
    $('#skillReload').addEventListener('click', async () => { const r = await py('reload_skills'); if (r && r.ok) { renderSkills(r.skills); toast('已重新解压内置技能', 'ok'); } });
    // diff toolbar
    $('#diffRefresh').addEventListener('click', () => refreshDiff(false));
    $('#diffReset').addEventListener('click', async () => {
      if (await confirmDialog({ title: '重置比对基线', text: '将把当前工作目录状态设为新的基线，之前的变更将不再显示。', okText: '重置基线' })) refreshDiff(true);
    });
    $('#diffOpen').addEventListener('click', async () => { const r = await py('open_diff_report'); if (r && !r.ok) toast(r.error || '生成报告失败', 'error'); });
    // logs toolbar
    $$('#logFilter button').forEach((b) => b.addEventListener('click', () => { S.logFilter = b.dataset.level; $$('#logFilter button').forEach((x) => x.classList.toggle('active', x === b)); applyLogFilter(); }));
    $('#logClear').addEventListener('click', async () => { await py('clear_logs'); S.logs = []; $('#logView').innerHTML = ''; });
    $('#logOpenDir').addEventListener('click', () => py('open_path', S.paths.logs));
    // settings
    bindSettings();
    bindMarket();
    bindDshLink();
    $('#setChooseDir').addEventListener('click', chooseDir);
    $('#setOpenDir').addEventListener('click', () => { if (S.cfg.workdir) py('open_path', S.cfg.workdir); else toast('请先选择工作目录', 'warn'); });
    $('#promptEdit').addEventListener('click', openPromptEditor);
    $('#openDataDir').addEventListener('click', () => py('open_path', S.paths.data));
    $('#openLogDir').addEventListener('click', () => py('open_path', S.paths.logs));
    $('#aboutGithub').addEventListener('click', () => py('open_url', S.boot.github));
    $('#btnElevate').addEventListener('click', async () => { const r = await py('restart_as_admin'); if (r && !r.ok) toast(r.error || '无法提权', 'warn'); });
    $('#btnQuit').addEventListener('click', async () => {
      if (await confirmDialog({ title: '退出程序', text: '退出后将停止当前任务并关闭调试浏览器，确定退出吗？', okText: '退出' })) {
        try { await py('quit_app'); } catch (e) { /* ignore */ }
      }
    });
    $('#btnResetAll').addEventListener('click', async () => {
      const ok = await confirmDialog({ title: '重置全部数据', danger: true, okText: '删除并退出', html: '将删除以下本地数据（不可恢复）：<br>• 历史会话、运行日志、导出文件<br>• 解压的技能包与浏览器配置<br>• 所有自定义设置<br><br>程序随后会退出，请手动重新启动。' });
      if (ok) { await py('reset_all'); toast('已重置，程序即将退出', 'ok'); setTimeout(() => py('quit_app'), 800); }
    });

    // keyboard
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        if ($('#approvalModal')) { const d = $('#apDeny'); if (d) d.click(); return; }
        if ($('#modalRoot').children.length) { closeModal(); return; }
        if (!$('#draftDrawer').classList.contains('hidden')) $('#draftDrawer').classList.add('hidden');
      }
    });
    // history badge auto refresh after rounds
    setInterval(() => { if (S.page !== 'history') loadHistory(); }, 20000);
  }

  /* ------------------------------------------------------------ init */
  async function init() {
    if (S.inited) return;
    S.inited = true;
    let boot;
    try { boot = await py('get_bootstrap'); } catch (e) { setTimeout(() => { S.inited = false; init(); }, 300); return; }
    S.boot = boot; S.cfg = boot.config; S.state = boot.state; S.diag = boot.diagnose; S.prompt = boot.prompt; S.paths = boot.paths; S.sites = boot.sites || [];
    $('#verBadge').textContent = 'v' + boot.version;
    $('#aboutVersion').textContent = 'v' + boot.version;
    $('#aboutData').textContent = boot.paths.data;
    $('#aboutAdmin').textContent = boot.is_admin ? '管理员' : '普通权限（部分系统操作可能受限）';
    $('#btnElevate').classList.toggle('hidden', !!boot.is_admin);
    $('#browserDetected').textContent = '';
    bindEvents();
    applyConfig(); applyState(); applyDiagnose(); applyDiff();
    loadHistory(); loadSkills();
    const logs = await py('get_logs');
    if (logs && logs.logs) appendLogs(logs.logs);
    const view = $('#logView'); view.scrollTop = view.scrollHeight;
    if (boot.legacy_note) toast(boot.legacy_note, 'ok');
    setTimeout(() => $('#input').focus(), 300);
  }

  window.addEventListener('error', function (e) {
    try { py('report_js_error', (e.message || 'error') + ' @ ' + (e.filename || '') + ':' + (e.lineno || 0)); } catch (err) { /* ignore */ }
  });
  window.addEventListener('unhandledrejection', function (e) {
    try { py('report_js_error', 'promise: ' + ((e.reason && e.reason.message) || e.reason)); } catch (err) { /* ignore */ }
  });

  function boot() {
    connectEvents();
    startHeartbeat();
    init();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
