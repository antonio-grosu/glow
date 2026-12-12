"""The staff review queue (BE-15, US-12): the GLOW clips assigned to me, my decision on each, and everyone's share.
Who gets which clip is decided in glow/assign.py.

    GET   /api/staff/clips?status=new|approved|rejected&festival=<id>&limit=20&before=<cursor>
                                    -> 200 {"clips": [StaffClip], "next": cursor | null, "open_count": 12}
    PATCH /api/staff/clips/{id}     {"review_status": "approved" | "rejected", "note": "…" | null}  -> 200 StaffClip
    GET   /api/staff/workload       -> 200 {"staff": [{"user_id", "display_name", "active", "open", "reviewed"}]}

    StaffClip = ClipSummary (glow/clips_api.py) + {"fan_label": "Fan #3f9a", "fan_tiktok": "@handle" | null,
                "review": {"status", "note", "by": {"display_name"}, "at"} | null,
                "posts": [{"url", "latest": {"views", "shares"} | null, "source"}]}

Staff only: no session is 401 not_signed_in, a fan 403 forbidden. Only my own clips: the list shows them, and any other
id answers 404 not_found. `open_count` is how many of my clips are still `new`, whatever the filters; clips are listed
newest first. Errors (400): bad_status (the filter), unknown_festival, bad_review_status, bad_note (not text),
note_too_long (over 500 characters); limit outside 1–50 is invalid_request.

Privacy (CLAUDE.md §4): staff never see who the fan is. fan_label comes from a hash of the owner's id: stable, but
neither the id, the email nor the name. Until BE-08 stores TikTok handles fan_tiktok is null, and until BE-06 stores
linked posts `posts` is [].

At startup, the clips that wait for someone (missed or from before migration 010) are assigned (assign.assign_waiting).
"""
from __future__ import annotations

import asyncio
import hashlib
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, Query

from glow import assign, auth_api, clips, clips_api, festivals
from glow.errors import ApiError

MAX_NOTE_CHARS = 500


def _assign_missed_at_startup() -> None:
    if assign.ready():          # a test may start the API without migration 010
        made, waiting = assign.assign_waiting()
        if made or waiting:
            assign.logger.info("startup: %d waiting clip(s) assigned, %d still wait for someone active",
                               len(made), waiting)


@asynccontextmanager
async def _lifespan(app):
    """At API startup, after glow/api.py's migrations (FastAPI runs the app's lifespan first)."""
    await asyncio.to_thread(_assign_missed_at_startup)
    yield


router = APIRouter(lifespan=_lifespan)


def fan_label(user_id: str) -> str:
    """"Fan #3f9a": the first 4 hex digits of the SHA-256 of the owner's id. The same fan always has the same label;
    the label tells nothing of the id."""
    return f"Fan #{hashlib.sha256(user_id.encode()).hexdigest()[:4]}"


def _review(clip: dict, names: dict) -> dict | None:
    if clip["review_status"] == "new":
        return None
    return {"status": clip["review_status"], "note": clip["review_note"],
            "by": {"display_name": names.get(clip["reviewed_by"])}, "at": clip["reviewed_at"]}


def staff_clips(found: list[dict]) -> list[dict]:
    """StaffClips of these clips: their ClipSummary, the owner only as a label, the review, the linked posts."""
    names = assign.display_names({clip["reviewed_by"] for clip in found if clip["reviewed_by"]})
    return [{**clips_api.summary(clip), "fan_label": fan_label(clip["user_id"]), "fan_tiktok": None,
             "review": _review(clip, names), "posts": []} for clip in found]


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
    # BE-09: on "approved", call perks.evaluate(owner, "staff_pick") here once glow/perks.py exists.
    return staff_clips([clips.get(clip_id)])[0]


@router.get("/api/staff/workload")
def workload(user: dict = Depends(auth_api.require_staff)) -> dict:
    """Every staff member's share: open and reviewed clips, so anyone can see the shares are even."""
    return {"staff": assign.workload()}
