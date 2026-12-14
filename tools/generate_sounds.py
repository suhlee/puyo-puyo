#!/usr/bin/env python3
"""뿌요뿌요 BGM·효과음 합성기.

외부 음원 없이 numpy 로 직접 만든 칩튠(chiptune)을 ffmpeg 로 mp3 로 인코딩한다.
- sounds/bgm.mp3      : 132 BPM, 12마디(21.8초) 이음매 없는 루프
- sounds/rotate.mp3   : 회전
- sounds/drop.mp3     : 착지
- sounds/chain1..4.mp3: 연쇄 (음이 올라간다)
- sounds/ojama.mp3    : 방해뿌요 경고
- sounds/gameover.mp3 : 게임오버

사용법: python3 tools/generate_sounds.py
"""
from __future__ import annotations

import os
import subprocess
import tempfile

import numpy as np

SR = 44100
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sounds")
rng = np.random.default_rng(20261214)


# ------------------------------------------------------------------ helpers
def midi(n: float) -> float:
    return 440.0 * 2 ** ((n - 69) / 12)


def env(n: int, a: float, d: float, s: float, r: float, sr: int = SR) -> np.ndarray:
    """ADSR 엔벨로프. n 은 어택~릴리스 전까지 길이."""
    t = np.arange(n) / sr
    e = np.ones(n)
    ai = max(1, int(a * sr))
    di = max(1, int(d * sr))
    e[:ai] = np.linspace(0, 1, ai)
    if ai < n:
        end = min(n, ai + di)
        e[ai:end] = np.linspace(1, s, end - ai)
        e[end:] = s
    ri = max(1, int(r * sr))
    release = np.linspace(e[-1] if n else s, 0, ri) ** 1.5
    return e, release


def wave(kind: str, phase: np.ndarray, duty: float = 0.5) -> np.ndarray:
    frac = np.mod(phase / (2 * np.pi), 1.0)
    if kind == "square":
        return np.where(frac < duty, 1.0, -1.0)
    if kind == "pulse":
        # 모서리를 살짝만 다듬어(고정 4샘플) 칩튠의 밝기를 유지한다
        raw = np.where(frac < duty, 1.0, -1.0)
        kernel = np.ones(4) / 4
        return np.convolve(raw, kernel, mode="same")
    if kind == "triangle":
        return 2 * np.abs(2 * frac - 1) - 1
    if kind == "saw":
        return 2 * frac - 1
    if kind == "sine":
        return np.sin(phase)
    raise ValueError(kind)


def tone(
    buf: np.ndarray,
    start: float,
    dur: float,
    freq: float,
    kind: str = "pulse",
    vol: float = 0.2,
    duty: float = 0.25,
    attack: float = 0.004,
    decay: float = 0.08,
    sustain: float = 0.65,
    release: float = 0.06,
    vib_rate: float = 0.0,
    vib_depth: float = 0.0,
    detune: float = 0.0,
    sweep_to: float | None = None,
) -> None:
    """한 음을 버퍼에 더한다. start/dur 는 초. 버퍼 밖으로 나가도 된다(루프 접기용)."""
    n = int(dur * SR)
    if n <= 0:
        return
    rel_n = int(release * SR)
    t = np.arange(n) / SR
    if sweep_to is not None:
        f = np.geomspace(freq, sweep_to, n)
    else:
        f = np.full(n, float(freq))
    if vib_depth:
        f = f * (1 + vib_depth * np.sin(2 * np.pi * vib_rate * t + 0.7))
    if detune:
        f = f * 2 ** (detune / 1200)
    phase = 2 * np.pi * np.cumsum(f) / SR
    sig = wave(kind, phase, duty)
    e, release_env = env(n, attack, decay, sustain, release)
    sig = sig * e
    sig = np.concatenate([sig, sig[-1] * release_env])[: n + rel_n]
    sig = sig * vol
    i0 = int(start * SR)
    i1 = min(len(buf), i0 + len(sig))
    if i1 <= 0:
        return
    s0 = max(0, -i0)
    buf[max(0, i0): i1] += sig[s0: s0 + (i1 - max(0, i0))]


def kick(buf, start, vol=0.5):
    dur = 0.13
    n = int(dur * SR)
    t = np.arange(n) / SR
    f = 130 * np.exp(-t * 26) + 42
    phase = 2 * np.pi * np.cumsum(f) / SR
    sig = np.sin(phase) * np.exp(-t * 22) * vol
    place(buf, start, sig)


