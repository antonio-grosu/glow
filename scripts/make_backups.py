"""Backups of every demo step (CLAUDE.md §10 step 6, BE-28): render, check, copy into demo/, write the manifest.

    docker compose run --rm -e GLOW_GIT_COMMIT=$(git describe --always --dirty) glow python scripts/make_backups.py \
        [--footage synthetic|real] [--only solo crew choir]
    python3 scripts/make_backups.py --check          # are demo/ and demo/backups.json still the same? (no Docker needed)

Runs the demo flows on the footage in footage/, each in its own folder under runs/backups/<time>/<step>/:
  solo   orchestrator.run on fan_01                              -> demo/backup_render.mp4   (CLAUDE.md §10 steps 1-3)
  choir  orchestrator.run_choir on fan_01 ... fan_06, the chorus -> demo/backup_choir.mp4    (§10 step 4)
  crew   orchestrator.run_crew on fan_01 + fan_02 (two friends)  -> demo/backup_crew.mp4     (step 4b, not in §10)
(the same phones as tests/test_crew.py and tests/test_choir.py; --solo / --crew / --choir pick others).

Each run renders its edit and checks it with glow.verify. Only a run whose checks ALL pass is copied into demo/:
  - the checked video, and a labelled copy to show on stage (demo/backup_<x>.labelled.mp4): the same picture with
    "ÎNREGISTRARE DE REZERVĂ · filmări simulate" burned in for the whole clip, the sound copied unchanged;
  - demo/replay/<step>/: the agents' JSON with the names a live run serves (/api/runs/<id>/files/<name>), plus
    events.json, the run's progress events in the order and at the time they happened (docs/demo-runbook.md, FE-23);
  - its entry in demo/backups.json: files with their SHA-256, footage, made at, simulated, the glow.verify result, the
    git commit ("-dirty" when the code had uncommitted changes), and the machine it ran on with the run's total_s.
The timings (the entry's seconds, events.json's at_s) are that machine's, real and never rescaled: make the backups on
the demo laptop, with nothing else running (docs/demo-runbook.md).
The videos, the replay folder and the manifest are swapped in as one step: if any part fails, the older backup of that
step is put back. A step that fails writes nothing and the script exits 1. Exit 2: the footage asked for is not
there, or demo/backups.json cannot be read (nothing is run). --check exits 1 if a file no longer matches the manifest.

Honesty (CLAUDE.md §4.5): a backup is shown only labelled "înregistrare de rezervă", never as live; one made from the
synthetic footage is "simulated": true, like the footage. Everything this writes is git-ignored. No API key needed.
Only the standard library is imported at the top, so --check runs with any Python 3.9+ (macOS has one).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

LABEL = "înregistrare de rezervă"
BADGE = ["ÎNREGISTRARE DE REZERVĂ"]                      # burned into the labelled copy, for the whole clip
BADGE_SIMULATED = "filmări simulate"                     # its second line, when the footage is simulated
STEPS = ("solo", "choir", "crew")                        # in the order of the demo (docs/demo-runbook.md)
VIDEO = {"solo": "backup_render.mp4", "crew": "backup_crew.mp4", "choir": "backup_choir.mp4"}
TITLE = {
    "solo": "One fan's clip edited by GLOW: SYNC -> SENT -> POW -> HOOK",
    "crew": "CREW: two friends' clips of the same moment, one multi-angle edit",
    "choir": "CHOIR: one clip from all the phones at the chorus",
}
# the demo's step numbers: CLAUDE.md §10's, CREW (not in §10) is 4b; docs/demo-runbook.md uses the same
DEMO_STEP = {
    "solo": ("1-3", "upload, the agents live, before/after"),
    "choir": ("4", "CHOIR: one clip from all the phones at the same chorus"),
    "crew": ("4b", "CREW: friends' angles merged (not in CLAUDE.md §10)"),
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
    """The footage asked for is not there, or demo/backups.json cannot be read: nothing is run."""


class Mixed(Exception):
    """A swap failed and the older backup could not be put back in full: demo/ may hold parts of two backups."""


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


def tree_sha256(folder: Path) -> str:
    """One SHA-256 for a folder: every file's path and SHA-256, sorted."""
    files = sorted(p for p in folder.rglob("*") if p.is_file())
    return hashlib.sha256("".join(f"{p.relative_to(folder)}\0{sha256(p)}\n" for p in files).encode()).hexdigest()


