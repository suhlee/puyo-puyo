#!/usr/bin/env python3
"""뿌요뿌요 BGM·효과음 합성기.

외부 음원 없이 numpy 로 직접 만든 칩튠(chiptune)을 ffmpeg 로 mp3 로 인코딩한다.
- sounds/bgm.mp3      : 140 BPM, 12마디(20.6초) FM+칩튠 아케이드 루프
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


def soften(buf: np.ndarray, taps: int = 3) -> np.ndarray:
    """아주 부드러운 로우패스 — 칩튠의 윗대역 찌르는 소리를 조금 눅인다."""
    if taps <= 1:
        return buf
    k = np.ones(taps) / taps
    return np.convolve(buf, k, mode="same")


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
# 16비트 아케이드 느낌: FM 사인(2 오퍼레이터) 리드 + 펄스 아르페지오 + 통통 튀는 베이스 + 드럼
BPM = 140
BEAT = 60 / BPM
BAR = BEAT * 4
SLOT = BEAT / 2  # 8분음표
BARS = 12
LOOP_LEN = BAR * BARS  # 20.57s

CHORDS = [
    (60, [60, 64, 67]),  # C
    (55, [55, 59, 62]),  # G
    (57, [57, 60, 64]),  # Am
    (53, [53, 57, 60]),  # F
]
PROGRESSION = [0, 1, 2, 3, 0, 1, 2, 3, 3, 1, 0, 0]

# (마디, 8분음표 슬롯, 길이(슬롯), midi) — 4분의 4박, 한 마디에 8슬롯
MELODY = [
    # 1 C
    (0, 0, 1, 76), (0, 1, 1, 79), (0, 2, 1, 84), (0, 3, 1, 79),
    (0, 4, 2, 81), (0, 6, 1, 79), (0, 7, 1, 76),
    # 2 G
    (1, 0, 1, 74), (1, 1, 1, 79), (1, 2, 1, 83), (1, 3, 1, 79),
    (1, 4, 2, 86), (1, 6, 1, 83), (1, 7, 1, 79),
    # 3 Am
    (2, 0, 1, 76), (2, 1, 1, 81), (2, 2, 1, 84), (2, 3, 1, 81),
    (2, 4, 1, 79), (2, 5, 1, 81), (2, 6, 2, 84),
    # 4 F
    (3, 0, 1, 77), (3, 1, 1, 81), (3, 2, 1, 84), (3, 3, 1, 81),
    (3, 4, 2, 79), (3, 6, 1, 77), (3, 7, 1, 74),
    # 5 C
    (4, 0, 1, 76), (4, 1, 1, 79), (4, 2, 1, 84), (4, 3, 1, 79),
    (4, 4, 1, 81), (4, 5, 1, 84), (4, 6, 2, 88),
    # 6 G
    (5, 0, 1, 86), (5, 1, 1, 83), (5, 2, 1, 79), (5, 3, 1, 83),
    (5, 4, 2, 86), (5, 6, 1, 88), (5, 7, 1, 86),
    # 7 Am
    (6, 0, 1, 84), (6, 1, 1, 81), (6, 2, 1, 79), (6, 3, 1, 81),
    (6, 4, 4, 84),
    # 8 F
    (7, 0, 1, 81), (7, 1, 1, 79), (7, 2, 1, 77), (7, 3, 1, 74),
    (7, 4, 4, 79),
    # 9 F
    (8, 0, 1, 77), (8, 1, 1, 81), (8, 2, 1, 84), (8, 3, 1, 86),
    (8, 4, 1, 84), (8, 5, 1, 81), (8, 6, 1, 79), (8, 7, 1, 77),
    # 10 G
    (9, 0, 1, 79), (9, 1, 1, 83), (9, 2, 1, 86), (9, 3, 1, 88),
    (9, 4, 1, 86), (9, 5, 1, 83), (9, 6, 1, 79), (9, 7, 1, 74),
    # 11 C
    (10, 0, 1, 76), (10, 1, 1, 79), (10, 2, 1, 84), (10, 3, 1, 88),
    (10, 4, 1, 84), (10, 5, 1, 79), (10, 6, 1, 76), (10, 7, 1, 72),
    # 12 C (다음 마디 첫 박으로 이어진다)
    (11, 0, 1, 74), (11, 1, 1, 76), (11, 2, 1, 79), (11, 3, 1, 83),
    (11, 4, 4, 84),
]


def fm(
    buf: np.ndarray,
    start: float,
    dur: float,
    freq: float,
    ratio: float = 2.0,
    index: float = 2.6,
    vol: float = 0.28,
    attack: float = 0.004,
    decay: float = 0.12,
    sustain: float = 0.55,
    release: float = 0.08,
    mod_decay: float = 5.5,
    vib_rate: float = 0.0,
    vib_depth: float = 0.0,
    detune: float = 0.0,
) -> None:
    """2 오퍼레이터 FM(사인 캐리어 + 사인 모듈레이터) — 16비트 FM 음색."""
    n = int(dur * SR)
    if n <= 0:
        return
    t = np.arange(n) / SR
    f = np.full(n, float(freq))
    if vib_depth:
        f = f * (1 + vib_depth * np.sin(2 * np.pi * vib_rate * t + 0.7))
    if detune:
        f = f * 2 ** (detune / 1200)
    phase = 2 * np.pi * np.cumsum(f) / SR
    mod = np.sin(ratio * phase) * index * np.exp(-t * mod_decay)
    sig = np.sin(phase + mod)
    e, rel_env = env(n, attack, decay, sustain, release)
    sig = sig * e
    sig = np.concatenate([sig, sig[-1] * rel_env])[: n + int(release * SR)]
    place(buf, start, sig * vol)


def bubble(buf: np.ndarray, start: float, freq: float = 300, vol: float = 0.3, dur: float = 0.085) -> None:
    """물방울 '블룹' — 위에서 아래로 빠르게 떨어지는 음정 + 짧은 튀는 소리."""
    n = int(dur * SR)
    t = np.arange(n) / SR
    f = freq * (1.0 + 1.7 * np.exp(-t * 62))
    phase = 2 * np.pi * np.cumsum(f) / SR
    body = np.sin(phase) + 0.10 * np.sign(np.sin(phase))
    sig = body * np.exp(-t * (4.6 / dur * 0.5)) * np.minimum(1, t * 900)
    click = rng.normal(0, 1, n) * np.exp(-t * 260) * 0.11
    place(buf, start, (sig + click) * vol)


def build_bgm() -> np.ndarray:
    total = LOOP_LEN + 2.0
    n = int(total * SR)
    lead = np.zeros(n)
    harm = np.zeros(n)
    bass = np.zeros(n)
    drums = np.zeros(n)
    bells = np.zeros(n)

    # 리드 — FM 종(bell-like) 계열 + 펄스 보강. 한 음이 또렷하게 들리도록 짧게 끊는다
    for bar, slot, length, note in MELODY:
        start = bar * BAR + slot * SLOT
        dur = length * SLOT * 0.9
        f = midi(note)
        fm(lead, start, dur, f, ratio=2.0, index=1.9, vol=0.30,
           attack=0.003, decay=0.10, sustain=0.55, release=0.05, mod_decay=6.5,
           vib_rate=5.6, vib_depth=0.0038)
        # 같은 음을 살짝 디튠한 펄스로 겹쳐 칩튠의 밝기를 더한다
        tone(lead, start, dur, f, "pulse", vol=0.10, duty=0.25,
             attack=0.003, decay=0.09, sustain=0.45, release=0.05, detune=6)

    # 화음 아르페지오 (16분음표) — 마디를 굴러가는 느낌
    for bar in range(BARS):
        root, tones = CHORDS[PROGRESSION[bar]]
        base = bar * BAR
        pattern = [tones[0], tones[1], tones[2], tones[1]]
        for i in range(16):
            note = pattern[i % 4] + 12
            if i % 4 == 3:
                note = pattern[2] + 12
            start = base + i * (SLOT / 2)
            tone(harm, start, SLOT / 2 * 0.72, midi(note), "pulse",
                 vol=0.062 if i % 2 == 0 else 0.042, duty=0.18,
                 attack=0.002, decay=0.045, sustain=0.3, release=0.03)

    # 베이스 — 8분음표로 통통 튀고 두 번째 박마다 옥타브를 올린다
    for bar in range(BARS):
        root = CHORDS[PROGRESSION[bar]][0] - 24
        base = bar * BAR
        for slot in range(8):
            note = root if slot % 4 < 2 else root + 12
            if slot == 7:
                note = root + 7
            tone(bass, base + slot * SLOT, SLOT * 0.78, midi(note), "pulse",
                 vol=0.19, duty=0.5, attack=0.003, decay=0.06, sustain=0.45, release=0.03)

    # 드럼 — 4분의 4박 아케이드 비트
    for bar in range(BARS):
        base = bar * BAR
        for beat in range(4):
            if beat in (0, 2):
                kick(drums, base + beat * BEAT, 0.5 if beat == 0 else 0.4)
            if beat in (1, 3):
                snare(drums, base + beat * BEAT, 0.18)
            hat(drums, base + beat * BEAT + BEAT / 2, 0.05)
            if beat in (1, 3, 2):
                hat(drums, base + beat * BEAT, 0.034)
    # 필: 4마디·8마디 끝, 그리고 루프로 넘어가는 마지막 마디
    for bar in (3, 7):
        for i, off in enumerate([BEAT * 3.25, BEAT * 3.5, BEAT * 3.75]):
            snare(drums, bar * BAR + off, 0.07 + i * 0.02)
    for i, off in enumerate([BEAT * 2.5, BEAT * 2.75, BEAT * 3, BEAT * 3.25, BEAT * 3.5, BEAT * 3.75]):
        snare(drums, (BARS - 1) * BAR + off, 0.06 + i * 0.024)

    # 4마디마다 반짝이는 벨 (FM 종소리)
    for bar in (1, 3, 5, 7, 9, 11):
        root, tones = CHORDS[PROGRESSION[bar]]
        for i, note in enumerate([tones[2] + 24, tones[1] + 24, tones[0] + 24]):
            fm(bells, bar * BAR + i * SLOT / 2, 0.30, midi(note),
               ratio=3.5, index=3.2, vol=0.062, attack=0.002, decay=0.2,
               sustain=0.0, release=0.12, mod_decay=9)

    mix = lead * 1.0 + harm * 1.0 + bass * 1.05 + drums * 0.9 + bells * 1.0
    mix = soften(soft_clip(mix, 1.2), 3)

    # 이음매 없는 루프: 곡 끝의 꼬리를 앞부분에 접어 넣는다
    loop_n = int(LOOP_LEN * SR)
    head = mix[:loop_n].copy()
    tail = mix[loop_n:]
    head[: len(tail)] += tail
    head = normalize(head, -5.0)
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
    """터지는 맛: 통통 튀는 물방울 팝 몇 번 → 올라가는 차임 아르페지오 → 반짝이는 마무리.
    단계가 올라갈수록 팝과 차임의 음이 높아진다."""
    base = [72, 76, 79, 84][level - 1]          # 팝 기준음 (C5·E5·G5·C6)
    top = [88, 91, 96, 100][level - 1]          # 마지막 종소리 (E6·G6·C7·E7)
    pops = 2 + level
    gap = 0.062
    total = 0.46 + level * 0.07
    n = int((total + 0.6) * SR)
    buf = np.zeros(n)

    # 1) 물방울 팝 — 위로 올라가며 터진다
    for i in range(pops):
        note = base + [0, 4, 7, 12, 16, 19, 24][i % 7]
        bubble(buf, i * gap, freq=midi(note) * 0.9, vol=0.30 - i * 0.012, dur=0.075)
        # 팝 뒤에 짧은 FM '톡'
        fm(buf, i * gap + 0.006, 0.055, midi(note + 12), ratio=2.0, index=1.5,
           vol=0.13, attack=0.001, decay=0.03, sustain=0.2, release=0.03, mod_decay=12)

    # 2) 올라가는 차임 아르페지오
    chime_start = pops * gap
    scale = [0, 4, 7, 12, 16]
    for i in range(4):
        note = base + 12 + scale[i]
        fm(buf, chime_start + i * 0.058, 0.22, midi(note), ratio=3.5, index=1.9,
           vol=0.20, attack=0.002, decay=0.16, sustain=0.0, release=0.10, mod_decay=8)

    # 3) 마무리 종소리 — 이 소리가 가장 크다(단계별 음정 확인 기준)
    end = chime_start + 4 * 0.058
    fm(buf, end, 0.55, midi(top), ratio=2.0, index=1.7,
       vol=0.62, attack=0.002, decay=0.28, sustain=0.0, release=0.20, mod_decay=5)
    fm(buf, end, 0.45, midi(top + 12), ratio=2.0, index=1.2,
       vol=0.16, attack=0.002, decay=0.25, sustain=0.0, release=0.16, mod_decay=7)
    bell(buf, end, midi(top - 5), vol=0.16, dur=0.4)
    noise_sweep(buf, 0, 0.14, vol=0.045)
    return normalize(soften(soft_clip(buf, 1.15), 3), -2.5)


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
    print(f"  BGM 길이: {LOOP_LEN:.2f}s ({BPM} BPM · {BARS}마디)")


if __name__ == "__main__":
    main()
