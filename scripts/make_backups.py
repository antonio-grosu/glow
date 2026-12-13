"""Backups of every demo step (CLAUDE.md §10 step 6, BE-28): render, check, copy into demo/, write the manifest.

    docker compose run --rm glow python scripts/make_backups.py [--footage synthetic|real] [--only solo crew choir]

Runs the demo flows on the footage in footage/, each in its own folder under runs/backups/<time>/<step>/:
  solo   orchestrator.run on fan_01                              -> demo/backup_render.mp4
  crew   orchestrator.run_crew on fan_01 + fan_02 (two friends)  -> demo/backup_crew.mp4
  choir  orchestrator.run_choir on fan_01 ... fan_06, the chorus -> demo/backup_choir.mp4
(the same phones as tests/test_crew.py and tests/test_choir.py; --solo / --crew / --choir pick others).

Each run renders its edit and checks it with glow.verify. Only a run whose checks ALL pass is copied into demo/:
  - its video;
  - demo/replay/<step>/: the agents' JSON with the names a live run serves (/api/runs/<id>/files/<name>), plus
    events.json, the run's progress events in the order and at the time they happened (docs/demo-runbook.md, FE-23);
  - its entry in demo/backups.json: file, footage, made at, simulated, the glow.verify result, git commit.
A step that fails writes nothing and leaves any older backup of that step as it was; the script then exits 1.
Exit 2: the footage asked for is not there (nothing is run).

Honesty (CLAUDE.md §4.5): a backup is shown only labelled "înregistrare de rezervă", never as live; one made from the
synthetic footage is "simulated": true, like the footage. Everything this writes is git-ignored. No API key needed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from glow import orchestrator  # noqa: E402

LABEL = "înregistrare de rezervă"
STEPS = ("solo", "crew", "choir")
VIDEO = {"solo": "backup_render.mp4", "crew": "backup_crew.mp4", "choir": "backup_choir.mp4"}
TITLE = {
    "solo": "One fan's clip edited by GLOW: SYNC -> SENT -> POW -> HOOK",
    "crew": "CREW: two friends' clips of the same moment, one multi-angle edit",
    "choir": "CHOIR: one clip from all the phones at the chorus",
}
DEMO_STEP = {
    "solo": "CLAUDE.md §10 steps 1-3: upload, the agents live, before/after",
    "crew": "CREW (CLAUDE.md §5): friends' angles merged",
    "choir": "CLAUDE.md §10 step 4: CHOIR",
}
FANS = "footage/fans"
DEFAULT_CLIPS = {
    "solo": [f"{FANS}/fan_01.mp4"],
    "crew": [f"{FANS}/fan_01.mp4", f"{FANS}/fan_02.mp4"],
    "choir": [f"{FANS}/fan_0{i}.mp4" for i in range(1, 7)],
}
# what the studio may replay: the files a live run serves (glow/api.py RESULT_FILES, final.mp4 apart), the agents' own
# results, the planner's log (milestone 6, when it runs) and glow.verify's result with its contact sheet
REPLAY_FILES = ("sync.json", "sent.json", "pow.json", "crew.json", "choir.json", "hook.json", "planner.json",
                "edit.edl.json", "glow.json", "verify.json", "contact_sheet.jpg")
PHONE_FILES = ("sync.json", "sent.json")


class Refused(Exception):
    """The footage asked for is not there: nothing is run."""


def utc_now() -> str:
    """Now, ISO 8601 in UTC with a Z, to the second."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def rel(path: Path) -> str:
    """A path as the team sees it: relative to the repo folder."""
    path = Path(path)
    return str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def file_id(path: str | Path) -> dict:
    """Which file exactly: its path in the repo, size and SHA-256."""
    p = ROOT / path
    return {"path": rel(p), "bytes": p.stat().st_size, "sha256": sha256(p)}


