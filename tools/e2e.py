#!/usr/bin/env python3
"""브라우저에서 실제로 게임을 돌려 보는 E2E 점검 (개발/검증용).

- 무작위로 오래 플레이하며 페이지 오류가 없는지
- 연쇄·방해뿌요·게임오버·일시정지·토글이 실제로 동작하는지
사용법: python3 tools/e2e.py   (playwright 필요)
"""
from __future__ import annotations

import os
import random
import sys

from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "file://" + os.path.join(ROOT, "index.html")
FAILS: list[str] = []


def ok(cond, msg):
    if cond:
        print("  ✓", msg)
    else:
        print("  ✗", msg)
        FAILS.append(msg)


def main() -> None:
    random.seed(7)
    errors: list[str] = []
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        ctx = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2,
                            is_mobile=True, has_touch=True, locale="ko-KR")
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.goto(URL)
        page.wait_for_timeout(400)

        print("[1] 1인 모드 무작위 플레이")
        page.click('[data-cmd="start"]')
        page.wait_for_timeout(300)
        for i in range(90):
            act = random.choice(["ArrowLeft", "ArrowRight", "x", "z", " ", "ArrowDown"])
            page.keyboard.press(act)
            page.wait_for_timeout(random.choice([30, 60, 90]))
        page.wait_for_timeout(500)
        st = page.evaluate("""() => {
          const S = __PUYO__, C = __PUYO_CORE__;
          let bad = 0;
          if (S.board) for (const row of S.board) for (const v of row)
            if (v !== null && !(v >= -1 && v <= 4)) bad++;
          return {phase: S.phase, score: S.score, placed: S.placed, bad,
                  level: S.level, queue: S.queue.length,
                  best: S.chainBest, cell: S.cell};
        }""")
        print("   ", st)
        ok(st["bad"] == 0, "보드에 잘못된 값 없음")
        ok(st["score"] > 0, "점수가 쌓임")
        ok(st["queue"] == 3, "NEXT 대기열 3쌍 유지")
        ok(st["phase"] in ("playing", "over"), "정상 상태 유지")

        print("[2] 연쇄·방해뿌요·점수")
        page.evaluate("""() => {
          const C = __PUYO_CORE__, S = __PUYO__;
          S.phase = 'playing'; S.board = C.createBoard(); S.score = 0;
          S.chainBest = 0; S.pending = 0; S.anim = null; S.turn = null;
          for (let r = 9; r <= 12; r++) S.board[r][0] = 0;
          for (let r = 6; r <= 8; r++) S.board[r][0] = 1;
          for (let r = 3; r <= 5; r++) S.board[r][0] = 2;
          S.board[12][1] = 0; S.board[11][1] = 1; S.board[10][1] = 2;
          S.pair = C.makePair(5, 2, 0, 3, 3); S.pairY = 2;
        }""")
        page.keyboard.press(" ")
        page.wait_for_timeout(2200)
        ch = page.evaluate("() => ({chain: __PUYO__.chainBest, score: __PUYO__.score, anim: !!__PUYO__.anim, phase: __PUYO__.phase})")
        print("   ", ch)
        ok(ch["chain"] >= 3, "3연쇄 이상 기록")
        ok(ch["score"] >= 200, "연쇄 점수 반영")
        ok(ch["anim"] is False, "연쇄 애니메이션 종료")

        print("[3] 게임오버와 재시작")
        page.evaluate("""() => {
          const C = __PUYO_CORE__, S = __PUYO__;
          for (let c = 0; c < 6; c++) for (let r = 1; r < 13; r++) S.board[r][c] = (r * 2 + c) % 4;
          S.pair = C.makePair(2, 2, 0, 0, 0); S.pairY = 2;
        }""")
        page.keyboard.press(" ")
        page.wait_for_timeout(1500)
        over = page.evaluate("() => ({phase: __PUYO__.phase, best: __PUYO__.best})")
        print("   ", over)
        ok(over["phase"] == "over", "게임오버 진입")
        ok(page.locator("text=다시 하기").count() == 1, "다시 하기 버튼 표시")
        page.click('[data-cmd="start"]')
        page.wait_for_timeout(400)
        ok(page.evaluate("() => __PUYO__.phase") == "playing", "다시 하기로 재시작")
        ok(page.evaluate("() => __PUYO__.score") == 0, "점수 초기화")

        print("[4] 일시정지 / 사운드 토글")
        page.click("#btn-pause")
        page.wait_for_timeout(250)
        ok(page.evaluate("() => __PUYO__.phase") == "paused", "일시정지")
        page.click('[data-cmd="resume"]')
        page.wait_for_timeout(250)
        ok(page.evaluate("() => __PUYO__.phase") == "playing", "계속하기")
        before = page.get_attribute("#btn-bgm", "aria-pressed")
        page.click("#btn-bgm")
        page.wait_for_timeout(120)
        after = page.get_attribute("#btn-bgm", "aria-pressed")
        ok(before != after, "BGM 토글 상태 변경")
        ok(page.evaluate("() => localStorage.getItem('puyo.bgm')") == ("0" if after == "false" else "1"), "BGM 설정 저장")
        page.click("#btn-bgm")
        page.wait_for_timeout(120)
        page.click("#btn-sfx")
        page.wait_for_timeout(120)
        ok(page.get_attribute("#btn-sfx", "aria-pressed") == "false", "효과음 토글")
        page.click("#btn-sfx")

        print("[5] AI 대전")
        page.goto(URL)
        page.wait_for_timeout(300)
        page.click('[data-cmd="mode:vs"]')
        page.wait_for_timeout(150)
        page.click('[data-cmd="diff:hard"]')
        page.wait_for_timeout(100)
        page.click('[data-cmd="start"]')
        page.wait_for_timeout(6000)
        vs = page.evaluate("""() => {
          const S = __PUYO__;
          let bad = 0;
          for (const row of S.ai.board) for (const v of row) if (v !== null && !(v >= -1 && v <= 4)) bad++;
          return {mode: S.mode, aiCells: S.ai.board.flat().filter(v => v !== null).length,
                  pending: S.pending, aiPending: S.ai.pending, bad, phase: S.phase,
                  diff: S.difficulty, label: document.getElementById('aiLevelLabel').textContent};
        }""")
        print("   ", vs)
        ok(vs["mode"] == "vs", "대전 모드")
        ok(vs["aiCells"] > 2, "AI 가 뿌요를 쌓음")
        ok(vs["bad"] == 0, "AI 보드 값 정상")
        ok(vs["label"] == "어려움", "난이도 표시")
        ok(page.locator("#aiPanel").is_visible(), "AI 미니 보드 표시")

        # 방해뿌요를 강제로 받아 낙하 확인
        page.evaluate("() => { __PUYO__.pending = 5; }")
        page.evaluate("""() => { const C = __PUYO_CORE__, S = __PUYO__;
          S.pair = C.makePair(0, 2, 0, 1, 1); S.pairY = 2; }""")
        page.keyboard.press(" ")
        page.wait_for_timeout(1200)
        oj = page.evaluate("""() => {
          const S = __PUYO__;
          let o = 0;
          for (const row of S.board) for (const v of row) if (v === -1) o++;
          return {ojama: o, pending: S.pending};
        }""")
        print("   ", oj)
        ok(oj["ojama"] >= 4, "방해뿌요가 내려와 쌓임")

        print("[6] 5색 모드")
        page.goto(URL)
        page.wait_for_timeout(300)
        page.click('[data-cmd="colors:5"]')
        page.wait_for_timeout(120)
        page.click('[data-cmd="start"]')
        page.wait_for_timeout(500)
        ok(page.evaluate("() => __PUYO__.colorCount") == 5, "5색 선택 반영")
        maxc = page.evaluate("""() => {
          const S = __PUYO__; let m = 0;
          for (const row of S.board) for (const v of row) if (v > m) m = v;
          return m;
        }""")
        ok(maxc <= 4, "색 인덱스 범위 정상")

        b.close()

    print("\n페이지 오류:", len(errors))
    for e in errors[:10]:
        print("  !", e)
    if errors:
        FAILS.append("페이지 오류 발생")
    if FAILS:
        print(f"\n❌ {len(FAILS)}개 실패")
        sys.exit(1)
    print("\n✅ E2E 통과")


if __name__ == "__main__":
    main()
