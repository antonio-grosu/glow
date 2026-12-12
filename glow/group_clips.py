"""Crew videos (BE-11, US-09): the raw videos members drop into a crew, placed on the concert by SYNC, and the crew's
shared timeline. The routes are glow/group_clips_api.py; like everything on glow/db.py, these functions run in worker
threads, never in async code.

- A video is `waiting` when it is added, `syncing` while SYNC runs on the shared worker, then `placed` (SYNC ok),
  `not_placed` (SYNC unsure or not_found; its reason is kept in the `sync` column and sync.json) or `failed` (SYNC
  raised; the error is logged and kept in `sync`). A placed video has master_start_s / master_end_s on its event's
  master timeline: SYNC's offset, and that plus the time it has both picture and sound.
- SYNC searches the references of the events BE-03's rules give for the crew's festival and the video's time
  (festivals.resolve), newest first, and stops at the first `ok`.
- At most 20 videos per crew, and the same file (same sha256) only once: both checked inside BEGIN IMMEDIATE, so
  parallel uploads cannot get past 20 together.
- Overlaps (timeline): stretches covered by 2 or more placed videos of the same event, split wherever the set of videos
  changes, so every piece lists exactly the videos that cover all of it. Boundaries less than 1 ms apart are one
  boundary at their mean (SYNC's sub-millisecond differences would otherwise make slivers).
- A crew edit plays one member's sound without a break (CLAUDE.md section 6), so it can combine when one placed video
  records at least 3 s in one piece while a friend records too: the same rule as CREW's (glow/agents/crew.py).
- Only the member who dropped a video may remove it. Leaving a crew removes the leaver's videos; the last member leaving
  removes them all (groups.remove_clips): rows inside the caller's transaction, files once it is saved.
"""
from __future__ import annotations

import hashlib
import json
import logging
import secrets
import shutil
import threading
from datetime import datetime
from itertools import groupby
from pathlib import Path

from glow import auth, db, groups
from glow.agents.crew import MIN_WINDOW_S
from glow.errors import ApiError
from glow.media import FFmpegError, probe, write_frame

CLIP_LIMIT = 20                     # A7
MIN_OVERLAP_S = MIN_WINDOW_S        # 3 s, what CREW needs (one soundtrack with a friend recording too)
EDGE_S = 0.001                      # boundaries closer than this are one (SYNC agrees within 2 ms, ~0.1 ms on our tests)
POSTER = "poster.jpg"
POSTER_WIDTH = 540
POSTER_AT_S = 1.0
SYNC_FIELDS = ("status", "confidence", "artist", "song", "section")
SYNC_RANK = {"ok": 2, "unsure": 1, "not_found": 0}      # the result kept when no event's reference places the video
SELECT_WITH_NAME = ("SELECT c.*, u.display_name AS user_display_name FROM group_clips c JOIN users u ON u.id = c.user_id"
                    " WHERE c.group_id = ?")

logger = logging.getLogger("uvicorn.error").getChild("glow.group_clips")


def _now() -> str:
    return auth.iso(auth.utc_now())


def new_clip_id() -> str:
    """A short random id such as "gc_4k9x2m7q"."""
    return "gc_" + "".join(secrets.choice(auth.USER_ID_CHARS) for _ in range(8))


def _decoded(row: dict | None) -> dict | None:
    if row is None:
        return None
    return {**row, "sync": json.loads(row["sync"]) if row["sync"] else None}


# --- adding a video -------------------------------------------------------------------------------------------------

def _count(conn, group_id: str) -> int:
    return conn.execute("SELECT count(*) AS n FROM group_clips WHERE group_id = ?", (group_id,)).fetchone()["n"]


def _check_room(conn, group_id: str) -> None:
    if _count(conn, group_id) >= CLIP_LIMIT:
        raise ApiError(409, "group_clip_limit", f"the crew already has {CLIP_LIMIT} videos")