def file_id(path: str | Path) -> dict:
    """Which file exactly: its path in the repo, size and SHA-256."""
    p = ROOT / path
    return {"path": rel(p), "bytes": p.stat().st_size, "sha256": sha256(p)}


# ------------------------------------------------------------------------------------------------ git
def _git(root: Path, *args: str) -> str | None:
    """git's answer, or None when there is no git (the container) or it fails."""
    try:
        out = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def _read_head(root: Path) -> str | None:
    """HEAD's commit read from .git/ without git (a clone, or a worktree whose git folder is reachable)."""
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
    return None


def git_state(root: Path | None = None) -> tuple[str | None, bool | None]:
    """(commit, dirty) of the code the backups are made from. dirty: True with uncommitted changes to tracked files,
    None when it cannot be told.
    - $GLOW_GIT_COMMIT first (the container has no git): `git describe --always --dirty` gives "93426be" or
      "93426be-dirty"; a bare 40-character `git rev-parse HEAD` says nothing about the tree, so dirty is None.
    - else HEAD read from .git/; dirty from `git status` where git exists, else None."""
    env = os.environ.get("GLOW_GIT_COMMIT", "").strip()
    if env:
        dirty = True if env.endswith("-dirty") else (None if re.fullmatch(r"[0-9a-f]{40}", env) else False)
        return env.removesuffix("-dirty"), dirty
    root = root or ROOT
    commit = _read_head(root) or _git(root, "rev-parse", "HEAD")
    status = _git(root, "status", "--porcelain", "--untracked-files=no") if commit else None
    return commit, None if status is None else status != ""


def commit_label(commit: str | None, dirty: bool | None) -> str:
    """'93426be', '93426be-dirty', '93426be (clean tree unknown)' or 'unknown commit'."""
    if not commit:
        return "unknown commit"
    short = commit[:7] if re.fullmatch(r"[0-9a-f]{40}", commit) else commit
    return short + ("-dirty" if dirty else "" if dirty is False else " (clean tree unknown)")


def same_commit(a: str, b: str) -> bool:
    """Two commits written short or long (or as `git describe`'s tag-N-g<sha>) are the same one."""
    a, b = (m.group(1) if (m := re.search(r"-g([0-9a-f]{7,40})$", c)) else c for c in (a, b))
    return a.startswith(b) or b.startswith(a)


# ------------------------------------------------------------------------------------------------ footage, manifest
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


def load_manifest(path: Path) -> dict:
    """The manifest, or an empty one if there is none. Refused if it cannot be read: a manifest we cannot read is never
    written over (it would lose the entries of the steps not made this time)."""
    if not path.exists():
        return {"backups": {}}
    try:
        manifest = json.loads(path.read_text())
    except (OSError, ValueError) as error:
        raise Refused(f"{rel(path)} cannot be read ({error}): move it away or fix it, then run again.") from error
    if not isinstance(manifest, dict) or not isinstance(manifest.setdefault("backups", {}), dict):
        raise Refused(f"{rel(path)} is not a backups manifest (no \"backups\" object): move it away, then run again.")
    return manifest


def write_manifest(path: Path, manifest: dict) -> None:
    """Write the manifest in one step (a hidden .tmp file, then a rename)."""
    manifest = {
        "_note": ("Backups of the demo steps, made by scripts/make_backups.py (docs/demo-runbook.md). Each is a real GLOW "
                  "run, rendered and checked by glow.verify before the demo. On stage, play the labelled copy; never "
                  "show a backup as live. \"simulated\": true means it was made from the synthetic footage. "
                  "Check it with: python3 scripts/make_backups.py --check. Git-ignored."),
        "label": LABEL,
        **{k: v for k, v in manifest.items() if k not in ("_note", "label")},
    }
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    os.replace(tmp, path)


# ------------------------------------------------------------------------------------------------ one run
def run_step(step: str, clips: list[str], part: dict, run_dir: Path, metadata_path: Path,
             event_line: str | None = None) -> tuple[dict, list[dict]]:
    """One demo flow through the orchestrator's public functions. Returns its report and its progress events, each
    with at_s: seconds after the run started. The first event names the event, as the live API's does."""
    from glow import orchestrator

    t0 = time.perf_counter()
    events: list[dict] = [{"at_s": 0.0, "step": "event", "state": "done", "line": event_line}] if event_line else []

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


