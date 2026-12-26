# -*- coding: utf-8 -*-
"""TikTok動画のBGMをプログラムで作る(既存の曲・音源は使わない。毎回まったく同じ曲になる)。
変ロ短調・118BPM。静かな前奏(8小節) → ビートの入る本編(8小節ずつ繰り返し) → 静かな締め(8小節)。"""
import math, wave
import numpy as np

SR = 44100
BEAT = 60.0 / 118
BAR = 4 * BEAT
PART = 8 * BAR                                   # 8小節 = 約16秒
# B♭m - G♭ - D♭ - A♭ (ベース音, 和音の音)
CHORDS = [(34, [58, 61, 65]), (30, [58, 61, 66]), (37, [56, 61, 65]), (32, [56, 60, 63])]
# メロディー(8小節・8分音符で8つずつ・0は休み)
MELODY = [[77, 0, 0, 73, 0, 75, 77, 0], [78, 0, 77, 0, 73, 0, 0, 0], [80, 0, 0, 77, 0, 73, 75, 0], [75, 0, 72, 0, 68, 0, 70, 72],
          [77, 0, 0, 73, 0, 75, 77, 0], [82, 0, 80, 0, 78, 0, 77, 0], [73, 0, 75, 77, 0, 0, 80, 0], [75, 0, 72, 0, 70, 0, 0, 0]]
rng = np.random.default_rng(11)


def freq(n):
    return 440.0 * 2 ** ((n - 69) / 12)


def tone(n, sec, harm, attack, decay, release=0.04, detune=0.0):
    t = np.arange(int(sec * SR)) / SR
    x = sum(a * (np.sin(2 * np.pi * freq(n) * (1 + detune) * k * t) + np.sin(2 * np.pi * freq(n) * (1 - detune) * k * t)) / 2 for k, a in harm)
    return x * np.minimum(1, t / attack) * np.exp(-t / decay) * np.clip((sec - t) / release, 0, 1)


def noise(sec, decay, sharp=1):
    t = np.arange(int(sec * SR)) / SR
    x = rng.standard_normal(len(t) + sharp)
    for _ in range(sharp):
        x = np.diff(x)
    return x * np.exp(-t / decay)


def part(kind):
    """kind = 'intro' / 'main' / 'outro'。長さは8小節+余韻"""
    n = int((PART + 1.5) * SR)
    soft, drum = np.zeros(n), np.zeros(n)

    def add(buf, beat, sig, vol):
        i = int(beat * BEAT * SR)
        buf[i:i + len(sig)] += sig[:n - i] * vol

    for bar in range(8):
        root, notes = CHORDS[bar % 4]
        b = bar * 4
        for m in notes:                                      # 広がる和音
            add(soft, b, tone(m, BAR + 0.5, [(1, 1), (2, .4), (3, .18), (4, .08)], 0.18, 5.0, 0.5, 0.003), 0.055)
        for k in range(8):                                   # きらきらした分散和音
            add(soft, b + k * 0.5, tone(notes[[0, 2, 1, 2][k % 4]] + 12, 0.3, [(1, 1), (2, .3), (5, .08)], 0.003, 0.09), 0.05)
        if kind == "main":
            for k in range(4):                               # 4つ打ちのキック
                t = np.arange(int(0.28 * SR)) / SR
                add(drum, b + k, np.sin(2 * np.pi * (46 * t + 100 * 0.035 * (1 - np.exp(-t / 0.035)))) * np.exp(-t / 0.11), 0.55)
                add(drum, b + k + 0.5, noise(0.12, 0.03, 2), 0.035)
                add(drum, b + k + 0.25, noise(0.04, 0.008, 2), 0.015)
            for k in (1, 3):
                add(drum, b + k, noise(0.2, 0.05), 0.10)
            for k in (0.5, 1.5, 2.5, 3.25, 3.5):             # 裏で弾むベース
                add(soft, b + k, tone(root + 12 if k == 3.25 else root, 0.45 * BEAT, [(1, 1), (2, .45), (3, .2)], 0.006, 0.35), 0.30)
            for k, m in enumerate(MELODY[bar]):
                if m:
                    add(soft, b + k * 0.5, tone(m, 0.75 * BEAT, [(1, 1), (2, .35), (3, .15)], 0.006, 0.28, 0.06, 0.002), 0.11)
        elif kind == "outro":
            for k, m in enumerate(MELODY[bar]):
                if m and bar % 2 == 0:
                    add(soft, b + k * 0.5, tone(m, 1.2 * BEAT, [(1, 1), (2, .2)], 0.02, 0.5), 0.08)
    if kind == "main":                                       # キックに合わせて、ほかの音を一瞬下げる
        t = (np.arange(n) / SR) % BEAT
        soft *= 0.45 + 0.55 * np.minimum(1, t / (0.6 * BEAT))
    elif kind == "intro":                                    # 本編の手前で盛り上げる
        riser = noise(2 * BAR, 1e9, 2)
        add(soft, 24, riser * np.linspace(0, 1, len(riser)) ** 2, 0.04)
    return soft + drum


def write(path, seconds, fade=2.5):
    mains = max(1, math.ceil((seconds - 2 * PART) / PART))
    main = part("main")
    parts = [part("intro")] + [main] * mains + [part("outro")]
    step = int(PART * SR)
    x = np.zeros(step * len(parts) + len(main))
    for i, p in enumerate(parts):
        x[i * step:i * step + len(p)] += p
    n = int(seconds * SR)
    x = np.pad(x, (0, max(0, n - len(x))))[:n]
    x = np.tanh(x * 1.3)
    x *= 0.89 / np.abs(x).max()
    a, b = min(n, int(0.3 * SR)), min(n, int(fade * SR))
    x[:a] *= np.linspace(0, 1, a)
    x[n - b:] *= np.linspace(1, 0, b)
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((x * 32767).astype(np.int16).tobytes())
