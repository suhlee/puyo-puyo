/*!
 * puyo-core.js — 뿌요뿌요 게임 규칙 (DOM 없음, 순수 로직)
 * 브라우저에서는 window.PuyoCore, Node/QuickJS 에서는 module.exports 로 노출.
 *
 * 보드 좌표: row 0 = 숨은 13번째 줄(스폰), row 1..12 = 보이는 12줄. 아래로 갈수록 row 증가.
 * 칸 값: null(빈칸) | 0..4(색) | -1(방해뿌요)
 */
(function (root) {
  'use strict';

  var COLS = 6;
  var ROWS = 13;
  var HIDDEN_ROWS = 1;
  var VISIBLE_ROWS = ROWS - HIDDEN_ROWS;
  var OJAMA = -1;
  var COLORS = ['red', 'green', 'blue', 'yellow', 'purple'];

  /* ---------------------------------------------------------------- basics */

  function createBoard() {
    var b = [];
    for (var r = 0; r < ROWS; r++) {
      var row = [];
      for (var c = 0; c < COLS; c++) row.push(null);
      b.push(row);
    }
    return b;
  }

  function cloneBoard(b) {
    return b.map(function (row) { return row.slice(); });
  }

  function inBounds(r, c) {
    return r >= 0 && r < ROWS && c >= 0 && c < COLS;
  }

  function columnHeight(b, c) {
    var h = 0;
    for (var r = 0; r < ROWS; r++) if (b[r][c] !== null) h++;
    return h;
  }

  function boardHeight(b) {
    var h = 0;
    for (var c = 0; c < COLS; c++) h = Math.max(h, columnHeight(b, c));
    return h;
  }

  function emptyCells(b) {
    var n = 0;
    for (var r = 0; r < ROWS; r++) for (var c = 0; c < COLS; c++) if (b[r][c] === null) n++;
    return n;
  }

  function isCleared(b) {
    return emptyCells(b) === ROWS * COLS;
  }

  // 빈칸 위에 놓인 뿌요(구멍) 수 — AI 평가용
  function countHoles(b) {
    var holes = 0;
    for (var c = 0; c < COLS; c++) {
      var solid = false;
      for (var r = 0; r < ROWS; r++) {
        if (b[r][c] !== null) solid = true;
        else if (solid) holes++;
      }
    }
    return holes;
  }

  /* --------------------------------------------------------------- gravity */

  // 중력 낙하. 제자리로 떨어진 뿌요들의 이동 목록을 돌려준다(애니메이션용).
  function applyGravity(b) {
    var moves = [];
    for (var c = 0; c < COLS; c++) {
      var write = ROWS - 1;
      for (var r = ROWS - 1; r >= 0; r--) {
        var v = b[r][c];
        if (v === null) continue;
        if (write !== r) {
          b[write][c] = v;
          b[r][c] = null;
          moves.push({ c: c, from: r, to: write, color: v });
        }
        write--;
      }
    }
    return moves;
  }

  /* ---------------------------------------------------------------- groups */

  function findGroups(b) {
    var seen = createBoard();
    var groups = [];
    for (var r = 0; r < ROWS; r++) {
      for (var c = 0; c < COLS; c++) {
        var v = b[r][c];
        if (v === null || v === OJAMA || seen[r][c]) continue;
        var stack = [[r, c]];
        var cells = [];
        seen[r][c] = true;
        while (stack.length) {
          var cur = stack.pop();
          cells.push(cur);
          var nb = [[cur[0] - 1, cur[1]], [cur[0] + 1, cur[1]], [cur[0], cur[1] - 1], [cur[0], cur[1] + 1]];
          for (var i = 0; i < nb.length; i++) {
            var nr = nb[i][0], nc = nb[i][1];
            if (!inBounds(nr, nc) || seen[nr][nc]) continue;
            if (b[nr][nc] !== v) continue;
            seen[nr][nc] = true;
            stack.push([nr, nc]);
          }
        }
        cells.sort(function (x, y) { return x[0] - y[0] || x[1] - y[1]; });
        groups.push({ color: v, cells: cells });
      }
    }
    return groups;
  }

  function findPops(b) {
    return findGroups(b).filter(function (g) { return g.cells.length >= 4; });
  }

  function chainMultiplier(chain) {
    var table = [0, 1, 1.4, 1.8, 2.4, 3, 4, 5, 6.5, 8, 10, 12, 14, 16, 18, 20];
    return table[Math.min(chain, table.length - 1)] || 20;
  }

  /* ---------------------------------------------------------------- chains */

  // 터진 뿌요에 상하좌우로 맞닿은 방해뿌요 — 원작처럼 같이 사라진다.
  function ojamaAround(b, pops) {
    var seen = {};
    var out = [];
    for (var i = 0; i < pops.length; i++) {
      var r = pops[i].r, c = pops[i].c;
      var nb = [[r - 1, c], [r + 1, c], [r, c - 1], [r, c + 1]];
      for (var k = 0; k < nb.length; k++) {
        var nr = nb[k][0], nc = nb[k][1];
        if (!inBounds(nr, nc) || b[nr][nc] !== OJAMA) continue;
        var key = nr * COLS + nc;
        if (seen[key]) continue;
        seen[key] = true;
        out.push({ r: nr, c: nc });
      }
    }
    return out;
  }

  /**
   * 연쇄 처리: 4개 이상 붙은 색을 터뜨리고 → 중력 → 반복.
   * 터진 색에 맞닿은 방해뿌요도 함께 사라진다(원작 규칙). 이 방해뿌요는
   * 점수·공격 개수에는 세지 않고, 사라지면서 위 뿌요가 내려와 연쇄를 이어 갈 수 있다.
   * board 를 직접 변경한다. 반환값의 steps 로 애니메이션을 그린다.
   */
  function resolveChain(b) {
    var steps = [];
    var chain = 0;
    var cleared = 0;
    var score = 0;

    for (;;) {
      var pops = findPops(b);
      if (!pops.length) break;
      chain++;
      var mult = chainMultiplier(chain);
      var cells = [];
      var cellSet = {};
      for (var i = 0; i < pops.length; i++) {
        var g = pops[i];
        for (var j = 0; j < g.cells.length; j++) {
          var rc = g.cells[j];
          var key = rc[0] * COLS + rc[1];
          if (cellSet[key]) continue;
          cellSet[key] = true;
          cells.push({ r: rc[0], c: rc[1], color: b[rc[0]][rc[1]], group: i });
          b[rc[0]][rc[1]] = null;
        }
      }
      var gone = ojamaAround(b, cells);
      for (var oi = 0; oi < gone.length; oi++) b[gone[oi].r][gone[oi].c] = null;

      var n = cells.length;
      var bigBonus = 0;
      for (var k = 0; k < pops.length; k++) bigBonus += Math.max(0, pops[k].cells.length - 4);
      var stepScore = Math.round(n * 10 * mult + bigBonus * 25);
      score += stepScore;
      cleared += n;

      var moves = applyGravity(b);
      steps.push({
        chain: chain,
        multiplier: mult,
        pops: cells,
        ojama: gone,
        cleared: n,
        score: stepScore,
        moves: moves
      });
    }

    return { steps: steps, chain: chain, cleared: cleared, score: score };
  }

  // 한 번에 보낼 방해뿌요 개수
  function garbageFor(cleared, chain, allClear) {
    if (cleared <= 0) return 0;
    var units = Math.floor(cleared / 4) + Math.max(0, chain - 1) * 2;
    if (allClear) units += 12;
    return Math.min(units, 30);
  }

  /* ------------------------------------------------------------------ pair */

  // rot: 0=자식이 위, 1=오른쪽, 2=아래, 3=왼쪽
  var ROT_DIR = [[0, -1], [1, 0], [0, 1], [-1, 0]];

  function makePair(x, y, rot, a, b) {
    return { x: x, y: y, rot: ((rot % 4) + 4) % 4, a: a, b: b };
  }

  // [a, b] 배열이나 {a, b} 를 모두 색 두 개로 읽는다
  function colorsOf(pair) {
    if (!pair) return { a: undefined, b: undefined };
    if (Array.isArray(pair)) return { a: pair[0], b: pair[1] };
    return { a: pair.a, b: pair.b };
  }

  function pairCells(p) {
    var d = ROT_DIR[p.rot];
    return [
      { r: p.y, c: p.x, color: p.a, axis: true },
      { r: p.y + d[1], c: p.x + d[0], color: p.b, axis: false }
    ];
  }

  function canPlace(b, p) {
    var cells = pairCells(p);
    for (var i = 0; i < cells.length; i++) {
      var r = cells[i].r, c = cells[i].c;
      if (r < 0 || r >= ROWS || c < 0 || c >= COLS) return false;
      if (b[r][c] !== null) return false;
    }
    return true;
  }

  function tryMove(b, p, dx, dy) {
    var np = makePair(p.x + dx, p.y + dy, p.rot, p.a, p.b);
    return canPlace(b, np) ? np : null;
  }

  function tryRotate(b, p, dir) {
    var nr = ((p.rot + (dir > 0 ? 1 : 3)) % 4 + 4) % 4;
    var tries = [[0, 0], [-1, 0], [1, 0], [0, -1], [0, 1], [-2, 0], [2, 0]];
    for (var i = 0; i < tries.length; i++) {
      var np = makePair(p.x + tries[i][0], p.y + tries[i][1], nr, p.a, p.b);
      if (canPlace(b, np)) return np;
    }
    return null;
  }

  // 퀵턴(180°) — 자식을 반대편으로 돌린다. 양옆이 막혀 불가능하면 두 색을 맞바꾼다.
  function quickTurn(b, p) {
    var flipped = makePair(p.x, p.y, p.rot + 2, p.a, p.b);
    if (canPlace(b, flipped)) return flipped;
    var swapped = makePair(p.x, p.y, p.rot, p.b, p.a);
    if (canPlace(b, swapped)) return swapped;
    var up = makePair(p.x, p.y - 1, p.rot, p.b, p.a);
    return canPlace(b, up) ? up : null;
  }

  // 스폰 지점(숨은 줄)에서 떨어뜨렸을 때의 최종 위치
  function hardDrop(b, p) {
    var cur = makePair(p.x, p.y, p.rot, p.a, p.b);
    if (!canPlace(b, cur)) return null;
    var guard = 0;
    for (;;) {
      var next = makePair(cur.x, cur.y + 1, cur.rot, p.a, p.b);
      if (!canPlace(b, next)) break;
      cur = next;
      if (++guard > ROWS + 2) break;
    }
    return cur;
  }

  function lockPair(b, p) {
    var cells = pairCells(p);
    for (var i = 0; i < cells.length; i++) {
      var r = cells[i].r, c = cells[i].c;
      if (!inBounds(r, c)) continue;
      b[r][c] = cells[i].color;
    }
    return b;
  }

  // 숨은 줄까지 차오르면 게임오버(뿌요가 13번째 줄에 남은 경우)
  function isGameOver(b) {
    for (var c = 0; c < COLS; c++) if (b[0][c] !== null) return true;
    return false;
  }

  function spawnPair(colorA, colorB) {
    // 13번째(숨은) 줄은 비워 두고, 보이는 맨 윗줄부터 두 칸을 쓴다
    return makePair(2, 2, 0, colorA, colorB);
  }

  function canSpawn(b, p) {
    return canPlace(b, p);
  }

  /* ----------------------------------------------------------------- ojama */

  function dropGarbage(b, units, rng) {
    var placed = [];
    for (var i = 0; i < units; i++) {
      var pool = [];
      var minH = ROWS + 1;
      for (var c = 0; c < COLS; c++) {
        var h = columnHeight(b, c);
        if (h < ROWS) minH = Math.min(minH, h);
      }
      if (minH > ROWS) break;
      for (var c2 = 0; c2 < COLS; c2++) {
        var h2 = columnHeight(b, c2);
        if (h2 <= minH + 1 && h2 < ROWS) pool.push({ c: c2, h: h2 });
      }
      var pick = pool[Math.floor(rng() * pool.length)];
      var r = ROWS - 1 - pick.h;
      b[r][pick.c] = OJAMA;
      placed.push({ r: r, c: pick.c, color: OJAMA });
    }
    return placed;
  }

  /* ------------------------------------------------------------------- rng */

  function makeRng(seed) {
    var a = (seed === undefined ? Date.now() : seed) >>> 0;
    return function rng() {
      a |= 0;
      a = (a + 0x6d2b79f5) | 0;
      var t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  // 3쌍(6개) 미리 뽑아 대기열로
  function fillQueue(queue, rng, colorCount, size) {
    size = size || 3;
    while (queue.length < size) {
      queue.push([
        Math.floor(rng() * colorCount),
        Math.floor(rng() * colorCount)
      ]);
    }
    return queue;
  }

  function nextFromQueue(queue, rng, colorCount) {
    fillQueue(queue, rng, colorCount, 3);
    var pair = queue.shift();
    fillQueue(queue, rng, colorCount, 3);
    return pair;
  }

  /* -------------------------------------------------------------------- AI */

  function evaluateBoard(b, cleared, chain, allClear) {
    var h = boardHeight(b);
    var holes = countHoles(b);
    var bump = 0;
    for (var c = 0; c < COLS - 1; c++) {
      bump += Math.abs(columnHeight(b, c) - columnHeight(b, c + 1));
    }
    var score = cleared * 14 + chain * chain * 18 - h * 7 - holes * 18 - bump * 2.5;
    if (allClear) score += 60;
    return score;
  }

  /**
   * 한 수 시뮬레이션: (col, rot) 로 떨어뜨려 연쇄까지 계산.
   * baseBoard 는 변경하지 않는다.
   */
  function simulateMove(baseBoard, col, rot, a, b) {
    var p = hardDrop(baseBoard, makePair(col, 1, rot, a, b));
    if (!p) return null;
    var board = cloneBoard(baseBoard);
    lockPair(board, p);
    var res = resolveChain(board);
    return {
      board: board,
      pair: p,
      chain: res.chain,
      cleared: res.cleared,
      score: res.score,
      allClear: isCleared(board),
      height: boardHeight(board)
    };
  }

  /**
   * AI 착수 선택. skill: 0..1 (1=완벽, 0.3=가끔 실수)
   */
  function aiChooseMove(board, pair, skill, rng) {
    skill = skill === undefined ? 0.7 : skill;
    rng = rng || makeRng(7);
    var col = colorsOf(pair);
    var best = null;
    var options = [];
    for (var c = 0; c < COLS; c++) {
      var rots = col.a === col.b ? [0] : [0, 1, 2, 3];
      for (var i = 0; i < rots.length; i++) {
        var sim = simulateMove(board, c, rots[i], col.a, col.b);
        if (!sim) continue;
        var s = evaluateBoard(sim.board, sim.cleared, sim.chain, sim.allClear);
        s += (rng() - 0.5) * (1 - skill) * 60;
        options.push({ col: c, rot: rots[i], pair: sim.pair, score: s, sim: sim });
        if (!best || s > best.score) best = options[options.length - 1];
      }
    }
    return best;
  }

  // AI 가 1초 안에 판단할 수 있도록 가벼운 평가(연쇄 시뮬레이션 생략판)
  function aiChooseFast(board, pair, skill, rng) {
    skill = skill === undefined ? 0.7 : skill;
    rng = rng || makeRng(11);
    var col = colorsOf(pair);
    var best = null;
    for (var c = 0; c < COLS; c++) {
      var rots = col.a === col.b ? [0] : [0, 1, 2, 3];
      for (var i = 0; i < rots.length; i++) {
        var p = hardDrop(board, makePair(c, 1, rots[i], col.a, col.b));
        if (!p) continue;
        var tmp = cloneBoard(board);
        lockPair(tmp, p);
        var quick = quickPops(tmp);
        var s = quick.pops * 16 + quick.groups * 6 + evaluateBoard(tmp, quick.pops, quick.groups ? 1 : 0, false) * 0.5;
        s += (rng() - 0.5) * (1 - skill) * 80;
        if (!best || s > best.score) best = { col: c, rot: rots[i], pair: p, score: s };
      }
    }
    return best;
  }

  // 즉시 터지는 뿌요만 세는 빠른 휴리스틱
  function quickPops(b) {
    var groups = findGroups(b);
    var pops = 0, g = 0;
    for (var i = 0; i < groups.length; i++) {
      if (groups[i].cells.length >= 4) { pops += groups[i].cells.length; g++; }
    }
    return { pops: pops, groups: g };
  }

  /* --------------------------------------------------------------- exports */

  var PuyoCore = {
    COLS: COLS,
    ROWS: ROWS,
    VISIBLE_ROWS: VISIBLE_ROWS,
    HIDDEN_ROWS: HIDDEN_ROWS,
    OJAMA: OJAMA,
    COLORS: COLORS,

    createBoard: createBoard,
    cloneBoard: cloneBoard,
    inBounds: inBounds,
    columnHeight: columnHeight,
    boardHeight: boardHeight,
    emptyCells: emptyCells,
    isCleared: isCleared,
    countHoles: countHoles,

    applyGravity: applyGravity,
    findGroups: findGroups,
    findPops: findPops,
    resolveChain: resolveChain,
    chainMultiplier: chainMultiplier,
    garbageFor: garbageFor,

    makePair: makePair,
    pairCells: pairCells,
    canPlace: canPlace,
    tryMove: tryMove,
    tryRotate: tryRotate,
    quickTurn: quickTurn,
    hardDrop: hardDrop,
    lockPair: lockPair,
    isGameOver: isGameOver,
    spawnPair: spawnPair,
    canSpawn: canSpawn,

    dropGarbage: dropGarbage,

    makeRng: makeRng,
    fillQueue: fillQueue,
    nextFromQueue: nextFromQueue,

    simulateMove: simulateMove,
    aiChooseMove: aiChooseMove,
    aiChooseFast: aiChooseFast,
    colorsOf: colorsOf,
    evaluateBoard: evaluateBoard
  };

  if (typeof module !== 'undefined' && module.exports) module.exports = PuyoCore;
  if (root) root.PuyoCore = PuyoCore;
})(typeof globalThis !== 'undefined' ? globalThis : this);