def event_line(metadata: dict, simulated: bool) -> str | None:
    """The event as the studio shows it, from the footage's metadata (the live API names it the same way)."""
    name = metadata.get("event")
    return f"{name} (simulat)" if name and simulated else name


def load_average() -> list[float]:
    """The 1-, 5- and 15-minute load averages (in Docker: the VM's)."""
    return [round(x, 2) for x in os.getloadavg()]


def machine(load_before: list[float]) -> dict:
    """What a step's timings were measured on, with the load before and after it (a busy machine is slow). In Docker,
    the cores and RAM are the VM's."""
    from scripts.timings import cpu_model, os_name, ram_gb      # imports glow: not at the top, --check needs no glow
    return {"cpu": cpu_model(), "cores": os.cpu_count(), "ram_gb": ram_gb(), "os": os_name(),
            "docker": Path("/.dockerenv").exists(), "load_before": load_before, "load_after": load_average()}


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


# ------------------------------------------------------------------------------------------------ staging
def soundtrack_dir(step: str, run_dir: Path) -> Path:
    """CREW / CHOIR: the folder of the phone whose sound is the soundtrack (crew.json / choir.json say which)."""
    plan = json.loads((run_dir / f"{step}.json").read_text())
    i = [c["key"] for c in plan["clips"]].index(plan["soundtrack"])
    return next((run_dir / "clips").glob(f"{i + 1:02d}_*"))


def staging(dest: Path, suffix: str) -> Path:
    """Where a new file or folder is prepared next to dest (hidden, git-ignored): .<name>.tmp, .<name>.new"""
    return dest.with_name(f".{dest.name}.{suffix}")


def stage_video(src: Path, dst: Path) -> Path:
    """Copy src next to dst and check the copy is identical. Returns the copy."""
    tmp = staging(dst, "tmp")
    shutil.copyfile(src, tmp)
    if sha256(tmp) != sha256(src):
        tmp.unlink()
        raise OSError(f"the copy of {rel(src)} differs from it")
    return tmp


def _audio_md5(path: Path) -> str:
    out = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a", "-c", "copy", "-f", "md5", "-"],
                         capture_output=True, text=True, check=True)
    return out.stdout.strip()


def _frames(path: Path) -> int:
    """The video's frame count. Plain value output: ffmpeg 7.1's ffprobe prints "636," with -of csv=p=0."""
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries",
                          "stream=nb_read_packets", "-of", "default=nw=1:nk=1", str(path)],
                         capture_output=True, text=True, check=True)
    return int(out.stdout.strip())


def stage_labelled(src: Path, dst: Path, lines: list[str], size: tuple[int, int], work: Path) -> Path:
    """The copy to show on stage: src's picture with `lines` burned in top left for the whole clip (glow.overlays'
    badge, the caption font), re-encoded like the renderer does; the sound copied unchanged. Checked: same frames, the
    same sound packets. Returns it, next to dst."""
    from glow import media
    from glow.overlays import badge_png
    from glow.render import VIDEO_ARGS

    work.mkdir(parents=True, exist_ok=True)
    png = work / "backup_label.png"
    badge_png(lines, *size).save(png)
    tmp = staging(dst, "tmp")
    media.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-i", str(png), "-filter_complex",
               "[0:v][1:v]overlay=0:0[v]", "-map", "[v]", "-map", "0:a", *VIDEO_ARGS, "-c:a", "copy",
               "-movflags", "+faststart", "-f", "mp4", str(tmp)])
    if _frames(tmp) != _frames(src) or _audio_md5(tmp) != _audio_md5(src):
        tmp.unlink()
        raise OSError(f"the labelled copy of {rel(src)} does not have the same frames and sound")
    return tmp


def stage_replay(step: str, run_dir: Path, events: list[dict], dest: Path) -> Path:
    """Build demo/replay/<step>/ next to it: the agents' JSON with a live run's file names, and events.json. CREW /
    CHOIR also keep every phone's sync.json and sent.json in clips/NN_<phone>/, and the soundtrack phone's at the top,
    so the studio loads all three steps the same way. Returns the folder."""
    tmp = staging(dest, "new")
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


