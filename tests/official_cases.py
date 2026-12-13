"""STAND-IN official cameras for the official-highlight tests (BE-25) and DIRECTOR's (BE-26), not the test footage:
16:9 ffmpeg test patterns, one colour per camera.
  - The stage camera carries the synthetic concert's official sound from master 0 (web/tools/footage/audio.py, mixed as
    web/tools/footage/make_media.py mixes footage/official/*.mp4: the PA plus the crowd), also kept as official.wav.
  - The drone and the behind camera each carry their own sound, never the concert: a tone in noise, different for
    each. A renderer that takes a segment's own camera's sound instead of audio.source's fails glow.verify.
  - highlight() puts the three cameras at different master offsets, so a renderer that ignores the offsets (or forgets
    the sound camera's own) takes the sound from another moment and fails glow.verify too.
Built once (a few seconds) into runs/cache/official_cases_<key>, the key a hash of what they come from (this file,
web/tools/footage/audio.py and its timeline.json): when one changes they are built again, not tested stale.

    camera      role (footage/metadata.json)   sound
    stage_cam   close                          the concert (official.wav)
    drone       wide                           its own: a 330 Hz tone in pink noise
    behind      crowd                          its own: a 523 Hz tone in brown noise
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
from pathlib import Path

import numpy as np
from scipy.io import wavfile

ROOT = Path(__file__).resolve().parent.parent
SYNTH = ROOT / "web" / "tools" / "footage" / "audio.py"
TIMELINE = ROOT / "web" / "tools" / "footage" / "timeline.json"
SR = 48000
HUE = {"stage_cam": 0, "drone": 120, "behind": 240}
OWN_SOUND = {"drone": "sine=frequency=330:sample_rate=48000[t];anoisesrc=color=pink:amplitude=0.25:sample_rate=48000:seed=11[n]",
             "behind": "sine=frequency=523:sample_rate=48000[t];anoisesrc=color=brown:amplitude=0.35:sample_rate=48000:seed=12[n]"}
# highlight()'s master clock: the stage camera started recording at 4.0 s, the drone 2.5 s after it, the behind camera
# 1.5 s before it (the drone's and behind camera's pictures and sounds carry no concert time, so any offset is true)
OFFSET = {"stage_cam": 4.0, "drone": 6.5, "behind": 2.5}
VIDEO = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k"]


def cache_dir() -> Path:
    """runs/cache/official_cases_<key>: the key changes with this file, the sound generator or its timeline."""
    h = hashlib.sha256()
    for f in (Path(__file__), SYNTH, TIMELINE):
        h.update(f.read_bytes())
    return ROOT / "runs" / "cache" / f"official_cases_{h.hexdigest()[:12]}"


CACHE = cache_dir()


def _synth():
    """The synthetic concert's sound generator (numpy only), loaded from web/tools/footage without touching it."""
    spec = importlib.util.spec_from_file_location("official_cases_synth", SYNTH)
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
        picture = ["-f", "lavfi", "-i", f"testsrc2=size=480x270:rate=30:duration={seconds:.3f}"]
        if name in OWN_SOUND:
            sound = ["-filter_complex", f"[0:v]hue=h={hue}[v];{OWN_SOUND[name]};[t]volume=0.3[tq];"
                                        f"[tq][n]amix=inputs=2:duration=shortest,atrim=duration={seconds:.3f}[a]",
                     "-map", "[v]", "-map", "[a]"]
            subprocess.run(["ffmpeg", "-v", "error", "-y", *picture, *sound, *VIDEO, str(out[name])], check=True)
        else:
            subprocess.run(["ffmpeg", "-v", "error", "-y", *picture, "-i", str(wav), "-vf", f"hue=h={hue}",
                            "-map", "0:v", "-map", "1:a", *VIDEO, "-shortest", str(out[name])], check=True)
    (CACHE / "done").write_text("ok\n")
    return out


def highlight(cams: dict[str, Path]) -> dict:
    """An official highlight of the first drop (the stage camera's 10.0 s = master 14.0 s, 150 BPM) on the stand-in
    cameras: a bar of the stage camera, then 2 beats of the drone letterboxed, 2 of the stage, 2 from behind the
    artist letterboxed; the stage camera's own sound throughout, at each picture's concert moment (OFFSET)."""
    src = {f"official:{n}.mp4": {"path": str(p.relative_to(ROOT)), "kind": "official", "master_offset_s": OFFSET[n]}
           for n, p in cams.items()}
    seg = [("stage_cam", 8.4, 10.0, "fill", "a bar of build-up before the drop"),
           ("drone", 10.0, 10.8, "letterbox", "the drop: 2 beats of the wide shot"),
           ("stage_cam", 10.8, 11.6, "fill", "back to the stage for 2 beats"),
           ("behind", 11.6, 12.4, "letterbox", "2 beats from behind the artist")]
    stage = OFFSET["stage_cam"]
    return {"version": 1, "purpose": "official_highlight", "sources": src,
            "audio": {"source": "official:stage_cam.mp4"},
            "segments": [{"source": f"official:{n}.mp4", "in_s": round(a + stage - OFFSET[n], 6),
                          "out_s": round(b + stage - OFFSET[n], 6), "layout": lay, "reason": why}
                         for n, a, b, lay, why in seg],
            "overlays": [{"type": "logo", "start_s": 0, "end_s": 4.0}]}


if __name__ == "__main__":
    print(json.dumps({n: str(p) for n, p in build().items()}, indent=2))
