"""STAND-IN official cameras for the official-highlight tests (BE-25), not the test footage: the synthetic concert's
official sound (web/tools/footage/audio.py, mixed as web/tools/footage/make_media.py mixes footage/official/*.mp4:
the PA plus the crowd) under 16:9 ffmpeg test patterns, one colour per camera. All three start at master 0.0 s and
share the sound, as the synthetic footage does. Built once (a few seconds) into runs/cache/official_cases_v1.

    camera      role (footage/metadata.json)
    stage_cam   close
    drone       wide
    behind      crowd
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import numpy as np
from scipy.io import wavfile

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "runs" / "cache" / "official_cases_v1"
SR = 48000
HUE = {"stage_cam": 0, "drone": 120, "behind": 240}
VIDEO = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k"]


def _synth():
    """The synthetic concert's sound generator (numpy only), loaded from web/tools/footage without touching it."""
    spec = importlib.util.spec_from_file_location("official_cases_synth", ROOT / "web" / "tools" / "footage" / "audio.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def build() -> dict[str, Path]:
    """Build the stand-in once. Returns {camera name: path of its mp4}."""
    out = {name: CACHE / f"{name}.mp4" for name in HUE}
    if (CACHE / "done").exists():
        return out
    CACHE.mkdir(parents=True, exist_ok=True)
    synth = _synth()
    ref = synth.master() * 0.85 + synth.crowd() * 0.35
    ref = ref / (np.max(np.abs(ref)) + 1e-9) * 0.9
    wav = CACHE / "official.wav"
    wavfile.write(wav, SR, (np.clip(ref, -1, 1) * 32767).astype(np.int16))
    seconds = len(ref) / SR
    for name, hue in HUE.items():
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                        f"testsrc2=size=480x270:rate=30:duration={seconds:.3f}", "-i", str(wav), "-vf", f"hue=h={hue}",
                        "-map", "0:v", "-map", "1:a", *VIDEO, "-shortest", str(out[name])], check=True)
    (CACHE / "done").write_text("ok\n")
    return out


def highlight(cams: dict[str, Path]) -> dict:
    """An official highlight of the first drop (master 10.0 s, 150 BPM) on the stand-in cameras: a bar of the stage
    camera, then 2 beats of the drone letterboxed, 2 of the stage, 2 from behind the artist letterboxed; the stage
    camera's own sound throughout."""
    src = {f"official:{n}.mp4": {"path": str(p.relative_to(ROOT)), "kind": "official", "master_offset_s": 0.0}
           for n, p in cams.items()}
    seg = [("stage_cam", 8.4, 10.0, "fill", "a bar of build-up before the drop"),
           ("drone", 10.0, 10.8, "letterbox", "the drop: 2 beats of the wide shot"),
           ("stage_cam", 10.8, 11.6, "fill", "back to the stage for 2 beats"),
           ("behind", 11.6, 12.4, "letterbox", "2 beats from behind the artist")]
    return {"version": 1, "purpose": "official_highlight", "sources": src,
            "audio": {"source": "official:stage_cam.mp4"},
            "segments": [{"source": f"official:{n}.mp4", "in_s": a, "out_s": b, "layout": lay, "reason": why}
                         for n, a, b, lay, why in seg],
            "overlays": [{"type": "logo", "start_s": 0, "end_s": 4.0}]}


if __name__ == "__main__":
    print(json.dumps({n: str(p) for n, p in build().items()}, indent=2))
