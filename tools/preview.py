#!/usr/bin/env python3
"""로컬에서 화면을 띄워 확인하는 개발용 스크립트 (배포물 아님).

사용법: python3 tools/preview.py
  브라우저 콘솔 오류를 모아 출력하고, 화면들을 browser/preview-*.png 로 저장한다.
"""
from __future__ import annotations

import os
import sys

from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "file://" + os.path.join(ROOT, "index.html")
SHOT = os.path.join(os.path.dirname(os.path.dirname(ROOT)), "browser")

FILL_BOARD = """() => {
  const C = __PUYO_CORE__, S = __PUYO__;
  S.board = C.createBoard();
  for (let r = 9; r <= 12; r++) S.board[r][0] = 0;
  for (let r = 6; r <= 8; r++) S.board[r][0] = 1;
  for (let r = 3; r <= 5; r++) S.board[r][0] = 2;
  S.board[12][1] = 0; S.board[11][1] = 1; S.board[10][1] = 2;
  S.anim = null;
  S.pair = C.makePair(5, 2, 0, 3, 3);
  S.pairY = 2;
}"""


def main() -> None:
    os.makedirs(SHOT, exist_ok=True)
    errors: list[str] = []
    logs: list[str] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        ctx = browser.new_context(
            viewport={"width": 390, "height": 844},
            device_scale_factor=2, is_mobile=True, has_touch=True, locale="ko-KR",
        )
        page = ctx.new_page()
        page.on("console", lambda m: (logs.append(f"{m.type}: {m.text}"),
                                      errors.append(m.text) if m.type == "error" else None))
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.goto(URL)
        page.wait_for_timeout(700)
        page.screenshot(path=os.path.join(SHOT, "preview-1-menu.png"))

        # 1인 모드 플레이
        page.click("text=시작!")
        page.wait_for_timeout(600)
        page.screenshot(path=os.path.join(SHOT, "preview-2-play.png"))
        for _ in range(4):
            page.keyboard.press("ArrowLeft")
            page.keyboard.press("x")
            page.wait_for_timeout(100)
            page.keyboard.press(" ")
            page.wait_for_timeout(300)
        print("solo:", page.evaluate("() => ({phase:__PUYO__.phase, score:__PUYO__.score, level:__PUYO__.level})"))

        # 연쇄 연출
        page.evaluate(FILL_BOARD)
        page.keyboard.press(" ")
        page.wait_for_timeout(360)
        page.screenshot(path=os.path.join(SHOT, "preview-3-chain.png"))
        print("chain:", page.evaluate("() => ({chain:__PUYO__.chainBest, score:__PUYO__.score, anim: !!__PUYO__.anim})"))
        page.wait_for_timeout(1800)

        # 게임오버 화면
        page.evaluate("""() => {
          const C = __PUYO_CORE__, S = __PUYO__;
          for (let c = 0; c < 6; c++) for (let r = 1; r < 13; r++) S.board[r][c] = (r + c) % 4;
          S.pair = C.makePair(2, 2, 0, 0, 0);
          S.pairY = 2;
        }""")
        page.keyboard.press(" ")
        page.wait_for_timeout(1400)
        page.screenshot(path=os.path.join(SHOT, "preview-4-over.png"))
        print("over:", page.evaluate("() => __PUYO__.phase"))

        # AI 대전
        page.goto(URL)
        page.wait_for_timeout(500)
        page.click("text=AI 대전")
        page.wait_for_timeout(200)
        page.screenshot(path=os.path.join(SHOT, "preview-5-vs-menu.png"))
        page.click("text=시작!")
        page.wait_for_timeout(3200)
        page.screenshot(path=os.path.join(SHOT, "preview-6-vs.png"))
        print("vs:", page.evaluate("() => ({mode:__PUYO__.mode, aiCells:__PUYO__.ai.board.flat().filter(v=>v!==null).length, pending:__PUYO__.pending})"))
        # VS 에서 방해뿌요를 받은 상황
        page.evaluate("() => { __PUYO__.pending = 6; }")
        page.evaluate("() => { const C=__PUYO_CORE__,S=__PUYO__; S.pair=C.makePair(0,2,0,1,1); S.pairY=2; }")
        page.keyboard.press(" ")
        page.wait_for_timeout(900)
        page.screenshot(path=os.path.join(SHOT, "preview-7-ojama.png"))

        # 넓은 화면
        wide = ctx.new_page()
        wide.set_viewport_size({"width": 1024, "height": 768})
        wide.goto(URL)
        wide.wait_for_timeout(600)
        wide.screenshot(path=os.path.join(SHOT, "preview-8-wide.png"))

        browser.close()

    print("\n콘솔:", logs[:10])
    print("오류:", len(errors))
    for e in errors[:10]:
        print("  !", e)
    if errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
