/* headless 페이지 환경 — 브라우저 없이 index.html 의 스크립트를 그대로 돌리기 위한 최소 DOM/타이머 대역.
 *
 * app.js 는 캔버스에 그리기만 하고, 게임 로직은 duel.js 와 서버(app.py)가 나눠 갖는다.
 * 그래서 여기서는 DOM 요소·캔버스 컨텍스트·타이머·localStorage·fetch 만 흉내 내면
 * 진짜 페이지 코드가 그대로 돌아간다. fetch 는 __http(동기, 파이썬이 실제 API 호출)로
 * 연결하고 Promise 대신 동기 thenable 을 돌려줘 이벤트 루프 없이도 순서가 맞는다.
 */
var __env = { els: {}, listeners: {}, timers: [], nextTimer: 1, raf: [] };
var __errors = [];

/* ---------------------------------------------------------------- 타이머 */
function setTimeout(fn, ms) {
  var id = __env.nextTimer++;
  __env.timers.push({ id: id, at: Date.now() + (ms || 0), fn: fn, every: 0 });
  return id;
}
function clearTimeout(id) {
  __env.timers = __env.timers.filter(function (t) { return t.id !== id; });
}
function setInterval(fn, ms) {
  var id = __env.nextTimer++;
  __env.timers.push({ id: id, at: Date.now() + (ms || 1), fn: fn, every: Math.max(1, ms || 1) });
  return id;
}
function clearInterval(id) { clearTimeout(id); }

function fireDue() {
  var guard = 0;
  for (;;) {
    if (guard++ > 400) return;
    var now = Date.now(), due = null;
    for (var i = 0; i < __env.timers.length; i++) {
      if (__env.timers[i].at <= now) { due = __env.timers[i]; break; }
    }
    if (!due) return;
    if (due.every) {
      due.at = now + due.every;
    } else {
      __env.timers = __env.timers.filter(function (t) { return t.id !== due.id; });
    }
    try { due.fn(); } catch (e) { __errors.push('timer: ' + (e && e.stack ? e.stack : e)); }
  }
}

function pump(ms) {
  var end = Date.now() + ms;
  while (Date.now() < end) {
    fireDue();
    if (Date.now() - __lastFrame >= 16) {
      __lastFrame = Date.now();
      try { __frames(1); } catch (e) { __errors.push('raf: ' + (e && e.stack ? e.stack : e)); }
    }
    __sleep(4);
  }
  fireDue();
}
var __lastFrame = 0;

/* ---------------------------------------------------------------- thenable */
function thenable(value, isErr) {
  var node = { v: value, e: !!isErr };
  node.then = function (fn) {
    if (node.e) return node;
    try {
      var r = fn(node.v);
      return (r && r.then) ? r : thenable(r);
    } catch (err) {
      return thenable(err, true);
    }
  };
  node.catch = function (fn) {
    if (!node.e) return node;
    try { fn(node.v); } catch (err) { return thenable(err, true); }
    return thenable(null);
  };
  return node;
}

/* ---------------------------------------------------------------- 요소 */
function makeClassList() {
  return {
    add: function () {}, remove: function () {}, toggle: function () {}, contains: function () { return false; }
  };
}

function makeCtx() {
  var target = {
    canvas: { width: 200, height: 300 },
    createLinearGradient: function () { return { addColorStop: function () {} }; },
    createRadialGradient: function () { return { addColorStop: function () {} }; },
    createPattern: function () { return {}; },
    measureText: function () { return { width: 12 }; },
    getImageData: function () { return { data: [] }; }
  };
  return new Proxy(target, {
    get: function (t, k) {
      if (k in t) return t[k];
      return function () { return undefined; };
    },
    set: function (t, k, v) { t[k] = v; return true; }
  });
}

