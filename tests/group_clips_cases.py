"""STAND-IN phones for the crew-videos tests (BE-11), not the test footage: the synthetic concert's sound
(web/tools/footage/audio.py: the PA mix, the crowd, each phone's mic and its fan's own voice) over ffmpeg test-pattern
pictures, at the same places on the master timeline as footage/fans/fan_01 ... fan_04 (footage/ground_truth.json).
Built once into runs/cache/group_clips_cases_v1 (about 15 s), with a copy of footage/metadata.json whose reference is
the concert's sound.

    phone       master seconds   like
    fan_a       1.0-25.0         fan_01 (friends talking next to the phone at 4.0-7.0 s, as on fan_01)
    fan_b       3.0-23.0         fan_02
    fan_c       12.0-22.4        fan_03
    fan_d       12.0-22.4        fan_04
    unrelated   10 s             fan_c's sound played backwards: SYNC finds it nowhere
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import numpy as np
from scipy.io import wavfile

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "runs" / "cache" / "group_clips_cases_v1"
SR = 48000
PHONES = {"fan_a": (1.0, 25.0), "fan_b": (3.0, 23.0), "fan_c": (12.0, 22.4), "fan_d": (12.0, 22.4)}
CHATTER = {"fan_a": [4.0, 7.0]}
HUE = {"fan_a": 0, "fan_b": 80, "fan_c": 160, "fan_d": 240, "unrelated": 320}
VIDEO = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k"]


def _synth():
    """The synthetic concert's sound generator (numpy only), loaded from web/tools/footage without touching it."""
    spec = importlib.util.spec_from_file_location("group_clips_cases_synth",
                                                  ROOT / "web" / "tools" / "footage" / "audio.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _wav(path: Path, x: np.ndarray) -> Path:
    wavfile.write(path, SR, (np.clip(x, -1, 1) * 32767).astype(np.int16))
    return path


def _phone(out: Path, sound: Path, seconds: float, hue: int) -> None:
    """A small 9:16 test-pattern picture (its own colours per phone) with the phone's sound."""
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"testsrc2=size=180x320:rate=30:duration={seconds}", "-i", str(sound), "-vf", f"hue=h={hue}",
                    "-map", "0:v", "-map", "1:a", *VIDEO, "-shortest", str(out)], check=True)


def build() -> dict:
    """Build the stand-in once. Returns {"phones": {name: path}, "unrelated": path, "metadata": path,
    "spans": {name: (master start, master end)}}."""
    out = {"phones": {n: CACHE / f"{n}.mp4" for n in PHONES}, "unrelated": CACHE / "unrelated.mp4",
           "metadata": CACHE / "metadata.json", "spans": dict(PHONES)}
    if (CACHE / "done").exists():
        return out
    CACHE.mkdir(parents=True, exist_ok=True)
    synth = _synth()
    master, crowd = synth.master(), synth.crowd()
    ref = master * 0.85 + crowd * 0.35                       # as web/tools/footage/make_media.py makes the official sound
    _wav(CACHE / "reference.wav", ref / (np.max(np.abs(ref)) + 1e-9) * 0.9)
    tracks = {}
    for k, (name, (a, b)) in enumerate(PHONES.items()):
        cfg = {"start": a, "end": b, **({"chatter": CHATTER[name]} if name in CHATTER else {})}
        tracks[name] = synth.fan_track(name, cfg, master, crowd, seed=500 + k)[0][int(a * SR):int(b * SR)]
        _phone(out["phones"][name], _wav(CACHE / f"{name}.wav", tracks[name]), b - a, HUE[name])
    backwards = tracks["fan_c"][::-1][: 10 * SR]
    _phone(out["unrelated"], _wav(CACHE / "unrelated.wav", backwards), 10.0, HUE["unrelated"])

    meta = json.loads((ROOT / "footage" / "metadata.json").read_text())
    rel = str((CACHE / "reference.wav").relative_to(ROOT))
    meta.update({"_note": "STAND-IN for the crew-videos tests (tests/group_clips_cases.py): the synthetic concert's "
                          "sound over test patterns, not the test footage", "reference_audio": rel,
                 "cameras": [{"name": "reference", "file": rel, "kind": "official", "role": "close",
                              "master_offset_s": 0.0}]})
    out["metadata"].write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n")
    (CACHE / "done").write_text("ok\n")
    return out


if __name__ == "__main__":
    print(json.dumps({k: {n: str(p) for n, p in v.items()} if isinstance(v, dict) and k == "phones" else str(v)
                      for k, v in build().items()}, indent=2))
