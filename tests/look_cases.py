"""Hard cases for LOOK (glow/look.py), made from our test footage with ffmpeg (cached in runs/cache/look_cases_v1).

Each case: (clip, expected unusable stretches [(start, end, reason)], extra facts for the test).
"""
from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "runs" / "cache" / "look_cases_v1"
VIDEO = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "copy"]

SHAKE_FROM, SHAKE_TO = 4.0, 7.0
SHAKE_X, SHAKE_Y = 0.12, 0.084          # of the input width / height (the crop keeps 76 %, so +-12 % of the width fits)
SHAKE_HZ_X, SHAKE_HZ_Y = 2.3, 3.1


def fan(name: str) -> Path:
    return ROOT / "footage" / "fans" / f"{name}.mp4"


def _make(name: str, src: Path, vf: str, extra_inputs: list[str] | None = None) -> Path:
    """Run ffmpeg once; with extra_inputs, vf is a filter_complex whose output is [out]."""
    out = CACHE / f"{name}.mp4"
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".tmp.mp4")
        filt = ["-filter_complex", vf, "-map", "[out]", "-map", "0:a", "-shortest"] if extra_inputs else ["-vf", vf]
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), *(extra_inputs or []), *filt, *VIDEO, str(tmp)],
                       check=True)
        tmp.rename(out)
    return out


def dark() -> tuple[Path, list[tuple[float, float, str]]]:
    """fan_02 with the picture at 12 % brightness from 6 to 8 s (the lights go out / the phone's exposure fails)."""
    vf = "lutyuv=y=val*0.12:u=128+(val-128)*0.12:v=128+(val-128)*0.12:enable='between(t,6,8)'"
    return _make("dark_fan02", fan("fan_02"), vf), [(6.0, 8.0, "dark")]


def blocked() -> tuple[Path, list[tuple[float, float, str]]]:
    """fan_03 with a dark shape (60 % x 70 % of the picture) sliding across the lens from 4 to 5 s."""
    shape = ["-f", "lavfi", "-i", "color=c=0x060606:s=432x896:r=30"]          # 60 % x 70 % of 720x1280
    vf = "[0:v][1:v]overlay=x='-0.3*W+0.9*W*(t-4)':y='0.15*H':enable='between(t,4,5)'[out]"
    return _make("blocked_fan03", fan("fan_03"), vf, shape), [(4.0, 5.0, "blocked")]


def shaky() -> tuple[Path, list[tuple[float, float, str]], dict]:
    """fan_04 shaken hard from 4 to 7 s: a 76 % crop moved by known sines (+-12 % of the width), scaled back.
    Returns the known offsets so the test can check the measured motion against them."""
    on = f"between(t,{SHAKE_FROM},{SHAKE_TO})"
    vf = (f"crop=w=iw*0.76:h=ih*0.76:"
          f"x='(iw-ow)/2+{SHAKE_X}*iw*{on}*sin(2*PI*{SHAKE_HZ_X}*t)':"
          f"y='(ih-oh)/2+{SHAKE_Y}*ih*{on}*sin(2*PI*{SHAKE_HZ_Y}*t+1)',scale=720:1280")
    known = {"from": SHAKE_FROM, "to": SHAKE_TO, "x_pct": SHAKE_X / 0.76 * 100, "hz_x": SHAKE_HZ_X}
    return _make("shaky_fan04", fan("fan_04"), vf), [(SHAKE_FROM, SHAKE_TO, "shaky")], known


def flashes() -> tuple[Path, list[tuple[float, float, str]]]:
    """fan_05 with three white camera flashes of 2 frames each: nothing is unusable."""
    frames = "+".join(f"between(n,{a},{a + 1})" for a in (60, 150, 240))
    vf = f"lutyuv=y=235:u=128:v=128:enable='{frames}'"
    return _make("flashes_fan05", fan("fan_05"), vf), []
