"""Timings of the whole chain against the 2-minute target (CLAUDE.md section 7): clip by clip, step by step.

    docker compose run --rm glow python scripts/timings.py [clips or folders ...] [--runs N] [--out DIR]
        [--label "demo laptop"] [--footage synthetic|real|...] [--metadata footage/metadata.json]
        [--flows single,crew,choir] [--crew-size 4] [--choir-section chorus] [--busy-load L] [--no-warmup]

Every clip goes through glow.orchestrator.run with the render and the checks, as on stage, twice per --runs:
  cold   an empty reference cache, as for the first clip of an event: SYNC's fingerprint of the whole reference, the
         decoded reference sound and the music map are all computed and stored;
  warm   the same cache again, as for every later clip: all of that is read back (glow/refcache.py).
The cold run's cache is a new folder inside --out, removed after each clip: runs/cache/ref is never read, written or
deleted, so the shared cache (and anyone else's run) is never touched. Before a cold run the in-process memory of file
hashes and ffprobe results is also cleared, as in a freshly started server.

CREW (the first --crew-size clips) and CHOIR (all clips, the --choir-section part) are timed the same way, as separate
rows; a flow that is not possible on the footage gets a row that says why.

For each run it keeps report["seconds"] (each step), the wall time around the call (what the fan waits; the
difference is the EDL writing and validation, which have no step of their own: "other"), the CPU seconds, the clip's
and the edit's length (ffprobe), whether every glow.verify check passed, and the load average before and after. Other
work on the machine slows every step down: a run is flagged "busy" when the 1-minute load average was above --busy-load
(default: a quarter of the cores) before it, or above twice that after it (the run itself adds a few). A busy number is
never the machine's normal speed.

Writes DIR/timings.json (every number, every run) and DIR/timings.md (the Markdown table it prints) and keeps every
run's folder (renders included) in DIR. Default DIR: runs/timings/<time>/. Numbers are medians over --runs; PASS means
every run of that row, cold and warm, finished within 120 s. The slowest step is the one with the most seconds in the
cold run (the worst case).
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import platform
import resource
import shutil
import statistics
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from glow import media, orchestrator, refcache  # noqa: E402
from glow.media import show_path  # noqa: E402

TARGET_S = 120.0
STEPS = {"single": ["constant_fps", "sync", "sent", "pow", "hook", "render", "verify"],
         "crew": ["constant_fps", "sync", "sent", "crew", "hook", "render", "verify"],
         "choir": ["constant_fps", "sync", "sent", "choir", "hook", "render", "verify"]}
VIDEO = {".mp4", ".mov", ".m4v", ".mkv", ".webm"}
clock = time.perf_counter                 # tests replace it to fake long runs


# ------------------------------------------------------------------ the machine
def _git(*args: str) -> str | None:
    try:
        p = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return p.stdout.strip() if p.returncode == 0 else None


def _commit_from_files() -> str | None:
    """HEAD's commit read from .git without git (the Docker image has no git); None if .git is out of reach, as in a
    worktree whose real .git folder is not mounted into the container."""
    git = ROOT / ".git"
    if git.is_file():
        git = Path(git.read_text().split("gitdir:", 1)[-1].strip())
    if not (git / "HEAD").exists():
        return None
    common = git / (git / "commondir").read_text().strip() if (git / "commondir").exists() else git
    head = (git / "HEAD").read_text().strip()
    if not head.startswith("ref:"):
        return head
    ref = head[4:].strip()
    if (common / ref).exists():
        return (common / ref).read_text().strip()
    packed = common / "packed-refs"
    for line in packed.read_text().splitlines() if packed.exists() else []:
        if line.endswith(" " + ref):
            return line.split()[0]
    return None


def commit() -> str:
    """The code being timed: GLOW_GIT_COMMIT if set (pass `git describe --always --dirty` into Docker), else git's
    HEAD with "-dirty" when files changed, else HEAD read from .git (dirty unknown), else "unknown"."""
    if os.environ.get("GLOW_GIT_COMMIT"):
        return os.environ["GLOW_GIT_COMMIT"]
    head = _git("rev-parse", "--short=12", "HEAD")
    if head:
        dirty = _git("status", "--porcelain", "--untracked-files=no")
        return head + ("-dirty" if dirty else "")
    head = _commit_from_files()
    return f"{head[:12]} (dirty unknown: no git)" if head else "unknown (no git here: set GLOW_GIT_COMMIT)"


def code_sha256() -> str:
    """sha256 over glow/**/*.py: names the exact code timed even where git cannot."""
    h = hashlib.sha256()
    for p in sorted((ROOT / "glow").rglob("*.py")):
        h.update(str(p.relative_to(ROOT)).encode() + b"\0" + p.read_bytes())
    return h.hexdigest()[:16]


def cpu_model() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.lower().startswith(("model name", "hardware", "cpu model")):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    if sys.platform == "darwin":
        out = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True)
        if out.returncode == 0:
            return out.stdout.strip()
    return platform.processor() or platform.machine()


def ram_gb() -> float | None:
    try:
        return round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30, 1)
    except (ValueError, OSError, AttributeError):
        return None


def os_name() -> str:
    pretty = ""
    with contextlib.suppress(OSError):
        for line in Path("/etc/os-release").read_text().splitlines():
            if line.startswith("PRETTY_NAME="):
                pretty = line.split("=", 1)[1].strip('"')
    return f"{pretty} ({platform.platform()})" if pretty else platform.platform()


def machine(label: str, busy_load: float) -> dict:
    """What the numbers were measured on. In Docker, the CPU, cores, RAM and load average are the host's; the OS line
    is the container's distro on the host's kernel."""
    usable = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count()
    return {"label": label, "cpu": cpu_model(), "cores": os.cpu_count(), "cores_usable": usable, "ram_gb": ram_gb(),
            "os": os_name(), "python": platform.python_version(), "docker": Path("/.dockerenv").exists(),
            "commit": commit(), "code_sha256": code_sha256(), "busy_load": busy_load}


def load() -> list[float]:
    return [round(x, 2) for x in os.getloadavg()]


def is_busy(before: list[float], after: list[float], busy_load: float) -> bool:
    """Other work was running: the 1-minute load average above busy_load before the run, or above twice that after."""
    return before[0] > busy_load or after[0] > 2 * busy_load


def cpu_seconds() -> float:
    """CPU seconds used so far by this process and its finished children (ffmpeg)."""
    me, kids = resource.getrusage(resource.RUSAGE_SELF), resource.getrusage(resource.RUSAGE_CHILDREN)
    return me.ru_utime + me.ru_stime + kids.ru_utime + kids.ru_stime


# ------------------------------------------------------------------ inputs
def find_clips(args: list[str]) -> list[Path]:
    """Video files named, plus the videos in every folder named (sorted, not recursive). Default: footage/fans/."""
    out: list[Path] = []
    for a in args or [str(ROOT / "footage" / "fans")]:
        p = Path(a)
        if p.is_dir():
            out += sorted(f for f in p.iterdir() if f.suffix.lower() in VIDEO and not f.name.startswith("."))
        elif p.is_file():
            out.append(p)
        else:
            sys.exit(f"no such clip or folder: {a}")
    if not out:
        sys.exit(f"no video files in {', '.join(args) or 'footage/fans'}: see README.md (scripts/use_synthetic_footage.py)")
    return out


def footage_label(metadata: Path) -> tuple[str, str | None]:
    """("synthetic (simulated)", its note) when metadata.json's _note says SIMULATED, else ("real", note)."""
    note = None
    with contextlib.suppress(OSError, ValueError):
        note = json.loads(metadata.read_text()).get("_note")
    return ("synthetic (simulated)" if note and "SIMULATED" in note.upper() else "real"), note


