"""뿌요뿌요 — 🟣 피클 대전 backend (Flask + SQLite).

두 사람이 각자 폰에서 이 미니앱을 열고 한 방(방 코드)에 들어오면, 서버가 정한 **같은 시작 시각**에
양쪽 화면에서 3 → 2 → 1 → 시작! 카운트다운이 함께 돌고 첫 뿌요가 동시에 떨어진다.

대전 중에는 각자 자기 보드(6×13)·점수·연쇄를 1초 남짓 간격으로 보고하고, 상대 것을 받아
왼쪽 위 미니 보드에 그린다. 연쇄를 일으키면 방해뿌요가 상대에게 쌓이고(상쇄 가능),
상대가 뿌요를 착지시킬 때 위에서 떨어진다. 한쪽 판이 13번째 줄까지 차면 그 사람이 지고
상대가 이긴다 — 먼저 끝난 쪽이 진다.

이 프로세스는 요청마다 새로 뜨므로 남겨야 하는 것은 모두 DATA_DIR 의 SQLite 에 둔다.
`/api/load` 는 실행마다 달라지는 값을 넣지 않는다(열린 화면이 계속 새로고침을 권하면 안 되므로).
방 상태는 페이지가 자기 `fetch` 로 받아 간다.
"""

from __future__ import annotations

import json
import os
import random
import sqlite3
import time
from contextlib import contextmanager

from flask import Flask, jsonify, request

app = Flask(__name__)

DATA_DIR = os.environ.get("DATA_DIR", ".")
DB_NAME = "battle.sqlite3"

COUNTDOWN_MS = 3200          # 양쪽 '준비 완료' → 3.2초 뒤 동시 출발 (3·2·1·시작!)
ROOM_TTL_S = 3 * 3600        # 3시간 지난 방은 잊는다
QUEUE_WINDOW_S = 15 * 60     # 빠른 대전 대기열에 남아 있는 시간
PRESENT_S = 20               # 이 시간 안에 소식이 있으면 '접속 중'
STALE_S = 40                 # 이만큼 조용하면 상대가 끊긴 것으로 본다
CODE_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # 헷갈리는 0/O/1/I 제외
CODE_LEN = 4
NAME_MAX = 12
COLOR_CHOICES = (4, 5)
SPEED_CHOICES = ("slow", "normal", "fast")   # 낙하 속도 — 방장이 방을 만들 때 정한다
DEFAULT_SPEED = "normal"
OJAMA_CHOICES = (0, 1)         # 방해뿌요 OFF(순수 대결) / ON(서로 공격)
BOARD_COLS = 6
BOARD_ROWS = 13              # 숨은 13번째 줄 포함
CELL_CHARS = frozenset(".rgbpyo")   # . 빈칸 / r,g,b,y,p 색 / o 방해뿌요
MAX_SCORE = 9_999_999
MAX_CHAIN = 99
MAX_ATTACK = 30              # 한 번에 보내는 방해뿌요 상한
MAX_INCOMING = 180           # 쌓아 둘 수 있는 방해뿌요 상한
SEED_MAX = 2_147_483_646

ROLES = ("host", "guest")


class ApiError(Exception):
    def __init__(self, code: str, message: str, status: int = 409):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


