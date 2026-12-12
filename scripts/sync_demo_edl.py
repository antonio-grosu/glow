"""The demo edit with SYNC instead of the answer key: SYNC finds where fan_01 sits in the concert, that offset goes
into the demo EDL, then the clip is rendered and checked.

    docker compose run --rm glow python scripts/sync_demo_edl.py

Writes runs/sync_demo_<time>/: sync.json, sync.png, fan_01.sync.edl.json, final.mp4, verify.json, contact_sheet.jpg
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from glow import edl as E  # noqa: E402
from glow.agents import sync as S  # noqa: E402
from glow.media import show_path  # noqa: E402
from glow.render import render  # noqa: E402
from glow.verify import verify  # noqa: E402

FAN_KEY = "fan:fan_01.mp4"


def build(run_dir: Path) -> tuple[dict, Path]:
    """Run SYNC on the demo's fan clip and return (EDL with SYNC's offset, path of that EDL)."""
    edl = E.load(ROOT / "demo" / "fan_01.edl.json")
    clip = ROOT / edl["sources"][FAN_KEY]["path"]
    res = S.run(clip, run_dir=run_dir)
    print(S.summary(res))
    edl["sources"][FAN_KEY] = S.edl_source(res, clip)
    path = run_dir / "fan_01.sync.edl.json"
    path.write_text(json.dumps(edl, indent=2, ensure_ascii=False) + "\n")
    return edl, path


def main() -> None:
    run_dir = ROOT / "runs" / f"sync_demo_{datetime.now():%Y%m%d-%H%M%S}"
    run_dir.mkdir(parents=True)
    edl, edl_path = build(run_dir)
    problems = E.validate(edl)
    if problems:
        sys.exit("SYNC's EDL is not valid:\n  - " + "\n  - ".join(problems))
    report = render(edl, run_dir / "final.mp4")
    print(f"rendered {show_path(run_dir / 'final.mp4')} in {report['seconds']} s")
    result = verify(edl, run_dir / "final.mp4")
    for c in result["checks"]:
        print(f"{'PASS' if c['ok'] else 'FAIL'}  {c['name']:<18} {c['detail']}")
    print(f"\nEDL: {show_path(edl_path)}\n{'ALL CHECKS PASSED' if result['ok'] else 'SOME CHECKS FAILED'}")
    sys.exit(0 if result["ok"] else 1)


if __name__ == "__main__":
    main()
