"""Synthetic concert audio for the PLACEHOLDER footage (numpy only).

master()   -> the PA mix everyone hears (150 BPM trap: build, drop, crowd chorus, break, second drop)
crowd()    -> the crowd bed (cheers, roar at drops, the whole field singing the chorus)
fan_track()-> what one phone records: PA through a phone mic + crowd + the fan's OWN voice
              (screams at the drops, singing the chorus) + optional friends chatting nearby.
Also returns the ground-truth event list per fan, used to build the SENT emotion timeline.
"""
import json
import numpy as np
from scipy import signal

SR = 48000
TL = json.load(open(__file__.replace("audio.py", "timeline.json")))
BEAT = 60.0 / TL["bpm"]
DUR = TL["duration"]
N = int(DUR * SR)


def _t(n):
    return np.arange(n) / SR


def _env(n, a=0.002, d=0.2):
    t = _t(n)
    return np.minimum(1, t / max(a, 1e-4)) * np.exp(-t / d)


def _place(buf, x, at, gain=1.0):
    i = int(at * SR)
    if i >= len(buf):
        return
    x = x[: len(buf) - i]
    buf[i : i + len(x)] += x * gain


def _bp(x, lo, hi, order=2):
    sos = signal.butter(order, [lo, hi], btype="band", fs=SR, output="sos")
    return signal.sosfilt(sos, x)


def _lp(x, f, order=2):
    return signal.sosfilt(signal.butter(order, f, btype="low", fs=SR, output="sos"), x)


def _hp(x, f, order=2):
    return signal.sosfilt(signal.butter(order, f, btype="high", fs=SR, output="sos"), x)


def section(t):
    if TL["drop"] <= t < TL["chorus"][0] or TL["drop2"] <= t < TL["outro"]:
        return "drop"
    if TL["chorus"][0] <= t < TL["chorus"][1]:
        return "chorus"
    if TL["break"][0] <= t < TL["break"][1]:
        return "break"
    if t >= TL["outro"]:
        return "outro"
    return "build"


def kick():
    n = int(0.5 * SR)
    t = _t(n)
    f = 45 + 110 * np.exp(-t * 30)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * _env(n, 0.001, 0.18)


def clap(rng):
    n = int(0.25 * SR)
    return _bp(rng.standard_normal(n), 900, 4000) * _env(n, 0.001, 0.07) * 1.6


def hat(rng, open_=False):
    n = int((0.18 if open_ else 0.05) * SR)
    return _hp(rng.standard_normal(n), 7000) * _env(n, 0.0005, 0.06 if open_ else 0.015) * 0.5


def bass808(f, dur):
    n = int(dur * SR)
    t = _t(n)
    x = np.sin(2 * np.pi * f * t) + 0.25 * np.sin(4 * np.pi * f * t)
    return np.tanh(1.8 * x) * _env(n, 0.003, dur * 0.7) * 0.9


def saw_chord(freqs, dur, cutoff=1800):
    n = int(dur * SR)
    t = _t(n)
    x = sum(signal.sawtooth(2 * np.pi * f * (1 + d) * t) for f in freqs for d in (-0.004, 0.0, 0.005))
    x = _lp(x / (3 * len(freqs)), cutoff)
    att = np.minimum(1, t / 0.02) * np.minimum(1, (dur - t) / 0.05)
    return x * att


def vowel(f0, dur, formants=(700, 1220, 2600), vib=5.5, vib_amt=0.012, noise=0.15, rng=None):
    """Voice-like tone: harmonic source through formant band-passes."""
    n = int(dur * SR)
    t = _t(n)
    f = f0 * (1 + vib_amt * np.sin(2 * np.pi * vib * t))
    ph = 2 * np.pi * np.cumsum(f) / SR
    src = sum(np.sin(k * ph) / k ** 0.8 for k in range(1, 16))
    if rng is not None:
        src = src + noise * rng.standard_normal(n) * 3
    out = sum(_bp(src, fm * 0.85, fm * 1.15) * g for fm, g in zip(formants, (1.0, 0.6, 0.3)))
    return out / 3


CHORDS = [[220.0, 261.6, 329.6], [174.6, 220.0, 261.6], [196.0, 246.9, 293.7], [164.8, 207.7, 246.9]]
MELODY = [440.0, 392.0, 349.2, 329.6, 349.2, 392.0, 440.0, 523.3]   # crowd sings this in the chorus


