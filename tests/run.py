#!/usr/bin/env python3
"""뿌요뿌요 테스트 러너.

1) 게임 규칙(src/puyo-core.js)을 JS 엔진(quickjs)으로 실제 실행해 단위 테스트
2) 빌드된 index.html 구조 검사 (외부 요청 0, alert/confirm/prompt 없음, iPhone 오디오, 안전영역 등)
3) 피클 대전 backend(app.py) API 테스트 — 방·준비·동기화·방해뿌요·승패
4) 피클 대전 페이지 통합 테스트 — 진짜 페이지 JS 두 벌을 서버에 붙여 한 판 돌리기
5) 조작·연출 점검 — 스와이프 감도·퀵턴·NEXT 2쌍·방해뿌요 아이콘·전멸·위험 X
6) sounds/*.mp3 검사 (존재, 길이, 연쇄음이 올라가는 음정인지)

사용법:  python3 tests/run.py            # 전체
        python3 tests/run.py --core     # 규칙 테스트만
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASS = 0
FAIL = []


def check(name, fn):
    global PASS
    try:
        fn()
    except AssertionError as e:
        FAIL.append(f"{name} → {e}")
        print(f"  ✗ {name} → {e}")
    except Exception as e:  # noqa: BLE001
        FAIL.append(f"{name} → {type(e).__name__}: {e}")
        print(f"  ✗ {name} → {type(e).__name__}: {e}")
    else:
        PASS += 1
        print(f"  ✓ {name}")


# --------------------------------------------------------------- core tests
def run_core():
    print("\n[1/6] 게임 규칙 단위 테스트 (src/puyo-core.js)")
    try:
        import quickjs  # noqa: F401
    except ImportError:
        FAIL.append("quickjs 미설치 → `pip install quickjs` 필요")
        print("  ✗ quickjs 없음: pip install quickjs")
        return

    import quickjs

    ctx = quickjs.Context()
    with open(os.path.join(ROOT, "src", "puyo-core.js"), encoding="utf-8") as f:
        ctx.eval(f.read())
    with open(os.path.join(ROOT, "tests", "core.test.js"), encoding="utf-8") as f:
        ctx.eval(f.read())
    raw = ctx.eval("JSON.stringify(globalThis.__TEST_RESULT__)")
    res = json.loads(raw)
    global PASS
    PASS += res["passed"]
    for case in res["cases"]:
        print("  " + ("✓ " if case.startswith("PASS") else "✗ ") + case.split(" ", 1)[1])
    for f in res["failed"]:
        FAIL.append(f)
    print(f"  → {res['passed']}/{res['total']} 통과")


# ------------------------------------------------------------ page checks
def read_page():
    path = os.path.join(ROOT, "index.html")
    with open(path, encoding="utf-8") as f:
        return f.read()


def run_page():
    print("\n[2/6] index.html 검사")
    html = read_page()

    def has(needle, msg=None):
        assert needle in html, msg or f"'{needle}' 없음"

    check("index.html 존재", lambda: has("<html", "html 태그 없음"))
    check("data-wide (넓은 화면 대응)", lambda: has("data-wide", "<html data-wide> 표시 없음"))
    check("한국어 제목", lambda: has("<title>", "title 없음"))
    check("Pretendard·Jua 폰트 지정", lambda: (has("Pretendard"), has("Jua")))
    check("iPhone 안전영역 여백", lambda: has("safe-area-inset-bottom"))
    check("뷰포트 메타 + 확대 금지", lambda: has("user-scalable=no"))
    check("외부 스크립트 없음", lambda: _no_match(html, ["<script src=\"http", "<link rel=\"stylesheet\" href=\"http"]))
    check("외부 이미지/폰트 요청 없음", lambda: _no_match(html, ["src=\"http", "url(http", "@import"]))
    check("alert/confirm/prompt 미사용", lambda: _no_match(html, ["alert(", "confirm(", "prompt("]))
    check("BGM 오디오 엘리먼트 + loop", lambda: (has("sounds/bgm.mp3"), has("loop")))
    check("첫 탭에서 오디오 잠금 해제", lambda: _has_any(html, ["unlockAudio", "unlock"]))
    check("BGM ON/OFF 토글 존재", lambda: _has_any(html, ["id=\"btn-bgm\"", "btn-bgm"]))
    check("효과음 ON/OFF 토글 존재", lambda: _has_any(html, ["id=\"btn-sfx\"", "btn-sfx"]))
    check("<audio> 기반 재생(iPhone 대응)", lambda: has("new Audio(") or has("<audio"))
    check("WebAudio 필수 의존 없음", lambda: _no_match(html, ["createOscillator", "createBufferSource"]))
    check("터치 컨트롤 버튼", lambda: (has("data-act=\"left\""), has("data-act=\"right\""), has("data-act=\"hard\"")))
    check("회전 버튼 좌/우", lambda: (has("data-act=\"rotL\""), has("data-act=\"rotR\"")))
    check("키보드 조작 지원", lambda: (has("ArrowLeft"), has("ArrowRight"), has("ArrowDown")))
    check("Z/X 회전 키", lambda: (has("'z'"), has("'x'")))
    check("스와이프/탭 조작(포인터 이벤트)", lambda: (has("pointerdown"), has("pointermove"), has("touch-action")))
    check("6×12 보드 + 숨은 줄 상수", lambda: (has("COLS = 6"), has("ROWS = 13")))
    check("연쇄 콜아웃 문구", lambda: has("연쇄"))
    check("방해뿌요 경고 표시", lambda: _has_any(html, ["방해", "ojama"]))
    check("AI 대전 모드", lambda: _has_any(html, ["AI 대전", "vs"]))
    check("4색/5색 선택", lambda: (has("4색"), has("5색")))
    check("난이도: 낙하 속도 느림/보통/빠름", lambda: (has("낙하 속도"), has('data-cmd="speed:'), has("'slow'"), has("'normal'"), has("'fast'")))
    check("난이도: AI 난이도 선택", lambda: (has("AI 난이도"), has('data-cmd="diff:'), has("'easy'"), has("'hard'")))
    check("설정 저장(localStorage: 색상·속도·난이도·방해뿌요)", lambda: _settings_saved(html))
    check("방해뿌요 ON/OFF 옵션(AI 대전·피클 대전 로비)",
          lambda: (has('data-cmd="ojama:'), has('data-bcmd="ojama:on"'), has('data-bcmd="ojama:off"')))
    check("상단 HUD 방해뿌요 규칙 배지", lambda: (has('id="ojamaChip"'), has("renderOjamaChip")))
    check("피클 대전 로비 방 규칙 선택(색상·속도·방해뿌요)",
          lambda: (has('data-bcmd="colors:'), has("'4색'"), has("'5색'"),
                   has('data-bcmd="speed:'), has("'느림'"), has("'빠름'"),
                   has('data-bcmd="ojama:on"'), has('data-bcmd="ojama:off"')))
    check("방 규칙 저장(색상·속도·방해뿌요)",
          lambda: (has("puyo.colors"), has("puyo.speed"), has("puyo.ojama")))
    check("대기 화면 방 코드 아래 규칙 줄", lambda: (has('id="btRules"'), has("이 방 규칙")))
    check("상단 HUD 규칙 한 줄(색상·속도·방해)", lambda: (has("roomRuleText"), has("liveColors"), has("liveSpeed")))
    check("결과 카드에 이 방의 규칙", lambda: (has("방이었어요"), has("같은 규칙")))
    check("방 규칙이 양쪽 게임에 적용(낙하 속도·색상 수)", lambda: (has("battleSpeed"), has("battleColors")))
    check("대기 화면 방 규칙(방해뿌요 ON/OFF) 표시", lambda: (has('id="btMode"'), has("순수 점수")))
    check("점수 어택 모드", lambda: _has_any(html, ["스코어", "score"]))
    check("localStorage 저장(최고점/설정)", lambda: has("localStorage"))
    check("파티클 코드", lambda: has("particles") or has("particle"))
    check("뿌요 눈·표정 그리기", lambda: has("paintFace") and has("eyePupil"))
    check("얼굴 스프라이트 캐시", lambda: has("faceSprite"))
    check("연결 브리지 그리기", lambda: has("bridge") or has("drawBridges"))
    check("물방울(티어드롭) 실루엣", lambda: has("puyoPath") and has("taper"))
    check("색마다 다른 표정 5종", lambda: _faces(html))
    check("밝은 하늘·구름·초원 배경", lambda: (has("--sky-1"), has("--meadow-mid"), has("cloudDrift")))
    check("밝은/어두운 모드 모두 대응", lambda: has("prefers-color-scheme: dark") and has("--card-bg"))
    check("게임오버 처리", lambda: _has_any(html, ["gameover", "게임오버", "endGame"]))
    check("9개 사운드 모두 참조", lambda: _all_sounds(html))
    check("외부 링크 최소화(링크 0개)", lambda: html.count("<a ") == 0)
    check("html 파일 크기 60KB 이상(게임 포함)", lambda: os.path.getsize(os.path.join(ROOT, "index.html")) > 60000)
    check("sounds/ 폴더에 9개 파일", lambda: _sounds_exist())

    # ---- 피클 대전 (원격 대전 · 방해뿌요) ----
    check("모드 전환: 혼자 하기 / AI 대전 / 피클 대전", lambda: (has("혼자 하기"), has("AI 대전"), has("피클 대전")))
    check("피클 대전 backend 경로(api/room/...)", lambda: (has("fetch('api/'"), has("'room/state'"), has("'room/sync'"), has("'room/create'")))
    check("방 만들기/코드로 참가/빠른 대전", lambda: (has("방 만들기"), has("방 코드"), has("빠른 대전")))
    check("동시 출발 카운트다운(3·2·1)", lambda: (has("id=\"countdown\""), has("cdNum"), has("동시에 시작")))
    check("왼쪽 위 상대 미니 보드", lambda: (has("id=\"aiCanvas\""), has("oppInfo"), has("renderOpp")))
    check("상대 점수·방해뿌요 예고", lambda: (has("id=\"oppScore\""), has("id=\"aiOjama\""), has("id=\"ojamaWarn\"")))
    check("보드 스냅샷 전송(6×13 pack)", lambda: (has("packBoard"), has("boardPack")))
    check("방해뿌요 주고받기·상쇄", lambda: (has("b.attack("), has("b.consume("), has("상쇄")))
    check("승패 확정·다시 대전", lambda: (has("다시 대전"), has("winner"), has("기권")))
    check("app.py backend 포함", lambda: os.path.exists(os.path.join(ROOT, "app.py")))
    check("app.py 가 api/load·api/room 라우트 제공", lambda: _routes())

    # ---- 오리지널 요소·조작 ----
    check("NEXT + 그 다음 2쌍 예고", lambda: (has("id=\"nextCanvas2\""), has("그 다음"), has("renderNext")))
    check("퀵턴(빠른 두 번 회전)", lambda: (has("quickTurn"), has("퀵턴"), has("lastRotAt")))
    check("착지 물컹(스쿼시)", lambda: (has("squash"), has("scaleX"), has("scaleY")))
    check("위험 X 표시", lambda: (has("drawDanger"), has("dangerNoted")))
    check("전멸 보너스 연출", lambda: (has("전멸 보너스"), has("allClear")))
    check("방해뿌요 크기별 예고 아이콘", lambda: (has("ojamaIconsHTML"), has("oj-rock"), has("oj-big"), has("oj-small")))
    check("스와이프 감도(임계값·축 고정)", lambda: (has("SWIPE_MIN"), has("SWIPE_COOLDOWN"), has("touch.axis")))


def _routes():
    with open(os.path.join(ROOT, "app.py"), encoding="utf-8") as f:
        src = f.read()
    for route in ('"/api/load"', '"/api/room/create"', '"/api/room/join"', '"/api/room/ready"',
                  '"/api/room/sync"', '"/api/room/leave"', '"/api/room/rematch"'):
        assert route in src, f"app.py 에 {route} 라우트 없음"
    assert "X-User" in src, "X-User 사용자 구분 없음"
    assert "sqlite3" in src, "SQLite 저장 없음"
    assert "clean_ojama" in src and "ojama" in src, "app.py 방해뿌요 ON/OFF 옵션 없음"
    assert "clean_speed" in src and "SPEED_CHOICES" in src, "app.py 낙하 속도 규칙 없음"
    assert "ALTER TABLE rooms ADD COLUMN speed" in src, "app.py speed 칸 마이그레이션 없음"
    assert "ALTER TABLE rooms ADD COLUMN colors" in src, "app.py colors 칸 마이그레이션 없음"


def _settings_saved(html):
    for key in ("puyo.colors", "puyo.speed", "puyo.difficulty", "puyo.ojama"):
        assert key in html, f"{key} 저장 없음"


def _faces(html):
    for key in ("brow: 'angry'", "squint: 1", "lid: 0.44", "mouth: 'smirk'", "mouth: 'open'"):
        assert key in html, f"표정 키 없음: {key}"
    assert html.count("var FACE = [") == 1, "FACE 표정표 없음"


def _no_match(html, needles):
    for n in needles:
        assert n not in html, f"'{n}' 발견"


def _has_any(html, needles):
    assert any(n in html for n in needles), f"{needles} 중 아무것도 없음"


SOUNDS = ["bgm", "rotate", "drop", "chain1", "chain2", "chain3", "chain4", "ojama", "gameover"]


def _all_sounds(html):
    # 효과음은 'sounds/' + 이름 + '.mp3' 로 동적 재생되므로 두 가지를 모두 확인
    assert "sounds/bgm.mp3" in html, "BGM 경로 없음"
    assert "'sounds/'" in html or '"sounds/"' in html, "효과음 경로 조합 없음"
    for s in SOUNDS:
        if s == "bgm":
            continue
        assert f"'{s}'" in html or f"\"{s}\"" in html, f"{s} 이름 없음"


def _sounds_exist():
    for s in SOUNDS:
        assert os.path.exists(os.path.join(ROOT, "sounds", s + ".mp3")), f"sounds/{s}.mp3 없음"


# ----------------------------------------------------------- audio checks
def ffprobe_duration(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", path],
        capture_output=True, text=True, check=True,
    )
    return float(json.loads(out.stdout)["format"]["duration"])


def dominant_freq(path):
    """가장 큰 소리가 나는 구간의 기본 주파수(대략)."""
    import numpy as np  # noqa: PLC0415

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        wav = tmp.name
    try:
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-i", path, "-ac", "1", "-ar", "44100", wav],
            check=True, capture_output=True,
        )
        import wave

        with wave.open(wav, "rb") as w:
            n = w.getnframes()
            data = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float64) / 32768.0
        # 에너지가 큰 0.15초 창
        win = int(0.15 * 44100)
        if len(data) > win:
            energy = np.convolve(data**2, np.ones(win) / win, mode="same")
            start = int(np.argmax(energy))
            seg = data[max(0, start - win // 2): start + win // 2]
        else:
            seg = data
        seg = seg * np.hanning(len(seg))
        spec = np.abs(np.fft.rfft(seg))
        freqs = np.fft.rfftfreq(len(seg), 1 / 44100)
        spec[freqs < 100] = 0
        return float(freqs[int(np.argmax(spec))])
    finally:
        os.unlink(wav)


def run_flow():
    print("\n[4/6] 피클 대전 페이지 통합 테스트 (tests/battle_flow.py)")
    path = os.path.join(ROOT, "tests", "battle_flow.py")
    proc = subprocess.run([sys.executable, path], capture_output=True, text=True, cwd=ROOT)
    output = (proc.stdout or "") + (proc.stderr or "")
    lines = [line for line in output.strip().splitlines() if line.strip()]
    shown = [line for line in lines if line.strip().startswith(("✗", "✅", "❌"))]
    for line in shown[-6:]:
        print("  " + line.strip())
    if proc.returncode == 0:
        global PASS
        count = 0
        for line in lines:
            m = re.match(r"^[✅❌] (\d+)/(\d+) 통과", line.strip())
            if m:
                count = int(m.group(1))
        PASS += count or 1
        print(f"  → {count}개 대전 흐름 점검 통과")
    else:
        FAIL.append("피클 대전 페이지 통합 테스트 실패")
        print("  ✗ tests/battle_flow.py 실패")
        print(output[-3000:])


def run_features():
    print("\n[5/6] 조작·연출 점검 (tests/page_features.py)")
    path = os.path.join(ROOT, "tests", "page_features.py")
    proc = subprocess.run([sys.executable, path], capture_output=True, text=True, cwd=ROOT)
    output = (proc.stdout or "") + (proc.stderr or "")
    lines = [line for line in output.strip().splitlines() if line.strip()]
    shown = [line for line in lines if line.strip().startswith(("✗", "✅", "❌"))]
    for line in shown[-6:]:
        print("  " + line.strip())
    if proc.returncode == 0:
        global PASS
        count = 0
        for line in lines:
            m = re.match(r"^[✅❌] (\d+)/(\d+) 통과", line.strip())
            if m:
                count = int(m.group(1))
        PASS += count or 1
        print(f"  → {count}개 조작·연출 점검 통과")
    else:
        FAIL.append("조작·연출 점검 실패")
        print("  ✗ tests/page_features.py 실패")
        print(output[-3000:])


def run_audio():
    print("\n[6/6] 사운드 파일 검사 (sounds/*.mp3)")
    sdir = os.path.join(ROOT, "sounds")

    def exists_all():
        for s in SOUNDS:
            p = os.path.join(sdir, s + ".mp3")
            assert os.path.exists(p), f"{s}.mp3 없음"
            assert os.path.getsize(p) > 2000, f"{s}.mp3 너무 작음"

    check("9개 mp3 모두 존재", exists_all)

    def bgm_len():
        d = ffprobe_duration(os.path.join(sdir, "bgm.mp3"))
        assert 16.0 <= d <= 24.5, f"BGM 길이 {d:.1f}s (16~24초 목표)"

    check("BGM 16~24초 루프", bgm_len)

    def sfx_len():
        for s in SOUNDS:
            if s == "bgm":
                continue
            d = ffprobe_duration(os.path.join(sdir, s + ".mp3"))
            assert d < 2.5, f"{s}.mp3 이 너무 김 ({d:.2f}s)"

    check("효과음은 2.5초 미만", sfx_len)

    def chain_pitch():
        freqs = [dominant_freq(os.path.join(sdir, f"chain{i}.mp3")) for i in (1, 2, 3, 4)]
        for a, b in zip(freqs, freqs[1:]):
            assert b > a * 1.03, f"연쇄음이 올라가지 않음: {[round(f) for f in freqs]}"
        return freqs

    check("chain1→4 음정이 올라간다", chain_pitch)

    def bgm_tempo():
        import numpy as np  # noqa: PLC0415
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            wav = tmp.name
        try:
            subprocess.run(
                ["ffmpeg", "-v", "error", "-y", "-i", os.path.join(sdir, "bgm.mp3"),
                 "-ac", "1", "-ar", "44100", wav],
                check=True, capture_output=True,
            )
            import wave
            with wave.open(wav, "rb") as w:
                n = w.getnframes()
                data = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float64) / 32768.0
        finally:
            os.unlink(wav)
        hop = int(0.01 * 44100)
        env = np.array([np.sqrt((data[i:i + hop] ** 2).mean()) for i in range(0, len(data) - hop, hop)])
        env = env - env.mean()
        ac = np.correlate(env, env, "full")[len(env) - 1:]
        ac = ac / ac[0]
        lo, hi = int(0.2 / 0.01), int(1.0 / 0.01)
        lag = int(np.argmax(ac[lo:hi])) + lo
        bpm = 60.0 / max(0.01, lag * 0.01)
        assert 132 <= bpm <= 148, f"BGM 비트가 {bpm:.0f} BPM (140 근처여야 함)"

    check("BGM이 140 BPM 근처", bgm_tempo)

    def mono_ok():
        for s in SOUNDS:
            p = os.path.join(sdir, s + ".mp3")
            out = subprocess.run(
                ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                 "stream=codec_name,sample_rate", "-of", "json", p],
                capture_output=True, text=True, check=True,
            )
            st = json.loads(out.stdout)["streams"][0]
            assert st["codec_name"] == "mp3", f"{s}: {st['codec_name']}"

    check("모든 파일이 mp3 코덱", mono_ok)


def run_api():
    print("\n[3/6] 피클 대전 backend API 테스트 (app.py)")
    path = os.path.join(ROOT, "tests", "test_app.py")
    proc = subprocess.run([sys.executable, path], capture_output=True, text=True, cwd=ROOT)
    output = (proc.stdout or "") + (proc.stderr or "")
    lines = [line for line in output.strip().splitlines() if line.strip()]
    for line in lines[-3:]:
        print("  " + line.strip())
    if proc.returncode == 0:
        global PASS
        count = 0
        for line in lines:
            if line.startswith("Ran "):
                count = int(line.split()[1])
        PASS += count or 1
        print(f"  → {count}개 API 테스트 통과")
    else:
        FAIL.append("app.py API 테스트 실패")
        print("  ✗ app.py API 테스트 실패")
        print(output)


def main():
    only_core = "--core" in sys.argv
    print("🟣 뿌요뿌요 테스트")
    run_core()
    if not only_core:
        run_page()
        run_api()
        run_flow()
        run_features()
        run_audio()
    total = PASS + len(FAIL)
    print(f"\n{'✅' if not FAIL else '❌'} {PASS}/{total} 통과")
    if FAIL:
        print("\n실패:")
        for f in FAIL:
            print("  -", f)
        sys.exit(1)


if __name__ == "__main__":
    main()
