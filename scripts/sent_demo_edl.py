"""The demo edit made by the agents so far: SYNC finds where fan_01 sits in the concert, SENT finds the emotion and
plans the mix (the fan's screams and singing lifted), then the clip is rendered and checked.

    docker compose run --rm glow python scripts/sent_demo_edl.py [--backup]

--backup copies the clip to demo/backup_render.mp4, only if every check passed. It does not update demo/backups.json,
so `scripts/make_backups.py --check` will flag it (the stage backups are made by scripts/make_backups.py).
Writes runs/sent_demo_<time>/: sync.json, sent.json, sent.png, near.wav, fan_01.sent.edl.json, final.mp4, verify.json
"""
from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from glow import edl as E  # noqa: E402
from glow.agents import sent as SENT  # noqa: E402
from glow.agents import sync as SYNC  # noqa: E402
from glow.media import show_path  # noqa: E402
from glow.render import render  # noqa: E402
from glow.verify import verify  # noqa: E402

FAN_KEY = "fan:fan_01.mp4"


def build(run_dir: Path) -> tuple[dict, Path, dict]:
    """SYNC + SENT on the demo's fan clip; returns (EDL with SYNC's offset and SENT's mix plan, its path, SENT result)."""
    edl = E.load(ROOT / "demo" / "fan_01.edl.json")
    clip = ROOT / edl["sources"][FAN_KEY]["path"]
    sync = SYNC.run(clip, run_dir=run_dir)
    print(SYNC.summary(sync))
    edl["sources"][FAN_KEY] = SYNC.edl_source(sync, clip)
    sent = SENT.run(clip, sync=sync, run_dir=run_dir)
    print(SENT.summary(sent))
    if sent.get("near_stem"):
        edl = E.apply_mix_plan(edl, sent)
    path = run_dir / "fan_01.sent.edl.json"
    path.write_text(json.dumps(edl, indent=2, ensure_ascii=False) + "\n")
    return edl, path, sent


def main() -> None:
    run_dir = ROOT / "runs" / f"sent_demo_{datetime.now():%Y%m%d-%H%M%S}"
    run_dir.mkdir(parents=True)
    edl, edl_path, _ = build(run_dir)
    for i, s in enumerate(edl["segments"], 1):
        g = s.get("audio", {}).get("near_gain_db", 0)
        if g:
            print(f"  segment {i:2d} {s['source']:22s} {s['in_s']:5.2f}-{s['out_s']:5.2f}  near {g:+.0f} dB")
    problems = E.validate(edl)
    if problems:
        sys.exit("the EDL is not valid:\n  - " + "\n  - ".join(problems))
    video = run_dir / "final.mp4"
    report = render(edl, video)
    print(f"rendered {show_path(video)} in {report['seconds']} s")
    result = verify(edl, video)
    for c in result["checks"]:
        print(f"{'PASS' if c['ok'] else 'FAIL'}  {c['name']:<18} {c['detail']}")
    print(f"\nEDL: {show_path(edl_path)}\n{'ALL CHECKS PASSED' if result['ok'] else 'SOME CHECKS FAILED'}")
    if "--backup" in sys.argv[1:] and result["ok"]:
        shutil.copyfile(video, ROOT / "demo" / "backup_render.mp4")
        print("copied to demo/backup_render.mp4 (demo/backups.json not updated: make_backups.py --check will flag it; "
              "the stage backups come from scripts/make_backups.py)")
    sys.exit(0 if result["ok"] else 1)


if __name__ == "__main__":
    main()