# ---------------------------------------------------------------- storage
def connect() -> sqlite3.Connection:
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(os.path.join(DATA_DIR, DB_NAME), timeout=8, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=8000")
    return conn


def prepare(conn: sqlite3.Connection) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS rooms (
               code        TEXT PRIMARY KEY,
               colors      INTEGER NOT NULL DEFAULT 4,
               speed       TEXT NOT NULL DEFAULT 'normal',
               ojama       INTEGER NOT NULL DEFAULT 1,
               phase       TEXT NOT NULL,
               start_at    REAL,
               winner      TEXT,
               end_reason  TEXT,
               host_seed   INTEGER,
               guest_seed  INTEGER,
               created_at  REAL NOT NULL,
               updated_at  REAL NOT NULL)"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS players (
               code        TEXT NOT NULL,
               role        TEXT NOT NULL,
               user        TEXT NOT NULL,
               name        TEXT NOT NULL,
               ready       INTEGER NOT NULL DEFAULT 0,
               board       TEXT,
               score       INTEGER NOT NULL DEFAULT 0,
               chain       INTEGER NOT NULL DEFAULT 0,
               dead        INTEGER NOT NULL DEFAULT 0,
               incoming    INTEGER NOT NULL DEFAULT 0,
               sent        INTEGER NOT NULL DEFAULT 0,
               seen_at     REAL NOT NULL,
               left_at     REAL,
               PRIMARY KEY (code, role))"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS attacks (
               id          TEXT PRIMARY KEY,
               code        TEXT NOT NULL,
               from_role   TEXT NOT NULL,
               units       INTEGER NOT NULL,
               created_at  REAL NOT NULL)"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS players_user ON players (user)")
    # 예전에 만들어 둔 방 테이블에는 뒤에 붙인 규칙 칸이 없다 — 없는 칸만 한 번씩 더한다
    columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(rooms)")}
    if "colors" not in columns:
        conn.execute("ALTER TABLE rooms ADD COLUMN colors INTEGER NOT NULL DEFAULT 4")
    if "speed" not in columns:
        conn.execute("ALTER TABLE rooms ADD COLUMN speed TEXT NOT NULL DEFAULT 'normal'")
    if "ojama" not in columns:
        conn.execute("ALTER TABLE rooms ADD COLUMN ojama INTEGER NOT NULL DEFAULT 1")


@contextmanager
def transaction(conn: sqlite3.Connection):
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        conn.execute("COMMIT")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except Exception:
            pass
        raise


# ---------------------------------------------------------------- people
def caller() -> str:
    user = (request.headers.get("X-User") or "").strip()
    if not user:
        raise ApiError("no_user", "사용자를 확인할 수 없어요.", 401)
    return user


def clean_name(raw, fallback: str = "플레이어") -> str:
    text = str(raw or "").strip()
    text = "".join(ch for ch in text if ch.isprintable())
    text = " ".join(text.split())
    if not text:
        return fallback
    return text[:NAME_MAX]


def clean_colors(raw) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return 4
    return value if value in COLOR_CHOICES else 4


def clean_speed(raw) -> str:
    """낙하 속도 — slow / normal / fast. 모르는 값이면 보통."""
    text = str(raw or "").strip().lower()
    return text if text in SPEED_CHOICES else DEFAULT_SPEED


def clean_ojama(raw) -> int:
    """방해뿌요 ON/OFF — 없으면 ON(기존과 같은 규칙)."""
    if raw is None or raw == "":
        return 1
    if isinstance(raw, bool):
        return 1 if raw else 0
    try:
        return 0 if int(raw) == 0 else 1
    except (TypeError, ValueError):
        text = str(raw).strip().lower()
        return 0 if text in ("off", "false", "no", "꺼짐") else 1


def clean_board(raw):
    """보드 스냅샷 — 13줄 × 6칸 문자열 배열. 잘못된 모양이면 400."""
    if raw is None:
        return None
    if not isinstance(raw, list) or len(raw) != BOARD_ROWS:
        raise ApiError("bad_board", "보드 모양이 맞지 않아요.", 400)
    rows = []
    for row in raw:
        if not isinstance(row, str) or len(row) != BOARD_COLS:
            raise ApiError("bad_board", "보드 모양이 맞지 않아요.", 400)
        if any(ch not in CELL_CHARS for ch in row):
            raise ApiError("bad_board", "보드에 알 수 없는 칸이 있어요.", 400)
        rows.append(row)
    return json.dumps(rows, separators=(",", ":"))