def length_s(path: str | Path | None) -> float | None:
    """A media file's length (ffprobe), None if there is none or ffprobe cannot read it."""
    if not path or not Path(path).exists():
        return None
    try:
        return round(media.probe(str(Path(path).resolve()))["duration"], 2)
    except media.FFmpegError:
        return None


# ------------------------------------------------------------------ one run
@contextlib.contextmanager
def reference_cache(folder: Path):
    """Point glow/refcache.py at `folder` for everything inside, then back; runs/cache/ref is never used."""
    saved = refcache.CACHE_DIR
    refcache.CACHE_DIR = folder
    try:
        yield folder
    finally:
        refcache.CACHE_DIR = saved


def forget_in_memory() -> None:
    """What a freshly started server would not know yet: the reference's sha256 and ffprobe's answers."""
    refcache._HASHES.clear()
    media.probe.cache_clear()


def call(flow: str, clips: list[Path], run_dir: Path, metadata: Path, choir_section: str) -> dict:
    quiet = dict(log=lambda *_: None, metadata_path=metadata)
    if flow == "single":
        return orchestrator.run(clips[0], run_dir=run_dir, **quiet)
    if flow == "crew":
        return orchestrator.run_crew(clips, run_dir=run_dir, **quiet)
    return orchestrator.run_choir(clips, {"section": choir_section}, run_dir=run_dir, **quiet)


