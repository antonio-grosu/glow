"""STAND-IN media for CHOIR, not the test footage: short phone clips cut from the synthetic concert's sound
(web/tools/footage/audio.py: the PA mix, the crowd, each phone's mic and its fan's own voice) over ffmpeg test-pattern
pictures, with known places on the master timeline. Built once (about 10 s) into runs/cache/choir_cases_<key>, the key
a hash of what the media come from (this file, web/tools/footage/audio.py, footage/metadata.json): when one changes,
the stand-in is built again instead of testing stale media.

    phone       master seconds  what is special
    fan_a       10.0-22.0       a black box over 70 % of the picture at clip 5.4-5.933 s (master 15.4-15.933 s, the
                                chorus): something in front of the lens
    fan_b       12.0-22.4       friends talking next to the phone at 15.0-17.0 s (in the chorus)
    fan_c       11.0-21.0
    fan_d       13.0-20.5
    late        16.0-22.4       starts in the middle of the chorus: does not record the whole part
    unrelated   10 s            fan_c's sound played backwards: SYNC finds it nowhere
The chorus of "Talk" is master 14.0-19.6 s at 150 BPM, as in footage/metadata.json (copied with the stand-in reference).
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
METADATA = ROOT / "footage" / "metadata.json"
SR = 48000
PHONES = {"fan_a": (10.0, 22.0), "fan_b": (12.0, 22.4), "fan_c": (11.0, 21.0), "fan_d": (13.0, 20.5), "late": (16.0, 22.4)}
HUE = {"fan_a": 0, "fan_b": 70, "fan_c": 140, "fan_d": 210, "late": 280, "unrelated": 320}
BLOCKED = ("fan_a", 5.4, 5.933)                 # clip seconds
CHATTER = {"fan_b": [15.0, 17.0]}               # master seconds
USABLE = ["fan_a", "fan_b", "fan_c", "fan_d"]   # placed by SYNC and recording the whole chorus
VIDEO = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k"]


def _synth():
    """The synthetic concert's sound generator (numpy only), loaded from web/tools/footage without touching it."""
    spec = importlib.util.spec_from_file_location("choir_cases_synth", SYNTH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _wav(path: Path, x: np.ndarray) -> Path:
    wavfile.write(path, SR, (np.clip(x, -1, 1) * 32767).astype(np.int16))
    return path


def _phone(out: Path, sound: Path, seconds: float, hue: int, box: tuple[float, float] | None = None) -> None:
    """A 9:16 test-pattern picture (its own colours per phone) with the phone's sound."""
    vf = f"hue=h={hue}"
    if box:
        vf += f",drawbox=x=0:y=0:w=iw:h=ih*0.7:color=black:t=fill:enable='between(t,{box[0]},{box[1]})'"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size=360x640:rate=30:duration={seconds}",
                    "-i", str(sound), "-vf", vf, "-map", "0:v", "-map", "1:a", *VIDEO, "-shortest", str(out)], check=True)


def cache_dir() -> Path:
    """runs/cache/choir_cases_<key>: the key changes with this file, the sound generator or the event's metadata."""
    h = hashlib.sha256()
    for f in (Path(__file__), SYNTH, METADATA):
        h.update(f.read_bytes())
    return ROOT / "runs" / "cache" / f"choir_cases_{h.hexdigest()[:12]}"


def build() -> dict:
    """Build the stand-in once; returns {"phones": [paths], "metadata", "usable", "blocked_key", "blocked_clip_s"}."""
    cache = cache_dir()
    names = [*PHONES, "unrelated"]
    out = {"phones": [cache / f"{n}.mp4" for n in names], "metadata": cache / "metadata.json", "usable": USABLE,
           "blocked_key": f"fan:{BLOCKED[0]}.mp4", "blocked_clip_s": BLOCKED[1:]}
    if (cache / "done").exists():
        return out
    cache.mkdir(parents=True, exist_ok=True)
    synth = _synth()
    master, crowd = synth.master(), synth.crowd()
    ref = master * 0.85 + crowd * 0.35                       # as web/tools/footage/make_media.py makes the official sound
    _wav(cache / "reference.wav", ref / (np.max(np.abs(ref)) + 1e-9) * 0.9)
    tracks = {}
    for k, (name, (a, b)) in enumerate(PHONES.items()):
        cfg = {"start": a, "end": b, **({"chatter": CHATTER[name]} if name in CHATTER else {})}
        tracks[name] = synth.fan_track(name, cfg, master, crowd, seed=300 + k)[0][int(a * SR):int(b * SR)]
        box = BLOCKED[1:] if name == BLOCKED[0] else None
        _phone(cache / f"{name}.mp4", _wav(cache / f"{name}.wav", tracks[name]), b - a, HUE[name], box)
    backwards = tracks["fan_c"][::-1][: 10 * SR]
    _phone(cache / "unrelated.mp4", _wav(cache / "unrelated.wav", backwards), 10.0, HUE["unrelated"])

    meta = json.loads(METADATA.read_text())
    rel = str((cache / "reference.wav").relative_to(ROOT))
    meta.update({"_note": "STAND-IN for the CHOIR tests (tests/choir_cases.py): the synthetic concert's sound over test "
                          "patterns, not the test footage", "reference_audio": rel,
                 "cameras": [{"name": "reference", "file": rel, "kind": "official", "role": "close", "master_offset_s": 0.0}]})
    (cache / "metadata.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n")
    (cache / "done").write_text("ok\n")
    return out