def clean_int(raw, low: int, high: int, field: str) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ApiError("bad_number", f"{field} 값이 숫자가 아니에요.", 400)
    if value < low:
        value = low
    if value > high:
        value = high
    return value


# ---------------------------------------------------------------- rooms
def find_room(conn: sqlite3.Connection, user: str):
    """내가 아직 나가지 않은 가장 최근 방."""
    return conn.execute(
        "SELECT r.* FROM rooms r JOIN players p ON p.code = r.code "
        "WHERE p.user = ? AND p.left_at IS NULL AND r.updated_at > ? "
        "ORDER BY r.updated_at DESC LIMIT 1",
        (user, time.time() - ROOM_TTL_S),
    ).fetchone()


def room_of(conn: sqlite3.Connection, code: str):
    return conn.execute("SELECT * FROM rooms WHERE code = ?", (code,)).fetchone()


def players_of(conn: sqlite3.Connection, code: str, include_left: bool = True) -> dict:
    sql = "SELECT * FROM players WHERE code = ?"
    if not include_left:
        sql += " AND left_at IS NULL"
    rows = conn.execute(sql + " ORDER BY role DESC", (code,)).fetchall()   # guest, host
    return {str(r["role"]): r for r in rows}


def my_row(conn: sqlite3.Connection, code: str, user: str):
    row = conn.execute(
        "SELECT * FROM players WHERE code = ? AND user = ? AND left_at IS NULL",
        (code, user),
    ).fetchone()
    if row is None:
        raise ApiError("not_seated", "그 방에 없어요.", 404)
    return row


def other(role: str) -> str:
    return "guest" if role == "host" else "host"


def touch(conn: sqlite3.Connection, code: str) -> None:
    conn.execute("UPDATE rooms SET updated_at = ? WHERE code = ?", (time.time(), code))


def new_code(conn: sqlite3.Connection) -> str:
    for _ in range(80):
        code = "".join(random.choice(CODE_CHARS) for _ in range(CODE_LEN))
        if room_of(conn, code) is None:
            return code
    raise ApiError("code_busy", "방 코드를 만들지 못했어요. 다시 해 주세요.", 503)


def effective_phase(room, now: float) -> str:
    phase = str(room["phase"])
    if phase == "countdown" and room["start_at"] is not None and now >= float(room["start_at"]):
        return "playing"
    return phase


def create_room(conn: sqlite3.Connection, user: str, name: str, colors: int,
                ojama: int = 1, speed: str = DEFAULT_SPEED) -> str:
    now = time.time()
    code = new_code(conn)
    conn.execute(
        "INSERT INTO rooms (code, colors, speed, ojama, phase, start_at, winner, end_reason,"
        " host_seed, guest_seed, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, 'waiting', NULL, NULL, NULL, NULL, NULL, ?, ?)",
        (code, colors, clean_speed(speed), 1 if ojama else 0, now, now),
    )
    conn.execute(
        "INSERT INTO players (code, role, user, name, ready, board, score, chain, dead,"
        " incoming, sent, seen_at, left_at)"
        " VALUES (?, 'host', ?, ?, 0, NULL, 0, 0, 0, 0, 0, ?, NULL)",
        (code, user, name, now),
    )
    return code


def seat_free(conn: sqlite3.Connection, code: str) -> list:
    taken = set(players_of(conn, code, include_left=False).keys())
    return [role for role in ROLES if role not in taken]


def seat(conn: sqlite3.Connection, code: str, user: str, name: str) -> str:
    free = seat_free(conn, code)
    if not free:
        raise ApiError("room_full", "이 방은 이미 두 명이에요.", 409)
    role = free[0]
    now = time.time()
    # 그 자리에 남아 있던 기록(나갔거나 끝난 판)을 비우고 새로 앉힌다
    conn.execute("DELETE FROM players WHERE code = ? AND role = ?", (code, role))
    conn.execute(
        "INSERT INTO players (code, role, user, name, ready, board, score, chain, dead,"
        " incoming, sent, seen_at, left_at)"
        " VALUES (?, ?, ?, ?, 0, NULL, 0, 0, 0, 0, 0, ?, NULL)",
        (code, role, user, name, now),
    )
    touch(conn, code)
    return role


