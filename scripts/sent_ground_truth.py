"""Ground truth for SENT from the synthetic concert: what each fan really did, and their clean voice.

    docker compose run --rm glow python scripts/sent_ground_truth.py

The synthetic phone tracks are deterministic (web/tools/footage/audio.py), so we can rebuild them and keep the
parts apart. Checks that the rebuilt track is the sound in footage/fans/<fan>.mp4, then writes:
  footage/ground_truth.json -> "sent": {fan: {"events": [...], "voice": wav, "music": wav}}   (times in clip seconds)
  footage/truth/<fan>_voice.wav, <fan>_music.wav   (48 kHz, aligned to the clip; not in git)
Only for checks and tests: agents never read these files.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from scipy.io import wavfile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "web" / "tools" / "footage"))

import audio  # noqa: E402  (the synthetic concert's sound generator)

from glow.media import decode_audio  # noqa: E402

TRUTH = ROOT / "footage" / "ground_truth.json"
OUT = ROOT / "footage" / "truth"
# AAC (~186 kb/s) alone leaves ~21 dB SNR / 0.996 correlation on this content (measured on the generator's own wav);
# a wrong or shifted rebuild would correlate near 0
MIN_CORR = 0.99


def match(ref: np.ndarray, test: np.ndarray) -> tuple[float, float]:
    """(correlation, SNR in dB) of two aligned signals."""
    n = min(len(ref), len(test))
    ref, test = ref[:n], test[:n]
    return float(np.corrcoef(ref, test)[0, 1]), float(10 * np.log10(np.sum(ref ** 2) / (np.sum((ref - test) ** 2) + 1e-12)))


def main() -> None:
    tl = audio.TL
    master, crowd = audio.master(), audio.crowd()
    OUT.mkdir(parents=True, exist_ok=True)
    truth = json.loads(TRUTH.read_text())
    sent = {}
    # same seeds as web/tools/footage/make_media.py: 100 + position of the camera in timeline.json
    for i, (cam, cfg) in enumerate(tl["cams"].items()):
        if cfg["kind"] != "fan":
            continue
        _, events, parts = audio.fan_track(cam, cfg, master, crowd, seed=100 + i, parts=True)
        a, b = int(cfg["start"] * audio.SR), int(cfg["end"] * audio.SR)
        voice, music = parts["voice"][a:b], parts["music"][a:b]
        heard = decode_audio(ROOT / "footage" / "fans" / f"{cam}.mp4", audio.SR)
        corr, snr = match(voice + music, heard)
        if corr < MIN_CORR:
            sys.exit(f"{cam}: the rebuilt track does not match the mp4 sound (correlation {corr:.4f} < {MIN_CORR})")
        for name, x in (("voice", voice), ("music", music)):
            wavfile.write(OUT / f"{cam}_{name}.wav", audio.SR, x.astype(np.float32))
        clip_events = []
        for e in events:
            s, t = max(e["start"], cfg["start"]), min(e["end"], cfg["end"])
            if t > s:
                clip_events.append({"type": e["type"], "start": round(s - cfg["start"], 3), "end": round(t - cfg["start"], 3),
                                    "strength": e["strength"]})
        sent[cam] = {"events": sorted(clip_events, key=lambda e: e["start"]),
                     "voice": f"footage/truth/{cam}_voice.wav", "music": f"footage/truth/{cam}_music.wav",
                     "rebuilt_vs_mp4": {"correlation": round(corr, 4), "snr_db": round(snr, 1)}}
        print(f"{cam}: rebuilt = mp4 sound (corr {corr:.4f}, SNR {snr:.1f} dB); events: "
              + ", ".join(f"{e['type']} {e['start']}-{e['end']}" for e in sent[cam]["events"]))
    truth["sent"] = sent
    TRUTH.write_text(json.dumps(truth, indent=2, ensure_ascii=False) + "\n")
    print(f"wrote {TRUTH.relative_to(ROOT)} (key 'sent') and {OUT.relative_to(ROOT)}/")


if __name__ == "__main__":
    main()