def one_run(flow: str, clips: list[Path], run_dir: Path, cache: str, n: int, opts) -> dict:
    """Run a flow once and measure it. An agent that gives up (e.g. CREW with clips that do not overlap) is recorded
    with its error, not raised."""
    if cache == "cold":
        forget_in_memory()
    before, cpu0, t0 = load(), cpu_seconds(), clock()
    try:
        report, error = call(flow, clips, run_dir, opts.metadata, opts.choir_section), None
    except Exception as e:  # noqa: BLE001  any failure is a result to report, the other clips still run
        report, error = {}, f"{type(e).__name__}: {e}"
    wall, cpu, after = clock() - t0, cpu_seconds() - cpu0, load()
    seconds = {k: v for k, v in report.get("seconds", {}).items() if k != "total"}
    steps_total = round(sum(seconds.values()), 2)
    video = ROOT / report["video"] if report.get("video") else None
    return {"run": n, "cache": cache, "wall_s": round(wall, 2), "steps_total_s": steps_total,
            "other_s": round(max(0.0, wall - steps_total), 2),    # each step is rounded to 0.01 s: never below 0
            "cpu_s": round(cpu, 2), "seconds": seconds,
            "edit_s": length_s(video), "ok": report.get("ok", False), "problems": report.get("problems", []),
            "error": error, "cache_stats": report.get("cache"), "load_before": before, "load_after": after,
            "busy": is_busy(before, after, opts.busy_load), "run_dir": show_path(run_dir)}


# ------------------------------------------------------------------ a row: one clip (or one CREW / CHOIR set)
def median(xs: list[float]) -> float | None:
    xs = [x for x in xs if x is not None]
    return round(statistics.median(xs), 2) if xs else None


def summarise(flow: str, runs: list[dict]) -> dict:
    """Medians per cache state, the slowest step (cold), and the verdict: PASS if every run is within TARGET_S."""
    out: dict = {}
    for cache in ("cold", "warm"):
        rs = [r for r in runs if r["cache"] == cache and not r["error"]]
        steps = list(dict.fromkeys(STEPS[flow] + [k for r in rs for k in r["seconds"]]))
        out[cache] = {"wall_s": median([r["wall_s"] for r in rs]), "other_s": median([r["other_s"] for r in rs]),
                      "seconds": {k: median([r["seconds"].get(k) for r in rs]) for k in steps
                                  if any(k in r["seconds"] for r in rs)}}
    worst = out["cold"]["seconds"] or out["warm"]["seconds"]
    slowest = max(worst, key=worst.get) if worst else None
    errors = sorted({r["error"] for r in runs if r["error"]})
    missing = [k for k in STEPS[flow] if all(k not in r["seconds"] for r in runs if not r["error"])] if not errors else []
    walls = [r["wall_s"] for r in runs if not r["error"]]
    verdict = "ERROR" if errors or not walls else "PASS" if max(walls) <= TARGET_S else "FAIL"
    return {**out, "slowest_step": slowest, "slowest_s": worst.get(slowest) if slowest else None,
            "max_wall_s": max(walls) if walls else None, "verdict": verdict, "ok": all(r["ok"] for r in runs),
            "busy": any(r["busy"] for r in runs), "errors": errors, "missing_steps": missing}


def time_row(flow: str, name: str, clips: list[Path], out: Path, opts) -> dict:
    """Cold then warm, --runs times; each cold run starts from a new empty cache folder inside `out`."""
    runs = []
    for n in range(1, opts.runs + 1):
        cache_dir = out / "_cache" / f"{name}-{n}"
        shutil.rmtree(cache_dir, ignore_errors=True)
        cache_dir.mkdir(parents=True)
        try:
            with reference_cache(cache_dir):
                for cache in ("cold", "warm"):
                    runs.append(one_run(flow, clips, out / name / f"{cache}-{n}", cache, n, opts))
                    r = runs[-1]
                    print(f"  {name} {cache} {n}: {r['wall_s']:.1f} s, load {r['load_before'][0]} -> "
                          f"{r['load_after'][0]}{' (busy)' if r['busy'] else ''}"
                          + (f", {r['error']}" if r["error"] else "" if r["ok"] else ", a check FAILED"), flush=True)
        finally:
            shutil.rmtree(cache_dir, ignore_errors=True)
    lengths = [length_s(c) for c in clips]
    return {"flow": flow, "name": name, "clips": [show_path(c) for c in clips], "clips_s": lengths,
            "clip_s": round(sum(lengths), 2) if None not in lengths else None, "runs": runs,
            "summary": summarise(flow, runs)}


