"""Hard cases for SYNC, built from our test footage (cached in runs/cache/sync_cases_v1).

Each case is (clip file, reference file, expected): expected is ("ok", master offset) or "unsure" / "not_found".
The reference is footage/official/stage_cam.mp4 (master offset 0) unless the case builds its own.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np
from scipy.signal import butter, resample_poly, sosfilt

from glow.media import decode_audio

ROOT = Path(__file__).resolve().parent.parent
SR = 48000
REF = ROOT / "footage" / "official" / "stage_cam.mp4"
TRUTH = ROOT / "footage" / "ground_truth.json"
CACHE = ROOT / "runs" / "cache" / "sync_cases_v1"
LONG_REF_AT_S = 37 * 60.0     # where the real concert sits inside the 1-hour reference


def truth() -> dict[str, float]:
    return {k: v["master_offset_s"] for k, v in json.loads(TRUTH.read_text())["fans"].items()}


def fan(name: str) -> Path:
    return ROOT / "footage" / "fans" / f"{name}.mp4"


def write_audio(path: Path, x: np.ndarray, sr: int = SR) -> Path:
    """Encode mono float audio as AAC in .m4a (like a phone or camera file)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    x = np.clip(x, -1, 1).astype(np.float32)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "-",
                    "-c:a", "aac", "-b:a", "192k", str(path)], input=x.tobytes(), check=True)
    return path


def pink_noise(n: int, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    spec = np.fft.rfft(rng.standard_normal(n))
    f = np.fft.rfftfreq(n)
    spec[1:] /= np.sqrt(f[1:])
    x = np.fft.irfft(spec, n)
    return x / (np.abs(x).max() + 1e-9)


def _rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(x ** 2)) + 1e-12)


def _cached(name: str, build) -> Path:
    p = CACHE / name
    return p if p.exists() else build(p)


def short_clip() -> tuple[Path, float]:
    """3 s from fan_01, inside the chorus (fan time 13.5 s = master 14.5 s)."""
    def build(p):
        return write_audio(p, decode_audio(fan("fan_01"), SR, start=13.5, dur=3.0))
    return _cached("short_3s.m4a", build), truth()["fan_01"] + 13.5


def noisy(name: str, snr_db: float) -> tuple[Path, float]:
    """The crowd / the fan screaming over the music: pink noise at the given signal-to-noise ratio."""
    def build(p):
        x = decode_audio(fan(name), SR)
        noise = pink_noise(len(x))
        noise *= _rms(x) / _rms(noise) / (10 ** (snr_db / 20))
        y = x + noise
        return write_audio(p, y / (np.abs(y).max() + 1e-9) * 0.9)
    return _cached(f"{name}_snr{snr_db:+.0f}.m4a", build), truth()[name]


def cheap_phone(name: str) -> tuple[Path, float]:
    """A bad phone mic: 300 Hz-3.4 kHz band (with the phase shift a real filter has), squashed and clipped."""
    def build(p):
        x = decode_audio(fan(name), SR)
        y = sosfilt(butter(4, [300, 3400], btype="bandpass", fs=SR, output="sos"), x)
        y = np.tanh(6 * y / (np.abs(y).max() + 1e-9))
        return write_audio(p, np.clip(y, -0.7, 0.7))
    return _cached(f"{name}_cheap_phone.m4a", build), truth()[name]


def reversed_clip(name: str) -> Path:
    """Not from this concert: the clip played backwards (same sounds, no matching moment)."""
    def build(p):
        return write_audio(p, decode_audio(fan(name), SR)[::-1].copy())
    return _cached(f"{name}_reversed.m4a", build)


def other_performance(name: str, factor: float = 1.06) -> Path:
    """Not from this concert: the same song played 6% faster and higher (another night, another band)."""
    def build(p):
        return write_audio(p, resample_poly(decode_audio(fan(name), SR), 100, round(100 * factor)))
    return _cached(f"{name}_other_perf.m4a", build)


def unrelated_noise() -> Path:
    def build(p):
        return write_audio(p, pink_noise(10 * SR, seed=3) * 0.5)
    return _cached("unrelated_noise.m4a", build)


def repeated_chorus_reference() -> Path:
    """A reference where the chorus (master 12.0-22.4 s) is played twice: 0-26 s, then 12.0-22.4 again at 26 s."""
    def build(p):
        ref = decode_audio(REF, SR)
        return write_audio(p, np.concatenate([ref, ref[int(12.0 * SR):int(22.4 * SR)]]))
    return _cached("ref_repeated_chorus.m4a", build)


def long_reference() -> Path:
    """A 1-hour reference: the concert played at other tempos/keys (other songs that sound alike), with the real
    concert at LONG_REF_AT_S. Written in one pass through ffmpeg, never held in memory as a whole."""
    def build(p):
        p.parent.mkdir(parents=True, exist_ok=True)
        ref = decode_audio(REF, SR)
        factors = [0.88, 0.91, 0.94, 0.97, 1.03, 1.06, 1.09, 1.12]
        proc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-",
                                 "-c:a", "aac", "-b:a", "128k", str(p)], stdin=subprocess.PIPE)
        written, i, placed = 0, 0, False
        while written < 3600 * SR:
            if not placed and written > LONG_REF_AT_S * SR:
                raise RuntimeError("copies are not aligned to LONG_REF_AT_S")
            if not placed and written == int(LONG_REF_AT_S * SR):
                block, placed = ref, True
            else:
                f = factors[i % len(factors)]
                block = resample_poly(ref, 100, round(100 * f))
                i += 1
                room = int(LONG_REF_AT_S * SR) - written
                if not placed and len(block) > room:
                    block = block[:room]       # cut the copy so the real concert lands exactly at LONG_REF_AT_S
            proc.stdin.write(np.clip(block, -1, 1).astype(np.float32).tobytes())
            written += len(block)
        proc.stdin.close()
        proc.wait()
        return p
    return _cached("ref_1h.m4a", build)