def leave_room(conn: sqlite3.Connection, room, user: str, now: float) -> None:
    """한 사람이 방을 떠난다.

    시작 전이면 자리만 비우고(남은 사람은 다시 기다린다), 시작 뒤라면 그 사람의 패배로
    판을 끝낸다(남은 사람이 이긴다).
    """
    try:
        row = my_row(conn, room["code"], user)
    except ApiError:
        return
    phase = effective_phase(room, now)
    if phase in ("waiting", "countdown"):
        conn.execute("DELETE FROM players WHERE code = ? AND user = ?", (room["code"], user))
        conn.execute(
            "UPDATE rooms SET phase = 'waiting', start_at = NULL, winner = NULL,"
            " end_reason = NULL, updated_at = ? WHERE code = ?",
            (now, room["code"]),
        )
        conn.execute(
            "UPDATE players SET ready = 0 WHERE code = ?", (room["code"],)
        )
        return
    conn.execute(
        "UPDATE players SET left_at = ?, dead = 1, seen_at = ? WHERE code = ? AND user = ?",
        (now, now, room["code"], user),
    )
    if phase == "playing":
        finish(conn, room["code"], winner=other(str(row["role"])), reason="left", now=now)
    else:
        touch(conn, room["code"])


def finish(conn: sqlite3.Connection, code: str, winner: str | None, reason: str, now: float) -> None:
    conn.execute(
        "UPDATE rooms SET phase = 'over', winner = ?, end_reason = ?, updated_at = ?"
        " WHERE code = ? AND phase != 'over'",
        (winner, reason, now, code),
    )
    touch(conn, code)


def start_battle(conn: sqlite3.Connection, code: str, now: float) -> None:
    """양쪽 준비 완료 — 같은 시작 시각과 뿌요 시드를 정한다.

    두 사람이 **같은 뿌요 순서**로 겨루도록 시드는 한 값(공유)을 쓳니다.
    """
    seeds = conn.execute("SELECT host_seed, guest_seed FROM rooms WHERE code = ?", (code,)).fetchone()
    if seeds is None or seeds["host_seed"] is None or seeds["guest_seed"] is None:
        seed = random.randint(1, SEED_MAX)
        conn.execute(
            "UPDATE rooms SET host_seed = ?, guest_seed = ? WHERE code = ?",
            (seed, seed, code),
        )
    conn.execute(
        "UPDATE rooms SET phase = 'countdown', start_at = ?, winner = NULL, end_reason = NULL,"
        " updated_at = ? WHERE code = ?",
        (now + COUNTDOWN_MS / 1000.0, now, code),
    )


# ---------------------------------------------------------------- payload
def side(row, now: float) -> dict | None:
    if row is None:
        return None
    board = json.loads(row["board"]) if row["board"] else None
    return {
        "role": str(row["role"]),
        "name": str(row["name"]),
        "ready": bool(row["ready"]),
        "board": board,
        "score": int(row["score"]),
        "chain": int(row["chain"]),
        "dead": bool(row["dead"]),
        "incoming": int(row["incoming"]),
        "sent": int(row["sent"]),
        "present": row["left_at"] is None and (now - float(row["seen_at"])) < PRESENT_S,
        "left": row["left_at"] is not None,
        "stale": row["left_at"] is None and (now - float(row["seen_at"])) > STALE_S,
    }