function makeEl(id) {
  var el = {
    id: id || '',
    tagName: 'DIV',
    hidden: false,
    disabled: false,
    textContent: '',
    innerHTML: '',
    value: '',
    className: '',
    checked: false,
    width: 200,
    height: 300,
    offsetWidth: 200,
    offsetHeight: 300,
    clientWidth: 200,
    clientHeight: 300,
    children: [],
    dataset: {},
    classList: makeClassList(),
    addEventListener: function (type, fn) {
      var key = (id || '') + ':' + type;
      (__env.listeners[key] = __env.listeners[key] || []).push(fn);
    },
    removeEventListener: function () {},
    appendChild: function (c) { this.children.push(c); return c; },
    removeChild: function () {},
    querySelector: function (sel) {
      this.__q = this.__q || {};
      if (!this.__q[sel]) this.__q[sel] = makeEl((id || '') + '>' + sel);
      return this.__q[sel];
    },
    querySelectorAll: function () { return []; },
    closest: function () { return null; },
    getAttribute: function () { return null; },
    setAttribute: function () {},
    removeAttribute: function () {},
    focus: function () {},
    blur: function () {},
    play: function () { return { catch: function () {} }; },
    pause: function () {},
    load: function () {},
    getContext: function () { return makeCtx(); },
    getBoundingClientRect: function () { return { left: 0, top: 0, width: 200, height: 300 }; }
  };
  el.style = new Proxy({}, {
    get: function (t, k) { if (k === 'setProperty') return function () {}; return t[k] === undefined ? '' : t[k]; },
    set: function (t, k, v) { t[k] = v; return true; }
  });
  el.parentElement = { clientWidth: 62, clientHeight: 300, style: el.style };
  return el;
}

/* ---------------------------------------------------------------- document / window */
var __docListeners = {};
var document = {
  readyState: 'complete',
  hidden: false,
  body: { classList: makeClassList(), style: {}, appendChild: function () {} },
  documentElement: { classList: makeClassList(), style: {} },
  getElementById: function (id) {
    if (!__env.els[id]) __env.els[id] = makeEl(id);
    return __env.els[id];
  },
  querySelector: function () { return null; },
  querySelectorAll: function () { return []; },
  createElement: function (tag) {
    var el = makeEl('new-' + tag);
    el.tagName = String(tag).toUpperCase();
    return el;
  },
  addEventListener: function (type, fn) { (__docListeners[type] = __docListeners[type] || []).push(fn); },
  removeEventListener: function () {}
};

var __winListeners = {};
var window = this;
window.document = document;
window.innerWidth = 390;
window.innerHeight = 844;
window.devicePixelRatio = 2;
window.addEventListener = function (type, fn) { (__winListeners[type] = __winListeners[type] || []).push(fn); };
window.removeEventListener = function () {};
window.requestAnimationFrame = function (fn) { __env.raf.push(fn); return __env.raf.length; };
window.cancelAnimationFrame = function () {};
window.performance = { now: function () { return Date.now(); } };
window.navigator = { userAgent: 'headless-harness', language: 'ko-KR' };
window.localStorage = {
  store: {},
  getItem: function (k) { return Object.prototype.hasOwnProperty.call(this.store, k) ? this.store[k] : null; },
  setItem: function (k, v) { this.store[k] = String(v); },
  removeItem: function (k) { delete this.store[k]; }
};
window.Audio = function (src) {
  this.src = src;
  this.muted = false;
  this.volume = 1;
  this.currentTime = 0;
  this.preload = '';
  this.paused = true;
  this.ended = true;
  this.play = function () { this.paused = false; return { catch: function () {} }; };
  this.pause = function () { this.paused = true; };
};

window.fetch = function (url, opt) {
  opt = opt || {};
  var method = String(opt.method || 'GET').toUpperCase();
  var body = opt.body === undefined || opt.body === null ? '' : String(opt.body);
  var raw;
  try {
    raw = __http(method, String(url), body);
  } catch (e) {
    return thenable(new Error('network: ' + e), true);
  }
  var json;
  try { json = JSON.parse(raw); } catch (e) { return thenable(new Error('bad json'), true); }
  return thenable({ ok: true, status: 200, json: function () { return thenable(json); } });
};

