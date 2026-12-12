"""Music map: the beats and the drops around a fan clip, heard from a recording of the concert.

POW cuts on the beat (a cut between beats sounds like a stumble) and shows the scale of the show at the drops.
Nothing here is read from footage/metadata.json: the beats and drops are heard, so it works on any concert.

1. Beats. Onset strength (how much new sound starts, 100 values/s, as in SYNC) -> tempo -> librosa's beat tracker.
   The tempo is folded into 90-180 BPM, so a trap song at 150 BPM is not taken as 75 (half the beats).
   Live sets play songs at a fixed tempo, so a straight grid (start + k * period) is fitted through the beats, and its
   phase is refined on a 1 ms onset envelope: every beat lands within a few ms (measured in CLAUDE.md section 5).
   If the beats do not fit a straight grid (tempo changes), the tracked beats are kept as they are.
2. Drops. Bass level (30-200 Hz) per beat. A drop is a beat where the bass of the next 4 beats is clearly above the
   4 beats before it, AND the section it starts is the loudest kind of section in the surrounding minute.
   (The bass coming in at the start of a build-up is a big rise too, but it is far quieter than the drop.)
3. Cache. For a reference (cached=True) the sound is read from glow/refcache.py, decoded once per 30 s chunk whoever's
   clip needs it. Tempo, grid, phase and drops are still fitted per window, on the same sound. The cached window starts
   on the 12 kHz / 4 kHz sample grid, a direct decode exactly at start_s: up to half a sample apart (42 / 125 us).
   Windows that start on the grid give exactly the same beats and drops (99 of 99 on a 130 s test reference); others
   can move by a little (up to 1.7 ms in 1 of 30 test windows; the beats are held to 20 ms).
   (Fitting per chunk and stitching was measured and rejected: the beat tracker depends on the window it is given, and
   stitched beats were up to 20 ms off and lost a beat at chunk edges.)

    python -m glow.music footage/official/stage_cam.mp4 [start_s end_s]
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
from scipy.signal import butter, sosfiltfilt

from glow import refcache
from glow.media import decode_audio, probe

ENV_SR, HOP = 12000, 120             # 100 onset values per second (the same resolution as SYNC's fingerprint)
FINE_SR, FINE_STEP = 48000, 48       # 1 ms onset envelope for the beat phase
TEMPO_RANGE = (90.0, 180.0)          # a beat to cut on: not half-time, not every hi-hat
BEAT_MARGIN_S = 8.0                  # beats are tracked over the clip +- this (enough for the tracker to lock)
LEVEL_MARGIN_S = 30.0                # "the loudest section around" = within the clip +- this
MAX_GRID_RESIDUAL_S = 0.03           # the tracked beats must fit a straight grid this well to use the grid
PHASE_SEARCH_MS = 60                 # the grid phase is searched +- this on the 1 ms envelope (less than a 16th note)
BASS_HZ = (30.0, 200.0)
LEVEL_SR = 4000
DROP_RISE_DB = 5.0                   # bass of the next 4 beats vs the 4 before. Measured on the test concert: drops
                                     # +9.7 and +5.7 dB, the chorus starting -1 dB, the build-up's bass coming in +12..14 dB
DROP_NEAR_TOP_DB = 1.5               # ...and the section it starts is within this of the loudest 4 beats around
                                     # (drops: 0.6 and 0.1 dB below; the build-up: 10 dB below)
DROP_MIN_GAP_BEATS = 16              # two drops are at least 4 bars apart


@refcache.kind("music", version=1, rates={"onsets": ENV_SR, "bass": LEVEL_SR})
def listened(path: Path, start_s: float, end_s: float) -> dict[str, np.ndarray]:
    """Cache kind "music": the sound the music map listens to (12 kHz for the beats, 4 kHz for the drops' bass)."""
    return {"onsets": decode_audio(path, ENV_SR, start=start_s, dur=end_s - start_s),
            "bass": decode_audio(path, LEVEL_SR, start=start_s, dur=end_s - start_s)}


CACHED = {ENV_SR: ("music", "onsets"), LEVEL_SR: ("music", "bass"), FINE_SR: ("audio48k", "y")}


def _sound(path, rate: int, start_s: float, end_s: float, cached: bool) -> np.ndarray:
    """The sound between start_s and end_s at `rate`: decoded now, or (cached) read from the reference cache."""
    if not cached:
        return decode_audio(path, rate, start=start_s, dur=end_s - start_s)
    kind, field = CACHED[rate]
    return refcache.get(path, kind, start_s, end_s)[field]


def _onset_envelope(y: np.ndarray):
    import librosa

    return librosa.onset.onset_strength(y=y, sr=ENV_SR, hop_length=HOP, n_fft=1024, n_mels=64, fmax=5500)


def _fold_tempo(bpm: float) -> float:
    while bpm < TEMPO_RANGE[0]:
        bpm *= 2
    while bpm >= TEMPO_RANGE[1]:
        bpm /= 2
    return bpm


def _fine_onsets(y48: np.ndarray) -> np.ndarray:
    """Onset envelope at 1 ms: rise of the level (dB) from one millisecond to the next."""
    n = len(y48) // FINE_STEP
    level = 10 * np.log10((y48[: n * FINE_STEP].reshape(n, FINE_STEP) ** 2).mean(axis=1) + 1e-10)
    return np.maximum(0.0, np.diff(level, prepend=level[:1]))


def beats(path: str | Path, start_s: float, end_s: float, cached: bool = False) -> dict:
    """Beat times (seconds in the file) between start_s and end_s, plus the tempo and how they were found."""
    import librosa

    y = _sound(path, ENV_SR, start_s, end_s, cached)
    env = _onset_envelope(y)
    if len(env) < 4 * ENV_SR / HOP or not np.any(env > 0):
        return {"bpm": None, "beats": [], "steady": False}
    bpm = _fold_tempo(float(librosa.feature.tempo(onset_envelope=env, sr=ENV_SR, hop_length=HOP)[0]))
    _, tracked = librosa.beat.beat_track(onset_envelope=env, sr=ENV_SR, hop_length=HOP, bpm=bpm, tightness=400, units="time")
    if len(tracked) < 8:
        return {"bpm": round(bpm, 2), "beats": [round(start_s + t, 4) for t in tracked], "steady": False}

    # straight grid through the tracked beats: t = a + k * period
    k = np.round((tracked - tracked[0]) / (60.0 / bpm))
    (a, period), *_ = np.linalg.lstsq(np.vstack([np.ones_like(k), k]).T, tracked, rcond=None)
    residual = float(np.sqrt(np.mean((tracked - (a + k * period)) ** 2)))
    if residual > MAX_GRID_RESIDUAL_S:
        return {"bpm": round(bpm, 2), "beats": [round(start_s + t, 4) for t in tracked], "steady": False,
                "grid_residual_ms": round(residual * 1000, 1)}

    # phase: the shift that puts the grid on the most attacks, on a 1 ms onset envelope
    fine = _fine_onsets(_sound(path, FINE_SR, start_s, end_s, cached))
    grid = a + np.arange(int(k.min()), int(k.max()) + 1) * period
    best, shift = -1.0, 0
    for d in range(-PHASE_SEARCH_MS, PHASE_SEARCH_MS + 1):
        idx = np.round((grid + d / 1000) * 1000).astype(int)
        score = fine[idx[(idx >= 0) & (idx < len(fine))]].sum()
        if score > best:
            best, shift = score, d
    grid = grid + shift / 1000
    return {"bpm": round(60.0 / period, 3), "beats": [round(start_s + t, 4) for t in grid if 0 <= t <= end_s - start_s],
            "steady": True, "grid_residual_ms": round(residual * 1000, 1), "phase_shift_ms": shift}


def _power_mean_db(db: np.ndarray) -> float:
    return float(10 * np.log10(np.mean(10 ** (db / 10))))


def drops(path: str | Path, beat_times: list[float], period: float, cached: bool = False) -> list[dict]:
    """Drops among beat_times (seconds in the file): where a loud section starts. See the module docstring."""
    if len(beat_times) < 8:
        return []
    dur = probe(str(path))["duration"]
    s = max(0.0, beat_times[0] - LEVEL_MARGIN_S)
    e = min(dur, beat_times[-1] + LEVEL_MARGIN_S)
    y = _sound(path, LEVEL_SR, s, e, cached)
    bass = sosfiltfilt(butter(4, BASS_HZ, btype="band", fs=LEVEL_SR, output="sos"), y)
    # beat-long windows over the whole level span: the beats where we have them, the same period around them
    first, last = beat_times[0], beat_times[-1]
    before = np.arange(first - period, s - 1e-9, -period)[::-1]
    after = np.arange(last + period, e - period + 1e-9, period)
    grid = np.concatenate([before, beat_times, after])
    level = np.array([10 * np.log10(np.mean(bass[int((t - s) * LEVEL_SR):int((t - s + period) * LEVEL_SR)] ** 2) + 1e-12)
                      if 0 <= t - s and t + period <= e else -120.0 for t in grid])
    four = np.array([_power_mean_db(level[i:i + 4]) if i + 4 <= len(level) else -120.0 for i in range(len(level))])
    top = float(four.max())
    found = []
    offset = len(before)
    for j in range(len(beat_times)):
        i = offset + j
        if i < 4 or i + 4 > len(level):
            continue
        rise = four[i] - four[i - 4]
        if rise >= DROP_RISE_DB and four[i] >= top - DROP_NEAR_TOP_DB:
            found.append({"t": round(beat_times[j], 4), "rise_db": round(float(rise), 1),
                          "level_below_top_db": round(top - float(four[i]), 1), "beat": j})
    kept: list[dict] = []
    for d in sorted(found, key=lambda d: -d["rise_db"]):         # strongest rise wins among neighbouring beats
        if all(abs(d["beat"] - k["beat"]) >= DROP_MIN_GAP_BEATS for k in kept):
            kept.append(d)
    return [{k: v for k, v in d.items() if k != "beat"} for d in sorted(kept, key=lambda d: d["t"])]


def music_map(path: str | Path, start_s: float, end_s: float, offset_s: float = 0.0, with_drops: bool = True,
              cached: bool = False) -> dict:
    """Beats and drops of `path` around [start_s, end_s] (seconds in the file).
    Returned times are file time + offset_s (pass the file's master offset to get master time).
    cached=True reads the sound through the reference cache: for a reference, never for a fan clip."""
    t0 = time.perf_counter()
    dur = probe(str(path))["duration"]
    s, e = max(0.0, start_s - BEAT_MARGIN_S), min(dur, end_s + BEAT_MARGIN_S)
    b = beats(path, s, e, cached)
    period = 60.0 / b["bpm"] if b["bpm"] else None
    d = drops(path, b["beats"], period, cached) if with_drops and period else []
    return {
        "bpm": b["bpm"], "steady": b["steady"], "grid_residual_ms": b.get("grid_residual_ms"),
        "beats": [round(t + offset_s, 4) for t in b["beats"]],
        "drops": [{**x, "t": round(x["t"] + offset_s, 4)} for x in d],
        "seconds": round(time.perf_counter() - t0, 2),
    }


def main() -> None:
    args = sys.argv[1:]
    if not args:
        sys.exit("usage: python -m glow.music <audio or video file> [start_s end_s]")
    path = args[0]
    start, end = (float(args[1]), float(args[2])) if len(args) >= 3 else (0.0, probe(path)["duration"])
    m = music_map(path, start, end)
    print(json.dumps({k: v for k, v in m.items() if k != "beats"}, indent=2))
    print(f"{len(m['beats'])} beats, first {m['beats'][:4]}")


if __name__ == "__main__":
    main()