def payload(conn: sqlite3.Connection, user: str) -> dict:
    room = find_room(conn, user)
    if room is None:
        return {"ok": True, "room": None}
    now = time.time()
    players = players_of(conn, room["code"])
    mine = None
    for row in players.values():
        if row["user"] == user:
            mine = row
    if mine is None:
        return {"ok": True, "room": None}
    role = str(mine["role"])
    opp = players.get(other(role))
    phase = effective_phase(room, now)
    seed = room["host_seed"] if role == "host" else room["guest_seed"]
    out = {
        "ok": True,
        "room": str(room["code"]),
        "colors": int(room["colors"]) if room["colors"] is not None else 4,
        "speed": clean_speed(room["speed"]),
        "ojama": int(room["ojama"]) if room["ojama"] is not None else 1,
        "phase": phase,
        "server_ms": int(now * 1000),
        "start_in_ms": (
            max(0, int((float(room["start_at"]) - now) * 1000)) if room["start_at"] is not None else None
        ),
        "seed": int(seed) if seed is not None else None,
        "seats": len([p for p in players.values() if p["left_at"] is None]),
        "me": side(mine, now),
        "opp": side(opp, now),
        "result": None,
    }
    if room["winner"] or (room["phase"] == "over" and room["end_reason"]):
        winner_role = room["winner"]
        out["result"] = {
            "winner": "draw" if winner_role is None else ("me" if winner_role == role else "opp"),
            "reason": room["end_reason"] or "gameover",
            "my_score": int(mine["score"]),
            "opp_score": int(opp["score"]) if opp is not None else 0,
            "my_chain": int(mine["chain"]),
            "opp_chain": int(opp["chain"]) if opp is not None else 0,
        }
    return out


def run_write(user: str, action) -> tuple:
    """한 번의 쓰기 트랜잭션 안에서 action(conn) 을 실행하고 최신 상태를 돌려준다."""
    conn = connect()
    try:
        prepare(conn)
        try:
            with transaction(conn):
                action(conn)
        except ApiError as err:
            return jsonify(ok=False, code=err.code, message=err.message), err.status
        return jsonify(payload(conn, user))
    finally:
        conn.close()


def drop_stale(conn: sqlite3.Connection, now: float) -> None:
    conn.execute("DELETE FROM rooms WHERE updated_at < ?", (now - ROOM_TTL_S,))


def forget_idle(conn: sqlite3.Connection, user: str, now: float):
    """기다리던 방·끝난 방은 정리하고, 진행 중인 대전이면 그 방을 돌려준다."""
    room = find_room(conn, user)
    if room is None:
        return None
    if effective_phase(room, now) in ("countdown", "playing"):
        return room
    leave_room(conn, room, user, now)
    return None


# ---------------------------------------------------------------- routes
@app.get("/api/load")
def api_load():
    """페이지를 열 때마다 앱이 받아 간다. 실행마다 달라지는 값은 넣지 않는다."""
    return jsonify(
        ok=True,
        supports_battle=True,
        colors=list(COLOR_CHOICES),
        speeds=list(SPEED_CHOICES),
        speed_default=DEFAULT_SPEED,
        ojama=list(OJAMA_CHOICES),
        room_rules=True,
        countdown_ms=COUNTDOWN_MS,
        sync_ms=1000,
        poll_ms=1200,
        board={"cols": BOARD_COLS, "rows": BOARD_ROWS},
        version=1,
    )


@app.get("/api/room/state")
def api_state():
    """내 방 상태 — 대기·카운트다운·대전·결과. (읽기만)"""
    user = caller()
    conn = connect()
    try:
        prepare(conn)
        with transaction(conn):
            room = find_room(conn, user)
            if room is not None:
                conn.execute(
                    "UPDATE players SET seen_at = ? WHERE code = ? AND user = ? AND left_at IS NULL",
                    (time.time(), room["code"], user),
                )
        return jsonify(payload(conn, user))
    finally:
        conn.close()