def git_commit(root: Path | None = None) -> str | None:
    """The commit the backups are made from. The container has no git, so: $GLOW_GIT_COMMIT, else read .git/ (a clone
    or a worktree whose git folder is reachable), else ask git. None if none of them knows."""
    if os.environ.get("GLOW_GIT_COMMIT"):
        return os.environ["GLOW_GIT_COMMIT"].strip()
    root = root or ROOT
    try:
        dot = root / ".git"
        gitdir = Path(dot.read_text().split("gitdir:", 1)[1].strip()) if dot.is_file() else dot
        common = gitdir / (gitdir / "commondir").read_text().strip() if (gitdir / "commondir").exists() else gitdir
        head = (gitdir / "HEAD").read_text().strip()
        if not head.startswith("ref:"):
            return head                                                     # detached HEAD
        ref = head[4:].strip()
        for base in (gitdir, common):
            if (base / ref).is_file():
                return (base / ref).read_text().strip()
        for line in (common / "packed-refs").read_text().splitlines():
            if line.endswith(" " + ref):
                return line.split(" ", 1)[0]
    except (OSError, IndexError):
        pass
    try:
        out = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=5)
        return out.stdout.strip() if out.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def check_footage(kind: str, clips: list[str], metadata_path: Path) -> dict:
    """The footage in footage/ is the kind asked for, and every file the steps need is there. Returns the metadata."""
    if not metadata_path.exists():
        raise Refused(f"there is no {rel(metadata_path)}: get the footage first (docs/onboarding.md, step 4).")
    metadata = json.loads(metadata_path.read_text())
    simulated = "SIMULATED" in metadata.get("_note", "")
    if kind == "real" and simulated:
        raise Refused(f"there is no real footage here: {rel(metadata_path)} says the footage in footage/ is SIMULATED; "
                      "unpack the real footage into footage/ first (docs/onboarding.md, step 4), then run again.")
    if kind == "synthetic" and not simulated:
        raise Refused(f"{rel(metadata_path)} does not say SIMULATED, so footage/ holds real footage: "
                      "run with --footage real.")
    if not metadata.get("reference_audio"):
        raise Refused(f"{rel(metadata_path)} names no reference_audio, so SYNC has nothing to align the clips to.")
    needed = list(dict.fromkeys([*clips, metadata["reference_audio"]]))
    missing = [c for c in needed if not (ROOT / c).is_file()]
    if missing:
        raise Refused(f"missing {', '.join(missing)}: put the {kind} footage in footage/ (docs/onboarding.md, step 4), "
                      "or name other clips with --solo / --crew / --choir.")
    return metadata


def run_step(step: str, clips: list[str], part: dict, run_dir: Path, metadata_path: Path) -> tuple[dict, list[dict]]:
    """One demo flow through the orchestrator's public functions. Returns its report and its progress events, each
    with at_s: seconds after the run started."""
    t0 = time.perf_counter()
    events: list[dict] = []

    def on_step(event: dict) -> None:
        events.append({"at_s": round(time.perf_counter() - t0, 2), **event})

    def log(line: str) -> None:
        print(f"  {line}")

    paths = [ROOT / c for c in clips]
    common = {"run_dir": run_dir, "on_step": on_step, "log": log, "metadata_path": metadata_path}
    if step == "solo":
        report = orchestrator.run(paths[0], **common)
    elif step == "crew":
        report = orchestrator.run_crew(paths, **common)
    else:
        report = orchestrator.run_choir(paths, part, **common)
    failed = [c["name"] for c in report.get("checks", []) if not c["ok"]]
    # the last event as the live API sends it (glow/clips.py finish)
    events.append({"at_s": round(time.perf_counter() - t0, 2), "state": "finished", "ok": bool(report.get("ok")),
                   "problems": report.get("problems", []), "failed_checks": failed, "seconds": report.get("seconds", {})})
    return report, events


def why_refused(report: dict, run_dir: Path) -> str | None:
    """None if this run may become a backup: a valid EDL, rendered, every glow.verify check passed. Else why not."""
    if report.get("problems"):
        return "the EDL is not valid: " + "; ".join(report["problems"])
    checks = report.get("checks") or []
    if not checks:
        return "the edit was not rendered and checked"
    failed = [f"{c['name']} ({c['detail']})" for c in checks if not c["ok"]]
    if failed:
        return "failed check: " + "; ".join(failed)
    if not report.get("ok"):
        return "glow.verify did not pass the clip"
    if not (run_dir / "final.mp4").is_file():
        return f"there is no {rel(run_dir / 'final.mp4')}"
    return None


def soundtrack_dir(step: str, run_dir: Path) -> Path:
    """CREW / CHOIR: the folder of the phone whose sound is the soundtrack (crew.json / choir.json say which)."""
    plan = json.loads((run_dir / f"{step}.json").read_text())
    i = [c["key"] for c in plan["clips"]].index(plan["soundtrack"])
    return next((run_dir / "clips").glob(f"{i + 1:02d}_*"))


def stage_video(src: Path, dst: Path) -> Path:
    """Copy src next to dst (a hidden .tmp file) and check the copy is identical. Returns the copy."""
    tmp = dst.with_name(f".{dst.name}.tmp")
    shutil.copyfile(src, tmp)
    if sha256(tmp) != sha256(src):
        tmp.unlink()
        raise OSError(f"the copy of {rel(src)} differs from it")
    return tmp


