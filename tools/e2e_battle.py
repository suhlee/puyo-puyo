#!/usr/bin/env python3
"""피클 대전(원격 대전) E2E — 진짜 두 사람처럼 브라우저 두 개로 붙여 본다.

backend(app.py)를 두 포트(사용자 A/B)로 띄우고, playwright 로 두 화면을 열어
방 만들기 → 코드로 참가 → 둘 다 준비 → 3·2·1 동시 출발 → 보드/점수 동기화 →
방해뿌요 주고받기 → 한쪽 게임오버 → 승패 카드 → 다시 대전까지 확인한다.

사용법: python3 tools/e2e_battle.py   (playwright 필요)
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time

from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = "/tmp/puyo-e2e-battle"
A_PORT, B_PORT = 8031, 8032
FAILS: list[str] = []


def ok(cond, msg):
    print(("  ✓ " if cond else "  ✗ ") + msg)
    if not cond:
        FAILS.append(msg)


def boot():
    shutil.rmtree(DATA, ignore_errors=True)
    os.makedirs(DATA, exist_ok=True)
    procs = []
    for port, user in ((A_PORT, "player-a"), (B_PORT, "player-b")):
        env = dict(os.environ, DATA_DIR=DATA)
        p = subprocess.Popen(
            [sys.executable, os.path.join(ROOT, "tools", "puyo_e2e_server.py"), str(port), user],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        procs.append(p)
    time.sleep(2.0)
    return procs


def board_cells(page):
    return page.evaluate("""() => {
      const S = __PUYO__;
      if (!S.board) return 0;
      return S.board.reduce((n, row) => n + row.filter(v => v !== null).length, 0);
    }""")


def battle(page):
    return page.evaluate("() => window.PuyoBattle.state()")


def main() -> None:
    procs = boot()
    errors: list[str] = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
            ctx_a = browser.new_context(viewport={"width": 390, "height": 844}, locale="ko-KR")
            ctx_b = browser.new_context(viewport={"width": 390, "height": 844}, locale="ko-KR")
            a = ctx_a.new_page()
            b = ctx_b.new_page()
            for tag, pg in (("A", a), ("B", b)):
                pg.on("pageerror", lambda e, t=tag: errors.append(f"[{t}] {e}"))
                pg.on("console", lambda m, t=tag: errors.append(f"[{t}] {m.text}") if m.type == "error" else None)

            print("[0] 두 화면 열기")
            a.goto(f"http://127.0.0.1:{A_PORT}/")
            b.goto(f"http://127.0.0.1:{B_PORT}/")
            a.wait_for_timeout(600)
            ok(a.evaluate("() => !!window.PuyoBattle && !!window.PuyoGame"), "A: 대전 모듈 로드")
            ok(b.evaluate("() => !!window.PuyoBattle && !!window.PuyoGame"), "B: 대전 모듈 로드")

            print("[1] 방 만들기 / 코드로 참가")
            a.click("text=피클 대전")
            a.wait_for_timeout(300)
            ok(a.locator("text=방 만들기").count() == 1, "A: 대전 로비 표시")
            a.fill("#btName", "수형")
            a.click("text=방 만들기")
            a.wait_for_timeout(900)
            code = (a.text_content("#btRoom") or "").strip()
            print("    방 코드:", code)
            ok(re.fullmatch(r"[A-Z0-9]{4}", code) is not None, "A: 4자리 방 코드 표시")

            b.click("text=피클 대전")
            b.wait_for_timeout(300)
            b.fill("#btName", "지은")
            b.fill("#btCode", code)
            b.click("text=참가")
            b.wait_for_timeout(900)
            ok(battle(b)["room"] == code, "B: 같은 방에 들어감")
            a.wait_for_timeout(1200)
            ok("지은" in (a.text_content("#seatOpp") or ""), "A: 상대 이름이 보임")

            print("[2] 둘 다 준비 → 3·2·1 동시 출발")
            a.click("#btReady")
            a.wait_for_timeout(700)
            b.click("#btReady")
            b.wait_for_timeout(500)
            ok(a.evaluate("() => !document.getElementById('countdown').hidden"), "A: 카운트다운 표시")
            ok(b.evaluate("() => !document.getElementById('countdown').hidden"), "B: 카운트다운 표시")
            nums = set()
            for _ in range(10):
                nums.add(a.text_content("#cdNum"))
                a.wait_for_timeout(300)
            print("    카운트다운:", sorted(x for x in nums if x))
            ok(any(n in nums for n in ("3", "2", "1")), "A: 3·2·1 숫자가 흐름")
            a.wait_for_timeout(2600)
            ok(a.evaluate("() => __PUYO__.phase") == "playing", "A: 대전 시작")
            ok(b.evaluate("() => __PUYO__.phase") == "playing", "B: 대전 시작")
            ok(a.evaluate("() => __PUYO__.mode") == "remote", "A: mode=remote")
            ok(a.locator("#aiPanel").is_visible(), "A: 왼쪽 위 상대 패널 보임")
            ok(a.evaluate("() => !document.getElementById('oppScoreBox').hidden"), "A: 상대 점수 표시")
            ok(a.evaluate("() => document.getElementById('roomChipCode').textContent") == code, "A: 상단에 방 코드")

            print("[3] 보드·점수 실시간 동기화")
            a.bring_to_front()
            # 한 열에만 쌓으면 6수 만에 그 열이 차서 게임오버가 되므로 열을 옮겨 가며 놓는다
            for i in range(6):
                a.keyboard.press("ArrowLeft" if i % 2 else "ArrowRight")
                a.keyboard.press(" ")
                a.wait_for_timeout(420)
            before = board_cells(a)
            a.wait_for_timeout(1800)
            seen = b.evaluate("""() => {
              const st = window.PuyoBattle.state();
              const board = window.PuyoBattle.oppBoard();
              return {score: st.opp ? st.opp.score : -1,
                      cells: board ? board.reduce((n, row) => n + row.filter(v => v !== null).length, 0) : 0,
                      canvasVisible: !!document.getElementById('aiCanvas')};
            }""")
            print("    A 쌓은 칸:", before, "/ B 가 본 칸:", seen)
            ok(seen["cells"] > 0, "B 화면에 A 의 미니 보드가 그려짐")
            ok(seen["cells"] == before, "B 가 본 칸 수가 A 판과 같음")
            ok(seen["canvasVisible"], "상대 미니 보드 캔버스 있음")

            print("[4] 연쇄 → 방해뿌요가 상대에게")
            a.bring_to_front()
            a.evaluate("""() => {
              const C = __PUYO_CORE__, S = __PUYO__;
              S.board = C.createBoard(); S.anim = null; S.turn = null;
              for (let r = 9; r <= 12; r++) S.board[r][0] = 0;
              for (let r = 6; r <= 8; r++) S.board[r][0] = 1;
              for (let r = 3; r <= 5; r++) S.board[r][0] = 2;
              S.board[12][1] = 0; S.board[11][1] = 1; S.board[10][1] = 2;
              S.pair = C.makePair(5, 2, 0, 3, 3); S.pairY = 2;
            }""")
            a.keyboard.press(" ")
            a.wait_for_timeout(2600)
            chain_a = a.evaluate("() => __PUYO__.chainBest")
            print("    A 최고 연쇄:", chain_a)
            ok(chain_a >= 2, "A 가 연쇄를 냄")
            b.wait_for_timeout(1600)
            st_b = battle(b)
            print("    B 에게 온 방해 예고:", st_b["me"]["incoming"] if st_b["me"] else None,
                  "/ B 판에 보이는 예고:", b.evaluate("() => __PUYO__.pending"))
            ok((st_b["me"]["incoming"] if st_b["me"] else 0) > 0, "서버가 B 에게 방해뿌요를 예고")
            ok(b.evaluate("() => __PUYO__.pending") > 0, "B 화면에 예고 숫자")
            ok(b.evaluate("() => !document.getElementById('ojamaWarn').hidden"), "B: 😈 예고 표시가 보임")

            b.bring_to_front()
            pending_before = b.evaluate("() => __PUYO__.pending")
            b.keyboard.press(" ")
            b.wait_for_timeout(1500)
            oj = b.evaluate("""() => {
              let o = 0;
              for (const row of __PUYO__.board) for (const v of row) if (v === -1) o++;
              return {ojama: o, pending: __PUYO__.pending};
            }""")
            print("    B 판 방해뿌요:", oj, "(예고", pending_before, ")")
            ok(oj["ojama"] > 0, "B 판에 방해뿌요가 떨어짐")
            ok(oj["pending"] < pending_before, "떨어뜨린 만큼 예고가 줄어듦")

            print("[5] A 가 차서 게임오버 → B 승리")
            a.bring_to_front()
            a.evaluate("""() => {
              const C = __PUYO_CORE__, S = __PUYO__;
              for (let c = 0; c < 6; c++) for (let r = 1; r < 13; r++) S.board[r][c] = (r * 2 + c) % 4;
              S.pair = C.makePair(2, 2, 0, 0, 0); S.pairY = 2;
            }""")
            a.keyboard.press(" ")
            a.wait_for_timeout(2600)
            ok(a.evaluate("() => __PUYO__.phase") == "over", "A: 판이 참")
            ok(a.locator("text=아쉽다!").count() == 1, "A: 패배 카드")
            b.wait_for_timeout(1600)
            ok(b.locator("text=이겼다!").count() == 1, "B: 승리 카드")
            st = battle(b)
            ok(st["result"] and st["result"]["winner"] == "me", "B 결과: winner=me")

            print("[6] 다시 대전")
            b.click("text=다시 대전")
            b.wait_for_timeout(1400)
            ok(b.locator("#btRoom").count() == 1, "B: 대진표(방 코드) 화면으로")
            a.wait_for_timeout(1600)
            ok(a.locator("#btRoom").count() == 1, "A: 다시 준비 화면")
            ok(a.text_content("#btRoom").strip() == code, "A: 같은 방 코드 유지")

            print("[7] 나가기")
            a.click("text=나가기")
            a.wait_for_timeout(900)
            ok(battle(a)["room"] is None, "A: 방에서 나옴")

            browser.close()
    finally:
        for p in procs:
            p.terminate()

    print("\n페이지 오류:", len(errors))
    for e in errors[:12]:
        print("  !", e)
    if errors:
        FAILS.append("페이지 오류 발생")
    if FAILS:
        print(f"\n❌ {len(FAILS)}개 실패")
        sys.exit(1)
    print("\n✅ 피클 대전 E2E 통과")


if __name__ == "__main__":
    main()
