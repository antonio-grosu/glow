"""Crew edits (BE-13, US-10): one CREW edit of a crew's placed videos, made like a solo clip. The route is in
glow/group_clips_api.py (POST /api/groups/{id}/runs); like everything on glow/db.py, these functions run in worker
threads, never in async code.

- A crew edit is a row of `clips` (glow/clips.py) with kind = 'crew', group_id = the crew and user_id = the member who
  started it. It goes where a solo clip goes: the editing worker's queue (glow.api.queue; a crew edit never runs at the
  same time as a solo one), whose process() sends it here (process() below), the stored events and their stream
  (GET /api/runs/{id}/events), the run folder runs/web/<id>/, clips.finish (ClipSummary, ECHO's edit_features) and the
  staff share-out (BE-15; the starter's consent counts). A restart queues it like a solo clip, and it still runs CREW.
- Starting one refuses, in this order: 403 terms_not_accepted (the route), 404 not_found (not in the crew), 409
  crew_run_in_progress (with the id of the crew's edit that is queued or processing), 409 cannot_combine (with
  BE-11's why_not and why_not_code). The refusals are checked first, then the videos are linked into a staging folder
  (a copy can take long, so never under the write lock), then checked again inside BEGIN IMMEDIATE, where the row is
  saved and the folder renamed into place. Two members pressing at the same moment: the second waits for the first's
  row, then gets crew_run_in_progress.
- Its videos: the crew's placed angles of the event BE-11's can_combine found (group_clips.combine_event), hard-linked
  into the run's upload/ folder as NN_<video id>.<ext> (the fan's file name only in context.crew.videos). The event's
  metadata is kept with them (festivals.clip_metadata), as for a solo clip at upload.
- Raw videos of a member who removed their video or left the crew: an ended edit (finished or failed) loses its link to
  them once the removal is saved (tidy(), under the write lock); a queued edit leaves them out when it starts
  (process(), a retry and a restart too), and a processing one keeps them until it ends. The rendered edit stays, and
  its "before" (/api/clips/{id}/original) falls back to a video still there (original()). A tidy that could not run
  (the database stayed locked, the server stopped) is done at the next startup (sweep()).
- When the last member leaves, the crew is deleted; its edits stay with their renders, posts and stats (CLAUDE.md §12),
  with group_id NULL (009_crew_runs.sql: ON DELETE SET NULL). Nobody reads them any more, no list shows them (their
  staff assignment is taken back, and the share-out skips them), and their raw videos (upload/) are removed.
- Who reads it: every current member of the crew, and the staff member it is assigned to (readable()). A member who
  left gets 404, the starter too. Any current member may try a failed edit again (retry()), while no other edit of the
  crew is in progress.
- A crew edit CREW refuses during the run (CREW.CrewError: e.g. the overlap is under 3 s on the beat, or only one angle
  has a usable picture) fails with CREW's reason in plain words and error_code 'cannot_combine', so the app offers to
  add videos instead of a retry that would fail the same way.
- Perks (BE-09): a finished, checked crew edit counts as `crew_edit`, and its staff pick as `staff_pick`, for every
  member whose video is really in it (context.crew.used, from the final EDL: not a video left out before CREW, nor an
  angle CREW did not need); never as a festival night (glow/perks.py). Those members' perks are evaluated when it
  finishes.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import threading
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from glow import auth, clips, db, festivals, group_clips, groups
from glow.errors import ApiError

UPLOAD = "upload"
IN_PROGRESS = ("queued", "processing")
START_TRIES = 3          # a chosen video removed while the edit was starting: link the videos again
CANNOT_COMBINE = "cannot_combine"

logger = logging.getLogger("uvicorn.error").getChild("glow.crew_runs")


def new_run_id(group_id: str) -> str:
    """crew_g_4k9x2m_20260710-004100_3fa2c1: the crew, when, and a random end (the run folder's name too)."""
    return f"crew_{group_id}_{datetime.now():%Y%m%d-%H%M%S}_{uuid4().hex[:6]}"


def _event(festival_id: str, event_id: str | None) -> festivals.Event | None:
    return next((e for e in festivals.events_for(festival_id) if e.id == event_id), None)


def choose_videos(videos: list[dict]) -> tuple[str, list[dict]]:
    """What CREW gets: the event BE-11's can_combine found (group_clips.combine_event: CREW will not refuse its videos
    on the beat; the longest shared stretch first) and its placed angles, the first added first (a member's second copy
    of one video is not another angle). Only called when why_not_code() is None, so there is such an event."""
    event_id = group_clips.combine_event(videos)
    angles = group_clips._angles([v for v in videos if v["status"] == "placed"])
    return event_id, [v for v in angles if v["event_id"] == event_id]


def _link(videos: list[dict], folder: Path) -> list[Path]:
    """Each video into the run's upload/ folder as NN_<video id>.<ext>: a hard link, which takes no space and outlives
    the crew's copy; a copy where a link is not possible. Never the fan's file name: it may be 255 bytes long, and HOOK
    picks a caption by the clip's name, so every edit's names must differ."""
    folder.mkdir(parents=True)
    files = []
    for i, v in enumerate(videos):
        target = folder / f"{i + 1:02d}_{v['id']}{Path(v['original_name']).suffix.lower()}"
        try:
            os.link(v["path"], target)
        except OSError:
            shutil.copyfile(v["path"], target)
        files.append(target)
    return files


def _in_progress(conn, group_id: str) -> dict | None:
    return conn.execute("SELECT id FROM clips WHERE group_id = ? AND kind = 'crew' AND status IN (?, ?)"
                        " ORDER BY created_at DESC, rowid DESC LIMIT 1", (group_id, *IN_PROGRESS)).fetchone()


def _check(group_id: str, user_id: str) -> tuple[dict, list[dict]]:
    """The refusals of POST /runs, in order: 404 not_found, 409 crew_run_in_progress (+ id), 409 cannot_combine
    (+ why_not and why_not_code, BE-11's). Returns the crew and its videos. Inside a transaction, it reads under the
    write lock."""
    group = groups.member_group(group_id, user_id)
    running = _in_progress(db.connect(), group_id)
    if running:
        raise ApiError(409, "crew_run_in_progress", "your crew's edit is already being made: follow it",
                       id=running["id"])
    videos = group_clips.crew_clips(group_id)
    code = group_clips.why_not_code(videos, group_clips.overlaps([v for v in videos if v["status"] == "placed"]))
    if code:
        reason = group_clips.WHY_NOT[code]
        raise ApiError(409, CANNOT_COMBINE, reason, why_not=reason, why_not_code=code)
    return group, videos


def start(group_id: str, user_id: str, runs_dir: Path) -> str:
    """POST /api/groups/{id}/runs: save a queued crew edit started by `user_id`, its videos linked into
    runs_dir/<id>/upload/; returns its id. Errors: see _check(). A refused or broken start leaves no folder."""
    for _ in range(START_TRIES):
        run_id = _start_once(group_id, user_id, runs_dir)
        if run_id:
            return run_id
    raise RuntimeError(f"crew {group_id}: its videos kept changing while the edit was starting")


def _start_once(group_id: str, user_id: str, runs_dir: Path) -> str | None:
    """One try of start(); None if a chosen video was removed between the linking and the write lock."""
    group, videos = _check(group_id, user_id)                   # early, without the lock: a refusal costs nothing
    event_id, chosen = choose_videos(videos)
    run_id = new_run_id(group_id)
    run_dir, staging = runs_dir / run_id, runs_dir / f".{run_id}.staging"
    try:
        files = _link(chosen, staging / UPLOAD)
        context, step = _context(group, event_id, chosen, files)
        event = _event(group["festival"], event_id)
        if event:      # the reference the videos were placed on, kept for a retry or a restart (as a solo upload's)
            festivals.metadata_for(event, staging / festivals.CLIP_METADATA)
        with db.transaction() as conn:
            _, now = _check(group_id, user_id)                  # again, under the lock
            placed = {v["id"] for v in now if v["status"] == "placed"}
            if not {v["id"] for v in chosen} <= placed:
                logger.info("crew %s: a video went while the edit was starting; linking again", group_id)
                return None
            conn.execute(
                "INSERT INTO clips (id, user_id, kind, group_id, original_name, run_dir, festival, event_id,"
                " recorded_at, recorded_at_source, context, events, created_at)"
                " VALUES (?, ?, 'crew', ?, ?, ?, ?, ?, ?, ?, ?, json_array(json(?)), ?)",
                (run_id, user_id, group_id, files[0].name, str(run_dir), group["festival"], event_id,
                 context["recorded_at"], context["recorded_at_source"], json.dumps(context, ensure_ascii=False),
                 json.dumps(step, ensure_ascii=False), auth.iso(auth.utc_now())))
            staging.rename(run_dir)                             # in place before anyone can read the row
    except BaseException:
        shutil.rmtree(run_dir, ignore_errors=True)
        raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)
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
                                    "original_name": v["original_name"],
                                    "master_start_s": v["master_start_s"], "master_end_s": v["master_end_s"]}
                                   for v, f in zip(chosen, files, strict=True)]}}
    where = festival.name
    if event:
        where += f" · {event.stage} · {event.night}" + (" (simulat)" if event.simulated else "")   # CLAUDE.md §4.5
    return context, {"step": "event", "state": "done", "line": f"{where} · crew edit of {len(chosen)} videos"}


