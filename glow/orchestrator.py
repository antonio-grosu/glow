"""GLOW orchestrator: runs the child agents on one fan clip, then validates, renders and checks the edit.

SYNC -> SENT -> POW -> HOOK make the rule-based EDL; GLOW's planning step (glow/planner.py, milestone 6) asks Claude to
improve it inside the rules and keeps the rule-based EDL if anything goes wrong; then validate, render, verify. If
Claude's edit does not render or fails glow.verify, the rule-based EDL is rendered and verified instead.
"""
from __future__ import annotations

import json
import shutil
import time
from datetime import datetime
from pathlib import Path

from glow import edl as E
from glow import refcache
from glow import style_params
from glow.agents import hook as HOOK
from glow.agents import pow as POW
from glow.agents import sent as SENT
from glow.agents import sync as SYNC
from glow.media import show_path, with_constant_frame_rate

ROOT = Path(__file__).resolve().parent.parent


def _render_checked(step, edl: dict, plan: dict, rule_edl: dict, run_dir: Path, report: dict, render_edl, verify,
                    after=None) -> dict:
    """Render and verify the edit; fills report's video, render, checks and ok, and returns verify's result. If Claude
    planned it and it does not render or fails a glow.verify check, the rule-based EDL (HOOK's) is rendered and
    verified instead (US-21 AC2): planner.keep_rules() records why ("verify_failed", with the failed checks), the
    plan step's line says so again, and after(edl) runs on the rule-based EDL (CHOIR's credits)."""
    from glow import planner

    video = run_dir / "final.mp4"
    try:
        rendered = step("render", lambda: render_edl(edl, video))
        result = step("verify", lambda: verify(edl, video))
        failed = [f"{c['name']}: {c.get('detail')}" for c in result["checks"] if not c["ok"]]
    except Exception as e:
        if plan["used"] != "llm":
            raise
        failed = [f"render: {type(e).__name__}: {e}"]
    if failed and plan["used"] == "llm":
        for name in ("plan", "render", "verify"):          # Claude's try keeps its seconds, under another name
            if name in report["seconds"]:
                report["seconds"][f"{name}_claude"] = report["seconds"].pop(name)
        edl = planner.keep_rules(plan, rule_edl, run_dir, failed)
        report["plan"] = planner.report(plan)
        step("plan", lambda: plan, planner.summary)
        edl["metrics"] = E.compute_metrics(E.parse(edl))
        (run_dir / "edit.edl.json").write_text(json.dumps(edl, indent=2, ensure_ascii=False) + "\n")
        report["problems"] = E.validate(edl)
        if after:
            after(edl)
        rendered = step("render", lambda: render_edl(edl, video))
        result = step("verify", lambda: verify(edl, video))
    report["video"] = show_path(video)
    report["render"] = {k: rendered.get(k) for k in ("seconds", "loudness")}
    report["checks"], report["ok"] = result["checks"], result["ok"]
    return result