def snare(buf, start, vol=0.16):
    dur = 0.11
    n = int(dur * SR)
    t = np.arange(n) / SR
    noise = rng.normal(0, 1, n)
    noise = np.diff(np.concatenate([[0], noise]))  # 하이패스 느낌
    body = np.sin(2 * np.pi * 190 * t) * 0.5
    sig = (noise * 0.8 + body) * np.exp(-t * 38) * vol
    place(buf, start, sig)


def hat(buf, start, vol=0.055, dur=0.035):
    n = int(dur * SR)
    t = np.arange(n) / SR
    noise = rng.normal(0, 1, n)
    hp = np.diff(np.concatenate([[0], noise]))
    hp = np.diff(np.concatenate([[0], hp]))
    place(buf, start, hp * np.exp(-t * 90) * vol)


def place(buf, start, sig):
    i0 = int(start * SR)
    i1 = min(len(buf), i0 + len(sig))
    if i1 <= 0:
        return
    s0 = max(0, -i0)
    buf[max(0, i0): i1] += sig[s0: s0 + (i1 - max(0, i0))]


def bell(buf, start, freq, vol=0.22, dur=0.5):
    n = int(dur * SR)
    t = np.arange(n) / SR
    sig = (
        np.sin(2 * np.pi * freq * t) * 0.7
        + np.sin(2 * np.pi * freq * 2.01 * t) * 0.2
        + np.sin(2 * np.pi * freq * 3.02 * t) * 0.08
    )
    env_ = np.exp(-t * (3.2 / dur * 0.5)) * np.minimum(1, t * 400)
    place(buf, start, sig * env_ * vol)


def noise_sweep(buf, start, dur, f0=400, f1=4000, vol=0.1):
    n = int(dur * SR)
    noise = rng.normal(0, 1, n)
    # 간단한 시간 변화 하이패스 근사: 미분 강도를 서서히
    k = np.linspace(1, 6, n)
    sig = np.zeros(n)
    acc = 0.0
    prev = 0.0
    for i in range(n):
        acc = acc + 0.02 * k[i] * (noise[i] - prev)
        prev = noise[i]
        sig[i] = acc
    t = np.arange(n) / SR
    place(buf, start, sig * np.exp(-t * (3 / dur)) * vol)


def swell(buf, center, dur=0.5, vol=0.12):
    """가우시안 창 노이즈 — 루프 경계를 자연스럽게 잇는 심벌 스웰."""
    n = int(dur * SR)
    t = (np.arange(n) / SR - dur / 2) / (dur / 4)
    win = np.exp(-(t ** 2))
    noise = rng.normal(0, 1, n)
    hp = np.diff(np.concatenate([[0.0], noise]))
    place(buf, center - dur / 2, hp * win * vol)


def normalize(buf, peak_db=-2.5):
    peak = np.max(np.abs(buf))
    if peak <= 1e-9:
        return buf
    target = 10 ** (peak_db / 20)
    return buf / peak * target


def soft_clip(buf, drive=1.2):
    return np.tanh(buf * drive) / np.tanh(drive)


def save_mp3(sig: np.ndarray, name: str, bitrate="128k"):
    os.makedirs(OUT, exist_ok=True)
    data = np.clip(sig, -1, 1)
    pcm = (data * 32767).astype(np.int16)
    stereo = np.stack([pcm, pcm], axis=1).reshape(-1)
    wav_path = os.path.join(tempfile.gettempdir(), name + ".wav")
    import wave as wavelib

    with wavelib.open(wav_path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(stereo.tobytes())
    mp3_path = os.path.join(OUT, name + ".mp3")
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-i", wav_path, "-codec:a", "libmp3lame",
         "-b:a", bitrate, "-ar", str(SR), mp3_path],
        check=True,
    )
    os.unlink(wav_path)
    print(f"  ✔ sounds/{name}.mp3  ({os.path.getsize(mp3_path)/1024:.1f} KB)")


# ---------------------------------------------------------------------- BGM
BPM = 132
BEAT = 60 / BPM
BAR = BEAT * 4
SLOT = BEAT / 2  # 8분음표
BARS = 12
LOOP_LEN = BAR * BARS  # 21.818s

