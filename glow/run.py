"""GLOW on one fan clip, end to end: SYNC -> SENT -> POW -> EDL -> render -> checks.

    docker compose run --rm glow python -m glow.run footage/fans/fan_01.mp4 [--run runs/x] [--no-render]

Writes runs/<clip>_<time>/: sync.json/.png, sent.json/.png, near.wav, pow.json/.png, edit.edl.json, final.mp4,
verify.json, contact sheet, glow.json (this report). --backup is refused (exit 2, nothing runs): it copied the clip over
demo/backup_render.mp4 and left demo/backups.json and demo/replay/solo/ describing another run. The stage backup comes
from `scripts/make_backups.py --only solo` (docs/demo-runbook.md).
"""
import argparse
import sys

from glow import orchestrator

# also scripts/sent_demo_edl.py's: copying over demo/backup_render.mp4 alone left the manifest + replay stale
BACKUP_REFUSED = ("--backup is refused: it would replace demo/backup_render.mp4 without demo/backups.json, the "
                  "labelled copy and demo/replay/solo/. Make the stage backup, checked, with:\n"
                  "  docker compose run --rm -e GLOW_GIT_COMMIT=$(git describe --always --dirty) glow "
                  "python scripts/make_backups.py --only solo")


def main() -> None:
    p = argparse.ArgumentParser(description="Run GLOW on one fan clip.")
    p.add_argument("clip", help="path to the fan clip, e.g. footage/fans/fan_01.mp4")
    p.add_argument("--run", help="run directory (default runs/<clip>_<time>)")
    p.add_argument("--no-render", action="store_true", help="stop after the EDL")
    p.add_argument("--backup", action="store_true", help="refused: use scripts/make_backups.py --only solo")
    args = p.parse_args()
    if args.backup:
        print(BACKUP_REFUSED, file=sys.stderr)
        sys.exit(2)
    report = orchestrator.run(args.clip, run_dir=args.run, render=not args.no_render)
    if report["problems"]:
        print("the EDL is not valid:\n  - " + "\n  - ".join(report["problems"]))
        sys.exit(1)
    for c in report.get("checks", []):
        print(f"{'PASS' if c['ok'] else 'FAIL'}  {c['name']:<18} {c['detail']}")
    s = report["seconds"]
    print("\ntimes: " + ", ".join(f"{k} {v:.1f} s" for k, v in s.items()))
    print(f"EDL: {report['edl']}" + (f"\nclip: {report['video']}" if "video" in report else ""))
    if "checks" in report:
        print("ALL CHECKS PASSED" if report["ok"] else "SOME CHECKS FAILED")
    sys.exit(0 if report["ok"] else 1)


if __name__ == "__main__":
    main()