def master(seed=1):
    rng = np.random.default_rng(seed)
    out = np.zeros(N)
    k = kick()
    nbeats = int(DUR / BEAT)
    for b in range(nbeats):
        t = b * BEAT
        s = section(t)
        bar_pos = b % 4
        if s == "drop":
            _place(out, k, t, 1.0)
            if bar_pos in (1, 3):
                _place(out, clap(rng), t, 0.7)
            for h in range(4):
                _place(out, hat(rng), t + h * BEAT / 4, 0.55)
            _place(out, bass808(55 if (b // 4) % 2 == 0 else 49, BEAT * 1.9), t, 0.0 if bar_pos % 2 else 0.85)
            if bar_pos == 0:
                _place(out, saw_chord([f * 2 for f in CHORDS[(b // 4) % 4]], BEAT * 0.45, 3200), t, 0.35)
                _place(out, saw_chord([f * 2 for f in CHORDS[(b // 4) % 4]], BEAT * 0.45, 3200), t + BEAT * 1.5, 0.28)
        elif s == "chorus":
            _place(out, k, t, 0.85 if bar_pos in (0, 2) else 0.0)
            if bar_pos in (1, 3):
                _place(out, clap(rng), t, 0.5)
            for h in range(2):
                _place(out, hat(rng), t + h * BEAT / 2, 0.4)
            if bar_pos == 0:
                _place(out, saw_chord(CHORDS[(b // 4) % 4], BEAT * 4, 1400), t, 0.45)
                _place(out, bass808(55 if (b // 4) % 2 == 0 else 49, BEAT * 3.5), t, 0.5)
        elif s == "build":
            if bar_pos == 0:
                _place(out, saw_chord(CHORDS[(b // 4) % 4], BEAT * 4, 900 + 1600 * t / TL["drop"]), t, 0.4)
            if bar_pos in (0, 2) and t > 3:
                _place(out, k, t, 0.55)
            if bar_pos in (1, 3):
                _place(out, clap(rng), t, 0.35)
            for h in range(2):
                _place(out, hat(rng), t + h * BEAT / 2, 0.3)
        elif s == "outro":
            if bar_pos == 0:
                _place(out, saw_chord(CHORDS[0], BEAT * 4, 1000), t, 0.35 * max(0, 1 - (t - TL["outro"]) / 2))
    # risers before both drops: noise sweep + snare roll
    for start, end in ((TL["drop"] - 2.4, TL["drop"]), (TL["break"][0], TL["drop2"])):
        n = int((end - start) * SR)
        tt = _t(n) / (end - start)
        nz = rng.standard_normal(n)
        sweep = np.zeros(n)
        for i, c in enumerate(np.linspace(400, 9000, 24)):
            a, b_ = int(i * n / 24), int((i + 1) * n / 24)
            sweep[a:b_] = _bp(nz[a:b_], c * 0.7, min(c * 1.3, 20000))
        _place(out, sweep * tt ** 1.5 * 0.5, start)
        r = start
        while r < end:
            _place(out, clap(rng), r, 0.25 + 0.4 * (r - start) / (end - start))
            r += BEAT / (2 + 6 * (r - start) / (end - start))
    out = np.tanh(out * 1.1)
    return out / (np.max(np.abs(out)) + 1e-9) * 0.9


def crowd(seed=2):
    rng = np.random.default_rng(seed)
    t = _t(N)
    pink = signal.lfilter([0.049922035, -0.095993537, 0.050612699, -0.004408786], [1, -2.494956002, 2.017265875, -0.522189400], rng.standard_normal(N))
    bed = _bp(pink, 250, 3500)
    level = np.array([0.25 + 0.15 * min(1, x / TL["drop"]) for x in t])
    for d in (TL["drop"], TL["drop2"]):
        level += 0.9 * np.exp(-np.clip(t - d, 0, None) * 1.2) * (t >= d)
    level += 0.25 * ((t >= TL["break"][0]) & (t < TL["break"][1]))
    out = bed * level / (np.std(bed) + 1e-9) * 0.12
    # the whole field singing the chorus
    sing = np.zeros(N)
    c0, c1 = TL["chorus"]
    note_len = (c1 - c0) / len(MELODY)
    for i, f in enumerate(MELODY):
        for v in range(5):
            ff = f * (1 + rng.uniform(-0.012, 0.012)) / 2
            _place(sing, vowel(ff, note_len * 1.02, (650, 1100, 2500), vib=4 + v, vib_amt=0.02, rng=rng), c0 + i * note_len + rng.uniform(0, 0.04), 0.5)
    sing = _lp(sing, 3000)
    return out + sing / (np.max(np.abs(sing)) + 1e-9) * 0.28


def scream(dur, f0, rng):
    x = vowel(f0, dur, (900, 1400, 2900), vib=6.5, vib_amt=0.035, noise=0.6, rng=rng)
    n = len(x)
    tt = _t(n)
    env = np.minimum(1, tt / 0.06) * np.minimum(1, (dur - tt) / 0.35)
    return np.tanh(x / (np.max(np.abs(x)) + 1e-9) * 1.6 * env)


def chatter(dur, rng):
    """Two friends talking next to the phone: syllable-rate formant hopping, not words."""
    n = int(dur * SR)
    out = np.zeros(n)
    pos = 0.0
    while pos < dur - 0.2:
        syl = rng.uniform(0.09, 0.2)
        f0 = rng.uniform(110, 210)
        form = (rng.uniform(400, 800), rng.uniform(1000, 1800), 2500)
        v = vowel(f0, syl, form, vib=3, vib_amt=0.05, noise=0.4, rng=rng)
        v *= np.hanning(len(v))
        _place(out, v, pos, 1.0)
        pos += syl + (rng.uniform(0.05, 0.4) if rng.random() < 0.25 else 0.01)
    return out / (np.max(np.abs(out)) + 1e-9)


def phone_mic(x):
    x = _hp(x, 140)
    x = np.tanh(x * 1.6) / 1.2
    return x


def fan_track(cam, cfg, mstr, crwd, seed, parts=False):
    """Full-length (master timeline) mono track as heard by this phone, plus ground-truth events.
    parts=True also returns {"music", "voice"}: the two components exactly as they are summed into the track
    (ground truth for SENT's separation). The track itself is the same either way."""
    rng = np.random.default_rng(seed)
    mix = phone_mic(mstr * 0.75 + crwd * 0.9)
    voice = np.zeros(N)
    events = []
    near = 1.0 if cam == "fan_01" else rng.uniform(0.55, 0.9)
    for d in (TL["drop"], TL["drop2"]):
        if cfg["start"] <= d < cfg["end"]:
            dur = 1.4 if d == TL["drop2"] else 1.1
            _place(voice, scream(dur, rng.uniform(620, 820), rng), d + 0.05, 0.75 * near)
            events.append({"type": "scream", "start": d + 0.05, "end": d + 0.05 + dur, "strength": round(0.86 * near + (0.1 if d == TL["drop2"] else 0), 2)})
    c0, c1 = TL["chorus"]
    if cfg["start"] < c1 and cfg["end"] > c0:
        note_len = (c1 - c0) / len(MELODY)
        for i, f in enumerate(MELODY):
            _place(voice, vowel(f / 2 * 1.002, note_len, (700, 1150, 2600), vib=5, vib_amt=0.02, rng=rng) * 0.9, c0 + i * note_len, 0.35 * near)
        events.append({"type": "singing", "start": c0, "end": c1, "strength": round(0.7 * near, 2)})
    ch = cfg.get("chatter")
    if ch:
        _place(voice, chatter(ch[1] - ch[0], rng), ch[0], 0.32)
        events.append({"type": "speech", "start": ch[0], "end": ch[1], "strength": 0.6})
    for d in (TL["drop"], TL["drop2"]):
        events.append({"type": "cheering", "start": d, "end": d + 2.5, "strength": 0.9})
    full = mix * 0.7 + voice
    scale = 0.92 / (np.max(np.abs(full)) + 1e-9)
    full = full * scale
    if parts:
        return full, events, {"music": mix * 0.7 * scale, "voice": voice * scale}
    return full, events


def write_wav(path, x):
    from scipy.io import wavfile
    wavfile.write(path, SR, (np.clip(x, -1, 1) * 32767).astype(np.int16))
