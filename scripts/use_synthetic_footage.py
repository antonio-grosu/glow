"""Use the synthetic concert (web/tools/footage) as test footage until we film our own mini-event.

    docker compose run --rm glow python scripts/use_synthetic_footage.py

Copies the clips from web/public/media into footage/fans and footage/official and writes:
  footage/metadata.json      what GLOW is allowed to know (set, song structure, official camera start times)
  footage/ground_truth.json  the true answers, ONLY for checks and tests, agents never read it:
                               fans   true start time of every phone (SYNC has to find these offsets by itself)
                               music  the beat grid and the drops (POW has to hear them by itself)
                               look   when a phone's view is blocked and how much each camera shakes
                             Other keys already in the file (e.g. `sent`, from scripts/sent_ground_truth.py) are kept.
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MEDIA = ROOT / "web" / "public" / "media"
FOOTAGE = ROOT / "footage"
TIMELINE = ROOT / "web" / "tools" / "footage" / "timeline.json"
# what each official camera shows, as the festival's crew would label it: POW picks cameras by role, not by name
ROLES = {"stage_cam": "close", "drone": "wide", "behind": "crowd"}
# labelled by eye from the frames: where the head in front of fan_01's phone hides at least about a quarter of the
# picture (frames 432-447). The generator's own interval (`blocked`) also counts the frames where it is barely in view.
BLOCKED_VISIBLE = {"fan_01": [[14.4, 14.933]]}
SIMULATED = "SIMULATED: synthetic concert rendered by web/tools/footage; placeholder until we film our mini-event."


def copy(src: Path, dst: Path) -> str:
    if dst.exists() and dst.stat().st_size == src.stat().st_size:
        return "kept"
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    return "copied"


def main() -> None:
    manifest_path = MEDIA / "manifest.json"
    if not manifest_path.exists():
        sys.exit(f"{manifest_path} is missing. Generate it on Linux with `cd web && npm run media`, "
                 "or ask a teammate for the footage/ folder.")
    manifest = json.loads(manifest_path.read_text())
    tl, clips = manifest["timeline"], manifest["clips"]

    cameras, fans = [], {}
    for name, c in clips.items():
        sub = "fans" if c["kind"] == "fan" else "official"
        status = copy(MEDIA / f"{name}.mp4", FOOTAGE / sub / f"{name}.mp4")
        print(f"{status:>6}  footage/{sub}/{name}.mp4")
        if c["kind"] == "fan":
            fans[name] = {"file": f"footage/fans/{name}.mp4", "master_offset_s": c["start"], "master_end_s": c["end"]}
        else:
            cameras.append({"name": name, "file": f"footage/official/{name}.mp4", "kind": "official",
                            "role": ROLES[name], "master_offset_s": c["start"], "width": c["w"], "height": c["h"]})

    metadata = {
        "_note": SIMULATED,
        "event": "Beach, Please! 2026 (test mini-event)",
        "festival": "Beach, Please!",          # facts HOOK may put in a caption
        "festival_id": "beachplease",          # glow/festivals.py: which festival, and so which logo POW shows
        "place": "Costinești",
        "master_timeline": "seconds from the start of the official recording (the stage feed); every source is placed on it",
        "sets": [{
            "artist": "Yeat", "song": "Talk", "stage": "Main Stage",
            "master_start_s": 0.0, "master_end_s": tl["duration"],
            "bpm": tl["bpm"], "drop_s": tl["drop"], "chorus_s": tl["chorus"], "break_s": tl["break"],
            "drop2_s": tl["drop2"], "outro_s": tl["outro"], "pyro_s": tl["pyro"],
        }],
        "reference_audio": "footage/official/stage_cam.mp4",
        "cameras": cameras,
    }
    cams = json.loads(TIMELINE.read_text())["cams"]
    look = {name: {"blocked": [[round(a - c["start"], 3), round(b - c["start"], 3)] for a, b in [c["blocked"]]] if c.get("blocked") else [],
                   "blocked_visible": BLOCKED_VISIBLE.get(name, []), "shake": c["shake"]}
            for name, c in cams.items()}
    old = json.loads((FOOTAGE / "ground_truth.json").read_text()) if (FOOTAGE / "ground_truth.json").exists() else {}
    truth = {
        **old,
        "_note": SIMULATED + " Ground truth for checks and tests only. Agents must never read this file.",
        "fans": fans,
        "music": {"bpm": tl["bpm"], "first_beat_s": 0.0, "drops_s": [tl["drop"], tl["drop2"]],
                  "_note": "master timeline: a beat every 60/bpm s from first_beat_s (web/tools/footage/audio.py)"},
        "look": {"_note": "blocked: clip-time intervals where something is in front of the lens (the generator's); "
                          "blocked_visible: the part where it hides at least about a quarter of the picture (by eye); "
                          "shake: the generator's handheld amount (1 = a normal phone, 0.03 = a tripod)", **look},
    }
    (FOOTAGE / "metadata.json").write_text(json.dumps(metadata, indent=2, ensure_ascii=False) + "\n")
    (FOOTAGE / "ground_truth.json").write_text(json.dumps(truth, indent=2, ensure_ascii=False) + "\n")
    print("  wrote  footage/metadata.json, footage/ground_truth.json")


if __name__ == "__main__":
    main()