# --- reading --------------------------------------------------------------------------------------------------------

def _member(group_id: str | None, user_id: str) -> bool:
    return group_id is not None and db.connect().execute(
        "SELECT 1 FROM group_members WHERE group_id = ? AND user_id = ?", (group_id, user_id)).fetchone() is not None


def is_crew(clip_id: str) -> bool:
    """glow.api.retry_run: whether this clip is a crew edit."""
    return db.connect().execute("SELECT 1 FROM clips WHERE id = ? AND kind = 'crew'", (clip_id,)).fetchone() is not None


def readable(clip_id: str, user: dict) -> dict | None:
    """The clip if this user may read it, else None, which the API answers with 404 (also when it does not exist).
    A crew edit: every current member of its crew (the member who started it only while still in it), and the staff
    member it is assigned to while the starter lets the festival use it (BE-15); nobody once its crew is deleted. Any
    other clip: clips.get_readable."""
    clip = clips.get(clip_id)
    if clip is None or clip["kind"] != "crew":
        return clips.get_readable(clip_id, user)
    if clip["group_id"] is None:                    # its crew was deleted
        return None
    if _member(clip["group_id"], user["id"]):
        return clip
    staff = clips.get_readable(clip_id, user)       # its owner (the starter, who left) or the staff member assigned
    return staff if staff is not None and staff["assigned_to"] == user["id"] else None