def check_room(group_id: str) -> None:
    """409 group_clip_limit when the crew already has 20 videos (checked again when the video is saved)."""
    _check_room(db.connect(), group_id)


def file_facts(path: Path) -> dict:
    """{"sha256", "duration_s"} of an uploaded video; the duration is where it has both picture and sound."""
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            digest.update(chunk)
    info = probe(str(path))
    duration = min(info["video"]["duration"], info["audio"]["duration"])
    return {"sha256": digest.hexdigest(), "duration_s": round(duration, 6)}


def write_poster(video: Path, duration_s: float) -> None:
    """poster.jpg next to the video: its frame at 1 s (the middle of a shorter one). A video without a poster is still
    added, so a failure is logged, not raised."""
    try:
        write_frame(video, min(POSTER_AT_S, duration_s / 2), video.parent / POSTER, POSTER_WIDTH)
    except FFmpegError:
        logger.exception("no poster for %s", video.parent.name)


def add(clip_id: str, group_id: str, user_id: str, video: Path, facts: dict, context: dict) -> dict:
    """Save a new `waiting` video. Inside BEGIN IMMEDIATE: 404 not_found (the member left, or the crew went, while the
    video was uploading), 409 duplicate_clip (with the crew's copy's clip_id), then 409 group_clip_limit, so two
    uploads at the same moment cannot both take the 20th place. context is the upload's Resolution.public()."""
    with db.transaction() as conn:
        groups.member_group(group_id, user_id)
        same = conn.execute("SELECT id FROM group_clips WHERE group_id = ? AND sha256 = ?",
                            (group_id, facts["sha256"])).fetchone()
        if same:
            raise ApiError(409, "duplicate_clip", "this video is already in the crew", clip_id=same["id"])
        _check_room(conn, group_id)
        conn.execute(
            "INSERT INTO group_clips (id, group_id, user_id, original_name, path, sha256, duration_s, recorded_at,"
            " recorded_at_source, event_id, added_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (clip_id, group_id, user_id, video.name, str(video), facts["sha256"], facts["duration_s"],
             context["recorded_at"], context["recorded_at_source"], (context["event"] or {}).get("id"), _now()))
        row = conn.execute(SELECT_WITH_NAME + " AND c.id = ?", (group_id, clip_id)).fetchone()
    logger.info("crew %s: video %s added by %s (%.1f s)", group_id, clip_id, user_id, facts["duration_s"])
    return _decoded(row)


# --- reading --------------------------------------------------------------------------------------------------------


def member_clip(group_id: str, clip_id: str, user_id: str) -> dict:
    """A video of a crew `user_id` is in; 404 not_found for a crew they are not in and for a video not in it alike."""
    groups.member_group(group_id, user_id)
    row = db.connect().execute(SELECT_WITH_NAME + " AND c.id = ?", (group_id, clip_id)).fetchone()
    if row is None:
        raise ApiError(404, "not_found", f"no video '{clip_id}' in this crew")
    return _decoded(row)


def crew_clips(group_id: str) -> list[dict]:
    """Every video of the crew, the first added first."""
    rows = db.connect().execute(SELECT_WITH_NAME + " ORDER BY c.added_at, c.rowid", (group_id,)).fetchall()
    return [_decoded(row) for row in rows]


def public(clip: dict, viewer_id: str) -> dict:
    """The API's GroupClip. Other members see a display name or "Fan #<last 4>", never an email."""
    base = f"/api/groups/{clip['group_id']}/clips/{clip['id']}"
    shown_sync = clip["sync"] if clip["status"] in ("placed", "not_placed") and clip["sync"] else None
    return {"id": clip["id"],
            "user": {"user_id": clip["user_id"],
                     "display_name": groups.display_name(clip["user_id"], clip.get("user_display_name"))},
            "original_name": clip["original_name"], "duration_s": clip["duration_s"], "status": clip["status"],
            "sync": {k: shown_sync.get(k) for k in SYNC_FIELDS} if shown_sync else None,
            "master_start_s": clip["master_start_s"], "master_end_s": clip["master_end_s"],
            "poster_url": f"{base}/poster.jpg" if (Path(clip["path"]).parent / POSTER).exists() else None,
            "video_url": f"{base}/video", "added_at": clip["added_at"], "mine": clip["user_id"] == viewer_id}