CHORDS = [
    (60, [60, 64, 67]),  # C
    (57, [57, 60, 64]),  # Am
    (53, [53, 57, 60]),  # F
    (55, [55, 59, 62]),  # G
]

# (마디, 8분음표 슬롯, 길이(슬롯), midi)
MELODY = [
    # 1
    (0, 0, 1, 67), (0, 1, 1, 67), (0, 2, 1, 72), (0, 3, 1, 72),
    (0, 4, 1, 74), (0, 5, 1, 72), (0, 6, 1, 71), (0, 7, 1, 67),
    # 2
    (1, 0, 1, 69), (1, 1, 1, 69), (1, 2, 1, 72), (1, 3, 1, 72),
    (1, 4, 1, 76), (1, 5, 1, 74), (1, 6, 1, 72), (1, 7, 1, 69),
    # 3
    (2, 0, 1, 65), (2, 1, 1, 65), (2, 2, 1, 69), (2, 3, 1, 72),
    (2, 4, 1, 72), (2, 5, 1, 69), (2, 6, 1, 65), (2, 7, 1, 69),
    # 4
    (3, 0, 1, 67), (3, 1, 1, 67), (3, 2, 1, 71), (3, 3, 1, 74),
    (3, 4, 1, 74), (3, 5, 1, 71), (3, 6, 1, 67), (3, 7, 1, 71),
    # 5
    (4, 0, 1, 79), (4, 1, 1, 79), (4, 2, 1, 76), (4, 3, 1, 72),
    (4, 4, 1, 74), (4, 5, 1, 76), (4, 6, 1, 74), (4, 7, 1, 72),
    # 6
    (5, 0, 1, 81), (5, 1, 1, 81), (5, 2, 1, 76), (5, 3, 1, 72),
    (5, 4, 1, 76), (5, 5, 1, 74), (5, 6, 1, 72), (5, 7, 1, 69),
    # 7
    (6, 0, 1, 77), (6, 1, 1, 76), (6, 2, 1, 77), (6, 3, 1, 81),
    (6, 4, 1, 79), (6, 5, 1, 77), (6, 6, 1, 76), (6, 7, 1, 72),
    # 8
    (7, 0, 1, 74), (7, 1, 1, 76), (7, 2, 1, 79), (7, 3, 1, 81),
    (7, 4, 1, 79), (7, 5, 1, 76), (7, 6, 1, 74), (7, 7, 1, 71),
    # 9
    (8, 0, 1, 76), (8, 1, 1, 74), (8, 2, 1, 72), (8, 3, 1, 74),
    (8, 4, 1, 76), (8, 5, 1, 79), (8, 6, 1, 81), (8, 7, 1, 79),
    # 10
    (9, 0, 1, 76), (9, 1, 1, 74), (9, 2, 2, 72), (9, 4, 2, 71),
    # 11
    (10, 0, 1, 69), (10, 1, 1, 72), (10, 2, 1, 77), (10, 3, 1, 81),
    (10, 4, 1, 79), (10, 5, 1, 77), (10, 6, 1, 76), (10, 7, 1, 74),
    # 12
    (11, 0, 1, 74), (11, 1, 1, 76), (11, 2, 1, 74), (11, 3, 1, 71),
    (11, 4, 2, 67), (11, 6, 2, 71),
]