@app.post("/api/room/create")
def api_create():
    """방 만들기 — 코드를 불러 주고 상대를 기다린다."""
    user = caller()
    body = request.get_json(silent=True) or {}
    name = clean_name(body.get("name"), "호스트")
    colors = clean_colors(body.get("colors"))
    speed = clean_speed(body.get("speed"))
    ojama = clean_ojama(body.get("ojama"))

    def action(conn):
        now = time.time()
        drop_stale(conn, now)
        have = forget_idle(conn, user, now)
        if have is not None:
            touch(conn, have["code"])
            return
        create_room(conn, user, name, colors, ojama, speed)

    return run_write(user, action)


@app.post("/api/room/quick")
def api_quick():
    """빠른 대전 — 기다리는 방에 들어가고, 없으면 새로 만든다."""
    user = caller()
    body = request.get_json(silent=True) or {}
    name = clean_name(body.get("name"), "게스트")
    colors = clean_colors(body.get("colors"))
    speed = clean_speed(body.get("speed"))
    ojama = clean_ojama(body.get("ojama"))

    def action(conn):
        now = time.time()
        drop_stale(conn, now)
        have = forget_idle(conn, user, now)
        if have is not None:
            touch(conn, have["code"])
            return
        wait = conn.execute(
            "SELECT r.* FROM rooms r WHERE r.phase = 'waiting' AND r.start_at IS NULL"
            " AND r.created_at > ? AND r.colors = ? AND r.ojama = ? AND r.speed = ?"
            " AND (SELECT COUNT(*) FROM players p WHERE p.code = r.code AND p.left_at IS NULL) = 1"
            " ORDER BY r.created_at ASC LIMIT 1",
            (now - QUEUE_WINDOW_S, colors, ojama, speed),
        ).fetchone()
        if wait is not None:
            seat(conn, wait["code"], user, name)
            return
        create_room(conn, user, name, colors, ojama, speed)

    return run_write(user, action)


@app.post("/api/room/join")
def api_join():
    """방 코드로 참가."""
    user = caller()
    body = request.get_json(silent=True) or {}
    raw = "".join(ch for ch in str(body.get("code") or "").upper() if ch.isalnum())
    name = clean_name(body.get("name"), "게스트")
    if not raw or len(raw) > 8:
        raise ApiError("bad_code", "방 코드를 확인해 주세요.", 400)

    def action(conn):
        now = time.time()
        have = find_room(conn, user)
        if have is not None and str(have["code"]) == raw:
            touch(conn, have["code"])
            return
        if have is not None:
            if effective_phase(have, now) in ("countdown", "playing"):
                touch(conn, have["code"])
                return      # 진행 중인 대전을 잃지 않는다
            leave_room(conn, have, user, now)
        room = room_of(conn, raw)
        if room is None or float(room["updated_at"]) < now - ROOM_TTL_S:
            raise ApiError("no_room", "그 코드의 방이 없어요.", 404)
        players = players_of(conn, raw, include_left=False)
        if any(p["user"] == user for p in players.values()):
            conn.execute(
                "UPDATE players SET seen_at = ?, name = ? WHERE code = ? AND user = ?",
                (now, name, raw, user),
            )
            touch(conn, raw)
            return
        phase = effective_phase(room, now)
        if phase != "waiting" or room["start_at"] is not None:
            raise ApiError("already_started", "이미 시작한 방이에요.", 409)
        seat(conn, raw, user, name)

    return run_write(user, action)