# --- the timeline: overlaps and whether the crew can combine --------------------------------------------------------

def _snap(values: list[float]) -> dict[float, float]:
    """Each value -> its boundary: values less than EDGE_S after the first of a group are one boundary, at their mean."""
    snapped: dict[float, float] = {}
    group: list[float] = []
    for v in sorted(set(values)) + [float("inf")]:
        if group and v - group[0] >= EDGE_S:
            mean = sum(group) / len(group)
            snapped.update({g: mean for g in group})
            group = []
        group.append(v)
    return snapped


def overlaps(placed: list[dict]) -> list[dict]:
    """The stretches covered by 2+ placed videos of the same event, split where the set of videos changes.

    placed: [{"id", "event_id", "master_start_s", "master_end_s"}], in the order the clip_ids are listed.
    Returns [{"start_s", "end_s", "clip_ids"}] sorted by start (then end), times rounded to the microsecond."""
    pieces = []
    by_event = sorted(placed, key=lambda c: c["event_id"] or "")
    for _, same_event in groupby(by_event, key=lambda c: c["event_id"] or ""):
        clips = list(same_event)
        snap = _snap([t for c in clips for t in (c["master_start_s"], c["master_end_s"])])
        spans = [(c, snap[c["master_start_s"]], snap[c["master_end_s"]]) for c in clips]
        points = sorted(set(snap.values()))
        last = None
        for a, b in zip(points, points[1:]):
            ids = [c["id"] for c, start, end in spans if start <= a and b <= end]
            if len(ids) < 2:
                last = None
                continue
            if last and last["clip_ids"] == ids:
                last["end_s"] = b
            else:
                last = {"start_s": a, "end_s": b, "clip_ids": ids}
                pieces.append(last)
    for p in pieces:
        p["start_s"], p["end_s"] = round(p["start_s"], 6), round(p["end_s"], 6)
    return sorted(pieces, key=lambda p: (p["start_s"], p["end_s"]))


def longest_shared(pieces: list[dict]) -> float:
    """The longest stretch in one piece where one video records and a friend's too: what one crew edit can use."""
    best = 0.0
    for clip_id in {i for p in pieces for i in p["clip_ids"]}:
        run_start = run_end = None
        for p in (p for p in pieces if clip_id in p["clip_ids"]):
            if run_end is not None and abs(p["start_s"] - run_end) < 1e-9:
                run_end = p["end_s"]
            else:
                run_start, run_end = p["start_s"], p["end_s"]
            best = max(best, run_end - run_start)
    return round(best, 6)


def why_not(clips: list[dict], pieces: list[dict]) -> str | None:
    """None when the crew can combine (an overlap of at least 3 s in one video); else why not, in plain words."""
    placed = [c for c in clips if c["status"] == "placed"]
    if len(clips) < 2:
        return "Drop at least 2 videos filmed at the same moment"
    if not placed:
        return "No video is placed on the concert yet"
    if len(placed) == 1:
        return "Only one video is placed"
    if len({c["event_id"] for c in placed}) == len(placed):
        return "Your placed videos are from different events"
    if longest_shared(pieces) < MIN_OVERLAP_S - 1e-9:
        return f"Your videos do not overlap for {MIN_OVERLAP_S:g} s"
    return None


def timeline(group_id: str, user_id: str) -> dict:
    """GET /api/groups/{id}/timeline: every video, the overlaps of the placed ones, and whether the crew can combine.
    404 not_found if `user_id` is not in the crew. `edits` is filled by glow/group_clips_api.py (BE-13)."""
    groups.member_group(group_id, user_id)
    clips = crew_clips(group_id)
    pieces = overlaps([c for c in clips if c["status"] == "placed"])
    reason = why_not(clips, pieces)
    return {"clips": [public(c, user_id) for c in clips], "overlaps": pieces, "can_combine": reason is None,
            "why_not": reason, "edits": []}