def mine(clip_id: str, user_id: str) -> dict | None:
    """The clip if this fan may link its TikTok post (glow/posts_api.py), else None: a solo clip's owner, a crew edit's
    current members. Staff read the clips assigned to them (readable()) but never act for a fan."""
    clip = clips.get(clip_id)
    if clip is None or clip["kind"] == "choir":     # BE-24: a CHOIR run is the festival's clip, no fan's post
        return None
    if clip["kind"] == "crew":
        return clip if _member(clip["group_id"], user_id) else None
    return clip if clip["user_id"] == user_id else None


def _videos(clip: dict) -> list[dict]:
    """A crew edit's videos (context.crew.videos): id, user_id, file, original_name and master place of each."""
    return clip["context"].get("crew", {}).get("videos", [])


def owners(clip: dict) -> list[str]:
    """Whose footage a clip is (perks): a solo clip's owner; a crew edit's members whose video is in the final edit
    (context.crew.used, saved when it finishes; none before)."""
    if clip["kind"] != "crew":
        return [clip["user_id"]]
    return list(clip["context"].get("crew", {}).get("used", []))


def original(clip: dict) -> Path | None:
    """What GET /api/clips/{id}/original plays. A solo clip: its upload. A crew edit: the soundtrack's video, else
    the first of its videos still there (a member who removed their video or left took theirs out), else None."""
    upload = Path(clip["run_dir"]) / UPLOAD
    if clip["kind"] == "choir":                     # BE-24: only while its fan still consents (glow/choir_runs.py)
        from glow import choir_runs
        return choir_runs.original(clip)
    if clip["kind"] != "crew":
        return upload / clip["original_name"]
    names = [clip["original_name"], *(v["file"] for v in _videos(clip))]
    return next((upload / name for name in names if (upload / name).is_file()), None)


