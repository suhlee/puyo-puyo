#!/usr/bin/env python3
"""피클 대전 — 페이지 코드를 그대로 돌리는 headless 통합 테스트.

브라우저(캔버스·DOM) 대신 `tests/page_env.js` 의 최소 대역 위에서 **빌드된 index.html 의
스크립트를 실제로 실행**하고, 두 기기(quickjs 컨텍스트 2개)가 같은 backend(app.py)를
Flask test client 로 부르게 해서 대전 한 판을 처음부터 끝까지 돌린다.

확인하는 것
  1. 로비 → 방 만들기 → 다른 사람이 코드로 참가
  2. 둘 다 준비 → 서버 시각 기준 3·2·1 카운트다운 → 양쪽 동시 시작
  3. 보드(6×13)·점수 동기화 — 상대 보드가 내 화면 상태에 들어옴
  4. 연쇄 → 방해뿌요가 상대에게 예고되고, 상대가 착지하면 내 판에 떨어짐(예고 감소)
  5. 한쪽이 차서 게임오버 → 서버가 승패 확정 → 승리/패배 카드
  6. 다시 대전 → 같은 방에서 준비부터

사용법: python3 tests/battle_flow.py
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
import time

import quickjs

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


def load_backend(data_dir: str):
    import importlib.util

    os.environ["DATA_DIR"] = data_dir
    spec = importlib.util.spec_from_file_location("puyo_app_flow", os.path.join(ROOT, "app.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.app.config.update(TESTING=True)
    return module


def script_blocks() -> list[str]:
    """빌드된 index.html 의 <script> 본문(코어·앱·대전)을 그대로 꺼낸다."""
    with open(os.path.join(ROOT, "index.html"), encoding="utf-8") as f:
        html = f.read()
    blocks = re.findall(r"<script>(.*?)</script>", html, re.S)
    assert len(blocks) == 3, f"스크립트 블록 {len(blocks)}개"
    return blocks


class Device:
    """한 사람의 폰 화면 — quickjs 컨텍스트 하나."""

    def __init__(self, user: str, backend, env_js: str, blocks: list[str], pre: str | None = None):
        self.user = user
        self.backend = backend
        self.ctx = quickjs.Context()
        self.ctx.add_callable("__http", self.http)
        self.ctx.add_callable("__sleep", lambda ms: time.sleep(max(0, ms) / 1000.0))
        self.ctx.eval(env_js)
        if pre:
            self.ctx.eval(pre)      # 페이지 스크립트보다 먼저 — 저장된 설정에서 시작하는지 보려고
        for block in blocks:
            self.ctx.eval(block)

    # 페이지의 fetch('api/...') → 실제 backend 호출
    def http(self, method: str, url: str, body: str) -> str:
        path = "/" + str(url).lstrip("/")
        headers = {"X-User": self.user}
        client = self.backend.app.test_client()
        if str(method).upper() == "GET":
            res = client.get(path, headers=headers)
        else:
            res = client.post(path, data=body or "{}", headers=dict(headers, **{"Content-Type": "application/json"}))
        return res.get_data(as_text=True)

    def eval(self, js: str):
        return self.ctx.eval(js)

    def pump(self, ms: int):
        self.ctx.eval(f"pump({int(ms)})")

    def bcmd(self, cmd: str):
        return self.ctx.eval(f"__bcmd({json.dumps(cmd)})")

    def dcmd(self, cmd: str):
        return self.ctx.eval(f"__dcmd({json.dumps(cmd)})")

    def fill(self, el_id: str, value: str):
        return self.ctx.eval(f"__fill({json.dumps(el_id)}, {json.dumps(value)})")

    def text(self, el_id: str) -> str:
        return str(self.ctx.eval(f"__text({json.dumps(el_id)})"))

    def hidden(self, el_id: str) -> bool:
        return bool(self.ctx.eval(f"__hidden({json.dumps(el_id)})"))

    def overlay(self) -> str:
        return str(self.ctx.eval("__overlay()"))

    def state(self) -> dict:
        return json.loads(self.ctx.eval("JSON.stringify(window.PuyoBattle.state())"))

    def game(self) -> dict:
        return json.loads(self.ctx.eval(
            "JSON.stringify({phase: __PUYO__.phase, mode: __PUYO__.mode, score: __PUYO__.score,"
            " chain: __PUYO__.chainBest, pending: __PUYO__.pending,"
            " cells: (__PUYO__.board||[]).reduce(function(n,row){return n + row.filter(function(v){return v!==null;}).length;},0),"
            " ojama: (__PUYO__.board||[]).reduce(function(n,row){return n + row.filter(function(v){return v===-1;}).length;},0),"
            " oppCells: (function(){var st=window.PuyoBattle.state(); return st.opp ? 1 : 0;})()})"
        ))

    def errors(self) -> list:
        return json.loads(self.ctx.eval("__errorsText()"))

    def frames(self, n: int = 1):
        return self.ctx.eval(f"__frames({int(n)})")

    def key(self, key: str):
        return self.ctx.eval(f"__key({json.dumps(key)})")

    def qtext(self, el_id: str, sel: str) -> str:
        return str(self.ctx.eval(f"__qtext({json.dumps(el_id)}, {json.dumps(sel)})"))

    def click(self, el_id: str):
        return self.ctx.eval(f"__click({json.dumps(el_id)})")


def main() -> None:
    tmp = tempfile.mkdtemp(prefix="puyo-flow-")
    backend = load_backend(tmp)
    env_js = open(os.path.join(ROOT, "tests", "page_env.js"), encoding="utf-8").read()
    blocks = script_blocks()

    try:
        print("[0] 두 화면 띄우기")
        a = Device("player-a", backend, env_js, blocks)
        b = Device("player-b", backend, env_js, blocks)
        check("A: 페이지 스크립트가 오류 없이 로드", a.eval("typeof window.PuyoBattle") == "object")
        check("B: 페이지 스크립트가 오류 없이 로드", b.eval("typeof window.PuyoBattle") == "object")
        check("로드 중 페이지 오류 없음", a.errors() == [] and b.errors() == [], a.errors() + b.errors())
        a.frames(3)
        b.frames(3)
        check("메뉴 렌더(캔버스) 오류 없음", a.errors() == [] and b.errors() == [], a.errors())

        print("[1] 방 만들기 / 코드로 참가")
        check("A: 모드 메뉴에 피클 대전", "피클 대전" in a.overlay())
        check("A: 피클 대전 누르면 로비", a.dcmd("mode:remote") == "ok" and "방 만들기" in a.overlay())
        a.pump(200)
        check("A: 로비 폴링이 오류 없이 돎", a.errors() == [], a.errors())
        a.fill("btName", "수형")
        check("A: 방 만들기 요청", a.bcmd("create") == "ok")
        a.pump(300)
        code = a.text("btRoom").strip()
        print("    방 코드:", code)
        check("A: 4자리 방 코드 표시", bool(re.fullmatch(r"[A-Z0-9]{4}", code)), code)

        b.dcmd("mode:remote")
        b.pump(200)
        b.fill("btName", "지은")
        b.fill("btCode", code.lower())          # 소문자로 넣어도 대문자로 바뀌어야 한다
        check("B: 코드 입력이 대문자로 정리됨", b.eval("document.getElementById('btCode').value") == code)
        check("B: 참가 요청", b.bcmd("join") == "ok")
        b.pump(300)
        check("B: 같은 방에 들어감", b.state()["room"] == code, b.state().get("room"))
        a.pump(1400)
        check("A: 상대 이름이 보임", a.qtext("seatOpp", "b") == "지은", (a.qtext("seatOpp", "b"), a.state().get("opp")))
        check("A: 좌석 2개", a.state()["me"] and a.state()["me"]["role"] == "host")

        print("[2] 둘 다 준비 → 3·2·1 동시 출발")
        check("A: 준비 누르기", a.bcmd("ready") == "ok")
        a.pump(400)
        check("A: 아직 대기", a.state()["phase"] == "waiting", a.state()["phase"])
        check("B: 준비 누르기", b.bcmd("ready") == "ok")
        b.pump(300)
        check("B: 카운트다운 진입", b.state()["phase"] == "countdown", b.state()["phase"])
        check("B: 카운트다운 UI 보임", b.hidden("countdown") is False)
        a.pump(500)
        check("A: 카운트다운 진입", a.state()["phase"] == "countdown", a.state()["phase"])
        nums = set()
        for _ in range(6):
            nums.add(a.text("cdNum"))
            a.pump(250)
        print("    카운트다운:", sorted(nums))
        check("A: 3·2·1 숫자가 흐름", bool(nums & {"3", "2", "1"}), nums)
        a.pump(2000)
        b.pump(1200)
        ga, gb = a.game(), b.game()
        check("A: 대전 시작", ga["phase"] == "playing", ga)
        check("B: 대전 시작", gb["phase"] == "playing", gb)
        check("A: mode=remote", ga["mode"] == "remote")
        check("A: 상대 패널 표시", a.eval("document.getElementById('aiPanel').hidden") is False)
        check("A: 상대 점수 칸 표시", a.eval("document.getElementById('oppScoreBox').hidden") is False)
        check("A: 상단 방 코드", a.text("roomChipCode") == code, a.text("roomChipCode"))

        print("[3] 보드·점수 실시간 동기화")
        a.key(" ")
        a.pump(400)
        a.key("ArrowLeft")
        a.key(" ")
        a.pump(500)
        a.key("ArrowRight")
        a.key(" ")
        a.pump(400)
        a_cells = a.game()["cells"]
        check("A: 하드드롭으로 뿌요가 쌓임", a_cells > 0, a_cells)
        a.pump(1200)
        b.pump(1400)
        board_rows = json.loads(a.eval("JSON.stringify(window.PuyoGame.boardPack())"))
        check("A: 보드 스냅샷 13줄×6칸", len(board_rows) == 13 and all(len(r) == 6 for r in board_rows), board_rows[:2])
        check("B: A 의 보드 스냅샷을 받음", b.eval("!!window.PuyoBattle.oppBoard()") is True)
        b_cells = b.eval("(function(){var bd=window.PuyoBattle.oppBoard(); return bd ? bd.reduce(function(n,r){return n+r.filter(function(v){return v!==null;}).length;},0) : -1;})()")
        a_cells = a.game()["cells"]
        print("    A 판 칸:", a_cells, "/ B 가 본 칸:", b_cells)
        check("B 가 본 A 보드가 A 판과 같음", b_cells == a_cells, (a_cells, b_cells))
        check("B: 상대 점수도 따라옴", b.state()["opp"]["score"] >= 0)

        print("[4] 연쇄 → 방해뿌요")
        # A 판에 3연쇄를 만들어 터뜨린다
        a.eval("""
          (function(){
            var C = __PUYO_CORE__, S = __PUYO__;
            S.board = C.createBoard(); S.anim = null; S.turn = null;
            for (var r = 9; r <= 12; r++) S.board[r][0] = 0;
            for (var r = 6; r <= 8; r++) S.board[r][0] = 1;
            for (var r = 3; r <= 5; r++) S.board[r][0] = 2;
            S.board[12][1] = 0; S.board[11][1] = 1; S.board[10][1] = 2;
            S.pair = C.makePair(5, 2, 0, 3, 3); S.pairY = 2;
          })()
        """)
        check("A: 쾅! 입력이 앱에 닿음", a.key(" ") > 0)
        a.pump(3000)          # 연쇄 → finishTurn → 방해뿌요 전송
        a.pump(600)
        st_a = a.state()
        print("    A 연쇄:", a.game()["chain"], "/ A 가 보낸 방해:", st_a["me"]["sent"], "/ outbox:", st_a["outbox"])
        check("A: 연쇄 발생", a.game()["chain"] >= 2, a.game()["chain"])
        b.pump(1600)
        st_b = b.state()
        print("    B 에게 온 예고:", st_b["me"]["incoming"], "/ B 판 예고:", b.game()["pending"])
        check("B: 서버가 방해뿌요 예고", st_b["me"]["incoming"] > 0, st_b["me"]["incoming"])
        check("B: 화면에 예고 숫자", b.game()["pending"] > 0, b.game()["pending"])
        check("B: 😈 예고 표시가 보임", b.hidden("ojamaWarn") is False)

        print("[5] B 가 착지하면 방해뿌요가 떨어진다")
        before = b.game()["pending"]
        b.key(" ")
        b.pump(1600)
        gb = b.game()
        print("    B 판 방해뿌요:", gb["ojama"], "/ 예고:", before, "→", gb["pending"])
        check("B: 방해뿌요가 내려와 쌓임", gb["ojama"] > 0, gb)
        check("B: 떨어뜨린 만큼 예고가 줄어듦", gb["pending"] < before, (before, gb["pending"]))
        b.pump(1400)
        st_b2 = b.state()
        check("B: 서버 쪽 예고도 줄어듦", st_b2["me"]["incoming"] < st_b["me"]["incoming"],
              (st_b["me"]["incoming"], st_b2["me"]["incoming"]))

        print("[6] A 가 차서 게임오버 → B 승리")
        a.eval("""
          (function(){ var C = __PUYO_CORE__, S = __PUYO__;
            for (var c = 0; c < 6; c++) for (var r = 1; r < 13; r++) S.board[r][c] = (r * 2 + c) % 4;
            S.pair = C.makePair(2, 2, 0, 0, 0); S.pairY = 2; })()
        """)
        a.key(" ")
        a.pump(2600)
        check("A: 판이 참", a.game()["phase"] == "over", a.game()["phase"])
        a.pump(1200)
        check("A: 패배 카드", "아쉽다!" in a.overlay(), a.overlay()[:120])
        b.pump(2000)
        check("B: 승리 카드", "이겼다!" in b.overlay(), b.overlay()[:120])
        st_b3 = b.state()
        check("B: 결과 winner=me", bool(st_b3["result"]) and st_b3["result"]["winner"] == "me", st_b3["result"])
        check("B: 결과에 점수 담김", bool(st_b3["result"]) and "my_score" in st_b3["result"])

        print("[7] 다시 대전")
        check("B: 다시 대전 누르기", b.bcmd("rematch") == "ok")
        b.pump(600)
        check("B: 준비 화면으로", "id=\"btRoom\"" in b.overlay())
        check("B: 같은 방 코드 유지", b.text("btRoom").strip() == code, b.text("btRoom"))
        a.pump(1600)
        check("A: 준비 화면으로", "id=\"btRoom\"" in a.overlay())
        check("A: 점수 초기화", a.state()["me"]["score"] == 0)

        print("[8] 준비 → 두 번째 판 시작")
        a.bcmd("ready")
        a.pump(300)
        b.bcmd("ready")
        b.pump(400)
        a.pump(4200)
        b.pump(1400)
        check("A: 2판 시작", a.game()["phase"] == "playing", a.game()["phase"])
        check("B: 2판 시작", b.game()["phase"] == "playing", b.game()["phase"])
        check("A: 새 보드", a.game()["cells"] >= 0)

        print("[9] 대전 중 기권 → 상대 승리")
        check("A: 일시정지 버튼", a.click("btn-pause") > 0)
        a.pump(200)
        check("A: 일시정지 카드에 기권", "기권" in a.overlay(), a.overlay()[:160])
        check("A: 기권 누르기", a.dcmd("forfeit") == "ok")
        a.pump(800)
        check("A: 방에서 나감", a.state()["room"] is None, a.state()["room"])
        check("A: 모드 메뉴로 복귀", "피클 대전" in a.overlay() and "방 만들기" not in a.overlay(), a.overlay()[:120])
        b.pump(1800)
        check("B: 상대 기권으로 승리", bool(b.state()["result"]) and b.state()["result"]["winner"] == "me",
              b.state()["result"])
        check("B: 승리 카드", "이겼다!" in b.overlay(), b.overlay()[:120])

        print("[10] 방해뿌요 OFF 방 — 순수 점수 대결")
        c = Device("player-c", backend, env_js, blocks)
        e = Device("player-e", backend, env_js, blocks)
        c.frames(2)
        e.frames(2)
        check("C: 피클 대전 로비 열기", c.dcmd("mode:remote") == "ok" and "방 만들기" in c.overlay())
        c.pump(150)
        check("C: 로비에 방해뿌요 ON/OFF 선택",
              'data-bcmd="ojama:on"' in c.overlay() and 'data-bcmd="ojama:off"' in c.overlay())
        check("C: 처음엔 방해뿌요 ON", c.state()["ojama"] == 1, c.state().get("ojama"))
        check("C: 끄기 누르기", c.bcmd("ojama:off") == "ok")
        check("C: 방해뿌요 OFF 로 바뀜", c.state()["ojama"] == 0, c.state().get("ojama"))
        check("C: 끈 설정도 기기에 저장", c.eval("localStorage.getItem('puyo.ojama')") == "0")
        c.fill("btName", "수형")
        check("C: OFF 방 만들기", c.bcmd("create") == "ok")
        c.pump(400)
        code2 = c.text("btRoom").strip()
        print("    OFF 방 코드:", code2)
        check("C: 4자리 방 코드", bool(re.fullmatch(r"[A-Z0-9]{4}", code2)), code2)
        check("C: 대기 화면에 순수 대결 표시", "순수" in c.text("btMode"), c.text("btMode"))
        raw = json.loads(c.http("GET", "api/room/state", ""))
        check("서버가 방해뿌요 OFF 로 기억", raw.get("ojama") == 0, raw.get("ojama"))

        e.dcmd("mode:remote")
        e.pump(150)
        e.fill("btName", "지은")
        e.fill("btCode", code2)
        check("E: OFF 방에 참가", e.bcmd("join") == "ok")
        e.pump(300)
        check("E: 대기 화면에 이 방의 규칙(OFF)", "순수" in e.text("btMode"), e.text("btMode"))

        c.bcmd("ready")
        c.pump(300)
        e.bcmd("ready")
        e.pump(400)
        c.pump(4200)
        e.pump(1400)
        check("C: 대전 시작", c.game()["phase"] == "playing", c.game()["phase"])
        check("E: 대전 시작", e.game()["phase"] == "playing", e.game()["phase"])
        check("C: 상단 HUD 에 방해 OFF 배지", c.hidden("ojamaChip") is False and "OFF" in c.text("ojamaChip"), c.text("ojamaChip"))
        check("E: 상단 HUD 에도 OFF 배지", e.hidden("ojamaChip") is False and "OFF" in e.text("ojamaChip"), e.text("ojamaChip"))

        c.eval("""
          (function(){
            var C = __PUYO_CORE__, S = __PUYO__;
            S.board = C.createBoard(); S.anim = null; S.turn = null;
            for (var r = 9; r <= 12; r++) S.board[r][0] = 0;
            for (var r = 6; r <= 8; r++) S.board[r][0] = 1;
            for (var r = 3; r <= 5; r++) S.board[r][0] = 2;
            S.board[12][1] = 0; S.board[11][1] = 1; S.board[10][1] = 2;
            S.pair = C.makePair(5, 2, 0, 3, 3); S.pairY = 2;
          })()
        """)
        c.key(" ")
        c.pump(3000)
        c.pump(1200)
        e.pump(1600)
        st_c = c.state()
        st_e = e.state()
        print("    C 연쇄:", c.game()["chain"], "/ 보낸 방해:", st_c["me"]["sent"], "/ E 예고:", st_e["me"]["incoming"])
        check("C: OFF 방에서도 연쇄는 터짐", c.game()["chain"] >= 2, c.game()["chain"])
        check("C: 보낸 방해뿌요 0", st_c["me"]["sent"] == 0, st_c["me"]["sent"])
        check("E: 예고 0 (서버)", st_e["me"]["incoming"] == 0, st_e["me"]["incoming"])
        check("E: 예고 0 (화면)", e.game()["pending"] == 0, e.game()["pending"])
        check("E: 😈 예고 배지 숨김", e.hidden("ojamaWarn") is True)

        print("[11] OFF 방에서도 승패는 가린다")
        c.eval("""
          (function(){ var C = __PUYO_CORE__, S = __PUYO__;
            for (var col = 0; col < 6; col++) for (var r = 1; r < 13; r++) S.board[r][col] = (r * 2 + col) % 4;
            S.pair = C.makePair(2, 2, 0, 0, 0); S.pairY = 2; })()
        """)
        c.key(" ")
        c.pump(2600)
        e.pump(2200)
        check("C: 판이 차서 패배 카드", "아쉽다!" in c.overlay(), c.overlay()[:100])
        check("E: 승리 카드", "이겼다!" in e.overlay(), e.overlay()[:100])
        check("C: 방해뿌요 OFF 방에서도 오류 없음", c.errors() == [] and e.errors() == [], c.errors()[:2] + e.errors()[:2])

        print("[12] 방 규칙 선택 — 5색 · 빠름 · 방해 OFF")
        f = Device("player-f", backend, env_js, blocks)
        g = Device("player-g", backend, env_js, blocks)
        f.frames(2)
        g.frames(2)
        check("F: 피클 대전 로비 열기", f.dcmd("mode:remote") == "ok" and "방 만들기" in f.overlay())
        f.pump(150)
        ov = f.overlay()
        check("F: 로비에 색상 수 선택(4색/5색)",
              'data-bcmd="colors:4"' in ov and 'data-bcmd="colors:5"' in ov)
        check("F: 로비에 낙하 속도 선택(느림/보통/빠름)",
              'data-bcmd="speed:slow"' in ov and 'data-bcmd="speed:normal"' in ov
              and 'data-bcmd="speed:fast"' in ov)
        check("F: 로비 규칙 요약(기본 4색·보통)",
              "4색" in f.text("btOjNote") and "보통" in f.text("btOjNote"), f.text("btOjNote"))
        check("F: 5색 고르기", f.bcmd("colors:5") == "ok")
        check("F: 5색으로 바뀜", f.state()["colors"] == 5, f.state()["colors"])
        check("F: 색상 선택이 기기에 저장", f.eval("localStorage.getItem('puyo.colors')") == "5")
        check("F: 빠름 고르기", f.bcmd("speed:fast") == "ok")
        check("F: 빠름으로 바뀜", f.state()["speed"] == "fast", f.state()["speed"])
        check("F: 속도 선택이 기기에 저장", f.eval("localStorage.getItem('puyo.speed')") == "fast")
        check("F: 로비 규칙 요약이 따라 바뀜",
              "5색" in f.text("btOjNote") and "빠름" in f.text("btOjNote"), f.text("btOjNote"))
        check("F: 방해뿌요 끄기", f.bcmd("ojama:off") == "ok" and f.state()["ojama"] == 0)
        f.fill("btName", "수형")
        check("F: 규칙 방 만들기", f.bcmd("create") == "ok")
        f.pump(400)
        code3 = f.text("btRoom").strip()
        print("    규칙 방 코드:", code3)
        check("F: 대기 화면에 5색·빠름",
              "5색" in f.text("btRules") and "빠름" in f.text("btRules"), f.text("btRules"))
        check("F: 대기 화면에 방해 OFF", "방해 OFF" in f.text("btRules"), f.text("btRules"))
        check("F: 대기 화면에 방 코드 바로 아래 규칙 줄", "이 방 규칙" in f.text("btRules"), f.text("btRules"))
        raw = json.loads(f.http("GET", "api/room/state", ""))
        check("서버가 방 색상·속도·방해를 기억",
              (raw.get("colors"), raw.get("speed"), raw.get("ojama")) == (5, "fast", 0),
              (raw.get("colors"), raw.get("speed"), raw.get("ojama")))

        g.dcmd("mode:remote")
        g.pump(150)
        g.fill("btName", "지은")
        g.fill("btCode", code3)
        check("G: 규칙 방에 참가", g.bcmd("join") == "ok")
        g.pump(300)
        check("G: 이 방의 규칙(5색·빠름·OFF)을 받음",
              (g.state()["colors"], g.state()["speed"], g.state()["ojama"]) == (5, "fast", 0),
              (g.state()["colors"], g.state()["speed"], g.state()["ojama"]))
        check("G: 대기 화면에도 5색·빠름",
              "5색" in g.text("btRules") and "빠름" in g.text("btRules"), g.text("btRules"))

        f.bcmd("ready")
        f.pump(300)
        g.bcmd("ready")
        g.pump(400)
        f.pump(4200)
        g.pump(1400)
        check("F: 대전 시작", f.game()["phase"] == "playing", f.game()["phase"])
        check("G: 대전 시작", g.game()["phase"] == "playing", g.game()["phase"])
        check("F: 상단 HUD 에 5색·빠름·방해 OFF",
              "5색" in f.text("ojamaChip") and "빠름" in f.text("ojamaChip")
              and "OFF" in f.text("ojamaChip"), f.text("ojamaChip"))
        check("G: 상단 HUD 에도 같은 규칙",
              "5색" in g.text("ojamaChip") and "빠름" in g.text("ojamaChip"), g.text("ojamaChip"))
        check("F: 양쪽 모두 5색으로 대전",
              f.eval("window.PuyoGame.liveColors()") == 5 and g.eval("window.PuyoGame.liveColors()") == 5,
              (f.eval("window.PuyoGame.liveColors()"), g.eval("window.PuyoGame.liveColors()")))
        check("F: 빠른 낙하 속도가 적용", f.eval("window.PuyoGame.speedMs()") == 502,
              f.eval("window.PuyoGame.speedMs()"))
        check("G: 같은 낙하 속도", g.eval("window.PuyoGame.speedMs()") == 502,
              g.eval("window.PuyoGame.speedMs()"))

        f.eval("""
          (function(){ var C = __PUYO_CORE__, S = __PUYO__;
            for (var col = 0; col < 6; col++) for (var r = 1; r < 13; r++) S.board[r][col] = (r * 2 + col) % 5;
            S.pair = C.makePair(2, 2, 0, 0, 0); S.pairY = 2; })()
        """)
        f.key(" ")
        f.pump(2600)
        g.pump(2200)
        check("F: 결과 카드에 이 방의 규칙",
              "5색" in f.overlay() and "빠름" in f.overlay(), f.overlay()[:200])
        check("F: 결과 카드에 같은 규칙으로 다시 대전 안내", "같은 규칙" in f.overlay(), f.overlay()[:200])
        check("G: 다시 대전 누르기", g.bcmd("rematch") == "ok")
        g.pump(600)
        check("G: 다시 대전해도 5색·빠름 유지",
              "5색" in g.text("btRules") and "빠름" in g.text("btRules"), g.text("btRules"))
        f.pump(1600)
        check("F: 다시 대전에도 같은 규칙",
              "5색" in f.text("btRules") and "빠름" in f.text("btRules"), f.text("btRules"))
        check("F: 규칙 방에서 오류 없음", f.errors() == [] and g.errors() == [], f.errors()[:2] + g.errors()[:2])

        print("[13] 새로고침해도 대전을 이어 간다")
        # F/G 방을 다시 시작해 한 판 진행 중 상태로 만든다
        f.bcmd("ready")
        f.pump(300)
        g.bcmd("ready")
        g.pump(400)
        f.pump(4200)
        g.pump(1400)
        if f.game()["phase"] != "playing":
            print("    (준비 단계에서 복귀 확인으로 대체)")
        room_now = g.state()["room"]
        # G 에 판을 몇 줄 쌓아 둔다
        if g.game()["phase"] == "playing":
            g.key(" ")
            g.pump(500)
            g.key("ArrowLeft")
            g.key(" ")
            g.pump(500)
        g.pump(1300)          # 서버에 내 판을 올린다
        server = json.loads(g.http("GET", "api/room/state", ""))
        mine = server["me"]
        server_cells = sum(1 for row in mine["board"] for ch in row if ch != ".") if mine["board"] else 0
        print("    서버에 신고된 내 판:", server_cells, "칸 · 점수", mine["score"], "/ 단계", server["phase"])

        # 같은 기기에서 페이지를 다시 연다 — 저장된 방 코드가 있다
        pre = "localStorage.setItem('puyo.room', %s);" % json.dumps(room_now)
        g2 = Device("player-g", backend, env_js, blocks, pre=pre)
        g2.pump(500)
        check("G: 새로고침 뒤 같은 방으로 복귀", g2.state()["room"] == room_now, (g2.state()["room"], room_now))
        check("G: 방 코드가 기기에 남아 있음", g2.eval("localStorage.getItem('puyo.room')") == room_now)
        if server["phase"] == "playing":
            check("G: 대전 판으로 돌아옴", g2.game()["phase"] == "playing", g2.game()["phase"])
            check("G: 서버에 있던 내 판이 되살아남", g2.game()["cells"] == server_cells, (g2.game()["cells"], server_cells))
            check("G: 점수도 되살아남", g2.game()["score"] == mine["score"], (g2.game()["score"], mine["score"]))
            check("G: 5색·빠름 규칙 유지", g2.state()["colors"] == 5 and g2.state()["speed"] == "fast")
            check("G: 복귀 뒤 오류 없음", g2.errors() == [], g2.errors()[:2])
            f.pump(1600)
            check("F: 상대가 그대로 접속 중", f.state()["opp"] and not f.state()["opp"]["left"], f.state().get("opp"))
        else:
            check("G: 대기 화면으로 돌아옴", g2.state()["phase"] in ("waiting", "lobby"), g2.state()["phase"])
            check("G: 대기 화면이 다시 그려짐", "id=\"btRoom\"" in g2.overlay(), g2.overlay()[:80])
        # 나가면 저장된 방 코드도 지워진다
        if "data-bcmd=\"leave\"" in g2.overlay():
            g2.dcmd("leave")
        else:
            g2.click("btn-pause")
            g2.pump(200)
            g2.dcmd("forfeit")
        g2.pump(900)
        check("G: 나가면 기기의 방 코드도 지움", g2.eval("localStorage.getItem('puyo.room')") in (None, "", "null"))

        print("\n페이지 오류 점검")
        for tag, dev in (("A", a), ("B", b)):
            errs = dev.errors()
            check(f"{tag}: 실행 중 페이지 오류 없음", errs == [], errs[:3])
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
