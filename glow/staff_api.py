"""The staff review queue (BE-15, US-12): the GLOW clips assigned to me, my decision on each, and everyone's share.
Who gets which clip is decided in glow/assign.py.

    GET   /api/staff/clips?status=new|approved|rejected&festival=<id>&limit=20&before=<cursor>
                                    -> 200 {"clips": [StaffClip], "next": cursor | null, "open_count": 12}
    PATCH /api/staff/clips/{id}     {"review_status": "approved" | "rejected", "note": "…" | null}  -> 200 StaffClip
    GET   /api/staff/workload       -> 200 {"staff": [{"user_id", "display_name", "active", "open", "reviewed"}]}

    StaffClip = ClipSummary (glow/clips_api.py) without `original_name`, with
                {"fan_label": "Fan #3f9a0c1e", "fan_tiktok": "@handle" | null,
                 "review": {"status", "note", "by": {"display_name"}, "at"} | null,
                 "posts": [{"url", "latest": {"views", "shares"} | null, "source": "tiktok" | "simulated" | null}]}

Staff only: no session is 401 not_signed_in, a fan 403 forbidden. Only my own clips: the list shows them, and any other
id answers 404 not_found, as does a clip whose fan took the usage clause back. `open_count` is how many of my clips are
still `new`, whatever the filters; clips are listed newest first. Errors (400): bad_status (the filter),
unknown_festival, bad_review_status, bad_note (not text), note_too_long (over 500 characters); limit outside 1–50 and a
body that is not JSON are invalid_request.

Privacy (CLAUDE.md §4): staff never see who the fan is.
- fan_label: the first 8 hex digits of the SHA-256 of the owner's id. Stable, but neither the id, the email nor the
  name.
- posts: the linked post's numbers only. Never TikTok's author name, title or the @handle: `url` is TikTok's link by
  video id (https://m.tiktok.com/v/<id>.html, which TikTok redirects to the post).
- fan_tiktok: null until BE-08 stores verified handles and the team decides to show them.
The staff member's GET /api/clips/{id} answers the same StaffClip (glow/clips_api.py).

An approval unlocks the festival's staff-pick perks for the fan (perks.hook, BE-09); a perk is never taken back.

At startup the clips that wait for someone (missed, or from before migration 010) are shared out (assign.py).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, Query

from glow import assign, auth_api, clips, clips_api, crew_runs, db, festivals, perks, stats
from glow.errors import ApiError

MAX_NOTE_CHARS = 500
FAN_LABEL_HEX = 8
POST_URL = "https://m.tiktok.com/v/{video_id}.html"     # TikTok's link by video id: no @handle in it


def _assign_missed_at_startup() -> None:
    """The startup share-out. An error is logged and does not stop GLOW: the next share-out takes the clips."""
    if not assign.ready():          # a test may start the API without migration 010
        return
    try:
        made, waiting = assign.assign_waiting()
    except Exception:
        assign.logger.exception("startup: the waiting clips are not assigned yet: the next share-out takes them")
        return
    if made or waiting:
        assign.logger.info("startup: %d waiting clip(s) assigned, %d still wait for someone active", len(made), waiting)


@asynccontextmanager
async def _lifespan(app):
    """At API startup, after glow/api.py's migrations (FastAPI runs the app's lifespan first)."""
    await asyncio.to_thread(_assign_missed_at_startup)
    yield


router = APIRouter(lifespan=_lifespan)


def fan_label(user_id: str) -> str:
    """"Fan #3f9a0c1e": the first 8 hex digits of the SHA-256 of the owner's id. The same fan always has the same
    label; the label tells nothing of the id."""
    return f"Fan #{hashlib.sha256(user_id.encode()).hexdigest()[:FAN_LABEL_HEX]}"


def _review(clip: dict, names: dict) -> dict | None:
    if clip["review_status"] == "new":
        return None
    return {"status": clip["review_status"], "note": clip["review_note"],
            "by": {"display_name": names.get(clip["reviewed_by"])}, "at": clip["reviewed_at"]}


def staff_posts(clip_ids: list[str]) -> dict[str, list[dict]]:
    """{clip id: its linked posts as staff see them}: the link by video id, the latest snapshot's views and shares (or
    None before the first one), and where the numbers come from ("simulated" is shown as such)."""
    if not clip_ids:
        return {}
    rows = db.connect().execute(
        "SELECT p.clip_id, p.video_id, p.user_id, p.verified, s.views, s.shares, s.source FROM clip_posts p"
        " LEFT JOIN post_stats s ON s.post_id = p.id"
        " AND s.fetched_at = (SELECT max(fetched_at) FROM post_stats WHERE post_id = p.id)"
        " WHERE p.clip_id IN (SELECT value FROM json_each(?)) ORDER BY p.linked_at", (json.dumps(clip_ids),))
    found: dict[str, list[dict]] = {}
    for row in rows:
        latest = None if row["views"] is None else {"views": row["views"], "shares": row["shares"]}
        found.setdefault(row["clip_id"], []).append({"url": POST_URL.format(video_id=row["video_id"]),
                                                     "latest": latest, "source": row["source"] or stats.source_of(row)})
    return found


def staff_clips(found: list[dict]) -> list[dict]:
    """StaffClips of these clips: their ClipSummary without the file name, the owner only as a label, the review, the
    linked posts' numbers."""
    names = assign.display_names({clip["reviewed_by"] for clip in found if clip["reviewed_by"]})
    posts = staff_posts([clip["id"] for clip in found])
    answers = []
    for clip in found:
        answer = {**clips_api.summary(clip), "fan_label": fan_label(clip["user_id"]), "fan_tiktok": None,
                  "review": _review(clip, names), "posts": posts.get(clip["id"], [])}
        del answer["original_name"]     # the fan's own file name can name them
        answers.append(answer)
    return answers


