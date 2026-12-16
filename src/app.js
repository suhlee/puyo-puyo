/*!
 * app.js — 뿌요뿌요 화면·입력·사운드·AI 대전
 * 규칙은 puyo-core.js, 여기서는 그리기와 진행만 담당한다.
 */
(function () {
  'use strict';

  var C = window.PuyoCore;
  var COLS = C.COLS, ROWS = C.ROWS, OJAMA = C.OJAMA;
  var $ = function (id) { return document.getElementById(id); };
  // 피클 대전 모듈(duel.js) — 이 파일이 다 읽힌 뒤에 붙는다. 없으면 혼자 하기/AI 대전만.
  function battle() { return window.PuyoBattle || null; }

  /* -------------------------------------------------------------- palette */
  var PALETTE = [
    { light: '#ffd3db', mid: '#ff5f76', deep: '#b7153a', rim: 'rgba(110,0,25,.38)' }, /* 빨강 */
    { light: '#bcffd2', mid: '#3fd875', deep: '#0d7f3f', rim: 'rgba(0,70,30,.35)' },  /* 초록 */
    { light: '#c9e8ff', mid: '#48a6ff', deep: '#0f4fc4', rim: 'rgba(0,40,110,.35)' },  /* 파랑 */
    { light: '#fff4bb', mid: '#ffcb2e', deep: '#c18400', rim: 'rgba(110,65,0,.32)' },  /* 노랑 */
    { light: '#e6d2ff', mid: '#ae67ff', deep: '#6316b8', rim: 'rgba(55,0,105,.35)' }   /* 보라 */
  ];
  var OJAMA_PAL = { light: '#d3dce8', mid: '#8b98ac', deep: '#3f4a5c', rim: 'rgba(15,25,45,.45)' };

  // 낙하 속도 — 난이도 조절. 레벨이 오를수록 여기서 한 번 더 빨라진다.
  var SPEEDS = {
    slow: { label: '느림', sub: '아이와 천천히', factor: 1.38, min: 170, max: 1150 },
    normal: { label: '보통', sub: '기본 속도', factor: 1.0, min: 130, max: 800 },
    fast: { label: '빠름', sub: '숙련자용', factor: 0.66, min: 85, max: 640 }
  };

  /* ------------------------------------------------------------------ DOM */
  var boardCanvas = $('board');
  var nextCanvas = $('nextCanvas');
  var nextCanvas2 = $('nextCanvas2');
  var aiCanvas = $('aiCanvas');
  var overlay = $('overlay');
  var boardWrap = $('boardWrap');
  var bg = boardCanvas.getContext('2d');
  var ng = nextCanvas.getContext('2d');
  var ng2 = nextCanvas2.getContext('2d');
  var ag = aiCanvas.getContext('2d');

  /* ---------------------------------------------------------------- state */
  var S = {
    phase: 'menu',
    mode: 'solo',
    colorCount: 4,
    difficulty: 'easy',
    speed: 'normal',
    ojamaOn: true,          // AI 대전에서 방해뿌요 주고받기 (내 설정)
    battleOjama: true,      // 지금 하고 있는 피클 대전 방의 규칙 (방장이 정한다)
    battleColors: null,     // 피클 대전 방의 색상 수 (null 이면 내 설정)
    battleSpeed: null,      // 피클 대전 방의 낙하 속도 (null 이면 내 설정)
    board: null,
    pair: null,
    queue: [],
    rng: C.makeRng(2026),
    score: 0,
    chainBest: 0,
    level: 1,
    placed: 0,
    pending: 0,
    ai: null,
    cell: 40,
    nextCell: 16,
    nextD1: 30,
    nextD2: 20,
    aiCell: 8,
    time: 0,
    last: 0,
    dropAccum: 0,
    lockAccum: 0,
    pairY: 0,
    softHeld: false,
    anim: null,
    turn: null,
    fx: { falls: [], pops: [], particles: [], flashes: [], squash: [] },
    best: 0,
    dpr: 1,
    pad: 10,
    newRecord: false,
    result: null,
    aiFlash: 0
  };

  try { S.best = parseInt(localStorage.getItem('puyo.best') || '0', 10) || 0; } catch (e) { S.best = 0; }

  /* 설정(색상 수·속도·AI 난이도·방해뿌요)은 기기에 저장해 다음 실행에도 그대로 쓴다 */
  function saveSetting(key, value) {
    try { localStorage.setItem(key, String(value)); } catch (e) {}
  }

  function loadSettings() {
    var colors = 0, speed = '', diff = '', ojama = null;
    try {
      colors = parseInt(localStorage.getItem('puyo.colors') || '', 10);
      speed = localStorage.getItem('puyo.speed') || '';
      diff = localStorage.getItem('puyo.difficulty') || '';
      ojama = localStorage.getItem('puyo.ojama');
    } catch (e) {}
    S.colorCount = colors === 5 ? 5 : 4;
    S.speed = SPEEDS[speed] ? speed : 'normal';
    S.difficulty = (diff === 'normal' || diff === 'hard') ? diff : 'easy';
    S.ojamaOn = ojama === null ? true : ojama === '1';
  }

  loadSettings();

  var SPRITES = {};
  var FACES = {};

  /* --------------------------------------------------------------- helpers */
  function readPref(key, fallback) {
    try {
      var v = localStorage.getItem(key);
      return v === null ? fallback : v === '1';
    } catch (e) { return fallback; }
  }
  function writePref(key, on) {
    try { localStorage.setItem(key, on ? '1' : '0'); } catch (e) {}
  }
  function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }
  function now() { return S.time; }

  /* ---------------------------------------------------------------- sound */
  var Sound = {
    ready: false,
    bgmOn: readPref('puyo.bgm', true),
    sfxOn: readPref('puyo.sfx', true),
    bgmEl: null,
    pools: {},
    names: ['rotate', 'drop', 'chain1', 'chain2', 'chain3', 'chain4', 'ojama', 'gameover'],
    init: function () {
      var self = this;
      this.bgmEl = $('bgm');
      this.bgmEl.volume = 0.55;
      this.names.forEach(function (n) {
        var pool = [];
        for (var i = 0; i < 2; i++) {
          var a = new Audio('sounds/' + n + '.mp3');
          a.preload = 'auto';
          a.volume = 0.6;
          pool.push(a);
        }
        self.pools[n] = pool;
      });
      this.syncUI();
    },
    // iPhone: 첫 탭에서 모든 오디오를 한 번 재생해야 이후에 소리가 난다
    unlock: function () {
      if (this.ready) return;
      this.ready = true;
      var self = this;
      // 효과음: 제스처 안에서 무음으로 재생 → 잠금 해제
      this.names.forEach(function (n) {
        self.pools[n].forEach(function (a) {
          try {
            a.muted = true;
            var p = a.play();
            if (p && p.catch) p.catch(function () {});
          } catch (e) {}
        });
      });
      // BGM: 제스처 안에서 바로 재생(iOS 는 제스처 밖 재생을 막는다)
      if (this.bgmOn) {
        try {
          this.bgmEl.muted = false;
          var pb = this.bgmEl.play();
          if (pb && pb.catch) pb.catch(function () {});
        } catch (e) {}
      }
      window.setTimeout(function () {
        self.names.forEach(function (n) {
          self.pools[n].forEach(function (a) {
            try { a.pause(); a.currentTime = 0; a.muted = false; } catch (e) {}
          });
        });
      }, 130);
    },
    playBGM: function () {
      if (!this.bgmOn) return;
      try {
        this.bgmEl.muted = false;
        var p = this.bgmEl.play();
        if (p && p.catch) p.catch(function () {});
      } catch (e) {}
    },
    stopBGM: function () { try { this.bgmEl.pause(); } catch (e) {} },
    play: function (name) {
      if (!this.sfxOn || !this.ready) return;
      var pool = this.pools[name];
      if (!pool) return;
      var a = pool[0];
      for (var i = 0; i < pool.length; i++) {
        if (pool[i].paused || pool[i].ended) { a = pool[i]; break; }
      }
      try {
        a.currentTime = 0;
        a.muted = false;
        a.volume = name === 'gameover' ? 0.5 : 0.62;
        var p = a.play();
        if (p && p.catch) p.catch(function () {});
      } catch (e) {}
    },
    setBGM: function (on) {
      this.bgmOn = on;
      writePref('puyo.bgm', on);
      if (on) this.playBGM(); else this.stopBGM();
      this.syncUI();
    },
    setSFX: function (on) {
      this.sfxOn = on;
      writePref('puyo.sfx', on);
      if (on) this.play('rotate');
      this.syncUI();
    },
    syncUI: function () {
      var b = $('btn-bgm'), s = $('btn-sfx');
      b.setAttribute('aria-pressed', this.bgmOn ? 'true' : 'false');
      b.querySelector('span').textContent = this.bgmOn ? 'ON' : 'OFF';
      s.setAttribute('aria-pressed', this.sfxOn ? 'true' : 'false');
      s.querySelector('span').textContent = this.sfxOn ? 'ON' : 'OFF';
    }
  };

  /* --------------------------------------------------------------- sizing */
  function sizeCanvas(cv, w, h) {
    var dpr = Math.min(window.devicePixelRatio || 1, 3);
    cv.style.width = w + 'px';
    cv.style.height = h + 'px';
    cv.width = Math.round(w * dpr);
    cv.height = Math.round(h * dpr);
    var g = cv.getContext('2d');
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    return g;
  }

  function fitAll() {
    var wAvail = boardWrap.clientWidth;
    var hAvail = boardWrap.clientHeight;
    if (wAvail < 40 || hAvail < 40) return;
    // 보드 둘레에 트레이(케이스) 여백을 두고, 그 안에 칸을 맞춘다
    var guess = Math.floor(Math.min(wAvail / COLS, hAvail / ROWS));
    var pad = clamp(Math.round(guess * 0.42), 8, 22);
    var cell = Math.floor(Math.min((wAvail - pad * 2) / COLS, (hAvail - pad * 2) / ROWS));
    cell = clamp(cell, 16, 62);
    pad = clamp(Math.round(cell * 0.42), 8, 22);
    cell = clamp(Math.floor(Math.min((wAvail - pad * 2) / COLS, (hAvail - pad * 2) / ROWS)), 16, 62);
    S.dpr = Math.min(window.devicePixelRatio || 1, 3);
    if (cell !== S.cell || pad !== S.pad) {
      S.cell = cell;
      S.pad = pad;
      SPRITES = {};
      FACES = {};
      TRAY.key = '';
    }
    sizeCanvas(boardCanvas, COLS * S.cell + S.pad * 2, ROWS * S.cell + S.pad * 2);
    // 케이스 라운드와 CSS 클립을 맞춘다(모서리가 잘리지 않게)
    var bw = COLS * S.cell + S.pad * 2, bh = ROWS * S.cell + S.pad * 2;
    S.trayR = Math.round(Math.min(bw, bh) * 0.075 + S.pad * 0.8);
    boardCanvas.style.borderRadius = S.trayR + 'px';
    bg = boardCanvas.getContext('2d');

    var railW = Math.max(30, nextCanvas.parentElement.clientWidth - 10);
    var d1 = clamp(Math.floor(railW), 12, Math.floor(S.cell * 0.96));
    var d2 = clamp(Math.round(d1 * 0.7), 9, 40);
    S.nextD1 = d1;
    S.nextD2 = d2;
    if (d1 !== S.nextCell) { S.nextCell = d1; SPRITES = {}; FACES = {}; }
    ng = sizeCanvas(nextCanvas, Math.round(d1), Math.round(d1 * 2));
    ng2 = sizeCanvas(nextCanvas2, Math.round(d2), Math.round(d2 * 2));

    if (S.mode === 'vs' || S.mode === 'remote') {
      var aiW = Math.max(34, aiCanvas.parentElement.clientWidth - 10);
      var aCell = clamp(Math.floor(aiW / COLS), 5, S.mode === 'remote' ? 15 : 12);
      S.aiCell = aCell;
      ag = sizeCanvas(aiCanvas, aCell * COLS, aCell * 12);
    }
  }

  /* -------------------------------------------------------------- sprites */
  function rgba(hex, a) {
    var h = String(hex).replace('#', '');
    if (h.length === 3) h = h.charAt(0) + h.charAt(0) + h.charAt(1) + h.charAt(1) + h.charAt(2) + h.charAt(2);
    var n = parseInt(h, 16);
    return 'rgba(' + ((n >> 16) & 255) + ',' + ((n >> 8) & 255) + ',' + (n & 255) + ',' + a + ')';
  }

  // 스프라이트에 딸린 여유 공간(접촉 그림자·헤일로가 번질 자리)
  var SPRITE_PAD = 1.3;
  var PUYO_R = 0.44;   // 뿌요 반지름(칸 대비)

  /* 뿌요 실루엣 — 위는 좁고 둥글게, 아래는 넓게 퍼지는 물방울/슬라임.
     반지름을 각도에 따라 늘리고 줄여 만든 한 붓 곡선이라 어느 크기에서도 매끈하다. */
  function puyoPath(g, r) {
    var N = 72;
    g.beginPath();
    for (var i = 0; i <= N; i++) {
      var ph = (i / N) * Math.PI * 2;
      var ct = Math.cos(ph), st = Math.sin(ph);
      // 위(ct=1)는 0.63배로 좁아지고 아래(ct=-1)는 1.27배로 퍼진다
      var taper = 1 - 0.32 * ct - 0.05 * Math.cos(2 * ph);
      var x = r * st * taper;
      var y = -r * ct * (1 - 0.05 * ct * ct);
      if (i === 0) g.moveTo(x, y); else g.lineTo(x, y);
    }
    g.closePath();
  }

  // 방해뿌요는 돌(공) 그대로, 젤리 뿌요만 물방울 모양
  function bodyPath(g, r, key) {
    if (key === 'ojama') {
      g.beginPath();
      g.arc(0, 0, r, 0, Math.PI * 2);
      return;
    }
    puyoPath(g, r);
  }

  // 3D 젤리 구: 구형 음영 → 아래 그늘 → 바운스 빛 → 깊은 스페큘러 → 보조 림 라이트 → 유리 두께
  // 색·크기별로 한 번만 그려 캐시하고 매 프레임 drawImage 로 찍는다.
  function sprite(colorKey, size) {
    var key = colorKey + '@' + size;
    if (SPRITES[key]) return SPRITES[key];
    var box = size * SPRITE_PAD;
    var cv = document.createElement('canvas');
    var ss = Math.max(16, Math.round(box * 2));
    cv.width = ss;
    cv.height = ss;
    var g = cv.getContext('2d');
    g.scale(ss / box, ss / box);
    var r = size * PUYO_R;                   // 뿌요 반지름
    var pal = colorKey === 'ojama' ? OJAMA_PAL : PALETTE[colorKey];
    g.translate(box / 2, box / 2);

    // 1) 받침 그림자 — 살짝 오른쪽 아래로 기운 방향 그림자
    g.save();
    g.translate(r * 0.12, r * 0.92);
    g.beginPath();
    g.ellipse(0, 0, r * 1.04, r * 0.36, 0, 0, Math.PI * 2);
    var contact = g.createRadialGradient(0, 0, r * 0.04, 0, 0, r * 1.05);
    contact.addColorStop(0, 'rgba(4,0,12,.46)');
    contact.addColorStop(0.55, 'rgba(4,0,12,.20)');
    contact.addColorStop(1, 'rgba(4,0,12,0)');
    g.fillStyle = contact;
    g.fill();
    g.restore();

    // 2) 헤일로 — 색이 공기 중으로 번지는 느낌
    var halo = g.createRadialGradient(0, 0, r * 0.86, 0, 0, r * 1.3);
    halo.addColorStop(0, rgba(pal.mid, 0.22));
    halo.addColorStop(0.62, rgba(pal.mid, 0.07));
    halo.addColorStop(1, rgba(pal.mid, 0));
    g.beginPath();
    g.arc(0, 0, r * 1.3, 0, Math.PI * 2);
    g.fillStyle = halo;
    g.fill();

    // 3) 본체 — 왼쪽 위 광원의 구형 그라데이션
    var body = g.createRadialGradient(-r * 0.38, -r * 0.46, r * 0.05, r * 0.06, r * 0.1, r * 1.06);
    body.addColorStop(0, pal.light);
    body.addColorStop(0.32, pal.mid);
    body.addColorStop(0.76, pal.deep);
    body.addColorStop(1, pal.deep);
    bodyPath(g, r, colorKey);
    g.fillStyle = body;
    g.fill();

    // 아래 레이어는 몸통 안쪽에만 그린다
    g.save();
    bodyPath(g, r, colorKey);
    g.clip();

    // 4) 아래쪽 터미네이터(구체 그늘)
    var term = g.createLinearGradient(0, -r * 0.1, 0, r);
    term.addColorStop(0, 'rgba(8,0,18,0)');
    term.addColorStop(0.7, 'rgba(8,0,18,.16)');
    term.addColorStop(1, 'rgba(8,0,18,.34)');
    g.fillStyle = term;
    g.fillRect(-r * 1.25, -r * 1.25, r * 2.5, r * 2.5);

    // 5) 아래에서 되비치는 빛(바운스 리플렉션)
    var bounce = g.createRadialGradient(0, r * 0.98, r * 0.03, 0, r * 0.68, r * 0.94);
    bounce.addColorStop(0, rgba(pal.light, 0.55));
    bounce.addColorStop(0.4, rgba(pal.mid, 0.2));
    bounce.addColorStop(1, rgba(pal.mid, 0));
    g.fillStyle = bounce;
    g.fillRect(-r * 1.25, -r * 1.25, r * 2.5, r * 2.5);

    // 6) 테두리 안쪽 두께 그림자
    var innerShade = g.createRadialGradient(0, 0, r * 0.5, 0, 0, r);
    innerShade.addColorStop(0, 'rgba(0,0,0,0)');
    innerShade.addColorStop(0.8, 'rgba(0,0,0,.06)');
    innerShade.addColorStop(1, 'rgba(0,0,0,.36)');
    g.fillStyle = innerShade;
    g.fillRect(-r * 1.25, -r * 1.25, r * 2.5, r * 2.5);

    if (colorKey === 'ojama') {
      // 방해뿌요: 금 간 돌 — 광택은 줄이고 결만 남긴다
      var dust = g.createRadialGradient(-r * 0.3, -r * 0.4, r * 0.05, -r * 0.2, -r * 0.3, r * 0.9);
      dust.addColorStop(0, 'rgba(255,255,255,.28)');
      dust.addColorStop(0.6, 'rgba(255,255,255,.05)');
      dust.addColorStop(1, 'rgba(255,255,255,0)');
      g.fillStyle = dust;
      g.fillRect(-r * 1.25, -r * 1.25, r * 2.5, r * 2.5);
      g.strokeStyle = 'rgba(18,24,36,.5)';
      g.lineWidth = Math.max(1, r * 0.07);
      g.lineCap = 'round';
      g.beginPath();
      g.moveTo(-r * 0.15, -r * 0.75);
      g.lineTo(r * 0.05, -r * 0.45);
      g.lineTo(-r * 0.1, -r * 0.2);
      g.stroke();
      g.beginPath();
      g.moveTo(r * 0.55, r * 0.1);
      g.lineTo(r * 0.32, r * 0.35);
      g.stroke();
      g.beginPath();
      g.moveTo(-r * 0.6, r * 0.15);
      g.lineTo(-r * 0.42, r * 0.3);
      g.stroke();
      // 이빨
      g.fillStyle = 'rgba(255,255,255,.72)';
      g.beginPath();
      g.moveTo(-r * 0.3, r * 0.42);
      g.lineTo(-r * 0.12, r * 0.42);
      g.lineTo(-r * 0.21, r * 0.62);
      g.closePath();
      g.fill();
      g.beginPath();
      g.moveTo(r * 0.14, r * 0.42);
      g.lineTo(r * 0.3, r * 0.42);
      g.lineTo(r * 0.22, r * 0.58);
      g.closePath();
      g.fill();
    } else {
      // 7) 큰 스페큘러 하이라이트(촉촉한 젤리)
      g.save();
      g.translate(-r * 0.33, -r * 0.43);
      g.rotate(-0.5);
      g.scale(1, 0.68);
      var spec = g.createRadialGradient(0, 0, 0, 0, 0, r * 0.46);
      spec.addColorStop(0, 'rgba(255,255,255,.95)');
      spec.addColorStop(0.42, 'rgba(255,255,255,.44)');
      spec.addColorStop(1, 'rgba(255,255,255,0)');
      g.beginPath();
      g.arc(0, 0, r * 0.46, 0, Math.PI * 2);
      g.fillStyle = spec;
      g.fill();
      g.restore();

      // 쨍한 작은 반사
      g.save();
      g.translate(-r * 0.4, -r * 0.22);
      g.rotate(-0.4);
      g.scale(1, 0.72);
      var dot = g.createRadialGradient(0, 0, 0, 0, 0, r * 0.15);
      dot.addColorStop(0, 'rgba(255,255,255,.98)');
      dot.addColorStop(0.5, 'rgba(255,255,255,.5)');
      dot.addColorStop(1, 'rgba(255,255,255,0)');
      g.beginPath();
      g.arc(0, 0, r * 0.15, 0, Math.PI * 2);
      g.fillStyle = dot;
      g.fill();
      g.restore();
    }
    g.restore();   // clip 해제

    // 8) 유리 두께 — 위는 밝고 아래로 갈수록 잦아드는 겉테두리
    bodyPath(g, r * 0.945, colorKey);
    var glass = g.createLinearGradient(0, -r, r * 0.3, r);
    if (colorKey === 'ojama') {
      glass.addColorStop(0, 'rgba(255,255,255,.2)');
      glass.addColorStop(1, 'rgba(255,255,255,.05)');
    } else {
      glass.addColorStop(0, 'rgba(255,255,255,.62)');
      glass.addColorStop(0.42, 'rgba(255,255,255,.16)');
      glass.addColorStop(1, 'rgba(255,255,255,.04)');
    }
    g.strokeStyle = glass;
    g.lineWidth = Math.max(0.8, r * 0.06);
    g.lineCap = 'round';
    g.stroke();

    // 9) 보조 림 라이트 — 오른쪽 아래에서 스치는 빛
    bodyPath(g, r * 0.9, colorKey);
    var rimGrad = g.createLinearGradient(r * 0.9, r * 0.9, -r * 0.2, -r * 0.2);
    rimGrad.addColorStop(0, rgba(pal.light, colorKey === 'ojama' ? 0.3 : 0.66));
    rimGrad.addColorStop(0.55, rgba(pal.light, 0.16));
    rimGrad.addColorStop(1, rgba(pal.light, 0));
    g.strokeStyle = rimGrad;
    g.lineWidth = Math.max(0.8, r * 0.07);
    g.stroke();

    // 10) 겉선으로 젤리 두께를 마무리한다
    bodyPath(g, r * 0.985, colorKey);
    g.lineWidth = Math.max(0.8, r * 0.055);
    g.strokeStyle = pal.rim;
    g.stroke();

    SPRITES[key] = cv;
    return cv;
  }

  function eyeLook(board, r, c, color) {
    var sx = 0, sy = 0, n = 0;
    var dirs = [[-1, 0], [1, 0], [0, -1], [0, 1]];
    for (var i = 0; i < dirs.length; i++) {
      var rr = r + dirs[i][0], cc = c + dirs[i][1];
      if (rr < 0 || rr >= ROWS || cc < 0 || cc >= COLS) continue;
      if (board[rr][cc] === color) { sx += dirs[i][1]; sy += dirs[i][0]; n++; }
    }
    if (!n) return { x: 0, y: 0 };
    return { x: clamp(sx / n, -1, 1) * 0.5, y: clamp(sy / n, -1, 1) * 0.5 };
  }

  /* 얼굴 — 색마다 다른 클래식 아케이드 표정
     0 빨강: 부릅뜬 눈썹 + 크고 또렷한 눈, 힘찬 미소
     1 초록: 활짝 웃는 큰 눈 + 크게 벌린 입
     2 파랑: 반쯤 감긴 졸린 눈 + 새침한 입
     3 노랑: 웃어서 접힌 눈(^^) + 반짝이 + 큰 웃음
     4 보라: 치켜올린 눈썹 + 별 반짝 눈 + 씨익 웃음 */
  var FACE = [
    { ew: 0.250, eh: 0.300, lid: 0.00, pupil: 0.66, brow: 'angry', mouth: 'grin', blush: 0 },
    { ew: 0.265, eh: 0.325, lid: 0.04, pupil: 0.60, brow: null, mouth: 'open', blush: 1 },
    { ew: 0.240, eh: 0.250, lid: 0.44, pupil: 0.58, brow: null, mouth: 'calm', blush: 0 },
    { ew: 0.250, eh: 0.300, lid: 0.00, pupil: 0.60, brow: null, mouth: 'open', blush: 1, squint: 1, sparkle: 1, stars: 1 },
    { ew: 0.245, eh: 0.295, lid: 0.16, pupil: 0.64, brow: 'sly', mouth: 'smirk', blush: 0, sparkle: 1 }
  ];

  /* 얼굴 그라데이션은 색·크기마다 한 번만 만들어 재사용한다.
     매 프레임 새로 만들면 뿌요 60개 × 눈 2개로 부담이 커진다(실측 56→41fps).
     눈 안쪽 그라데이션은 단위 원 좌표로 만들어 두고, 눈 크기만큼 scale 해서 쓴다. */
  function faceKit(g, color, size) {
    var cache = g.__faceKit || (g.__faceKit = {});
    var key = color + '|' + size;
    var k = cache[key];
    if (k) return k;
    var r = size * PUYO_R;
    var f = FACE[color] || FACE[0];
    var pal = PALETTE[color] || PALETTE[0];

    var white = g.createRadialGradient(-0.35, -0.45, 0.08, 0, 0, 1.15);
    white.addColorStop(0, '#ffffff');
    white.addColorStop(0.68, '#f4f8ff');
    white.addColorStop(1, '#c6d2e6');

    var pupil = g.createRadialGradient(-0.25, -0.4, 0.08, 0, 0, 1);
    pupil.addColorStop(0, '#5a3378');
    pupil.addColorStop(0.45, '#2c1440');
    pupil.addColorStop(1, '#150620');

    var shade = g.createLinearGradient(0, -1, 0, 0.4);
    shade.addColorStop(0, 'rgba(55,15,85,.26)');
    shade.addColorStop(1, 'rgba(55,15,85,0)');

    var lid = null;
    if (f.lid > 0) {
      lid = g.createLinearGradient(0, -1, 0, Math.max(-0.99, -1 + 2 * f.lid));
      lid.addColorStop(0, pal.mid);
      lid.addColorStop(1, pal.deep);
    }

    var mouth = null;
    if (f.mouth === 'grin' || f.mouth === 'open') {
      var mh = f.mouth === 'open' ? r * 0.20 : r * 0.165;
      var my = r * 0.37;
      mouth = g.createLinearGradient(0, my, 0, my + mh * 1.6);
      mouth.addColorStop(0, '#7d0f2c');
      mouth.addColorStop(0.7, '#4d0619');
      mouth.addColorStop(1, '#2c0210');
    }

    k = { r: r, f: f, pal: pal, white: white, pupil: pupil, shade: shade, lid: lid, mouth: mouth };
    cache[key] = k;
    return k;
  }

  // 흰자 — 구형 음영 (단위 원 + scale)
  function eyeWhite(g, cx, cy, ew, eh, k) {
    g.save();
    g.translate(cx, cy);
    g.scale(ew, eh);
    g.beginPath();
    g.arc(0, 0, 1, 0, Math.PI * 2);
    g.fillStyle = k.white;
    g.fill();
    g.restore();
  }

  // 동공 — 그라데이션 + 아래쪽 반사 테두리 + 캐치라이트(별 반짝임 옵션)
  function eyePupil(g, cx, cy, pr, sparkle, k) {
    g.save();
    g.translate(cx, cy);
    g.scale(Math.max(0.4, pr * 0.9), pr);
    g.beginPath();
    g.arc(0, 0, 1, 0, Math.PI * 2);
    g.fillStyle = k.pupil;
    g.fill();
    g.restore();

    g.beginPath();
    g.arc(cx, cy + pr * 0.18, pr * 0.78, Math.PI * 0.12, Math.PI * 0.88);
    g.strokeStyle = 'rgba(160,210,255,.36)';
    g.lineWidth = Math.max(0.4, pr * 0.18);
    g.stroke();

    if (sparkle) {
      // 네 갈래 별 반짝임
      var a = Math.max(0.55, pr * 0.55), b = Math.max(0.28, pr * 0.22);
      g.save();
      g.translate(cx - pr * 0.28, cy - pr * 0.36);
      g.fillStyle = 'rgba(255,255,255,.97)';
      g.beginPath();
      g.moveTo(0, -a); g.lineTo(b, 0); g.lineTo(0, a); g.lineTo(-b, 0);
      g.closePath();
      g.fill();
      g.beginPath();
      g.moveTo(-a, 0); g.lineTo(0, b); g.lineTo(a, 0); g.lineTo(0, -b);
      g.closePath();
      g.fill();
      g.restore();
    } else {
      g.beginPath();
      g.arc(cx - pr * 0.3, cy - pr * 0.34, Math.max(0.5, pr * 0.34), 0, Math.PI * 2);
      g.fillStyle = 'rgba(255,255,255,.96)';
      g.fill();
    }
    g.beginPath();
    g.arc(cx + pr * 0.32, cy + pr * 0.26, Math.max(0.3, pr * 0.15), 0, Math.PI * 2);
    g.fillStyle = 'rgba(255,255,255,.55)';
    g.fill();
  }

  // 반짝이는 네 갈래 별
  function sparkle(g, x, y, r, alpha) {
    var a = r, b = r * 0.3;
    g.save();
    g.translate(x, y);
    g.fillStyle = 'rgba(255,255,255,' + alpha + ')';
    g.beginPath();
    g.moveTo(0, -a); g.lineTo(b, 0); g.lineTo(0, a); g.lineTo(-b, 0);
    g.closePath();
    g.fill();
    g.beginPath();
    g.moveTo(-a, 0); g.lineTo(0, b); g.lineTo(a, 0); g.lineTo(0, -b);
    g.closePath();
    g.fill();
    g.restore();
  }

  // 반쯤 감긴 눈꺼풀 — 몸통 색으로 위를 덮고 아래로 처지는 곡선을 남긴다
  function eyelid(g, cx, cy, ew, eh, k) {
    var lid = k.f.lid;
    var ly = -1 + 2 * lid;   // 단위 원(반지름 1)에서의 눈꺼풀 높이
    g.save();
    g.translate(cx, cy);
    g.scale(ew, eh);
    g.beginPath();
    g.arc(0, 0, 1, 0, Math.PI * 2);
    g.clip();
    g.beginPath();
    g.moveTo(-2, -2);
    g.lineTo(2, -2);
    g.lineTo(2, ly + 0.05);
    g.quadraticCurveTo(0, ly - 0.26, -2, ly + 0.05);
    g.closePath();
    g.fillStyle = k.lid;
    g.fill();
    g.restore();

    var lidY = cy - eh + eh * 2 * lid;
    g.beginPath();
    g.moveTo(cx - ew, lidY + eh * 0.06);
    g.quadraticCurveTo(cx, lidY - eh * 0.24, cx + ew, lidY + eh * 0.06);
    g.strokeStyle = 'rgba(0,0,0,.26)';
    g.lineWidth = Math.max(0.5, eh * 0.1);
    g.lineCap = 'round';
    g.stroke();
  }

  // 입 — 종류별로 벌린 입/새침한 입/씨익 웃는 입
  function drawMouth(g, r, kind, k) {
    var my = r * 0.37;
    var lw = Math.max(0.8, r * 0.058);
    g.lineCap = 'round';
    g.lineJoin = 'round';

    if (kind === 'calm') {
      g.beginPath();
      g.moveTo(-r * 0.11, my - r * 0.01);
      g.quadraticCurveTo(0, my + r * 0.07, r * 0.11, my - r * 0.01);
      g.strokeStyle = 'rgba(48,18,68,.58)';
      g.lineWidth = lw;
      g.stroke();
      return;
    }

    if (kind === 'smirk') {
      // 씨익 — 한쪽만 올라간 입과 작은 송곳니
      g.beginPath();
      g.moveTo(-r * 0.17, my + r * 0.02);
      g.quadraticCurveTo(r * 0.02, my + r * 0.12, r * 0.19, my - r * 0.06);
      g.strokeStyle = 'rgba(44,12,64,.74)';
      g.lineWidth = lw * 1.15;
      g.stroke();
      g.beginPath();
      g.moveTo(r * 0.12, my - r * 0.03);
      g.lineTo(r * 0.17, my - r * 0.03);
      g.lineTo(r * 0.145, my + r * 0.07);
      g.closePath();
      g.fillStyle = 'rgba(255,255,255,.92)';
      g.fill();
      return;
    }

    // grin / open — 활짝 벌린 입(이빨 + 혀)
    var mw = kind === 'open' ? r * 0.215 : r * 0.195;
    var mh = kind === 'open' ? r * 0.20 : r * 0.165;
    g.beginPath();
    g.moveTo(-mw, my);
    g.quadraticCurveTo(0, my + mh * 2.0, mw, my);
    g.quadraticCurveTo(0, my - mh * 0.18, -mw, my);
    g.closePath();
    g.fillStyle = k && k.mouth ? k.mouth : '#4d0619';
    g.fill();

    // 이빨 — 입 윗부분을 따라가는 띠(클립 없이 경로로)
    g.beginPath();
    g.moveTo(-mw, my);
    g.quadraticCurveTo(0, my + mh * 0.55, mw, my);
    g.lineTo(mw * 0.92, my + mh * 0.42);
    g.quadraticCurveTo(0, my + mh * 0.95, -mw * 0.92, my + mh * 0.42);
    g.closePath();
    g.fillStyle = 'rgba(255,255,255,.88)';
    g.fill();
    if (kind === 'open') {
      // 혀
      g.beginPath();
      g.ellipse(0, my + mh * 1.35, mw * 0.5, mh * 0.45, 0, 0, Math.PI * 2);
      g.fillStyle = '#ff6b8e';
      g.fill();
    }
  }

  function paintFace(g, r, color, closed) {
    if (color === OJAMA || color === 'ojama') {
      // 째려보는 눈 + 눈 밑 그늘
      var ox = r * 0.33, oy = -r * 0.02;
      [-1, 1].forEach(function (s) {
        g.beginPath();
        g.ellipse(s * ox, oy, r * 0.17, r * 0.1, 0, 0, Math.PI * 2);
        g.fillStyle = 'rgba(10,16,28,.28)';
        g.fill();
      });
      g.strokeStyle = '#1b2436';
      g.lineWidth = Math.max(1, r * 0.1);
      g.lineCap = 'round';
      [-1, 1].forEach(function (s) {
        g.beginPath();
        g.moveTo(s * ox - r * 0.13, oy - r * 0.12);
        g.lineTo(s * ox + r * 0.13, oy + r * 0.05);
        g.stroke();
        g.beginPath();
        g.moveTo(s * ox + r * 0.13, oy - r * 0.12);
        g.lineTo(s * ox - r * 0.13, oy + r * 0.05);
        g.stroke();
      });
      return;
    }

    var size = Math.max(8, Math.round(r / PUYO_R));
    var k = faceKit(g, color, size);
    var f = k.f;
    var pal = k.pal;
    r = k.r;
    var ex = r * 0.315, ey = -r * 0.015;
    var px = 0, py = 0;

    // 볼터치
    if (f.blush) {
      [-1, 1].forEach(function (s) {
        g.beginPath();
        g.ellipse(s * r * 0.47, r * 0.2, r * 0.12, r * 0.075, 0, 0, Math.PI * 2);
        g.fillStyle = 'rgba(255,110,150,.28)';
        g.fill();
      });
    }

    [-1, 1].forEach(function (s) {
      var cx = s * ex + px * 0.35, cy = ey + py * 0.35;

      // 깜빡임
      if (closed) {
        g.beginPath();
        g.moveTo(cx - r * 0.13, cy - r * 0.01);
        g.quadraticCurveTo(cx, cy + r * 0.07, cx + r * 0.13, cy - r * 0.01);
        g.strokeStyle = 'rgba(52,20,70,.75)';
        g.lineWidth = Math.max(0.8, r * 0.07);
        g.lineCap = 'round';
        g.stroke();
        return;
      }

      // 웃어서 접힌 눈 ^ ^
      if (f.squint) {
        g.beginPath();
        g.moveTo(cx - r * 0.155, cy + r * 0.055);
        g.quadraticCurveTo(cx, cy - r * 0.17, cx + r * 0.155, cy + r * 0.055);
        g.strokeStyle = 'rgba(52,20,70,.78)';
        g.lineWidth = Math.max(0.9, r * 0.08);
        g.lineCap = 'round';
        g.stroke();
        return;
      }

      var ew = Math.max(1.2, r * f.ew), eh = Math.max(1.4, r * f.eh);

      eyeWhite(g, cx, cy, ew, eh, k);

      // 눈 안쪽 그늘 — 흰자 타원에 그대로 채운다(클립 없이)
      g.beginPath();
      g.ellipse(cx, cy, ew, eh, 0, 0, Math.PI * 2);
      g.fillStyle = k.shade;
      g.fill();

      eyePupil(g, cx + px, cy + py, Math.max(0.7, eh * f.pupil), f.sparkle, k);

      if (f.lid > 0) eyelid(g, cx, cy, ew, eh, k);

      // 눈 테두리
      g.beginPath();
      g.ellipse(cx, cy, ew, eh, 0, 0, Math.PI * 2);
      g.strokeStyle = 'rgba(50,15,70,.26)';
      g.lineWidth = Math.max(0.4, r * 0.022);
      g.stroke();

      // 눈썹
      if (f.brow === 'angry') {
        // 바깥쪽은 높고 안쪽은 낮게 — 부릅뜬 눈
        g.beginPath();
        g.moveTo(cx + s * r * 0.15, cy - eh - r * 0.17);
        g.lineTo(cx - s * r * 0.14, cy - eh - r * 0.02);
        g.strokeStyle = 'rgba(58,8,36,.85)';
        g.lineWidth = Math.max(0.8, r * 0.085);
        g.lineCap = 'round';
        g.stroke();
      } else if (f.brow === 'sly') {
        // 한쪽만 치켜올린 얇은 눈썹
        var lift = s > 0 ? r * 0.04 : r * 0.17;
        g.beginPath();
        g.moveTo(cx + s * r * 0.15, cy - eh - r * 0.10 - lift);
        g.quadraticCurveTo(cx, cy - eh - r * 0.17 - lift, cx - s * r * 0.13, cy - eh - r * 0.04);
        g.strokeStyle = 'rgba(58,8,64,.8)';
        g.lineWidth = Math.max(0.7, r * 0.06);
        g.lineCap = 'round';
        g.stroke();
      }
    });

    // 노랑: 이마 위에 반짝이는 별 (신난 표정)
    if (f.stars) {
      sparkle(g, -r * 0.44, -r * 0.52, Math.max(0.7, r * 0.11), 0.9);
      sparkle(g, r * 0.46, -r * 0.44, Math.max(0.55, r * 0.085), 0.8);
    }

    drawMouth(g, r, f.mouth, k);
  }

  /* --------------------------------------------------------------- drawing */
  function boardXY(r, c) {
    return { x: S.pad + c * S.cell + S.cell / 2, y: S.pad + (r - 1) * S.cell + S.cell / 2 };
  }

  function roundRect(g, x, y, w, h, r) {
    g.beginPath();
    if (g.roundRect) { g.roundRect(x, y, w, h, r); return; }
    g.moveTo(x + r, y);
    g.arcTo(x + w, y, x + w, y + h, r);
    g.arcTo(x + w, y + h, x, y + h, r);
    g.arcTo(x, y + h, x, y, r);
    g.arcTo(x, y, x + w, y, r);
    g.closePath();
  }

  /* 아케이드 트레이: 들뜬 케이스 + 파인 우물 + 칸마다 눌린 홈.
     매 프레임 그리면 무거우므로 크기·칸이 바뀔 때만 만들어 두고 drawImage 한다. */
  var TRAY = { key: '', cv: null };

  function buildTray(w, h, cell, pad, dpr) {
    var cv = document.createElement('canvas');
    cv.width = Math.max(1, Math.round(w * dpr));
    cv.height = Math.max(1, Math.round(h * dpr));
    var g = cv.getContext('2d');
    g.setTransform(dpr, 0, 0, dpr, 0, 0);

    var R = Math.min(w, h) * 0.075 + pad * 0.8;
    var wellR = Math.max(7, R * 0.66);
    var wx = pad * 0.5, wy = pad * 0.5, ww = w - pad, wh = h - pad;

    // 케이스 본체 — 위왼쪽이 밝은 도금 플라스틱
    var shell = g.createLinearGradient(0, 0, w * 0.4, h);
    shell.addColorStop(0, '#5b3679');
    shell.addColorStop(0.26, '#3a1d55');
    shell.addColorStop(0.66, '#241238');
    shell.addColorStop(1, '#0f0718');
    roundRect(g, 0.5, 0.5, w - 1, h - 1, R);
    g.fillStyle = shell;
    g.fill();

    // 베벨(모서리 깎인 면)
    var bevel = g.createLinearGradient(0, 0, w, h);
    bevel.addColorStop(0, 'rgba(255,255,255,.26)');
    bevel.addColorStop(0.4, 'rgba(255,255,255,.05)');
    bevel.addColorStop(1, 'rgba(0,0,0,.28)');
    roundRect(g, 0.5, 0.5, w - 1, h - 1, R);
    g.lineWidth = Math.max(1.2, pad * 0.42);
    g.strokeStyle = bevel;
    g.stroke();

    // 바깥 모서리의 얇은 빛
    roundRect(g, 1.4, 1.4, w - 2.8, h - 2.8, Math.max(2, R - 1));
    g.lineWidth = 1;
    g.strokeStyle = 'rgba(255,255,255,.14)';
    g.stroke();

    // 케이스 윗면에 떨어지는 빛
    var topLight = g.createLinearGradient(0, 0, 0, pad * 2.2);
    topLight.addColorStop(0, 'rgba(255,255,255,.20)');
    topLight.addColorStop(0.55, 'rgba(255,255,255,.05)');
    topLight.addColorStop(1, 'rgba(255,255,255,0)');
    roundRect(g, 0.5, 0.5, w - 1, h - 1, R);
    g.save();
    g.clip();
    g.fillStyle = topLight;
    g.fillRect(0, 0, w, pad * 2.4);
    g.restore();

    // 파인 우물(보드가 들어앉은 홈)
    var well = g.createLinearGradient(0, wy, 0, wy + wh);
    well.addColorStop(0, '#140820');
    well.addColorStop(0.45, '#1b0c2a');
    well.addColorStop(1, '#100618');
    roundRect(g, wx, wy, ww, wh, wellR);
    g.fillStyle = well;
    g.fill();

    // 칸마다 눌린 홈 — 격자에 깊이를 준다
    var inset = Math.max(1, cell * 0.055);
    var cw = cell - inset * 2;
    var cr = Math.max(2, cell * 0.22);
    for (var rr = 1; rr < ROWS; rr++) {
      for (var cc = 0; cc < COLS; cc++) {
        var x = pad + cc * cell + inset;
        var y = pad + (rr - 1) * cell + inset;
        roundRect(g, x, y, cw, cw, cr);
        var cg = g.createLinearGradient(x, y, x + cw * 0.3, y + cw);
        cg.addColorStop(0, 'rgba(0,0,0,.13)');
        cg.addColorStop(0.55, 'rgba(255,255,255,.008)');
        cg.addColorStop(1, 'rgba(255,255,255,.05)');
        g.fillStyle = cg;
        g.fill();
        roundRect(g, x, y, cw, cw, cr);
        g.lineWidth = 1;
        g.strokeStyle = 'rgba(0,0,0,.10)';
        g.stroke();
        roundRect(g, x, y + cw - 1, cw, 1, 0.5);
        g.fillStyle = 'rgba(255,255,255,.05)';
        g.fill();
      }
    }

    // 우물 안쪽 그림자 (위·왼쪽에서 떨어지는 빛)
    g.save();
    roundRect(g, wx, wy, ww, wh, wellR);
    g.clip();
    var topShade = g.createLinearGradient(0, wy, 0, wy + cell * 1.2);
    topShade.addColorStop(0, 'rgba(0,0,0,.66)');
    topShade.addColorStop(1, 'rgba(0,0,0,0)');
    g.fillStyle = topShade;
    g.fillRect(wx, wy, ww, cell * 1.2);
    var leftShade = g.createLinearGradient(wx, 0, wx + cell * 0.8, 0);
    leftShade.addColorStop(0, 'rgba(0,0,0,.48)');
    leftShade.addColorStop(1, 'rgba(0,0,0,0)');
    g.fillStyle = leftShade;
    g.fillRect(wx, wy, cell * 0.8, wh);
    // 반대쪽(아래)으로 새어 나오는 빛
    var bottomLight = g.createLinearGradient(0, wy + wh, 0, wy + wh - cell * 0.75);
    bottomLight.addColorStop(0, 'rgba(255,170,225,.1)');
    bottomLight.addColorStop(1, 'rgba(255,170,225,0)');
    g.fillStyle = bottomLight;
    g.fillRect(wx, wy + wh - cell * 0.75, ww, cell * 0.75);
    // 보드 위쪽 은은한 조명
    var glow = g.createRadialGradient(w / 2, wy - Math.min(wh, ww) * 0.06, 6, w / 2, wy, wh * 0.9);
    glow.addColorStop(0, 'rgba(255,120,190,.2)');
    glow.addColorStop(0.45, 'rgba(190,90,255,.09)');
    glow.addColorStop(1, 'rgba(120,60,255,0)');
    g.fillStyle = glow;
    g.fillRect(wx, wy, ww, wh);
    g.restore();

    // 우물 테두리 — 위는 어둡고 아래는 밝다(움푹 파인 느낌)
    roundRect(g, wx, wy, ww, wh, wellR);
    g.lineWidth = Math.max(1, pad * 0.24);
    var edge = g.createLinearGradient(0, wy, 0, wy + wh);
    edge.addColorStop(0, 'rgba(0,0,0,.7)');
    edge.addColorStop(0.5, 'rgba(255,255,255,.03)');
    edge.addColorStop(1, 'rgba(255,255,255,.26)');
    g.strokeStyle = edge;
    g.stroke();

    // 케이스와 우물 사이의 좁은 턱(도금 림)
    roundRect(g, wx - pad * 0.34, wy - pad * 0.34, ww + pad * 0.68, wh + pad * 0.68, wellR + pad * 0.3);
    g.lineWidth = Math.max(1, pad * 0.26);
    var rimLine = g.createLinearGradient(0, wy - pad, 0, wy + wh + pad);
    rimLine.addColorStop(0, 'rgba(255,255,255,.16)');
    rimLine.addColorStop(0.5, 'rgba(255,255,255,.05)');
    rimLine.addColorStop(1, 'rgba(0,0,0,.28)');
    g.strokeStyle = rimLine;
    g.stroke();

    // 숨은 줄 경계(점선)
    g.save();
    g.strokeStyle = 'rgba(255,120,170,.22)';
    g.lineWidth = 1;
    g.setLineDash([4, 5]);
    g.beginPath();
    g.moveTo(pad + 2, pad + cell);
    g.lineTo(w - pad - 2, pad + cell);
    g.stroke();
    g.restore();

    TRAY.cv = cv;
    return cv;
  }

  function drawFrame(w, h) {
    var dpr = S.dpr || 1;
    var key = w + 'x' + h + '@' + S.cell + '/' + S.pad + '/' + dpr;
    var cv = (TRAY.key === key && TRAY.cv) ? TRAY.cv : buildTray(w, h, S.cell, S.pad, dpr);
    TRAY.key = key;
    bg.drawImage(cv, 0, 0, w, h);
  }

  function fallOffset(r, c) {
    var off = 0, t = now();
    for (var i = 0; i < S.fx.falls.length; i++) {
      var f = S.fx.falls[i];
      if (f.c !== c || f.r !== r) continue;
      var p = (t - f.t0 - f.delay) / f.dur;
      if (p < 0) { off += (f.from - f.r); continue; }
      if (p >= 1) continue;
      off += (f.from - f.r) * (1 - p * p);
    }
    return off;
  }

  // 이어진 젤리 목 — 양끝은 몸통에 묻히고 가운데가 오므라드는 목 모양
  function bridgeBetween(x1, y1, x2, y2, r, pal) {
    var dx = x2 - x1, dy = y2 - y1;
    var len = Math.sqrt(dx * dx + dy * dy);
    if (len < 2) return;
    var hh = r * 0.46;                      // 몸통 쪽 목 두께의 절반
    var mh = r * 0.27;                      // 가운데 목 두께의 절반
    var c = 2 * mh - hh;                    // 오목하게 오므라드는 제어점
    var hl = len / 2 * 0.98;
    bg.save();
    bg.translate((x1 + x2) / 2, (y1 + y2) / 2);
    bg.rotate(Math.atan2(dy, dx));
    bg.beginPath();
    bg.moveTo(-hl, -hh);
    bg.quadraticCurveTo(0, -c, hl, -hh);
    bg.lineTo(hl, hh);
    bg.quadraticCurveTo(0, c, -hl, hh);
    bg.closePath();
    var grd = bg.createLinearGradient(0, -hh, 0, hh);
    grd.addColorStop(0, pal.deep);
    grd.addColorStop(0.26, pal.mid);
    grd.addColorStop(0.66, pal.mid);
    grd.addColorStop(1, pal.deep);
    bg.fillStyle = grd;
    bg.fill();
    // 위쪽 광택과 아래쪽 그늘로 목에도 부피를 준다
    bg.save();
    bg.beginPath();
    bg.moveTo(-hl, -hh);
    bg.quadraticCurveTo(0, -c, hl, -hh);
    bg.lineTo(hl, hh);
    bg.quadraticCurveTo(0, c, -hl, hh);
    bg.closePath();
    bg.clip();
    var gloss = bg.createLinearGradient(0, -hh, 0, hh);
    gloss.addColorStop(0, rgba(pal.light, 0.5));
    gloss.addColorStop(0.22, rgba(pal.light, 0.05));
    gloss.addColorStop(0.7, 'rgba(0,0,0,0)');
    gloss.addColorStop(1, 'rgba(0,0,0,.3)');
    bg.fillStyle = gloss;
    bg.fillRect(-hl - 1, -hh * 1.2, hl * 2 + 2, hh * 2.4);
    bg.restore();
    bg.restore();
  }

  function drawBridges(board) {
    var r = S.cell * (PUYO_R + 0.02);
    for (var row = 1; row < ROWS; row++) {
      for (var c = 0; c < COLS; c++) {
        var v = board[row][c];
        if (v === null || v === OJAMA) continue;
        var pal = PALETTE[v];
        var a = boardXY(row, c);
        if (c + 1 < COLS && board[row][c + 1] === v) {
          var b1 = boardXY(row, c + 1);
          bridgeBetween(a.x, a.y, b1.x, b1.y, r, pal);
        }
        if (row + 1 < ROWS && board[row + 1][c] === v) {
          var b2 = boardXY(row + 1, c);
          bridgeBetween(a.x, a.y, b2.x, b2.y, r, pal);
        }
      }
    }
  }

  // 얼굴을 한 번 구워 두고 매 프레임 drawImage 로 찍는다(눈·입을 매 프레임 그리면 무겁다)
  function faceSprite(key, size, closed) {
    var id = key + '@' + size + (closed ? 'c' : 'o');
    if (FACES[id]) return FACES[id];
    var box = size * SPRITE_PAD;
    var cv = document.createElement('canvas');
    var ss = Math.max(16, Math.round(box * 2));
    cv.width = ss;
    cv.height = ss;
    var g = cv.getContext('2d');
    g.scale(ss / box, ss / box);
    g.translate(box / 2, box / 2);
    paintFace(g, size * PUYO_R, key, closed);
    FACES[id] = cv;
    return cv;
  }

  function drawPuyo(g, cx, cy, size, color, opts) {
    opts = opts || {};
    var key = color === OJAMA ? 'ojama' : color;
    var scale = opts.scale === undefined ? 1 : opts.scale;
    var sx = scale * (opts.scaleX === undefined ? 1 : opts.scaleX);
    var sy = scale * (opts.scaleY === undefined ? 1 : opts.scaleY);
    var sp = sprite(key, Math.max(8, Math.round(size)));
    var box = size * SPRITE_PAD;
    g.save();
    if (opts.alpha !== undefined) g.globalAlpha = opts.alpha;
    g.translate(cx, cy);
    g.scale(sx, sy);
    g.drawImage(sp, -box / 2, -box / 2, box, box);
    if (opts.eyes !== false) {
      var blink = opts.blink === undefined ? 1 : opts.blink;
      var fs = faceSprite(key, Math.max(8, Math.round(size)), blink < 0.55);
      var lx = (opts.look ? opts.look.x : 0) * size * 0.05;
      var ly = (opts.look ? opts.look.y : 0) * size * 0.05;
      g.drawImage(fs, -box / 2 + lx, -box / 2 + ly, box, box);
    }
    g.restore();
  }

  // 숨쉬기/깜빡임 (뿌요마다 위상이 달라 살아 있어 보인다)
  function idleScale(r, c) {
    return 1 + Math.sin(now() * 2.1 + r * 0.7 + c * 0.5) * 0.018;
  }
  function blinkFor(r, c) {
    var t = (now() / 1000 + (r * 0.37 + c * 0.61)) % 3.4;
    return t < 0.09 ? 0.12 : 1;
  }

  function drawCells(board, offsetY) {
    offsetY = offsetY || 0;
    var size = S.cell;
    for (var r = 1; r < ROWS; r++) {
      for (var c = 0; c < COLS; c++) {
        var v = board[r][c];
        if (v === null) continue;
        var pos = boardXY(r + fallOffset(r, c), c);
        var sq = squashScale(r, c);
        drawPuyo(bg, pos.x, pos.y, size, v, {
          look: eyeLook(board, r, c, v),
          blink: blinkFor(r, c),
          scale: idleScale(r, c),
          scaleX: sq.sx,
          scaleY: sq.sy,
          mood: 'happy'
        });
      }
    }
  }

  // 착지 직후 살짝 눌렸다 펴지는 젤리 탄성(약 0.23초)
  function squashScale(r, c) {
    var sx = 1, sy = 1, t = now();
    for (var i = 0; i < S.fx.squash.length; i++) {
      var f = S.fx.squash[i];
      if (f.r !== r || f.c !== c) continue;
      var p = (t - f.t0) / 230;
      if (p < 0 || p >= 1) continue;
      var k = Math.sin(p * Math.PI) * (1 - p * 0.35);
      sy = Math.min(sy, 1 - 0.20 * k);
      sx = Math.max(sx, 1 + 0.16 * k);
    }
    return { sx: sx, sy: sy };
  }

  function drawGhost() {
    if (!S.pair) return;
    var p = C.hardDrop(S.board, S.pair);
    if (!p || p.y === S.pair.y) return;
    var cells = C.pairCells(p);
    for (var i = 0; i < cells.length; i++) {
      var pos = boardXY(cells[i].r, cells[i].c);
      // 바닥에 생기는 그림자(놓일 자리)
      bg.beginPath();
      bg.ellipse(pos.x, pos.y + S.cell * 0.3, S.cell * 0.36, S.cell * 0.12, 0, 0, Math.PI * 2);
      bg.fillStyle = 'rgba(0,0,0,.22)';
      bg.fill();
      bg.beginPath();
      bg.arc(pos.x, pos.y, S.cell * 0.34, 0, Math.PI * 2);
      bg.strokeStyle = 'rgba(255,255,255,.2)';
      bg.lineWidth = 1.6;
      bg.stroke();
      bg.fillStyle = 'rgba(255,255,255,.05)';
      bg.fill();
    }
  }

  function drawPair() {
    var p = S.pair;
    var dy = (S.pairY - p.y);
    var cells = C.pairCells(p);
    var size = S.cell;
    // 두 뿌요가 붙어 있는 모습
    var a = boardXY(cells[0].r + dy, cells[0].c);
    var b = boardXY(cells[1].r + dy, cells[1].c);
    if (cells[0].color !== OJAMA) bridgeBetween(a.x, a.y, b.x, b.y, S.cell * (PUYO_R + 0.02), PALETTE[cells[0].color]);
    for (var i = 0; i < cells.length; i++) {
      var pos = boardXY(cells[i].r + dy, cells[i].c);
      drawPuyo(bg, pos.x, pos.y, size, cells[i].color, {
        look: { x: Math.sin(now() * 2) * 0.15, y: 0.12 },
        blink: 1,
        mood: 'happy'
      });
    }
  }

  function drawFx() {
    var t = now();
    // 터지는 연출 (칸마다 살짝 시간차)
    for (var i = S.fx.pops.length - 1; i >= 0; i--) {
      var f = S.fx.pops[i];
      var p = (t - f.t0) / 210;
      if (p < 0) continue;
      if (p >= 1) { S.fx.pops.splice(i, 1); continue; }
      var pos = boardXY(f.r, f.c);
      var scale = 1 + p * 0.22;
      drawPuyo(bg, pos.x, pos.y, S.cell, f.color, { alpha: Math.pow(1 - p, 1.4), scale: scale, eyes: false });
      bg.beginPath();
      bg.arc(pos.x, pos.y, S.cell * (0.4 + p * 0.22), 0, Math.PI * 2);
      bg.strokeStyle = 'rgba(255,255,255,' + (0.3 * (1 - p)).toFixed(3) + ')';
      bg.lineWidth = 2 * (1 - p) + 0.4;
      bg.stroke();
    }
    // 반짝이
    for (var j = S.fx.particles.length - 1; j >= 0; j--) {
      var q = S.fx.particles[j];
      var life = (t - q.t0) / q.life;
      if (life >= 1) { S.fx.particles.splice(j, 1); continue; }
      var x = q.x + q.vx * (t - q.t0) / 1000;
      var y = q.y + q.vy * (t - q.t0) / 1000 + 0.5 * 700 * Math.pow((t - q.t0) / 1000, 2);
      bg.globalAlpha = 1 - life;
      bg.fillStyle = q.color;
      bg.beginPath();
      bg.arc(x, y, q.r * (1 - life * 0.5), 0, Math.PI * 2);
      bg.fill();
      bg.globalAlpha = 1;
    }
  }

  function drawAttract() {
    // 메뉴 화면 뒤에서 보글보글 떠다니는 뿌요
    var colors = [0, 1, 2, 3, 4];
    for (var i = 0; i < 6; i++) {
      var c = colors[i % 5];
      var t = now() / 1000;
      var x = S.pad + (i % 3) * 2 * S.cell + S.cell * (1.05 + Math.sin(t * 0.7 + i) * 0.25);
      var y = S.pad + (1.6 + Math.floor(i / 3) * 3.2) * S.cell + Math.sin(t * 0.9 + i * 1.7) * S.cell * 0.35;
      drawPuyo(bg, x, y, S.cell * 0.96, c, {
        look: { x: Math.sin(t * 0.6 + i) * 0.4, y: Math.cos(t * 0.5 + i) * 0.3 },
        blink: blinkFor(i, 0),
        mood: 'happy'
      });
    }
  }

  function render() {
    // 지나간 낙하 연출 정리(오래 켜 두어도 메모리가 쌓이지 않게)
    if (S.fx.falls.length) {
      var tnow = now();
      S.fx.falls = S.fx.falls.filter(function (f) {
        return tnow - f.t0 - f.delay < f.dur + 60;
      });
    }
    if (S.fx.squash.length) {
      var tn2 = now();
      S.fx.squash = S.fx.squash.filter(function (f) { return tn2 - f.t0 < 260; });
    }
    var w = COLS * S.cell + S.pad * 2, h = ROWS * S.cell + S.pad * 2;
    bg.clearRect(0, 0, w, h);
    drawFrame(w, h);

    if (S.phase === 'menu' || !S.board) {
      drawAttract();
    } else {
      drawGhost();
      drawBridges(S.board);
      drawCells(S.board);
      if (S.pair) drawPair();
      drawFx();
      drawDanger();
    }
    renderNext();
    if (S.mode === 'vs') renderAI();
    else if (S.mode === 'remote') renderOpp();
  }

  // 천장이 가까우면 위험 표시 — 3줄 안으로 들어오고 나서는 X 표시까지
  function drawDanger() {
    if (!S.board) return;
    var h = C.boardHeight(S.board);
    if (h < 8) {
      if (S.dangerNoted) S.dangerNoted = false;
      return;
    }
    var a = 0.06 + 0.1 * (Math.sin(now() / 220) * 0.5 + 0.5);
    var grad = bg.createLinearGradient(0, S.pad, 0, S.pad + S.cell * 5);
    grad.addColorStop(0, 'rgba(255,60,90,' + (a * 1.6).toFixed(3) + ')');
    grad.addColorStop(1, 'rgba(255,60,90,0)');
    bg.fillStyle = grad;
    bg.fillRect(S.pad, S.pad, COLS * S.cell, S.cell * 5);

    if (h >= 9 && !S.dangerNoted) {
      S.dangerNoted = true;
      callout('위험!', 2);
      Sound.play('ojama');
      shake(2);
    }
    if (h >= 10) {
      // 원작의 X 표시 — 테두리와 머리 위 X 가 맥동한다
      var pulse = 0.42 + 0.38 * (Math.sin(now() / 180) * 0.5 + 0.5);
      bg.save();
      bg.strokeStyle = 'rgba(255,60,90,' + pulse.toFixed(3) + ')';
      bg.lineWidth = Math.max(2, S.cell * 0.12);
      roundRect(bg, S.pad + 2, S.pad + 2, COLS * S.cell - 4, ROWS * S.cell - 4 - S.cell, Math.max(6, S.trayR * 0.7));
      bg.stroke();
      var cx = S.pad + COLS * S.cell / 2;
      var cy = S.pad + S.cell * 1.5;
      var s = S.cell * 1.15;
      bg.strokeStyle = 'rgba(255,80,110,' + (pulse * 0.85).toFixed(3) + ')';
      bg.lineWidth = Math.max(2.5, S.cell * 0.16);
      bg.lineCap = 'round';
      bg.beginPath();
      bg.moveTo(cx - s, cy - s * 0.62);
      bg.lineTo(cx + s, cy + s * 0.62);
      bg.moveTo(cx + s, cy - s * 0.62);
      bg.lineTo(cx - s, cy + s * 0.62);
      bg.stroke();
      bg.restore();
    }
  }

  function renderNext() {
    var d1 = S.nextD1 || S.nextCell || 20;
    var d2 = S.nextD2 || Math.round(d1 * 0.66);
    var q = S.queue || [];
    ng.clearRect(0, 0, Math.round(d1), Math.round(d1 * 2));
    if (q[0]) {
      drawPuyo(ng, d1 / 2, d1 * 0.5, d1, q[0][0], { look: null, blink: 1, mood: 'happy' });
      drawPuyo(ng, d1 / 2, d1 * 1.5, d1, q[0][1], { look: null, blink: 1, mood: 'happy' });
    }
    if (ng2) {
      ng2.clearRect(0, 0, Math.round(d2), Math.round(d2 * 2));
      if (q[1]) {
        drawPuyo(ng2, d2 / 2, d2 * 0.5, d2, q[1][0], { look: null, blink: 1, mood: 'happy' });
        drawPuyo(ng2, d2 / 2, d2 * 1.5, d2, q[1][1], { look: null, blink: 1, mood: 'happy' });
      }
    }
  }

  function renderAI() {
    var ai = S.ai;
    if (!ai) return;
    paintMiniBoard(ag, ai.board, S.aiCell, S.aiCell * COLS, S.aiCell * 12, { flash: S.aiFlash });
  }

  /* 미니 보드(6×12) 축소 렌더 — AI 대전과 피클 대전이 같은 그림을 쓴다 */
  function paintMiniBoard(g, board, cell, w, h, opts) {
    opts = opts || {};
    g.clearRect(0, 0, w, h);
    g.fillStyle = 'rgba(10,6,20,.55)';
    roundRect(g, 0, 0, w, h, 6);
    g.fill();
    g.strokeStyle = 'rgba(255,255,255,.12)';
    g.lineWidth = 1;
    g.stroke();
    var inset = Math.max(0.5, cell * 0.11);
    var rad = Math.max(1.2, cell * 0.24);
    for (var r = 1; r < ROWS && board; r++) {
      for (var c = 0; c < COLS; c++) {
        var v = board[r][c];
        if (v === null || v === undefined) continue;
        var pal = v === OJAMA ? OJAMA_PAL : PALETTE[v];
        if (!pal) continue;
        var x = c * cell + inset, y = (r - 1) * cell + inset;
        var s = cell - inset * 2;
        roundRect(g, x, y, s, s, rad);
        g.fillStyle = pal.mid;
        g.fill();
        g.fillStyle = 'rgba(255,255,255,.5)';
        g.beginPath();
        g.arc(x + s * 0.32, y + s * 0.32, Math.max(0.5, s * 0.15), 0, Math.PI * 2);
        g.fill();
      }
    }
    if (board && C.boardHeight(board) >= 9) {
      g.fillStyle = 'rgba(255,60,90,' + (0.1 + 0.12 * Math.sin(now() / 180)).toFixed(3) + ')';
      roundRect(g, 0, 0, w, h, 6);
      g.fill();
    }
    if (opts.flash > 0) {
      g.fillStyle = 'rgba(255,220,120,' + (opts.flash * 0.5).toFixed(3) + ')';
      roundRect(g, 0, 0, w, h, 6);
      g.fill();
    }
    if (opts.note) {
      g.fillStyle = 'rgba(255,255,255,.5)';
      g.font = Math.max(7, Math.round(cell * 1.15)) + 'px Jua, Pretendard, sans-serif';
      g.textAlign = 'center';
      g.textBaseline = 'middle';
      g.fillText(opts.note, w / 2, h / 2);
    }
  }

  /* 피클 대전 — 왼쪽 위에 상대의 실시간 미니 보드·점수·들어올 방해뿌요 */
  function renderOpp() {
    var b = battle();
    if (!b) return;
    var info = b.oppInfo();
    var board = b.oppBoard();
    var cell = S.aiCell;
    paintMiniBoard(ag, board, cell, cell * COLS, cell * 12, {
      flash: b.oppFlash ? b.oppFlash() : 0,
      note: board ? null : (info && info.left ? '나감' : '대기')
    });
    if ($('oppScore')) $('oppScore').textContent = info ? info.score.toLocaleString('ko-KR') : '0';
    if ($('aiLevelLabel')) $('aiLevelLabel').textContent = b.oppStatusText ? b.oppStatusText() : '';
    updateOjamaUI();
  }

  /* ---------------------------------------------------------------- effects */
  function spawnPopFx(p, delay) {
    S.fx.pops.push({ r: p.r, c: p.c, color: p.color, t0: now() + (delay || 0) });
    var pos = boardXY(p.r, p.c);
    var pal = p.color === OJAMA ? OJAMA_PAL : PALETTE[p.color];
    var count = 6;
    for (var i = 0; i < count; i++) {
      var ang = Math.random() * Math.PI * 2;
      var spd = 90 + Math.random() * 230;
      S.fx.particles.push({
        x: pos.x, y: pos.y,
        vx: Math.cos(ang) * spd, vy: Math.sin(ang) * spd - 100,
        r: S.cell * (0.05 + Math.random() * 0.06),
        color: Math.random() < 0.35 ? '#fff6c4' : pal.mid,
        t0: now() + (delay || 0), life: 380 + Math.random() * 280
      });
    }
  }

  function floatText(text, x, y, cls) {
    var el = document.createElement('div');
    el.className = 'floater' + (cls ? ' ' + cls : '');
    el.textContent = text;
    el.style.left = x + 'px';
    el.style.top = y + 'px';
    $('floaters').appendChild(el);
    window.setTimeout(function () { if (el.parentNode) el.parentNode.removeChild(el); }, 950);
  }

  function callout(msg, level) {
    var el = $('callout');
    el.className = 'callout';
    el.textContent = msg;
    if (level >= 4) el.classList.add('lv4', 'huge');
    else if (level === 3) el.classList.add('lv3');
    else if (level === 2) el.classList.add('lv2');
    void el.offsetWidth;
    el.classList.add('show');
  }

  function shake(strength) {
    boardWrap.classList.remove('shake');
    void boardWrap.offsetWidth;
    boardWrap.classList.add('shake');
    window.setTimeout(function () { boardWrap.classList.remove('shake'); }, 300);
  }

  /* ------------------------------------------------------------------ HUD */
  // 방해뿌요 예고를 원작처럼 크기별로 — 바위(30) · 큰 뿌요(6) · 작은 뿌요(1)
  function ojamaIconsHTML(n, maxIcons) {
    n = Math.max(0, Math.round(Number(n) || 0));
    if (!n) return '';
    maxIcons = maxIcons || 9;
    var rocks = Math.floor(n / 30), rest = n % 30;
    var bigs = Math.floor(rest / 6), smalls = rest % 6;
    var out = '';
    var shown = 0;
    function add(cls, count) {
      for (var i = 0; i < count && shown < maxIcons; i++) { out += '<i class="oj ' + cls + '"></i>'; shown++; }
    }
    add('oj-rock', Math.min(rocks, 3));
    if (rocks > 3) out += '<em class="oj-more">×' + rocks + '</em>';
    add('oj-big', Math.min(bigs, 5));
    if (bigs > 5) out += '<em class="oj-more">×' + bigs + '</em>';
    add('oj-small', smalls);
    return out;
  }

  function addScore(n) {
    if (!n) return;
    S.score += n;
    var el = $('score');
    el.textContent = S.score.toLocaleString('ko-KR');
    el.classList.remove('bump');
    void el.offsetWidth;
    el.classList.add('bump');
    window.setTimeout(function () { el.classList.remove('bump'); }, 140);
  }

  function updateHUD() {
    $('score').textContent = S.score.toLocaleString('ko-KR');
    $('level').textContent = S.level;
    $('maxChain').textContent = S.chainBest;
    // 최고점은 게임이 끝나야 저장되지만, 판 도중에 이미 넘어섰으면 넘어선 점수를 보여 준다
    $('best').textContent = Math.max(S.best, S.score).toLocaleString('ko-KR');
  }

  function updateOjamaUI() {
    var warn = $('ojamaWarn');
    if (S.pending > 0) {
      warn.hidden = false;
      $('ojamaIcons').innerHTML = ojamaIconsHTML(S.pending);
      $('ojamaCount').textContent = S.pending;
    } else {
      warn.hidden = true;
    }
    if (S.ai) {
      var g = $('aiGauge');
      $('aiOjama').innerHTML = '😈' + ojamaIconsHTML(S.ai.pending, 4) + '<b>' + S.ai.pending + '</b>';
      if (S.ai.pending > 0) g.classList.add('hot'); else g.classList.remove('hot');
    } else if (S.mode === 'remote') {
      // 상대의 방해뿌요 예고 — 내가 보낸 것이 상대에게 아직 떨어지지 않은 수
      var b = battle();
      var info = b ? b.oppInfo() : null;
      var n = info ? info.incoming : 0;
      var gauge = $('aiGauge');
      $('aiOjama').innerHTML = '😈' + ojamaIconsHTML(n, 4) + '<b>' + n + '</b>';
      if (n > 0) gauge.classList.add('hot'); else gauge.classList.remove('hot');
    }
  }

  // 상단 HUD 의 방 규칙 배지 — 색상 수·낙하 속도·방해뿌요를 한 줄로 (예: 4색 · 보통 · 방해 ON)
  function renderOjamaChip() {
    var el = $('ojamaChip');
    if (!el) return;
    var onScreen = S.mode === 'remote' &&
      (S.phase === 'ready' || S.phase === 'playing' || S.phase === 'paused');
    var was = !!el.hidden;
    if (!onScreen) {
      el.hidden = true;
      if (!was && S.board) fitAll();   // 줄이 사라진 만큼 보드를 다시 맞춘다
      return;
    }
    el.hidden = false;
    el.textContent = roomRuleText();
    el.title = '이 방의 규칙 — ' + roomRuleText() +
      (S.battleOjama
        ? '\n방해뿌요 켜짐: 연쇄로 서로 공격해요'
        : '\n방해뿌요 꺼짐: 순수 점수·생존 대결');
    el.className = 'ojama-chip ' + (S.battleOjama ? 'on' : 'off');
    if (was) fitAll();                 // 규칙 줄이 생긴 만큼 보드를 다시 맞춘다
  }

  /* ------------------------------------------------------------------ game */
  function dropInterval() {
    var sp = SPEEDS[liveSpeedKey()] || SPEEDS.normal;
    var base = 760 - (S.level - 1) * 52;
    return clamp(Math.round(base * sp.factor), sp.min, sp.max);
  }

  // 피클 대전 중에는 방 규칙(색상 수·낙하 속도)이 양쪽에 똑같이 적용된다
  function liveColors() {
    return (S.mode === 'remote' && S.battleColors) ? S.battleColors : S.colorCount;
  }

  function liveSpeedKey() {
    return (S.mode === 'remote' && S.battleSpeed && SPEEDS[S.battleSpeed]) ? S.battleSpeed : S.speed;
  }

  function speedLabel(key) {
    return (SPEEDS[key] || SPEEDS.normal).label;
  }

  // 상단 HUD·대기 화면·결과 카드에 한 줄로 보이는 방 규칙
  function roomRuleText() {
    return liveColors() + '색 · ' + speedLabel(liveSpeedKey()) +
      ' · ' + (S.battleOjama ? '방해 ON' : '방해 OFF');
  }

  // 방해뿌요를 주고받는 판인가 — 피클 대전은 그 방의 규칙, AI 대전은 내 설정
  function ojamaEnabled() {
    if (S.mode === 'remote') return !!S.battleOjama;
    if (S.mode === 'vs') return !!S.ojamaOn;
    return false;
  }

  function startGame(opts) {
    opts = opts || {};
    S.phase = 'playing';
    S.board = C.createBoard();
    S.score = 0;
    S.chainBest = 0;
    S.level = 1;
    S.placed = 0;
    S.pending = 0;
    S.anim = null;
    S.turn = null;
    S.fx = { falls: [], pops: [], particles: [], flashes: [], squash: [] };
    S.rng = C.makeRng(opts.seed ? (Number(opts.seed) >>> 0) : ((Date.now() ^ 0x9e3779b9) >>> 0));
    S.queue = [];
    C.fillQueue(S.queue, S.rng, liveColors(), 3);
    S.pair = null;
    S.aiFlash = 0;
    S.newRecord = false;
    S.result = null;

    if (S.mode === 'vs') {
      var think = S.difficulty === 'easy' ? 1050 : S.difficulty === 'normal' ? 760 : 480;
      var skill = S.difficulty === 'easy' ? 0.34 : S.difficulty === 'normal' ? 0.72 : 1.0;
      var aiRng = C.makeRng(((Date.now() >> 3) ^ 0x5f356495) >>> 0);
      var aiQueue = [];
      C.fillQueue(aiQueue, aiRng, S.colorCount, 3);
      S.ai = {
        board: C.createBoard(),
        queue: aiQueue,
        rng: aiRng,
        pending: 0,
        timer: 0,
        think: think,
        skill: skill,
        chain: 0,
        topWarn: false
      };
      $('aiPanel').hidden = false;
      $('oppScoreBox').hidden = true;
      $('oppLabel').textContent = '피클 AI';
      $('aiLevelLabel').textContent = S.difficulty === 'easy' ? '쉬움' : S.difficulty === 'normal' ? '보통' : '어려움';
      $('aiGauge').hidden = false;
    } else {
      S.ai = null;
      $('aiPanel').hidden = S.mode !== 'remote';
    }
    document.body.classList.toggle('vs', S.mode === 'vs');
    document.body.classList.toggle('battle', S.mode === 'remote');

    overlay.classList.remove('open');
    overlay.innerHTML = '';
    fitAll();
    updateHUD();
    updateOjamaUI();
    if (opts.wait) {
      // 피클 대전 — 서버가 정한 시작 시각까지 보드만 열어 두고 첫 뿌요를 기다린다
      S.phase = 'ready';
      S.pair = null;
      return;
    }
    spawn();
  }

  function spawn() {
    if (S.phase !== 'playing') return;
    var colors = C.nextFromQueue(S.queue, S.rng, liveColors());
    var p = C.spawnPair(colors[0], colors[1]);
    if (!C.canPlace(S.board, p)) { endGame('lose'); return; }
    S.pair = p;
    S.pairY = p.y - 0.55;
    S.dropAccum = 0;
    S.lockAccum = 0;
  }

  function moveBy(dx) {
    if (!S.pair || S.phase !== 'playing' || S.anim) return;
    var np = C.tryMove(S.board, S.pair, dx, 0);
    if (np) {
      S.pair = np;
      S.lockAccum = 0;
      Sound.play('rotate');
    }
  }

  function rotate(dir) {
    if (!S.pair || S.phase !== 'playing' || S.anim) return;
    var t = performance.now();
    var fast = t - (S.lastRotAt || 0) < 220;
    S.lastRotAt = t;
    var np = C.tryRotate(S.board, S.pair, dir);
    if (np) {
      S.pair = np;
      S.lockAccum = 0;
      Sound.play('rotate');
      return;
    }
    // 둘째 빠른 누름인데 회전이 막혔다 → 퀵턴(180°). 반대편도 막혔으면 두 색 교환.
    if (fast) {
      var qp = C.quickTurn(S.board, S.pair);
      if (qp) {
        S.pair = qp;
        S.lockAccum = 0;
        S.lastRotAt = 0;
        Sound.play('rotate');
        floatText('퀵턴!', COLS * S.cell * 0.5, S.cell * 1.2, 'quick');
        return;
      }
    }
    if (!S.qpHintShown) {
      S.qpHintShown = true;
      floatText('퀵턴!', COLS * S.cell * 0.5, S.cell * 1.2, 'quick');
    }
  }

  function softDropOne(scoreIt) {
    if (!S.pair) return false;
    var np = C.tryMove(S.board, S.pair, 0, 1);
    if (!np) return false;
    S.pair = np;
    // 저절로 내려가는 칸은 점수가 아니다 — 손으로 내렸을 때만 1점(원작처럼 점수는 터뜨린 데서 나온다)
    if (scoreIt !== false) addScore(1);
    return true;
  }

  function softDrop() {
    if (!S.pair || S.phase !== 'playing' || S.anim) return;
    if (softDropOne()) S.dropAccum = 0;
  }

  function hardDrop() {
    if (!S.pair || S.phase !== 'playing' || S.anim) return;
    var p = C.hardDrop(S.board, S.pair);
    if (!p) return;
    var dist = p.y - S.pair.y;
    S.pair = p;
    S.pairY = p.y;
    addScore(dist * 2);
    var cells = C.pairCells(p);
    for (var i = 0; i < cells.length; i++) {
      var pos = boardXY(cells[i].r, cells[i].c);
      for (var k = 0; k < 3; k++) {
        S.fx.particles.push({
          x: pos.x + (Math.random() - 0.5) * S.cell * 0.5,
          y: pos.y + S.cell * 0.3,
          vx: (Math.random() - 0.5) * 120,
          vy: -40 - Math.random() * 60,
          r: S.cell * 0.05,
          color: 'rgba(255,255,255,.8)',
          t0: now(), life: 260
        });
      }
    }
    lock();
  }

  function lock() {
    if (!S.pair) return;
    var locked = S.pair;
    C.lockPair(S.board, locked);
    S.pair = null;
    S.placed += 2;
    S.level = clamp(1 + Math.floor(S.placed / 22), 1, 15);
    updateHUD();
    Sound.play('drop');
    // 착지 물컹 — 젤리가 눌렸다 펴지는 탄성 + 먼지 풀썩
    var cells = C.pairCells(locked);
    for (var i = 0; i < cells.length; i++) {
      var cell = cells[i];
      if (!C.inBounds(cell.r, cell.c)) continue;
      S.fx.squash.push({ r: cell.r, c: cell.c, t0: now() + i * 18 });
      var pos = boardXY(cell.r, cell.c);
      for (var k = 0; k < 3; k++) {
        S.fx.particles.push({
          x: pos.x + (Math.random() - 0.5) * S.cell * 0.6,
          y: pos.y + S.cell * 0.34,
          vx: (Math.random() - 0.5) * 90,
          vy: -30 - Math.random() * 50,
          r: S.cell * 0.045,
          color: 'rgba(255,255,255,.7)',
          t0: now(), life: 220
        });
      }
    }
    resolve();
  }

  // 연쇄를 단계별로 애니메이션한다
  function resolve() {
    var sim = C.cloneBoard(S.board);
    var res = C.resolveChain(sim);
    if (!res.chain) {
      finishTurn();
      return;
    }
    S.anim = {
      steps: res.steps,
      i: 0,
      t: 0,
      phase: 'pop',
      total: res.chain,
      cleared: res.cleared,
      score: res.score
    };
    S.turn = { cleared: res.cleared, chain: res.chain };
    beginPopStep();
  }

  function beginPopStep() {
    var step = S.anim.steps[S.anim.i];
    for (var i = 0; i < step.pops.length; i++) {
      var p = step.pops[i];
      if (S.board[p.r][p.c] !== null) S.board[p.r][p.c] = null;
      spawnPopFx(p, i * 16);
    }
    // 터진 뿌요에 맞닿은 방해뿌요도 함께 사라진다(원작 규칙)
    if (step.ojama) {
      for (var j = 0; j < step.ojama.length; j++) {
        var o = step.ojama[j];
        if (S.board[o.r][o.c] !== null) S.board[o.r][o.c] = null;
        spawnPopFx({ r: o.r, c: o.c, color: OJAMA }, 40 + j * 12);
      }
    }
    S.anim.phase = 'pop';
    S.anim.t = 0;
    addScore(step.score);
    S.chainBest = Math.max(S.chainBest, step.chain);
    updateHUD();
    Sound.play('chain' + Math.min(step.chain, 4));
    if (step.chain >= 2) {
      var bangs = Math.min(step.chain - 1, 3);
      callout(step.chain + '연쇄' + new Array(bangs + 1).join('!'), step.chain);
      shake(step.chain);
      // 연쇄가 길수록 화면 가득 반짝이 — 단계별로 고조
      var sparks = Math.min(6 + step.chain * 4, 26);
      for (var s = 0; s < sparks; s++) {
        S.fx.particles.push({
          x: Math.random() * COLS * S.cell,
          y: S.pad + Math.random() * (ROWS - 2) * S.cell,
          vx: (Math.random() - 0.5) * 200,
          vy: -80 - Math.random() * 160,
          r: S.cell * (0.03 + Math.random() * 0.05),
          color: ['#fff6c4', '#ffd166', '#ff8fb8', '#9be7ff'][s % 4],
          t0: now(), life: 520 + Math.random() * 320
        });
      }
    } else {
      var pos = boardXY(step.pops[0].r, step.pops[0].c);
      floatText('+' + step.score, pos.x, pos.y);
    }
  }

  function stepAnimation(dt) {
    if (!S.anim) return;
    S.anim.t += dt;
    var step = S.anim.steps[S.anim.i];
    if (S.anim.phase === 'pop' && S.anim.t >= 250) {
      // 중력
      C.applyGravity(S.board);
      for (var i = 0; i < step.moves.length; i++) {
        var m = step.moves[i];
        S.fx.falls.push({
          c: m.c, r: m.to, from: m.from, color: m.color,
          t0: now(), dur: 170, delay: 0
        });
      }
      S.anim.phase = 'fall';
      S.anim.t = 0;
    } else if (S.anim.phase === 'fall' && S.anim.t >= 165) {
      S.anim.i++;
      if (S.anim.i < S.anim.steps.length) {
        beginPopStep();
      } else {
        S.anim = null;
        finishTurn();
      }
    }
  }

  function finishTurn() {
    if (S.phase !== 'playing') return;

    var cleared = S.turn ? S.turn.cleared : 0;
    var chain = S.turn ? S.turn.chain : 0;
    S.turn = null;
    var allClear = C.isCleared(S.board);

    if (allClear && cleared > 0) {
      addScore(600);
      callout('전멸 보너스!', 4);
      Sound.play('chain4');
      shake(3);
      for (var i = 0; i < 60; i++) {
        S.fx.particles.push({
          x: Math.random() * COLS * S.cell,
          y: Math.random() * ROWS * S.cell,
          vx: (Math.random() - 0.5) * 260,
          vy: -120 - Math.random() * 220,
          r: S.cell * (0.04 + Math.random() * 0.08),
          color: ['#fff6c4', '#ff5f9e', '#7bdff2', '#6ee787'][i % 4],
          t0: now(), life: 900
        });
      }
      window.setTimeout(function () {
        if (S.phase === 'playing' || S.phase === 'ready') floatText('전멸!', COLS * S.cell * 0.5, S.cell * 2.2, 'big');
      }, 220);
    }

    var units = ojamaEnabled() ? C.garbageFor(cleared, chain, allClear && cleared > 0) : 0;
    var duel = S.mode === 'vs' || S.mode === 'remote';
    if (S.mode === 'vs' && units > 0) {
      var absorbed = Math.min(units, S.pending);
      S.pending -= absorbed;
      units -= absorbed;
      if (units > 0 && S.ai) {
        S.ai.pending += units;
        floatText('😈+' + units, COLS * S.cell * 0.5, S.cell * 0.6);
      }
      updateOjamaUI();
    }

    // 피클 대전 — 상대에게 보낼 방해뿌요. 내게 올 예고와 먼저 상쇄한다.
    if (S.mode === 'remote' && units > 0) {
      var b = battle();
      var offset = Math.min(units, S.pending);
      S.pending -= offset;
      units -= offset;
      if (offset > 0 && b) b.consume(offset);
      if (units > 0) {
        if (b) b.attack(units);
        floatText('😈+' + units, COLS * S.cell * 0.5, S.cell * 0.6);
        Sound.play('ojama');
      } else if (offset > 0) {
        floatText('상쇄!', COLS * S.cell * 0.5, S.cell * 0.6);
      }
      updateOjamaUI();
    }

    if (duel && S.pending > 0) {
      var n = Math.min(S.pending, 30);
      S.pending -= n;
      if (S.mode === 'remote' && battle()) battle().consume(n);
      rainOjama(n);
      updateOjamaUI();
      Sound.play('ojama');
      shake(2);
      window.setTimeout(function () {
        if (S.phase === 'playing') afterOjama();
      }, 420);
      return;
    }
    afterOjama();
  }

  function rainOjama(n) {
    var placed = C.dropGarbage(S.board, n, S.rng);
    for (var i = 0; i < placed.length; i++) {
      var p = placed[i];
      S.fx.falls.push({
        c: p.c, r: p.r, from: -1.5 - i * 0.15,
        color: OJAMA, t0: now(), dur: 260, delay: i * 22
      });
    }
  }

  function afterOjama() {
    if (S.phase !== 'playing') return;
    if (C.isGameOver(S.board)) { endGame('lose'); return; }
    spawn();
  }

  /* -------------------------------------------------------------------- AI */
  function updateAI(dt) {
    var ai = S.ai;
    if (!ai || S.phase !== 'playing') return;
    ai.timer += dt;
    if (ai.timer >= ai.think) {
      ai.timer = 0;
      aiTurn();
    }
  }

  function aiTurn() {
    var ai = S.ai;
    var colors = C.nextFromQueue(ai.queue, ai.rng, S.colorCount);
    var best = C.aiChooseFast(ai.board, colors, ai.skill, ai.rng);
    if (!best) { endGame('win'); return; }
    C.lockPair(ai.board, best.pair);
    var res = C.resolveChain(ai.board);
    if (res.chain >= 2) {
      ai.chain = res.chain;
      S.aiFlash = 1;
      floatText(res.chain + '연쇄', COLS * S.cell * 0.82, S.cell * 2.4);
    }
    var units = S.ojamaOn ? C.garbageFor(res.cleared, res.chain, C.isCleared(ai.board) && res.cleared > 0) : 0;
    if (units > 0) {
      var absorbed = Math.min(units, ai.pending);
      ai.pending -= absorbed;
      units -= absorbed;
      if (units > 0) {
        S.pending += units;
        updateOjamaUI();
        Sound.play('ojama');
        shake(1.5);
      }
    }
    if (ai.pending > 0) {
      C.dropGarbage(ai.board, Math.min(ai.pending, 24), ai.rng);
      ai.pending = 0;
      updateOjamaUI();
    }
    if (C.isGameOver(ai.board)) { endGame('win'); return; }
  }

  /* ------------------------------------------------------------------- end */
  function endGame(result) {
    if (S.phase === 'over') return;
    S.phase = 'over';
    S.result = result;
    S.pair = null;
    if (result === 'lose') Sound.play('gameover');
    else Sound.play('chain4');
    S.newRecord = S.score > S.best;
    if (S.newRecord) {
      S.best = S.score;
      try { localStorage.setItem('puyo.best', String(S.best)); } catch (e) {}
    }
    updateHUD();
    // 피클 대전은 서버가 승패를 알려 줄 때 결과 카드를 연다(duel.js).
    if (S.mode === 'remote' && battle()) { battle().onGameOver(result); return; }
    showOver();
  }

  /* --------------------------------------------------------------- overlay */
  function chunk(html) { overlay.innerHTML = html; overlay.classList.add('open'); }

  function showMenu() {
    S.phase = 'menu';
    document.body.classList.remove('battle');
    $('roomChip').hidden = true;
    renderOjamaChip();
    var modeChips = [
      { v: 'solo', label: '혼자 하기', sub: '끝없이 도전' },
      { v: 'vs', label: 'AI 대전', sub: '피클 AI와 대결' },
      { v: 'remote', label: '피클 대전', sub: '친구와 원격' }
    ].map(function (m) {
      return '<button class="chip" type="button" data-cmd="mode:' + m.v + '" aria-pressed="' + (S.mode === m.v) + '">' +
        m.label + '<small>' + m.sub + '</small></button>';
    }).join('');
    var colorChips = [
      { v: '4', label: '4색', sub: '쉬움 · 7세 추천' },
      { v: '5', label: '5색', sub: '표준 난이도' }
    ].map(function (m) {
      return '<button class="chip" type="button" data-cmd="colors:' + m.v + '" aria-pressed="' + (String(S.colorCount) === m.v) + '">' +
        m.label + '<small>' + m.sub + '</small></button>';
    }).join('');
    var speedChips = '<div class="group"><span class="glabel">낙하 속도</span><div class="chips">' +
      ['slow', 'normal', 'fast'].map(function (k) {
        var sp = SPEEDS[k];
        return '<button class="chip" type="button" data-cmd="speed:' + k + '" aria-pressed="' + (S.speed === k) + '">' +
          sp.label + '<small>' + sp.sub + '</small></button>';
      }).join('') + '</div></div>';
    var diffChips = '';
    if (S.mode === 'vs') {
      diffChips = '<div class="group"><span class="glabel">AI 난이도</span><div class="chips">' +
        [['easy', '쉬움', '연습용'], ['normal', '보통', '할만해요'], ['hard', '어려움', '진짜 대결']].map(function (d) {
          return '<button class="chip" type="button" data-cmd="diff:' + d[0] + '" aria-pressed="' + (S.difficulty === d[0]) + '">' +
            d[1] + '<small>' + d[2] + '</small></button>';
        }).join('') + '</div></div>' +
        '<div class="group"><span class="glabel">방해뿌요</span><div class="chips">' +
        [['on', '켜기', '연쇄로 서로 공격'], ['off', '끄기', '순수 점수 대결']].map(function (o) {
          var on = o[0] === 'on';
          return '<button class="chip" type="button" data-cmd="ojama:' + o[0] + '" aria-pressed="' + (on === !!S.ojamaOn) + '">' +
            o[1] + '<small>' + o[2] + '</small></button>';
        }).join('') + '</div></div>';
    }
    var remoteNote = S.mode === 'remote'
      ? '<div class="hint hint-battle">🔴 <b>피클 대전</b> — 둘 다 이 미니앱을 열고 같은 방에 들어가면 서버 시계로 <b>3·2·1</b> 동시 출발! 상대 보드는 왼쪽 위에 보이고, 연쇄를 지으면 상대에게 <b>방해뿌요</b>가 떨어져요. 방해뿌요 <b>ON/OFF</b>는 방을 만들 때 정해요!</div>'
      : '';
    chunk(
      '<div class="card">' +
      '<h1>뿌요뿌요</h1>' +
      '<p class="sub">말랑 젤리를 4개 이상 붙이면<br>펑! 터지면서 연쇄가 시작돼요</p>' +
      '<div class="group"><span class="glabel">모드</span><div class="chips">' + modeChips + '</div></div>' +
      '<div class="group"><span class="glabel">색상 수</span><div class="chips">' + colorChips + '</div></div>' +
      speedChips +
      diffChips +
      remoteNote +
      '<button class="primary" type="button" data-cmd="start">' + (S.mode === 'remote' ? '🎮 대전방 열기' : '▶ 시작!') + '</button>' +
      '<div class="best-line"><div>최고점<b>' + S.best.toLocaleString('ko-KR') + '</b></div>' +
      (S.ai ? '' : '') + '</div>' +
      '<div class="hint">◀ ▶ 이동 · ↻ ↺ 회전 · <b>쾅!</b> 한번에 내리기<br>화면을 밀거나 살짝 눌러도 조작할 수 있어요. 키보드: ← → / Z X / Space</div>' +
      '</div>'
    );
  }

  function showOver() {
    var win = S.result === 'win';
    chunk(
      '<div class="card">' +
      '<div class="hero-emoji">' + (win ? '🏆' : '😵') + '</div>' +
      '<h1>' + (win ? '이겼다!' : '뿌요가 가득!') + '</h1>' +
      '<p class="sub">' + (win ? '피클 AI를 쓰러뜨렸어요!' : '다음엔 더 길게 연쇄해 봐요') + '</p>' +
      (S.newRecord ? '<div class="badge">🎉 신기록!</div>' : '') +
      '<div class="big-score">' + S.score.toLocaleString('ko-KR') + '</div>' +
      '<div class="result-rows">' +
      '<div>최고 연쇄<b>' + S.chainBest + '</b></div>' +
      '<div>레벨<b>' + S.level + '</b></div>' +
      '<div>최고점<b>' + S.best.toLocaleString('ko-KR') + '</b></div>' +
      '</div>' +
      '<button class="primary" type="button" data-cmd="start">🔁 다시 하기</button>' +
      '<button class="ghost" type="button" data-cmd="menu">모드 바꾸기</button>' +
      '</div>'
    );
  }

  function showPause() {
    var remote = S.mode === 'remote';
    var opp = remote && battle() ? battle().oppInfo() : null;
    chunk(
      '<div class="card">' +
      '<div class="hero-emoji">' + (remote ? '⏳' : '💤') + '</div>' +
      '<h1>' + (remote ? '잠깐 멈춤' : '잠깐 쉬는 중') + '</h1>' +
      '<p class="sub">' + (remote ? '대전 중이에요 — 상대는 계속하고 있어요' : '숨 고르고 다시 시작해요') + '</p>' +
      '<div class="big-score">' + S.score.toLocaleString('ko-KR') + '</div>' +
      (remote && opp ? '<div class="best-line"><div>상대 점수<b>' + opp.score.toLocaleString('ko-KR') + '</b></div></div>' : '') +
      '<button class="primary" type="button" data-cmd="resume">▶ 계속하기</button>' +
      (remote
        ? '<button class="ghost" type="button" data-cmd="forfeit">🏳️ 기권하고 나가기</button>'
        : '<button class="ghost" type="button" data-cmd="start">처음부터</button>' +
          '<button class="ghost" type="button" data-cmd="menu">모드 바꾸기</button>') +
      '</div>'
    );
  }

  function togglePause() {
    if (S.phase === 'playing') {
      S.phase = 'paused';
      showPause();
      Sound.stopBGM();
    } else if (S.phase === 'paused') {
      S.phase = 'playing';
      overlay.classList.remove('open');
      overlay.innerHTML = '';
      if (Sound.bgmOn) Sound.playBGM();
    }
    renderOjamaChip();
  }

  overlay.addEventListener('click', function (e) {
    var btn = e.target.closest('[data-cmd]');
    if (!btn) return;
    var cmd = btn.getAttribute('data-cmd');
    Sound.unlock();
    if (cmd === 'start') {
      if (S.mode === 'remote' && battle()) { battle().openLobby(); return; }
      startGame();
      return;
    }
    if (cmd === 'forfeit' && battle()) { battle().forfeit(); return; }
    if (cmd === 'resume') { togglePause(); return; }
    if (cmd === 'menu') { showMenu(); return; }
    if (cmd.indexOf('mode:') === 0) {
      S.mode = cmd.slice(5);
      if (S.mode === 'remote' && battle()) { battle().openLobby(); return; }
      document.body.classList.remove('battle');
      showMenu();
      return;
    }
    if (cmd.indexOf('colors:') === 0) {
      S.colorCount = parseInt(cmd.slice(7), 10) === 5 ? 5 : 4;
      saveSetting('puyo.colors', S.colorCount);
      showMenu();
      return;
    }
    if (cmd.indexOf('diff:') === 0) {
      var d = cmd.slice(5);
      S.difficulty = (d === 'normal' || d === 'hard') ? d : 'easy';
      saveSetting('puyo.difficulty', S.difficulty);
      showMenu();
      return;
    }
    if (cmd.indexOf('speed:') === 0) {
      var sp = cmd.slice(6);
      S.speed = SPEEDS[sp] ? sp : 'normal';
      saveSetting('puyo.speed', S.speed);
      showMenu();
      return;
    }
    if (cmd.indexOf('ojama:') === 0) {
      S.ojamaOn = cmd.slice(6) !== 'off';
      saveSetting('puyo.ojama', S.ojamaOn ? '1' : '0');
      showMenu();
      return;
    }
  });

  /* ---------------------------------------------------------------- input */
  var REPEATABLE = { left: 1, right: 1, down: 1 };

  function doAction(act) {
    if (S.phase === 'menu') return;
    if (S.phase === 'paused') return;
    if (act === 'left') moveBy(-1);
    else if (act === 'right') moveBy(1);
    else if (act === 'down') softDrop();
    else if (act === 'rotL') rotate(-1);
    else if (act === 'rotR') rotate(1);
    else if (act === 'hard') hardDrop();
  }

  Array.prototype.forEach.call(document.querySelectorAll('[data-act]'), function (btn) {
    var act = btn.getAttribute('data-act');
    var delayTimer = null, repeatTimer = null;
    function stop() {
      btn.classList.remove('pressed');
      if (delayTimer) { clearTimeout(delayTimer); delayTimer = null; }
      if (repeatTimer) { clearInterval(repeatTimer); repeatTimer = null; }
      S.softHeld = false;
    }
    btn.addEventListener('pointerdown', function (e) {
      e.preventDefault();
      Sound.unlock();
      btn.classList.add('pressed');
      doAction(act);
      if (REPEATABLE[act]) {
        if (act === 'down') S.softHeld = true;
        delayTimer = window.setTimeout(function () {
          repeatTimer = window.setInterval(function () { doAction(act); }, 90);
        }, 220);
      }
    });
    ['pointerup', 'pointercancel', 'pointerleave', 'lostpointercapture'].forEach(function (ev) {
      btn.addEventListener(ev, stop);
    });
    btn.addEventListener('contextmenu', function (e) { e.preventDefault(); });
  });

  // 화면 스와이프 / 탭
  //  한 번 밀면 **정확히 한 칸**. 손가락이 움직인 방향을 먼저 정해(축 고정) 그 방향만 따르고,
  //  칸을 옮길 때마다 그 자리를 새 기준점으로 삼아 먼 거리를 한 번에 밀어도 두 칸이 되지 않는다.
  var SWIPE_MIN = 30;        // 최소 이동 거리(px) — 칸 크기가 작아도 이보다 가깝게는 안 움직인다
  var SWIPE_MAX = 44;
  var SWIPE_COOLDOWN = 90;   // 연속 이동 최소 간격(ms)
  var SWIPE_RATIO = 1.5;     // 세로로 인정하려면 가로보다 이만큼 커야(약 34도)
  var touch = null;

  function swipeStep() {
    return clamp(S.cell * 0.9, SWIPE_MIN, SWIPE_MAX);
  }

  boardCanvas.addEventListener('pointerdown', function (e) {
    Sound.unlock();
    if (S.phase !== 'playing') return;
    // 손가락이 보드 밖으로 나가도 계속 따라가게 (가장자리 스와이프가 끊기지 않게)
    try { if (boardCanvas.setPointerCapture) boardCanvas.setPointerCapture(e.pointerId); } catch (err) {}
    touch = {
      x: e.clientX, y: e.clientY,
      sx: e.clientX, sy: e.clientY,
      t: performance.now(),
      used: false,
      axis: null,
      lastAt: 0
    };
  });

  boardCanvas.addEventListener('pointermove', function (e) {
    if (!touch || S.phase !== 'playing') return;
    var step = swipeStep();
    var t = performance.now();
    var dx = e.clientX - touch.x;
    var dy = e.clientY - touch.y;

    // 아직 방향을 안 정했으면 이번 동작의 방향을 하나로 고정한다
    if (!touch.axis) {
      if (Math.abs(dx) >= step && Math.abs(dx) > Math.abs(dy) * 1.15) touch.axis = 'x';
      else if (Math.abs(dy) >= step && Math.abs(dy) > Math.abs(dx) * SWIPE_RATIO) touch.axis = 'y';
      else return;
    }

    if (touch.axis === 'x') {
      dx = e.clientX - touch.x;
      if (Math.abs(dx) < step) return;
      if (t - touch.lastAt < SWIPE_COOLDOWN) return;
      moveBy(dx > 0 ? 1 : -1);          // 한 번에 한 칸만
      touch.x = e.clientX;              // 기준점을 지금 손가락 자리로
      touch.lastAt = t;
      touch.used = true;
    } else {
      dy = e.clientY - touch.y;
      if (dy < step) return;
      if (t - touch.lastAt < 55) return;
      softDrop();
      touch.y = e.clientY;
      touch.lastAt = t;
      touch.used = true;
    }
  });

  function endTouch(e) {
    if (!touch) return;
    var dtms = performance.now() - touch.t;
    var dx = e.clientX - touch.sx;
    var dy = e.clientY - touch.sy;
    var step = swipeStep();
    var adx = Math.abs(dx), ady = Math.abs(dy);
    var small = Math.min(12, step * 0.4);
    if (adx < small && ady < small && dtms < 280) {
      rotate(1);                                      // 살짝 톡 — 회전
    } else if (touch.axis !== 'x' && dy > step * 2.2 && ady > adx * 1.8 && dtms < 360) {
      hardDrop();                                     // 아래로 쓱 — 한번에 내리기
    }
    touch = null;
  }
  boardCanvas.addEventListener('pointerup', endTouch);
  boardCanvas.addEventListener('pointercancel', function () { touch = null; });

  window.addEventListener('keydown', function (e) {
    if (e.key === 'Enter' && (S.phase === 'menu' || S.phase === 'over')) {
      if (S.mode === 'remote' && battle()) { battle().openLobby(); e.preventDefault(); return; }
      startGame();
      return;
    }
    if (e.key === ' ' && S.phase === 'menu') {
      if (S.mode === 'remote' && battle()) { battle().openLobby(); e.preventDefault(); return; }
      startGame();
      e.preventDefault();
      return;
    }
    if (e.key === 'p' || e.key === 'P' || e.key === 'Escape') { togglePause(); return; }
    if (S.phase !== 'playing') return;
    if (e.key === 'ArrowLeft') { moveBy(-1); e.preventDefault(); }
    else if (e.key === 'ArrowRight') { moveBy(1); e.preventDefault(); }
    else if (e.key === 'ArrowDown') { softDrop(); e.preventDefault(); }
    else if (e.key === 'ArrowUp' || e.key === 'x' || e.key === 'X') { rotate(1); e.preventDefault(); }
    else if (e.key === 'z' || e.key === 'Z') { rotate(-1); e.preventDefault(); }
    else if (e.key === ' ') { hardDrop(); e.preventDefault(); }
  });

  $('btn-bgm').addEventListener('click', function () {
    Sound.unlock();
    Sound.setBGM(!Sound.bgmOn);
  });
  $('btn-sfx').addEventListener('click', function () {
    Sound.unlock();
    Sound.setSFX(!Sound.sfxOn);
  });
  $('btn-pause').addEventListener('click', function () {
    Sound.unlock();
    if (S.phase === 'playing' || S.phase === 'paused') togglePause();
  });

  document.addEventListener('visibilitychange', function () {
    if (document.hidden) {
      Sound.stopBGM();
      if (S.phase === 'playing') togglePause();
    } else if (S.phase === 'playing' && Sound.bgmOn) {
      Sound.playBGM();
    }
  });

  window.addEventListener('resize', function () { fitAll(); });
  window.addEventListener('orientationchange', function () {
    window.setTimeout(fitAll, 200);
  });

  /* ------------------------------------------------------------------ loop */
  function update(dt) {
    S.time += dt;
    if (S.aiFlash > 0) S.aiFlash = Math.max(0, S.aiFlash - dt / 400);

    if (S.phase !== 'playing') return;

    updateAI(dt);

    if (S.anim) {
      stepAnimation(dt);
      return;
    }
    if (!S.pair) return;

    // 시각적 낙하 보간
    S.pairY += (S.pair.y - S.pairY) * Math.min(1, dt / 38);
    if (Math.abs(S.pair.y - S.pairY) > 3.2) S.pairY = S.pair.y;

    var canFall = C.tryMove(S.board, S.pair, 0, 1) !== null;
    if (!canFall) {
      S.lockAccum += dt;
      if (S.lockAccum > 150) lock();
      return;
    }
    S.lockAccum = 0;
    var interval = S.softHeld ? 55 : dropInterval();
    S.dropAccum += dt;
    var guard = 0;
    while (S.dropAccum >= interval && guard < 8) {
      S.dropAccum -= interval;
      guard++;
      if (!softDropOne(false)) break;
    }
  }

  function frame(ts) {
    if (!S.last) S.last = ts;
    var dt = Math.min(60, ts - S.last);
    S.last = ts;
    if (S.phase !== 'paused') update(dt);
    else S.time += dt;
    render();
    window.requestAnimationFrame(frame);
  }

  /* -------------------------------------------------- 피클 대전 (duel.js 쪽) */
  // 보드 스냅샷 — 13줄 × 6칸 문자(. 빈칸 / r,g,b,y,p 색 / o 방해뿌요). 서버와 같은 모양.
  var CELL_CODE = ['.', 'r', 'g', 'b', 'y', 'p'];

  function packBoard(board) {
    if (!board) return null;
    var rows = [];
    for (var r = 0; r < ROWS; r++) {
      var line = '';
      for (var c = 0; c < COLS; c++) {
        var v = board[r][c];
        line += (v === null || v === undefined) ? '.' : (v === OJAMA ? 'o' : CELL_CODE[v + 1]);
      }
      rows.push(line);
    }
    return rows;
  }

  function unpackBoard(rows) {
    if (!rows || !rows.length) return null;
    var board = C.createBoard();
    for (var r = 0; r < ROWS && r < rows.length; r++) {
      var line = String(rows[r] || '');
      for (var c = 0; c < COLS && c < line.length; c++) {
        var ch = line.charAt(c);
        if (ch === '.' || ch === ' ') board[r][c] = null;
        else if (ch === 'o') board[r][c] = OJAMA;
        else {
          var i = CELL_CODE.indexOf(ch);
          board[r][c] = i > 0 ? i - 1 : null;
        }
      }
    }
    return board;
  }

  // 대전 판을 연다 — 보드만 비워 두고 첫 뿌요는 서버가 정한 시작 시각에(beginPlay)
  function beginBattle(opts) {
    opts = opts || {};
    S.mode = 'remote';
    // 방 규칙 — 방장이 정한 색상 수·낙하 속도·방해뿌요를 양쪽에 똑같이 강제한다
    S.battleColors = opts.colors ? (parseInt(opts.colors, 10) === 5 ? 5 : 4) : null;
    S.battleSpeed = SPEEDS[opts.speed] ? opts.speed : null;
    S.battleOjama = opts.ojama === undefined || opts.ojama === null ? true : !!Number(opts.ojama);
    startGame({ seed: opts.seed, wait: true });
    S.phase = 'ready';
    if (opts.name) $('oppLabel').textContent = opts.name;
    $('oppScoreBox').hidden = false;
    $('oppScore').textContent = '0';
    $('aiPanel').hidden = false;
    $('roomChip').hidden = !opts.code;
    if (opts.code) $('roomChipCode').textContent = opts.code;
    updateOjamaUI();
    renderOjamaChip();
  }

  function beginPlay() {
    if (S.phase === 'playing') return;
    S.phase = 'playing';
    S.pair = null;
    S.pending = S.pending || 0;
    spawn();
  }

  // 새로고침으로 대전에 다시 들어왔을 때 — 서버에 신고해 둔 내 판·점수를 그대로 되살린다
  function restoreBoard(rows, scoreValue, chainValue) {
    var b = unpackBoard(rows);
    if (!b) return false;
    S.board = b;
    S.score = Math.max(0, Math.round(Number(scoreValue) || 0));
    S.chainBest = Math.max(0, Math.round(Number(chainValue) || 0));
    S.anim = null;
    S.turn = null;
    S.fx = { falls: [], pops: [], particles: [], flashes: [], squash: [] };
    updateHUD();
    return true;
  }

  function stopBattle() {
    if (S.phase === 'playing' || S.phase === 'ready' || S.phase === 'paused') S.phase = 'over';
    S.pair = null;
    renderOjamaChip();
  }

  window.PuyoGame = {
    state: function () { return S; },
    colors: function () { return S.colorCount; },
    setColors: function (n) {
      S.colorCount = parseInt(n, 10) === 5 ? 5 : 4;
      saveSetting('puyo.colors', S.colorCount);
    },
    speed: function () { return S.speed; },
    speedMs: function () { return dropInterval(); },
    ojama: function () { return !!S.ojamaOn; },
    setOjamaPref: function (on) {
      S.ojamaOn = !!on;
      saveSetting('puyo.ojama', S.ojamaOn ? '1' : '0');
    },
    roomOjama: function () { return !!S.battleOjama; },
    setRoomOjama: function (on) {
      S.battleOjama = !!on;
      renderOjamaChip();
    },
    liveColors: liveColors,
    liveSpeed: liveSpeedKey,
    speedLabel: speedLabel,
    roomRule: roomRuleText,
    setSpeed: function (key) {
      S.speed = SPEEDS[key] ? key : 'normal';
      saveSetting('puyo.speed', S.speed);
    },
    mode: function () { return S.mode; },
    phase: function () { return S.phase; },
    score: function () { return S.score; },
    chain: function () { return S.chainBest; },
    best: function () { return S.best; },
    boardPack: function () { return packBoard(S.board); },
    unpackBoard: unpackBoard,
    beginBattle: beginBattle,
    beginPlay: beginPlay,
    restoreBoard: restoreBoard,
    stopBattle: stopBattle,
    setIncoming: function (n) {
      S.pending = Math.max(0, Math.round(Number(n) || 0));
      updateOjamaUI();
    },
    incoming: function () { return S.pending; },
    setRoomChip: function (code) {
      $('roomChip').hidden = !code;
      if (code) $('roomChipCode').textContent = code;
    },
    setOppPanel: function (name) {
      if (name) $('oppLabel').textContent = name;
      $('oppScoreBox').hidden = false;
      $('aiPanel').hidden = false;
    },
    countdown: function (on) { $('countdown').hidden = !on; },
    card: chunk,
    openOverlay: function (html) { chunk(html); },
    closeOverlay: function () { overlay.classList.remove('open'); overlay.innerHTML = ''; },
    overlayOpen: function () { return overlay.classList.contains('open'); },
    callout: callout,
    toast: function (msg) { floatText(msg, COLS * S.cell * 0.5, S.cell * 1.8); },
    sfx: function (n) { Sound.play(n); },
    unlock: function () { Sound.unlock(); },
    showMenu: showMenu,
    resize: fitAll,
    updOjama: updateOjamaUI
  };

  /* ------------------------------------------------------------------ init */
  Sound.init();
  fitAll();
  updateHUD();
  showMenu();
  window.requestAnimationFrame(frame);

  // 디버그/테스트용 (콘솔에서 확인)
  window.__PUYO__ = S;
  window.__PUYO_CORE__ = C;
})();
