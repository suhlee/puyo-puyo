/* 뿌요뿌요 — 🟣 피클 대전 (두 사람 원격 대전)
 *
 * app.py 가 방·시작 시각·방해뿌요를 들고 있고, 이 화면은
 *   · 방 만들기 / 코드로 참가 / 빠른 대전
 *   · 양쪽 준비 완료 → 서버가 정한 시작 시각까지 3 → 2 → 1 → 시작! (양쪽 동시)
 *   · 대전 중 1초 간격으로 내 보드(6×13)·점수·연쇄를 올리고, 상대 보드를 받아 왼쪽 위 미니 보드에 그린다
 *   · 연쇄로 만든 방해뿌요를 상대에게 보내고(상쇄 포함), 내게 온 것은 다음 찌지에 위에서 떨어진다
 *   · 한쪽이 차서 터지면 서버가 승패를 정하고 결과 카드를 띄운다
 * 를 맡는다. 혼자 하기·AI 대전 판은 app.js 가 그대로 들고 있고, 이 모듈은 대전 판만 따로 연다.
 */
(function () {
  'use strict';

  var G = window.PuyoGame;
  if (!G) return;

  var POLL_IDLE = 1000;      // 로비·대기·결과
  var POLL_FAST = 400;       // 카운트다운
  var SYNC_MS = 1000;        // 대전 중 보드 동기화 (0.8~1.2초)
  var SYNC_GAP = 220;        // 연속 요청 최소 간격
  var NAME_KEY = 'puyo.name';
  var ROOM_KEY = 'puyo.room';     // 대전 중이던 방 — 새로고침·앱 전환으로 페이지가 다시 열려도 이어서 하려고
  // 로비의 낙하 속도 칩 — [서버 값, 이름, 설명, 칩 id 꼬리]
  var SPEED_META = [
    ['slow', '느림', '아이와 천천히', 'Slow'],
    ['normal', '보통', '기본 속도', 'Normal'],
    ['fast', '빠름', '숙련자용', 'Fast']
  ];

  var S = {
    active: false,
    screen: 'off',          // off | lobby | wait | result
    phase: 'off',           // off | lobby | waiting | countdown | playing | over
    room: null,
    colors: G.colors(),     // 색상 수 — 방을 만들 때 방장이 정한다(처음엔 내 설정)
    speed: G.speed(),       // 낙하 속도 slow / normal / fast
    ojama: G.ojama() ? 1 : 0,   // 방해뿌요 규칙 — 방을 만들 때 방장이 정한다(기본=내 설정)
    seed: null,
    me: null,
    opp: null,
    result: null,
    meName: '',
    startAt: 0,             // 이 기기 시계 기준 시작 시각
    cdShown: null,
    cdTimer: null,
    timer: null,
    inFlight: false,
    lastReqAt: 0,
    outbox: [],             // 아직 서버가 못 받은 방해뿌요
    outSeq: 0,
    pendingConsume: 0,      // 내가 떨어뜨렸다고 알릴 방해뿌요
    inflightConsume: 0,     // 보냈지만 응답 전인 몫
    boardOpen: false,
    playing: false,
    overSent: false,
    oppBoard: null,
    oppFlashAt: 0,
    lastOppChain: 0,
    lastOppScore: 0,
    note: '',
    muted: false,
    resume: false          // 새로고침 뒤 이 방으로 되돌아오는 중 — 서버에 있던 내 판을 한 번 되살린다
  };

  var el = {};

  function grab() {
    el.overlay = document.getElementById('overlay');
    el.cd = document.getElementById('countdown');
    el.cdNum = document.getElementById('cdNum');
    el.cdTip = document.getElementById('cdTip');
  }

  /* ── 서버 ───────────────────────────────────────────────────────── */
  function api(path, body) {
    var opt = { method: body === undefined ? 'GET' : 'POST', headers: {}, cache: 'no-store' };
    if (body !== undefined) {
      opt.headers['Content-Type'] = 'application/json';
      opt.body = JSON.stringify(body);
    }
    return fetch('api/' + path, opt).then(function (res) {
      return res.json().then(function (json) {
        if (!json || json.ok !== true) {
          var err = new Error((json && json.message) || '요청을 처리하지 못했어요.');
          err.code = json && json.code;
          throw err;
        }
        return json;
      }, function () {
        throw new Error('서버 응답을 읽지 못했어요.');
      });
    });
  }

  /* ── 방 규칙 ─────────────────────────────────────────────────────── */
  // 로비에서 방장이 고른 규칙(색상 수·낙하 속도·방해뿌요)을 한 줄로
  function ruleText() {
    return S.colors + '색 · ' + G.speedLabel(S.speed) + ' · ' + (S.ojama ? '방해 ON' : '방해 OFF');
  }

  function ruleNote() {
    return '방 규칙: ' + ruleText() +
      (S.ojama
        ? ' — 연쇄를 지으면 상대에게 방해뿌요가 날아가요.'
        : ' — 방해 없이 순수 점수·생존 대결! (참가하면 그 방 규칙을 따라요)');
  }

  // 내 설정으로 되돌린다 — 방에서 나온 뒤 다음 방 만들 때 쓰는 값
  function resetRules() {
    S.colors = G.colors();
    S.speed = G.speed();
    S.ojama = G.ojama() ? 1 : 0;
  }

  function savedName() {
    try { return localStorage.getItem(NAME_KEY) || ''; } catch (e) { return ''; }
  }
  function keepName(v) {
    try { localStorage.setItem(NAME_KEY, v); } catch (e) {}
  }

  function savedRoom() {
    try { return localStorage.getItem(ROOM_KEY) || ''; } catch (e) { return ''; }
  }
  function keepRoom(code) {
    try { localStorage.setItem(ROOM_KEY, code || ''); } catch (e) {}
  }
  function clearRoom() {
    try { localStorage.removeItem(ROOM_KEY); } catch (e) {}
  }

  /* ── 카운트다운 ─────────────────────────────────────────────────── */
  function setCd(text) {
    if (!el.cdNum) return;
    el.cdNum.textContent = text;
    el.cdNum.classList.remove('pop');
    void el.cdNum.offsetWidth;
    el.cdNum.classList.add('pop');
  }

  function openCountdown() {
    if (el.cd) el.cd.hidden = false;
    if (S.cdTimer) return;
    S.cdShown = null;
    tickCd();
    S.cdTimer = setInterval(tickCd, 110);
  }

  function closeCountdown() {
    if (S.cdTimer) clearInterval(S.cdTimer);
    S.cdTimer = null;
    if (el.cd) el.cd.hidden = true;
  }

  function tickCd() {
    if (!S.active) { closeCountdown(); return; }
    var left = S.startAt - Date.now();
    if (!S.startAt) return;
    if (left <= 0) {
      if (S.cdShown !== 0) {
        S.cdShown = 0;
        setCd('시작!');
        if (el.cdTip) el.cdTip.textContent = '지금!';
        G.sfx('chain2');
        window.setTimeout(function () {
          if (S.cdShown !== 0) return;
          closeCountdown();
          startPlay();
        }, 360);
      }
      return;
    }
    var n = Math.min(3, Math.ceil(left / 1000));
    if (S.cdShown !== n) {
      S.cdShown = n;
      setCd(String(n));
      if (el.cdTip) el.cdTip.textContent = '동시에 시작!';
      G.sfx('rotate');
    }
  }

  /* ── 판 열기/닫기 ───────────────────────────────────────────────── */
  function ensureBoard() {
    if (S.boardOpen) return;
    S.boardOpen = true;
    S.playing = false;
    S.overSent = false;
    S.oppBoard = null;
    S.lastOppChain = 0;
    S.lastOppScore = 0;
    G.closeOverlay();
    G.beginBattle({
      seed: S.seed,
      colors: S.colors,
      speed: S.speed,
      ojama: S.ojama,
      name: S.opp ? S.opp.name : '상대',
      code: S.room
    });
    G.setOppPanel(S.opp ? S.opp.name : '상대');
  }

  function startPlay() {
    if (S.playing) return;
    S.playing = true;
    S.overSent = false;
    G.beginPlay();
    G.callout('같이 시작!', 3);
    schedule(80);
  }

  function resetRound() {
    S.boardOpen = false;
    S.playing = false;
    S.overSent = false;
    S.resume = false;
    S.outbox = [];
    S.pendingConsume = 0;
    S.inflightConsume = 0;
    S.startAt = 0;
    S.oppBoard = null;
    closeCountdown();
    G.setIncoming(0);
  }

  /* ── 상태 반영 ──────────────────────────────────────────────────── */
  function apply(p) {
    applyInner(p);
    if (!S.active) return;
    // 다음 확인 예약 — 대전 중이면 한 주기 뒤 보드 동기화, 아니면 상태 확인
    if (S.phase === 'playing') schedule(SYNC_MS);
    else if (S.phase === 'countdown') schedule(POLL_FAST);
    else schedule(POLL_IDLE);
  }

  function applyInner(p) {
    if (!S.active) return;
    if (!p || !p.room) {
      // 방이 사라졌다 (내가 나갔거나 3시간이 지남)
      var wasPlaying = S.phase === 'playing' || S.phase === 'countdown';
      S.room = null; S.me = null; S.opp = null; S.result = null; S.phase = 'lobby';
      resetRules();
      resetRound();
      if (wasPlaying) {
        G.stopBattle();
        openLobby('방이 정리됐어요. 다시 대전을 시작해 보세요.');
      } else if (S.screen !== 'lobby') {
        openLobby(S.note);
      }
      return;
    }

    // 로비로 돌아왔는데 지난 판이 남아 있으면 정리하고 새로 시작한다
    if (p.phase === 'over' && (S.screen === 'lobby' || S.screen === 'off')) {
      S.phase = 'lobby';
      api('room/leave', {}).catch(function () {});
      S.room = null;
      resetRules();
      return;
    }

    if (S.room && S.room !== p.room) resetRound();
    S.room = p.room;
    keepRoom(p.room);
    S.colors = (p.colors === 5 || p.colors === 4) ? Number(p.colors) : S.colors;
    if (p.speed && G.speedLabel(p.speed)) S.speed = p.speed;
    if (p.ojama !== undefined && p.ojama !== null) S.ojama = Number(p.ojama) ? 1 : 0;
    G.setRoomOjama(!!S.ojama);
    if (p.seed) S.seed = p.seed;
    S.me = p.me;
    S.opp = p.opp;
    S.result = p.result || null;

    if (p.start_in_ms !== null && p.start_in_ms !== undefined) {
      var want = Date.now() + Number(p.start_in_ms);
      if (!S.startAt || Math.abs(want - S.startAt) > 450) S.startAt = want;
    } else if (S.phase !== 'countdown') {
      S.startAt = 0;
    }

    // 내게 쌓인 방해뿌요 예고 (아직 서버가 모르는 내 상쇄/착지분은 빼고)
    if (p.me) {
      var incoming = Number(p.me.incoming) || 0;
      G.setIncoming(Math.max(0, incoming - S.pendingConsume - S.inflightConsume));
    }
    if (S.opp) {
      if (S.opp.chain > S.lastOppChain || S.opp.score > S.lastOppScore + 400) S.oppFlashAt = Date.now();
      S.lastOppChain = S.opp.chain;
      S.lastOppScore = S.opp.score;
      var board = G.unpackBoard(S.opp.board);
      if (board) S.oppBoard = board;
      G.setOppPanel(S.opp.name);
    }
    G.updOjama();

    if (p.phase === 'waiting') {
      if (S.boardOpen) { G.stopBattle(); }
      S.phase = 'waiting';
      closeCountdown();
      if (S.screen !== 'wait') { resetRoundForRematch(); showWait(); } else updateWait();
      return;
    }

    if (p.phase === 'countdown') {
      S.phase = 'countdown';
      ensureBoard();
      if (!S.startAt) S.startAt = Date.now() + 3200;
      openCountdown();
      return;
    }

    if (p.phase === 'playing') {
      S.phase = 'playing';
      ensureBoard();
      // 새로고침으로 다시 들어왔다 — 서버에 신고해 둔 내 판·점수로 되살린다(빈 판부터 다시 하지 않게)
      if (S.resume && p.me && p.me.board && G.restoreBoard) {
        G.restoreBoard(p.me.board, p.me.score, p.me.chain);
      }
      S.resume = false;
      if (!S.startAt) S.startAt = Date.now();
      if (S.startAt <= Date.now() + 60) startPlay();
      else openCountdown();
      return;
    }

    if (p.phase === 'over') {
      S.phase = 'over';
      S.resume = false;
      if (S.boardOpen) G.stopBattle();
      S.playing = false;
      closeCountdown();
      showResult();
      return;
    }

    // 아직 시작 전(로비) — 방에 들어와 있으면 대기 화면을 보여 준다
    if (S.screen !== 'wait') {
      S.phase = 'lobby';
      if (S.screen !== 'lobby') openLobby(S.note);
      else updateWaitless();
    }
  }

  function updateWaitless() {
    var rules = document.getElementById('btRules');
    if (rules) rules.textContent = '이 방 규칙 · ' + ruleText();
  }

  function resetRoundForRematch() {
    if (S.boardOpen) resetRound();
  }

  /* ── 폴링·동기화 ────────────────────────────────────────────────── */
  function schedule(ms) {
    clearTimeout(S.timer);
    if (!S.active) return;
    S.timer = setTimeout(step, ms);
  }

  function step() {
    if (!S.active) return;
    if (document.hidden) { schedule(POLL_IDLE); return; }
    if (S.inFlight) { schedule(120); return; }
    if (S.phase === 'playing') { doSync(); return; }
    if (S.phase === 'countdown') { pollState(POLL_FAST); return; }
    pollState(POLL_IDLE);
  }

  function pollState(ms) {
    S.inFlight = true;
    S.lastReqAt = Date.now();
    api('room/state').then(function (p) {
      S.inFlight = false;
      apply(p);
    }).catch(function (err) {
      S.inFlight = false;
      offline(err);
      schedule(Math.max(ms, POLL_IDLE));
    });
  }

  function syncSoon() {
    if (!S.active || S.phase !== 'playing' || S.inFlight) return;
    var wait = Math.max(60, SYNC_GAP - (Date.now() - S.lastReqAt));
    clearTimeout(S.timer);
    S.timer = setTimeout(function () {
      if (S.active && S.phase === 'playing' && !S.inFlight) doSync();
    }, wait);
  }

  function doSync() {
    var board = G.boardPack();
    if (!board) { schedule(SYNC_MS); return; }
    var body = {
      board: board,
      score: G.score(),
      chain: G.chain(),
      over: S.overSent ? 1 : 0,
      consume: S.pendingConsume,
      attacks: S.outbox.slice(0, 24).map(function (a) { return { id: a.id, units: a.units }; })
    };
    var sentIds = body.attacks.map(function (a) { return a.id; });
    var consume = S.pendingConsume;
    S.inFlight = true;
    S.inflightConsume = consume;
    S.pendingConsume = 0;
    S.lastReqAt = Date.now();

    api('room/sync', body).then(function (p) {
      S.inFlight = false;
      S.inflightConsume = 0;
      S.outbox = S.outbox.filter(function (a) { return sentIds.indexOf(a.id) < 0; });
      apply(p);
    }).catch(function (err) {
      S.inFlight = false;
      S.inflightConsume = 0;
      S.pendingConsume += consume;      // 못 보낸 몫은 다음에 다시 (서버는 id 로 한 번만 센다)
      offline(err);
      if (S.phase === 'playing') schedule(SYNC_MS * 2);
    });
  }

  function offline(err) {
    var msg = (err && err.message) || '서버에 연결할 수 없어요.';
    if (S.screen === 'lobby' || S.screen === 'wait') {
      var note = document.getElementById('btNote') || document.getElementById('btWaitHint');
      if (note) note.textContent = msg + ' 잠시 뒤 다시 시도할게요.';
    }
  }

  /* ── app.js 가 부르는 것들 ──────────────────────────────────────── */
  function attack(units) {
    var n = Math.round(Number(units) || 0);
    if (n <= 0) return;
    S.outSeq += 1;
    S.outbox.push({
      id: (S.me ? S.me.role : 'p') + '-' + Date.now().toString(36) + '-' + S.outSeq,
      units: Math.min(30, n)
    });
    syncSoon();
  }

  function consume(n) {
    var v = Math.round(Number(n) || 0);
    if (v <= 0) return;
    S.pendingConsume += v;
    syncSoon();
  }

  function onGameOver() {
    if (S.overSent) return;
    S.overSent = true;
    S.playing = false;
    G.stopBattle();
    G.callout('터졌다!', 2);
    if (S.phase === 'playing') { S.phase = 'playing'; syncSoon(); }
    // 서버가 승패를 확정하면 결과 카드가 열린다. 3초 안에 못 받으면 화면에서 정리한다.
    var at = Date.now();
    var watch = setInterval(function () {
      if (!S.active || !S.room) { clearInterval(watch); return; }
      if (S.phase === 'over') { clearInterval(watch); return; }
      if (Date.now() - at > 6000) {
        clearInterval(watch);
        if (S.active && S.phase !== 'over') {
          S.result = { winner: 'opp', reason: 'gameover', my_score: G.score(), opp_score: S.opp ? S.opp.score : 0, my_chain: G.chain(), opp_chain: S.opp ? S.opp.chain : 0 };
          showResult();
        }
      }
    }, 700);
  }

  function oppInfo() {
    if (!S.opp) return null;
    return {
      name: S.opp.name, score: S.opp.score || 0, chain: S.opp.chain || 0,
      incoming: S.opp.incoming || 0, dead: !!S.opp.dead, left: !!S.opp.left,
      present: !!S.opp.present, stale: !!S.opp.stale, ready: !!S.opp.ready
    };
  }

  function oppBoard() { return S.oppBoard; }

  function oppFlash() {
    var d = Date.now() - S.oppFlashAt;
    if (!S.oppFlashAt || d > 600) return 0;
    return 1 - d / 600;
  }

  function oppStatusText() {
    if (!S.opp) return '기다리는 중';
    if (S.opp.left) return '나갔어요';
    if (S.opp.stale) return '응답 없음';
    if (S.opp.dead) return '터졌어요!';
    if (S.phase === 'playing') return '대전 중';
    if (S.opp.ready) return '준비 완료';
    return S.opp.present ? '접속 중' : '자리 비움';
  }

  /* ── 화면 ───────────────────────────────────────────────────────── */
  function overlayHtml(html) {
    G.openOverlay(html);
  }

  function lobbyHtml() {
    var on = !!S.ojama;
    var colorChips = [['4', '4색', '쉬움'], ['5', '5색', '표준']].map(function (m) {
      return '<button class="chip" id="btC' + m[0] + '" type="button" data-bcmd="colors:' + m[0] + '" aria-pressed="' + (String(S.colors) === m[0]) + '">' +
        m[1] + '<small>' + m[2] + '</small></button>';
    }).join('');
    var speedChips = SPEED_META.map(function (m) {
      return '<button class="chip" id="btSp' + m[3] + '" type="button" data-bcmd="speed:' + m[0] + '" aria-pressed="' + (S.speed === m[0]) + '">' +
        m[1] + '<small>' + m[2] + '</small></button>';
    }).join('');
    return '' +
      '<div class="card battle-card">' +
        '<div class="battle-hero"><i class="bh b0"></i><i class="bh b1"></i><i class="bh b2"></i><i class="bh b3"></i><b>VS</b></div>' +
        '<h1>피클 대전</h1>' +
        '<p class="sub">둘 다 이 미니앱을 열고 같은 방에 들어가면<br>서버 시계로 <b>3·2·1</b> 하고 같이 시작해요</p>' +
        '<label class="field"><span>내 이름</span>' +
          '<input id="btName" type="text" maxlength="12" autocomplete="off" placeholder="이름" value="">' +
        '</label>' +
        '<div class="group"><span class="glabel">색상 수</span><div class="chips">' + colorChips + '</div></div>' +
        '<div class="group"><span class="glabel">낙하 속도</span><div class="chips">' + speedChips + '</div></div>' +
        '<div class="group"><span class="glabel">방해뿌요</span><div class="chips">' +
          '<button class="chip" id="btOjOn" type="button" data-bcmd="ojama:on" aria-pressed="' + on + '">켜기<small>연쇄로 서로 공격</small></button>' +
          '<button class="chip" id="btOjOff" type="button" data-bcmd="ojama:off" aria-pressed="' + (!on) + '">끄기<small>순수 점수 대결</small></button>' +
        '</div></div>' +
        '<p class="hint" id="btOjNote">' + ruleNote() + '</p>' +
        '<button class="primary" type="button" data-bcmd="create">🏠 방 만들기</button>' +
        '<button class="ghost" type="button" data-bcmd="quick">⚡ 빠른 대전</button>' +
        '<div class="join-row">' +
          '<input id="btCode" class="code-input" type="text" maxlength="4" inputmode="text" autocomplete="off" autocapitalize="characters" spellcheck="false" placeholder="방 코드">' +
          '<button class="ghost join-btn" type="button" data-bcmd="join">참가</button>' +
        '</div>' +
        '<button class="ghost subtle" type="button" data-bcmd="back">◀ 모드 바꾸기</button>' +
        '<div class="hint" id="btNote">방을 만들면 4자리 코드가 나와요. 그 코드를 상대에게 알려 주세요.</div>' +
      '</div>';
  }

  // 방장이 방해뿌요 ON/OFF 를 고른다 — 내 설정으로도 저장해 다음 방 만들 때 그대로 쓴다
  function setOjama(on) {
    S.ojama = on ? 1 : 0;
    G.setOjamaPref(!!on);
    paintLobby();
  }

  // 색상 수·낙하 속도도 방장이 고르고, 내 설정으로 저장해 다음에 그대로 쓴다
  function setLobbyColors(n) {
    S.colors = Number(n) === 5 ? 5 : 4;
    G.setColors(S.colors);
    paintLobby();
  }

  function setLobbySpeed(key) {
    S.speed = G.speedLabel(key) ? key : 'normal';
    G.setSpeed(S.speed);
    paintLobby();
  }

  function press(id, on) {
    var btn = document.getElementById(id);
    if (btn) btn.setAttribute('aria-pressed', on ? 'true' : 'false');
  }

  function paintLobby() {
    press('btC4', S.colors === 4);
    press('btC5', S.colors === 5);
    press('btSpSlow', S.speed === 'slow');
    press('btSpNormal', S.speed === 'normal');
    press('btSpFast', S.speed === 'fast');
    press('btOjOn', !!S.ojama);
    press('btOjOff', !S.ojama);
    var note = document.getElementById('btOjNote');
    if (note) note.textContent = ruleNote();
  }

  // 예전 이름 — 로비를 다시 칠하는 것은 paintLobby 하나로
  function paintOjamaChips() {
    paintLobby();
  }

  function waitHtml() {
    return '' +
      '<div class="card battle-card">' +
        '<p class="glabel">방 코드</p>' +
        '<div class="room-code" id="btRoom">----</div>' +
        '<p class="room-rules" id="btRules">4색 · 보통 · 방해 ON</p>' +
        '<p class="sub" id="btWaitNote">상대에게 이 코드를 알려 주세요</p>' +
        '<p class="room-mode" id="btMode">😈 방해뿌요 ON</p>' +
        '<div class="seat-list">' +
          '<div class="seat me" id="seatMe"><b>나</b><span>—</span></div>' +
          '<div class="seat opp" id="seatOpp"><b>상대</b><span>—</span></div>' +
        '</div>' +
        '<button class="primary" type="button" id="btReady" data-bcmd="ready">✋ 준비 완료</button>' +
        '<button class="ghost" type="button" data-bcmd="leave">나가기</button>' +
        '<div class="hint" id="btWaitHint">둘 다 준비를 누르면 동시에 시작해요.</div>' +
      '</div>';
  }

  function resultHtml(r) {
    var win = r.winner === 'me';
    var draw = r.winner === 'draw';
    var title = draw ? '비겼어요' : (win ? '이겼다!' : '아쉽다!');
    var emoji = draw ? '🤝' : (win ? '🏆' : '😵');
    var sub = r.reason === 'left'
      ? (win ? '상대가 나갔어요 — 내 승리!' : '대전에서 나왔어요')
      : (draw ? '둘 다 비슷했어요' : (win ? '상대 판을 먼저 터뜨렸어요!' : '다음엔 더 길게 연쇄해 봐요'));
    return '' +
      '<div class="card battle-card">' +
        '<div class="hero-emoji">' + emoji + '</div>' +
        '<h1>' + title + '</h1>' +
        '<p class="sub">' + sub + '</p>' +
        '<div class="result-rows">' +
          '<div>내 점수<b>' + Number(r.my_score || 0).toLocaleString('ko-KR') + '</b></div>' +
          '<div>상대 점수<b>' + Number(r.opp_score || 0).toLocaleString('ko-KR') + '</b></div>' +
          '<div>최고 연쇄<b>' + Number(r.my_chain || 0) + '</b></div>' +
        '</div>' +
        '<button class="primary" type="button" data-bcmd="rematch">🔁 다시 대전</button>' +
        '<button class="ghost" type="button" data-bcmd="leave">나가기</button>' +
        '<div class="hint">' + ruleText() + ' 방이었어요<br>다시 대전해도 <b>같은 규칙</b>으로 시작해요 — 둘 다 <b>준비</b>를 누르면 시작!' +
        '</div>' +
      '</div>';
  }

  function openLobby(note) {
    S.active = true;
    S.note = note || '';
    if (S.screen !== 'lobby') {
      S.screen = 'lobby';
      overlayHtml(lobbyHtml());
      var name = document.getElementById('btName');
      if (name) {
        name.value = savedName() || S.meName || (S.me ? S.me.name : '');
        name.addEventListener('input', function () { keepName(name.value); });
      }
      var code = document.getElementById('btCode');
      if (code) {
        code.addEventListener('input', function () {
          code.value = code.value.toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 4);
        });
        code.addEventListener('keydown', function (ev) {
          if (ev.key === 'Enter') { ev.preventDefault(); doJoin(); }
        });
      }
      G.unlock();
    }
    if (note) {
      var box = document.getElementById('btNote');
      if (box) box.textContent = note;
    }
    paintOjamaChips();
    G.setRoomChip('');
    document.body.classList.add('battle');
    document.getElementById('aiPanel').hidden = !S.boardOpen;
    schedule(60);
  }

  function showWait() {
    S.screen = 'wait';
    S.playing = false;
    overlayHtml(waitHtml());
    document.body.classList.add('battle');
    document.getElementById('aiPanel').hidden = !S.boardOpen;
    updateWait();
  }

  function updateWait() {
    var room = document.getElementById('btRoom');
    if (room) room.textContent = S.room || '----';
    var rules = document.getElementById('btRules');
    if (rules) rules.textContent = '이 방 규칙 · ' + ruleText();
    var mode = document.getElementById('btMode');
    if (mode) {
      mode.textContent = S.ojama ? '😈 방해뿌요 ON — 연쇄로 서로 공격해요' : '😈 방해뿌요 OFF — 순수 점수·생존 대결!';
      mode.className = 'room-mode' + (S.ojama ? '' : ' off');
    }
    var meName = S.me ? S.me.name : '나';
    var oppName = S.opp ? S.opp.name : '기다리는 중';
    var seatMe = document.getElementById('seatMe');
    var seatOpp = document.getElementById('seatOpp');
    if (seatMe) {
      seatMe.querySelector('b').textContent = meName;
      var meReady = S.me && S.me.ready;
      seatMe.querySelector('span').textContent = meReady ? '준비 완료' : '대기';
      seatMe.classList.toggle('on', !!meReady);
    }
    if (seatOpp) {
      seatOpp.querySelector('b').textContent = oppName;
      seatOpp.querySelector('span').textContent = S.opp
        ? (S.opp.ready ? '준비 완료' : (S.opp.present ? '대기' : '자리 비움'))
        : '—';
      seatOpp.classList.toggle('on', !!(S.opp && S.opp.ready));
      seatOpp.classList.toggle('empty', !S.opp);
    }
    var ready = document.getElementById('btReady');
    var here = !!(S.opp && !S.opp.left);
    if (ready) {
      ready.disabled = !here || S.busy;
      ready.textContent = (S.me && S.me.ready) ? '✓ 준비 완료 (누르면 취소)' : '✋ 준비 완료';
      ready.classList.toggle('ready-on', !!(S.me && S.me.ready));
    }
    var note = document.getElementById('btWaitNote');
    if (note) {
      if (!S.opp) note.textContent = '상대에게 이 코드를 알려 주세요';
      else if (S.me && S.me.ready && S.opp.ready) note.textContent = '시작!';
      else if (S.me && S.me.ready) note.textContent = '상대가 준비를 누르면 바로 시작해요';
      else if (S.opp.ready) note.textContent = '상대는 준비 완료! 준비를 누르면 시작해요';
      else note.textContent = '둘 다 준비를 누르면 동시에 시작해요';
    }
    var hint = document.getElementById('btWaitHint');
    if (hint && S.opp && S.opp.stale) hint.textContent = '상대 응답이 잠시 없어요 — 연결을 확인해 주세요.';
  }

  function showResult() {
    var r = S.result;
    if (!r) return;
    if (S.screen === 'result') { schedule(POLL_IDLE); return; }
    S.screen = 'result';
    S.playing = false;
    G.stopBattle();
    overlayHtml(resultHtml(r));
    if (r.winner === 'me') G.sfx('chain4'); else G.sfx('gameover');
    schedule(POLL_IDLE);
  }

  /* ── 버튼 ───────────────────────────────────────────────────────── */
  function call(path, body) {
    if (S.busy) return;
    S.busy = true;
    api(path, body).then(function (p) {
      S.busy = false;
      var screen = S.screen;
      apply(p);
      if (screen === 'wait' && S.screen === 'wait') updateWait();
    }).catch(function (err) {
      S.busy = false;
      var box = document.getElementById('btNote') || document.getElementById('btWaitHint');
      if (box) box.textContent = err.message || '요청을 처리하지 못했어요.';
      if (err.code === 'no_room' || err.code === 'not_seated') {
        S.room = null;
        resetRound();
        openLobby('방이 없어졌어요. 새로 만들어 주세요.');
      }
    });
  }

  function nameValue() {
    var input = document.getElementById('btName');
    var v = input ? String(input.value || '').trim() : savedName();
    if (v) keepName(v);
    return v.slice(0, 12);
  }

  function doCreate() {
    G.unlock();
    call('room/create', { name: nameValue(), colors: S.colors, speed: S.speed, ojama: S.ojama });
  }

  function doQuick() {
    G.unlock();
    call('room/quick', { name: nameValue(), colors: S.colors, speed: S.speed, ojama: S.ojama });
  }

  function doJoin() {
    var input = document.getElementById('btCode');
    var code = input ? String(input.value || '').trim().toUpperCase() : '';
    if (!code) {
      var note = document.getElementById('btNote');
      if (note) note.textContent = '방 코드를 입력해 주세요.';
      return;
    }
    G.unlock();
    call('room/join', { code: code, name: nameValue() });
  }

  function doReady() {
    var next = !(S.me && S.me.ready);
    G.unlock();
    call('room/ready', { ready: next ? 1 : 0, name: nameValue() });
  }

  function doRematch() {
    G.unlock();
    S.screen = 'none';
    resetRoundForRematch();
    call('room/rematch', {});
  }

  function doLeave(thenMenu) {
    G.unlock();
    api('room/leave', {}).then(function () {
      S.room = null;
      S.me = null;
      S.opp = null;
      S.result = null;
      clearRoom();
      resetRules();   // 다음에 방을 만들 때는 내 설정으로 돌아간다
      S.phase = 'lobby';
      S.screen = 'none';
      resetRound();
      G.stopBattle();
      if (thenMenu) {
        S.active = false;
        clearTimeout(S.timer);
        S.timer = null;
        G.setRoomChip('');
        document.body.classList.remove('battle');
        document.getElementById('aiPanel').hidden = true;
        G.showMenu();
      } else {
        openLobby('방에서 나왔어요.');
      }
    }).catch(function (err) {
      S.room = null;
      clearRoom();
      resetRound();
      G.stopBattle();
      if (thenMenu) { S.active = false; G.showMenu(); }
      else openLobby(err.message || '방에서 나왔어요.');
    });
  }

  function forfeit() {
    doLeave(true);
  }

  function bind() {
    el.overlay.addEventListener('click', function (e) {
      var btn = e.target.closest('[data-bcmd]');
      if (!btn) return;
      var cmd = btn.getAttribute('data-bcmd');
      G.unlock();
      if (cmd === 'create') doCreate();
      else if (cmd === 'quick') doQuick();
      else if (cmd === 'ojama:on') setOjama(1);
      else if (cmd === 'ojama:off') setOjama(0);
      else if (cmd.indexOf('colors:') === 0) setLobbyColors(cmd.slice(7));
      else if (cmd.indexOf('speed:') === 0) setLobbySpeed(cmd.slice(6));
      else if (cmd === 'join') doJoin();
      else if (cmd === 'ready') doReady();
      else if (cmd === 'leave') doLeave(false);
      else if (cmd === 'rematch') doRematch();
      else if (cmd === 'back') {
        if (S.room) { doLeave(true); return; }   // 방에 들어와 있었다면 서버에서도 나간다(자리만 남기지 않게)
        S.active = false;
        clearTimeout(S.timer);
        S.timer = null;
        S.screen = 'none';
        S.phase = 'lobby';
        G.setRoomChip('');
        document.body.classList.remove('battle');
        G.state().mode = 'solo';
        G.showMenu();
      }
    });

    document.addEventListener('visibilitychange', function () {
      if (document.hidden || !S.active) return;
      schedule(60);
    });
  }

  /* ── 시작 ───────────────────────────────────────────────────────── */
  // 새로고침·앱 전환으로 페이지가 다시 열렸을 때, 내가 아직 들어가 있는 방이 있으면 그 방으로 돌아간다.
  function tryResume() {
    var code = savedRoom();
    if (!code) return;
    api('room/state').then(function (p) {
      if (!p || !p.room) { clearRoom(); return; }
      if (p.room !== code) keepRoom(p.room);
      S.active = true;
      S.screen = 'none';
      S.phase = 'off';
      S.resume = true;
      apply(p);
    }).catch(function () {
      clearRoom();
    });
  }

  function init() {
    grab();
    bind();
    tryResume();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }

  window.PuyoBattle = {
    openLobby: function () { openLobby(''); },
    forfeit: forfeit,
    attack: attack,
    consume: consume,
    onGameOver: onGameOver,
    oppInfo: oppInfo,
    oppBoard: oppBoard,
    oppFlash: oppFlash,
    oppStatusText: oppStatusText,
    active: function () { return S.active; },
    state: function () {
      return {
        active: S.active, screen: S.screen, phase: S.phase, room: S.room,
        me: S.me, opp: S.opp, result: S.result, startAt: S.startAt,
        cd: S.cdShown, playing: S.playing, overSent: S.overSent,
        outbox: S.outbox.length, pendingConsume: S.pendingConsume,
        colors: S.colors, speed: S.speed, ojama: S.ojama
      };
    },
    countdownText: function () { return el.cdNum ? el.cdNum.textContent : null; }
  };
})();
