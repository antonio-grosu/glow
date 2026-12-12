"""GLOW orchestrator: runs the child agents on one fan clip, then validates, renders and checks the edit.

Today the edit is made by rules only: SYNC -> SENT -> POW -> HOOK -> EDL. Milestone 6 adds the LLM planning step here
(it will start from HOOK's EDL and the agents' JSON, and the validator keeps it inside the rules).
"""
from __future__ import annotations

import json
import shutil
import time
from datetime import datetime
from pathlib import Path

from glow import edl as E
from glow.agents import hook as HOOK
from glow.agents import pow as POW
from glow.agents import sent as SENT
from glow.agents import sync as SYNC
from glow.media import show_path

ROOT = Path(__file__).resolve().parent.parent


def run(fan_clip: str | Path, run_dir: str | Path | None = None, render: bool = True, backup: bool = False,
        log=print) -> dict:
    """Process one fan clip end to end. Writes everything into run_dir (default runs/<clip>_<time>/) and returns a
    report: one line per agent, the EDL problems (if any), the checks, the timings."""
    from glow.render import render as render_edl
    from glow.verify import verify

    clip = Path(fan_clip)
    run_dir = Path(run_dir) if run_dir else ROOT / "runs" / f"{clip.stem}_{datetime.now():%Y%m%d-%H%M%S}"
    run_dir.mkdir(parents=True, exist_ok=True)
    seconds: dict[str, float] = {}
    report: dict = {"clip": show_path(clip), "run_dir": show_path(run_dir), "lines": [], "seconds": seconds}

    def step(name: str, fn):
        t0 = time.perf_counter()
        out = fn()
        seconds[name] = round(time.perf_counter() - t0, 2)
        return out

    sync = step("sync", lambda: SYNC.run(clip, run_dir=run_dir))
    report["lines"].append(SYNC.summary(sync))
    log(report["lines"][-1])
    sent = step("sent", lambda: SENT.run(clip, sync=sync, run_dir=run_dir))
    report["lines"].append(SENT.summary(sent))
    log(report["lines"][-1])
    pow_ = step("pow", lambda: POW.run(clip, sync=sync, sent=sent, run_dir=run_dir))
    report["lines"].append(POW.summary(pow_))
    log(report["lines"][-1])

    hook = step("hook", lambda: HOOK.run(clip, sync=sync, sent=sent, pow_res=pow_, run_dir=run_dir))
    report["lines"].append(HOOK.summary(hook))
    log(report["lines"][-1])

    edl = hook["_edl"]
    edl_path = run_dir / "edit.edl.json"
    edl["metrics"] = E.compute_metrics(E.parse(edl))
    edl_path.write_text(json.dumps(edl, indent=2, ensure_ascii=False) + "\n")
    report["edl"] = show_path(edl_path)
    report["problems"] = E.validate(edl)
    if report["problems"] or not render:
        report["ok"] = not report["problems"]
        return report

    video = run_dir / "final.mp4"
    rendered = step("render", lambda: render_edl(edl, video))
    report["video"] = show_path(video)
    report["render"] = {k: rendered.get(k) for k in ("seconds", "loudness")}
    result = step("verify", lambda: verify(edl, video))
    report["checks"] = result["checks"]
    report["ok"] = result["ok"]
    seconds["total"] = round(sum(seconds.values()), 2)
    if backup and result["ok"]:
        shutil.copyfile(video, ROOT / "demo" / "backup_render.mp4")
        report["backup"] = "demo/backup_render.mp4"
    (run_dir / "glow.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    return report
