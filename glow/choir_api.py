"""Staff endpoints for CHOIR runs (BE-24, US-22; the rules and the job: glow/choir_runs.py).

    GET  /api/staff/events/{id}/choir/coverage?section=chorus[&song=Talk]   (or ?from_s=14.0&to_s=19.6)
         -> 200 {"part", "phones": 6, "usable": 5, "why_not": null, "why_not_code": null}
    POST /api/staff/events/{id}/choir   {"part": {"section": "chorus"} | {"from_s": 14.0, "to_s": 19.6}}
         -> 201 {"id": "<clip id>"}; then follow GET /api/runs/{id}/events
    GET  /api/staff/events/{id}/choir
         -> 200 {"runs": [ClipSummary + {"part", "credits": [{"fan_label", "tiktok", "seconds_on_screen"}],
                                         "left_out": ["..."], "error_code"}]}, the newest first

    part = {"section", "song", "artist", "from_s", "to_s"}: where the part is on the event's master timeline.

Staff only: no session 401 not_signed_in, a fan 403 forbidden. Errors: 404 not_found (no such event); 400
invalid_request (a section the event's set list does not know, a range that is not one, a body that is not JSON); 409
not_enough_phones with why_not and why_not_code (no_phones, one_phone, too_few_usable) when fewer than 2 phones can be
used; 409 choir_run_in_progress with the id of the event's CHOIR run that is queued or processing. A CHOIR run's
GET /api/runs/{id}/events, /files/{name}, POST /retry and GET /api/clips/{id}[/download|/original|/poster.jpg] work
for every staff member and answer 404 to fans (glow/api.py, glow/clips_api.py).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from glow import choir_runs
from glow.auth_api import json_object, require_staff

router = APIRouter()


@router.get("/api/staff/events/{event_id}/choir/coverage")
def choir_coverage(event_id: str, section: str | None = None, song: str | None = None, from_s: float | None = None,
                   to_s: float | None = None, user: dict = Depends(require_staff)) -> dict:
    """How many of the event's phones filmed the part, and how many CHOIR can use, before anyone starts it."""
    return choir_runs.coverage(event_id, choir_runs.part_from_query(section, song, from_s, to_s))


@router.post("/api/staff/events/{event_id}/choir", status_code=201)
def start_choir(event_id: str, user: dict = Depends(require_staff), body: dict = Depends(json_object)) -> dict:
    """Start a CHOIR run of the event's usable phones at the part and queue it on the editing worker, with the fans'
    clips (glow.api.queue; its process() runs CHOIR for it); the app then follows /api/runs/{id}/events."""
    from glow import api

    run_id = choir_runs.start(event_id, body.get("part"), user["id"], api.RUNS_DIR)
    api.queue(run_id)
    return {"id": run_id}


@router.get("/api/staff/events/{event_id}/choir")
def choir_list(event_id: str, user: dict = Depends(require_staff)) -> dict:
    """The event's CHOIR runs, the newest first, each with its part and, once finished, the fans to credit."""
    return {"runs": choir_runs.runs(event_id, user["id"])}