/* ---------------------------------------------------------------- 테스트 도구 */
function __scan() {
  var html = String((__env.els['overlay'] && __env.els['overlay'].innerHTML) || '');
  var re = /id="([A-Za-z0-9_-]+)"/g, m;
  while ((m = re.exec(html))) {
    if (!__env.els[m[1]]) __env.els[m[1]] = makeEl(m[1]);
  }
  return html;
}

function __overlay() { return String((__env.els['overlay'] && __env.els['overlay'].innerHTML) || ''); }

function __fire(key, event) {
  var list = __env.listeners[key] || [];
  for (var i = 0; i < list.length; i++) {
    try { list[i](event); } catch (e) { __errors.push(key + ': ' + (e && e.stack ? e.stack : e)); }
  }
  return list.length;
}

/* 오버레이 카드의 data-bcmd 버튼 누르기 (duel.js 위임 리스너) */
function __bcmd(cmd) {
  __scan();
  var html = __overlay();
  if (html.indexOf('data-bcmd="' + cmd + '"') < 0) return 'missing';
  var fake = {
    target: {
      closest: function (sel) {
        if (sel !== '[data-bcmd]') return null;
        return { getAttribute: function (n) { return n === 'data-bcmd' ? cmd : null; } };
      }
    }
  };
  var n = __fire('overlay:click', fake);
  return n ? 'ok' : 'no-listener';
}

/* app.js 카드의 data-cmd 버튼 누르기 (메뉴·일시정지) */
function __dcmd(cmd) {
  var fake = {
    target: {
      closest: function (sel) {
        if (sel !== '[data-cmd]') return null;
        return { getAttribute: function (n) { return n === 'data-cmd' ? cmd : null; } };
      }
    }
  };
  var n = __fire('overlay:click', fake);
  return n ? 'ok' : 'no-listener';
}

function __fill(id, value) {
  __scan();
  var el = document.getElementById(id);
  el.value = String(value);
  var list = __env.listeners[(id || '') + ':input'] || [];
  for (var i = 0; i < list.length; i++) list[i]({ target: el });
  return 'ok';
}

function __text(id) { __scan(); return String(document.getElementById(id).textContent || ''); }
function __qtext(id, sel) {
  __scan();
  var el = document.getElementById(id).querySelector(sel);
  return el ? String(el.textContent || '') : '';
}
function __click(id) { return __fire((id || '') + ':click', { target: makeEl(id), preventDefault: function () {} }); }

/* 포인터 입력 — 보드의 스와이프 핸들러로 (실제 손가락과 같은 길) */
function __pointer(id, type, x, y) {
  var list = __env.listeners[(id || '') + ':pointer' + type] || [];
  var ev = {
    clientX: x, clientY: y, pointerId: 1, isPrimary: true,
    preventDefault: function () {}, stopPropagation: function () {}
  };
  for (var i = 0; i < list.length; i++) {
    try { list[i](ev); } catch (e) { __errors.push('pointer ' + type + ': ' + (e && e.stack ? e.stack : e)); }
  }
  return list.length;
}
function __hidden(id) { __scan(); return !!document.getElementById(id).hidden; }
function __frames(n) {
  for (var i = 0; i < (n || 1); i++) {
    var q = __env.raf.slice();
    __env.raf = [];
    for (var j = 0; j < q.length; j++) {
      try { q[j](Date.now()); } catch (e) { __errors.push('raf: ' + (e && e.stack ? e.stack : e)); }
    }
  }
  return __env.raf.length;
}
function __errorsText() { return JSON.stringify(__errors); }
function __errorsClear() { __errors = []; }

/* 키보드 입력 — app.js 의 window keydown 리스너로 (실제 조작과 같은 길) */
function __key(key) {
  var list = __winListeners['keydown'] || [];
  var ev = { key: key, preventDefault: function () {}, stopPropagation: function () {} };
  for (var i = 0; i < list.length; i++) {
    try { list[i](ev); } catch (e) { __errors.push('key ' + key + ': ' + (e && e.stack ? e.stack : e)); }
  }
  return list.length;
}
