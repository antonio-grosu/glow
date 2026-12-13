"""GLOW on one fan clip, end to end: SYNC -> SENT -> POW -> EDL -> render -> checks.

    docker compose run --rm glow python -m glow.run footage/fans/fan_01.mp4 [--run runs/x] [--no-render] [--backup]

Writes runs/<clip>_<time>/: sync.json/.png, sent.json/.png, near.wav, pow.json/.png, edit.edl.json, final.mp4,
verify.json, contact sheet, glow.json (this report). --backup copies final.mp4 to demo/backup_render.mp4, only if
every check passed; it does not update demo/backups.json, so `scripts/make_backups.py --check` will flag it (the stage
backups are made by scripts/make_backups.py).
"""
import argparse
import sys

from glow import orchestrator


def main() -> None:
    p = argparse.ArgumentParser(description="Run GLOW on one fan clip.")
    p.add_argument("clip", help="path to the fan clip, e.g. footage/fans/fan_01.mp4")
    p.add_argument("--run", help="run directory (default runs/<clip>_<time>)")
    p.add_argument("--no-render", action="store_true", help="stop after the EDL")
    p.add_argument("--backup", action="store_true",
                   help="copy the clip to demo/backup_render.mp4 if every check passed; does not update "
                        "demo/backups.json (make_backups.py --check will flag it: use scripts/make_backups.py)")
    args = p.parse_args()
    report = orchestrator.run(args.clip, run_dir=args.run, render=not args.no_render, backup=args.backup)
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
    if report.get("backup"):
        print(f"copied to {report['backup']} (demo/backups.json not updated: make_backups.py --check will flag it; "
              "the stage backups come from scripts/make_backups.py)")
    sys.exit(0 if report["ok"] else 1)


if __name__ == "__main__":
    main()