@app.post("/api/room/ready")
def api_ready():
    """준비 완료 — 양쪽 다 준비되면 서버가 같은 시작 시각을 정한다."""
    user = caller()
    body = request.get_json(silent=True) or {}
    ready = 1 if body.get("ready", True) else 0
    name = body.get("name")

    def action(conn):
        room = find_room(conn, user)
        if room is None:
            raise ApiError("no_room", "먼저 대전 방에 들어가 주세요.", 404)
        now = time.time()
        phase = effective_phase(room, now)
        if phase in ("countdown", "playing", "over"):
            cancelling = (
                phase == "countdown"
                and not ready
                and room["start_at"] is not None
                and now < float(room["start_at"])
            )
            if not cancelling:
                conn.execute(
                    "UPDATE players SET seen_at = ? WHERE code = ? AND user = ?",
                    (now, room["code"], user),
                )
                touch(conn, room["code"])
                return
            # 시작 직전에 준비를 무르면 카운트다운을 풀고 둘 다 다시 준비한다
            conn.execute(
                "UPDATE players SET ready = 0, seen_at = ? WHERE code = ?",
                (now, room["code"]),
            )
            conn.execute(
                "UPDATE rooms SET phase = 'waiting', start_at = NULL, host_seed = NULL,"
                " guest_seed = NULL, updated_at = ? WHERE code = ?",
                (now, room["code"]),
            )
            return
        sets = ["ready = ?", "seen_at = ?"]
        args: list = [ready, now]
        if name is not None:
            sets.append("name = ?")
            args.append(clean_name(name))
        args += [room["code"], user]
        conn.execute("UPDATE players SET " + ", ".join(sets) + " WHERE code = ? AND user = ?", args)
        touch(conn, room["code"])
        players = players_of(conn, room["code"], include_left=False)
        if len(players) >= 2 and all(int(p["ready"]) for p in players.values()) and room["start_at"] is None:
            start_battle(conn, room["code"], now)
        elif room["start_at"] is None:
            conn.execute(
                "UPDATE rooms SET phase = 'waiting', updated_at = ? WHERE code = ?",
                (now, room["code"]),
            )

    return run_write(user, action)


@app.post("/api/room/sync")
def api_sync():
    """내 보드·점수·연쇄를 올리고, 방해뿌요를 주고받고, 상대 상태를 받아 간다.

    body: {board, score, chain, over, consume, attacks:[{id, units}]}
      consume : 이번에 내 판에 떨어뜨린(또는 상쇄에 쓴) 방해뿌요 수
      attacks : 상대에게 보내는 방해뿌요 — id 로 한 번만 반영한다(재전송 안전)
    """
    user = caller()
    body = request.get_json(silent=True) or {}
    board = clean_board(body.get("board"))
    score = clean_int(body.get("score", 0), 0, MAX_SCORE, "점수")
    chain = clean_int(body.get("chain", 0), 0, MAX_CHAIN, "연쇄")
    over = 1 if body.get("over") else 0
    consume = clean_int(body.get("consume", 0), 0, MAX_INCOMING, "방해뿌요")
    raw_attacks = body.get("attacks") or []
    if not isinstance(raw_attacks, list):
        raise ApiError("bad_attacks", "방해뿌요 목록이 맞지 않아요.", 400)
    if len(raw_attacks) > 40:
        raise ApiError("bad_attacks", "한 번에 너무 많은 방해뿌요예요.", 400)
    attacks = []
    for item in raw_attacks:
        if not isinstance(item, dict):
            raise ApiError("bad_attacks", "방해뿌요 목록이 맞지 않아요.", 400)
        ident = str(item.get("id") or "").strip()[:64]
        if not ident:
            raise ApiError("bad_attacks", "방해뿌요에 이름표가 없어요.", 400)
        units = clean_int(item.get("units", 0), 0, MAX_ATTACK, "방해뿌요")
        if units <= 0:
            raise ApiError("bad_attacks", "보낼 방해뿌요 수가 없어요.", 400)
        attacks.append((ident, units))
    name = body.get("name")

    def action(conn):
        room = find_room(conn, user)
        if room is None:
            raise ApiError("no_room", "대전 방이 없어요.", 404)
        now = time.time()
        me = my_row(conn, room["code"], user)
        role = str(me["role"])
        phase = effective_phase(room, now)
        if phase == "countdown":
            conn.execute("UPDATE rooms SET phase = 'playing' WHERE code = ?", (room["code"],))
            phase = "playing"

        # 내 상태 반영
        sets = ["score = ?, chain = ?, seen_at = ?"]
        args: list = [max(int(me["score"]), score), max(int(me["chain"]), chain), now]
        if board is not None:
            sets.append("board = ?")
            args.append(board)
        if name is not None:
            sets.append("name = ?")
            args.append(clean_name(name))
        if over:
            sets.append("dead = 1")
        args += [room["code"], user]
        conn.execute("UPDATE players SET " + ", ".join(sets) + " WHERE code = ? AND user = ?", args)

        # 내 판에 떨어뜨린 방해뿌요만큼 예고를 줄인다
        if consume > 0:
            conn.execute(
                "UPDATE players SET incoming = MAX(0, incoming - ?) WHERE code = ? AND user = ?",
                (consume, room["code"], user),
            )

        # 상대에게 보내는 방해뿌요 (같은 id 는 한 번만)
        # 방해뿌요 OFF 방(ojama=0)에서는 연쇄가 와도 서로 주고받지 않는다 — 순수 점수·생존 대결
        for ident, units in (attacks if int(room["ojama"]) else []):
            cur = conn.execute(
                "INSERT OR IGNORE INTO attacks (id, code, from_role, units, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                ("%s:%s" % (room["code"], ident), room["code"], role, units, now),
            )
            if cur.rowcount:
                conn.execute(
                    "UPDATE players SET incoming = MIN(?, incoming + ?) WHERE code = ? AND role = ?",
                    (MAX_INCOMING, units, room["code"], other(role)),
                )
                conn.execute(
                    "UPDATE players SET sent = MIN(?, sent + ?) WHERE code = ? AND role = ?",
                    (MAX_SCORE, units, room["code"], role),
                )

        touch(conn, room["code"])

        # 판이 끝났는지 — 먼저 차서 죽은 쪽이 진다
        if over and phase == "playing":
            finish(conn, room["code"], winner=other(role), reason="gameover", now=now)
        elif phase == "over" and room["end_reason"] is None:
            finish(conn, room["code"], winner=None, reason="gameover", now=now)

    return run_write(user, action)