def edits(group_id: str) -> list[dict]:
    """The crew's edits (clips rows), the newest first: the timeline's `edits`."""
    rows = db.connect().execute("SELECT id FROM clips WHERE group_id = ? AND kind = 'crew'"
                                " ORDER BY created_at DESC, rowid DESC", (group_id,)).fetchall()
    return [clips.get(row["id"]) for row in rows]


# --- trying again, and members' videos that went --------------------------------------------------------------------

def retry(run_id: str, user: dict) -> None:
    """POST /api/runs/{id}/retry for a crew edit (glow/api.py), by any current member: queue it again. Inside BEGIN
    IMMEDIATE: 404 not_found (not a member), 409 not_failed, 409 crew_run_in_progress (+ id) while another edit of
    the crew is queued or processing (the rule of POST /runs). It is made again from its videos still there."""
    with db.transaction() as conn:
        clip = clips.get(run_id)
        if clip is None or not _member(clip["group_id"], user["id"]):
            raise ApiError(404, "not_found", f"no run '{run_id}'")
        if clip["status"] != "failed":
            raise ApiError(409, "not_failed", f"run '{run_id}' did not fail: only a failed run can be tried again")
        running = _in_progress(conn, clip["group_id"])
        if running:
            raise ApiError(409, "crew_run_in_progress", "your crew's edit is already being made: follow it",
                           id=running["id"])
        conn.execute(f"UPDATE clips SET {clips.QUEUED_AGAIN}, error_code = NULL WHERE id = ?", (run_id,))
    logger.info("crew edit %s queued again by %s", run_id, user["id"])


def _in_crew(conn, clip: dict) -> set[str]:
    """The ids of the edit's videos that are still in its crew: the crew video is there and its member has not left.
    None of them once the crew is deleted."""
    ids = [v["id"] for v in _videos(clip)]
    if clip["group_id"] is None or not ids:
        return set()
    return {row["id"] for row in conn.execute(
        "SELECT c.id FROM group_clips c JOIN group_members m ON m.group_id = c.group_id AND m.user_id = c.user_id"
        f" WHERE c.group_id = ? AND c.id IN ({', '.join('?' * len(ids))})", [clip["group_id"], *ids])}


def _drop_gone(run_id: str, run_dir: Path, clip: dict, kept: set[str]) -> None:
    """Unlink the edit's raw videos that are no longer in the crew (not in `kept`)."""
    for v in _videos(clip):
        if v["id"] not in kept and (run_dir / UPLOAD / v["file"]).exists():
            (run_dir / UPLOAD / v["file"]).unlink()
            logger.info("crew edit %s: the raw video of a member who removed it or left is gone (%s)", run_id, v["file"])