def run_choir(clips: list[str | Path], part: dict, run_dir: str | Path | None = None, on_step=lambda event: None,
              metadata_path: str | Path | None = None, render: bool = True, log=print) -> dict:
    """CHOIR end to end on many phones at the same part of the concert: SYNC and SENT on every phone, then CHOIR (the
    beat montage), HOOK, validate, render and verify. Same report and on_step events as run(); report["clip"] is the
    uploaded phone whose sound is the soundtrack, report["clips"] all of them (as given, not the constant frame rate
    copies). part: {"section": "chorus"} or {"from_s", "to_s"} on the master timeline. Raises CHOIR.ChoirError (with
    why_not on every phone, also in choir.json) if no CHOIR clip is possible. report["cache"]: what came from the
    reference cache, as in run(). After HOOK, choir.json's credits are counted on the final clip."""
    import json
    import time
    from datetime import datetime
    from pathlib import Path

    from glow import edl as E
    from glow import planner, refcache
    from glow.agents import choir as CHOIR
    from glow.agents import hook as HOOK
    from glow.agents import sent as SENT
    from glow.agents import sync as SYNC
    from glow.media import show_path, with_constant_frame_rate
    from glow.render import render as render_edl
    from glow.verify import verify

    uploaded = [Path(c) for c in clips]
    run_dir = Path(run_dir) if run_dir else CHOIR.ROOT / "runs" / f"choir_{datetime.now():%Y%m%d-%H%M%S}"
    run_dir.mkdir(parents=True, exist_ok=True)
    seconds: dict[str, float] = {}
    report: dict = {"clips": [show_path(p) for p in uploaded], "run_dir": show_path(run_dir), "lines": [],
                    "seconds": seconds}
    style = style_params.active()                 # ECHO's edit settings (BE-27), read once: HOOK uses hook_order
    report["style_params"] = style_params.for_report(style)

    def step(name: str, fn, summary=None):
        on_step({"step": name, "state": "started"})
        t0 = time.perf_counter()
        out = fn()
        seconds[name] = round(time.perf_counter() - t0, 2)
        line = summary(out) if summary else None
        if line:
            report["lines"].append(line)
            log(line)
        on_step({"step": name, "state": "done", "line": line})
        return out

    paths = step("constant_fps", lambda: [with_constant_frame_rate(p, run_dir / "constant_fps" / f"{i + 1:02d}")
                                          for i, p in enumerate(uploaded)])
    dirs = [CHOIR.clip_dir(run_dir, i, p) for i, p in enumerate(paths)]
    with refcache.counting() as report["cache"]:
        syncs = step("sync", lambda: [SYNC.run(p, metadata_path=metadata_path, run_dir=d)
                                      for p, d in zip(paths, dirs, strict=True)], CHOIR.sync_summary)
        sents = step("sent", lambda: [SENT.run(p, sync=s, run_dir=d) for p, s, d in zip(paths, syncs, dirs, strict=True)],
                     lambda out: CHOIR.sent_summary(out, syncs))
        choir = step("choir", lambda: CHOIR.run(paths, syncs, sents, part, run_dir=run_dir, metadata_path=metadata_path),
                     CHOIR.summary)
        i = choir["_soundtrack"]
        report.update(clip=show_path(uploaded[i]), part=choir["part"])
        hook = step("hook", lambda: HOOK.run(paths[i], sync=syncs[i], sent=choir["_hook_sent"], params=style["params"],
                                             pow_res=choir["_hook_input"], run_dir=run_dir, metadata_path=metadata_path),
                    HOOK.summary)

    plan = step("plan", lambda: planner.plan(hook["_edl"], lambda: planner.facts(syncs[i], choir["_hook_sent"], choir, hook,
                                                                                  metadata_path), run_dir), planner.summary)
    edl, report["plan"] = plan["edl"], planner.report(plan)
    CHOIR.after_hook(choir, edl)                            # credits (US-20 AC7) on the final clip, HOOK included
    edl_path = run_dir / "edit.edl.json"
    edl["metrics"] = E.compute_metrics(E.parse(edl))
    edl_path.write_text(json.dumps(edl, indent=2, ensure_ascii=False) + "\n")
    report["edl"] = show_path(edl_path)
    report["problems"] = E.validate(edl)
    if report["problems"] or not render:
        report["ok"] = not report["problems"]
        return report

    _render_checked(step, edl, plan, hook["_edl"], run_dir, report, render_edl, verify,
                    after=lambda rules: CHOIR.after_hook(choir, rules))
    seconds["total"] = round(sum(seconds.values()), 2)
    (run_dir / "glow.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    return report


def run(fan_clip: str | Path, run_dir: str | Path | None = None, render: bool = True, backup: bool = False,
        log=print, on_step=lambda event: None, context: dict | None = None, metadata_path: str | Path | None = None) -> dict:
    """Process one fan clip end to end. Writes everything into run_dir (default runs/<clip>_<time>/) and returns a
    report: one line per agent, the EDL problems (if any), the checks, the timings.

    on_step gets {"step", "state": "started"} before each step and {"step", "state": "done", "line"} after it, so
    the web app can show every agent's progress live. report["cache"] says what came from the reference cache:
    {hits (from earlier clips), misses (computed now), reused, seconds_saved, by_kind} (glow/refcache.counting)."""
    from glow import planner
    from glow.render import render as render_edl
    from glow.verify import verify

    clip = Path(fan_clip)
    run_dir = Path(run_dir) if run_dir else ROOT / "runs" / f"{clip.stem}_{datetime.now():%Y%m%d-%H%M%S}"
    run_dir.mkdir(parents=True, exist_ok=True)
    seconds: dict[str, float] = {}
    # context: what the API knows of the clip (festival, event, recorded_at and its source, candidates), for glow.json
    report: dict = {"clip": show_path(clip), "run_dir": show_path(run_dir), **(context or {}), "lines": [],
                    "seconds": seconds}
    style = style_params.active()                 # ECHO's edit settings (BE-27), read once: POW and HOOK use them
    report["style_params"] = style_params.for_report(style)

    def step(name: str, fn, summary=None):
        on_step({"step": name, "state": "started"})
        t0 = time.perf_counter()
        out = fn()
        seconds[name] = round(time.perf_counter() - t0, 2)
        line = summary(out) if summary else None
        if line:
            report["lines"].append(line)
            log(line)
        on_step({"step": name, "state": "done", "line": line})
        return out

    clip = step("constant_fps", lambda: with_constant_frame_rate(clip, run_dir / "constant_fps"))
    with refcache.counting() as report["cache"]:
        sync = step("sync", lambda: SYNC.run(clip, metadata_path=metadata_path, run_dir=run_dir), SYNC.summary)
        sent = step("sent", lambda: SENT.run(clip, sync=sync, run_dir=run_dir), SENT.summary)
        pow_ = step("pow", lambda: POW.run(clip, sync=sync, sent=sent, run_dir=run_dir, metadata_path=metadata_path,
                                           params=style["params"]), POW.summary)
        hook = step("hook", lambda: HOOK.run(clip, sync=sync, sent=sent, pow_res=pow_, run_dir=run_dir, metadata_path=metadata_path,
                                             params=style["params"]), HOOK.summary)

    plan = step("plan", lambda: planner.plan(hook["_edl"], lambda: planner.facts(sync, sent, pow_, hook, metadata_path),
                                             run_dir), planner.summary)
    edl, report["plan"] = plan["edl"], planner.report(plan)
    edl_path = run_dir / "edit.edl.json"
    edl["metrics"] = E.compute_metrics(E.parse(edl))
    edl_path.write_text(json.dumps(edl, indent=2, ensure_ascii=False) + "\n")
    report["edl"] = show_path(edl_path)
    report["problems"] = E.validate(edl)
    if report["problems"] or not render:
        report["ok"] = not report["problems"]
        return report

    video = run_dir / "final.mp4"
    result = _render_checked(step, edl, plan, hook["_edl"], run_dir, report, render_edl, verify)
    seconds["total"] = round(sum(seconds.values()), 2)
    if backup and result["ok"]:
        shutil.copyfile(video, ROOT / "demo" / "backup_render.mp4")
        report["backup"] = "demo/backup_render.mp4"
    (run_dir / "glow.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    return report


def run_crew(clips: list[str | Path], run_dir: str | Path | None = None, on_step=lambda event: None,
             metadata_path: str | Path | None = None, render: bool = True, log=print) -> dict:
    """CREW end to end on friends' clips of the same moment: SYNC and SENT on every clip, then CREW (the multi-angle
    edit), HOOK, validate, render and verify. Same report and on_step events as run(); report["clip"] is the clip whose
    sound is the soundtrack, report["clips"] all of them. Raises CREW.CrewError if no crew edit is possible."""
    import json
    import time
    from datetime import datetime
    from pathlib import Path

    from glow import edl as E
    from glow import planner
    from glow.agents import crew as CREW
    from glow.agents import hook as HOOK
    from glow.agents import sent as SENT
    from glow.agents import sync as SYNC
    from glow.media import show_path, with_constant_frame_rate
    from glow.render import render as render_edl
    from glow.verify import verify

    paths = [Path(c) for c in clips]
    run_dir = Path(run_dir) if run_dir else CREW.ROOT / "runs" / f"crew_{paths[0].stem}_{datetime.now():%Y%m%d-%H%M%S}"
    run_dir.mkdir(parents=True, exist_ok=True)
    seconds: dict[str, float] = {}
    report: dict = {"clips": [show_path(p) for p in paths], "run_dir": show_path(run_dir), "lines": [], "seconds": seconds}
    style = style_params.active()                 # ECHO's edit settings (BE-27), read once: HOOK uses hook_order
    report["style_params"] = style_params.for_report(style)

    def step(name: str, fn, summary=None):
        on_step({"step": name, "state": "started"})
        t0 = time.perf_counter()
        out = fn()
        seconds[name] = round(time.perf_counter() - t0, 2)
        line = summary(out) if summary else None
        if line:
            report["lines"].append(line)
            log(line)
        on_step({"step": name, "state": "done", "line": line})
        return out

    paths = step("constant_fps", lambda: [with_constant_frame_rate(p, run_dir / "constant_fps" / f"{i + 1:02d}")
                                          for i, p in enumerate(paths)])
    dirs = [CREW.clip_dir(run_dir, i, p) for i, p in enumerate(paths)]
    syncs = step("sync", lambda: [SYNC.run(p, metadata_path=metadata_path, run_dir=d) for p, d in zip(paths, dirs, strict=True)],
                 CREW.sync_summary)
    sents = step("sent", lambda: [SENT.run(p, sync=s, run_dir=d) for p, s, d in zip(paths, syncs, dirs, strict=True)],
                 CREW.sent_summary)
    crew = step("crew", lambda: CREW.run(paths, syncs, sents, run_dir=run_dir, metadata_path=metadata_path), CREW.summary)
    i = crew["_soundtrack"]
    report["clip"] = show_path(paths[i])
    hook = step("hook", lambda: HOOK.run(paths[i], sync=syncs[i], sent=sents[i], pow_res=crew["_hook_input"], run_dir=run_dir,
                                         metadata_path=metadata_path, params=style["params"]), HOOK.summary)

    plan = step("plan", lambda: planner.plan(hook["_edl"], lambda: planner.facts(syncs[i], sents[i], crew, hook,
                                                                                  metadata_path), run_dir), planner.summary)
    edl, report["plan"] = plan["edl"], planner.report(plan)
    edl_path = run_dir / "edit.edl.json"
    edl["metrics"] = E.compute_metrics(E.parse(edl))
    edl_path.write_text(json.dumps(edl, indent=2, ensure_ascii=False) + "\n")
    report["edl"] = show_path(edl_path)
    report["problems"] = E.validate(edl)
    if report["problems"] or not render:
        report["ok"] = not report["problems"]
        return report

    _render_checked(step, edl, plan, hook["_edl"], run_dir, report, render_edl, verify)
    seconds["total"] = round(sum(seconds.values()), 2)
    (run_dir / "glow.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    return report