@app.post("/api/room/rematch")
def api_rematch():
    """같은 상대와 다시 — 판을 비우고 다시 준비부터."""
    user = caller()

    def action(conn):
        room = find_room(conn, user)
        if room is None:
            raise ApiError("no_room", "대전 방이 없어요.", 404)
        now = time.time()
        conn.execute(
            "UPDATE players SET ready = 0, board = NULL, score = 0, chain = 0, dead = 0,"
            " incoming = 0, sent = 0, seen_at = ? WHERE code = ?",
            (now, room["code"]),
        )
        conn.execute("DELETE FROM attacks WHERE code = ?", (room["code"],))
        conn.execute(
            "UPDATE rooms SET phase = 'waiting', start_at = NULL, winner = NULL, end_reason = NULL,"
            " host_seed = NULL, guest_seed = NULL, updated_at = ? WHERE code = ?",
            (now, room["code"]),
        )

    return run_write(user, action)


@app.post("/api/room/leave")
def api_leave():
    """방에서 나간다 (대전 중이면 기권 — 상대가 이긴다)."""
    user = caller()

    def action(conn):
        room = find_room(conn, user)
        if room is None:
            return
        now = time.time()
        conn.execute(
            "UPDATE players SET seen_at = ? WHERE code = ? AND user = ?",
            (now, room["code"], user),
        )
        leave_room(conn, room, user, now)
        players = players_of(conn, room["code"], include_left=False)
        if not players:
            conn.execute("DELETE FROM attacks WHERE code = ?", (room["code"],))
            conn.execute("DELETE FROM rooms WHERE code = ?", (room["code"],))

    return run_write(user, action)


@app.errorhandler(ApiError)
def _api_error(err: ApiError):
    return jsonify(ok=False, code=err.code, message=err.message), err.status


if __name__ == "__main__":   # 로컬에서 backend 만 띄워 볼 때 (미니앱에서는 앱이 띄운다)
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "8000")), debug=False)