def staff_clip(clip: dict) -> dict:
    """One clip's StaffClip."""
    return staff_clips([clip])[0]


@router.get("/api/staff/clips")
def my_queue(status: str | None = None, festival: str | None = None, limit: int = Query(20, ge=1, le=50),
             before: str | None = None, user: dict = Depends(auth_api.require_staff)) -> dict:
    """The clips assigned to me ("De revizuit"), newest first, and how many I still have to review."""
    if status is not None and status not in assign.REVIEW_STATUSES:
        raise ApiError(400, "bad_status", f"status must be one of {', '.join(assign.REVIEW_STATUSES)}")
    if festival is not None:
        festivals.get(festival)                                                         # 400 unknown_festival
    found, next_cursor = clips.assigned_page(user["id"], limit, before, review_status=status, festival=festival)
    return {"clips": staff_clips(found), "next": next_cursor, "open_count": assign.open_count(user["id"])}


def _note(body: dict) -> str | None:
    """The review's note: text of at most 500 characters, or None when missing or blank."""
    note = body.get("note")
    if note is None:
        return None
    if not isinstance(note, str):
        raise ApiError(400, "bad_note", "the note must be text")
    note = note.strip()
    if len(note) > MAX_NOTE_CHARS:
        raise ApiError(400, "note_too_long", f"the note can have at most {MAX_NOTE_CHARS} characters")
    return note or None


@router.patch("/api/staff/clips/{clip_id}")
def review_clip(clip_id: str, user: dict = Depends(auth_api.require_staff),
                body: dict = Depends(auth_api.json_object)) -> dict:
    """Approve a clip of mine for repost, or reject it, with an optional note. Saved with who decided and when."""
    decision = body.get("review_status")
    if decision not in assign.DECISIONS:
        raise ApiError(400, "bad_review_status", f"review_status must be one of {', '.join(assign.DECISIONS)}")
    note = _note(body)
    if not assign.review(clip_id, user["id"], decision, note):
        raise ApiError(404, "not_found", f"no clip '{clip_id}' assigned to you")
    clip = clips.get(clip_id)
    if decision == "approved":
        for user_id in crew_runs.owners(clip):          # BE-13: a crew edit's members whose video is in it
            perks.hook(user_id, "staff_pick")           # the festival's staff-pick perks (BE-09); never raises
    return staff_clip(clip)


@router.get("/api/staff/workload")
def workload(user: dict = Depends(auth_api.require_staff)) -> dict:
    """Every staff member's share: open and reviewed clips, so anyone can see the shares are even."""
    return {"staff": assign.workload()}
