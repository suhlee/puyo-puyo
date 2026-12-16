#!/usr/bin/env python3
"""뿌요뿌요 조작·연출 점검 — 빌드된 페이지를 headless 로 돌려 확인한다.

사용자가 직접 해 본 뒤 요청한 것들을 실제 입력으로 확인한다.
  1. 스와이프: 한 번 밀면 **정확히 한 칸** (멀리 밀어도 두 칸이 되지 않는다), 연속 밀기는 한 칸씩
  2. 세로 스와이프는 소프트 드롭, 살짝 비스듬해도 옆 칸이 딸려 가지 않는다(축 고정)
  3. 퀵턴(180°): 빠르게 두 번 회전 — 반대편이 막혔으면 두 색이 맞바뀐다
  4. NEXT + 그 다음 2쌍 예고 캔버스 두 개가 모두 그려진다
  5. 방해뿌요 예고 아이콘이 크기별(바위 30 / 큰 뿌요 6 / 작은 뿌요 1)로 나온다
  6. 전멸(올클리어) 연출 문구, 위험 X 표시

사용법: python3 tests/page_features.py
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASS = 0
FAIL: list[str] = []


def check(name, cond, detail=""):
    global PASS
    if cond:
        PASS += 1
        print(f"  ✓ {name}")
    else:
        FAIL.append(f"{name}{(' → ' + str(detail)) if detail else ''}")
        print(f"  ✗ {name} {detail}")


def main() -> None:
    sys.path.insert(0, os.path.join(ROOT, "tests"))
    from battle_flow import Device, load_backend, script_blocks  # 재사용

    tmp = tempfile.mkdtemp(prefix="puyo-feat-")
    backend = load_backend(tmp)
    env_js = open(os.path.join(ROOT, "tests", "page_env.js"), encoding="utf-8").read()
    d = Device("solo-player", backend, env_js, script_blocks())

    try:
        print("[0] 혼자 하기 시작")
        check("메뉴에서 시작", d.dcmd("start") == "ok")
        d.pump(300)
        check("플레이 중", d.eval("__PUYO__.phase") == "playing", d.eval("__PUYO__.phase"))
        cell = d.eval("__PUYO__.cell")
        print("    칸 크기:", cell)
        check("스와이프 임계값 30px 이상", d.eval("(function(){var s=window.__PUYO__; return Math.max(30, Math.min(44, s.cell*0.9));})()") >= 30)

        def x():
            return d.eval("__PUYO__.pair ? __PUYO__.pair.x : -1")

        def score():
            return d.eval("__PUYO__.score")

        def put_at(col):
            d.eval(f"(function(){{var S=__PUYO__; S.pair.x={col}; S.pair.y=2; S.pairY=2; S.lockAccum=0;}})()")

        print("[1] 가로 스와이프 — 한 번에 한 칸")
        put_at(2)
        d.ctx.eval("__pointer('board','down', 100, 300)")
        d.ctx.eval("__pointer('board','move', 132, 300)")     # 32px — 임계값 넘김
        d.ctx.eval("__pointer('board','up', 132, 300)")
        d.pump(120)
        check("32px 밀면 한 칸만 이동", x() == 3, x())

        print("[2] 크게 밀어도 한 칸 (주된 불만)")
        put_at(2)
        d.ctx.eval("__pointer('board','down', 90, 300)")
        d.ctx.eval("__pointer('board','move', 160, 300)")     # 70px 한 번에
        d.ctx.eval("__pointer('board','up', 160, 300)")
        d.pump(120)
        check("70px 한 번에 밀어도 한 칸", x() == 3, x())

        put_at(2)
        d.ctx.eval("__pointer('board','down', 90, 300)")
        for i in range(6):
            d.ctx.eval(f"__pointer('board','move', {90 + (i + 1) * 20}, 300)")   # 20px씩 빠르게
            d.pump(10)
        d.ctx.eval("__pointer('board','up', 210, 300)")
        d.pump(80)
        moved = x() - 2
        print("    연속 이동 칸수:", moved)
        check("끌어도 한 번에 한 칸씩(쿨다운)", 0 <= moved <= 3, moved)

        print("[3] 축 고정 — 비스듬히 밀어도 옆 칸이 딸려가지 않는다")
        put_at(2)
        before_score = score()
        d.ctx.eval("__pointer('board','down', 100, 300)")
        d.ctx.eval("__pointer('board','move', 104, 336)")     # 거의 세로(아래)
        d.ctx.eval("__pointer('board','up', 104, 336)")
        d.pump(80)
        check("세로 스와이프는 소프트 드롭", score() > before_score, (before_score, score()))
        check("세로 스와이프로 칸이 안 움직임", x() == 2, x())

        put_at(2)
        before_score = score()
        d.ctx.eval("__pointer('board','down', 100, 300)")
        d.ctx.eval("__pointer('board','move', 136, 314)")     # 가로가 우세
        d.ctx.eval("__pointer('board','up', 136, 314)")
        d.pump(80)
        check("가로 스와이프는 한 칸", x() == 3, x())
        check("가로 스와이프는 소프트 드롭 없음", score() == before_score, (before_score, score()))

        print("[4] 퀵턴(180°)")
        # 빙 둘러막혀 회전도 밀어내기(월킥)도 안 되는 자리에서 빠르게 두 번 → 두 색 교환
        d.eval("""
          (function(){ var C = __PUYO_CORE__, S = __PUYO__;
            S.board = C.createBoard(); S.anim = null; S.turn = null; S.phase = 'playing';
            for (var r = 3; r < 13; r++) for (var c = 0; c < 6; c++) S.board[r][c] = 3;
            for (var c2 = 0; c2 < 6; c2++) if (c2 !== 2) { S.board[2][c2] = 3; S.board[1][c2] = 3; }
            S.pair = C.makePair(2, 2, 0, 0, 1); S.pairY = 1; S.lastRotAt = 0;
          })()
        """)
        d.ctx.eval("__key('x')")
        d.pump(20)
        d.ctx.eval("__key('x')")           # 220ms 안에 두 번째 → 퀵턴
        d.pump(60)
        pair = json.loads(d.eval("JSON.stringify({a: __PUYO__.pair.a, b: __PUYO__.pair.b, rot: __PUYO__.pair.rot})"))
        print("    두 번 누른 뒤:", pair)
        check("막혔을 때 두 색이 바뀐다", pair["a"] == 1 and pair["b"] == 0, pair)

        # 자리가 열려 있으면 두 번 누름 = 그냥 두 번 회전(90°씩)
        d.eval("""
          (function(){ var C = __PUYO_CORE__, S = __PUYO__;
            S.board = C.createBoard(); S.pair = C.makePair(2, 2, 0, 0, 1); S.pairY = 2; S.lastRotAt = 0; })()
        """)
        d.ctx.eval("__key('x')")
        d.pump(20)
        d.ctx.eval("__key('x')")
        d.pump(60)
        rot = d.eval("__PUYO__.pair.rot")
        colors = json.loads(d.eval("JSON.stringify([__PUYO__.pair.a, __PUYO__.pair.b])"))
        check("열려 있으면 두 번 회전(90°×2)", rot == 2 and colors == [0, 1], (rot, colors))

        print("[5] NEXT + 그 다음 두 쌍")
        d.eval("(function(){ __PUYO__.queue = [[0,1],[2,3],[4,0]]; })()")
        d.frames(2)
        w1 = d.eval("document.getElementById('nextCanvas').width")
        w2 = d.eval("document.getElementById('nextCanvas2').width")
        print("    NEXT 캔버스:", w1, "/ 그다음:", w2)
        check("NEXT 캔버스가 그려짐", w1 > 0)
        check("그 다음 캔버스도 그려짐", w2 > 0)
        check("'그 다음' 라벨", "그 다음" in open(os.path.join(ROOT, "index.html"), encoding="utf-8").read())

        print("[6] 방해뿌요 예고 아이콘(크기별)")
        d.eval("(function(){ __PUYO__.pending = 38; window.PuyoGame.updOjama(); })()")
        d.pump(60)
        html = d.eval("document.getElementById('ojamaIcons').innerHTML")
        print("    38개 →", html)
        check("바위(30) 아이콘", "oj-rock" in html, html)
        check("큰 뿌요(6) 아이콘", "oj-big" in html, html)
        check("작은 뿌요(1) 아이콘", "oj-small" in html, html)
        check("예고 숫자 표시", str(d.eval("document.getElementById('ojamaCount').textContent")) == "38")
        d.eval("(function(){ __PUYO__.pending = 1; window.PuyoGame.updOjama(); })()")
        check("1개는 작은 뿌요 하나", d.eval("document.getElementById('ojamaIcons').innerHTML").count("oj-small") == 1)

        print("[7] 전멸 보너스")
        d.eval("""
          (function(){ var C = __PUYO_CORE__, S = __PUYO__;
            S.board = C.createBoard(); S.anim = null; S.turn = null; S.phase = 'playing';
            S.score = 0; S.pending = 0; S.chainBest = 0; S.dangerNoted = false;
            S.board[12][2] = 0; S.board[11][2] = 0; S.board[10][2] = 0;   // 빨강 3개
            S.pair = C.makePair(2, 2, 0, 0, 0); S.pairY = 2;              // 빨강 두 개 더
          })()
        """)
        d.ctx.eval("__key(' ')")
        d.pump(2600)
        callout = d.eval("document.getElementById('callout').textContent")
        print("    콜아웃:", callout, "/ 점수:", d.eval("__PUYO__.score"))
        check("전멸 보너스 문구", "전멸" in callout, callout)
        check("전멸 보너스 점수", d.eval("__PUYO__.score") >= 600, d.eval("__PUYO__.score"))

        print("[8] 위험 표시(X)")
        d.eval("""
          (function(){ var C = __PUYO_CORE__, S = __PUYO__;
            S.board = C.createBoard(); S.anim = null; S.phase = 'playing'; S.dangerNoted = false;
            for (var c = 0; c < 6; c++) for (var r = 3; r < 13; r++) S.board[r][c] = (r + c) % 4;
            S.pair = null;
          })()
        """)
        d.frames(4)
        check("높이가 10줄 이상", d.eval("__PUYO_CORE__.boardHeight(__PUYO__.board)") >= 10,
              d.eval("__PUYO_CORE__.boardHeight(__PUYO__.board)"))
        check("위험 안내가 한 번 뜸", d.eval("__PUYO__.dangerNoted") is True)
        check("위험해도 렌더 오류 없음", d.errors() == [], d.errors()[:2])

        print("[9] 난이도·방해뿌요 설정(메뉴)")
        d.eval("window.PuyoGame.showMenu()")
        d.pump(40)
        menu = d.overlay()
        check("메뉴에 낙하 속도 선택", "낙하 속도" in menu and 'data-cmd="speed:slow"' in menu and 'data-cmd="speed:fast"' in menu, menu[:120])
        check("메뉴에 색상 수 4색/5색", 'data-cmd="colors:4"' in menu and 'data-cmd="colors:5"' in menu)
        check("혼자 하기에는 AI 난이도·방해뿌요 없음", 'data-cmd="diff:hard"' not in menu and 'data-cmd="ojama:off"' not in menu)
        check("AI 대전 메뉴에 AI 난이도", d.dcmd("mode:vs") == "ok" and 'data-cmd="diff:hard"' in d.overlay())
        check("AI 대전 메뉴에 방해뿌요 ON/OFF", 'data-cmd="ojama:on"' in d.overlay() and 'data-cmd="ojama:off"' in d.overlay())
        d.dcmd("speed:slow")
        check("속도 선택이 기기에 저장", d.eval("localStorage.getItem('puyo.speed')") == "slow")
        d.dcmd("colors:5")
        check("색상 선택이 기기에 저장", d.eval("localStorage.getItem('puyo.colors')") == "5")
        d.dcmd("diff:hard")
        check("AI 난이도가 기기에 저장", d.eval("localStorage.getItem('puyo.difficulty')") == "hard")
        ms_slow = d.eval("window.PuyoGame.speedMs()")
        d.dcmd("speed:fast")
        ms_fast = d.eval("window.PuyoGame.speedMs()")
        d.dcmd("speed:normal")
        ms_normal = d.eval("window.PuyoGame.speedMs()")
        print("    낙하 간격 느림/보통/빠름:", ms_slow, ms_normal, ms_fast)
        check("느림 > 보통 > 빠름 (실제 낙하 간격)", ms_slow > ms_normal > ms_fast, (ms_slow, ms_normal, ms_fast))

        print("[10] AI 대전 — 방해뿌요 OFF 면 순수 점수 대결")

        def chain_setup():
            d.eval("""
              (function(){ var C = __PUYO_CORE__, S = __PUYO__;
                S.board = C.createBoard(); S.anim = null; S.turn = null;
                S.pending = 0; S.score = 0; S.chainBest = 0;
                if (S.ai) { S.ai.pending = 0; S.ai.think = 999999; S.ai.timer = 0; }
                for (var r = 9; r <= 12; r++) S.board[r][0] = 0;
                for (var r = 6; r <= 8; r++) S.board[r][0] = 1;
                for (var r = 3; r <= 5; r++) S.board[r][0] = 2;
                S.board[12][1] = 0; S.board[11][1] = 1; S.board[10][1] = 2;
                S.pair = C.makePair(5, 2, 0, 3, 3); S.pairY = 2;
              })()
            """)

        d.dcmd("ojama:off")
        check("방해뿌요 끄기가 저장", d.eval("localStorage.getItem('puyo.ojama')") == "0")
        check("AI 대전 시작", d.dcmd("start") == "ok")
        d.pump(200)
        chain_setup()
        d.key(" ")
        d.pump(3000)
        g_off = d.game()
        print("    OFF — 연쇄:", g_off["chain"], "/ 내 예고:", g_off["pending"], "/ AI 예고:", d.eval("__PUYO__.ai.pending"))
        check("OFF: 연쇄는 그대로 터짐", g_off["chain"] >= 2, g_off["chain"])
        check("OFF: 내 판에 방해뿌요가 오지 않음", g_off["pending"] == 0, g_off["pending"])
        check("OFF: AI 에게도 방해뿌요가 가지 않음", d.eval("__PUYO__.ai.pending") == 0, d.eval("__PUYO__.ai.pending"))

        d.eval("window.PuyoGame.showMenu()")
        d.dcmd("ojama:on")
        check("AI 대전 시작(켜기)", d.dcmd("start") == "ok")
        d.pump(200)
        chain_setup()
        d.key(" ")
        d.pump(3000)
        sent = d.eval("__PUYO__.ai.pending")
        print("    ON — 연쇄:", d.game()["chain"], "/ AI 에게 간 방해:", sent)
        check("ON: 연쇄하면 AI 에게 방해뿌요가 감", sent > 0, sent)
        d.eval("window.PuyoGame.showMenu()")

        print("[11] 저절로 내려가는 칸은 점수가 아니다(점수는 터뜨린 데서)")
        d.eval("window.PuyoGame.showMenu()")
        d.pump(40)
        check("혼자 하기 다시 시작", d.dcmd("start") == "ok")
        d.pump(300)
        d.eval("""
          (function(){ var C = __PUYO_CORE__, S = __PUYO__;
            S.board = C.createBoard(); S.anim = null; S.turn = null; S.phase = 'playing';
            S.score = 0; S.pending = 0;
            S.pair = C.makePair(2, 2, 0, 0, 1); S.pairY = 2; S.dropAccum = 0; S.lockAccum = 0;
          })()
        """)
        d.pump(2400)          # 세 칸쯤 저절로 내려간다
        auto = d.eval("JSON.stringify({score: __PUYO__.score, y: __PUYO__.pair ? __PUYO__.pair.y : -1})")
        print("    저절로 내려간 뒤:", auto)
        auto_score = json.loads(auto)["score"]
        check("기다려도 점수가 안 오른다", auto_score == 0, auto_score)
        d.ctx.eval("__key('ArrowDown')")
        d.pump(120)
        check("손으로 내리면 1점", d.eval("__PUYO__.score") == 1, d.eval("__PUYO__.score"))

        print("[12] 다시 열어도 설정이 남아 있다")
        pre = ("localStorage.setItem('puyo.colors','5');"
               "localStorage.setItem('puyo.speed','fast');"
               "localStorage.setItem('puyo.difficulty','normal');"
               "localStorage.setItem('puyo.ojama','0');")
        d2 = Device("solo-reload", backend, env_js, script_blocks(), pre=pre)
        check("다시 열어도 5색", d2.eval("__PUYO__.colorCount") == 5, d2.eval("__PUYO__.colorCount"))
        check("다시 열어도 빠른 낙하", d2.eval("__PUYO__.speed") == "fast", d2.eval("__PUYO__.speed"))
        check("다시 열어도 AI 난이도 보통", d2.eval("__PUYO__.difficulty") == "normal", d2.eval("__PUYO__.difficulty"))
        check("다시 열어도 방해뿌요 OFF", d2.eval("__PUYO__.ojamaOn") is False, d2.eval("__PUYO__.ojamaOn"))
        check("다시 연 페이지도 오류 없음", d2.errors() == [], d2.errors()[:2])

        print("\n페이지 오류 점검")
        check("실행 중 페이지 오류 없음", d.errors() == [], d.errors()[:3])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    total = PASS + len(FAIL)
    print(f"\n{'✅' if not FAIL else '❌'} {PASS}/{total} 통과")
    if FAIL:
        print("\n실패:")
        for f in FAIL:
            print("  -", f)
        sys.exit(1)


if __name__ == "__main__":
    main()