# --- SYNC on the shared worker --------------------------------------------------------------------------------------

def _start(clip_id: str) -> dict | None:
    """Mark a waiting video as syncing; None if it is not waiting (removed meanwhile, or already done)."""
    conn = db.connect()
    row = conn.execute("UPDATE group_clips SET status = 'syncing' WHERE id = ? AND status = 'waiting' RETURNING *",
                       (clip_id,)).fetchone()
    if row is None:
        return None
    festival = conn.execute("SELECT festival FROM groups WHERE id = ?", (row["group_id"],)).fetchone()
    return {**_decoded(row), "festival": festival["festival"] if festival else None}


def _save(clip_id: str, status: str, sync: dict, event_id: str | None, start: float | None = None,
          end: float | None = None) -> bool:
    """Store SYNC's outcome; False when the video was removed while SYNC ran."""
    return db.connect().execute(
        "UPDATE group_clips SET status = ?, sync = ?, event_id = ?, master_start_s = ?, master_end_s = ?"
        " WHERE id = ? AND status = 'syncing'",
        (status, json.dumps(sync, ensure_ascii=False), event_id, start, end, clip_id)).rowcount == 1


def place(clip: dict) -> tuple[dict, str | None]:
    """SYNC against the references of the video's candidate events, newest first, until one is `ok`. Returns SYNC's
    result (the best one when none is ok) and its event's id; writes it as sync.json next to the video."""
    from glow import festivals
    from glow.agents import sync as SYNC

    video = Path(clip["path"])
    when = datetime.fromisoformat(clip["recorded_at"]) if clip["recorded_at"] else None
    source = clip["recorded_at_source"]
    try:
        resolution = festivals.resolve(clip["festival"], when if source == "fan" else None,
                                       when if source == "file" else None)
    except ApiError as error:                     # the reference went away after the upload
        best = ({"agent": "SYNC", "clip": video.name, "status": "not_found", "confidence": 0.0,
                 "master_offset_s": None, "reason": error.detail}, None)
    else:
        best = None
        for event in resolution.candidates:
            res = SYNC.run(video, metadata_path=festivals.metadata_for(event), run_dir=video.parent, plot=False)
            res.pop("_run_dir", None)
            if best is None or SYNC_RANK[res["status"]] > SYNC_RANK[best[0]["status"]]:
                best = (res, event.id)
            if res["status"] == "ok":
                break
    result, event_id = best
    (video.parent / "sync.json").write_text(json.dumps({**result, "event_id": event_id}, indent=2,
                                                       ensure_ascii=False) + "\n")
    return result, event_id


def sync_clip(clip_id: str) -> None:
    """The worker's job for one video: waiting -> syncing -> placed / not_placed / failed."""
    clip = _start(clip_id)
    if clip is None:
        return
    try:
        res, event_id = place(clip)
    except Exception as error:
        logger.exception("crew %s: SYNC failed on video %s", clip["group_id"], clip_id)
        saved = _save(clip_id, "failed", {"error": f"{type(error).__name__}: {error}"}, clip["event_id"])
    else:
        sync = {k: res.get(k) for k in SYNC_FIELDS} | {"reason": res.get("reason")}
        if res["status"] == "ok":
            start = float(res["master_offset_s"])
            saved = _save(clip_id, "placed", sync, event_id, round(start, 6), round(start + clip["duration_s"], 6))
        else:
            saved = _save(clip_id, "not_placed", sync, event_id or clip["event_id"])
        logger.info("crew %s: video %s %s (%s)", clip["group_id"], clip_id,
                    "placed" if res["status"] == "ok" else "not placed", res.get("reason") or res["status"])
    if not saved:            # removed while SYNC ran, which may have written its folder again
        _remove_files([clip])


