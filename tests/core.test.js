/* puyo-core 테스트 (QuickJS / 브라우저 공용, DOM 없음) */
(function () {
  'use strict';
  var C = (typeof PuyoCore !== 'undefined') ? PuyoCore : (typeof require === 'function' ? require('../src/puyo-core.js') : null);
  var results = { passed: 0, failed: [], cases: [] };

  function test(name, fn) {
    try {
      fn();
      results.passed++;
      results.cases.push('PASS ' + name);
    } catch (e) {
      results.failed.push(name + ' → ' + (e && e.message ? e.message : String(e)));
      results.cases.push('FAIL ' + name + ' → ' + (e && e.message ? e.message : String(e)));
    }
  }
  function ok(v, msg) { if (!v) throw new Error(msg || 'expected truthy'); }
  function eq(a, b, msg) {
    if (a !== b) throw new Error((msg || 'not equal') + ': ' + JSON.stringify(a) + ' !== ' + JSON.stringify(b));
  }
  function deepEq(a, b, msg) {
    if (JSON.stringify(a) !== JSON.stringify(b)) throw new Error((msg || 'deep not equal') + ': ' + JSON.stringify(a) + ' !== ' + JSON.stringify(b));
  }
  function blank() { return C.createBoard(); }
  function put(b, r, c, v) { b[r][c] = v; }
  function stack(b, c, color, n, fromRow) {
    fromRow = fromRow === undefined ? C.ROWS - 1 : fromRow;
    for (var i = 0; i < n; i++) b[fromRow - i][c] = color;
  }

  /* ------------------------------------------------------------- board */

  test('보드는 6×13, 보이는 줄은 12줄', function () {
    var b = blank();
    eq(b.length, 13);
    eq(b[0].length, 6);
    eq(C.VISIBLE_ROWS, 12);
    eq(C.HIDDEN_ROWS, 1);
  });

  test('새 보드는 전부 비어 있고 칸 수는 78', function () {
    eq(C.emptyCells(blank()), 78);
    eq(C.isCleared(blank()), true);
  });

  test('칸 수 계산과 isCleared', function () {
    var b = blank();
    put(b, 12, 0, 0);
    eq(C.emptyCells(b), 77);
    eq(C.isCleared(b), false);
  });

  /* ----------------------------------------------------------- gravity */

  test('중력: 빈칸 아래로 떨어진다', function () {
    var b = blank();
    put(b, 2, 0, 1);
    put(b, 5, 0, 2);
    var moves = C.applyGravity(b);
    eq(b[12][0], 2);
    eq(b[11][0], 1);
    eq(b[2][0], null);
    eq(b[5][0], null);
    eq(moves.length, 2);
  });

  test('중력 이동 목록이 애니메이션용 좌표를 준다', function () {
    var b = blank();
    put(b, 0, 3, 0);
    var moves = C.applyGravity(b);
    eq(moves.length, 1);
    eq(moves[0].c, 3);
    eq(moves[0].from, 0);
    eq(moves[0].to, 12);
    eq(moves[0].color, 0);
  });

  test('빈 보드의 중력은 이동이 없다', function () {
    eq(C.applyGravity(blank()).length, 0);
  });

  test('이미 쌓인 보드는 중력 후에도 그대로', function () {
    var b = blank();
    stack(b, 0, 0, 3);
    var before = JSON.stringify(b);
    C.applyGravity(b);
    eq(JSON.stringify(b), before);
  });

  /* ------------------------------------------------------------ groups */

  test('가로 4개는 한 그룹', function () {
    var b = blank();
    for (var c = 0; c < 4; c++) put(b, 12, c, 1);
    var groups = C.findGroups(b);
    eq(groups.length, 1);
    eq(groups[0].cells.length, 4);
    eq(groups[0].color, 1);
  });

  test('떨어진 같은 색은 다른 그룹', function () {
    var b = blank();
    put(b, 12, 0, 2);
    put(b, 12, 3, 2);
    eq(C.findGroups(b).length, 2);
  });

  test('대각선은 연결되지 않는다', function () {
    var b = blank();
    put(b, 12, 0, 0);
    put(b, 11, 1, 0);
    eq(C.findGroups(b).length, 2);
  });

  test('방해뿌요는 그룹에 포함되지 않는다', function () {
    var b = blank();
    for (var c = 0; c < 4; c++) put(b, 12, c, C.OJAMA);
    eq(C.findGroups(b).length, 0);
    eq(C.findPops(b).length, 0);
  });

  test('3개는 터지지 않고 4개만 터진다', function () {
    var b = blank();
    stack(b, 0, 3, 3);
    eq(C.findPops(b).length, 3 === 4 ? 1 : 0);
    put(b, 9, 0, 3);
    eq(C.findPops(b).length, 1);
  });

  test('L자 4개도 인식', function () {
    var b = blank();
    put(b, 12, 0, 4);
    put(b, 12, 1, 4);
    put(b, 11, 0, 4);
    put(b, 10, 0, 4);
    var pops = C.findPops(b);
    eq(pops.length, 1);
    eq(pops[0].cells.length, 4);
  });

  /* ------------------------------------------------------------ chains */

  test('4개 연속이면 1연쇄로 4개 제거', function () {
    var b = blank();
    for (var c = 0; c < 4; c++) put(b, 12, c, 0);
    var res = C.resolveChain(b);
    eq(res.chain, 1);
    eq(res.cleared, 4);
    eq(res.steps.length, 1);
    ok(res.score > 0, 'score > 0');
    eq(C.emptyCells(b), 78);
  });

  test('터진 자리 위 뿌요가 내려온다', function () {
    var b = blank();
    for (var c = 0; c < 4; c++) put(b, 12, c, 0);
    put(b, 11, 1, 3);
    C.resolveChain(b);
    eq(b[12][1], 3, '남은 뿌요가 바닥에');
  });

  test('2연쇄가 계산된다', function () {
    var b = blank();
    // c0: 위쪽 초록2, 아래 빨강4
    put(b, 7, 0, 1);
    put(b, 8, 0, 1);
    for (var r = 9; r <= 12; r++) put(b, r, 0, 0);
    // c1: 초록3 (빨강이 터지면 c0 초록이 내려와 5개)
    for (var r2 = 10; r2 <= 12; r2++) put(b, r2, 1, 1);
    var res = C.resolveChain(b);
    eq(res.chain, 2);
    eq(res.cleared, 9);
    eq(res.steps.length, 2);
    eq(res.steps[1].cleared, 5);
  });

  test('3연쇄가 계산된다', function () {
    var b = blank();
    // col0: 빨강4 / 초록3 / 파랑3, col1: 빨강1·초록1·파랑1 → 당겨 내려오며 3연쇄
    for (var r = 9; r <= 12; r++) put(b, r, 0, 0);
    for (var r2 = 6; r2 <= 8; r2++) put(b, r2, 0, 1);
    for (var r3 = 3; r3 <= 5; r3++) put(b, r3, 0, 2);
    put(b, 12, 1, 0);
    put(b, 11, 1, 1);
    put(b, 10, 1, 2);
    var res = C.resolveChain(b);
    eq(res.chain, 3);
    eq(res.cleared, 13);
    eq(res.steps[0].cleared, 5);
    eq(res.steps[1].cleared, 4);
    eq(res.steps[2].cleared, 4);
    eq(C.emptyCells(b), 78);
  });

  test('연쇄 배율이 단조 증가', function () {
    var prev = 0;
    for (var i = 1; i <= 12; i++) {
      var m = C.chainMultiplier(i);
      ok(m >= prev, 'chain ' + i + ' 배율이 이전보다 작지 않음');
      prev = m;
    }
    ok(C.chainMultiplier(3) > C.chainMultiplier(1));
  });

  test('같은 4개 제거라도 연쇄가 길면 점수가 높다', function () {
    var b1 = blank();
    for (var c = 0; c < 4; c++) put(b1, 12, c, 0);
    var s1 = C.resolveChain(b1).score;
    var b3 = blank();
    for (var r = 9; r <= 12; r++) put(b3, r, 0, 0);
    for (var r2 = 6; r2 <= 8; r2++) put(b3, r2, 0, 1);
    for (var r3 = 3; r3 <= 5; r3++) put(b3, r3, 0, 2);
    put(b3, 12, 1, 0);
    put(b3, 11, 1, 1);
    put(b3, 10, 1, 2);
    var s3 = C.resolveChain(b3).score;
    ok(s3 > s1 * 3, '3연쇄 점수가 1연쇄의 3배 이상');
  });

  test('터질 게 없으면 0연쇄', function () {
    var b = blank();
    stack(b, 0, 0, 3);
    var res = C.resolveChain(b);
    eq(res.chain, 0);
    eq(res.cleared, 0);
    eq(res.steps.length, 0);
  });

  test('steps 의 pops 합이 cleared 와 같다', function () {
    var b = blank();
    for (var r = 12; r >= 9; r--) put(b, r, 2, 3);
    for (var r2 = 8; r2 >= 5; r2--) put(b, r2, 2, 4);
    var res = C.resolveChain(b);
    var sum = 0;
    for (var i = 0; i < res.steps.length; i++) sum += res.steps[i].pops.length;
    eq(sum, res.cleared);
  });

  /* ----------------------------------------------------------- garbage */

  test('방해뿌요: 맞닿은 뿌요가 터지면 같이 사라진다(원작 규칙)', function () {
    var b = blank();
    for (var r = 9; r <= 12; r++) put(b, r, 0, 0);   // 빨강 4개
    put(b, 12, 1, C.OJAMA);                          // 바로 옆 방해뿌요
    put(b, 8, 0, C.OJAMA);                           // 위에 맞닿은 방해뿌요
    put(b, 12, 2, 1);                                // 한 칸 떨어짐
    var res = C.resolveChain(b);
    eq(res.chain, 1);
    eq(res.cleared, 4);                              // 방해뿌요는 터진 개수에 안 센다
    eq(res.steps[0].ojama.length, 2);
    eq(C.emptyCells(b), 77);                         // 색 4 + 방해 2 가 사라지고 초록 1개만 남는다
    var left = 0;
    for (var c = 0; c < 6; c++) for (var rr = 0; rr < 13; rr++) if (b[rr][c] === C.OJAMA) left++;
    eq(left, 0);
  });

  test('방해뿌요가 사라지면 위 뿌요가 내려와 연쇄가 이어진다', function () {
    var b = blank();
    for (var r = 9; r <= 12; r++) put(b, r, 0, 0);   // 빨강 4개(터짐)
    put(b, 8, 0, C.OJAMA);                           // 맞닿은 방해뿌요 → 같이 사라짐
    for (var r2 = 5; r2 <= 7; r2++) put(b, r2, 0, 2); // 그 위 파랑 3개
    put(b, 12, 1, 1);                                // 받침
    put(b, 11, 1, 2);                                // 내려온 파랑과 이어질 4번째
    var res = C.resolveChain(b);
    eq(res.chain, 2);
    eq(res.cleared, 8);
  });

  test('방해뿌요 점수: 방해뿌요를 지워도 점수는 터진 색만큼', function () {
    var plain = blank();
    for (var r = 9; r <= 12; r++) put(plain, r, 0, 0);
    var withOjama = blank();
    for (var r2 = 9; r2 <= 12; r2++) put(withOjama, r2, 0, 0);
    put(withOjama, 12, 1, C.OJAMA);
    put(withOjama, 11, 1, C.OJAMA);
    eq(C.resolveChain(withOjama).score, C.resolveChain(plain).score);
  });

  test('방해뿌요: 4개 제거 = 1개', function () {
    eq(C.garbageFor(4, 1, false), 1);
  });

  test('방해뿌요: 연쇄가 길수록 많이 보낸다', function () {
    ok(C.garbageFor(8, 3, false) > C.garbageFor(8, 1, false));
  });

  test('방해뿌요: 올클리어 보너스', function () {
    eq(C.garbageFor(12, 3, true), C.garbageFor(12, 3, false) + 12);
  });

  test('방해뿌요: 최대 30개', function () {
    eq(C.garbageFor(60, 9, true), 30);
  });

  test('방해뿌요: 아무것도 안 터지면 0', function () {
    eq(C.garbageFor(0, 0, false), 0);
  });

  test('방해뿌요 낙하: 요청한 개수만큼 쌓인다', function () {
    var b = blank();
    var rng = C.makeRng(3);
    var placed = C.dropGarbage(b, 5, rng);
    eq(placed.length, 5);
    eq(C.emptyCells(b), 73);
    for (var i = 0; i < placed.length; i++) eq(b[placed[i].r][placed[i].c], C.OJAMA);
  });

  test('방해뿌요는 고르게 퍼진다', function () {
    var b = blank();
    C.dropGarbage(b, 18, C.makeRng(9));
    var cols = 0;
    for (var c = 0; c < 6; c++) if (C.columnHeight(b, c) > 0) cols++;
    ok(cols >= 4, '여러 열에 퍼짐 (cols=' + cols + ')');
  });

  test('방해뿌요는 바닥부터 쌓인다', function () {
    var b = blank();
    var placed = C.dropGarbage(b, 6, C.makeRng(1));
    for (var i = 0; i < placed.length; i++) {
      var below = placed[i].r + 1;
      ok(below >= C.ROWS || b[below][placed[i].c] !== null, '아래가 바닥이거나 채워짐');
    }
  });

  /* -------------------------------------------------------------- pair */

  test('회전 0: 자식이 위', function () {
    var cells = C.pairCells(C.makePair(2, 5, 0, 0, 1));
    eq(cells[0].r, 5); eq(cells[0].c, 2);
    eq(cells[1].r, 4); eq(cells[1].c, 2);
  });

  test('회전 1: 자식이 오른쪽', function () {
    var cells = C.pairCells(C.makePair(2, 5, 1, 0, 1));
    eq(cells[1].r, 5); eq(cells[1].c, 3);
  });

  test('회전 2: 자식이 아래', function () {
    var cells = C.pairCells(C.makePair(2, 5, 2, 0, 1));
    eq(cells[1].r, 6); eq(cells[1].c, 2);
  });

  test('회전 3: 자식이 왼쪽', function () {
    var cells = C.pairCells(C.makePair(2, 5, 3, 0, 1));
    eq(cells[1].r, 5); eq(cells[1].c, 1);
  });

  test('빈 보드에는 놓을 수 있다', function () {
    eq(C.canPlace(blank(), C.makePair(2, 1, 0, 0, 1)), true);
  });

  test('보드 밖으로는 놓을 수 없다', function () {
    eq(C.canPlace(blank(), C.makePair(5, 1, 1, 0, 1)), false);
    eq(C.canPlace(blank(), C.makePair(0, 1, 3, 0, 1)), false);
  });

  test('이미 찬 칸에는 놓을 수 없다', function () {
    var b = blank();
    put(b, 12, 2, 1);
    eq(C.canPlace(b, C.makePair(2, 12, 0, 0, 1)), false);
  });

  test('이동: 벽에서 막힌다', function () {
    var b = blank();
    var p = C.makePair(0, 1, 0, 0, 1);
    eq(C.tryMove(b, p, -1, 0), null);
    ok(C.tryMove(b, p, 1, 0), '오른쪽은 가능');
  });

  test('회전: 벽에서 밀려난다(월킥)', function () {
    var b = blank();
    var p = C.makePair(0, 5, 0, 0, 1);
    var r = C.tryRotate(b, p, -1); // 자식이 왼쪽(rot3) → 왼쪽 벽 → 오른쪽으로 밀림
    ok(r, '회전 성공');
    eq(r.rot, 3);
    eq(r.x, 1);
  });

  test('회전: 바닥에서 위로 밀어 올린다', function () {
    var b = blank();
    var p = C.makePair(2, 12, 1, 0, 1); // 축 (12,2), 자식 (12,3)
    var res = C.tryRotate(b, p, 1); // rot2 → 자식이 13번째 줄이라 불가 → 한 칸 위로
    ok(res, '회전 성공');
    eq(res.rot, 2);
    eq(res.y, 11);
    eq(C.pairCells(res)[1].r, 12);
  });

  test('하드드롭은 바닥까지 내려간다', function () {
    var b = blank();
    var p = C.hardDrop(b, C.makePair(2, 1, 0, 0, 1));
    ok(p, '배치 가능');
    eq(p.y, 12);
    var cells = C.pairCells(p);
    eq(cells[0].r, 12);
    eq(cells[1].r, 11);
  });

  /* ---------------------------------------------------------- 퀵턴(180°) */

  test('퀵턴: 자식이 있던 쪽이 뒤집힌다', function () {
    var b = blank();
    var p = C.makePair(2, 1, 0, 0, 1);        // 자식이 위
    var q = C.quickTurn(b, p);
    ok(q, '빈 보드에서는 성공');
    eq(q.rot, 2);                            // 자식이 아래
    eq(C.pairCells(q)[1].r, 2);
    eq(q.a, 0); eq(q.b, 1);
  });

  test('퀵턴: 반대편이 막혀 뒤집을 수 없으면 두 색을 맞바꾼다', function () {
    var b = blank();
    var p = C.makePair(2, 2, 0, 0, 1);       // 축 (2,2), 자식 (1,2)
    put(b, 3, 2, 2);                          // 축 바로 아래에 쌓인 뿌요 → 180° 불가
    var q = C.quickTurn(b, p);
    ok(q, '자리 그대로 색만 바뀐다');
    eq(q.rot, 0);
    eq(q.a, 1); eq(q.b, 0);
    eq(C.canPlace(b, q), true, '바뀐 뿌요도 놓을 수 있다');
  });

  test('퀵턴: 뒤집을 자리가 모두 막혔으면 색만 바뀐다', function () {
    var b = blank();
    var p = C.makePair(2, 5, 1, 0, 1);
    put(b, 5, 2, 2);
    var q = C.quickTurn(b, p);
    ok(q, '축 자리는 비어 있으므로 성공');
    eq(q.a, 1); eq(q.b, 0);
  });

  test('하드드롭은 쌓인 뿌요 위에 멈춘다', function () {
    var b = blank();
    stack(b, 2, 1, 3);
    var p = C.hardDrop(b, C.makePair(2, 1, 0, 0, 1));
    eq(p.y, 9);
    eq(C.pairCells(p)[1].r, 8);
  });

  test('lockPair 가 색을 기록한다', function () {
    var b = blank();
    C.lockPair(b, C.makePair(2, 12, 0, 3, 4));
    eq(b[12][2], 3);
    eq(b[11][2], 4);
  });

  test('13번째 줄에 뿌요가 남으면 게임오버', function () {
    var b = blank();
    eq(C.isGameOver(b), false);
    put(b, 0, 3, 1);
    eq(C.isGameOver(b), true);
  });

  test('스폰 지점이 막히면 스폰 불가', function () {
    var b = blank();
    eq(C.canSpawn(b, C.spawnPair(0, 1)), true);
    put(b, 1, 2, 1);
    eq(C.canSpawn(b, C.spawnPair(0, 1)), false);
  });

  test('새 쌍은 보이는 맨 윗줄(2·1행)에 나타난다', function () {
    var p = C.spawnPair(0, 1);
    eq(p.y, 2);
    eq(p.x, 2);
    var cells = C.pairCells(p);
    eq(cells[0].r, 2);
    eq(cells[1].r, 1);
  });

  /* --------------------------------------------------------------- rng */

  test('같은 시드는 같은 난수', function () {
    var a = C.makeRng(42), b = C.makeRng(42);
    for (var i = 0; i < 5; i++) eq(a(), b());
  });

  test('난수는 0 이상 1 미만', function () {
    var r = C.makeRng(5);
    for (var i = 0; i < 200; i++) {
      var v = r();
      ok(v >= 0 && v < 1, '범위 밖: ' + v);
    }
  });

  test('대기열은 3쌍을 유지한다', function () {
    var q = [];
    C.fillQueue(q, C.makeRng(1), 4, 3);
    eq(q.length, 3);
    var p = C.nextFromQueue(q, C.makeRng(2), 4);
    eq(q.length, 3);
    ok(p[0] >= 0 && p[0] < 4 && p[1] >= 0 && p[1] < 4, '색 범위');
  });

  test('5색 모드에서는 보라(4)도 나온다', function () {
    var rng = C.makeRng(123);
    var q = [];
    var seen = {};
    for (var i = 0; i < 400; i++) {
      var p = C.nextFromQueue(q, rng, 5);
      seen[p[0]] = true; seen[p[1]] = true;
    }
    ok(seen[0] && seen[1] && seen[2] && seen[3] && seen[4], '모든 색 등장');
  });

  test('4색 모드에서는 보라가 나오지 않는다', function () {
    var rng = C.makeRng(77);
    var q = [];
    for (var i = 0; i < 300; i++) {
      var p = C.nextFromQueue(q, rng, 4);
      ok(p[0] < 4 && p[1] < 4, '4색만');
    }
  });

  /* ---------------------------------------------------------------- AI */

  test('AI 시뮬레이션은 원본 보드를 바꾸지 않는다', function () {
    var b = blank();
    stack(b, 3, 0, 2);
    var before = JSON.stringify(b);
    C.simulateMove(b, 2, 0, 1, 1);
    eq(JSON.stringify(b), before);
  });

  test('AI 시뮬레이션은 떨어진 결과를 돌려준다', function () {
    var b = blank();
    var sim = C.simulateMove(b, 2, 0, 0, 1);
    ok(sim, '결과 있음');
    eq(sim.board[12][2], 0);
    eq(sim.board[11][2], 1);
  });

  test('AI 시뮬레이션이 올클리어를 감지', function () {
    var b = blank();
    for (var c = 1; c <= 4; c++) put(b, 12, c, 2);
    var sim = C.simulateMove(b, 0, 0, 2, 2); // c0 에 2,2 → 가로 4개? c0,c1..c4 = 5개
    ok(sim.cleared >= 4);
  });

  test('AI 는 터뜨릴 수 있는 수를 고른다', function () {
    var b = blank();
    for (var c = 0; c < 3; c++) put(b, 12, c, 1);
    var best = C.aiChooseMove(b, [1, 1], 1, C.makeRng(4));
    ok(best, '수 선택');
    ok(best.sim && best.sim.cleared >= 4, '4개 이상 터뜨리는 자리를 고름 (cleared=' + (best.sim && best.sim.cleared) + ')');
  });

  test('AI 가 놓은 뿌요는 모두 유효한 색이다', function () {
    var b = blank();
    var best = C.aiChooseMove(b, [2, 3], 1, C.makeRng(5));
    ok(best, '수 선택');
    var cells = C.pairCells(best.pair);
    eq(cells[0].color, 2);
    eq(cells[1].color, 3);
    var tmp = C.cloneBoard(b);
    C.lockPair(tmp, best.pair);
    for (var r = 0; r < C.ROWS; r++) {
      for (var c = 0; c < C.COLS; c++) {
        var v = tmp[r][c];
        ok(v === null || (v >= 0 && v < 5), '잘못된 칸 값: ' + v);
      }
    }
  });

  test('AI 빠른 평가도 색을 잃지 않는다 (배열 입력)', function () {
    var b = blank();
    var best = C.aiChooseFast(b, [0, 4], 1, C.makeRng(6));
    ok(best, '수 선택');
    var cells = C.pairCells(best.pair);
    eq(cells[0].color, 0);
    eq(cells[1].color, 4);
  });

  test('AI 는 {a,b} 객체 입력도 받는다', function () {
    var b = blank();
    var best = C.aiChooseFast(b, { a: 3, b: 1 }, 1, C.makeRng(6));
    ok(best, '수 선택');
    eq(C.pairCells(best.pair)[0].color, 3);
    eq(C.pairCells(best.pair)[1].color, 1);
  });

  test('AI 는 가득 찬 열을 피한다', function () {
    var b = blank();
    stack(b, 0, 0, 13);
    stack(b, 1, 0, 13);
    var best = C.aiChooseMove(b, [2, 3], 1, C.makeRng(8));
    ok(best, '수 선택');
    ok(best.col >= 2, '열린 열 선택 (col=' + best.col + ')');
  });

  test('AI 빠른 평가도 유효한 수를 준다', function () {
    var b = blank();
    stack(b, 2, 1, 4);
    var best = C.aiChooseFast(b, [2, 2], 0.8, C.makeRng(3));
    ok(best, '수 선택');
    ok(best.col >= 0 && best.col < 6);
  });

  test('AI 는 판이 가득 차면 null', function () {
    var b = blank();
    for (var c = 0; c < 6; c++) stack(b, c, 0, 13);
    eq(C.aiChooseMove(b, [0, 1], 1, C.makeRng(1)), null);
  });

  /* ------------------------------------------------------------- result */

  results.total = results.passed + results.failed.length;
  if (typeof globalThis !== 'undefined') globalThis.__TEST_RESULT__ = results;
  if (typeof module !== 'undefined' && module.exports) module.exports = results;
})();