# ------------------------------------------------------------------------------------------------ swapping in
def _old(dest: Path) -> Path:
    """Where the older file or folder waits while the new one goes in: .<name>.old"""
    return dest.with_name(f".{dest.name}.old")


def _remove(path: Path) -> None:
    """Delete a file or a folder; any failure is raised."""
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    elif path.exists() or path.is_symlink():
        path.unlink()


def clear_leftovers(dests: list[Path]) -> None:
    """Remove the .old paths an interrupted earlier run left, before anything is swapped; fail loudly if one stays."""
    for dest in dests:
        old = _old(dest)
        if old.exists() or old.is_symlink():
            try:
                _remove(old)
            except OSError as error:
                raise OSError(f"a leftover {rel(old)} from an earlier run cannot be removed ({error}); "
                              "remove it by hand, then run again") from error


def swap_all(pairs: list[tuple[Path, Path]], finish) -> None:
    """Put every staged file or folder in place of its older one, then finish() (the manifest write), as one step. If
    anything fails, the new ones are taken out and the older ones put back, then the error is raised again; if that
    fails too, Mixed is raised. On success the older ones are deleted."""
    done: list[tuple[Path, Path | None]] = []                  # (dest, where its older one waits, or None)
    try:
        for staged, dest in pairs:
            if dest.exists():
                os.replace(dest, _old(dest))
                done.append((dest, _old(dest)))
            else:
                done.append((dest, None))
            os.replace(staged, dest)
        finish()
    except BaseException as error:
        stuck = []
        for dest, old in reversed(done):
            try:
                _remove(dest)
                if old is not None:
                    os.replace(old, dest)
            except OSError as undo:
                stuck.append(f"{rel(dest)} ({undo})")
        for staged, _ in pairs:                                # what was not moved in yet
            if staged.is_dir():
                shutil.rmtree(staged, ignore_errors=True)
            else:
                staged.unlink(missing_ok=True)
        if stuck:
            raise Mixed(f"{type(error).__name__}: {error}; the older backup could not be put back: "
                        + "; ".join(stuck)) from error
        raise
    for _, old in done:
        if old is not None:
            try:
                _remove(old)
            except OSError as error:
                print(f"note: could not delete {rel(old)} ({error}); the next run asks to remove it")


