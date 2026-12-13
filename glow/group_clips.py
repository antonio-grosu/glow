"""Crew videos (BE-11, US-09): the raw videos members drop into a crew, placed on the concert by SYNC, and the crew's
shared timeline. The routes are glow/group_clips_api.py; like everything on glow/db.py, these functions run in worker
threads, never in async code.

- A video is `waiting` when it is added, `syncing` while SYNC runs on the crew videos' own worker
  (glow/group_clips_api.py), then `placed` (SYNC ok), `not_placed` (SYNC unsure or not_found) or `failed` (SYNC raised
  on every candidate event, or its result could not be saved; the errors are logged and kept in `sync`).
  - placed: master_start_s / master_end_s on its event's master timeline (SYNC's offset, and that plus the time it has
    both picture and sound); `sync` also keeps, for can_combine, the length CREW will measure (picture_s) and the
    beat grid it will hear (crew_beats).
  - not_placed: `sync` keeps only SYNC's status, confidence and reason; the artist, song and section it guessed stay
    in sync.json. event_id: at upload, the event the time names (null when several are candidates); once SYNC is
    done, the event it was placed on, null when not placed or failed.
- SYNC searches the references of the events BE-03's rules give for the crew's festival and the video's time
  (festivals.resolve), newest first, and stops at the first `ok`. A candidate whose SYNC raises is logged and skipped.
- At most 20 videos per crew, the same file (same sha256) only once, and at most 5 of a fan's crew videos waiting or
  syncing at once (429 too_many_in_progress: the SYNC worker is shared by everyone): all checked inside BEGIN
  IMMEDIATE, so parallel uploads cannot get past a limit together.
- Overlaps (timeline): stretches covered by 2 or more placed videos of the same event, split wherever the set of videos
  changes, so every piece lists exactly the videos that cover all of it. Boundaries less than 1 ms apart are one
  boundary at their mean (SYNC's sub-millisecond differences would otherwise make slivers).
- can_combine: true only when CREW (glow/agents/crew.py) will not refuse on the beat. A crew edit plays one member's
  sound without a break (CLAUDE.md section 6), from a beat to a beat, where a friend records too. So for every video
  CREW might take as the soundtrack (the longest stretch with a friend; ties all count), its window is worked out as
  CREW does (crew.choose_window on the stored beat grid) and must last at least 3 s. A video ends where CREW will
  say (its picture's length, if shorter), and a frame earlier still, for rounding. Without a stored grid: 3 s plus 2
  beats, else 4 s. Two copies of one member's video (same start and length within a frame) are one angle.
  why_not_code says why not, why_not the same in English.
- Only the member who dropped a video may remove it. Leaving a crew removes the leaver's videos; the last member leaving
  removes them all (groups.remove_clips): rows inside the caller's transaction, files once it is saved. A crew's
  folder goes with its last video. At startup, video folders of an existing crew that have no row are removed.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import secrets
import shutil
import sqlite3
import subprocess
import threading
from datetime import datetime
from itertools import groupby
from pathlib import Path

import numpy as np

from glow import auth, db, groups
from glow.agents import crew
from glow.errors import ApiError
from glow.media import FFmpegError, probe, write_frame

CLIP_LIMIT = 20                     # A7
IN_PROGRESS_LIMIT = 5               # a fan's crew videos waiting or syncing at once (every crew)
MIN_OVERLAP_S = crew.MIN_WINDOW_S   # 3 s, what CREW needs (one soundtrack with a friend recording too)
MIN_WINDOW_FRAMES = round(MIN_OVERLAP_S * crew.FPS)   # 90: CREW takes 89, so a frame of rounding never says yes wrongly
NO_GRID_S = 4.0                     # without a beat grid or a tempo: an overlap this long always holds 3 s on the beat
FRAME_S = 1 / crew.FPS
EDGE_S = 0.001                      # boundaries closer than this are one (SYNC agrees within 2 ms, ~0.1 ms on our tests)
POSTER = "poster.jpg"
POSTER_WIDTH = 540
POSTER_AT_S = 1.0
SYNC_FIELDS = ("status", "confidence", "artist", "song", "section")
SYNC_RANK = {"ok": 2, "unsure": 1, "not_found": 0}      # the result kept when no event's reference places the video
WHY_NOT = {   # why_not_code -> why_not
    "need_two_videos": "Drop at least 2 videos filmed at the same moment",
    "none_placed": "No video is placed on the concert yet",
    "one_placed": "Only one video is placed",
    "different_events": "Your placed videos are from different events",
    "overlap_too_short": f"Your videos do not overlap for {MIN_OVERLAP_S:g} s",
}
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


def _check_in_progress(conn, user_id: str) -> None:
    n = conn.execute("SELECT count(*) AS n FROM group_clips WHERE user_id = ? AND status IN ('waiting', 'syncing')",
                     (user_id,)).fetchone()["n"]
    if n >= IN_PROGRESS_LIMIT:
        raise ApiError(429, "too_many_in_progress",
                       f"you already have {IN_PROGRESS_LIMIT} crew videos waiting for SYNC: wait until one is placed")


def check_room(group_id: str, user_id: str) -> None:
    """409 group_clip_limit when the crew already has 20 videos; 429 too_many_in_progress when the fan already has 5
    crew videos waiting or syncing. Both are checked again when the video is saved."""
    conn = db.connect()
    _check_room(conn, group_id)
    _check_in_progress(conn, user_id)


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
    video was uploading), 409 duplicate_clip (with the crew's copy's clip_id), 409 group_clip_limit, then 429
    too_many_in_progress, so two uploads at the same moment cannot both take the last place. context is the upload's
    Resolution.public()."""
    with db.transaction() as conn:
        groups.member_group(group_id, user_id)
        same = conn.execute("SELECT id FROM group_clips WHERE group_id = ? AND sha256 = ?",
                            (group_id, facts["sha256"])).fetchone()
        if same:
            raise ApiError(409, "duplicate_clip", "this video is already in the crew", clip_id=same["id"])
        _check_room(conn, group_id)
        _check_in_progress(conn, user_id)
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
    """The API's GroupClip. Other members see a display name or "Fan #<last 4>", never an email. A video SYNC did not
    place shows no artist, song or section: they would be guesses (sync.json keeps them)."""
    base = f"/api/groups/{clip['group_id']}/clips/{clip['id']}"
    shown_sync = clip["sync"] if clip["status"] in ("placed", "not_placed") and clip["sync"] else None
    shown = SYNC_FIELDS if clip["status"] == "placed" else ("status", "confidence")
    return {"id": clip["id"],
            "user": {"user_id": clip["user_id"],
                     "display_name": groups.display_name(clip["user_id"], clip.get("user_display_name"))},
            "original_name": clip["original_name"], "duration_s": clip["duration_s"], "status": clip["status"],
            "sync": {k: shown_sync.get(k) if k in shown else None for k in SYNC_FIELDS} if shown_sync else None,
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


def _angles(placed: list[dict]) -> list[dict]:
    """The placed videos, a member's second copy of one video left out: same member, same event, same start and same
    length within a frame (a re-encoded copy has another sha256, but it is not another angle)."""
    kept: list[dict] = []
    for c in placed:
        length = c["master_end_s"] - c["master_start_s"]
        if not any(k["user_id"] == c["user_id"] and k["event_id"] == c["event_id"]
                   and abs(k["master_start_s"] - c["master_start_s"]) <= FRAME_S + 1e-9
                   and abs(k["master_end_s"] - k["master_start_s"] - length) <= FRAME_S + 1e-9 for k in kept):
            kept.append(c)
    return kept


def _longest_run_frames(mask: np.ndarray) -> int:
    edges = np.flatnonzero(np.diff(np.concatenate([[0], mask.astype(np.int8), [0]])))
    return int(max(edges[1::2] - edges[::2], default=0))


def _crew_end(clip: dict) -> float:
    """Where CREW will say the video ends: CREW's length is its picture's (LOOK), which can be shorter."""
    picture_s = (clip["sync"] or {}).get("picture_s")
    return min(clip["master_end_s"], clip["master_start_s"] + picture_s) if picture_s else clip["master_end_s"]


def _crew_accepts(sound: dict, clips: list[dict]) -> bool:
    """Whether CREW finds 3 s on the beat when `sound`'s recording is the soundtrack, worked out as crew.plan does
    (step 3) on the beat grid kept when SYNC placed it. Every video ends a frame before CREW's end (_crew_end), so
    rounding never makes it say yes where CREW says no."""
    fps, off = crew.FPS, sound["master_start_s"]
    n = max(0, math.floor((_crew_end(sound) - off) * fps + crew.EDGE) - 1)
    others = np.zeros(n, int)
    for c in clips:
        if c is not sound:
            a = max(0, math.ceil((c["master_start_s"] - off) * fps - crew.EDGE))
            b = min(n, math.floor((_crew_end(c) - off) * fps + crew.EDGE) - 1)
            if b > a:
                others[a:b] += 1
    grid = (sound["sync"] or {}).get("beats")
    if grid is None:        # placed before grids were kept, or the reference could not be heard
        bpm = next((c["sync"]["bpm"] for c in [sound, *clips] if (c["sync"] or {}).get("bpm")), None)
        need_s = MIN_OVERLAP_S + 2 * 60 / bpm if bpm else NO_GRID_S        # the overlap: the run and its last frame
        return _longest_run_frames(others >= 1) >= round(need_s * fps) - 1
    beats = sorted({f for t in grid if 0 <= (f := int(round((t - off) * fps))) <= n})
    if len(beats) < 8:      # no steady beat: CREW cuts every 0.5 s
        beats = list(range(0, n + 1, fps // 2))
    window = crew.choose_window(others, beats, {}, max(n, 1))      # never longer than n: no cap, no SENT needed
    return window is not None and window[1] - window[0] >= MIN_WINDOW_FRAMES


def _event_combines(clips: list[dict]) -> bool:
    """One event's placed angles: CREW takes as the soundtrack the video with the longest stretch where a friend
    records too (a tie is broken by SENT, unknown here), so every video that may be chosen must give 3 s on the beat."""
    cands = [{"clip": c, "span": (c["master_start_s"], _crew_end(c))} for c in clips]
    stretch = [crew.shared_stretch(c, cands) for c in cands]
    lengths = [s[1] - s[0] for s in stretch if s]
    if not lengths or max(lengths) < MIN_OVERLAP_S - 1e-9:
        return False
    tied = [c for c, s in zip(cands, stretch) if s and s[1] - s[0] >= max(lengths) - FRAME_S]
    return all(_crew_accepts(c["clip"], clips) for c in tied)


def combine_event(clips: list[dict]) -> str | None:
    """The event whose placed videos make a crew edit CREW will not refuse on the beat (the one with the longest
    shared stretch first), or None."""
    by_event: dict[str, list[dict]] = {}
    for c in _angles([c for c in clips if c["status"] == "placed"]):
        by_event.setdefault(c["event_id"], []).append(c)
    events = sorted((e for e in by_event if len(by_event[e]) > 1),
                    key=lambda e: -longest_shared(overlaps(by_event[e])))
    return next((e for e in events if _event_combines(by_event[e])), None)


def why_not_code(clips: list[dict], pieces: list[dict]) -> str | None:
    """None when the crew can combine; else one of WHY_NOT's codes. pieces: overlaps() of the placed videos."""
    angles = _angles([c for c in clips if c["status"] == "placed"])
    if len(clips) < 2:
        return "need_two_videos"
    if not angles:
        return "none_placed"
    if len(angles) == 1:
        return "one_placed"
    if len({c["event_id"] for c in angles}) == len(angles):
        return "different_events"
    if longest_shared(pieces) < MIN_OVERLAP_S - 1e-9 or combine_event(clips) is None:
        return "overlap_too_short"
    return None


def why_not(clips: list[dict], pieces: list[dict]) -> str | None:
    """None when the crew can combine; else why not, in plain words (English; why_not_code is the stable code)."""
    code = why_not_code(clips, pieces)
    return WHY_NOT[code] if code else None


def timeline(group_id: str, user_id: str) -> dict:
    """GET /api/groups/{id}/timeline: every video, the overlaps of the placed ones, and whether the crew can combine.
    404 not_found if `user_id` is not in the crew. `edits` is filled by glow/group_clips_api.py (BE-13)."""
    groups.member_group(group_id, user_id)
    clips = crew_clips(group_id)
    pieces = overlaps([c for c in clips if c["status"] == "placed"])
    code = why_not_code(clips, pieces)
    return {"clips": [public(c, user_id) for c in clips], "overlaps": pieces, "can_combine": code is None,
            "why_not": WHY_NOT[code] if code else None, "why_not_code": code, "edits": []}


# --- SYNC on the crew videos' worker --------------------------------------------------------------------------------

class NotSynced(Exception):
    """SYNC raised against the reference of every candidate event (each error was logged)."""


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


def _save_or_fail(clip_id: str, status: str, sync: dict, *place) -> bool:
    """_save, tried a second time if the database fails; then the video is stored as failed. If even that cannot be
    saved, it stays syncing and the next start queues it again. False only when the video was removed meanwhile."""
    for attempt in (1, 2):
        try:
            return _save(clip_id, status, sync, *place)
        except sqlite3.Error:
            logger.exception("video %s: SYNC's result was not saved (try %d of 2)", clip_id, attempt)
    try:
        return _save(clip_id, "failed", {"error": "SYNC's result could not be saved"}, None)
    except sqlite3.Error:
        logger.exception("video %s: not saved as failed either; it is synced again at the next start", clip_id)
        return True


def place(clip: dict) -> tuple[dict, str | None]:
    """SYNC against the references of the video's candidate events, newest first, until one is `ok`. Returns SYNC's
    result (the best one when none is ok) and its event's id; writes it as sync.json next to the video. A candidate
    whose SYNC raises is logged and the next one tried; NotSynced if every one raised."""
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
        best, errors = None, []
        for event in resolution.candidates:
            try:
                res = SYNC.run(video, metadata_path=festivals.metadata_for(event), run_dir=video.parent, plot=False)
            except Exception as error:
                logger.exception("crew %s: SYNC failed on video %s against event %s", clip["group_id"], clip["id"],
                                 event.id)
                errors.append(f"{event.id}: {type(error).__name__}: {error}")
                continue
            res.pop("_run_dir", None)
            if best is None or SYNC_RANK[res["status"]] > SYNC_RANK[best[0]["status"]]:
                best = (res, event.id)
            if res["status"] == "ok":
                break
        if best is None:
            raise NotSynced("; ".join(errors) or "no candidate event")
    result, event_id = best
    (video.parent / "sync.json").write_text(json.dumps({**result, "event_id": event_id}, indent=2,
                                                       ensure_ascii=False) + "\n")
    return result, event_id


def picture_s(video: Path) -> float | None:
    """The length CREW's LOOK will measure: the picture's frames over ffprobe's frame rate (glow/look.py), read from
    the file's header. On a phone video with a variable frame rate it can be well under the stream's duration. None
    when the header does not say."""
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=nb_frames",
                              "-of", "default=nw=1:nk=1", str(video)], capture_output=True, text=True, timeout=30)
        return round(int(out.stdout.strip()) / probe(str(video))["video"]["fps"], 3)
    except (ValueError, TypeError, KeyError, ZeroDivisionError, OSError, subprocess.SubprocessError, FFmpegError):
        return None


def crew_beats(res: dict, duration_s: float) -> dict | None:
    """The beats CREW hears when this placed video is the soundtrack (crew._music: the reference around its
    recording), in master seconds, for can_combine. Through the reference cache: about 0.2 s. None if the reference
    cannot be heard (logged); can_combine then asks for a longer overlap."""
    from glow.music import music_map

    if res.get("reference") is None or res.get("ref_offset_s") is None:
        return None
    try:
        ref_master = res["master_offset_s"] - res["ref_offset_s"]
        heard = music_map(crew.ROOT / res["reference"], max(0.0, res["ref_offset_s"]), res["ref_offset_s"] + duration_s,
                          offset_s=ref_master, with_drops=False, cached=True)
    except Exception:
        logger.exception("no beat grid for %s", res.get("clip"))
        return None
    return {"bpm": heard["bpm"], "beats": heard["beats"]}


def sync_clip(clip_id: str) -> None:
    """The worker's job for one video: waiting -> syncing -> placed / not_placed / failed."""
    clip = _start(clip_id)
    if clip is None:
        return
    try:
        res, event_id = place(clip)
    except NotSynced as error:
        saved = _save_or_fail(clip_id, "failed", {"error": str(error)}, None)
    except Exception as error:
        logger.exception("crew %s: SYNC failed on video %s", clip["group_id"], clip_id)
        saved = _save_or_fail(clip_id, "failed", {"error": f"{type(error).__name__}: {error}"}, None)
    else:
        if res["status"] == "ok":
            start = float(res["master_offset_s"])
            picture = picture_s(Path(clip["path"]))
            sync = ({k: res.get(k) for k in SYNC_FIELDS} | {"reason": res.get("reason"), "picture_s": picture}
                    | (crew_beats(res, min(clip["duration_s"], picture or clip["duration_s"])) or {}))
            saved = _save_or_fail(clip_id, "placed", sync, event_id, round(start, 6),
                                  round(start + clip["duration_s"], 6))
        else:
            sync = {k: res.get(k) for k in ("status", "confidence", "reason")}
            saved = _save_or_fail(clip_id, "not_placed", sync, None)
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

def prune(group_folder: Path) -> None:
    """Remove a crew's folder if no video is left in it."""
    try:
        group_folder.rmdir()
    except OSError:          # not empty (or already gone)
        pass


def _remove_files(clips: list[dict]) -> None:
    """Delete each video's folder (the video, its poster, sync.json), then its crew's folder if that is left empty."""
    for clip in clips:
        shutil.rmtree(Path(clip["path"]).parent, ignore_errors=True)
    for group_folder in {Path(clip["path"]).parent.parent for clip in clips}:
        prune(group_folder)


def discard_upload(clip_id: str, clip_dir: Path) -> None:
    """An upload that was refused or broke off: its folder goes, unless its row was saved after all (then the files
    belong to a video of the crew)."""
    try:
        saved = db.connect().execute("SELECT 1 FROM group_clips WHERE id = ?", (clip_id,)).fetchone() is not None
    except sqlite3.Error:
        logger.exception("video %s: could not tell whether it was saved; its files are kept", clip_id)
        return
    if not saved:
        shutil.rmtree(clip_dir, ignore_errors=True)
        prune(clip_dir.parent)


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
    the files of the rows that are really gone (and the crew's folder, once empty)."""
    from glow import crew_runs      # BE-13: once saved, the crew's ended edits drop their links to these videos
    crew_runs.after_removal(group_id)
    conn = db.connect()
    clips = conn.execute("SELECT id, group_id, path FROM group_clips WHERE group_id = ? AND (? IS NULL OR user_id = ?)",
                         (group_id, user_id, user_id)).fetchall()
    conn.execute("DELETE FROM group_clips WHERE group_id = ? AND (? IS NULL OR user_id = ?)",
                 (group_id, user_id, user_id))
    if not clips:
        return
    if not conn.in_transaction:
        _remove_files(clips)
        return

    def once_saved() -> None:
        try:
            with db.transaction() as own:
                gone = [c for c in clips
                        if own.execute("SELECT 1 FROM group_clips WHERE id = ?", (c["id"],)).fetchone() is None]
            _remove_files(gone)
            logger.info("crew %s: %d video(s) removed%s", group_id, len(gone), f" with {user_id}" if user_id else "")
        except Exception:
            logger.exception("crew %s: the files of removed videos were not deleted", group_id)
        finally:
            db.close()

    threading.Thread(target=once_saved, name=f"remove-crew-videos-{group_id}", daemon=True).start()


def sweep(root: Path) -> list[Path]:
    """At startup: remove the video folders (root/<crew>/gc_*) of crews in the database that have no row (an upload
    the server stopped in the middle of, files a removal could not delete), then empty crew folders. Folders of crews
    the database does not know are kept: the database may be another one (a test's), not the one these files belong
    to. Returns the folders removed."""
    conn = db.connect()
    if not root.is_dir() or not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'group_clips'").fetchone():
        return []
    removed = []
    for group_folder in sorted(p for p in root.iterdir() if p.is_dir()):
        if conn.execute("SELECT 1 FROM groups WHERE id = ?", (group_folder.name,)).fetchone():
            for clip_dir in sorted(group_folder.glob("gc_*")):
                if clip_dir.is_dir() and not conn.execute("SELECT 1 FROM group_clips WHERE id = ?",
                                                          (clip_dir.name,)).fetchone():
                    shutil.rmtree(clip_dir, ignore_errors=True)
                    removed.append(clip_dir)
        prune(group_folder)
    return removed
