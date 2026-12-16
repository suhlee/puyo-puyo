#!/usr/bin/env python3
"""실전 플레이 E2E — 390×844 아이폰 화면에서 진짜 터치로 규칙·조작을 확인하고 한 판을 끝까지 둔다.

브라우저(playwright)가 필요하다. 확인하는 것
  1. 스와이프 감도(한 번에 한 칸) · 축 고정 · 버튼 이동/회전 · 쾅!
  2. 4개 이상 연결 → 터짐, 3개는 그대로
  3. 연쇄 배율 점수(1 → 1.4)와 저절로 내려가는 칸은 0점
  4. 벽·바닥 회전 보정(wall kick), 막힌 자리 퀵턴
  5. 방해뿌요 예고 → 착지 때 낙하 → 맞닿은 색이 터지면 함께 소멸
  6. 3열(스폰 자리) 막힘 → 게임오버, 결과 카드 → 다시 하기
  7. 혼자 하기를 실제로 끝까지(게임오버까지) 놓아 보기 + 페이지 오류 0

사용법: python3 tools/e2e_play.py
"""
from __future__ import annotations

import os
import sys
import time

from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "file://" + os.path.join(ROOT, "index.html")
OUT = os.path.join(os.path.dirname(ROOT), "..", "downloads")
FAILS: list[str] = []
ERRORS: list[str] = []


def ok(cond, msg, detail=""):
    print(("  ✓ " if cond else "  ✗ ") + msg + (f"  [{detail}]" if detail else ""))
    if not cond:
        FAILS.append(msg)