def publish(step: str, report: dict, events: list[dict], run_dir: Path, *, kind: str, metadata: dict,
            metadata_path: Path, clips: list[str], part: dict, commit: str | None, dirty: bool | None,
            ran_on: dict | None = None) -> dict:
    """Copy a checked run into demo/ and update the manifest; return its entry. First every check that can fail
    (leftovers, the manifest, the copies), then one swap that puts the older backup back if any part of it fails."""
    demo = ROOT / "demo"
    manifest_path = demo / "backups.json"
    video, replay_dir = demo / VIDEO[step], demo / "replay" / step
    labelled = video.with_name(video.stem + ".labelled.mp4")
    staged: list[Path] = []
    try:
        clear_leftovers([video, labelled, replay_dir])
        manifest = load_manifest(manifest_path)
        edl = json.loads((run_dir / "edit.edl.json").read_text())
        simulated = "SIMULATED" in metadata.get("_note", "")
        badge = BADGE + ([BADGE_SIMULATED] if simulated else [])
        staged.append(stage_replay(step, run_dir, events, replay_dir))
        staged.append(stage_video(run_dir / "final.mp4", video))
        staged.append(stage_labelled(run_dir / "final.mp4", labelled, badge,
                                     (edl["output"]["width"], edl["output"]["height"]), run_dir))
        officials = sorted({s["path"] for s in edl["sources"].values() if s["kind"] == "official"})
        footage = {
            "kind": kind,
            "simulated": simulated,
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
        number, what = DEMO_STEP[step]
        entry = {
            "step": step,
            "demo_step": number,
            "demo_step_title": what,
            "title": TITLE[step],
            "label": LABEL,
            "file": rel(video),
            "bytes": staged[1].stat().st_size,
            "sha256": sha256(staged[1]),
            "labelled": {"file": rel(labelled), "bytes": staged[2].stat().st_size, "sha256": sha256(staged[2]),
                         "badge": " · ".join(badge),
                         "note": "the checked file with the badge burned in for the whole clip; sound copied unchanged"},
            "duration_s": edl["metrics"]["duration_s"],
            "simulated": simulated,
            "made_at": utc_now(),
            "git_commit": commit,
            "git_dirty": dirty,
            "plan": plan.get("used", "rules") if isinstance(plan, dict) else (plan or "rules"),
            "footage": footage,
            "replay": {"dir": rel(replay_dir), "events": rel(replay_dir / "events.json"), "sha256": tree_sha256(staged[0]),
                       "files": sorted(str(p.relative_to(staged[0])) for p in staged[0].rglob("*") if p.is_file())},
            "verify": {"ok": True, "checks": [{k: c[k] for k in ("name", "ok", "detail")} for c in report["checks"]]},
            "lines": report.get("lines", []),
            "seconds": report.get("seconds", {}),
            "total_s": events[-1]["at_s"],          # start to "finished": how long replaying events.json at at_s takes
            "machine": ran_on,
            "run_dir": rel(run_dir),
        }
        manifest["backups"][step] = entry
        manifest["updated_at"] = entry["made_at"]
    except BaseException:
        for tmp in staged:
            if tmp.is_dir():
                shutil.rmtree(tmp, ignore_errors=True)
            else:
                tmp.unlink(missing_ok=True)
        raise
    swap_all([(staged[1], video), (staged[2], labelled), (staged[0], replay_dir)],
             lambda: write_manifest(manifest_path, manifest))
    return entry


# ------------------------------------------------------------------------------------------------ --check
def check(manifest_path: Path) -> int:
    """Is every backup in demo/ still the one the manifest describes? One line per backup, one per problem. Exit 1 on
    a missing or changed file; a backup made from uncommitted code is a warning."""
    problems: list[str] = []
    warnings: list[str] = []
    if not manifest_path.exists():
        print(f"PROBLEM  there is no {rel(manifest_path)}: run make_backups")
        return 1
    try:
        manifest = load_manifest(manifest_path)
    except Refused as why:
        print(f"PROBLEM  {why}")
        return 1
    backups = manifest["backups"]
    if not backups:
        problems.append(f"{rel(manifest_path)} lists no backup: run make_backups")
    current, _ = git_state()
    for step in sorted(backups, key=lambda s: STEPS.index(s) if s in STEPS else len(STEPS)):
        e = backups[step]
        before = len(problems)
        files = [e] + ([e["labelled"]] if e.get("labelled") else [])
        if not e.get("labelled"):
            problems.append(f"{step}: the manifest has no labelled copy (an older make_backups made it): "
                            "run make_backups again")
        for f in files:
            path, name = ROOT / f["file"], Path(f["file"]).name
            if not path.is_file():
                problems.append(f"{name} is missing: run make_backups again")
            elif path.stat().st_size != f["bytes"] or sha256(path) != f["sha256"]:
                problems.append(f"{name} was replaced after make_backups ran: run make_backups again")
        replay = ROOT / e["replay"]["dir"]
        if not replay.is_dir():
            problems.append(f"{e['replay']['dir']}/ is missing: run make_backups again")
        elif e["replay"].get("sha256") and tree_sha256(replay) != e["replay"]["sha256"]:
            problems.append(f"{e['replay']['dir']}/ was changed after make_backups ran: run make_backups again")
        if not e["verify"]["ok"] or not all(c["ok"] for c in e["verify"]["checks"]):
            problems.append(f"{step}: the manifest says a glow.verify check failed: run make_backups again")
        commit, dirty = e.get("git_commit"), e.get("git_dirty")
        if dirty:
            warnings.append(f"{step}: made from uncommitted code ({commit_label(commit, dirty)}): "
                            "commit, then run make_backups again")
        elif dirty is None:
            warnings.append(f"{step}: whether the code had uncommitted changes is not known; next time run make_backups "
                            "with GLOW_GIT_COMMIT=$(git describe --always --dirty)")
        if commit and current and not same_commit(commit, current):
            warnings.append(f"{step}: made from {commit_label(commit, dirty)}, but this checkout is at {current[:7]}")
        if len(problems) == before:
            print(f"OK       {step:<5} {'(step ' + str(e.get('demo_step', '?')) + ')':<11} {e['file']} + labelled copy, "
                  f"{e['duration_s']} s, made {e['made_at']}"
                  + (f" in {e['total_s']:.0f} s" if e.get("total_s") is not None else "")
                  + f", {'simulated' if e['simulated'] else 'REAL footage'}, "
                  f"{commit_label(commit, dirty)}")
    for line in problems:
        print(f"PROBLEM  {line}")
    for line in warnings:
        print(f"WARNING  {line}")
    if problems:
        print(f"BACKUPS NOT OK: {len(problems)} problem(s)")
        return 1
    print("BACKUPS OK" + (f" ({len(warnings)} warning(s))" if warnings else ""))
    return 0


# ------------------------------------------------------------------------------------------------ main
def parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Render, check and keep a backup of every demo step (docs/demo-runbook.md).")
    p.add_argument("--check", action="store_true", help="only check that demo/ still matches demo/backups.json")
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
    manifest_path = ROOT / "demo" / "backups.json"
    if args.check:
        return check(manifest_path)
    steps = [s for s in STEPS if s in (args.only or STEPS)]
    clips = {"solo": [args.solo] if args.solo else DEFAULT_CLIPS["solo"],
             "crew": args.crew or DEFAULT_CLIPS["crew"], "choir": args.choir or DEFAULT_CLIPS["choir"]}
    part = {"section": args.section}
    metadata_path = ROOT / "footage" / "metadata.json"
    try:
        metadata = check_footage(args.footage, [c for s in steps for c in clips[s]], metadata_path)
        load_manifest(manifest_path)
    except Refused as why:
        print(f"make_backups: {why}", file=sys.stderr)
        return 2

    base = ROOT / "runs" / "backups" / datetime.now().strftime("%Y%m%d-%H%M%S")
    commit, dirty = git_state()
    if commit is None:
        print("note: no git commit found (set GLOW_GIT_COMMIT=$(git describe --always --dirty)); the manifest says null")
    elif dirty:
        print(f"WARNING: the code has uncommitted changes: the manifest records {commit_label(commit, dirty)}")
    elif dirty is None:
        print("note: cannot tell whether the code has uncommitted changes "
              "(set GLOW_GIT_COMMIT=$(git describe --always --dirty))")
    print(f"backups of {', '.join(steps)} from the {args.footage} footage, runs in {rel(base)}/")
    line = event_line(metadata, "SIMULATED" in metadata.get("_note", ""))
    failed: list[str] = []
    for step in steps:
        run_dir = base / step
        print(f"\n== {step} (demo step {DEMO_STEP[step][0]}): {TITLE[step]}")
        load_before = load_average()
        try:
            report, events = run_step(step, clips[step], part, run_dir, metadata_path, line)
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
                            metadata_path=metadata_path, clips=clips[step], part=part, commit=commit, dirty=dirty,
                            ran_on=machine(load_before))
        except Mixed as error:
            print(f"FAILED  {step}: copying it into demo/ failed and was not fully undone ({error}). "
                  f"demo/ may now hold parts of two {step} backups: fix that, then run make_backups again.")
            failed.append(step)
            continue
        except Exception as error:          # Refused (the manifest), OSError, ffmpeg: nothing was swapped in
            print(f"REFUSED  {step}: copying it into demo/ failed ({type(error).__name__}: {error}). "
                  f"No backup written for {step}; any older one is kept.")
            failed.append(step)
            continue
        print(f"WROTE  {entry['file']} + {entry['labelled']['file']} ({entry['duration_s']} s, "
              f"simulated: {str(entry['simulated']).lower()}), {entry['replay']['dir']}/, {rel(manifest_path)}; "
              f"the run took {entry['total_s']:.0f} s (load {load_before[0]} before)")

    print()
    if failed:
        print(f"NOT WRITTEN: {', '.join(failed)} (see above). Written: {', '.join(s for s in steps if s not in failed) or 'none'}.")
        return 1
    print(f"ALL BACKUPS WRITTEN AND CHECKED: {', '.join(steps)}. Watch and listen to each before the demo; "
          "then: python3 scripts/make_backups.py --check")
    return 0


if __name__ == "__main__":
    sys.exit(main())