def build_bgm() -> np.ndarray:
    total = LOOP_LEN + 2.0
    n = int(total * SR)
    lead = np.zeros(n)
    harm = np.zeros(n)
    bass = np.zeros(n)
    drums = np.zeros(n)
    bells = np.zeros(n)

    # 리드 멜로디 (펄스파 + 살짝 디튠된 두 번째 성부)
    for bar, slot, length, note in MELODY:
        start = bar * BAR + slot * SLOT
        dur = length * SLOT * 0.92
        f = midi(note)
        tone(lead, start, dur, f, "pulse", vol=0.34, duty=0.32,
             attack=0.004, decay=0.09, sustain=0.62, release=0.05,
             vib_rate=5.2, vib_depth=0.004)
        tone(lead, start, dur, f, "pulse", vol=0.11, duty=0.5,
             attack=0.004, decay=0.09, sustain=0.55, release=0.05, detune=7)

    # 화음 아르페지오 (16분음표)
    for bar in range(BARS):
        root, tones = CHORDS[bar % 4]
        base = bar * BAR
        pattern = [tones[0], tones[1], tones[2], tones[1]]
        for i in range(16):
            note = pattern[i % 4] + 12
            if i % 4 == 3:
                note = pattern[2] + 12
            start = base + i * (SLOT / 2)
            tone(harm, start, SLOT / 2 * 0.7, midi(note), "triangle",
                 vol=0.085 if i % 2 == 0 else 0.06,
                 attack=0.003, decay=0.05, sustain=0.35, release=0.03)

    # 베이스 (옴파)
    for bar in range(BARS):
        root, _ = CHORDS[bar % 4]
        root -= 24
        base = bar * BAR
        for beat in range(4):
            note = root if beat % 2 == 0 else root + 7
            tone(bass, base + beat * BEAT, BEAT * 0.8, midi(note), "pulse",
                 vol=0.22, duty=0.5, attack=0.004, decay=0.07, sustain=0.5, release=0.04)

    # 드럼
    for bar in range(BARS):
        base = bar * BAR
        for beat in range(4):
            if beat in (0, 2):
                kick(drums, base + beat * BEAT, 0.48 if beat == 0 else 0.38)
            if beat in (1, 3):
                snare(drums, base + beat * BEAT, 0.17)
            hat(drums, base + beat * BEAT + BEAT / 2, 0.055)
            if beat in (1, 3):
                hat(drums, base + beat * BEAT, 0.035)
    # 마지막 마디 끝에 드럼 필 → 루프 처음으로 이어진다
    fill = (BARS - 1) * BAR
    for i, off in enumerate([BEAT * 2.5, BEAT * 2.75, BEAT * 3, BEAT * 3.25, BEAT * 3.5, BEAT * 3.75]):
        snare(drums, fill + off, 0.07 + i * 0.022)

    # 루프 경계를 덮는 패드(꼬리가 앞부분으로 접혀 이음매가 들리지 않는다)
    root, _ = CHORDS[(BARS - 1) % 4]
    for note in (root - 12, root, root + 7):
        tone(harm, (BARS - 1) * BAR + BAR - BEAT, BEAT * 1.6, midi(note), "triangle",
             vol=0.07, attack=0.03, decay=0.2, sustain=0.5, release=0.5)
    # 루프 경계를 덮는 심벌 스웰(뒷부분이 접혀 첫 박자에 자연스럽게 깔린다)
    swell(drums, LOOP_LEN, dur=0.6, vol=0.11)

    # 4마디마다 반짝이는 벨 (루프 경계에도 살짝)
    for bar in (1, 3, 5, 7, 9, 11):
        root, tones = CHORDS[bar % 4]
        for i, note in enumerate([tones[2] + 24, tones[1] + 24, tones[0] + 24]):
            bell(bells, bar * BAR + i * SLOT / 2, midi(note), vol=0.07, dur=0.35)

    mix = lead * 1.0 + harm * 1.0 + bass * 0.9 + drums * 0.85 + bells * 0.9
    mix = soft_clip(mix, 1.15)

    # 이음매 없는 루프: 꼬리를 앞부분에 접어 넣는다
    loop_n = int(LOOP_LEN * SR)
    head = mix[:loop_n].copy()
    tail = mix[loop_n:]
    head[: len(tail)] += tail
    head = normalize(head, -5.0)
    # 이음매 점검(인코딩 전): 마지막 샘플과 첫 샘플의 이어진 정도
    seam = float(np.abs(head[0] - head[-1]))
    local = float(np.abs(np.diff(head)).mean())
    print(f"  BGM 이음매: 샘플 차이 {seam:.4f} / 평균 인접 차이 {local:.4f}")
    return head


# ---------------------------------------------------------------------- SFX
def sfx_rotate() -> np.ndarray:
    n = int(0.085 * SR)
    buf = np.zeros(n)
    tone(buf, 0, 0.045, 760, "pulse", vol=0.32, duty=0.25, attack=0.001,
         decay=0.02, sustain=0.4, release=0.02, sweep_to=1180)
    tone(buf, 0.03, 0.04, 1180, "pulse", vol=0.18, duty=0.5, attack=0.001,
         decay=0.02, sustain=0.2, release=0.02)
    return normalize(soft_clip(buf, 1.1), -3)