def requeue_unfinished() -> list[str]:
    """At startup: the videos the last server left waiting or syncing are waiting again; their ids, the first added
    first. [] when 008_group_clips.sql's table is not there (a test may start the API with other migrations)."""
    conn = db.connect()
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'group_clips'").fetchone():
        return []
    with db.transaction() as conn:
        ids = [row["id"] for row in conn.execute(
            "SELECT id FROM group_clips WHERE status IN ('waiting', 'syncing') ORDER BY added_at, rowid")]
        conn.execute("UPDATE group_clips SET status = 'waiting' WHERE status = 'syncing'")
    return ids


# --- removing -------------------------------------------------------------------------------------------------------

def _remove_files(clips: list[dict], group_folder: Path | None = None) -> None:
    """Delete each video's folder (the video, its poster, sync.json); then the crew's folder if it is left empty."""
    for clip in clips:
        shutil.rmtree(Path(clip["path"]).parent, ignore_errors=True)
    if group_folder:
        try:
            group_folder.rmdir()
        except OSError:
            pass


def delete(group_id: str, clip_id: str, user_id: str) -> None:
    """DELETE /api/groups/{id}/clips/{clip_id}: the member who dropped the video removes it, with its files.
    404 not_found (not in the crew, no such video); 403 not_yours (a friend's video)."""
    with db.transaction() as conn:
        clip = member_clip(group_id, clip_id, user_id)
        if clip["user_id"] != user_id:
            raise ApiError(403, "not_yours", "only the member who dropped this video can remove it")
        conn.execute("DELETE FROM group_clips WHERE id = ?", (clip_id,))
    _remove_files([clip])
    from glow import crew_runs      # BE-13: the crew's ended edits drop their link to this video
    crew_runs.after_removal(group_id)
    logger.info("crew %s: video %s removed by %s", group_id, clip_id, user_id)


def remove_from_crew(group_id: str, user_id: str | None = None) -> None:
    """groups.remove_clips: delete the rows of the videos `user_id` dropped in the crew (all of them when None), inside
    the caller's transaction if there is one; their files go once it is saved, so a rolled-back leave loses nothing.

    A helper thread opens its own BEGIN IMMEDIATE, which waits until the caller's transaction has ended, then deletes
    the files of the rows that are really gone (and the crew's folder, if the crew went too)."""
    from glow import crew_runs      # BE-13: once saved, the crew's ended edits drop their links to these videos
    crew_runs.after_removal(group_id)
    conn = db.connect()
    clips = conn.execute("SELECT id, group_id, path FROM group_clips WHERE group_id = ? AND (? IS NULL OR user_id = ?)",
                         (group_id, user_id, user_id)).fetchall()
    conn.execute("DELETE FROM group_clips WHERE group_id = ? AND (? IS NULL OR user_id = ?)",
                 (group_id, user_id, user_id))
    group_folder = Path(clips[0]["path"]).parent.parent if clips and user_id is None else None
    if not clips:
        return
    if not conn.in_transaction:
        _remove_files(clips, group_folder)
        return

    def once_saved() -> None:
        try:
            with db.transaction() as own:
                gone = [c for c in clips
                        if own.execute("SELECT 1 FROM group_clips WHERE id = ?", (c["id"],)).fetchone() is None]
                crew_gone = own.execute("SELECT 1 FROM groups WHERE id = ?", (group_id,)).fetchone() is None
            _remove_files(gone, group_folder if crew_gone else None)
            logger.info("crew %s: %d video(s) removed%s", group_id, len(gone), f" with {user_id}" if user_id else "")
        except Exception:
            logger.exception("crew %s: the files of removed videos were not deleted", group_id)
        finally:
            db.close()

    threading.Thread(target=once_saved, name=f"remove-crew-videos-{group_id}", daemon=True).start()