# ------------------------------------------------------------------ the table
def _s(x: float | None) -> str:
    return "–" if x is None else f"{x:.1f}"


def table(result: dict) -> str:
    """The Markdown table: one row per clip (then CREW, CHOIR); step cells are "cold / warm" medians."""
    rows = result["rows"]
    steps = list(dict.fromkeys(k for r in rows for c in ("cold", "warm") for k in r["summary"][c]["seconds"]))
    m, ld = result["machine"], result["load"]
    lines = [f"**{m['label']}**: {m['cpu']}, {m['cores']} cores, {m['ram_gb']} GB RAM, {m['os']}, "
             f"{'in Docker' if m['docker'] else 'not in Docker'}, commit {m['commit']} (code {m['code_sha256']}). "
             f"Footage: {result['footage']}. {result['runs_per_clip']} run(s) per clip, medians; "
             f"load average (1, 5, 15 min) {ld['before']} before, {ld['after']} after.", ""]
    if result.get("warmup"):
        w = result["warmup"]
        lines += [f"First clip after the process started (warm-up, not in the table): {_s(w['wall_s'])} s.", ""]
    head = ["clip", "length", "edit", "cold total", "warm total", *steps, "other", "slowest step", "≤ 120 s", "load"]
    lines += ["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"]
    for r in rows:
        s = r["summary"]
        name = r["name"] if r["flow"] == "single" else f"{r['flow'].upper()} ({len(r['clips'])} clips, total length)"
        edit = median([x["edit_s"] for x in r["runs"]])
        loads = [x["load_before"][0] for x in r["runs"]] + [x["load_after"][0] for x in r["runs"]]
        load_cell = f"{min(loads):.1f}–{max(loads):.1f}" + (" busy" if s["busy"] else "")
        if s["errors"]:
            cells = [name, _s(r["clip_s"]), "–", "–", "–", *["–"] * len(steps), "–", "–",
                     "ERROR: " + "; ".join(s["errors"])[:120], load_cell]
        else:
            verdict = s["verdict"] + ("" if s["ok"] else " (a check failed)")
            cells = [name, _s(r["clip_s"]), _s(edit), _s(s["cold"]["wall_s"]), _s(s["warm"]["wall_s"]),
                     *[f"{_s(s['cold']['seconds'].get(k))} / {_s(s['warm']['seconds'].get(k))}" for k in steps],
                     f"{_s(s['cold']['other_s'])} / {_s(s['warm']['other_s'])}",
                     f"{s['slowest_step']} ({_s(s['slowest_s'])} s)", verdict, load_cell]
        lines.append("| " + " | ".join(cells) + " |")
    lines += ["", "Seconds; step cells are cold / warm (empty / filled reference cache). Totals are wall time around the "
              "whole run, as the fan waits; other = wall time minus the steps (EDL writing and validation). PASS: every "
              f"run of the row within {TARGET_S:.0f} s. busy: the 1-minute load average was above "
              f"{m['busy_load']:g} before a run or above {2 * m['busy_load']:g} after it, so that row is slower than "
              "this machine's normal speed."]
    missing = [f"{r['name']} {r['flow']}: {', '.join(r['summary']['missing_steps'])}" for r in rows
               if r["summary"]["missing_steps"]]
    if missing:
        lines.append("Steps missing from the report (their seconds are in other): " + "; ".join(missing) + ".")
    over = [f"{r['name']} ({_s(r['summary']['max_wall_s'])} s, slowest step {r['summary']['slowest_step']})"
            for r in rows if r["summary"]["verdict"] == "FAIL"]
    lines.append("Over 2 minutes: " + (", ".join(over) if over else "none") + ".")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ main