def sfx_drop() -> np.ndarray:
    n = int(0.22 * SR)
    buf = np.zeros(n)
    tone(buf, 0, 0.12, 240, "sine", vol=0.5, attack=0.001, decay=0.05,
         sustain=0.25, release=0.06, sweep_to=80)
    noise = rng.normal(0, 1, int(0.04 * SR)) * np.linspace(1, 0, int(0.04 * SR)) * 0.12
    place(buf, 0, noise)
    return normalize(soft_clip(buf, 1.1), -3.5)


def sfx_chain(level: int) -> np.ndarray:
    """level 1..4: 올라가는 아르페지오 + 마지막 반짝임(음이 높아진다)."""
    roots = [72, 76, 79, 84]        # C5, E5, G5, C6
    top = [88, 91, 96, 100]         # E6, G6, C7, E7
    n_notes = 3 + level
    dur = 0.055
    total = 0.42 + level * 0.08
    n = int((total + 0.5) * SR)
    buf = np.zeros(n)
    base = roots[level - 1]
    scale = [0, 4, 7, 12, 16, 19, 24]
    for i in range(n_notes):
        note = base + scale[i % len(scale)]
        tone(buf, i * dur, dur * 0.85, midi(note), "pulse", vol=0.26,
             duty=0.3, attack=0.002, decay=0.03, sustain=0.5, release=0.04)
    # 마지막 반짝임(가장 큰 소리 → 음정이 확실히 올라간다)
    bell(buf, n_notes * dur, midi(top[level - 1]), vol=0.55, dur=0.45)
    bell(buf, n_notes * dur, midi(top[level - 1] - 5), vol=0.18, dur=0.4)
    noise_sweep(buf, 0, 0.18, vol=0.05)
    return normalize(soft_clip(buf, 1.15), -2.5)


def sfx_ojama() -> np.ndarray:
    n = int(0.6 * SR)
    buf = np.zeros(n)
    # 경고: 낮게 흔들리는 버즈 두 번
    for i, start in enumerate([0.0, 0.22]):
        tone(buf, start, 0.15, 190 - i * 20, "saw", vol=0.22,
             attack=0.005, decay=0.04, sustain=0.7, release=0.03,
             vib_rate=11, vib_depth=0.03, sweep_to=150)
    tone(buf, 0.22, 0.16, 110, "sine", vol=0.35, attack=0.002, decay=0.05,
         sustain=0.2, release=0.08, sweep_to=60)
    noise_sweep(buf, 0.2, 0.25, vol=0.12)
    return normalize(soft_clip(buf, 1.1), -3)


def sfx_gameover() -> np.ndarray:
    n = int(2.2 * SR)
    buf = np.zeros(n)
    notes = [(0.0, 0.30, 72), (0.28, 0.30, 67), (0.56, 0.30, 64), (0.84, 0.30, 60), (1.14, 0.9, 55)]
    for start, dur, note in notes:
        tone(buf, start, dur, midi(note), "triangle", vol=0.30, attack=0.01,
             decay=0.12, sustain=0.5, release=0.12, vib_rate=4.5, vib_depth=0.006)
        tone(buf, start, dur, midi(note - 12), "pulse", vol=0.10, duty=0.5,
             attack=0.01, decay=0.12, sustain=0.4, release=0.12)
    # 마지막 여운
    bell(buf, 1.14, midi(79), vol=0.08, dur=0.9)
    return normalize(soft_clip(buf, 1.05), -3.5)


def sfx_levelup() -> np.ndarray:
    """보너스: 단계 상승(사용하지 않아도 파일은 만들지 않는다)."""
    n = int(0.5 * SR)
    buf = np.zeros(n)
    for i, note in enumerate([72, 76, 79, 84]):
        tone(buf, i * 0.06, 0.12, midi(note), "pulse", vol=0.2, duty=0.25,
             attack=0.002, decay=0.04, sustain=0.4, release=0.05)
    return normalize(buf, -3)


def main():
    print("🟣 뿌요뿌요 사운드 생성")
    save_mp3(build_bgm(), "bgm", bitrate="128k")
    save_mp3(sfx_rotate(), "rotate")
    save_mp3(sfx_drop(), "drop")
    for lv in (1, 2, 3, 4):
        save_mp3(sfx_chain(lv), f"chain{lv}")
    save_mp3(sfx_ojama(), "ojama")
    save_mp3(sfx_gameover(), "gameover")
    print(f"  BGM 길이: {LOOP_LEN:.2f}s (132 BPM · {BARS}마디)")


if __name__ == "__main__":
    main()
