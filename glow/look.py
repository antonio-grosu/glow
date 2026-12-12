"""LOOK: is the fan's picture usable, frame by frame? Simple measurements, no model.

The clip is decoded once, small and grey (the short side 180 px), and every frame gets three numbers:
  shake   how much the whole picture jumps around: the shift from the previous frame is found with 2D phase
          correlation (the same idea as SYNC's GCC-PHAT, on pictures instead of sound), the camera's path minus its
          smoothed path (so a slow pan does not count), RMS over 0.5 s, in % of the picture's width.
  hidden  how much of what the camera normally sees is hidden right now, 0..1. The picture is cut into 4x4 zones;
          a zone is hidden when it lost most of its detail AND got much darker than usual for that zone (its median
          over 8 s). Zones count by how much detail they usually have, so a dark sky does not weigh like the stage.
          A hand or a head in front of the lens hides some zones; a strobe or the phone's auto-exposure changes the
          whole picture a little and hides none.
  luma    mean brightness (0-255).

Unusable stretches (merged, padded by 2 frames):
  blocked   hidden >= 0.2 and some zones still visible at some point (something in front of the lens)
  dark      hidden >= 0.2 everywhere at once (the whole picture went dark), or luma < 12 for 0.5 s
  shaky     shake >= 7% of the width for 0.5 s
Thresholds are measured on the synthetic test footage and the hard cases in tests/look_cases.py (numbers next to
each one). The jumping at a drop is emotion, not a fault: it stays below the shaky threshold. Not yet checked on
real phones.

    python -m glow.look footage/fans/fan_01.mp4
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
from scipy import fft as sfft
from scipy.ndimage import median_filter, uniform_filter1d

from glow.media import decode_frames, probe

SHORT_SIDE = 180                 # analysis size: 180x320 for a vertical phone clip
GRID = 4                         # 4x4 zones for "hidden"
BASELINE_S = 8.0                 # a zone's usual detail / brightness = its median over this window
HIDDEN_DETAIL = 0.35             # a zone is hidden below this share of its usual detail...
HIDDEN_LUMA = 0.6                # ...and below this share of its usual brightness
HIDDEN_MIN = 0.2                 # share of the usual detail that must be hidden. Measured: fan_01's blocked moment
                                 # peaks at 0.79; the other 5 phones never pass 0.13 (the dark break before drop 2)
MIN_HIDDEN_S = 0.1
DARK_LUMA = 12.0                 # absolute: too dark to see anything (the test phones are 38-62 at their median)
MIN_DARK_S = 0.5
SHAKY_PCT = 7.0                  # measured: phones jumping at a drop reach 2.7-4.2 %, in the chorus 0.17-0.30 %,
                                 # official cameras <= 0.55 %; the added violent shake in the hard case ~12 %
SHAKE_SMOOTH_S = 0.5
MIN_SHAKY_S = 0.5
MERGE_GAP_S = 0.2
PAD_FRAMES = 2
PEAK_MIN = 0.02                  # phase-correlation peak below this = no reliable shift (a flash or a black frame
                                 # has no texture to follow: peak 0); measured on normal frame pairs: >= 0.045
CHUNK = 120                      # frames per FFT batch (memory)


def analysis_size(width: int, height: int) -> tuple[int, int]:
    k = SHORT_SIDE / min(width, height)
    return int(round(width * k / 2) * 2), int(round(height * k / 2) * 2)


def frame_shifts(frames: np.ndarray) -> np.ndarray:
    """(dx, dy) in pixels of every frame vs the previous one (first frame: 0), by phase correlation, sub-pixel.
    A pair with no reliable peak (a flash, a black frame) counts as no movement."""
    n, h, w = frames.shape
    win = np.outer(np.hanning(h), np.hanning(w)).astype(np.float32)
    out = np.zeros((n, 2), np.float32)
    prev = None
    for c in range(0, n, CHUNK):
        block = frames[c:c + CHUNK]
        spec = sfft.rfft2((block - block.mean(axis=(1, 2), keepdims=True)) * win, workers=-1)
        if prev is not None:
            spec = np.concatenate([prev, spec])
        cross = spec[1:] * np.conj(spec[:-1])
        cross /= np.abs(cross) + 1e-6
        corr = np.fft.fftshift(sfft.irfft2(cross, s=(h, w), workers=-1), axes=(1, 2))
        for i, r in enumerate(corr):
            y, x = np.unravel_index(int(np.argmax(r)), r.shape)
            if r[y, x] < PEAK_MIN:
                continue                                    # nothing to follow: count it as no movement
            dy = y - h // 2 + (_vertex(r[y - 1, x], r[y, x], r[y + 1, x]) if 0 < y < h - 1 else 0.0)
            dx = x - w // 2 + (_vertex(r[y, x - 1], r[y, x], r[y, x + 1]) if 0 < x < w - 1 else 0.0)
            out[c + i + (0 if prev is not None else 1)] = (dx, dy)
        prev = spec[-1:]
    return out


def _vertex(a: float, b: float, c: float) -> float:
    """Sub-pixel position of a peak from its two neighbours (parabola through three points)."""
    d = a - 2 * b + c
    return 0.0 if d == 0 else float(0.5 * (a - c) / d)


def shake_pct(shifts: np.ndarray, width: int, fps: float) -> np.ndarray:
    """Per frame: RMS over 0.5 s of the camera path minus its smoothed path, in % of the width."""
    path = np.cumsum(shifts / width * 100.0, axis=0)
    n = max(1, int(round(SHAKE_SMOOTH_S * fps)))
    jitter = path - uniform_filter1d(path, size=n, axis=0, mode="nearest")
    return np.sqrt(uniform_filter1d((jitter ** 2).sum(axis=1), size=n, mode="nearest"))


def zones(frames: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Detail (mean gradient) and brightness of every zone of every frame, measured at half the analysis size."""
    n, h, w = frames.shape
    small = frames[:, : h // 2 * 2, : w // 2 * 2].reshape(n, h // 2, 2, w // 2, 2).mean(axis=(2, 4))
    grad = np.abs(np.diff(small, axis=2))[:, :-1, :] + np.abs(np.diff(small, axis=1))[:, :, :-1]
    zh, zw = grad.shape[1] // GRID, grad.shape[2] // GRID
    detail = grad[:, : zh * GRID, : zw * GRID].reshape(n, GRID, zh, GRID, zw).mean(axis=(2, 4)).reshape(n, -1)
    luma = small[:, : zh * GRID, : zw * GRID].reshape(n, GRID, zh, GRID, zw).mean(axis=(2, 4)).reshape(n, -1)
    return detail, luma


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """[start, end) frame ranges where mask is True."""
    edges = np.flatnonzero(np.diff(np.concatenate([[0], mask.astype(np.int8), [0]])))
    return list(zip(edges[::2].tolist(), edges[1::2].tolist(), strict=True))


def unusable(hidden: np.ndarray, everywhere: np.ndarray, luma: np.ndarray, shake: np.ndarray, fps: float) -> list[dict]:
    """Merge the per-frame measurements into stretches of clip time the picture cannot be used."""
    found = []
    for a, b in _runs(hidden >= HIDDEN_MIN):
        if b - a >= MIN_HIDDEN_S * fps:
            whole = bool(everywhere[a:b].all())
            found.append((a, b, "dark" if whole else "blocked", float(hidden[a:b].max())))
    for a, b in _runs(luma < DARK_LUMA):
        if b - a >= MIN_DARK_S * fps:
            found.append((a, b, "dark", float(1 - luma[a:b].mean() / 255)))
    for a, b in _runs(shake >= SHAKY_PCT):
        if b - a >= MIN_SHAKY_S * fps:
            found.append((a, b, "shaky", float(shake[a:b].max())))
    n = len(hidden)
    found = sorted((max(0, a - PAD_FRAMES), min(n, b + PAD_FRAMES), why, worst) for a, b, why, worst in found)
    merged: list[list] = []
    for a, b, why, worst in found:
        if merged and a <= merged[-1][1] + MERGE_GAP_S * fps:
            m = merged[-1]
            m[1] = max(m[1], b)
            if why not in m[2]:
                m[2].append(why)
        else:
            merged.append([a, b, [why], worst])
    return [{"start": round(a / fps, 3), "end": round(b / fps, 3), "reason": "+".join(why)} for a, b, why, _ in merged]


def look(clip_path: str | Path) -> dict:
    """Measure the picture of a clip; returns per-frame measurements and the unusable stretches (clip time)."""
    t0 = time.perf_counter()
    info = probe(str(clip_path))["video"]
    fps = info["fps"]
    w, h = analysis_size(info["width"], info["height"])
    frames = decode_frames(clip_path, f"scale={w}:{h}:flags=area", w, h).astype(np.float32)
    shake = shake_pct(frame_shifts(frames), w, fps)
    detail, zone_luma = zones(frames)
    size = int(round(BASELINE_S * fps)) | 1
    usual_detail = median_filter(detail, size=(size, 1), mode="nearest")
    usual_luma = median_filter(zone_luma, size=(size, 1), mode="nearest")
    hidden_zone = (detail < HIDDEN_DETAIL * usual_detail) & (zone_luma < HIDDEN_LUMA * usual_luma)
    weight = usual_detail / (usual_detail.sum(axis=1, keepdims=True) + 1e-9)
    hidden = (hidden_zone * weight).sum(axis=1)
    everywhere = (hidden_zone | (weight < 0.25 / GRID ** 2)).all(axis=1)    # zones with almost no detail do not count
    luma = frames.mean(axis=(1, 2))
    return {
        "clip": str(clip_path), "fps": fps, "frames": len(frames), "duration": round(len(frames) / fps, 3),
        "unusable": unusable(hidden, everywhere, luma, shake, fps),
        "shake_median_pct": round(float(np.median(shake)), 3),
        "shake_p95_pct": round(float(np.percentile(shake, 95)), 3),
        "per_frame": {"shake_pct": shake.round(3).tolist(), "hidden": hidden.round(3).tolist(), "luma": luma.round(1).tolist()},
        "seconds": round(time.perf_counter() - t0, 2),
    }


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("usage: python -m glow.look <video>")
    res = look(sys.argv[1])
    print(json.dumps({k: v for k, v in res.items() if k != "per_frame"}, indent=2))


if __name__ == "__main__":
    main()
