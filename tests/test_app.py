#!/usr/bin/env python3
"""뿌요뿌요 피클 대전 — backend(app.py) API 테스트.

Flask test client 로 실제 라우트를 부른다(서버를 따로 띄우지 않는다). 임시 폴더를
DATA_DIR 로 주고 app 모듈을 새로 읽어, 테스트끼리 상태가 섞이지 않는다.

검사 항목: 방 만들기·참가·빠른 대전, 준비 → 동시 출발, 보드/점수 동기화, 방해뿌요
주고받기(중복 전송 안전·상쇄), 게임오버 승패, 기권, 다시 대전, 잘못된 입력.

사용법:  python3 tests/test_app.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_app(data_dir: str):
    """DATA_DIR 를 바꿔 app.py 를 새로 읽는다 (모듈 수준 DATA_DIR 를 다시 계산시키려고)."""
    os.environ["DATA_DIR"] = data_dir
    spec = importlib.util.spec_from_file_location("puyo_app_under_test", os.path.join(ROOT, "app.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def empty_board():
    return ["." * 6 for _ in range(13)]


def board_with(rows):
    """[(row, col, ch)] → 13줄 보드."""
    grid = [["." for _ in range(6)] for _ in range(13)]
    for r, c, ch in rows:
        grid[r][c] = ch
    return ["".join(row) for row in grid]


class BattleApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="puyo-api-")
        self.mod = load_app(self.tmp)
        self.mod.app.config.update(TESTING=True)
        self.client = self.mod.app.test_client()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ---------------------------------------------------------------- tools
    def get(self, user, path):
        res = self.client.get(path, headers={"X-User": user})
        return res.get_json(), res.status_code

    def post(self, user, path, body=None):
        res = self.client.post(path, json=body or {}, headers={"X-User": user})
        return res.get_json(), res.status_code

    def pair(self, host="u-host", guest="u-guest", colors=4, ojama=1):
        """방을 만들고 두 사람이 들어간 상태."""
        data, status = self.post(host, "/api/room/create", {"name": "수형", "colors": colors, "ojama": ojama})
        self.assertEqual(status, 200, data)
        code = data["room"]
        data, status = self.post(guest, "/api/room/join", {"code": code, "name": "지은"})
        self.assertEqual(status, 200, data)
        return code

    def start(self, host="u-host", guest="u-guest", ojama=1):
        """둘 다 준비 → 카운트다운 → 첫 sync 로 대전 중."""
        self.pair(host, guest, ojama=ojama)
        self.post(host, "/api/room/ready", {"ready": 1})
        data, _ = self.post(guest, "/api/room/ready", {"ready": 1})
        self.assertEqual(data["phase"], "countdown", data)
        self.post(host, "/api/room/sync", {"board": empty_board(), "score": 0})
        data, _ = self.get(host, "/api/room/state")
        self.assertEqual(data["phase"], "playing", data)
        return data["room"]

    # ---------------------------------------------------------------- tests
    def test_load_is_stable_and_has_no_room(self):
        first, status = self.get("u1", "/api/load")
        self.assertEqual(status, 200)
        self.assertTrue(first["ok"])
        self.assertTrue(first["supports_battle"])
        self.assertNotIn("room", first)
        second, _ = self.get("u2", "/api/load")
        self.assertEqual(first, second, "load 는 실행마다 같은 답이어야 한다")

    def test_create_makes_code_and_waits(self):
        data, status = self.post("u-host", "/api/room/create", {"name": "수형", "colors": 5})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["phase"], "waiting")
        self.assertEqual(len(data["room"]), 4)
        self.assertEqual(data["seats"], 1)
        self.assertEqual(data["colors"], 5)
        self.assertEqual(data["me"]["role"], "host")
        self.assertEqual(data["me"]["name"], "수형")
        self.assertIsNone(data["opp"])
        self.assertIsNone(data["start_in_ms"])

    def test_join_by_code_fills_the_room(self):
        code = self.pair()
        data, _ = self.get("u-guest", "/api/room/state")
        self.assertEqual(data["room"], code)
        self.assertEqual(data["seats"], 2)
        self.assertEqual(data["me"]["role"], "guest")
        self.assertEqual(data["opp"]["role"], "host")

    def test_join_wrong_code(self):
        data, status = self.post("u-x", "/api/room/join", {"code": "ZZZZ"})
        self.assertEqual(status, 404)
        self.assertEqual(data["code"], "no_room")

    def test_third_person_is_refused(self):
        code = self.pair()
        data, status = self.post("u-third", "/api/room/join", {"code": code})
        self.assertEqual(status, 409)
        self.assertEqual(data["code"], "room_full")

    def test_ready_needs_both(self):
        self.pair()
        data, _ = self.post("u-host", "/api/room/ready", {"ready": 1})
        self.assertEqual(data["phase"], "waiting")
        self.assertTrue(data["me"]["ready"])
        self.assertFalse(data["opp"]["ready"])
        data, _ = self.post("u-guest", "/api/room/ready", {"ready": 1})
        self.assertEqual(data["phase"], "countdown")
        self.assertTrue(0 < data["start_in_ms"] <= self.mod.COUNTDOWN_MS + 50)
        self.assertIsNotNone(data["seed"])
        other, _ = self.get("u-host", "/api/room/state")
        self.assertEqual(other["seed"], data["seed"], "두 사람은 같은 뿌요 순서로 겨룬다")

    def test_unready_before_start_goes_back_to_waiting(self):
        self.pair()
        self.post("u-host", "/api/room/ready", {"ready": 1})
        self.post("u-guest", "/api/room/ready", {"ready": 1})
        data, _ = self.post("u-guest", "/api/room/ready", {"ready": 0})
        self.assertEqual(data["phase"], "waiting", data)

    def test_sync_shares_board_and_score(self):
        self.start()
        board = board_with([(12, 0, "r"), (12, 1, "r"), (11, 1, "g"), (10, 2, "o")])
        data, status = self.post("u-host", "/api/room/sync", {"board": board, "score": 1200, "chain": 3})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["me"]["board"], board)
        self.assertEqual(data["me"]["score"], 1200)
        seen, _ = self.get("u-guest", "/api/room/state")
        self.assertEqual(seen["opp"]["board"], board, "상대 화면에 내 보드가 보여야 한다")
        self.assertEqual(seen["opp"]["score"], 1200)
        self.assertEqual(seen["opp"]["chain"], 3)

    def test_score_never_goes_down(self):
        self.start()
        self.post("u-host", "/api/room/sync", {"board": empty_board(), "score": 900})
        data, _ = self.post("u-host", "/api/room/sync", {"board": empty_board(), "score": 10})
        self.assertEqual(data["me"]["score"], 900)

    def test_attack_moves_to_opponent_incoming(self):
        self.start()
        data, _ = self.post("u-host", "/api/room/sync", {
            "board": empty_board(), "score": 500,
            "attacks": [{"id": "host:1", "units": 6}, {"id": "host:2", "units": 4}],
        })
        self.assertEqual(data["me"]["sent"], 10)
        self.assertEqual(data["opp"]["incoming"], 10)
        # 같은 이름표를 다시 보내도 두 번 쌓이지 않는다(재전송 안전)
        data, _ = self.post("u-host", "/api/room/sync", {
            "board": empty_board(), "score": 500,
            "attacks": [{"id": "host:1", "units": 6}, {"id": "host:2", "units": 4}],
        })
        self.assertEqual(data["opp"]["incoming"], 10)
        self.assertEqual(data["me"]["sent"], 10)

    def test_incoming_shown_to_receiver_and_consumed(self):
        self.start()
        self.post("u-host", "/api/room/sync", {
            "board": empty_board(), "score": 300, "attacks": [{"id": "host:1", "units": 9}],
        })
        data, _ = self.get("u-guest", "/api/room/state")
        self.assertEqual(data["me"]["incoming"], 9, "내게 떨어질 방해뿌요 예고")
        data, _ = self.post("u-guest", "/api/room/sync", {
            "board": empty_board(), "score": 0, "consume": 4,
        })
        self.assertEqual(data["me"]["incoming"], 5)
        data, _ = self.post("u-guest", "/api/room/sync", {
            "board": empty_board(), "score": 0, "consume": 50,
        })
        self.assertEqual(data["me"]["incoming"], 0, "떨어뜨린 만큼만 줄고 0 아래로는 안 간다")

    def test_counter_attack_only_sends_the_remainder(self):
        """상쇄는 화면이 계산하고, 서버에는 남은 만큼만 온다."""
        self.start()
        self.post("u-host", "/api/room/sync", {
            "board": empty_board(), "score": 100, "attacks": [{"id": "host:1", "units": 8}],
        })
        # guest: 8 중 5를 상쇄에 쓰고 3을 host 에게 되돌려 준다
        data, _ = self.post("u-guest", "/api/room/sync", {
            "board": empty_board(), "score": 200, "consume": 5,
            "attacks": [{"id": "guest:1", "units": 3}],
        })
        self.assertEqual(data["me"]["incoming"], 3)
        self.assertEqual(data["me"]["sent"], 3)
        self.assertEqual(data["opp"]["incoming"], 3, "host 에게 3개가 예고된다")

    def test_game_over_gives_win_to_the_other(self):
        self.start()
        data, _ = self.post("u-host", "/api/room/sync", {
            "board": board_with([(1, 2, "b")]), "score": 4000, "over": 1,
        })
        self.assertEqual(data["phase"], "over")
        self.assertEqual(data["result"]["winner"], "opp")
        self.assertEqual(data["result"]["reason"], "gameover")
        seen, _ = self.get("u-guest", "/api/room/state")
        self.assertEqual(seen["result"]["winner"], "me", "남은 쪽이 이긴다")
        self.assertEqual(seen["result"]["my_score"], 0)
        self.assertEqual(seen["result"]["opp_score"], 4000)
        self.assertTrue(seen["opp"]["dead"])

    def test_winner_does_not_flip_when_loser_keeps_posting(self):
        code = self.start()
        self.post("u-host", "/api/room/sync", {"board": empty_board(), "over": 1})
        data, _ = self.post("u-host", "/api/room/sync", {"board": empty_board(), "over": 1})
        self.assertEqual(data["result"]["winner"], "opp")
        other, _ = self.get("u-guest", "/api/room/state")
        self.assertEqual(other["result"]["winner"], "me")

    def test_leave_during_battle_forfeits(self):
        self.start()
        data, _ = self.post("u-guest", "/api/room/leave", {})
        self.assertEqual(data["room"], None, "나간 사람은 방에서 빠진다")
        seen, _ = self.get("u-host", "/api/room/state")
        self.assertEqual(seen["phase"], "over")
        self.assertEqual(seen["result"]["winner"], "me", "나간 사람이 진다")
        self.assertEqual(seen["result"]["reason"], "left")

    def test_leave_before_start_keeps_room_open(self):
        code = self.pair()
        data, _ = self.post("u-guest", "/api/room/leave", {})
        self.assertEqual(data["room"], None)
        seen, _ = self.get("u-host", "/api/room/state")
        self.assertEqual(seen["phase"], "waiting")
        self.assertEqual(seen["seats"], 1)
        again, status = self.post("u-other", "/api/room/join", {"code": code})
        self.assertEqual(status, 200, again)
        self.assertEqual(again["seats"], 2)

    def test_rematch_resets_and_needs_ready_again(self):
        self.start()
        self.post("u-host", "/api/room/sync", {"board": empty_board(), "score": 700, "over": 1})
        data, _ = self.post("u-guest", "/api/room/rematch", {})
        self.assertEqual(data["phase"], "waiting")
        self.assertIsNone(data["start_in_ms"])
        self.assertIsNone(data["result"])
        self.assertEqual(data["me"]["score"], 0)
        self.assertEqual(data["opp"]["score"], 0)
        self.assertFalse(data["me"]["ready"])
        self.post("u-host", "/api/room/ready", {"ready": 1})
        data, _ = self.post("u-guest", "/api/room/ready", {"ready": 1})
        self.assertEqual(data["phase"], "countdown")

    def test_quick_match_pairs_two_people(self):
        data, _ = self.post("u-a", "/api/room/quick", {"name": "A", "colors": 4})
        self.assertEqual(data["seats"], 1)
        code = data["room"]
        data, _ = self.post("u-b", "/api/room/quick", {"name": "B", "colors": 4})
        self.assertEqual(data["room"], code)
        self.assertEqual(data["seats"], 2)

    def test_bad_board_is_refused(self):
        self.start()
        for bad in (["..."], ["." * 7] * 13, ["." * 6] * 12, ["z" * 6] * 13, "nope", [1] * 13):
            data, status = self.post("u-host", "/api/room/sync", {"board": bad, "score": 0})
            self.assertEqual(status, 400, f"{bad!r} → {data}")
            self.assertEqual(data["code"], "bad_board")

    def test_bad_attacks_are_refused(self):
        self.start()
        data, status = self.post("u-host", "/api/room/sync", {"attacks": [{"units": 5}]})
        self.assertEqual(status, 400)
        data, status = self.post("u-host", "/api/room/sync", {"attacks": [{"id": "x", "units": 0}]})
        self.assertEqual(status, 400)

    def test_unknown_user_and_missing_header(self):
        res = self.client.get("/api/room/state")
        self.assertEqual(res.status_code, 401)
        data, _ = self.get("u-nobody", "/api/room/state")
        self.assertEqual(data["room"], None)
        data, status = self.post("u-nobody", "/api/room/sync", {"board": empty_board()})
        self.assertEqual(status, 404)
        self.assertEqual(data["code"], "no_room")

    def test_join_started_room_is_refused(self):
        code = self.start()
        data, status = self.post("u-late", "/api/room/join", {"code": code})
        self.assertEqual(status, 409)
        self.assertEqual(data["code"], "already_started")

    def test_finished_room_is_closed_to_new_people(self):
        code = self.start()
        self.post("u-host", "/api/room/sync", {"board": empty_board(), "over": 1})
        data, status = self.post("u-new", "/api/room/join", {"code": code})
        self.assertEqual(status, 409, data)
        self.assertEqual(data["code"], "already_started")

    def test_seat_is_reused_after_forfeit(self):
        """대전 중 나간 사람 자리로 새 상대가 들어올 수 있다(기존 기록과 충돌하지 않는다)."""
        code = self.start()
        self.post("u-guest", "/api/room/leave", {})
        data, _ = self.post("u-host", "/api/room/rematch", {})
        self.assertEqual(data["phase"], "waiting")
        data, status = self.post("u-other", "/api/room/join", {"code": code})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["seats"], 2)
        self.assertEqual(data["me"]["role"], "guest")
        self.post("u-host", "/api/room/ready", {"ready": 1})
        data, _ = self.post("u-other", "/api/room/ready", {"ready": 1})
        self.assertEqual(data["phase"], "countdown")

    def test_name_is_trimmed_and_capped(self):
        data, _ = self.post("u-host", "/api/room/create", {"name": "  " + "가" * 40, "colors": 4})
        self.assertEqual(len(data["me"]["name"]), self.mod.NAME_MAX)

    # ---------------------------------------------------- 방해뿌요 ON/OFF
    def test_room_defaults_to_ojama_on(self):
        data, _ = self.post("u-host", "/api/room/create", {"name": "수형"})
        self.assertEqual(data["ojama"], 1)
        data, _ = self.post("u-other", "/api/room/create", {"name": "수형", "ojama": "nope"})
        self.assertEqual(data["ojama"], 1, "알 수 없는 값이면 기본 ON")

    def test_create_room_with_ojama_off(self):
        data, _ = self.post("u-host", "/api/room/create", {"name": "수형", "colors": 4, "ojama": 0})
        self.assertEqual(data["ojama"], 0)
        code = data["room"]
        data, status = self.post("u-guest", "/api/room/join", {"code": code, "name": "지은"})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["ojama"], 0, "참가한 사람도 이 방의 규칙을 받는다")

    def test_off_room_swallows_attacks(self):
        self.start(ojama=0)
        data, _ = self.post("u-host", "/api/room/sync", {
            "board": empty_board(), "score": 800,
            "attacks": [{"id": "host:1", "units": 7}, {"id": "host:2", "units": 5}],
        })
        self.assertEqual(data["ojama"], 0)
        self.assertEqual(data["me"]["sent"], 0, "OFF 방에서는 방해뿌요를 보내지 않는다")
        self.assertEqual(data["opp"]["incoming"], 0)
        seen, _ = self.get("u-guest", "/api/room/state")
        self.assertEqual(seen["me"]["incoming"], 0, "상대에게도 예고가 쌓이지 않는다")

    def test_on_room_still_exchanges_attacks(self):
        self.start(ojama=1)
        data, _ = self.post("u-host", "/api/room/sync", {
            "board": empty_board(), "score": 800, "attacks": [{"id": "host:1", "units": 6}],
        })
        self.assertEqual(data["opp"]["incoming"], 6)
        self.assertEqual(data["me"]["sent"], 6)

    def test_off_room_still_ends_the_battle(self):
        self.start(ojama=0)
        data, _ = self.post("u-host", "/api/room/sync", {
            "board": board_with([(1, 2, "b")]), "score": 3000, "over": 1,
        })
        self.assertEqual(data["phase"], "over")
        self.assertEqual(data["result"]["winner"], "opp")

    def test_quick_match_keeps_ojama_rules_apart(self):
        first, _ = self.post("u-a", "/api/room/quick", {"name": "A", "colors": 4, "ojama": 0})
        self.assertEqual(first["ojama"], 0)
        other, _ = self.post("u-b", "/api/room/quick", {"name": "B", "colors": 4, "ojama": 1})
        self.assertNotEqual(other["room"], first["room"], "규칙이 다른 사람과는 짝지어지지 않는다")
        same, _ = self.post("u-c", "/api/room/quick", {"name": "C", "colors": 4, "ojama": 0})
        self.assertEqual(same["room"], first["room"])
        self.assertEqual(same["seats"], 2)

    def test_rematch_keeps_ojama_rule(self):
        self.start(ojama=0)
        self.post("u-host", "/api/room/sync", {"board": empty_board(), "over": 1})
        data, _ = self.post("u-guest", "/api/room/rematch", {})
        self.assertEqual(data["ojama"], 0)
        self.assertEqual(data["phase"], "waiting")

    # ------------------------------------------- 방 규칙: 색상 수·낙하 속도
    def test_create_room_with_all_rules(self):
        data, status = self.post("u-host", "/api/room/create", {
            "name": "수형", "colors": 5, "speed": "fast", "ojama": 0,
        })
        self.assertEqual(status, 200, data)
        self.assertEqual(data["colors"], 5)
        self.assertEqual(data["speed"], "fast")
        self.assertEqual(data["ojama"], 0)
        self.assertEqual(data["phase"], "waiting")

    def test_default_rules_are_4_colors_normal_speed_ojama_on(self):
        data, _ = self.post("u-host", "/api/room/create", {"name": "수형"})
        self.assertEqual(data["colors"], 4)
        self.assertEqual(data["speed"], "normal")
        self.assertEqual(data["ojama"], 1)

    def test_unknown_speed_and_colors_fall_back(self):
        data, _ = self.post("u-host", "/api/room/create", {
            "name": "수형", "colors": 9, "speed": "turbo",
        })
        self.assertEqual(data["colors"], 4, "모르는 색상 수는 4색")
        self.assertEqual(data["speed"], "normal", "모르는 속도는 보통")

    def test_every_speed_is_accepted(self):
        for idx, speed in enumerate(self.mod.SPEED_CHOICES):
            data, status = self.post(f"u-speed-{idx}", "/api/room/create", {
                "name": "수형", "speed": speed,
            })
            self.assertEqual(status, 200, data)
            self.assertEqual(data["speed"], speed)
            self.post(f"u-speed-{idx}", "/api/room/leave", {})

    def test_joiner_adopts_host_rules(self):
        data, _ = self.post("u-host", "/api/room/create", {
            "name": "수형", "colors": 5, "speed": "slow", "ojama": 0,
        })
        code = data["room"]
        # 참가하는 사람이 다른 규칙을 보내도 이 방의 규칙을 따른다
        data, status = self.post("u-guest", "/api/room/join", {
            "code": code, "name": "지은", "colors": 4, "speed": "fast", "ojama": 1,
        })
        self.assertEqual(status, 200, data)
        self.assertEqual(data["colors"], 5)
        self.assertEqual(data["speed"], "slow")
        self.assertEqual(data["ojama"], 0)
        seen, _ = self.get("u-guest", "/api/room/state")
        self.assertEqual((seen["colors"], seen["speed"], seen["ojama"]), (5, "slow", 0))

    def test_sync_and_state_keep_reporting_rules(self):
        data, _ = self.post("u-host", "/api/room/create", {
            "name": "수형", "colors": 5, "speed": "fast", "ojama": 1,
        })
        code = data["room"]
        self.post("u-guest", "/api/room/join", {"code": code})
        self.post("u-host", "/api/room/ready", {"ready": 1})
        self.post("u-guest", "/api/room/ready", {"ready": 1})
        data, _ = self.post("u-host", "/api/room/sync", {"board": empty_board(), "score": 0})
        self.assertEqual(data["phase"], "playing")
        self.assertEqual((data["colors"], data["speed"], data["ojama"]), (5, "fast", 1))
        seen, _ = self.get("u-guest", "/api/room/state")
        self.assertEqual((seen["colors"], seen["speed"], seen["ojama"]), (5, "fast", 1))

    def test_quick_match_pairs_same_speed(self):
        first, _ = self.post("u-a", "/api/room/quick", {"name": "A", "colors": 4, "speed": "slow"})
        self.assertEqual(first["speed"], "slow")
        other, _ = self.post("u-b", "/api/room/quick", {"name": "B", "colors": 4, "speed": "fast"})
        self.assertNotEqual(other["room"], first["room"], "속도가 다른 사람과는 짝지어지지 않는다")
        same, _ = self.post("u-c", "/api/room/quick", {"name": "C", "colors": 4, "speed": "slow"})
        self.assertEqual(same["room"], first["room"])
        self.assertEqual(same["seats"], 2)
        self.assertEqual(same["speed"], "slow")

    def test_quick_match_pairs_same_colors(self):
        first, _ = self.post("u-a", "/api/room/quick", {"name": "A", "colors": 5, "speed": "normal"})
        other, _ = self.post("u-b", "/api/room/quick", {"name": "B", "colors": 4, "speed": "normal"})
        self.assertNotEqual(other["room"], first["room"], "색상 수가 다른 사람과는 짝지어지지 않는다")
        same, _ = self.post("u-c", "/api/room/quick", {"name": "C", "colors": 5})
        self.assertEqual(same["room"], first["room"])
        self.assertEqual(same["colors"], 5)

    def test_rematch_keeps_full_rules(self):
        data, _ = self.post("u-host", "/api/room/create", {
            "name": "수형", "colors": 5, "speed": "fast", "ojama": 0,
        })
        code = data["room"]
        self.post("u-guest", "/api/room/join", {"code": code})
        self.post("u-host", "/api/room/ready", {"ready": 1})
        self.post("u-guest", "/api/room/ready", {"ready": 1})
        self.post("u-host", "/api/room/sync", {"board": empty_board(), "score": 0})
        self.post("u-host", "/api/room/sync", {"board": empty_board(), "over": 1})
        data, _ = self.post("u-guest", "/api/room/rematch", {})
        self.assertEqual(data["phase"], "waiting")
        self.assertEqual((data["colors"], data["speed"], data["ojama"]), (5, "fast", 0))

    def test_load_lists_rule_choices(self):
        data, _ = self.get("u1", "/api/load")
        self.assertEqual(data["colors"], [4, 5])
        self.assertEqual(data["speeds"], ["slow", "normal", "fast"])
        self.assertEqual(data["speed_default"], "normal")
        self.assertEqual(data["ojama"], [0, 1])

    def test_old_database_gets_new_rule_columns(self):
        """예전에 만든 방 테이블(색상·속도·방해뿌요 칸 이전)도 그대로 열린다."""
        import sqlite3

        tmp = tempfile.mkdtemp(prefix="puyo-old-")
        try:
            conn = sqlite3.connect(os.path.join(tmp, self.mod.DB_NAME))
            conn.execute(
                "CREATE TABLE rooms (code TEXT PRIMARY KEY, phase TEXT NOT NULL,"
                " start_at REAL, winner TEXT, end_reason TEXT, host_seed INTEGER,"
                " guest_seed INTEGER, created_at REAL NOT NULL, updated_at REAL NOT NULL)"
            )
            conn.execute(
                "INSERT INTO rooms (code, phase, created_at, updated_at)"
                " VALUES ('OLD1', 'waiting', 0, 0)"
            )
            conn.commit()
            conn.close()
            mod = load_app(tmp)
            mod.app.config.update(TESTING=True)
            client = mod.app.test_client()
            conn = sqlite3.connect(os.path.join(tmp, mod.DB_NAME))
            mod.prepare(conn)
            cols = {str(row[1]) for row in conn.execute("PRAGMA table_info(rooms)")}
            self.assertTrue({"colors", "speed", "ojama"} <= cols, cols)
            row = conn.execute("SELECT colors, speed, ojama FROM rooms WHERE code = 'OLD1'").fetchone()
            self.assertEqual(tuple(row), (4, "normal", 1), "예전 방은 기본 규칙으로 읽힌다")
            conn.close()
            res = client.post("/api/room/create", json={"name": "수형", "speed": "fast"},
                              headers={"X-User": "u-host"})
            self.assertEqual(res.status_code, 200, res.get_json())
            self.assertEqual(res.get_json()["speed"], "fast")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