def tidy(run_id: str, run_dir: Path) -> None:
    """An ended crew edit keeps a raw video only while it is still in the crew (_in_crew): the links of the others are
    unlinked; the rendered edit stays. A queued or processing edit keeps them (process() leaves them out when it
    starts, and tidies when it ends). An edit whose crew was deleted loses its whole upload/ folder and its staff
    assignment, so no list shows it. Inside BEGIN IMMEDIATE, so a retry cannot slip between the status read and the
    unlinking. A row that is gone (never saved) takes its folder with it."""
    with db.transaction() as conn:
        clip = clips.get(run_id)
        if clip is None:
            shutil.rmtree(run_dir, ignore_errors=True)
            return
        if clip["status"] in IN_PROGRESS:
            return
        if clip["group_id"] is None:
            conn.execute("UPDATE clips SET assigned_to = NULL, assigned_at = NULL WHERE id = ?", (run_id,))
            if (run_dir / UPLOAD).exists():
                shutil.rmtree(run_dir / UPLOAD, ignore_errors=True)
                logger.info("crew edit %s: its crew was deleted; its raw videos are gone, the edit is kept", run_id)
            return
        _drop_gone(run_id, run_dir, clip, _in_crew(conn, clip))


def _tidy_each(edits: list[dict]) -> None:
    for edit in edits:
        try:
            tidy(edit["id"], Path(edit["run_dir"]))
        except Exception:      # the next startup's sweep() tries again
            logger.exception("crew edit %s: the links to removed videos were not tidied", edit["id"])


def after_removal(group_id: str) -> None:
    """BE-11's delete and leave (glow/group_clips.py), before it removes crew videos: once the caller's transaction is
    saved, tidy() every edit of the crew (in a helper thread, whose write lock waits for the caller's). A rolled-back
    leave loses nothing; with the crew deleted, its edits' group_id is NULL by then and tidy() empties their upload/."""
    conn = db.connect()
    found = conn.execute("SELECT id, run_dir FROM clips WHERE group_id = ? AND kind = 'crew'", (group_id,)).fetchall()
    if not found:
        return
    if not conn.in_transaction:
        _tidy_each(found)
        return

    def once_saved() -> None:
        try:
            _tidy_each(found)
        finally:
            db.close()

    threading.Thread(target=once_saved, name=f"tidy-crew-edits-{group_id}", daemon=True).start()


def sweep(runs_dir: Path) -> list[str]:
    """At startup (glow/api.py): what a tidy() could not do (the database stayed locked, the server stopped) is done
    now for every ended crew edit that still has raw videos, and the staging folders of starts a stopped server cut off
    are removed. Returns the names of the staging folders removed. Skipped without 009_crew_runs.sql (a test may start
    the API with other migrations)."""
    conn = db.connect()
    if "group_id" not in {column["name"] for column in conn.execute("PRAGMA table_info(clips)")}:
        return []
    removed = []
    for staging in sorted(runs_dir.glob(".crew_*.staging")):
        shutil.rmtree(staging, ignore_errors=True)
        removed.append(staging.name)
    if removed:
        logger.info("crew edits' staging folders left by a stopped start removed: %s", ", ".join(removed))
    ended = conn.execute("SELECT id, run_dir FROM clips WHERE kind = 'crew' AND status NOT IN (?, ?)",
                         IN_PROGRESS).fetchall()
    _tidy_each([edit for edit in ended if (Path(edit["run_dir"]) / UPLOAD).exists()])
    return removed


# --- the job on the shared worker -----------------------------------------------------------------------------------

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


def _fail(run_id: str, error: str, code: str | None = None) -> None:
    """clips.fail, with error_code set in the same transaction."""
    with db.transaction() as conn:
        clips.fail(run_id, error)
        conn.execute("UPDATE clips SET error_code = ? WHERE id = ?", (code, run_id))


def dispatch(clip_id: str) -> bool:
    """glow.api.process: True when the job is done here: a crew edit (process()), or a clip whose row is gone (deleted
    while it waited: logged and skipped). False for a solo clip, which the solo chain makes."""
    row = db.connect().execute("SELECT kind FROM clips WHERE id = ?", (clip_id,)).fetchone()
    if row is None:
        logger.warning("clip %s is gone: its job is skipped", clip_id)
        return True
    if row["kind"] != "crew":
        return False
    process(clip_id)
    return True