def stage_replay(step: str, run_dir: Path, events: list[dict], dest: Path) -> Path:
    """Build demo/replay/<step>/ next to it (a hidden .new folder): the agents' JSON with a live run's file names, and
    events.json. CREW / CHOIR also keep every phone's sync.json and sent.json in clips/NN_<phone>/, and the soundtrack
    phone's at the top, so the studio loads all three steps the same way. Returns the folder."""
    tmp = dest.with_name(f".{dest.name}.new")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        for name in REPLAY_FILES:
            if (run_dir / name).is_file():
                shutil.copyfile(run_dir / name, tmp / name)
        if step in ("crew", "choir"):
            for phone in sorted(p for p in (run_dir / "clips").iterdir() if p.is_dir()):
                (tmp / "clips" / phone.name).mkdir(parents=True)
                for name in PHONE_FILES:
                    if (phone / name).is_file():
                        shutil.copyfile(phone / name, tmp / "clips" / phone.name / name)
            for name in PHONE_FILES:
                shutil.copyfile(soundtrack_dir(step, run_dir) / name, tmp / name)
        (tmp / "events.json").write_text(json.dumps(events, indent=1, ensure_ascii=False) + "\n")
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return tmp


def swap_in(tmp: Path, dest: Path) -> None:
    """Put a staged file or folder in place of the older one; a stopped script leaves the old one or the new one."""
    if tmp.is_file():
        os.replace(tmp, dest)
        return
    old = dest.with_name(f".{dest.name}.old")
    shutil.rmtree(old, ignore_errors=True)
    if dest.exists():
        os.replace(dest, old)
    os.replace(tmp, dest)
    shutil.rmtree(old, ignore_errors=True)


def publish(step: str, report: dict, events: list[dict], run_dir: Path, *, kind: str, metadata: dict,
            metadata_path: Path, clips: list[str], part: dict, commit: str | None) -> dict:
    """Copy a checked run into demo/ and return its manifest entry. Everything is staged first: if anything fails
    on the way, nothing in demo/ has changed."""
    demo = ROOT / "demo"
    video, replay_dir = demo / VIDEO[step], demo / "replay" / step
    staged: list[Path] = []
    try:
        staged.append(stage_replay(step, run_dir, events, replay_dir))
        staged.append(stage_video(run_dir / "final.mp4", video))
        edl = json.loads((run_dir / "edit.edl.json").read_text())
        officials = sorted({s["path"] for s in edl["sources"].values() if s["kind"] == "official"})
        footage = {
            "kind": kind,
            "simulated": "SIMULATED" in metadata.get("_note", ""),
            "note": metadata.get("_note"),
            "event": metadata.get("event"),
            "metadata": file_id(rel(metadata_path)),
            "reference": file_id(metadata["reference_audio"]),
            "clips": [file_id(c) for c in clips],
            "official": [file_id(p) for p in officials],
        }
        if step == "choir":
            footage["part"] = report.get("part") or part
        plan = report.get("plan")
        entry = {
            "step": step,
            "title": TITLE[step],
            "demo_step": DEMO_STEP[step],
            "label": LABEL,
            "file": rel(video),
            "bytes": staged[1].stat().st_size,
            "sha256": sha256(staged[1]),
            "duration_s": edl["metrics"]["duration_s"],
            "simulated": footage["simulated"],
            "made_at": utc_now(),
            "git_commit": commit,
            "plan": plan.get("used", "rules") if isinstance(plan, dict) else (plan or "rules"),
            "footage": footage,
            "replay": {"dir": rel(replay_dir), "events": rel(replay_dir / "events.json"),
                       "files": sorted(str(p.relative_to(staged[0])) for p in staged[0].rglob("*") if p.is_file())},
            "verify": {"ok": True, "checks": [{k: c[k] for k in ("name", "ok", "detail")} for c in report["checks"]]},
            "lines": report.get("lines", []),
            "seconds": report.get("seconds", {}),
            "run_dir": rel(run_dir),
        }
    except BaseException:
        for tmp in staged:
            if tmp.is_file():
                tmp.unlink()
            else:
                shutil.rmtree(tmp, ignore_errors=True)
        raise
    swap_in(staged[1], video)
    swap_in(staged[0], replay_dir)
    return entry


def load_manifest(path: Path) -> dict:
    manifest = json.loads(path.read_text()) if path.exists() else {}
    manifest.setdefault("backups", {})
    return manifest