def main() -> None:
    with sync_playwright() as p:
        br = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        ctx = br.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2,
                             is_mobile=True, has_touch=True, locale="ko-KR")
        # 아이폰 WebView 처럼 WebGL 이 꺼진 상태
        ctx.add_init_script("""
          const orig = HTMLCanvasElement.prototype.getContext;
          HTMLCanvasElement.prototype.getContext = function (type, ...rest) {
            if (String(type).indexOf('webgl') === 0) return null;
            return orig.call(this, type, ...rest);
          };
        """)
        page = ctx.new_page()
        page.set_default_timeout(5000)
        page.on("pageerror", lambda e: ERRORS.append("pageerror: " + str(e)))
        page.on("console", lambda m: ERRORS.append("console: " + m.text) if m.type == "error" else None)
        page.on("requestfailed", lambda r: ERRORS.append("requestfailed: " + r.url))
        page.goto(URL)
        page.wait_for_timeout(500)

        cdp = ctx.new_cdp_session(page)

        def swipe(x1, y1, x2, y2, steps=6):
            cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x1, "y": y1, "id": 1}]})
            for i in range(1, steps + 1):
                page.wait_for_timeout(16)
                cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [
                    {"x": x1 + (x2 - x1) * i / steps, "y": y1 + (y2 - y1) * i / steps, "id": 1}]})
            page.wait_for_timeout(16)
            cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})

        def reset(setup, mode_js=""):
            page.evaluate("""([setup, modeJs]) => {
              const C = __PUYO_CORE__, S = __PUYO__;
              const ov = document.getElementById('overlay');
              ov.classList.remove('open'); ov.innerHTML = '';
              S.phase = 'playing'; S.anim = null; S.turn = null; S.pending = 0;
              S.score = 0; S.chainBest = 0; S.lockAccum = -1e9; S.dropAccum = 0;
              S.fx = { falls: [], pops: [], particles: [], flashes: [], squash: [] };
              S.board = C.createBoard();
              eval(setup);
              S.pairY = S.pair.y;
              if (modeJs) eval(modeJs);
            }""", [setup, mode_js])
            page.wait_for_timeout(40)

        def cells():
            return page.evaluate("""() => __PUYO__.board.reduce((n, r) => n + r.filter(v => v !== null).length, 0)""")

        print("[0] 시작 화면 — 390×844, WebGL 꺼짐")
        ok(page.evaluate("() => { try { return !document.createElement('canvas').getContext('webgl'); } catch (e) { return true; } }"),
           "WebGL 없는 환경에서도 페이지가 뜬다")
        m = page.evaluate("""() => ({sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth,
                                     sh: document.documentElement.scrollHeight, ch: document.documentElement.clientHeight})""")
        ok(m["sw"] <= m["cw"] and m["sh"] <= m["ch"], "시작 화면에 스크롤 없음", m)
        page.click('[data-cmd="start"]')
        page.wait_for_timeout(600)
        ok(page.evaluate("() => __PUYO__.phase") == "playing", "혼자 하기 시작")
        br_rect = page.evaluate("() => { const b = document.getElementById('board').getBoundingClientRect(); return {x: b.x, y: b.y, w: b.width, h: b.height}; }")
        cx = lambda c: br_rect["x"] + (c + 0.5) * (br_rect["w"] / 6)
        cy = lambda r: br_rect["y"] + (r + 0.5) * (br_rect["h"] / 12)

        print("[1] 손가락 조작")
        reset("S.pair = C.makePair(2, 2, 0, 0, 3);")
        swipe(cx(2), cy(5), cx(2) + 70, cy(5))
        page.wait_for_timeout(150)
        ok(page.evaluate("() => __PUYO__.pair.x") == 3, "70px 스와이프 → 딱 한 칸")
        reset("S.pair = C.makePair(2, 2, 0, 0, 3);")
        swipe(cx(2), cy(5), cx(2) + 20, cy(5))
        page.wait_for_timeout(150)
        ok(page.evaluate("() => __PUYO__.pair.x") == 2, "임계값 미만(20px)은 안 움직임")
        reset("S.pair = C.makePair(2, 2, 0, 0, 3);")
        swipe(cx(2), cy(5), cx(2), cy(5) + 70)
        page.wait_for_timeout(150)
        st = page.evaluate("() => ({x: __PUYO__.pair.x, score: __PUYO__.score})")
        ok(st["x"] == 2 and st["score"] == 1, "아래로 스와이프 → 소프트 드롭(+1), 옆 칸 안 딸려감", st)
        reset("S.pair = C.makePair(2, 2, 0, 0, 3);")
        page.click('[data-act="right"]')
        page.click('[data-act="right"]')
        page.click('[data-act="rotR"]')
        ok(page.evaluate("() => [__PUYO__.pair.x, __PUYO__.pair.rot].join(',')") == "4,1", "▶▶ ↻ 로 두 칸 이동·회전")
        page.click('[data-act="hard"]')
        page.wait_for_timeout(400)
        ok(cells() == 2, "쾅! 으로 두 개 착지")

        print("[2] 터짐 판정")
        reset("for (var c = 0; c < 3; c++) S.board[12][c] = 0; S.pair = C.makePair(3, 2, 0, 0, 0);")
        page.click('[data-act="hard"]')
        page.wait_for_timeout(1500)
        ok(cells() == 0, "가로 4개 → 터짐")
        reset("S.board[12][2] = 0; S.board[11][2] = 0; S.pair = C.makePair(2, 2, 0, 0, 1);")
        page.click('[data-act="hard"]')
        page.wait_for_timeout(1200)
        ok(cells() == 4, "같은 색 3개는 안 터짐")

        print("[3] 연쇄 점수")
        reset("""
          for (var r = 9; r <= 12; r++) S.board[r][0] = 0;
          for (var r2 = 6; r2 <= 8; r2++) S.board[r2][0] = 1;
          S.board[12][1] = 2; S.board[11][1] = 1;
          S.pair = C.makePair(5, 2, 0, 3, 3);
        """)
        before = page.evaluate("() => __PUYO__.score")
        page.click('[data-act="hard"]')
        for _ in range(40):
            page.wait_for_timeout(80)
            if page.evaluate("() => !__PUYO__.anim && __PUYO__.chainBest === 2"):
                break
        after = page.evaluate("() => ({score: __PUYO__.score, chain: __PUYO__.chainBest, callout: document.getElementById('callout').textContent})")
        ok(after["chain"] == 2, "2연쇄 판정", after)
        ok(after["score"] - before == 96 + 20, "2연쇄 점수 = 40 + 56 + 쾅! 20", after["score"] - before)
        ok("2연쇄" in (after["callout"] or ""), "2연쇄 콜아웃", after["callout"])
        reset("S.pair = C.makePair(2, 2, 0, 0, 1);")
        page.wait_for_timeout(1600)   # 세 칸쯤 저절로 내려간다
        ok(page.evaluate("() => __PUYO__.score") == 0, "저절로 내려간 칸은 점수 0", page.evaluate("() => __PUYO__.score"))

        print("[4] 회전 보정")
        reset("S.pair = C.makePair(0, 2, 0, 0, 1);")
        page.click('[data-act="rotL"]')
        page.wait_for_timeout(80)
        ok(page.evaluate("() => [__PUYO__.pair.x, __PUYO__.pair.rot].join(',')") == "1,3", "왼쪽 벽에서 회전 → 한 칸 안쪽")
        reset("for (var c = 0; c < 6; c++) S.board[12][c] = 2; S.board[12][2] = null; S.pair = C.makePair(2, 2, 1, 0, 1); S.pair.y = 10;")
        page.click('[data-act="rotR"]')
        page.wait_for_timeout(80)
        ok(page.evaluate("() => __PUYO__.pair.rot") == 2, "바닥 근처에서 회전 → 위로 보정")
        reset("""
          for (var r = 3; r < 13; r++) for (var c = 0; c < 6; c++) S.board[r][c] = 3;
          for (var c2 = 0; c2 < 6; c2++) if (c2 !== 2) { S.board[2][c2] = 3; S.board[1][c2] = 3; }
          S.pair = C.makePair(2, 2, 0, 0, 1); S.lastRotAt = 0;
        """)
        page.keyboard.press("x")
        page.keyboard.press("x")
        page.wait_for_timeout(30)
        ok(page.evaluate("() => [__PUYO__.pair.a, __PUYO__.pair.b].join(',')") == "1,0", "막힌 자리 빠른 두 번 → 퀵턴(색 교환)")

        print("[5] 방해뿌요 (AI 대전 모드)")
        page.evaluate("""() => {
          __PUYO__.mode = 'vs'; __PUYO__.ojamaOn = true;
          __PUYO__.ai = { board: __PUYO_CORE__.createBoard(), queue: [], rng: __PUYO_CORE__.makeRng(3),
                          pending: 0, timer: 0, think: 1e9, skill: 1, chain: 0, topWarn: false };
        }""")
        reset("S.pair = C.makePair(2, 2, 0, 0, 1); S.pending = 8; window.PuyoGame.updOjama();")
        icons = page.evaluate("""() => ({shown: !document.getElementById('ojamaWarn').hidden,
                                         html: document.getElementById('ojamaIcons').innerHTML,
                                         n: document.getElementById('ojamaCount').textContent})""")
        ok(icons["shown"] and "oj-big" in icons["html"] and "oj-small" in icons["html"] and icons["n"] == "8",
           "😈 예고 아이콘(큰 6 + 작은 2)", icons)
        page.click('[data-act="hard"]')
        page.wait_for_timeout(1500)
        oj = page.evaluate("""() => ({oj: __PUYO__.board.reduce((n, r) => n + r.filter(v => v === -1).length, 0),
                                       pending: __PUYO__.pending})""")
        ok(oj["oj"] == 8 and oj["pending"] == 0, "착지하면 방해뿌요 8개가 내려온다", oj)
        reset("""
          S.board[12][0] = -1; S.board[11][0] = -1;
          S.board[12][1] = 0; S.board[11][1] = 0; S.board[10][1] = 0;
          S.pair = C.makePair(1, 2, 0, 0, 0);
        """)
        page.click('[data-act="hard"]')
        page.wait_for_timeout(1600)
        oj2 = page.evaluate("""() => ({oj: __PUYO__.board.reduce((n, r) => n + r.filter(v => v === -1).length, 0),
                                        colored: __PUYO__.board.reduce((n, r) => n + r.filter(v => v !== null && v !== -1).length, 0)})""")
        ok(oj2["colored"] == 0 and oj2["oj"] == 0, "맞닿은 색이 터지면 방해뿌요도 함께 사라진다", oj2)

        print("[6] 3열 막힘 → 게임오버")
        page.evaluate("() => { __PUYO__.mode = 'solo'; }")
        reset("""
          document.getElementById('overlay').classList.remove('open'); document.getElementById('overlay').innerHTML = '';
          for (var r = 1; r < 13; r++) S.board[r][2] = r % 4;
          S.pair = C.makePair(0, 2, 0, 3, 3);
        """)
        page.click('[data-act="hard"]')
        page.wait_for_timeout(2000)
        over = page.evaluate("""() => ({phase: __PUYO__.phase,
                                        card: (document.querySelector('#overlay .card h1') || {}).textContent || null})""")
        ok(over["phase"] == "over" and over["card"], "3열이 막히면 게임오버 + 결과 카드", over)
        page.click('[data-cmd="start"]')
        page.wait_for_timeout(500)
        ok(page.evaluate("() => __PUYO__.phase") == "playing" and page.evaluate("() => __PUYO__.score") == 0, "다시 하기 → 새 판")

        print("[7] 혼자 하기를 끝까지 (실제 버튼 터치)")
        pieces = 0
        started = time.time()
        shots = os.path.abspath(os.path.join(OUT, "check-puyo-solo-play.png"))
        try:
            os.makedirs(os.path.dirname(shots), exist_ok=True)
        except OSError:
            shots = None

        def tap(act):
            try:
                if page.evaluate("() => document.getElementById('overlay').classList.contains('open')"):
                    return False
                page.tap(f'[data-act="{act}"]')
                return True
            except Exception:
                return False

        while time.time() - started < 150:
            st = page.evaluate("""() => ({phase: __PUYO__.phase,
                                           pair: __PUYO__.pair ? {x: __PUYO__.pair.x, rot: __PUYO__.pair.rot} : null,
                                           over: document.getElementById('overlay').classList.contains('open')})""")
            if st["phase"] != "playing" or not st["pair"] or st["over"]:
                break
            # 24수까지는 엔진이 고른 좋은 수, 그 뒤로는 3열에 채워 빨리 끝낸다
            target = page.evaluate("""(bad) => {
              const C = __PUYO_CORE__, S = __PUYO__;
              if (!S.pair) return null;
              if (bad) return {col: 0, rot: 2};
              const b = C.aiChooseFast(S.board, [S.pair.a, S.pair.b], 0.6, C.makeRng(S.placed + 7));
              return b ? {col: b.col, rot: b.rot} : null;
            }""", pieces >= 24)
            if not target:
                page.wait_for_timeout(120)
                continue
            x = st["pair"]["x"]
            for _ in range(8):
                if x == target["col"]:
                    break
                if not tap("right" if target["col"] > x else "left"):
                    break
                page.wait_for_timeout(25)
                x = page.evaluate("() => __PUYO__.pair ? __PUYO__.pair.x : -1")
            for _ in range(4):
                if page.evaluate("() => __PUYO__.pair ? __PUYO__.pair.rot : -1") == target["rot"]:
                    break
                if not tap("rotR"):
                    break
                page.wait_for_timeout(25)
            if tap("hard"):
                pieces += 1
            for _ in range(30):
                page.wait_for_timeout(60)
                if page.evaluate("() => !__PUYO__.anim && (!!__PUYO__.pair || __PUYO__.phase !== 'playing')"):
                    break
            if pieces == 14 and shots:
                page.screenshot(path=shots)
        final = page.evaluate("""() => ({phase: __PUYO__.phase, score: __PUYO__.score, level: __PUYO__.level,
                                          chain: __PUYO__.chainBest, best: __PUYO__.best,
                                          card: (document.querySelector('#overlay .card h1') || {}).textContent || null})""")
        print("    놓은 조각:", pieces, "/ 결과:", final)
        ok(pieces >= 20, "20조각 이상 실제로 놓았다", pieces)
        ok(final["phase"] == "over" and final["card"], "판이 차서 게임오버 + 결과 카드", final)
        ok(final["score"] > 0 and final["best"] >= final["score"], "점수·최고점 기록", final)
        ok(final["level"] >= 2, "레벨 업", final["level"])
        br.close()

    print("\n페이지 오류:", len(ERRORS))
    for e in ERRORS[:8]:
        print("  !", e)
    if ERRORS:
        FAILS.append("페이지 오류 발생")
    if FAILS:
        print(f"\n❌ {len(FAILS)}개 실패")
        sys.exit(1)
    print("\n✅ 실전 플레이 E2E 통과")


if __name__ == "__main__":
    main()