def _used(run_dir: Path, videos: list[dict]) -> list[str]:
    """The members whose video is in the final edit (edit.edl.json): a fan source that a segment shows or whose sound is
    the soundtrack, matched to the edit's videos by file name (the constant frame rate copy keeps it). A video left out
    before CREW, or an angle CREW did not need (crew.json: used false), is not in it."""
    edl = json.loads((run_dir / "edit.edl.json").read_text())
    keys = {segment["source"] for segment in edl["segments"]} | {edl["audio"]["source"]}
    names = {Path(edl["sources"][key]["path"]).name for key in keys if edl["sources"][key]["kind"] == "fan"}
    return list(dict.fromkeys(v["user_id"] for v in videos if v["file"] in names))


def process(run_id: str) -> None:
    """A crew edit's job on the editing worker (dispatch()): orchestrator.run_crew on its videos still in the crew (the
    others' links are dropped first), with the event's metadata kept at the start, every step stored as an event; then
    who is in the final edit (context.crew.used), the soundtrack, the poster, clips.finish, the staff share-out and
    those members' perks. CREW's refusal fails the edit with CREW's reason and error_code cannot_combine; any other
    error (the poster and finish included) fails it with the error, so a crash never leaves the crew's edit in
    progress. An edit whose crew was deleted while it waited fails without CREW. Then tidy()."""
    from glow import api, assign, orchestrator, perks
    from glow.agents import crew as CREW

    clip = clips.start(run_id)
    if clip is None:
        return
    run_dir = Path(clip["run_dir"])
    if clip["group_id"] is None:
        logger.info("crew edit %s: its crew was deleted while it waited; it is not made", run_id)
        _fail(run_id, "the crew was deleted before its edit was made")
        tidy(run_id, run_dir)
        return
    videos = _videos(clip)
    with db.transaction() as conn:      # a retry or a restart too: videos removed meanwhile are not CREW's
        kept = _in_crew(conn, clip)
        _drop_gone(run_id, run_dir, clip, kept)
    files = [run_dir / UPLOAD / v["file"] for v in videos
             if v["id"] in kept and (run_dir / UPLOAD / v["file"]).is_file()]
    try:
        if len(files) < 2:              # tried again after members took their videos out
            raise CREW.CrewError(f"CREW needs at least 2 videos; {len(files)} of this edit's {len(videos)} are still "
                                 "in the crew: start a new edit", [])
        metadata = festivals.clip_metadata(run_dir)
        if metadata is None:
            raise LookupError(f"the metadata of event '{clip['event_id']}' was not kept with the edit")
        report = orchestrator.run_crew(files, run_dir=run_dir, metadata_path=metadata, log=logger.info,
                                       on_step=lambda event: clips.append_event(run_id, event))
        db.connect().execute("UPDATE clips SET context = json_set(context, '$.crew.used', json(?)) WHERE id = ?",
                             (json.dumps(_used(run_dir, videos)), run_id))
        soundtrack = _keep_soundtrack(run_id, run_dir, files, report)
        api.write_poster(run_dir, soundtrack)
        clips.finish(run_id, run_dir, report)
    except CREW.CrewError as error:
        logger.warning("crew edit %s: CREW cannot make it: %s", run_id, error)
        _fail(run_id, str(error), CANNOT_COMBINE)
    except Exception as error:
        logger.exception("crew edit %s failed", run_id)
        _fail(run_id, f"{type(error).__name__}: {error}")
    else:
        assign.assign_finished(run_id)   # BE-15: to the next staff member, if ok and the starter consents
        done = clips.get(run_id)
        if done is not None and done["ok"]:
            for user_id in owners(done):  # BE-09: crew_edit for every member whose video is in the final edit
                perks.hook(user_id, "crew_edit")
    finally:
        tidy(run_id, run_dir)