def write_manifest(path: Path, manifest: dict) -> None:
    manifest = {
        "_note": ("Backups of the demo steps, made by scripts/make_backups.py (docs/demo-runbook.md). Each is a real GLOW "
                  "run, rendered and checked by glow.verify before the demo. Show one only labelled \"" + LABEL + "\", "
                  "never as live; \"simulated\": true means it was made from the synthetic footage. Git-ignored."),
        "label": LABEL,
        **{k: v for k, v in manifest.items() if k not in ("_note", "label")},
    }
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    os.replace(tmp, path)


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Render, check and keep a backup of every demo step (docs/demo-runbook.md).")
    p.add_argument("--footage", choices=("synthetic", "real"), default="synthetic",
                   help="which footage footage/ must hold (footage/metadata.json says SIMULATED or not)")
    p.add_argument("--only", nargs="+", choices=STEPS, help="make only these backups (default: all three)")
    p.add_argument("--solo", metavar="CLIP", help=f"the solo clip (default {DEFAULT_CLIPS['solo'][0]})")
    p.add_argument("--crew", nargs="+", metavar="CLIP", help="the friends' clips (default fan_01 fan_02)")
    p.add_argument("--choir", nargs="+", metavar="CLIP", help="the phones for CHOIR (default fan_01 ... fan_06)")
    p.add_argument("--section", default="chorus", help="the part of the song for CHOIR (default chorus)")
    args = p.parse_args(argv)
    for name in ("crew", "choir"):
        if getattr(args, name) is not None and len(getattr(args, name)) < 2:
            p.error(f"--{name} needs at least 2 clips")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    steps = [s for s in STEPS if s in (args.only or STEPS)]
    clips = {"solo": [args.solo] if args.solo else DEFAULT_CLIPS["solo"],
             "crew": args.crew or DEFAULT_CLIPS["crew"], "choir": args.choir or DEFAULT_CLIPS["choir"]}
    part = {"section": args.section}
    metadata_path = ROOT / "footage" / "metadata.json"
    try:
        metadata = check_footage(args.footage, [c for s in steps for c in clips[s]], metadata_path)
    except Refused as why:
        print(f"make_backups: {why}", file=sys.stderr)
        return 2

    base = ROOT / "runs" / "backups" / datetime.now().strftime("%Y%m%d-%H%M%S")
    manifest_path = ROOT / "demo" / "backups.json"
    commit = git_commit()
    if commit is None:
        print("note: no git commit found (set GLOW_GIT_COMMIT); the manifest says null")
    print(f"backups of {', '.join(steps)} from the {args.footage} footage, runs in {rel(base)}/")
    failed: list[str] = []
    for step in steps:
        run_dir = base / step
        print(f"\n== {step}: {TITLE[step]}")
        try:
            report, events = run_step(step, clips[step], part, run_dir, metadata_path)
        except Exception as error:      # CrewError, ChoirError or a bug: this step fails, the others still run
            print(f"FAIL  {step}: {type(error).__name__}: {error}")
            print(f"REFUSED  no backup written for {step}; any older one is kept")
            failed.append(step)
            continue
        for c in report.get("checks", []):
            print(f"{'PASS' if c['ok'] else 'FAIL'}  {c['name']:<18} {c['detail']}")
        why = why_refused(report, run_dir)
        if why:
            print(f"REFUSED  {step}: {why}. No backup written for {step}; any older one is kept.")
            failed.append(step)
            continue
        try:
            entry = publish(step, report, events, run_dir, kind=args.footage, metadata=metadata,
                            metadata_path=metadata_path, clips=clips[step], part=part, commit=commit)
        except Exception as error:
            print(f"REFUSED  {step}: copying it into demo/ failed ({type(error).__name__}: {error}). "
                  f"No backup written for {step}; any older one is kept.")
            failed.append(step)
            continue
        manifest = load_manifest(manifest_path)
        manifest["backups"][step] = entry
        manifest["updated_at"] = entry["made_at"]
        write_manifest(manifest_path, manifest)
        print(f"WROTE  {entry['file']} ({entry['duration_s']} s, {entry['bytes'] / 1e6:.1f} MB, "
              f"simulated: {str(entry['simulated']).lower()}), {entry['replay']['dir']}/, {rel(manifest_path)}")

    print()
    if failed:
        print(f"NOT WRITTEN: {', '.join(failed)} (see above). Written: {', '.join(s for s in steps if s not in failed) or 'none'}.")
        return 1
    print(f"ALL BACKUPS WRITTEN AND CHECKED: {', '.join(steps)}. Watch and listen to each before the demo.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
