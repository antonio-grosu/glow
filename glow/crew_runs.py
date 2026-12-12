"""Crew edits (BE-13, US-10): one CREW edit of a crew's placed videos, made like a solo clip. The route is in
glow/group_clips_api.py (POST /api/groups/{id}/runs); like everything on glow/db.py, these functions run in worker
threads, never in async code.

- A crew edit is a row of `clips` (glow/clips.py) with kind = 'crew', group_id = the crew and user_id = the member who
  started it. It goes where a solo clip goes: the editing worker's queue (glow.api.queue; a crew edit never runs at the
  same time as a solo one), whose process() sends it here (process() below), the stored events and their stream
  (GET /api/runs/{id}/events), the run folder runs/web/<id>/ and clips.finish (ClipSummary, ECHO's edit_features). So
  a retry and a restart queue it like a solo clip, and it still runs CREW.
- Starting one checks, inside BEGIN IMMEDIATE: 404 not_found (not in the crew), 409 crew_run_in_progress (with the id
  of the crew's edit that is queued or processing), 409 cannot_combine (with BE-11's why_not). Two members pressing at
  the same moment: the second waits for the first's row, then gets crew_run_in_progress.
- Its videos: the crew's placed videos of the event where its longest shared stretch is (BE-11's rule), hard-linked
  into the run's upload/ folder when it starts. A video removed or a member leaving later does not break the edit, and
  a retry or a restart makes it again from the same videos.
- Who reads it: every current member of the crew (readable()). A member who left gets 404, the starter too. Only the
  starter may retry it (glow/api.py retry_run).
- A crew edit CREW refuses during the run (CREW.CrewError: e.g. the overlap is under 3 s on the beat, or only one angle
  has a usable picture) fails with CREW's reason in plain words; what BE-11's why_not sees before queueing is a 409.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from glow import auth, clips, db, festivals, group_clips, groups
from glow.errors import ApiError

UPLOAD = "upload"
IN_PROGRESS = ("queued", "processing")

logger = logging.getLogger("uvicorn.error").getChild("glow.crew_runs")


def new_run_id(group_id: str) -> str:
    """crew_g_4k9x2m_20260710-004100_3fa2c1: the crew, when, and a random end (the run folder's name too)."""
    return f"crew_{group_id}_{datetime.now():%Y%m%d-%H%M%S}_{uuid4().hex[:6]}"


def _event(festival_id: str, event_id: str | None) -> festivals.Event | None:
    return next((e for e in festivals.events_for(festival_id) if e.id == event_id), None)


def choose_videos(videos: list[dict]) -> tuple[str, list[dict]]:
    """The event whose placed videos share the longest stretch, and those videos (the first added first): what CREW
    gets. Only called when why_not() is None, so one event has a shared stretch of at least 3 s."""
    by_event: dict[str, list[dict]] = {}
    for v in videos:
        if v["status"] == "placed":
            by_event.setdefault(v["event_id"], []).append(v)
    event_id = max(by_event, key=lambda e: group_clips.longest_shared(group_clips.overlaps(by_event[e])))
    return event_id, by_event[event_id]


def _link(videos: list[dict], folder: Path) -> list[Path]:
    """Each video into the run's upload/ folder as NN_<name> (two phones may name their files alike): a hard link,
    which takes no space and outlives the crew's copy; a copy where a link is not possible."""
    folder.mkdir(parents=True)
    files = []
    for i, v in enumerate(videos):
        target = folder / f"{i + 1:02d}_{v['original_name']}"
        try:
            os.link(v["path"], target)
        except OSError:
            shutil.copyfile(v["path"], target)
        files.append(target)
    return files


def _in_progress(conn, group_id: str) -> dict | None:
    return conn.execute("SELECT id FROM clips WHERE group_id = ? AND kind = 'crew' AND status IN (?, ?)"
                        " ORDER BY created_at DESC, rowid DESC LIMIT 1", (group_id, *IN_PROGRESS)).fetchone()


def start(group_id: str, user_id: str, runs_dir: Path) -> str:
    """POST /api/groups/{id}/runs: save a queued crew edit started by `user_id`, its videos linked into
    runs_dir/<id>/upload/; returns its id. Errors, all checked inside one BEGIN IMMEDIATE: 404 not_found, 409
    crew_run_in_progress (+ id), 409 cannot_combine (+ why_not). A refused or broken start leaves no folder."""
    run_id = new_run_id(group_id)
    run_dir = runs_dir / run_id
    try:
        with db.transaction() as conn:
            group = groups.member_group(group_id, user_id)
            running = _in_progress(conn, group_id)
            if running:
                raise ApiError(409, "crew_run_in_progress", "your crew's edit is already being made: follow it",
                               id=running["id"])
            videos = group_clips.crew_clips(group_id)
            reason = group_clips.why_not(videos, group_clips.overlaps([v for v in videos if v["status"] == "placed"]))
            if reason:
                raise ApiError(409, "cannot_combine", reason, why_not=reason)
            event_id, chosen = choose_videos(videos)
            files = _link(chosen, run_dir / UPLOAD)
            context, step = _context(group, event_id, chosen, files)
            conn.execute(
                "INSERT INTO clips (id, user_id, kind, group_id, original_name, run_dir, festival, event_id,"
                " recorded_at, recorded_at_source, context, events, created_at)"
                " VALUES (?, ?, 'crew', ?, ?, ?, ?, ?, ?, ?, ?, json_array(json(?)), ?)",
                (run_id, user_id, group_id, files[0].name, str(run_dir), group["festival"], event_id,
                 context["recorded_at"], context["recorded_at_source"], json.dumps(context, ensure_ascii=False),
                 json.dumps(step, ensure_ascii=False), auth.iso(auth.utc_now())))
    except BaseException:
        shutil.rmtree(run_dir, ignore_errors=True)
        raise
    logger.info("crew %s: edit %s started by %s (%d videos)", group_id, run_id, user_id, len(chosen))
    return run_id


def _context(group: dict, event_id: str, chosen: list[dict], files: list[Path]) -> tuple[dict, dict]:
    """The clip's context (the shape of a solo clip's, plus `crew`: which video is which file) and its first event
    step. recorded_at is the earliest time a member gave or a file had, else None (the download is then named after
    the edit's creation)."""
    festival = festivals.get(group["festival"])
    event = _event(festival.id, event_id)
    timed = sorted((v["recorded_at"], v["recorded_at_source"]) for v in chosen if v["recorded_at"])
    recorded_at, source = timed[0] if timed else (None, None)
    context = {"festival": festival.id, "event": event.public() if event else None, "candidates": 1,
               "recorded_at": recorded_at, "recorded_at_source": source,
               "crew": {"group_id": group["id"],
                        "videos": [{"id": v["id"], "user_id": v["user_id"], "file": f.name,
                                    "master_start_s": v["master_start_s"], "master_end_s": v["master_end_s"]}
                                   for v, f in zip(chosen, files, strict=True)]}}
    where = f"{festival.name} · {event.stage} · {event.night}" if event else festival.name
    return context, {"step": "event", "state": "done", "line": f"{where} · crew edit of {len(chosen)} videos"}


# --- reading --------------------------------------------------------------------------------------------------------

def _member(group_id: str | None, user_id: str) -> bool:
    return group_id is not None and db.connect().execute(
        "SELECT 1 FROM group_members WHERE group_id = ? AND user_id = ?", (group_id, user_id)).fetchone() is not None


def is_crew(clip_id: str) -> bool:
    """glow.api.process: whether this queued clip is a crew edit."""
    return db.connect().execute("SELECT 1 FROM clips WHERE id = ? AND kind = 'crew'", (clip_id,)).fetchone() is not None


def readable(clip_id: str, user: dict) -> dict | None:
    """The clip if this user may read it, else None, which the API answers with 404 (also when it does not exist).
    A crew edit: every current member of its crew, the member who started it only while still in it. Any other clip:
    its owner (clips.get_owned)."""
    clip = clips.get(clip_id)
    if clip is not None and clip["kind"] == "crew":
        return clip if _member(clip["group_id"], user["id"]) else None
    return clips.get_owned(clip_id, user["id"])


def edits(group_id: str) -> list[dict]:
    """The crew's edits (clips rows), the newest first: the timeline's `edits`."""
    rows = db.connect().execute("SELECT id FROM clips WHERE group_id = ? AND kind = 'crew'"
                                " ORDER BY created_at DESC, rowid DESC", (group_id,)).fetchall()
    return [clips.get(row["id"]) for row in rows]


# --- the job on the shared worker -----------------------------------------------------------------------------------

def _metadata(clip: dict) -> Path:
    """The metadata file of the event the videos were placed in, as BE-11's SYNC got it (festivals.metadata_for)."""
    event = _event(clip["festival"], clip["event_id"])
    if event is None:
        raise LookupError(f"the event '{clip['event_id']}' is not in {clip['festival']}'s catalogue any more")
    return festivals.metadata_for(event)


def _keep_soundtrack(run_id: str, run_dir: Path, files: list[Path], report: dict) -> Path:
    """The video whose sound plays under the edit (report["clip"]) becomes the edit's original, the "before" of
    /api/clips/{id}/original; its SYNC and SENT results are copied to the run folder, where clips.finish and
    /api/runs/{id}/files read a solo clip's (the song in the ClipSummary)."""
    from glow.agents import crew as CREW

    i = next(k for k, f in enumerate(files) if f.name == Path(report["clip"]).name)
    for result in ("sync.json", "sent.json"):
        source = CREW.clip_dir(run_dir, i, files[i]) / result
        if source.exists():
            shutil.copyfile(source, run_dir / result)
    db.connect().execute("UPDATE clips SET original_name = ? WHERE id = ?", (files[i].name, run_id))
    return files[i]


def process(run_id: str) -> None:
    """glow.api.process for a crew edit, on the editing worker: orchestrator.run_crew on the linked videos with the
    event's metadata, every step stored as an event; then the soundtrack, the poster and clips.finish. CREW's refusal
    fails the edit with CREW's reason; any other crash with its error."""
    from glow import api, orchestrator
    from glow.agents import crew as CREW

    clip = clips.start(run_id)
    run_dir = Path(clip["run_dir"])
    files = [run_dir / UPLOAD / v["file"] for v in clip["context"]["crew"]["videos"]]
    try:
        report = orchestrator.run_crew(files, run_dir=run_dir, metadata_path=_metadata(clip), log=logger.info,
                                       on_step=lambda event: clips.append_event(run_id, event))
        soundtrack = _keep_soundtrack(run_id, run_dir, files, report)
    except CREW.CrewError as error:
        logger.warning("crew edit %s: CREW cannot make it: %s", run_id, error)
        clips.fail(run_id, str(error))
        return
    except Exception as error:
        logger.exception("crew edit %s failed", run_id)
        clips.fail(run_id, f"{type(error).__name__}: {error}")
        return
    api.write_poster(run_dir, soundtrack)
    clips.finish(run_id, run_dir, report)