def parse(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("clips", nargs="*", help="clips or folders of clips (default: footage/fans/)")
    ap.add_argument("--runs", type=int, default=1, help="cold + warm runs per clip (medians in the table)")
    ap.add_argument("--out", type=Path, help="output folder (default: runs/timings/<time>/)")
    ap.add_argument("--label", default="this machine", help='the machine, e.g. "demo laptop" or "server"')
    ap.add_argument("--footage", help="what the footage is (default: from footage/metadata.json's SIMULATED note)")
    ap.add_argument("--metadata", type=Path, default=ROOT / "footage" / "metadata.json", help="the event's metadata")
    ap.add_argument("--flows", default="single,crew,choir", help="which flows to time: single, crew, choir")
    ap.add_argument("--crew-size", type=int, default=4, help="CREW uses the first N clips (a group of friends)")
    ap.add_argument("--choir-section", default="chorus", help="the part CHOIR makes a clip of")
    ap.add_argument("--busy-load", type=float, default=max(1.0, (os.cpu_count() or 4) / 4),
                    help="1-minute load average above which a run is flagged busy (default: a quarter of the cores)")
    ap.add_argument("--no-warmup", action="store_true",
                    help="time the first clip as the first of the process (imports, compiled code loading) too")
    opts = ap.parse_args(argv)
    flows = [f.strip() for f in opts.flows.split(",") if f.strip()]
    if unknown := set(flows) - set(STEPS):
        ap.error(f"unknown flow(s) {', '.join(sorted(unknown))}: use single, crew, choir")
    opts.flows = flows
    if opts.runs < 1:
        ap.error("--runs must be at least 1")
    return opts


def main(argv: list[str] | None = None) -> dict:
    opts = parse(sys.argv[1:] if argv is None else argv)
    clips = find_clips(opts.clips)
    out = opts.out or ROOT / "runs" / "timings" / f"{datetime.now():%Y%m%d-%H%M%S}"
    out.mkdir(parents=True, exist_ok=True)
    footage, note = footage_label(opts.metadata)
    result: dict = {"version": 1, "started_at": datetime.now().isoformat(timespec="seconds"), "target_s": TARGET_S,
                    "footage": opts.footage or footage, "footage_note": note, "metadata": show_path(opts.metadata),
                    "machine": machine(opts.label, opts.busy_load), "runs_per_clip": opts.runs,
                    "load": {"before": load()}, "warmup": None, "rows": []}
    print(f"timing {len(clips)} clip(s) on {opts.label}, footage {result['footage']}, into {show_path(out)}", flush=True)

    if not opts.no_warmup:                   # imports and librosa's compiled code: paid once per process, not per clip
        (out / "_cache" / "warmup").mkdir(parents=True, exist_ok=True)
        with reference_cache(out / "_cache" / "warmup"):
            result["warmup"] = one_run("single", clips[:1], out / "_warmup", "cold", 0, opts)
        shutil.rmtree(out / "_cache" / "warmup", ignore_errors=True)
        print(f"  warm-up on {clips[0].name}: {result['warmup']['wall_s']:.1f} s (not in the table)", flush=True)

    names = [c.stem for c in clips]
    names = [n if names.count(n) == 1 else f"{n}-{i + 1}" for i, n in enumerate(names)]
    if "single" in opts.flows:
        result["rows"] += [time_row("single", n, [c], out, opts) for n, c in zip(names, clips, strict=True)]
    if "crew" in opts.flows and len(clips) >= 2:
        result["rows"].append(time_row("crew", "crew", clips[:opts.crew_size], out, opts))
    if "choir" in opts.flows and len(clips) >= 2:
        result["rows"].append(time_row("choir", "choir", clips, out, opts))
    shutil.rmtree(out / "_cache", ignore_errors=True)

    result["load"]["after"] = load()
    result["finished_at"] = datetime.now().isoformat(timespec="seconds")
    cold = [r["summary"] for r in result["rows"] if r["summary"]["slowest_step"]]
    result["slowest_step"] = max(cold, key=lambda s: s["slowest_s"])["slowest_step"] if cold else None
    result["over_target"] = [r["name"] for r in result["rows"] if r["summary"]["verdict"] == "FAIL"]
    (out / "timings.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    md = table(result)
    (out / "timings.md").write_text(md)
    print("\n" + md + f"\nwritten: {show_path(out / 'timings.json')}, {show_path(out / 'timings.md')}")
    return result


if __name__ == "__main__":
    main()
