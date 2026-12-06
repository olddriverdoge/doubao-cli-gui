// ==UserScript==
// @name         豆包网页 · 本地 CLI 桥接
// @namespace    doubao-cli-gui
// @version 0.1.96
// @description  官方页面做视觉层，输入框改成"直连本机 doubao-cli"的写法；一条消息由本地 CLI 真跑，历史仍由云端同步。
// @author       doubao-cli-gui
// @match        https://www.doubao.com/*
// @match        https://doubao.com/*
// @match        https://*.doubao.com/*
// @grant        none
// @run-at       document-start
// ==/UserScript==

(function () {
  'use strict';

  // 0.1.30：脚本自报版本。前端效果没变化时，先看这里对不对，
  // 再也不用猜是「没同步」还是「代码没生效」。
  var SCRIPT_VERSION = '0.1.96';
  // 0.1.31：同一页面已经有一份桥接在跑，就别再装第二份。两份同时拦 fetch，
  // 同一条消息会发两遍，看起来就像「两个会话里都出现了这句话」。
  if (window.__DBG_BRIDGE_VER__) {
    try {
      alert('这个页面已经有桥接脚本在跑（v' + window.__DBG_BRIDGE_VER__ + '），本次注入已跳过。\n要换新版本：先刷新页面，再注入一次。');
    } catch (e) {}
    return;
  }
  // 每次注入一个唯一 id，服务端据此判断「同一句话是不是两份脚本各发了一遍」。
  var INSTANCE_ID = 'i' + Math.random().toString(36).slice(2, 10) + Date.now().toString(36).slice(-4);
  // 0.1.40：发送请求必须自报「来自页面脚本」，服务端据此拒绝一切其它来源
  var SEND_SOURCE = 'userscript';
  // 0.1.43：只认「用户真的点了」。所有发送前都要有 3 秒内的真实手势，
  // 并且要向服务端换一个一次性令牌——后台静默调用拿不到令牌，发不出去。
  var lastGestureAt = 0;
  function noteGesture() { lastGestureAt = Date.now(); }
  function gestureFresh(ms) { return (Date.now() - lastGestureAt) <= (ms || 3000); }
  try {
    ['pointerdown', 'mousedown', 'keydown', 'touchstart'].forEach(function (name) {
      window.addEventListener(name, noteGesture, true);
    });
  } catch (e) {}

  function withIntent(fn) {
    return rpc('/api/web/intent', { method: 'POST', body: { inst: INSTANCE_ID } }).then(function (r) {
      if (!r || !r.ok || !r.intent) {
        var err = new Error((r && r.error) || '拿不到发送令牌');
        err.rejected = (r && r.rejected) || 'no-intent';
        throw err;
      }
      return fn(r.intent);
    });
  }
  try {
    window.__DBG_BRIDGE_VER__ = SCRIPT_VERSION;
    window.__DBG_BRIDGE_AT__ = Date.now();
  } catch (e) {}

  // 0.1.19：地址可覆盖（localStorage.dbg.bridge.base），默认仍是 8765
  // 0.1.20：后端修了运行中状态卡「待审批」，脚本本身行为不变
  // 0.1.21：优先连只跑桥接的 8989，不通再回落 8765（完整 GUI），哪边活着用哪边
  // 0.1.22：缺 token / token 不对时直接在浮动条里给输入框，不再让人去翻日志
  // 0.1.24：GUI 和桥接共用一个端口，注入端不再在 8989/8765 之间猜
  var DEFAULT_BASES = ['http://127.0.0.1:8989'];
  var BASES = (function () {
    try {
      var saved = localStorage.getItem('dbg.bridge.base');
      if (saved) return [saved];
    } catch (e) {}
    return DEFAULT_BASES.slice();
  })();
  var baseIndex = 0;
  var BASE = BASES[0];

  function rotateBase() {
    if (BASES.length < 2) return;
    baseIndex = (baseIndex + 1) % BASES.length;
    BASE = BASES[baseIndex];
  }
  var K = {
    token: 'dbg.bridge.token',
    mode: 'dbg.bridge.mode',
    rule: 'dbg.bridge.rule',
    fresh: 'dbg.bridge.fresh',
    cid: 'dbg.bridge.cid',  // 0.1.28：手动选过的会话，在地址栏没有 id 时锁住它
    pos: 'dbg.bridge.pos',  // 0.1.47：浮条被拖到哪儿了
    errSeen: 'dbg.bridge.errseen'  // 0.1.47：哪条 CLI 错误已经点过「知道了」
  };

  function readPos() {
    try {
      var v = JSON.parse(get(K.pos, 'null') || 'null');
      if (v && isFinite(v.left) && isFinite(v.top)) return { left: +v.left, top: +v.top };
    } catch (e) {}
    return null;
  }
  // 由 /api/web/bridge.js?t=<token> 注入，书签方式就不用再手填
  var FALLBACK_TOKEN = (typeof window !== 'undefined' && window.__DBG_BRIDGE_TOKEN__) || '';

  function get(key, dflt) {
    try { var v = localStorage.getItem(key); return v === null ? dflt : v; } catch (e) { return dflt; }
  }
  function set(key, value) {
    try { localStorage.setItem(key, String(value)); } catch (e) {}
  }
  // 0.1.24：默认「接管中」。默认 probe 的话，装完不点那一下，消息其实还走云端
  function mode() { return get(K.mode, 'bridge'); }
  function token() { return get(K.token, '') || FALLBACK_TOKEN; }

  // ---------- 发送端点识别 ----------

  var DEFAULT_RULES = [
    '/chat/completion',
    '/api/.*(chat|message|conversation).*(send|create|submit|completion)',
    '/api/chat/completion',
    '/send_message',
    '/(chat|conversation)/(send|create)'
  ];
  function rules() {
    var raw = get(K.rule, '');
    if (!raw) return DEFAULT_RULES;
    try { var arr = JSON.parse(raw); return Array.isArray(arr) && arr.length ? arr : DEFAULT_RULES; } catch (e) { return DEFAULT_RULES; }
  }
  function matchSend(url) {
    return rules().some(function (pat) {
      try { return new RegExp(pat, 'i').test(url); } catch (e) { return false; }
    });
  }

  // 官方页面的「停止」只把云端那一轮标记停掉，本地 CLI 还在跑。
  // 命中这类请求时顺手也停一下本地；排除本机接口，避免调 /api/web/stop 时自己触发自己。
  function isStop(url) {
    var u = String(url || '');
    if (!u || u.indexOf('127.0.0.1') >= 0 || u.indexOf('/api/web/') >= 0) return false;
    return /[\/_\-](stop|cancel|abort|interrupt)([\/_\-.?]|$)/i.test(u);
  }
  // 0.1.51：判断这个停止请求是不是冲着「当前会话」来的。
  // 不带会话信息的、或带了并且就是当前 cid 的，才认；别的客户端/别的会话一律不认。
  function stopTargetsCurrent(body, url) {
    var cid = cidFromUrl() || lockedCid() || '';
    var text = String(body || '') + ' ' + String(url || '');
    // 0.1.52：没有会话号就一律不停。以前「不带 id 就当停当前」会把页面
    // 其它地方的取消操作算到本机头上，等于替人打断 agent。
    if (!cid) return false;
    return text.indexOf(cid) >= 0;
  }

  function localStop() {
    var at = Date.now();
    if (localStop.at && at - localStop.at < 2000) return;   // 连点去抖
    localStop.at = at;
    rpc('/api/web/stop', { method: 'POST', body: {} }).catch(function () {});
  }

  // ---------- 和本机 GUI 通信 ----------

  var net = { ok: false, latency: 0, error: '', at: 0 };

  function nowMs() {
    try { return (window.performance && performance.now) ? performance.now() : Date.now(); } catch (e) { return Date.now(); }
  }

  function rpc(path, opts) {
    opts = opts || {};
    var headers = { 'Content-Type': 'application/json' };
    if (token()) headers['X-Doubao-Bridge'] = token();
    // 0.1.40：服务端只放行「页面脚本 + 活着的实例」的发送请求，
    // 每次都带上身份，别让它靠猜。
    headers['X-Doubao-Bridge-Source'] = SEND_SOURCE;
    headers['X-Doubao-Bridge-Inst'] = INSTANCE_ID;
    // 0.1.77：自报脚本版本。以前「界面还是旧的」只能靠人肉看浮条，
    // 服务端根本不知道页面里跑的是哪一版；现在每次请求都带上，
    // doubao-gui state / diag 能直接把「页面脚本 vX · N 秒前轮询」打出来。
    headers['X-Doubao-Bridge-Ver'] = SCRIPT_VERSION;
    var t0 = nowMs();
    return fetch(BASE + path, {
      method: opts.method || 'GET',
      headers: headers,
      body: opts.body ? JSON.stringify(opts.body) : undefined,
      mode: 'cors',
      cache: 'no-store',
      credentials: 'omit'
    }).then(function (res) {
      if (!res.ok) {
        return res.text().then(function (raw) {
          var info = null;
          try { info = JSON.parse(raw); } catch (e) {}
          var isToken = (res.status === 401 || res.status === 403) && !(info && info.rejected);
          net.ok = false;
          net.error = (info && info.rejected)
            ? String(info.error || '服务端拒发')
            : (isToken ? 'token 不对' : 'HTTP ' + res.status);
          var err = new Error(net.error);
          err.status = res.status;
          err.payload = info || {};
          throw err;
        });
      }
      net.ok = true;
      net.error = '';
      net.latency = Math.round(nowMs() - t0);
      net.at = Date.now();
      return res.json();
    }, function (e) {
      net.ok = false;
      net.error = '连不上 ' + BASE.replace('http://', '');
      throw e;
    });
  }

  // ---------- 采样：请求体、响应片段、SSE 帧 ----------

  var buffer = [];
  var captured = 0;

  function capture(kind, data) {
    if (mode() !== 'probe') return;
    // 放过自己调本机服务的请求，否则 /api/web/capture 会把上一轮的 body 塞进下一轮，无限自吞
    if (data && data.url && String(data.url).indexOf('127.0.0.1') >= 0) return;
    if (data && data.url && String(data.url).indexOf('/api/web/') >= 0 && String(data.url).indexOf('http') !== 0) return;
    captured += 1;
    buffer.push(Object.assign({ kind: kind, at: new Date().toISOString() }, data));
    if (buffer.length >= 20) flush();
  }

  function flush() {
    if (!buffer.length) return;
    var items = buffer.splice(0, buffer.length);
    rpc('/api/web/capture', { method: 'POST', body: { kind: 'batch', items: items } }).catch(function () {});
  }
  setInterval(flush, 6000);

  function bodyText(body) {
    if (typeof body === 'string') return body.slice(0, 3000);
    if (typeof FormData !== 'undefined' && body instanceof FormData) {
      var pairs = [];
      try {
        body.forEach(function (v, k) { pairs.push(k + '=' + (typeof v === 'string' ? v : '[file]')); });
      } catch (e) {}
      return pairs.join('&').slice(0, 3000);
    }
    return null;
  }

  // ---------- 接管官方发送 ----------

  var takeoverPending = false;

  // 0.1.90：接管请求打出去之后，如果服务端一直不回（进程卡死 / 连接半开），
  // 以前这个标志就永远挂着，界面看着像「接管中」其实谁也没接管。
  // 现在带看门狗：20 秒没结果就放开输入，并明确告诉人可以重发。
  function setTakeover(value) {
    takeoverPending = !!value;
    if (S.takeoverTimer) {
      clearTimeout(S.takeoverTimer);
      S.takeoverTimer = 0;
    }
    if (!takeoverPending) return;
    S.takeoverTimer = setTimeout(function () {
      if (!takeoverPending) return;
      takeoverPending = false;
      S.takeoverTimer = 0;
      toast('接管请求 20 秒没回音，已放开输入（这条可以点「重发」）', 'warn');
      paint();
    }, 20000);
  }

  function parseSendBody(body) {
    var out = { text: '', cid: '', needCreate: false, agentMode: 2, modelKey: '', effort: '' };
    try {
      var obj = JSON.parse(body);
      var msgs = obj.messages || [];
      var last = msgs[msgs.length - 1] || {};
      (last.content_block || []).forEach(function (b) {
        var t = b && b.content && b.content.text_block && b.content.text_block.text;
        if (t) out.text += (out.text ? '\n' : '') + t;
      });
      var meta = obj.client_meta || {};
      var opt = (obj.option || {});
      out.cid = meta.conversation_id || meta.conversationId
        || obj.conversation_id || obj.conversationId
        || opt.conversation_id || opt.conversationId
        || (obj.extra || {}).conversation_id || '';
      if (!out.cid) {
        var m = String(body).match(/"(?:conversation_?[iI]d|chat_?id|session_?id)"\s*:\s*"(\d{6,})"/);
        if (m) out.cid = m[1];
      }
      out.needCreate = !!opt.need_create_conversation;
      if (typeof opt.agent_mode === 'number') out.agentMode = opt.agent_mode;
      var mc = opt.model_config || {};
      if (mc.model_item_key) out.modelKey = String(mc.model_item_key);
      if (mc.reasoning_effort != null) out.effort = String(mc.reasoning_effort);
    } catch (e) {}
    return out;
  }

  // 0.1.25：页面地址就是最可信的会话来源。以前只从请求体里抠 client_meta.conversation_id，
  // 抠不到就当成「新会话」→ 消息落到另一个会话里。
  // 0.1.34：地址形态不止一种，路径、hash、query 都试；还认不出就由页面
  // 自己的请求里学一个（learnCid），否则界面只能一直「未识别」。
  function cidFromUrl() {
    var src = String(location.pathname || '') + String(location.hash || '') + String(location.search || '');
    var m = src.match(/chat[\/#?]+(\d{6,})/);
    if (m) return m[1];
    var q = String(location.search || '').match(/[?&](?:conversation_?id|cid|chat_?id|session_?id)=(\d{6,})/i);
    return q ? q[1] : '';
  }

  var learnedCid = '';
  function learnCid(cid) {
    var v = String(cid || '');
    if (!v || v === learnedCid) return;
    learnedCid = v;
    paint();
  }

  // 0.1.28：地址栏认得出就用地址栏；认不出才用「手动选过的那个」，绝不默认新会话
  function lockedCid() {
    return String(get(K.cid, '') || '');
  }
  function currentCid() {
    return cidFromUrl() || learnedCid || lockedCid();
  }
  function lockCid(cid) {
    set(K.cid, cid || '');
  }
  function cidTitle(cid) {
    if (!cid) return '';
    var hit = (S.sessions || []).filter(function (s) { return String(s.id) === String(cid); })[0];
    return hit ? String(hit.title || hit.id) : '';
  }

  // 0.1.39：以前下拉直接拿 CLI 存的名字，而 CLI 给新会话的默认标题就是「新会话」，
  // 于是明明认出了页面会话，界面上还是一行「新会话」，看着像没识别。
  // 现在：CLI 标题是占位词就换页面标题，并且永远带会话号尾 6 位，能一眼核对。
  var GENERIC_TITLES = ['新会话', '新对话', '豆包', 'doubao', 'Doubao', '未命名', 'untitled'];

  function isGenericTitle(s) {
    var v = String(s || '').replace(/\s+/g, '');
    if (!v) return true;
    return GENERIC_TITLES.some(function (g) { return v === g; });
  }

  function pageTitle() {
    var raw = String(document.title || '');
    // 官方标题形如「xxx - 豆包」「xxx | 豆包」
    var cut = raw.split(/\s[-|·]\s/)[0];
    var v = cut.replace(/\s+/g, ' ').trim();
    return isGenericTitle(v) ? '' : v.slice(0, 18);
  }

  function cidLabel(cid) {
    if (!cid) return '';
    var tail = String(cid).slice(-6);
    var name = cidTitle(cid);
    if (isGenericTitle(name)) name = pageTitle();
    if (!name) name = '会话';
    return name + ' · ' + tail;
  }

  function cidSource() {
    if (cidFromUrl()) return 'url';
    if (learnedCid) return 'learned';
    if (lockedCid()) return 'locked';
    return 'none';
  }

  // 0.1.35：以前这里返回一个「立刻关闭的空流」。官方页面的发送逻辑看到流一开就断，
  // 会当成这一轮没发出去，自己再发一遍——每重发一次我们就接一次，就变成
  // 「同一段内容在会话里反复出现」。现在保持连接、持续发心跳注释，
  // 让页面认为这一轮还在进行中，最长挂 10 分钟。
  function emptyStream() {
    var stream = null;
    try {
      stream = new ReadableStream({
        start: function (c) {
          var enc = new TextEncoder();
          var live = setInterval(function () { c.enqueue(enc.encode(': bridge-alive\n\n')); }, 8000);
          var started = Date.now();
          var sawLive = false;
          var closed = false;
          // 0.1.51：按实际 timeout 再留 60 秒余量，最长 1 小时。
          var cap = Math.min(3600000, Math.max(600000, (Number((S.config || {}).timeout) || 600) * 1000 + 60000));
          // 0.1.90：以前只有这根 cap 定时器，默认 11 分钟才关流。期间官方前端一直
          // 以为这轮还在生成：输入框不解锁、最后那条回复不落地，人只能刷新页面。
          // 现在盯本地状态：先见到 running/approval，再落到 settled 就立刻关。
          function finish(why) {
            if (closed) return;
            closed = true;
            clearInterval(watch);
            clearInterval(live);
            try { c.close(); } catch (e) {}
            try { console.info('[doubao-bridge] stream closed: ' + why); } catch (e) {}
          }
          var watch = setInterval(function () {
            var d = S.data || {};
            var liveState = d.status === 'running' || d.status === 'approval' || d.status === 'stalled';
            if (liveState) { sawLive = true; return; }
            var settled = d.status === 'idle' || d.status === 'done' || d.status === 'error';
            if (sawLive && settled) { finish('settled'); return; }
            if (!sawLive && settled && Date.now() - started > 6000) { finish('never-started'); return; }
            if (Date.now() - started > cap) finish('cap');
          }, 1000);
          setTimeout(function () { finish('cap'); }, cap);
          c.enqueue(enc.encode(': bridge\n\n'));
        }
      });
    } catch (e) {}
    return new Response(stream, { status: 200, headers: { 'content-type': 'text/event-stream' } });
  }

  // 0.1.33：整页跳转 = 文档重载 = 书签注入的脚本当场消失，用户看到的就是
  // 「发成功了，但浮条没了」。改成记下目标会话、在浮条里给一个显式按钮，
  // 只有用户自己点了才跳。
  var pendingCid = '';

  function offerJump(cid) {
    var want = String(cid || '');
    if (!want || want === cidFromUrl()) { pendingCid = ''; return; }
    pendingCid = want;
    paint();
  }

  function jump(cid) {
    try {
      if (cid) location.href = '/chat/' + cid;
    } catch (e) {}
  }

  // 0.1.26：上一轮卡住（审批没人点 / 进程僵住）时，带着 force 再试一次。
  // 以前这里只弹一句「上一轮还没结束」，用户除了重启服务没别的办法。
  function postSend(payload, retried) {
    if (payload && typeof payload === 'object') {
      payload.inst = INSTANCE_ID;
      payload.source = SEND_SOURCE;
    }
    return rpc('/api/web/send', { method: 'POST', body: payload }).then(function (r) {
      // 0.1.31：服务端判定「这份实例是重复提交」，就当已发送处理，
      // 不要再弹红条+重发（重发只会再被丢一次）。
      if (r && r.duplicate) {
        toast('这条已经发出去了（另一份脚本的重复提交已忽略）');
        return { ok: true, duplicate: true, conversationId: r.conversationId || '' };
      }
      if (r && r.ok === false && (r.busy || /上一轮/.test(String(r.error || '')))) {
        // 0.1.43：不再自动强制接管。要不要顶掉上一轮，得用户自己点。
        S.forceText = String((payload && payload.text) || '');
        S.forceCid = String((payload && payload.conversationId) || '');
      }
      return r;
    }).catch(function (e) {
      var info = (e && e.payload) || {};
      if (info.rejected) {
        var msg = String(info.error || '服务端拒发');
        if (info.hint) msg += '：' + info.hint;
        var denied = new Error(msg);
        denied.rejected = info.rejected;
        throw denied;
      }
      throw e;
    });
  }

  // 0.1.29：接管失败绝不回退官方。回退等于同一条消息在云端又跑一遍，
  // 会话、计费、历史全是双重，风险比「这条没发出去」高得多。
  // 0.1.48：只认 CLI 的模型名。网页给的内部 key（person-…）和不在清单里的名字
  // 一律不传给本机，否则 CLI 直接 unknown model，整条消息作废。
  function modelKnown(name) {
    var v = String(name || '');
    if (!v) return false;
    return S.models.some(function (m) { return String(m.name) === v; });
  }

  // 0.1.49：模型下拉自己做，不用 <select>。
  // 原生 select 只能把名字截断到固定宽度，且没法在收起状态滚动；
  // 这里收起时超宽就走马灯，展开后整行换行显示全名。
  function modelLabel(name) {
    var v = String(name || '');
    return v ? v : '默认（CLI 自带）';
  }

  function paintModelPicker(current) {
    if (!dock) return;
    var btn = dock.querySelector('.dbg-model-btn');
    var list = dock.querySelector('.dbg-model-list');
    if (!btn || !list) return;
    var label = modelLabel(current);
    var txt = btn.querySelector('.dbg-model-text');
    if (txt && txt.textContent !== label) txt.textContent = label;
    btn.title = label + (S.modelsError ? '\n' + S.modelsError : '\n点一下换模型');
    // 每次 paint 重算宽度：溢出了才滚动，没溢出就老老实实待着
    btn.classList.remove('marquee');
    btn.style.removeProperty('--roll');
    var box = btn.clientWidth;
    var need = txt ? txt.scrollWidth : 0;
    if (box > 0 && need > box + 2) {
      btn.style.setProperty('--roll', (-(need - box + 8)) + 'px');
      btn.classList.add('marquee');
    }

    var sig = S.models.map(function (m) { return m.name; }).join('\u0001')
      + '|' + current + '|' + (S.modelsError || '') + '|' + (S.modelsLoading ? '1' : '0');
    if (list.__sig !== sig) {
      list.__sig = sig;
      list.innerHTML = '';
      var make = function (tag, text, cls, title, act) {
        var node = document.createElement(tag);
        node.className = 'dbg-opt' + (cls ? ' ' + cls : '');
        node.textContent = text;
        if (title) node.title = title;
        if (act) node.setAttribute('data-act', act);
        list.appendChild(node);
        return node;
      };
      var dflt = make('button', label === modelLabel('') ? '默认（CLI 自带）✓' : '默认（CLI 自带）', current ? '' : 'cur', '不传 --model，用 CLI 自己的默认模型', 'model-opt');
      dflt.setAttribute('data-model', '');
      if (S.models.length) {
        S.models.forEach(function (m) {
          var row = make('button', String(m.name), m.name === current ? 'cur' : '', '', 'model-opt');
          row.setAttribute('data-model', m.name);   // 全名，不截断
        });
      } else {
        make('div', '（清单没拿到：' + (S.modelsError || 'CLI 没答上来') + '）', 'bad', '仍然可以直接用「默认」发送');
      }
      if (current && !modelKnown(current)) {
        make('div', '⚠ ' + current + ' · CLI 不认，选「默认」清掉', 'bad', '豆包网页的内部标识（person-…），不是 CLI 模型名');
      }
      var reload = make('div', S.modelsLoading ? '↻ 正在重新加载…' : '↻ 重新加载清单', 'meta', '重新问一次本机 CLI', 'model-reload');
      reload.setAttribute('data-act', 'model-reload');
    }
    list.style.display = S.modelMenuOpen ? 'block' : 'none';
  }

  function failSend(reason, text) {
    S.lastError = String(reason || '发送失败');
    S.lastText = String(text || '');
    S.lastFallback = Date.now();
    toast('这条没有发出去：' + S.lastError + '（点下方「重发」重试）', 'warn');
    paint();
  }

  function takeover(rawFetch, ctx, args, body) {
    var p = parseSendBody(body);
    if (!p.text) return null;
    // 0.1.43：页面自己重试、别的客户端触发的请求没有真实手势，直接放行走官方，
    // 我们既不接管、也不替它提交。
    if (!gestureFresh(4000)) return null;
    // 0.1.27：地址栏优先。页面地址是唯一不可能骗人的会话来源，
    // 请求体里的 client_meta 可能缺字段、也可能是上一页的残留。
    var urlCid = cidFromUrl();
    var cid = urlCid || p.cid || lockedCid();
    if (urlCid && p.cid && String(p.cid) !== String(urlCid)) {
      toast('页面在 ' + urlCid.slice(-6) + '、请求体写的是 ' + String(p.cid).slice(-6) + '，按地址走', 'warn');
    }
    var payload = { text: p.text, mode: p.agentMode === 2 ? 'chat' : 'work', supersede: true };
    if (cid) { payload.conversationId = cid; payload.expectCid = cid; }
    else if (S.fresh) payload.fresh = true;      // 只有明确点了「新会话」才新建
    else {
      // 0.1.29：认不出会话就不发，也不往官方丢
      failSend('没认出当前会话，先在「会话」里选一个并锁定', p.text);
      openCidPicker();
      return emptyStream();
    }
    // 0.1.48：网页模型菜单给的是内部 key（person-…），以前原样透传 →
    // CLI unknown model → 这条彻底作废。只放行 CLI 名单里的显示名。
    if (p.modelKey && !/^\d+$/.test(p.modelKey)) {
      if (modelKnown(p.modelKey)) payload.model = p.modelKey;
      else toast('网页选的模型「' + String(p.modelKey).slice(0, 24) + '」本机 CLI 不认，已按浮条上的模型发', 'warn');
    }

    setTakeover(true);
    toast('接管中：' + p.text.slice(0, 30));
    paint();

    return withIntent(function (intent) {
      payload.intent = intent;
      return postSend(payload);
    }).then(function (r) {
      setTakeover(false);
      if (!r || !r.ok) {
        failSend((r && (r.error || r.hint)) || '本机没受理', p.text);
        return emptyStream();
      }
      if (cid && r.conversationId && String(r.conversationId) !== String(cid)) {
        // 0.1.27：本地跑到了别的会话，别跳转，也别装作成功
        toast('本机跑到了别的会话（' + String(r.conversationId).slice(-6) + ' ≠ ' + String(cid).slice(-6) + '），这条没算数', 'warn');
        paint();
        pollSoon();
        return emptyStream();
      }
      S.lastError = '';
      S.lastText = '';
      // 0.1.73：这一条已经交给本地了，「上次失败」的染色就该撤掉。
      // 之前它挂满 5 分钟，看着像当前这一轮也失败了。
      S.lastFallback = 0;
      toast('已交给本地 CLI：run ' + (r.runId || '-'));
      paint();
      offerJump(r.conversationId || cid);
      return emptyStream();
    }).catch(function (e) {
      setTakeover(false);
      if (e && e.rejected) {
        // 0.1.40：被服务端按「来源不明」拒发，原样说清楚，不重试、不换路
        failSend(String(e.message || '服务端拒发'), p.text);
        return emptyStream();
      }
      failSend('连不上本机服务（' + String(e).slice(0, 60) + '）', p.text);
      return emptyStream();
    });
  }

  var rawFetch = window.fetch;
  if (typeof rawFetch === 'function') {
    window.fetch = function (input, init) {
      var url = typeof input === 'string' ? input : (input && input.url) || '';
      var method = String((init && init.method) || (input && input.method) || 'GET').toUpperCase();
      var body = init ? bodyText(init.body) : null;
      var rawBody = init && typeof init.body === 'string' ? init.body : null;
      var hit = method !== 'GET' && matchSend(url);
      var watch = hit || /\/api\//.test(url);

      // 0.1.51：只有「停的是当前这个会话」才顺手停本地。以前只要 URL 里带
      // stop/cancel/abort 就停，页面自己取消别的任务时会把本机 agent 这一轮砍断。
      if (method !== 'GET' && mode() === 'bridge' && isStop(url) && stopTargetsCurrent(rawBody, url)) localStop();

      if (hit && rawBody && !cidFromUrl()) {
        var seen = parseSendBody(rawBody);
        if (seen.cid) learnCid(seen.cid);
      }

      if (hit && rawBody && mode() === 'bridge' && net.ok && gestureFresh(4000)) {
        var taken = takeover(rawFetch, this, arguments, rawBody);
        if (taken) return taken;
      }

      if (watch) capture('fetch', { url: url, method: method, send: hit, body: body });

      var promise = rawFetch.apply(this, arguments);

      if (watch && method !== 'GET' && promise && promise.then) {
        promise.then(function (res) {
          try {
            var copy = res.clone();
            var type = res.headers.get('content-type') || '';
            if (type.indexOf('event-stream') >= 0 || type.indexOf('text/plain') >= 0) {
              var reader = copy.body && copy.body.getReader ? copy.body.getReader() : null;
              if (reader) {
                var chunks = [];
                var total = 0;
                var pump = function () {
                  reader.read().then(function (step) {
                    if (step.done || total > 40000) {
                      capture('sse', { url: url, status: res.status, frames: chunks.join('').slice(0, 20000) });
                      return;
                    }
                    total += (step.value && step.value.length) || 0;
                    if (step.value) chunks.push(new TextDecoder('utf-8').decode(step.value));
                    pump();
                  }).catch(function () {});
                };
                pump();
              }
            } else {
              copy.text().then(function (t) {
                capture('resp', { url: url, status: res.status, text: t.slice(0, 6000) });
              }).catch(function () {});
            }
          } catch (e) {}
        }).catch(function () {});
      }
      return promise;
    };
  }

  var XO = XMLHttpRequest.prototype.open;
  var XS = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open = function (method, url) {
    this.__dbg = { method: String(method || 'GET').toUpperCase(), url: String(url || '') };
    return XO.apply(this, arguments);
  };
  XMLHttpRequest.prototype.send = function (body) {
    var info = this.__dbg;
    if (info && /\/api\//.test(info.url)) {
      var hit = info.method !== 'GET' && matchSend(info.url);
      if (info.method !== 'GET' && mode() === 'bridge' && isStop(info.url)) localStop();
      capture('xhr', { url: info.url, method: info.method, send: hit, body: bodyText(body) });
      var self = this;
      this.addEventListener('load', function () {
        try {
          capture('xhr-resp', { url: info.url, status: self.status, text: String(self.responseText || '').slice(0, 6000) });
        } catch (e) {}
      });
    }
    return XS.apply(this, arguments);
  };

  var RawES = window.EventSource;
  if (typeof RawES === 'function') {
    window.EventSource = function (url, cfg) {
      var es = new RawES(url, cfg);
      try {
        var seen = 0;
        var frames = [];
        es.addEventListener('message', function (ev) {
          if (seen >= 40) return;
          seen += 1;
          frames.push(String(ev.data || '').slice(0, 800));
          if (seen === 40) capture('es', { url: String(url), frames: frames.join('\n') });
        });
      } catch (e) {}
      return es;
    };
    window.EventSource.prototype = RawES.prototype;
  }

  // ---------- 状态 ----------

  var S = {
    data: null,      // /api/web/state 的 data
    config: null,    // 本机 CLI 当前配置（从 state 里取）
    models: [],
    sessions: [],
    drawer: false,
    logsOpen: false,   // 0.1.73：实时输出面板展开状态
    modelMenuOpen: false,
    collapsed: false,
    fresh: get(K.fresh, '0') === '1',
    busy: false,
    lastError: '',
    pos: readPos(),
    errSeen: Number(get(K.errSeen, '0')) || 0,
    lastFallback: 0,     // 0.1.26：上一次「回退官方」的时间，用来把按钮染成告警色
    offline: true,       // 0.1.19：先按离线渲染，首次 ping 成功才接管官方输入框
    offlineSince: 0,
    needToken: !token(), // 0.1.22：脚本里没内联 token 时，开场就提示填
    tokenWrong: false,
    ackApproval: '',     // 0.1.53：用户点了「收起」的那条审批，同一条不再自动弹
    shownApproval: '',
    ackInput: '',        // 0.1.54：补充信息同样的规则
    shownInput: '',
    baseTitle: '',
    verWarned: false
  };

  var DOCK_ID = 'dbg-dock';
  var dock = null;
  var anchorBox = null;
  var hiddenBox = null;

  // 0.1.63：「更多」里每一项都能点 ? 看它是干什么的（手机上没有 hover）
  var FIELD_HELP = {
    workspace: '工作区：CLI 执行命令时的当前目录。agent 读写文件、跑命令的相对路径都以它为根。留空 = 用服务启动时的目录。',
    timeout: '超时(秒)：每一轮 sessions send --wait 最多等多久。超时会标成“断线/卡住”，可以点“续等”接着盯，不会自动重发消息。',
    relay_limit: '回灌轮次：一条用户消息最多让本机执行几轮（本机执行 → 结果回灌 → 云端继续）。默认 12，真实项目可调到 30–50。到上限会明确提示；剩两轮也会提前提醒。',
    exec_relay: '执行模式：本机 runtime = 工具在手机本地逐步跑，实测每步约 57 秒，且单个请求 60 秒无响应就会被 CLI 中止（报 aborted due to timeout）。云端思考 + 本机执行 = 模型在云端推理，只把命令回灌给本机跑，每步约 12 秒，长任务明显更快。',
    project: '项目：传给 CLI 的 --project，让 agent 在指定项目的上下文/规则里工作。留空 = 不指定。',
    mcp: 'MCP：逗号分隔的 MCP 服务名，开启后 agent 可以调用这些外部工具（本机命令、数据库等）。留空 = 不接 MCP。',
    attach: '附件：本机绝对路径，逗号分隔。发送时作为附件交给 CLI。目前只认路径，不支持在页面里上传文件。',
    reply_schema: 'JSON：填 JSON Schema 时，要求 CLI 以结构化 JSON 回复（--expect-json）。留空 = 普通文本回复。',
    skills: '技能：是否允许 agent 使用技能（CLI --skills）。关闭后只能用内置工具。',
    enterprise: '企业知识：是否开启企业知识检索（CLI --enterprise）。需要账号有权限。',
    answer_via_send: '补充信息：本机 CLI 没有 sessions answer 子命令时怎么办。保守（默认）= 保留问题、去豆包 App 回答；用新消息续答 = 把你的回答当成一条新消息发给 agent（新开一轮，不再原地续等）。',
    profile: 'profile：CLI 的多账号/多环境配置名（--profile），换账号登录时用。留空 = 默认。'
  };

  function toggleHelp(key, button) {
    if (!dock) return;
    var box = dock.querySelector('.dbg-helpbox');
    if (!box) return;
    var text = FIELD_HELP[key] || '';
    var on = button.classList.contains('on');
    Array.prototype.forEach.call(dock.querySelectorAll('.dbg-help'), function (node) {
      node.classList.remove('on');
    });
    if (on || !text) { box.style.display = 'none'; box.textContent = ''; return; }
    button.classList.add('on');
    box.textContent = text;
    box.style.display = 'block';
  }

  function toast(text, kind) {
    if (!dock) return;
    var el = dock.querySelector('.dbg-toast');
    if (!el) return;
    el.textContent = text;
    el.className = 'dbg-toast' + (kind ? ' ' + kind : '');
    el.style.opacity = '1';
    clearTimeout(toast._t);
    toast._t = setTimeout(function () { el.style.opacity = '0'; }, kind === 'warn' ? 12000 : 6000);
  }

  // ---------- 主题 ----------

  function isDark() {
    try {
      if (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches) return true;
    } catch (e) {}
    try {
      var bg = getComputedStyle(document.body).backgroundColor || '';
      var m = bg.match(/(\d+)[,\s]+(\d+)[,\s]+(\d+)/);
      if (m) {
        var lum = (0.299 * +m[1] + 0.587 * +m[2] + 0.114 * +m[3]) / 255;
        return lum < 0.5;
      }
    } catch (e) {}
    return true;
  }

  var STYLE = [
    '#dbg-dock{position:fixed;z-index:2147483000;box-sizing:border-box;',
    'font:14px/1.5 -apple-system,system-ui,"PingFang SC","Microsoft YaHei",sans-serif;',
    'border-radius:18px;border:1px solid rgba(128,128,128,.28);padding:8px 10px 10px;',
    'box-shadow:0 8px 28px rgba(0,0,0,.18);backdrop-filter:blur(8px);transition:opacity .15s}',
    '#dbg-dock.dark{background:rgba(28,29,34,.97);color:#e8eaf0}',
    '#dbg-dock.light{background:rgba(255,255,255,.98);color:#1c1e23}',
    '#dbg-dock.collapsed{padding:6px 10px}',
    '#dbg-dock .dbg-head{display:flex;align-items:center;gap:6px;font-size:11.5px;opacity:.85;margin-bottom:6px;cursor:move;user-select:none;touch-action:none}',
    '#dbg-dock.dragging{transition:none;opacity:.96}',
    '#dbg-dock .dbg-err{color:#ffb4b4;word-break:break-word}',
    '#dbg-dock .dbg-dot{width:7px;height:7px;border-radius:50%;flex:0 0 auto;background:#6e7681}',
    '#dbg-dock .dbg-dot.on{background:#2ea043;box-shadow:0 0 6px rgba(46,160,67,.7)}',
    '#dbg-dock .dbg-meta{opacity:.66;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;flex:1}',
    '#dbg-dock .dbg-mini{border:0;background:transparent;color:inherit;opacity:.6;font-size:11.5px;cursor:pointer;padding:2px 4px;border-radius:6px}',
    '#dbg-dock .dbg-mini:hover{opacity:1;background:rgba(128,128,128,.16)}',
    '#dbg-dock .dbg-body{display:flex;align-items:flex-end;gap:8px}',
    '#dbg-dock textarea{flex:1;min-height:44px;max-height:150px;resize:none;border:0;outline:0;background:transparent;color:inherit;',
    'font:14px/1.55 inherit;padding:10px 2px;box-sizing:border-box}',
    '#dbg-dock textarea::placeholder{opacity:.4}',
    '#dbg-dock .dbg-send{width:34px;height:34px;border-radius:50%;border:0;cursor:pointer;flex:0 0 auto;',
    'background:#1f6feb;color:#fff;font-size:15px;display:flex;align-items:center;justify-content:center}',
    '#dbg-dock .dbg-send.stop{background:#d1242f}',
    '#dbg-dock .dbg-send[disabled]{opacity:.4;cursor:default}',
    '#dbg-dock .dbg-chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px;align-items:center}',
    '#dbg-dock .dbg-chip{display:inline-flex;align-items:center;gap:4px;max-width:46%;padding:3px 8px;border-radius:10px;',
    'background:rgba(128,128,128,.14);font-size:11.5px;white-space:nowrap;overflow:hidden}',
    '#dbg-dock .dbg-chip.fresh{background:rgba(31,111,235,.22);color:#79b8ff}',
    '#dbg-dock .dbg-chip.need{background:rgba(209,36,47,.24);color:#ffb4b4;box-shadow:0 0 0 1px rgba(209,36,47,.5)}',
    '#dbg-dock .dbg-chip button{border:0;background:transparent;color:inherit;font:inherit;cursor:pointer;padding:0;opacity:.9}',
    '#dbg-dock .dbg-chip select{border:0;background:transparent;color:inherit;font:inherit;max-width:110px;outline:0;cursor:pointer}',
    // 0.1.49：模型名不再按 12 字截断。收起时放不下就走马灯，展开后整行换行显示全名。
    '#dbg-dock .dbg-model{position:relative;overflow:visible;max-width:none}',
    '#dbg-dock .dbg-model-btn{position:relative;max-width:186px;overflow:hidden;display:inline-block;padding-right:10px;text-align:left}',
    '#dbg-dock .dbg-model-text{display:inline-block;white-space:nowrap;will-change:transform}',
    '#dbg-dock .dbg-model-btn.marquee .dbg-model-text{animation:dbg-roll 6s ease-in-out infinite alternate}',
    '#dbg-dock .dbg-model-btn::after{content:"\\25BE";position:absolute;right:0;top:0;opacity:.45;font-size:10px}',
    '#dbg-dock .dbg-model-list{position:absolute;z-index:20;top:100%;left:0;margin-top:6px;min-width:220px;max-width:320px;max-height:280px;',
    'overflow:auto;padding:4px;border-radius:10px;background:#1c1f24;border:1px solid rgba(128,128,128,.35);box-shadow:0 10px 28px rgba(0,0,0,.5)}',
    '#dbg-dock .dbg-opt{display:block;width:100%;text-align:left;padding:5px 8px;border:0;border-radius:8px;background:transparent;',
    'color:inherit;font:12px/1.45 inherit;white-space:normal;word-break:break-all;cursor:pointer}',
    '#dbg-dock .dbg-opt:hover{background:rgba(31,111,235,.25)}',
    '#dbg-dock .dbg-opt.cur{color:#79b8ff}',
    '#dbg-dock .dbg-opt.bad{color:#ffb4b4;opacity:.7;cursor:default}',
    '#dbg-dock .dbg-opt.meta{opacity:.55;font-size:11px;cursor:default}',
    '@keyframes dbg-roll{from{transform:translateX(0)}to{transform:translateX(var(--roll,0px))}}',
    '#dbg-dock .dbg-chip .lab{opacity:.55}',
    '#dbg-dock .dbg-drawer{margin-top:8px;padding-top:8px;border-top:1px solid rgba(128,128,128,.22);display:none}',
    '#dbg-dock .dbg-drawer.open{display:block}',
    '#dbg-dock .dbg-row{display:flex;align-items:center;gap:8px;margin-bottom:6px;font-size:12px}',
    '#dbg-dock .dbg-row>span{opacity:.6;flex:0 0 68px}',
    '#dbg-dock .dbg-row input[type=text],#dbg-dock .dbg-row input[type=number]{flex:1;min-width:0;border:1px solid rgba(128,128,128,.3);',
    'border-radius:8px;background:transparent;color:inherit;font:12px/1.4 inherit;padding:5px 8px;outline:0}',
    '#dbg-dock .dbg-row select{flex:1;min-width:0;border:1px solid rgba(128,128,128,.3);border-radius:8px;background:transparent;',
    'color:inherit;font:12px/1.4 inherit;padding:5px 6px;outline:0}',
    '#dbg-dock .dbg-logs{margin-top:6px;max-height:84px;overflow:auto;font:11px/1.5 ui-monospace,Consolas,monospace;opacity:.6;white-space:pre-wrap;cursor:pointer}',
    '#dbg-dock .dbg-logs.open{max-height:38vh;opacity:.9}',
    '#dbg-dock .dbg-approve{margin-top:8px;padding:8px;border-radius:10px;background:rgba(191,135,0,.16);font-size:12px}',
    '#dbg-dock .dbg-approve .dbg-ask{opacity:.85;margin-bottom:6px;word-break:break-all}',
    '#dbg-dock .dbg-approve button{margin-right:6px;padding:4px 10px;border-radius:8px;border:0;font-size:12px;cursor:pointer;color:#fff}',
    '#dbg-dock .dbg-warn{margin-top:8px;padding:7px 9px;border-radius:10px;background:rgba(209,36,47,.16);color:#ff9b9b;font-size:12px}',
    '#dbg-dock .dbg-toast{margin-top:6px;font-size:11.5px;opacity:0;transition:opacity .2s;word-break:break-all;color:#9cc4ff}',
    '#dbg-dock .dbg-toast.warn{color:#ffb4b4}',
    '#dbg-dock .dbg-tip{font-size:11px;opacity:.45;margin-top:6px;line-height:1.45}',
    '#dbg-dock .dbg-help{display:inline-flex;align-items:center;justify-content:center;width:13px;height:13px;margin-left:5px;',
    'border-radius:50%;border:1px solid rgba(128,128,128,.55);font:9px/1 ui-monospace,Consolas,monospace;opacity:.55;cursor:pointer;',
    'vertical-align:middle;user-select:none}',
    '#dbg-dock .dbg-help.on{background:#1f6feb;border-color:#1f6feb;color:#fff;opacity:1}',
    '#dbg-dock .dbg-helpbox{display:none;margin:2px 0 8px;padding:7px 9px;border-radius:8px;background:rgba(31,111,235,.14);',
    'font-size:11.5px;line-height:1.55;color:inherit}'
  ].join('');

  function injectStyle() {
    if (document.getElementById('dbg-dock-style')) return;
    var st = document.createElement('style');
    st.id = 'dbg-dock-style';
    st.textContent = STYLE;
    (document.head || document.documentElement).appendChild(st);
  }

  // ---------- 找到官方输入框，贴合它的位置 ----------

  function findAnchor() {
    var list = [].slice.call(document.querySelectorAll('textarea, [contenteditable="true"]'));
    var best = null;
    var bestArea = 0;
    list.forEach(function (el) {
      if (el.closest && el.closest('#' + DOCK_ID)) return;
      var r = el.getBoundingClientRect();
      if (r.width < 180 || r.height < 18) return;
      if (r.top < window.innerHeight * 0.4) return;
      var area = r.width * r.height;
      if (area > bestArea) { bestArea = area; best = el; }
    });
    return best;
  }

  // 0.1.47：整条浮条可以拖到任意位置。抓手是标题栏，双击复位。
  // 拖过之后不再吸附官方输入框（不然会来回跳），只在小屏上做边界钳制。
  function wireDrag() {
    if (!dock) return;
    var head = dock.querySelector('.dbg-head');
    if (!head) return;
    var drag = null;
    head.addEventListener('pointerdown', function (ev) {
      if (ev.button != null && ev.button !== 0) return;
      var tag = (ev.target && ev.target.tagName || '').toLowerCase();
      if (tag === 'button' || tag === 'select' || tag === 'input') return;
      var r = dock.getBoundingClientRect();
      drag = { dx: ev.clientX - r.left, dy: ev.clientY - r.top };
      S.pos = { left: r.left, top: r.top };
      dock.classList.add('dragging');
      if (head.setPointerCapture) { try { head.setPointerCapture(ev.pointerId); } catch (e) {} }
      ev.preventDefault();
    });
    head.addEventListener('pointermove', function (ev) {
      if (!drag) return;
      S.pos = { left: ev.clientX - drag.dx, top: ev.clientY - drag.dy };
      applyPos();
    });
    var finish = function () {
      if (!drag) return;
      drag = null;
      dock.classList.remove('dragging');
      if (S.pos) set(K.pos, JSON.stringify({ left: Math.round(S.pos.left), top: Math.round(S.pos.top) }));
      dockGeometry();
    };
    head.addEventListener('pointerup', finish);
    head.addEventListener('pointercancel', finish);
    head.addEventListener('dblclick', function (ev) {
      var tag = (ev.target && ev.target.tagName || '').toLowerCase();
      if (tag === 'button' || tag === 'select') return;
      S.pos = null;
      try { localStorage.removeItem(K.pos); } catch (e) {}
      dock.style.top = 'auto';
      dockGeometry();
      toast('浮条位置已复位');
    });
  }

  function composerBox(el) {
    var node = el;
    var i = 0;
    while (node && node !== document.body && i < 6) {
      var r = node.getBoundingClientRect();
      if (r.width > 300 && r.height > 40 && r.height < 300) return node;
      node = node.parentElement;
      i += 1;
    }
    return el;
  }

  function applyPos() {
    if (!dock || !S.pos) return;
    var w = S.collapsed ? dock.offsetWidth : Math.min(560, window.innerWidth - 24);
    if (!S.collapsed) dock.style.width = w + 'px';
    var maxLeft = Math.max(0, window.innerWidth - (dock.offsetWidth || w) - 4);
    var maxTop = Math.max(0, window.innerHeight - (dock.offsetHeight || 60) - 4);
    var left = Math.min(Math.max(0, S.pos.left), maxLeft);
    var top = Math.min(Math.max(0, S.pos.top), maxTop);
    dock.style.left = Math.round(left) + 'px';
    dock.style.top = Math.round(top) + 'px';
    dock.style.bottom = 'auto';
  }

  function dockGeometry() {
    if (!dock) return;
    // 首帧布局前按钮宽度是 0，量不出要不要滚动，所以位置算完再补一次
    setTimeout(function () {
      try { paintModelPicker((S.config || {}).model || ''); } catch (e) {}
    }, 0);
    // 0.1.47：用户把浮条拖走过，就别再抢位置——并且把官方输入框还原出来，
    // 否则「框被拖走了，原来的输入框又是隐藏的」，人就没地方打字了。
    if (S.pos) {
      if (hiddenBox) { hiddenBox.style.visibility = ''; hiddenBox = null; }
      anchorBox = null;
      applyPos();
      return;
    }
    var anchor = findAnchor();
    var box = anchor ? composerBox(anchor) : null;
    if (box !== anchorBox) {
      if (hiddenBox && hiddenBox !== box) hiddenBox.style.visibility = '';
      anchorBox = box;
    }
    if (box && !S.collapsed && !S.offline && !S.needToken) {
      var r = box.getBoundingClientRect();
      dock.style.left = Math.round(r.left) + 'px';
      dock.style.width = Math.round(r.width) + 'px';
      dock.style.bottom = Math.max(6, Math.round(window.innerHeight - r.bottom)) + 'px';
      // 官方输入框让位：我们的框完全盖住它，避免两个输入框叠着
      if (box && box.style.visibility !== 'hidden') {
        box.style.visibility = 'hidden';
        hiddenBox = box;
      }
    } else if (S.offline || S.needToken) {
      // 离线态缩到左下角，不挡住官方输入框
      if (hiddenBox) { hiddenBox.style.visibility = ''; hiddenBox = null; }
      dock.style.left = '12px';
      dock.style.width = 'auto';
      dock.style.bottom = '12px';
    } else {
      if (hiddenBox) { hiddenBox.style.visibility = ''; hiddenBox = null; }
      var w = Math.min(760, window.innerWidth - 24);
      dock.style.left = Math.round((window.innerWidth - w) / 2) + 'px';
      dock.style.width = w + 'px';
      dock.style.bottom = '14px';
    }
  }

  // ---------- 构建 ----------

  function el(tag, attrs, text) {
    var node = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      if (k === 'class') node.className = attrs[k];
      else if (k === 'style') node.style.cssText = attrs[k];
      else node.setAttribute(k, attrs[k]);
    });
    if (text != null) node.textContent = text;
    return node;
  }

  function build() {
    if (dock || !document.body) return dock;
    // 0.1.30：重复注入（书签按了两次、油猴和书签同时装）时，先拆掉上一份的界面，
    // 免得新旧两个浮条叠在一起，看着像「新代码没生效」。
    var old = document.getElementById(DOCK_ID);
    if (old && old.parentNode) old.parentNode.removeChild(old);
    var oldStyle = document.getElementById('dbg-dock-style');
    if (oldStyle && oldStyle.parentNode) oldStyle.parentNode.removeChild(oldStyle);
    injectStyle();

    dock = el('div', { id: DOCK_ID, class: isDark() ? 'dark' : 'light' });
    dock.innerHTML = [
      '<div class="dbg-head">',
        '<span class="dbg-dot"></span>',
        '<span class="dbg-meta">连接中…</span>',
        '<span class="dbg-ver" style="font-size:10px;opacity:.4;flex:0 0 auto">js ' + SCRIPT_VERSION + '</span>',
        '<button class="dbg-mini" data-act="min">—</button>',
      '</div>',
      '<div class="dbg-body">',
        '<textarea class="dbg-input" rows="1" placeholder="发消息…（走本机 CLI）"></textarea>',
        '<button class="dbg-send" data-act="send" title="发送">➤</button>',
      '</div>',
      '<div class="dbg-chips">',
        '<span class="dbg-chip"><span class="lab">会话</span><select data-k="cid"></select>'
          + '<button data-act="rescan" title="重新读一次地址栏，看看为什么认不出会话">定位</button></span>',
        '<span class="dbg-chip"><span class="lab">模式</span><select data-k="mode">',
          '<option value="work">work</option><option value="chat">chat</option></select></span>',
        '<span class="dbg-chip dbg-model"><span class="lab">模型</span>',
          '<button type="button" class="dbg-model-btn" data-act="model-menu" title="选择模型"><span class="dbg-model-text">默认</span></button>',
          '<div class="dbg-model-list" style="display:none"></div></span>',
        '<span class="dbg-chip"><span class="lab">推理</span><select data-k="reasoning">',
          '<option value="">默认</option><option value="low">low</option><option value="medium">medium</option>',
          '<option value="high">high</option><option value="xhigh">xhigh</option><option value="max">max</option></select></span>',
        '<span class="dbg-chip"><span class="lab">审批</span><select data-k="permission">',
          '<option value="ask_risky">风险时问</option><option value="ask_always">每次都问</option>',
          '<option value="always_allow">全放行</option></select></span>',
        '<span class="dbg-chip"><button data-act="fresh">新建</button></span>',
        '<span class="dbg-chip" data-stop-chip style="display:none"><button data-act="stop">■ 停止</button></span>',
        // 0.1.48：续等以前只在「卡住」时才冒出来，用户根本没见过。
        // 只要有 runId 就常驻这一颗，说明白它是干嘛的。
        '<span class="dbg-chip" data-resume-chip style="display:none"><button data-act="resume" '
          + 'title="本机进程断了、但云端这一轮还在跑：用同一个 run 把它接回来（不会重发、不会跑两遍）">续等</button></span>',
        '<span class="dbg-chip"><button data-act="audit" title="发送审计 + 动作留痕">审计</button></span>',
        '<span class="dbg-chip"><button data-act="drawer">更多</button></span>',
        '<span class="dbg-chip"><button data-act="mode" title="点一下在「接管中」和「探针」之间切换">接管中</button></span>',
      '</div>',
      '<div class="dbg-auth" style="display:none;padding:8px 10px 10px">',
        '<div class="dbg-auth-text" style="font-size:12px;line-height:1.55;margin-bottom:8px"></div>',
        '<div style="display:flex;gap:6px">',
          '<input class="dbg-token" type="text" placeholder="粘贴 bridge token" style="flex:1;min-width:0;border:1px solid rgba(128,128,128,.45);border-radius:8px;background:transparent;color:inherit;padding:6px 8px;font-size:12px;outline:0">',
          '<button data-act="save-token" style="border:0;background:#1f6feb;color:#fff;border-radius:8px;padding:6px 10px;font-size:12px;cursor:pointer">保存并重试</button>',
        '</div>',
        '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:6px">',
          '<button data-act="copy-start" style="border:1px solid rgba(128,128,128,.45);background:transparent;color:inherit;border-radius:8px;padding:4px 10px;font-size:12px;cursor:pointer">复制启动命令</button>',
          '<button data-act="retry" style="border:1px solid rgba(128,128,128,.45);background:transparent;color:inherit;border-radius:8px;padding:4px 10px;font-size:12px;cursor:pointer">重试</button>',
        '</div>',
      '</div>',
      '<div class="dbg-offline" style="display:none;padding:8px 10px 10px">',
        '<div class="dbg-off-text" style="font-size:12px;line-height:1.5;margin-bottom:8px">本地桥接未启动</div>',
        '<div style="display:flex;gap:6px;flex-wrap:wrap">',
          '<button data-act="copy-start" style="border:1px solid rgba(128,128,128,.45);background:transparent;color:inherit;border-radius:8px;padding:4px 10px;font-size:12px;cursor:pointer">复制启动命令</button>',
          '<button data-act="fill-token" style="border:1px solid rgba(128,128,128,.45);background:transparent;color:inherit;border-radius:8px;padding:4px 10px;font-size:12px;cursor:pointer">填 token</button>',
          '<button data-act="retry" style="border:0;background:#1f6feb;color:#fff;border-radius:8px;padding:4px 10px;font-size:12px;cursor:pointer">重试</button>',
        '</div>',
      '</div>',
      '<div class="dbg-drawer">',
        '<div class="dbg-row"><span>工作区<b class="dbg-help" data-help="workspace" title="工作区：CLI 执行命令的当前目录">?</b></span><input type="text" data-k="workspace" placeholder="留空 = 启动目录"></div>',
        '<div class="dbg-row"><span>超时(秒)<b class="dbg-help" data-help="timeout" title="超时：每一轮最多等多久">?</b></span><input type="number" data-k="timeout" min="30" max="3600" step="30"></div>',
        '<div class="dbg-row"><span>执行模式<b class="dbg-help" data-help="exec_relay" title="执行模式：本机 runtime 每步约 57 秒且容易 60 秒超时；云端执行由模型思考、命令回灌给本机跑，快很多。">?</b></span><select data-k="exec_relay"><option value="0">本机 runtime（慢 · 易超时）</option><option value="1">云端思考 + 本机执行（快）</option></select></div>',
        // 0.1.93：回灌轮次上限。真实项目一轮改十几处很正常，12 会在半路停住；
        // 这里直接改，不用 SSH 回去动 config.json。
        '<div class="dbg-row"><span>回灌轮次<b class="dbg-help" data-help="relay_limit" title="回灌轮次：一条消息最多让本机执行几轮（1–200）。到上限会明确提示，不会静默停。">?</b></span><input type="number" data-k="relay_limit" min="1" max="200" step="1"></div>',
        '<div class="dbg-row"><span>项目<b class="dbg-help" data-help="project" title="项目：传给 CLI --project">?</b></span><input type="text" data-k="project" placeholder="CLI --project"></div>',
        '<div class="dbg-row"><span>MCP<b class="dbg-help" data-help="mcp" title="MCP：可调用的外部工具服务">?</b></span><input type="text" data-k="mcp" placeholder="逗号分隔，可空"></div>',
        '<div class="dbg-row"><span>附件<b class="dbg-help" data-help="attach" title="附件：本机绝对路径">?</b></span><input type="text" data-k="attach" placeholder="本机绝对路径，逗号分隔"></div>',
        '<div class="dbg-row"><span>JSON<b class="dbg-help" data-help="reply_schema" title="JSON：要求结构化回复时的 schema">?</b></span><input type="text" data-k="reply_schema" placeholder="留空 = 不要结构化回复"></div>',
        '<div class="dbg-row"><span>技能<b class="dbg-help" data-help="skills" title="技能：是否允许 agent 使用技能">?</b></span><select data-k="skills"><option value="1">启用</option><option value="0">关闭</option></select>',
          '<span>企业知识<b class="dbg-help" data-help="enterprise" title="企业知识：是否启用企业知识检索">?</b></span><select data-k="enterprise"><option value="0">关</option><option value="1">开</option></select></div>',
        '<div class="dbg-row"><span>补充<b class="dbg-help" data-help="answer_via_send" title="补充信息：CLI 缺 sessions answer 时怎么办">?</b></span><select data-k="answer_via_send"><option value="0">保守（回 App 回答）</option><option value="1">用新消息续答（新开一轮）</option></select></div>',
        '<div class="dbg-row"><span>profile<b class="dbg-help" data-help="profile" title="profile：多账号/多环境配置名">?</b></span><input type="text" data-k="profile" placeholder="CLI --profile"></div>',
        '<div class="dbg-helpbox"></div>',
        '<div class="dbg-logs"></div>',
        '<div class="dbg-tip">这里的选项直接写进本机 CLI 配置，等价于 GUI 设置页。</div>',
      '</div>',
      '<div class="dbg-pending" style="display:none">',
        '<div class="dbg-ask"></div>',
        '<button data-act="ask-open" style="background:#bf8700">补充信息</button>',
      '</div>',
      '<div class="dbg-approve" style="display:none">',
        '<div class="dbg-ask"></div>',
        '<button data-allow="once" style="background:#2ea043">允许</button>',
        '<button data-allow="turn" style="background:#1f6feb">本轮全允许</button>',
        '<button data-allow="no" style="background:#d1242f">拒绝</button>',
        '<button data-act="ap-open" style="background:transparent;border:1px solid rgba(191,135,0,.6);color:inherit">展开审批</button>',
      '</div>',
      '<div class="dbg-warn" style="display:none"></div>',
      '<div class="dbg-toast"></div>'
    ].join('');

    document.body.appendChild(dock);
    ensureApprovalModal();
    ensureInputModal();
    wireDrag();

    // 0.1.73：日志面板点一下展开/收起。展开时最多 40 行、带时分秒，
    // 一眼能看出「上一行是几秒前」还是「已经两分钟没动静」。
    var logsEl = dock.querySelector('.dbg-logs');
    if (logsEl) {
      logsEl.addEventListener('click', function (ev) {
        ev.stopPropagation();
        S.logsOpen = !S.logsOpen;
        logsEl.classList.toggle('open', S.logsOpen);
        paint();
      });
    }
    if (S.pos) { S.collapsed = false; dock.classList.remove('collapsed'); }

    var ta = dock.querySelector('.dbg-input');
    ta.addEventListener('input', function () {
      ta.style.height = 'auto';
      ta.style.height = Math.min(150, Math.max(44, ta.scrollHeight)) + 'px';
    });
    ta.addEventListener('keydown', function (ev) {
      ev.stopPropagation();
      if (ev.key === 'Enter' && !ev.shiftKey && !ev.isComposing && !ev.ctrlKey && !ev.altKey) {
        ev.preventDefault();
        sendText();
      }
    });

    dock.addEventListener('click', function (ev) {
      var target = ev.target;
      var helpKey = target.getAttribute && target.getAttribute('data-help');
      if (helpKey) {
        toggleHelp(helpKey, target);
        return;
      }
      var act = target.getAttribute && target.getAttribute('data-act');
      if (act === 'send') {
        if (dock.querySelector('.dbg-send').classList.contains('stop')) doStop();
        else sendText();
        return;
      }
      if (act === 'copy-start') {
        var win = /Windows/i.test(navigator.userAgent || '');
        var cmd = win ? 'python D:\\PYPJ\\doubao-cli-gui\\server.py --bridge-only --idle-exit 300'
                      : 'doubao-gui serve';
        try {
          navigator.clipboard.writeText(cmd);
          toast('已复制：' + cmd);
        } catch (e) {
          window.prompt('复制这条命令到本机终端', cmd);
        }
        return;
      }
      if (act === 'retry') { poll(); return; }
      if (act === 'open-cid') {
        var go = pendingCid;
        pendingCid = '';
        jump(go);
        return;
      }
      if (act === 'refill-last') {
        // 只把失败的那句放回输入框，绝不自动发——发送必须由人再点一次
        var back = dock.querySelector('.dbg-input');
        if (back && S.lastText) { back.value = S.lastText; back.focus(); }
        return;
      }
      if (act === 'dismiss-error') {
        var at = (S.data && S.data.lastError && Number(S.data.lastError.at)) || Math.floor(Date.now() / 1000);
        S.errSeen = at;
        set(K.errSeen, at);
        paint();
        return;
      }
      if (act === 'retry-send') {
        var box = dock.querySelector('.dbg-input');
        if (box && S.lastText) box.value = S.lastText;
        sendText();
        return;
      }
      if (act === 'save-token') {
        var box = dock.querySelector('.dbg-token');
        var val = box ? String(box.value || '').trim() : '';
        if (!val) { toast('先粘贴 token（doubao-gui bridge 会打印）', 'warn'); return; }
        set(K.token, val);
        S.needToken = false;
        S.tokenWrong = false;
        toast('token 已保存，正在重连');
        poll();
        return;
      }
      if (act === 'fill-token') {
        var input = dock.querySelector('.dbg-token');
        if (input) { input.focus(); if (input.select) input.select(); }
        return;
      }
      if (act === 'min') {
        S.collapsed = !S.collapsed;
        dock.classList.toggle('collapsed', S.collapsed);
        dock.querySelector('.dbg-body').style.display = S.collapsed ? 'none' : 'flex';
        dock.querySelector('.dbg-chips').style.display = S.collapsed ? 'none' : 'flex';
        dock.querySelector('.dbg-drawer').classList.toggle('open', !S.collapsed && S.drawer);
        dock.querySelector('[data-act="min"]').textContent = S.collapsed ? '＋' : '—';
        dockGeometry();
        return;
      }
      if (act === 'mode') {
        set(K.mode, mode() === 'probe' ? 'bridge' : 'probe');
        paint();
        return;
      }
      if (act === 'fresh') {
        S.fresh = !S.fresh;
        set(K.fresh, S.fresh ? '1' : '0');
        paint();
        return;
      }
      if (act === 'force-send') {
        var stuck = S.forceText;
        if (!stuck) { toast('没有待接管的消息', 'warn'); return; }
        S.forceNext = true;
        S.forceText = '';
        var box2 = dock.querySelector('.dbg-input');
        if (box2) box2.value = stuck;
        sendText();
        return;
      }
      if (act === 'stop') {
        localStop();
        toast('已发停止请求，等云端确认');
        return;
      }
      if (act === 'rescan') {
        // 把判断依据直接说出来，省得猜「到底认没认出来」
        var u = String(location.pathname || '/');
        var got = cidFromUrl();
        if (got) {
          toast('地址 ' + u.slice(0, 40) + ' → 会话 ' + got.slice(-6));
        } else if (learnedCid) {
          toast('地址没有会话号，用页面请求学到的 ' + String(learnedCid).slice(-6));
        } else if (lockedCid()) {
          toast('地址没有会话号，用你锁定的 ' + String(lockedCid()).slice(-6));
        } else {
          toast('地址 ' + u + ' 里没有会话号，请手动选一个', 'warn');
          var pick = dock.querySelector('select[data-k="cid"]');
          if (pick) { try { pick.focus(); pick.click(); } catch (e) {} }
        }
        cidSelReset();
        paint();
        return;
      }
      if (act === 'audit') {
        ensureAuditModal();
        fillAuditModal();
        document.getElementById(AU_ID).classList.add('open');
        return;
      }
      if (act === 'drawer') {
        S.drawer = !S.drawer;
        dock.querySelector('.dbg-drawer').classList.toggle('open', S.drawer);
        // 0.1.49：模型清单不再靠「展开抽屉」触发，boot 与定时软刷新各自会问
        return;
      }
      if (act === 'ap-open') {
        S.ackApproval = '';
        paintApprovalModal(S.data);
        return;
      }
      if (act === 'ask-open') {
        S.ackInput = '';
        S.shownInput = '';
        paintInputModal(S.data);
        return;
      }
      var allow = target.getAttribute && target.getAttribute('data-allow');
      if (allow) {
        act2('/api/web/approve', allow === 'no' ? { allow: false } : { allow: true, scope: allow });
      }
    });

    dock.addEventListener('change', function (ev) {
      var key = ev.target.getAttribute && ev.target.getAttribute('data-k');
      if (!key) return;
      if (key === 'cid') {
        var picked = ev.target.value;
        if (picked === '__new__') {
          S.fresh = true;
          set(K.fresh, '1');
          lockCid('');
          paint();
          return;
        }
        if (picked === '__pick__') return;
        // 0.1.28：选完就锁定，地址栏没有 id 的页面也一直用这个会话
        S.fresh = false;
        set(K.fresh, '0');
        lockCid(picked);
        switchSession(picked);
        toast('已锁定会话：' + (cidTitle(picked) || picked));
        paint();
        // 页面停在另一个会话时跟着跳过去，别让地址栏和锁定值互相打架
        if (cidFromUrl() && cidFromUrl() !== String(picked)) offerJump(picked);
        return;
      }
      var value = ev.target.value;
      if (key === 'skills' || key === 'enterprise' || key === 'answer_via_send') value = value === '1';
      if (key === 'exec_relay') value = value === '1';
      if (key === 'timeout') value = parseInt(value, 10) || 600;
      if (key === 'relay_limit') value = parseInt(value, 10) || 12;
      if (key === 'mcp') value = String(value).split(',').map(function (s) { return s.trim(); }).filter(Boolean);
      if (key === 'attach') value = String(value).split(',').map(function (s) { return s.trim(); }).filter(Boolean);
      if (key === 'reply_schema') {
        act2('/api/web/config', { expect_json: !!String(value).trim(), reply_schema: value });
        return;
      }
      var body = {};
      body[key] = value;
      act2('/api/web/config', body);
    });

    dockGeometry();
    return dock;
  }

  // ---------- 动作 ----------

  function act2(path, body) {
    return rpc(path, { method: 'POST', body: body || {} }).then(function (r) {
      if (r && r.ok === false) toast(r.error || '失败', 'warn');
      pollSoon();
      return r;
    }).catch(function (e) {
      toast('调用失败：' + (e.message || e) + '（检查 token）', 'warn');
    });
  }

  function sendText() {
    if (!dock) return;
    // 0.1.43：没有真实手势就不发。防的是「脚本自己触发一次发送」。
    if (!gestureFresh(5000)) {
      toast('只能用「➤」按钮或回车发送，后台不代发', 'warn');
      return;
    }
    var ta = dock.querySelector('.dbg-input');
    var text = (ta.value || '').trim();
    if (!text) return;
    var body = { text: text, supersede: true };
    // 0.1.28：地址栏 > 手动锁定 > 本地当前。三样都没有就不发，先让用户选
    var cid = currentCid();
    if (!cid && !S.fresh) {
      toast('没认出当前会话，先在「会话」里选一个（选完会锁定）', 'warn');
      openCidPicker();
      return;
    }
    if (cid && !S.fresh) { body.conversationId = cid; body.expectCid = cid; }
    if (S.fresh) body.fresh = true;
    if (S.config) {
      if (S.config.mode) body.mode = S.config.mode;
      if (S.config.workspace) body.workspace = S.config.workspace;
      if (S.config.permission) body.permission = S.config.permission;
      // 0.1.48：空串表示「默认」，必须显式带上，服务端才知道要清掉旧的脏模型
      body.model = S.config.model || '';
      if (S.config.timeout) body.timeout = S.config.timeout;
    }
    if (S.forceNext) { body.force = true; S.forceNext = false; }
    ta.value = '';
    ta.style.height = '44px';
    S.busy = true;
    paint();
    withIntent(function (intent) {
      body.intent = intent;
      return postSend(body);
    }).then(function (r) {
      S.busy = false;
      if (!r || !r.ok) {
        failSend((r && (r.error || r.hint)) || '无响应', text);
        ta.value = text;
      } else {
        S.lastError = '';
        S.lastText = '';
        S.forceText = '';
        if (S.fresh) { S.fresh = false; set(K.fresh, '0'); }
        toast('已交给本地 CLI：run ' + (r.runId || '（新会话待回填）'));
      }
      paint();
      pollSoon();
    }).catch(function (e) {
      S.busy = false;
      ta.value = text;
      failSend('连不上本机服务：' + (e.message || e), text);
    });
  }

  function doStop() {
    act2('/api/web/stop', {});
  }

  // 0.1.28：认不出会话时把浮条展开，把「会话」芯片点亮并聚焦，逼一次明确选择
  function openCidPicker() {
    if (!dock) return;
    S.drawer = false;
    if (S.collapsed) {
      S.collapsed = false;
      dock.classList.remove('collapsed');
      var b = dock.querySelector('.dbg-body');
      var c = dock.querySelector('.dbg-chips');
      if (b) b.style.display = 'flex';
      if (c) c.style.display = 'flex';
      var mini = dock.querySelector('[data-act="min"]');
      if (mini) mini.textContent = '—';
    }
    loadSessions();
    var sel = dock.querySelector('select[data-k="cid"]');
    if (sel) {
      try { sel.focus(); sel.click(); } catch (e) {}
      var chip = sel.closest ? sel.closest('.dbg-chip') : null;
      if (chip) {
        chip.classList.add('need');
        setTimeout(function () { chip.classList.remove('need'); }, 4000);
      }
    }
    dockGeometry();
  }

  // 0.1.41：进哪个会话，本地就接哪个会话。
  // 以前只有手动点下拉才会 switch，地址栏进了 A、本地还停在 B，
  // 于是 A 在云端正跑着，浮条却显示空闲，连「停止」都点不出来。
  var attachState = { cid: '', at: 0, busy: false };

  function attach(cid) {
    cid = String(cid || '');
    if (!cid || attachState.busy) return;
    // 0.1.52：接入本身会问一次 CLI，太勤会跟 agent 抢资源，2s → 6s
    if (attachState.cid === cid && (Date.now() - attachState.at) < 6000) return;
    attachState.busy = true;
    attachState.cid = cid;
    attachState.at = Date.now();
    rpc('/api/web/attach', { method: 'POST', body: { conversationId: cid } }).then(function (r) {
      attachState.busy = false;
      if (r && r.ok) {
        if (r.data) { S.data = r.data; S.config = r.data; }
        S.attachError = '';
        if (r.adopted && r.adopted.runId) {
          toast('已接入 ' + cid.slice(-6) + '：云端这一轮在跑，可点「■ 停止」');
        } else {
          toast('已接入会话 ' + cid.slice(-6));
        }
        paint();
        return;
      }
      S.attachError = (r && (r.error || r.hint)) || '接入失败';
      paint();
    }).catch(function (e) {
      attachState.busy = false;
      S.attachError = '接入失败：' + String((e && e.message) || e).slice(0, 50);
      paint();
    });
  }

  // 0.1.44：地址一变就立刻接入，别等下一次轮询（以前最慢要等 1.2s+5s 节流）
  function maybeAttach() {
    var urlCid = cidFromUrl();
    if (!urlCid || !S.data) return;
    var st = String(S.data.status || '');
    var localCid = String(S.data.conversationId || '');
    if (localCid === String(urlCid)) {
      if (!S.attachError) attachState.cid = String(urlCid);
      return;
    }
    if (st === 'running' || st === 'approval') {
      if (!String(S.data.runId || '') || st === 'approval') {
        S.attachError = '本机正在跑会话 ' + (localCid ? localCid.slice(-6) : '（新）')
          + '，要切到这个会话，先点「■ 停止」';
      }
      paint();
      return;
    }
    S.attachError = '';
    attach(urlCid);
  }

  function onLocationChanged() {
    // 会话号变了：先让下拉/标签立刻重算，再去接入
    cidSelReset();
    paint();
    setTimeout(maybeAttach, 60);
  }

  function switchSession(cid) {
    if (!cid) return;
    rpc('/api/web/switch', { method: 'POST', body: { conversationId: cid } }).then(function (r) {
      if (r && r.ok === false) toast(r.error || '切换失败', 'warn');
      pollSoon();
    }).catch(function () { toast('切换失败：连不上本机', 'warn'); });
  }

  function pollSoon() {
    setTimeout(poll, 120);
  }

  // 0.1.49：模型清单要联网，CLI 那边本来就时好时坏。失败不当作致命错误，
  // 记下原因 + 来源，浮条给一颗「重试」，服务端会用缓存兜住。
  function loadModels(force) {
    // force === true 才带上服务端 ?force=1；'soft' 只跳过本地「已有就不问」的短路
    if (S.modelsLoading) return;
    if (!force && S.models.length) return;
    S.modelsLoading = true;
    rpc('/api/web/models' + (force === true ? '?force=1' : '')).then(function (r) {
      S.modelsLoading = false;
      if (!r) return;
      var incoming = r.models || [];
      // 0.1.49：以前这里是直接赋值，任何一次「空回包」都会把已经拿到的清单刷没，
      // 于是模型下拉在运行一段时间后自己变回「没拿到」。空包不覆盖好数据。
      if (incoming.length || !S.models.length) S.models = incoming;
      S.modelsStale = !!r.stale;
      S.modelsLast = r.modelsLast || null;
      var src = (S.modelsLast && S.modelsLast.source) || '';
      S.modelsSource = src === 'cache' ? '上次缓存' : (src === 'session-error' ? '从报错里找回的清单' : (src === 'cli-error' ? '从报错里找回的清单' : ''));
      if (!r.ok) {
        S.modelsError = String(r.error || '拿不到模型清单');
      } else if (r.stale) {
        S.modelsError = 'CLI 这次没答上来（' + String(r.error || '超时/失败').slice(0, 80) + '），用的是' + (S.modelsSource || '缓存');
      } else {
        S.modelsError = '';
      }
      paint();
    }).catch(function (e) {
      S.modelsLoading = false;
      S.modelsError = '连不上本机服务：' + (e && e.message || e);
      paint();
    });
  }

  function loadSessions() {
    rpc('/api/web/sessions').then(function (r) {
      if (r && r.ok) { S.sessions = r.sessions || []; paint(); }
    }).catch(function () {});
  }

  // ---------- 渲染 ----------

  function opt(value, label, current) {
    var o = document.createElement('option');
    o.value = value;
    o.textContent = label;
    if (String(current == null ? '' : current) === String(value)) o.selected = true;
    return o;
  }

  function cidSelReset() {
    var sel = dock && dock.querySelector('select[data-k="cid"]');
    if (sel) sel.__sig = '';
  }

  // ---------- CLI 内部审批：页面弹窗（0.1.53） ----------
  // 官方页面的审批按钮只对云端那一轮有效。CLI 在本地跑出来的审批，
  // 必须由这里弹出来问人：允许一次 / 本轮都允许 / 始终允许 / 拒绝。
  var AP_ID = 'dbg-approval-modal';
  var AU_ID = 'dbg-audit-modal';

  function esc(v) {
    return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function ensureAuditModal() {
    var has = document.getElementById(AU_ID);
    if (has) return has;
    if (!document.getElementById(AU_ID + '-style')) {
      var st = document.createElement('style');
      st.id = AU_ID + '-style';
      st.textContent = [
        '#' + AU_ID + '{position:fixed;left:0;right:0;top:0;bottom:0;z-index:2147483600;display:none;',
        'align-items:flex-end;justify-content:center;background:rgba(0,0,0,.42)}',
        '#' + AU_ID + '.open{display:flex}',
        '#' + AU_ID + ' .dbg-au-card{width:100%;max-width:620px;margin:0 10px 10px;background:#1b1d21;color:#e8e8e8;',
        'border-radius:16px;padding:14px 14px 10px;box-shadow:0 -10px 40px rgba(0,0,0,.55);display:flex;flex-direction:column;',
        'max-height:76vh;font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}',
        '#' + AU_ID + ' .dbg-au-head{display:flex;align-items:center;justify-content:space-between;font-weight:600;font-size:15px;margin-bottom:6px}',
        '#' + AU_ID + ' .dbg-au-head button{border:0;background:transparent;color:#aaa;font-size:22px;line-height:1;cursor:pointer;padding:0 6px}',
        '#' + AU_ID + ' .dbg-au-body{overflow:auto;max-height:56vh;font:12px/1.6 ui-monospace,Consolas,monospace;background:rgba(255,255,255,.05);',
        'border-radius:10px;padding:8px 10px}',
        '#' + AU_ID + ' .dbg-au-sec{font-weight:600;color:#9ecbff;margin:6px 0 3px}',
        '#' + AU_ID + ' .dbg-au-row{display:flex;gap:8px;word-break:break-all}',
        '#' + AU_ID + ' .dbg-au-t{color:#8b93a1;flex:0 0 66px}',
        '#' + AU_ID + ' .dbg-au-s{flex:0 0 64px}',
        '#' + AU_ID + ' .dbg-au-s.ok{color:#7ee2a8}',
        '#' + AU_ID + ' .dbg-au-s.bad{color:#ffb4b4}',
        '#' + AU_ID + ' .dbg-au-r{flex:0 0 96px;color:#c9d1d9}',
        '#' + AU_ID + ' .dbg-au-h{color:#e8e8e8}',
        '#' + AU_ID + ' .dbg-au-empty{color:#8b93a1;padding:4px 0}',
        '#' + AU_ID + ' .dbg-au-foot{display:flex;gap:8px;margin-top:10px}',
        '#' + AU_ID + ' .dbg-au-foot button{flex:1;padding:9px 8px;border-radius:12px;border:1px solid rgba(255,255,255,.18);',
        'background:transparent;color:#e8e8e8;font-size:13px;cursor:pointer}',
        '#' + AU_ID + ' .dbg-au-tip{font-size:11px;color:#8b93a1;margin-top:8px;line-height:1.45}'
      ].join('');
      (document.head || document.documentElement).appendChild(st);
    }
    var m = document.createElement('div');
    m.id = AU_ID;
    m.innerHTML = [
      '<div class="dbg-au-card">',
      '<div class="dbg-au-head"><span>审计</span><button data-au="close">×</button></div>',
      '<div class="dbg-au-body"></div>',
      '<div class="dbg-au-foot"><button data-au="refresh">刷新</button><button data-au="close">关闭</button></div>',
      '<div class="dbg-au-tip">busy 拒发、发送失败、审批放行、动作留痕都在这。0.1.75 起不再无声无息。</div>',
      '</div>'
    ].join('');
    m.addEventListener('click', function (ev) {
      var au = ev.target.getAttribute && ev.target.getAttribute('data-au');
      if (au === 'close') {
        m.classList.remove('open');
      } else if (au === 'refresh') {
        poll();
        setTimeout(fillAuditModal, 400);
      }
    });
    document.body.appendChild(m);
    return m;
  }

  function fillAuditModal() {
    var m = document.getElementById(AU_ID);
    if (!m) return;
    var body = m.querySelector('.dbg-au-body');
    if (!body) return;
    var d = S.data || {};
    var audit = d.sendAudit || [];
    var acts = d.actions || [];
    var html = [];
    html.push('<div class="dbg-au-sec">发送审计（' + audit.length + '）</div>');
    if (!audit.length) html.push('<div class="dbg-au-empty">还没有发送记录</div>');
    audit.forEach(function (a) {
      html.push('<div class="dbg-au-row"><span class="dbg-au-t">' + esc(a.at) + '</span>'
        + '<span class="dbg-au-s ' + (a.status === 'accepted' ? 'ok' : 'bad') + '">' + esc(a.status) + '</span>'
        + '<span class="dbg-au-r">' + esc(a.reason) + '</span>'
        + '<span class="dbg-au-h">' + esc(String(a.head || '').slice(0, 40)) + '</span></div>');
    });
    html.push('<div class="dbg-au-sec">动作留痕（' + acts.length + '）</div>');
    if (!acts.length) html.push('<div class="dbg-au-empty">暂无动作（send / allow / stop / resume / force 会记在这）</div>');
    acts.forEach(function (x) {
      html.push('<div class="dbg-au-row"><span class="dbg-au-t">' + esc(x.at) + '</span>'
        + '<span class="dbg-au-h">' + esc(x.action) + '</span></div>');
    });
    body.innerHTML = html.join('');
  }

  function approvalKey(d) {
    if (!d || !d.approval) return '';
    var a = d.approval;
    return [d.runId || '', a.id || '', a.tool || '', a.operation || '', a.detail || ''].join('|');
  }

  function ensureApprovalModal() {
    var has = document.getElementById(AP_ID);
    if (has) return has;
    if (!document.getElementById(AP_ID + '-style')) {
      var st = document.createElement('style');
      st.id = AP_ID + '-style';
      st.textContent = [
        '#' + AP_ID + '{position:fixed;left:0;right:0;top:0;bottom:0;z-index:2147483600;display:none;',
        'align-items:flex-end;justify-content:center;background:rgba(0,0,0,.42)}',
        '#' + AP_ID + '.open{display:flex}',
        '#' + AP_ID + ' .dbg-ap-card{width:100%;max-width:560px;margin:0 10px 10px;background:#1b1d21;color:#e8e8e8;',
        'border-radius:16px;padding:14px 14px 10px;box-shadow:0 -10px 40px rgba(0,0,0,.55);display:flex;flex-direction:column;',
        'max-height:74vh;font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}',
        '#' + AP_ID + ' .dbg-ap-head{display:flex;align-items:center;justify-content:space-between;font-weight:600;font-size:15px;margin-bottom:8px}',
        '#' + AP_ID + ' .dbg-ap-head button{border:0;background:transparent;color:#aaa;font-size:22px;line-height:1;cursor:pointer;padding:0 6px}',
        '#' + AP_ID + ' .dbg-ap-meta{font-size:12px;color:#9aa4b2;margin-bottom:8px;word-break:break-all}',
        '#' + AP_ID + ' .dbg-ap-detail{font:12.5px/1.6 ui-monospace,Consolas,monospace;background:rgba(255,255,255,.06);',
        'border-radius:10px;padding:10px;overflow:auto;white-space:pre-wrap;word-break:break-all;max-height:34vh;margin-bottom:12px}',
        '#' + AP_ID + ' .dbg-ap-foot{display:flex;flex-wrap:wrap;gap:8px}',
        '#' + AP_ID + ' .dbg-ap-foot button{flex:1 1 42%;padding:10px 8px;border-radius:12px;border:1px solid rgba(255,255,255,.18);',
        'background:transparent;color:#e8e8e8;font-size:13px;cursor:pointer}',
        '#' + AP_ID + ' .dbg-ap-foot button.primary{background:#2ea043;border-color:#2ea043;color:#fff;font-weight:600}',
        '#' + AP_ID + ' .dbg-ap-foot button[data-ap="deny"]{color:#ffb4b4;border-color:rgba(255,120,120,.4)}',
        '#' + AP_ID + ' .dbg-ap-tip{font-size:11px;color:#8b93a1;margin-top:10px;line-height:1.45}'
      ].join('');
      (document.head || document.documentElement).appendChild(st);
    }
    var m = document.createElement('div');
    m.id = AP_ID;
    m.innerHTML = [
      '<div class="dbg-ap-card">',
        '<div class="dbg-ap-head"><span>本机 CLI 请求审批</span>',
          '<button data-ap="close" title="收起（不会拒绝，agent 会继续等着）">×</button></div>',
        '<div class="dbg-ap-meta"></div>',
        '<div class="dbg-ap-detail"></div>',
        '<div class="dbg-ap-foot">',
          '<button data-ap="deny">拒绝</button>',
          '<button data-ap="once" class="primary">允许一次</button>',
          '<button data-ap="turn">本轮都允许</button>',
          '<button data-ap="internal" style="display:none">记账以后都放行</button>',
        '</div>',
        '<div class="dbg-ap-tip">这条审批来自本机 CLI，官方页面上的审批按钮管不到它。收起不会拒绝，agent 会一直等你决定。「本轮都允许」只在本轮有效，下一轮照样问你。</div>',
      '</div>'
    ].join('');
    m.addEventListener('click', function (ev) {
      var act = ev.target && ev.target.getAttribute && ev.target.getAttribute('data-ap');
      if (ev.target === m) act = 'close';
      if (!act) return;
      ev.preventDefault();
      ev.stopPropagation();
      var key = approvalKey(S.data);
      if (act === 'close') {
        S.ackApproval = key;
        hideApprovalModal();
        toast('已收起审批提示，agent 还在等（可点浮条里的审批行再打开）', 'warn');
        return;
      }
      hideApprovalModal();
      S.ackApproval = key;
      var body = act === 'deny' ? { allow: false } : { allow: true, scope: act };
      act2('/api/web/approve', body).then(function (r) {
        if (r && r.ok) {
          toast(act === 'deny' ? '已拒绝这一步'
            : (act === 'internal' ? '记账写入以后自动放行，其它操作仍会问你'
              : '已允许（' + (act === 'once' ? '一次' : '本轮') + '）'));
        } else {
          S.ackApproval = '';
          pollSoon();
        }
      });
    });
    document.body.appendChild(m);
    return m;
  }

  function otherModalOpen(except) {
    var ids = [AP_ID, ASK_ID];
    for (var i = 0; i < ids.length; i += 1) {
      if (ids[i] === except) continue;
      var node = document.getElementById(ids[i]);
      if (node && node.classList.contains('open')) return true;
    }
    return false;
  }

  function hideApprovalModal() {
    var m = document.getElementById(AP_ID);
    if (m) m.classList.remove('open');
    if (otherModalOpen(AP_ID)) return;
    if (S.baseTitle && document.title.indexOf('⚠ 待审批') === 0) document.title = S.baseTitle;
  }

  function paintApprovalModal(d) {
    var m = document.getElementById(AP_ID);
    if (!m) return;
    if (S.offline || S.needToken) { hideApprovalModal(); return; }
    var a = d && d.approval;
    if (!a) { hideApprovalModal(); S.shownApproval = ''; return; }
    var key = approvalKey(d);
    if (S.ackApproval && S.ackApproval === key) { m.classList.remove('open'); return; }
    var meta = [];
    if (a.tool) meta.push(String(a.tool));
    if (a.permission) meta.push('权限 ' + String(a.permission));
    if (a.risk) meta.push('风险 ' + String(a.risk));
    if (a.full_access) meta.push('完全访问');
    var cid = String((d && d.conversationId) || '');
    if (cid) meta.push('会话 ' + cid.slice(-6));
    // 0.1.72：CLI 每轮开头会连问几次（trajectory / memory / attachments），
    // 标出第几次，用户就知道还要点几下，「本轮都允许」一次放行完。
    if (d && d.approvalCount > 1) meta.push('本轮第 ' + d.approvalCount + ' 次审批');
    var metaEl = m.querySelector('.dbg-ap-meta');
    if (metaEl) metaEl.textContent = meta.join(' · ') || '需要你确认';
    var detailEl = m.querySelector('.dbg-ap-detail');
    if (detailEl) {
      var body = String(a.detail || a.command || a.operation || '').slice(0, 1200);
      if (a.internal) {
        body = '［CLI 自己的记账文件，不是你工作区里的文件］\n' + body;
      }
      detailEl.textContent = body;
    }
    var internalBtn = m.querySelector('[data-ap="internal"]');
    if (internalBtn) internalBtn.style.display = a.internal ? '' : 'none';
    var tipEl = m.querySelector('.dbg-ap-tip');
    if (tipEl) {
      tipEl.textContent = a.internal
        ? '这是 CLI 给自己写的记账文件（trajectory.jsonl / memory / MEMORY.md / attachments），不是你的文件操作。每轮开头都会问几次，建议点「本轮都允许」一次放行完，不然光是点它就要耗掉 CLI 的超时时间。'
        : '这条审批来自本机 CLI，官方页面上的审批按钮管不到它。收起不会拒绝，agent 会一直等你决定。「本轮都允许」只在本轮有效，下一轮照样问你。';
    }
    var fresh = key !== S.shownApproval;
    m.classList.add('open');
    if (fresh) {
      S.shownApproval = key;
      try { if (navigator.vibrate) navigator.vibrate([40, 60, 40]); } catch (e) {}
      if (!S.baseTitle) S.baseTitle = document.title || '';
      document.title = '⚠ 待审批 · ' + (S.baseTitle || '');
    }
  }

  // ---------- CLI 补充信息：页面弹窗（0.1.54） ----------
  var ASK_ID = 'dbg-input-modal';

  function askItems(d) {
    var out = [];
    ((d && d.pending && d.pending.items) || []).forEach(function (item) {
      if (item && item.kind === 'input') out.push(item);
    });
    return out;
  }

  function inputKey(d) {
    var items = askItems(d);
    if (!items.length) return '';
    var bits = [d.runId || ''];
    items.forEach(function (item) {
      bits.push(item.clarifyId || '');
      (item.questions || []).forEach(function (q) {
        bits.push((q.text || '') + ':' + ((q.options || []).join('/')));
      });
    });
    return bits.join('|');
  }

  function ensureInputModal() {
    var has = document.getElementById(ASK_ID);
    if (has) return has;
    if (!document.getElementById(ASK_ID + '-style')) {
      var st = document.createElement('style');
      st.id = ASK_ID + '-style';
      st.textContent = [
        '#' + ASK_ID + '{position:fixed;left:0;right:0;top:0;bottom:0;z-index:2147483590;display:none;',
        'align-items:flex-end;justify-content:center;background:rgba(0,0,0,.42)}',
        '#' + ASK_ID + '.open{display:flex}',
        '#' + ASK_ID + ' .dbg-ask-card{width:100%;max-width:560px;margin:0 10px 10px;background:#1b1d21;color:#e8e8e8;',
        'border-radius:16px;padding:14px 14px 10px;box-shadow:0 -10px 40px rgba(0,0,0,.55);display:flex;flex-direction:column;',
        'max-height:78vh;font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}',
        '#' + ASK_ID + ' .dbg-ask-head{display:flex;align-items:center;justify-content:space-between;font-weight:600;font-size:15px;margin-bottom:8px}',
        '#' + ASK_ID + ' .dbg-ask-head button{border:0;background:transparent;color:#aaa;font-size:22px;line-height:1;cursor:pointer;padding:0 6px}',
        '#' + ASK_ID + ' .dbg-ask-body{overflow:auto;max-height:52vh;padding-right:2px}',
        '#' + ASK_ID + ' .dbg-q{margin-bottom:12px}',
        '#' + ASK_ID + ' .dbg-q-text{font-size:13px;margin-bottom:6px;word-break:break-word}',
        '#' + ASK_ID + ' .dbg-q-opts{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:6px}',
        '#' + ASK_ID + ' .dbg-opt{padding:7px 10px;border-radius:10px;border:1px solid rgba(255,255,255,.22);background:transparent;',
        'color:#e8e8e8;font-size:12.5px;cursor:pointer}',
        '#' + ASK_ID + ' .dbg-opt.sel{background:#1f6feb;border-color:#1f6feb;color:#fff}',
        '#' + ASK_ID + ' .dbg-q-input{width:100%;box-sizing:border-box;padding:8px 10px;border-radius:10px;border:1px solid rgba(255,255,255,.2);',
        'background:rgba(255,255,255,.05);color:#e8e8e8;font-size:13px;outline:0}',
        '#' + ASK_ID + ' .dbg-ask-foot{display:flex;gap:8px;margin-top:4px}',
        '#' + ASK_ID + ' .dbg-ask-foot button{flex:1;padding:11px 8px;border-radius:12px;border:1px solid rgba(255,255,255,.18);',
        'background:transparent;color:#e8e8e8;font-size:13px;cursor:pointer}',
        '#' + ASK_ID + ' .dbg-ask-foot button.primary{background:#1f6feb;border-color:#1f6feb;color:#fff;font-weight:600}',
        '#' + ASK_ID + ' .dbg-ask-tip{font-size:11px;color:#8b93a1;margin-top:10px;line-height:1.45}',
        '#dbg-dock .dbg-pending{margin-top:8px;padding:8px;border-radius:10px;background:rgba(191,135,0,.16);font-size:12px}',
        '#dbg-dock .dbg-pending .dbg-ask{opacity:.9;margin-bottom:6px;word-break:break-all}',
        '#dbg-dock .dbg-pending button{padding:4px 10px;border-radius:8px;border:0;font-size:12px;cursor:pointer;color:#fff}'
      ].join('');
      (document.head || document.documentElement).appendChild(st);
    }
    var m = document.createElement('div');
    m.id = ASK_ID;
    m.innerHTML = [
      '<div class="dbg-ask-card">',
        '<div class="dbg-ask-head"><span>agent 需要你补充信息</span>',
          '<button data-ask="close" title="收起（不会提交，agent 会继续等）">×</button></div>',
        '<div class="dbg-ask-body"></div>',
        '<div class="dbg-ask-foot">',
          '<button data-ask="close">稍后</button>',
          '<button data-ask="submit" class="primary">提交</button>',
        '</div>',
        '<div class="dbg-ask-tip">问题来自本机 CLI。带选项的直接选，没有选项或想自己说的就填在下面；提交后 agent 会在原 run 上继续。</div>',
      '</div>'
    ].join('');
    m.addEventListener('keydown', function (ev) { ev.stopPropagation(); });
    m.addEventListener('click', function (ev) {
      var act = ev.target && ev.target.getAttribute && ev.target.getAttribute('data-ask');
      if (ev.target === m) act = 'close';
      if (!act) return;
      ev.preventDefault();
      ev.stopPropagation();
      if (act === 'close') {
        S.ackInput = inputKey(S.data);
        hideInputModal();
        toast('已收起补充信息，agent 还在等（浮条「补充信息」可再打开）', 'warn');
        return;
      }
      submitAsk();
    });
    document.body.appendChild(m);
    return m;
  }

  function renderAskQuestions(d) {
    var m = document.getElementById(ASK_ID);
    if (!m) return;
    var body = m.querySelector('.dbg-ask-body');
    if (!body) return;
    body.innerHTML = '';
    var idx = 0;
    askItems(d).forEach(function (item) {
      (item.questions || []).forEach(function (q) {
        idx += 1;
        var wrap = document.createElement('div');
        wrap.className = 'dbg-q';
        var label = document.createElement('div');
        label.className = 'dbg-q-text';
        label.textContent = idx + '. ' + (q.text || '（CLI 没带出问题文本）');
        wrap.appendChild(label);
        var opts = document.createElement('div');
        opts.className = 'dbg-q-opts';
        (q.options || []).forEach(function (op) {
          var b = document.createElement('button');
          b.type = 'button';
          b.className = 'dbg-opt';
          b.textContent = String(op);
          b.setAttribute('data-val', String(op));
          b.addEventListener('click', function () {
            var was = b.classList.contains('sel');
            Array.prototype.forEach.call(opts.querySelectorAll('.dbg-opt'), function (x) { x.classList.remove('sel'); });
            if (!was) b.classList.add('sel');
          });
          opts.appendChild(b);
        });
        if (opts.children.length) wrap.appendChild(opts);
        var inp = document.createElement('input');
        inp.className = 'dbg-q-input';
        inp.type = 'text';
        inp.placeholder = idx + '. 自己补充（上面选了就不用填）';
        wrap.appendChild(inp);
        body.appendChild(wrap);
      });
    });
  }

  function submitAsk() {
    var m = document.getElementById(ASK_ID);
    if (!m) return;
    var answers = [];
    var missing = false;
    Array.prototype.forEach.call(m.querySelectorAll('.dbg-q'), function (q) {
      var sel = q.querySelector('.dbg-opt.sel');
      var inp = q.querySelector('.dbg-q-input');
      var val = (inp && inp.value.trim()) || (sel && sel.getAttribute('data-val')) || '';
      if (!val) missing = true;
      answers.push(val);
    });
    if (!answers.length || missing) {
      toast('每个问题都要回答：选一个，或自己填一条', 'warn');
      return;
    }
    var clarifyId = '';
    askItems(S.data).forEach(function (item) {
      if (!clarifyId && item.clarifyId) clarifyId = String(item.clarifyId);
    });
    hideInputModal();
    S.ackInput = inputKey(S.data);
    act2('/api/web/answer', { clarifyId: clarifyId, answers: answers }).then(function (r) {
      if (r && r.ok) {
        toast(r.following === false ? (r.warning || '已补充，但没续上这一轮') : '已补充，agent 继续执行',
              r.following === false ? 'warn' : '');
      } else if (r && r.ok === false) {
        S.ackInput = '';
        toast(r.error || '这条没能提交', 'warn');
        pollSoon();
      }
    });
  }

  function hideInputModal() {
    var m = document.getElementById(ASK_ID);
    if (m) m.classList.remove('open');
    if (otherModalOpen(ASK_ID)) return;
    if (S.baseTitle && document.title.indexOf('⌛ 待补充') === 0) document.title = S.baseTitle;
  }

  function paintInputModal(d) {
    var m = document.getElementById(ASK_ID);
    if (!m) return;
    if (S.offline || S.needToken) { hideInputModal(); return; }
    var items = askItems(d);
    if (!items.length) { hideInputModal(); S.shownInput = ''; return; }
    if (d && d.approval) { hideInputModal(); return; }
    var key = inputKey(d);
    if (S.ackInput && S.ackInput === key) { m.classList.remove('open'); return; }
    if (key !== S.shownInput) {
      renderAskQuestions(d);
      S.shownInput = key;
    }
    var fresh = key !== S.shownInput;
    m.classList.add('open');
    if (!S.baseTitle) S.baseTitle = document.title || '';
    if (document.title.indexOf('⚠ 待审批') !== 0) document.title = '⌛ 待补充 · ' + (S.baseTitle || '');
    if (fresh) { try { if (navigator.vibrate) navigator.vibrate(40); } catch (e) {} }
  }

  // 0.1.84：状态一旦落到收尾态，前端自己的残留也要跟着撤。
  // 服务重启那一瞬间，页脚会永远停在「执行中」、按钮永远是「离开中·上次失败」。
  function settleLocalResidue(d) {
    if (!d) return;
    var settled = d.status === 'idle' || d.status === 'done' || d.status === 'error';
    if (!settled) return;
    setTakeover(false);
    if (!d.approval) S.shownApproval = '';
    // 「上次失败」的染色只在这条真的还没被处理时才留（5 分钟窗口），
    // 一旦本会话收尾，就不该再挂着一个更早的失败标记。
    S.lastFallback = 0;
    S.deadTicks = 0;
  }

  // 0.1.90：状态说 running/approval、可 CLI 进程已经没了——这就是「界面卡住、
  // 不刷新不恢复」的来源。连着两轮看到 runnerAlive=false 就主动收尾，
  // 服务端 clear_stale 只动状态、不杀进程，安全。
  function reconcileTurn(d) {
    if (!d) return;
    var live = d.status === 'running' || d.status === 'approval';
    if (!live) { S.deadTicks = 0; return; }
    if (d.runnerAlive !== false) { S.deadTicks = 0; return; }
    S.deadTicks = (S.deadTicks || 0) + 1;
    if (S.deadTicks < 2) return;
    var now = Date.now();
    if (S.recoverAt && now - S.recoverAt < 8000) return;
    S.recoverAt = now;
    S.deadTicks = 0;
    rpc('/api/web/recover', { method: 'POST', body: {} }).then(function (r) {
      if (r && r.cleared) {
        toast('上一轮其实已经结束，状态已自动收尾（没杀任何进程）');
        pollSoon();
      }
    }).catch(function () {});
  }

  function paint() {
    if (!dock) return;
    // 0.1.61：这里以前误把 .dbg-input（发送框）当成补充信息条去设 display，
    // 一 paint 就把输入框藏了。补充信息条已改名 .dbg-pending，发送框不再被碰。
    var sendBox = dock.querySelector('textarea.dbg-input');
    if (sendBox) sendBox.style.display = '';
    paintApprovalModal(S.data);
    paintInputModal(S.data);
    dock.className = (isDark() ? 'dark' : 'light') + (S.collapsed ? ' collapsed' : '') + (S.offline ? ' offline' : '');

    // 三种降级态：缺 token / 连不上 / 正常。缺 token 优先，别让人去翻后端日志
    var offBox = dock.querySelector('.dbg-offline');
    var authBox = dock.querySelector('.dbg-auth');
    var bodyBox = dock.querySelector('.dbg-body');
    var chipsBox = dock.querySelector('.dbg-chips');
    var drawerBox = dock.querySelector('.dbg-drawer');
    var shrink = S.offline || S.needToken || S.collapsed;
    if (authBox) authBox.style.display = S.needToken ? 'block' : 'none';
    if (offBox) offBox.style.display = (S.offline && !S.needToken) ? 'block' : 'none';
    if (bodyBox) bodyBox.style.display = shrink ? 'none' : '';
    if (chipsBox) chipsBox.style.display = shrink ? 'none' : '';
    if (drawerBox) {
      // 0.1.50：这行以前只有 `if (shrink)` 置 none，恢复在线后没人把行内样式清回来，
      // 结果「更多」点了没反应——类名加上了，但行内 display:none 压着。
      drawerBox.style.display = shrink ? 'none' : '';
      drawerBox.classList.toggle('open', !shrink && !!S.drawer);
    }
    if (authBox && S.needToken) {
      var authText = authBox.querySelector('.dbg-auth-text');
      if (authText) {
        authText.textContent = (token() ? 'token 不对（服务重启后可能重新生成）。' : '还没拿到 token。')
          + '在 Termux 里执行 doubao-gui bridge 会打印 token 和带 token 的脚本地址，粘到下面点保存即可。';
      }
      var tkInput = authBox.querySelector('.dbg-token');
      if (tkInput && !tkInput.value && token()) tkInput.value = token();
    }
    if (offBox && S.offline) {
      var offText = offBox.querySelector('.dbg-off-text');
      if (offText) {
        offText.textContent = net.error
          ? ('本地桥接没连上：' + net.error + '（官方输入框已放回，可直接用）')
          : '本地桥接未启动（官方输入框已放回）；起服务后这里自动接管';
      }
    }

    var d = S.data;
    var dot = dock.querySelector('.dbg-dot');
    var meta = dock.querySelector('.dbg-meta');
    if (dot) dot.classList.toggle('on', net.ok);
    if (meta) {
      if (!net.ok) {
        meta.textContent = S.needToken
          ? (token() ? 'token 不对 · 点一下重填' : '没填 token · 点一下粘贴')
          : (net.error || ('没连上 ' + BASE.replace('http://', '')));
      } else {
        var parts = ['CLI ' + (d && d.version ? d.version : '?')];
        if (S.scriptStale) parts.push('脚本旧 ' + SCRIPT_VERSION + '→' + (S.serverVersion || '?'));
        parts.push(net.latency + 'ms');
        if (d && d.profile) parts.push(d.profile);
        // 0.1.95：跑在哪必须一眼看到——本机 runtime 是「慢 + 60 秒超时」的主要来源
        if (d && d.runtime) parts.push(d.runtime === 'cloud' ? '云端' : '本机');
        if (d) {
          if (d.status === 'running' || d.status === 'approval' || d.status === 'stalled') {
            parts.push((d.phase || d.status) + (d.elapsed ? ' ' + d.elapsed + 's' : ''));
            // 0.1.73：没有新输出多久了。审批在等人点，静默是正常的；执行中静默才是可疑。
            if (typeof d.idleFor === 'number' && d.idleFor > 0) {
              var quiet = d.idleFor >= 60 ? ('静默 ' + d.idleFor + 's ⚠') : ('静默 ' + d.idleFor + 's');
              if (d.status !== 'approval') parts.push(quiet);
            }
          } else {
            parts.push('空闲');
          }
          var showCid = currentCid();
          if (!showCid) parts.push('会话 未识别 ' + String(location.pathname || '/').slice(0, 24));
          else parts.push('会话 ' + cidLabel(showCid));
          if (d.runId) parts.push('run ' + String(d.runId).slice(-6));
          // 0.1.93：回灌进度直接亮出来，不用翻配置猜「还剩几轮」
          if (d.relayCount > 0) {
            parts.push('回灌 ' + d.relayCount + '/' + (d.relayLimit || 12));
          }
        }
        meta.textContent = parts.join(' · ');
      }
    }

    settleLocalResidue(S.data);
    reconcileTurn(S.data);

    var modeBtn = dock.querySelector('[data-act="mode"]');
    if (modeBtn) {
      var isBridge = mode() === 'bridge';
      var fellBack = S.lastFallback && (Date.now() - S.lastFallback < 300000);
      // 0.1.26：以前只要模式是 bridge 就染蓝，服务断了、上一条回退官方了也一样，
      // 看着像「已接管」其实根本没走本地。现在颜色跟着真实状态走。
      modeBtn.textContent = !isBridge ? '探针' : (fellBack ? '接管中·上次失败' : '接管中');
      modeBtn.style.color = !isBridge ? ''
        : ((S.offline || S.needToken || !net.ok) ? '#8b949e' : (fellBack ? '#d29922' : '#3fb950'));
      modeBtn.title = !isBridge ? '当前是探针：只记录请求，不接管'
        : (fellBack ? '上一条没发出去，原因见浮条提示' : '页面发送会交给本机 CLI');
    }

    // 会话
    var cidSel = dock.querySelector('select[data-k="cid"]');
    if (cidSel) {
      var cur = currentCid();
      var want = cur || '__pick__';
      var sig = S.sessions.map(function (s) { return s.id; }).join(',') + '|' + want
        + '|' + pageTitle() + '|' + cidSource();
      if (cidSel.__sig !== sig) {
        cidSel.__sig = sig;
        cidSel.innerHTML = '';
        if (!cur) {
          // 认不出就明说「请选择」，不要假装是个会话
          cidSel.appendChild(opt('__pick__', '未识别 · 请选择会话', '__pick__'));
        } else {
          // 当前会话永远排第一，并带尾 6 位，防止「看着像这个、其实发到那个」
          cidSel.appendChild(opt(cur, (cidSource() === 'locked' ? '🔒 ' : '✓ ') + cidLabel(cur), cur));
        }
        S.sessions.forEach(function (s) {
          if (cur && String(s.id) === String(cur)) return;
          cidSel.appendChild(opt(s.id, cidLabel(s.id), want));
        });
        cidSel.appendChild(opt('__new__', '＋ 新建', '__new__'));
      }
      var src = cidSource();
      cidSel.title = !cur
        ? ('没认出会话：地址 ' + String(location.pathname || '/') + ' 里没有会话号；选一个并锁定')
        : ('当前会话 ' + cur + '（来源：'
          + ({ url: '地址栏', learned: '页面请求学到', locked: '你手动锁定' }[src] || src) + '）');
      var chip = cidSel.closest ? cidSel.closest('.dbg-chip') : null;
      if (chip) {
        chip.classList.toggle('need', !cur);
        // 0.1.42：会话来自页面本身（地址栏/页面请求），选择器平时就是多余的，
        // 认出来了就整块藏起来；只有认不出会话 ID 时才露出来让人选一次。
        chip.style.display = cur ? 'none' : '';
      }
      if (!cur && net.ok && !S.cidPrompted) {
        S.cidPrompted = true;
        setTimeout(function () { if (!currentCid()) openCidPicker(); }, 900);
      }
    }

    // 模式/模型/推理/审批
    var setSel = function (key, value) {
      var node = dock.querySelector('select[data-k="' + key + '"]');
      if (node && value != null) node.value = String(value);
    };
    var cfg = d || {};
    setSel('mode', cfg.mode || 'work');
    setSel('reasoning', cfg.reasoning || '');
    setSel('permission', cfg.permission || 'ask_risky');

    paintModelPicker(cfg.model || '');

    // 0.1.41：只要这一轮在跑（不管是谁发起的），停止就得一直摆在明面上
    var live = !!(d && (d.status === 'running' || d.status === 'approval'));
    var stopChip = dock.querySelector('[data-stop-chip]');
    if (stopChip) stopChip.style.display = live ? '' : 'none';

    // 0.1.48：跑着的时候不用续等（它就是在跑），停下且有 runId 才露出来
    var resumeChip = dock.querySelector('[data-resume-chip]');
    if (resumeChip) {
      var canResume = !!(d && d.canResume && !live);
      resumeChip.style.display = canResume ? '' : 'none';
      var rb = resumeChip.querySelector('button');
      if (rb) rb.textContent = canResume ? '续等 ' + String(d.runId || '').slice(-6) : '续等';
    }

    // 新建 chip 高亮
    var freshChip = dock.querySelector('[data-act="fresh"]');
    if (freshChip) {
      var wrap = freshChip.parentElement;
      wrap.className = 'dbg-chip' + (S.fresh ? ' fresh' : '');
      freshChip.textContent = S.fresh ? '新建 ✓' : '新建';
    }

    // 发送 / 停止
    var sendBtn = dock.querySelector('.dbg-send');
    var canStop = d && d.canStop;
    var running = d && (d.status === 'running' || d.status === 'approval');
    if (sendBtn) {
      sendBtn.classList.toggle('stop', !!canStop && !S.busy);
      sendBtn.textContent = (canStop && !S.busy) ? '■' : '➤';
      // 0.1.26：canSend=false 也允许点——服务端会用 force 接管卡住的上一轮，不再让人干等
      sendBtn.disabled = !net.ok || !!S.busy;
    }

    // 抽屉字段回填（不打断输入）
    var fill = function (key, value, isCheck) {
      var node = dock.querySelector('[data-k="' + key + '"]');
      if (!node || document.activeElement === node) return;
      if (node.tagName === 'SELECT') node.value = String(value);
      else node.value = value == null ? '' : String(value);
    };
    fill('workspace', cfg.workspace || '');
    fill('timeout', cfg.timeout || 600);
    fill('relay_limit', cfg.relayLimit || 12);
    fill('exec_relay', cfg.execRelay ? '1' : '0');
    fill('project', cfg.project || '');
    fill('mcp', (cfg.mcp || []).join(','));
    fill('attach', (cfg.attach || []).join(','));
    fill('reply_schema', cfg.replySchema || '');
    fill('profile', cfg.profile || '');
    var sk = dock.querySelector('[data-k="skills"]');
    if (sk) sk.value = cfg.skills === false ? '0' : '1';
    var ent = dock.querySelector('[data-k="enterprise"]');
    if (ent) ent.value = cfg.enterprise ? '1' : '0';
    var ans = dock.querySelector('[data-k="answer_via_send"]');
    if (ans) ans.value = cfg.answer_via_send ? '1' : '0';

    // 日志（0.1.73：带时间戳、点一下展开/收起，不用再猜「卡住还是还在跑」）
    var logs = dock.querySelector('.dbg-logs');
    if (logs && d && d.logs) {
      var ts = d.logTs || [];
      var total = d.logs.length;
      var tailN = S.logsOpen ? 40 : 10;
      var rows = d.logs.slice(-tailN).map(function (line, i) {
        var at = ts[ts.length - Math.min(tailN, total) + i];
        var stamp = at ? new Date(at * 1000).toTimeString().slice(0, 8) + '  ' : '';
        return stamp + String(line).slice(0, 300);
      });
      var body = rows.join('\n');
      var head = d.status === 'approval'
        ? ('等你点审批 · 第 ' + (d.approvalCount || 1) + ' 次 · 静默 ' + (d.idleFor || 0) + 's（正常）')
        : (total ? ('最近输出 ' + total + ' 行' + (d.idleFor ? ' · ' + d.idleFor + 's 前有输出' : '')) : '暂无输出');
      logs.textContent = head + '\n' + body;
      logs.classList.toggle('open', !!S.logsOpen);
      logs.title = S.logsOpen ? '点一下收起' : '点一下展开最近 40 行';
    }

    // 审批
    if (d && d.approval && S.collapsed) {
      // 0.1.26：有待审批的时候自动展开一次，否则收起来就看不见、上一轮永远卡着
      S.collapsed = false;
      dock.classList.remove('collapsed');
      var bodyEl = dock.querySelector('.dbg-body');
      var chipsEl = dock.querySelector('.dbg-chips');
      if (bodyEl) bodyEl.style.display = 'flex';
      if (chipsEl) chipsEl.style.display = 'flex';
      var minBtn = dock.querySelector('[data-act="min"]');
      if (minBtn) minBtn.textContent = '—';
      dockGeometry();
    }
    var box = dock.querySelector('.dbg-approve');
    if (box) {
      if (d && d.approval) {
        box.style.display = 'block';
        var ask = box.querySelector('.dbg-ask');
        var detail = d.approval.detail || d.approval.command || d.approval.tool || '';
        ask.textContent = '需要你确认：' + String(detail).slice(0, 160);
      } else {
        box.style.display = 'none';
      }
    }

    // 补充信息（0.1.54）
    var askBox = dock.querySelector('.dbg-pending');
    if (askBox) {
      var hasAsk = false;
      var askText = '';
      if (d && d.pending && (d.pending.items || []).length) {
        (d.pending.items || []).forEach(function (item) {
          if (item.kind !== 'input') return;
          (item.questions || []).forEach(function (q) {
            if (!hasAsk) askText = q.text || '（CLI 没带出问题文本）';
            hasAsk = true;
          });
        });
      }
      askBox.style.display = hasAsk ? 'block' : 'none';
      if (hasAsk) {
        var askEl = askBox.querySelector('.dbg-ask');
        if (askEl) askEl.textContent = 'agent 等你补充：' + String(askText).slice(0, 100);
      }
    }

    // 卡住提示
    var warn = dock.querySelector('.dbg-warn');
    if (warn) {
      if (S.scriptStale) {
        // 0.1.76：优先级最高——脚本旧，别的提示先让路
        warn.style.display = 'block';
        warn.style.background = 'rgba(209,36,47,.16)';
        warn.style.color = '#ffb4b4';
        warn.textContent = '注入的脚本还是 v' + SCRIPT_VERSION + '，服务已是 v' + (S.serverVersion || '?')
          + '：请更新用户脚本（Tampermonkey 检查更新，或重装 /api/web/userscript）。刷新豆包页面并重新注入一次，否则界面还是旧版（没有静默秒数、第 N 次审批等新显示）。';
      } else if (d && d.siblings && d.siblings.length) {
        // 0.1.36：同一台机器两个桥接服务，是「两个会话同时在动」的真凶之一
        var pids = d.siblings.map(function (s) { return s.pid; }).join(', ');
        warn.style.display = 'block';
        warn.style.background = '';
        warn.style.color = '';
        warn.textContent = '本机还有 ' + d.siblings.length + ' 个桥接服务在跑（pid ' + pids
          + '），两边会互相接管。先关掉多余的那个：doubao-gui stop';
      } else if (d && d.lastError && (Number(d.lastError.at) || 0) > S.errSeen) {
        // 0.1.47：以前 CLI 自己的失败只写进 sessions/<cid>.json 的 role=error，
        // 页面这边一片安静，只能看到「没发出去」却不知道为什么。现在原文摆出来。
        warn.style.display = 'block';
        warn.style.background = 'rgba(209,36,47,.16)';
        warn.style.color = '#ffb4b4';
        warn.textContent = '';
        var errText = document.createElement('span');
        errText.className = 'dbg-err';
        errText.textContent = '本机 CLI 这一轮失败：' + String(d.lastError.text || '').slice(0, 260);
        warn.appendChild(errText);
        if (S.lastText) {
          var refill = document.createElement('button');
          refill.setAttribute('data-act', 'refill-last');
          refill.textContent = '重填';
          refill.style.cssText = 'margin-left:6px;border:0;border-radius:8px;padding:3px 10px;background:#d1242f;color:#fff;font-size:12px;cursor:pointer';
          warn.appendChild(refill);
        }
        var ack = document.createElement('button');
        ack.setAttribute('data-act', 'dismiss-error');
        ack.textContent = '知道了';
        ack.style.cssText = 'margin-left:6px;border:1px solid rgba(255,255,255,.35);border-radius:8px;padding:3px 10px;background:transparent;color:inherit;font-size:12px;cursor:pointer';
        warn.appendChild(ack);
      } else if (d && d.stalled) {
        warn.style.display = 'block';
        warn.style.background = '';
        warn.style.color = '';
        warn.innerHTML = '云端还在跑、本地已退出，页面会一直转圈。点这续等：<button data-act="resume" style="margin-left:6px;border:0;border-radius:8px;padding:3px 8px;background:#bf8700;color:#fff;font-size:12px;cursor:pointer">续等</button>';
      } else if (d && (d.status === 'running' || d.status === 'approval')) {
        warn.style.display = 'block';
        warn.style.background = 'rgba(56,139,253,.16)';
        warn.style.color = '#9ecbff';
        warn.textContent = '';
        var runTip = document.createElement('span');
        runTip.textContent = '本会话正在执行（' + String(d.phase || d.status)
          + (d.runId ? ' · run ' + String(d.runId).slice(-6) : '')
          + '）。要中止就点：';
        var stopBtn = document.createElement('button');
        stopBtn.setAttribute('data-act', 'stop');
        stopBtn.textContent = '■ 停止';
        stopBtn.style.cssText = 'margin-left:6px;border:0;border-radius:8px;padding:3px 10px;background:#d1242f;color:#fff;font-size:12px;cursor:pointer';
        warn.appendChild(runTip);
        warn.appendChild(stopBtn);
      } else if (S.attachError) {
        warn.style.display = 'block';
        warn.style.background = '';
        warn.style.color = '';
        warn.textContent = S.attachError;
      } else if (!currentCid()) {
        // 0.1.39：认不出会话必须显眼提示，别让人以为是「新会话」照发
        warn.style.display = 'block';
        warn.style.background = 'rgba(209,36,47,.16)';
        warn.style.color = '#ffb4b4';
        warn.textContent = '';
        var noCid = document.createElement('span');
        noCid.textContent = '没认出当前会话 ID，选一个并锁定（只这次会弹出来）。';
        var locate = document.createElement('button');
        locate.setAttribute('data-act', 'rescan');
        locate.textContent = '定位';
        locate.style.cssText = 'margin-left:6px;border:0;border-radius:8px;padding:3px 10px;background:#bf8700;color:#fff;font-size:12px;cursor:pointer';
        warn.appendChild(noCid);
        warn.appendChild(locate);
      } else if (S.lastError) {
        // 0.1.29：失败就明说，并把重发按钮摆出来，不用去翻后台日志
        warn.style.display = 'block';
        warn.style.background = '';
        warn.style.color = '';
        warn.textContent = '';
        var span = document.createElement('span');
        span.textContent = '这条没发出去：' + S.lastError + ' ';
        var again = document.createElement('button');
        again.setAttribute('data-act', 'retry-send');
        again.textContent = '重发';
        again.style.cssText = 'margin-left:6px;border:0;border-radius:8px;padding:3px 10px;background:#d1242f;color:#fff;font-size:12px;cursor:pointer';
        warn.appendChild(span);
        warn.appendChild(again);
        if (S.forceText) {
          var forceBtn = document.createElement('button');
          forceBtn.setAttribute('data-act', 'force-send');
          forceBtn.textContent = '强制接管';
          forceBtn.style.cssText = 'margin-left:6px;border:0;border-radius:8px;padding:3px 10px;background:#bf8700;color:#fff;font-size:12px;cursor:pointer';
          warn.appendChild(forceBtn);
        }
      } else if (pendingCid) {
        warn.style.display = 'block';
        warn.style.background = 'rgba(56,139,253,.16)';
        warn.style.color = '#9ecbff';
        warn.textContent = '';
        var tip = document.createElement('span');
        tip.textContent = '已发到会话 ' + String(pendingCid).slice(-6) + '（这里不自动跳，免得脚本被刷掉）';
        var open = document.createElement('button');
        open.setAttribute('data-act', 'open-cid');
        open.textContent = '打开';
        open.style.cssText = 'margin-left:6px;border:0;border-radius:8px;padding:3px 10px;background:#1f6feb;color:#fff;font-size:12px;cursor:pointer';
        warn.appendChild(tip);
        warn.appendChild(open);
      } else if (!S.models.length) {
        // 0.1.49：模型清单没拿到时不能只留一句「没拿到」，得能重试，还要说清是哪一步挂了
        warn.style.display = 'block';
        warn.style.background = 'rgba(191,135,0,.14)';
        warn.style.color = '#e3b341';
        warn.textContent = '';
        var mTip = document.createElement('span');
        mTip.textContent = '模型清单没拿到（' + String(S.modelsError || 'CLI 没答上来').slice(0, 120) + '），仍可用「默认」发送';
        var mBtn = document.createElement('button');
        mBtn.setAttribute('data-act', 'models-retry');
        mBtn.textContent = S.modelsLoading ? '查询中…' : '重试';
        mBtn.style.cssText = 'margin-left:6px;border:0;border-radius:8px;padding:3px 10px;background:#bf8700;color:#fff;font-size:12px;cursor:pointer';
        warn.appendChild(mTip);
        warn.appendChild(mBtn);
      } else {
        warn.style.display = 'none';
      }
    }
  }

  // 续等按钮（动态插入，单独挂一次）
  document.addEventListener('click', function (ev) {
    var node = ev.target;
    var act = '';
    while (node && node !== document) {
      if (node.getAttribute && node.getAttribute('data-act')) { act = node.getAttribute('data-act'); break; }
      node = node.parentNode;
    }
    if (act === 'model-menu') {
      S.modelMenuOpen = !S.modelMenuOpen;
      paint();
      ev.stopPropagation();
      return;
    }
    if (act === 'model-opt' && node && node.getAttribute) {
      var picked = node.getAttribute('data-model') || '';
      S.modelMenuOpen = false;
      S.config = S.config || {};
      S.config.model = picked;
      paint();
      act2('/api/web/config', { model: picked }).then(paint);
      ev.stopPropagation();
      return;
    }
    if (act === 'model-reload') {
      loadModels(true);
      ev.stopPropagation();
      return;
    }
    if (S.modelMenuOpen) { S.modelMenuOpen = false; paint(); }
    if (act === 'resume') {
      act2('/api/web/resume', {});
    } else if (act === 'models-retry') {
      loadModels(true);
    }
  }, true);

  // ---------- 轮询 ----------

  var timer = null;
  var slowTick = 0;

  function poll() {
    rpc('/api/web/state').then(function (res) {
      S.data = (res && res.data) || null;
      if (S.data) { S.config = S.data; }
      // 0.1.41：页面会话 ≠ 本地会话时自动接入；本机正在跑别的会话就只提示，不抢
      maybeAttach();
      if (!S.sessions.length) loadSessions();
      if (S.needToken || S.tokenWrong) { S.needToken = false; S.tokenWrong = false; }
      if (S.offline) {
        S.offline = false;
        S.offlineSince = 0;
        toast('本地桥接已连上，接管输入框');
        dockGeometry();
      }
      // 0.1.76：每次轮询都比对脚本与服务版本。旧版脚本挂着不刷新时，
      // 界面会一直是旧行为（如「上次失败」挂 5 分钟），浮条上直接常驻提示。
      var serverVer = String((S.data && S.data.version) || '');
      S.serverVersion = serverVer;
      S.scriptStale = !!(serverVer && SCRIPT_VERSION && serverVer !== SCRIPT_VERSION);
      if (S.scriptStale) S.verWarned = true;
    }).catch(function (err) {
      S.data = null;
      var status = err && err.status;
      if (status === 401 || status === 403) {
        // 0.1.22：token 问题单独一个态，别混成「连不上」，也别抢官方输入框
        S.needToken = true;
        S.tokenWrong = !!token();
        S.offline = false;
        return;
      }
      rotateBase();  // 0.1.21：换一个候选端口再试（8989 ↔ 8765）
      S.needToken = false;
      if (!S.offline) {
        S.offline = true;
        S.offlineSince = Date.now();
      }
    }).finally(function () {
      paint();
      slowTick += 1;
      if (slowTick % 8 === 0) {
        dockGeometry();
        loadSessions();
        // 0.1.49：清单空了（刷新过、或开机那次没答上来）就隔一会儿补一次，不用人点「更多」
        if (!S.models.length && !S.modelsLoading) loadModels();
      }
      // 0.1.49：这里原来是 `if (slowTick % 40 === 0) S.models = [];`——
      // 每 ~48 秒把自己拿到的模型清单清空一次，而补拉又只挂在「更多」上，
      // 于是「加载成功后过一会儿就变成获取不到」。改成软刷新，不清空。
      if (slowTick % 40 === 0) loadModels('soft');
    });
  }

  // 0.1.44：豆包是 SPA，点会话列表不刷新页面，只改 history。
  // 不挂这几个钩子，浮条就得等轮询才知道换了会话——用户会觉得「反应慢」。
  (function hookHistory() {
    try {
      ['pushState', 'replaceState'].forEach(function (name) {
        var orig = history[name];
        if (typeof orig !== 'function') return;
        history[name] = function () {
          var out = orig.apply(this, arguments);
          setTimeout(onLocationChanged, 30);
          return out;
        };
      });
      window.addEventListener('popstate', onLocationChanged);
      window.addEventListener('hashchange', onLocationChanged);
    } catch (e) {}
  })();

  // 0.1.51：手机切后台会把定时器节流到分钟级，30 秒的实例存活窗口一下就过期，
  // 回来点发送会吃 inst-not-live。回到前台立刻 ping 一次（服务端也把窗口放宽到 120 秒）。
  document.addEventListener('visibilitychange', function () {
    if (!document.hidden) { try { poll(); } catch (e) {} }
  });

  function boot() {
    if (!document.body) { setTimeout(boot, 300); return; }
    build();
    paint();
    // 0.1.49：实测模型下拉要等点了「更多」才有内容——loadModels 以前只挂在抽屉展开里。
    // 模型这一格一直在主行露着，所以启动时就得问一次，别等人点开抽屉。
    loadModels();
    toast('桥接脚本 ' + SCRIPT_VERSION + ' 已注入');
    try { console.info('[doubao-bridge] version ' + SCRIPT_VERSION); } catch (e) {}
    poll();
    if (!timer) timer = setInterval(poll, 1200);
    window.addEventListener('resize', function () { setTimeout(dockGeometry, 60); });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
