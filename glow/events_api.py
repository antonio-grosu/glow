"""Staff endpoints for events and their reference recordings (BE-17; the rules and the ingest: glow/events.py).

    POST  /api/staff/events                 {"festival","stage","night","starts_at","ends_at","sets"?}  -> 201 Event
    GET   /api/staff/events?festival=<id>                                                   -> 200 {"events": [Event]}
    PATCH /api/staff/events/{id}            the fields to change                            -> 200 Event
    POST  /api/staff/events/{id}/reference?name=<file>&recording_started_at=<ISO, optional>
                                            the file's bytes (at most 10 GB, streamed to disk) -> 202 {"reference": Reference}
    GET   /api/staff/events/{id}/reference                                                  -> 200 Reference

    Event     = {"id","festival","stage","night","starts_at","ends_at","sets": [{"artist","song","ref_start_s",
                 "ref_end_s"}],"reference": Reference | null,"simulated": bool}
    Reference = {"id","kind": "video" | "audio","duration_s","recording_started_at","status": "uploading" |
                 "processing" | "ready" | "failed","error","processing_s","covers": {"from","to"} | null}

Staff only: no session 401 not_signed_in, a fan 403 forbidden. Errors: 400 bad_event, unknown_festival, bad_type,
needs_audio, bad_recording_started_at, empty_upload; 404 not_found; 409 event_overlap; 413 too_large. Times are
ISO 8601 with a time zone; answers are in UTC (Z). At startup: unfinished ingests are queued again and, in
development, the SIMULATED test event is imported (glow/events.py).
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, Depends, Request

from glow import events
from glow.auth_api import json_object, require_staff
from glow.errors import ApiError

MAX_REFERENCE_BYTES = 10 * 1024 ** 3     # 10 GB, as the web app checks (web/src/shared/events.ts)


@asynccontextmanager
async def _lifespan(app):
    """At API startup (after glow/api.py's migrations); the database is never used from async code (glow/db.py)."""
    await asyncio.to_thread(events.startup)
    yield


router = APIRouter(lifespan=_lifespan)


@router.post("/api/staff/events", status_code=201)
def create_event(user: dict = Depends(require_staff), body: dict = Depends(json_object)) -> dict:
    """A new event: one night on one stage of a festival, optionally with its set list."""
    return events.create_event(body, user["id"])


@router.get("/api/staff/events")
def list_events(festival: str | None = None, user: dict = Depends(require_staff)) -> dict:
    """The festival's events in time order, each with its reference (all events without ?festival=)."""
    return {"events": events.list_events(festival)}


@router.patch("/api/staff/events/{event_id}")
def update_event(event_id: str, user: dict = Depends(require_staff), body: dict = Depends(json_object)) -> dict:
    """Change an event's fields; only those sent change (the set list too, when sent)."""
    return events.update_event(event_id, body)


@router.get("/api/staff/events/{event_id}/reference")
def get_reference(event_id: str, user: dict = Depends(require_staff)) -> dict:
    return events.get_reference(event_id)


@router.post("/api/staff/events/{event_id}/reference", status_code=202)
async def upload_reference(event_id: str, request: Request, name: str = "", recording_started_at: str | None = None,
                           user: dict = Depends(require_staff)) -> dict:
    """Store the event's new reference recording and queue its processing. The event, the type and a declared size
    are checked before the body is read; the sound right after it is stored. A refused or broken upload leaves
    nothing behind, and the event keeps its reference."""
    ref_id, path = await asyncio.to_thread(events.start_upload, event_id, name, recording_started_at, user["id"])
    try:
        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > MAX_REFERENCE_BYTES:
            raise _too_large()
        await _save(request, path)
        reference = await asyncio.to_thread(events.finish_upload, ref_id)
    except BaseException:
        await asyncio.to_thread(events.drop_upload, ref_id)
        raise
    return {"reference": reference}


def _too_large() -> ApiError:
    return ApiError(413, "too_large", f"the reference is larger than {MAX_REFERENCE_BYTES // 1024 ** 3} GB")


async def _save(request: Request, path: Path) -> None:
    """Stream the body to disk, never holding it in memory: 413 too_large past the limit, 400 empty_upload if empty.
    (The same loop as glow/api.py's save_upload, which cannot be imported here: api.py imports this module.)"""
    size = 0
    with path.open("wb") as out:
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_REFERENCE_BYTES:
                raise _too_large()
            out.write(chunk)
    if size == 0:
        raise ApiError(400, "empty_upload", "the upload is empty")
