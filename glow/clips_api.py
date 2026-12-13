"""My clips (BE-05, US-03): the list of "Clipurile mele", one clip's detail, the download, the original and the poster.

    GET /api/clips?limit=20&before=<cursor>  -> 200 {"clips": [ClipSummary], "next": cursor | null}, newest first
    GET /api/clips/{id}                      -> 200 ClipSummary + {"lines", "problems", "failed_checks", "seconds"}
    GET /api/clips/{id}/download             -> the edit as GLOW_<festival>_<date>_<time>.mp4; 409 not_finished
    GET /api/clips/{id}/original             -> the uploaded video, for the "before" player
    GET /api/clips/{id}/poster.jpg           -> the HOOK moment's frame (else the one at 1 s); 404 until finished

Every endpoint needs sign-in (401 not_signed_in); another user's clip answers 404 not_found, like one that does not
exist. Videos are FileResponses, which answer HTTP Range requests, so players can seek.
"""
from __future__ import annotations

import json
import unicodedata
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse

from glow import auth_api, clips, festivals, posts_api
from glow.errors import ApiError
from glow import crew_runs  # BE-13: who may read a crew edit

POSTER = "poster.jpg"
EDIT = "final.mp4"
FESTIVAL_TIME = ZoneInfo("Europe/Bucharest")

router = APIRouter()


def _find_clip(clip_id: str, user: dict) -> dict:
    """The clip if the user may read it: its owner, or the staff member it is assigned to (BE-15); else 404."""
    clip = crew_runs.readable(clip_id, user)    # BE-13: a crew edit is also every current crew member's
    if clip is None:
        raise ApiError(404, "not_found", f"no clip '{clip_id}'")
    return clip


def _summary_for(clip: dict, user: dict) -> dict:
    """The owner's ClipSummary; for the staff member the clip is assigned to, the StaffClip (BE-15), which carries
    nothing that names the fan: no file name, no TikTok author name, title or @handle."""
    if clip["user_id"] == user["id"] or clip.get("assigned_to") != user["id"]:   # BE-13: and every crew member
        return summary(clip, user["id"])
    from glow import staff_api   # here, not at the top: staff_api builds on this module's summary()
    return staff_api.staff_clip(clip)


def _has_edit(clip: dict) -> bool:
    return clip["status"] == "finished" and (Path(clip["run_dir"]) / EDIT).exists()


def summary(clip: dict, viewer_id: str | None = None) -> dict:
    """The ClipSummary of the API (BE-05). A crew edit's also says whether the viewer started it and its error_code
    (BE-13: 'cannot_combine' when CREW refused the videos), and has no before_url once none of its videos is left."""
    clip_id = clip["id"]
    has_edit = _has_edit(clip)
    answer = {
        "id": clip_id, "kind": clip["kind"], "original_name": clip["original_name"], "festival": clip["festival"],
        "event": clip["context"]["event"], "recorded_at": clip["recorded_at"],
        "status": clip["status"], "ok": clip["ok"], "error": clip["error"], "created_at": clip["created_at"],
        "finished_at": clip["finished_at"], "duration_s": clip["duration_s"],
        "sync": clip.get("sync"), "caption": clip["hook_caption"],
        "poster_url": f"/api/clips/{clip_id}/poster.jpg" if (Path(clip["run_dir"]) / POSTER).exists() else None,
        "before_url": f"/api/clips/{clip_id}/original",
        "after_url": f"/api/runs/{clip_id}/files/{EDIT}" if has_edit else None,
        "download_url": f"/api/clips/{clip_id}/download" if has_edit else None,
        "posts": posts_api.clip_posts_of(clip_id),
    }
    if clip["kind"] == "crew":
        answer |= {"started_by_me": clip["user_id"] == viewer_id, "error_code": clip.get("error_code"),
                   "before_url": answer["before_url"] if crew_runs.original(clip) else None}
    elif clip["kind"] == "choir":           # BE-24: no before_url once its phone is gone or its fan withdrew
        answer["before_url"] = answer["before_url"] if crew_runs.original(clip) else None
    return answer


def download_name(clip: dict) -> str:
    """GLOW_BeachPlease_2026-07-10_0041.mp4: the festival, and when the clip was filmed (else uploaded), in the
    festival's local time."""
    name = unicodedata.normalize("NFKD", festivals.get(clip["festival"]).name)
    festival = "".join(ch for ch in name if ch.isascii() and ch.isalnum())
    when = datetime.fromisoformat(clip["recorded_at"] or clip["created_at"]).astimezone(FESTIVAL_TIME)
    return f"GLOW_{festival}_{when:%Y-%m-%d_%H%M}.mp4"


@router.get("/api/clips")
def list_clips(limit: int = Query(20, ge=1, le=50), before: str | None = None,
               user: dict = Depends(auth_api.current_user)) -> dict:
    """The signed-in user's clips, newest first."""
    found, next_cursor = clips.page(user["id"], limit, before)
    return {"clips": [summary(clip) for clip in found], "next": next_cursor}


@router.get("/api/clips/{clip_id}")
def clip_detail(clip_id: str, user: dict = Depends(auth_api.current_user)) -> dict:
    """One clip: its summary (a StaffClip for staff), the agents' report lines and timings (glow.json), and what
    failed."""
    clip = _find_clip(clip_id, user)
    report_path = Path(clip["run_dir"]) / "glow.json"
    report = json.loads(report_path.read_text()) if report_path.exists() else {}
    return {**_summary_for(clip, user), "lines": report.get("lines", []), "problems": clip.get("problems") or [],
            "failed_checks": clip.get("failed_checks") or [], "seconds": report.get("seconds", {})}


@router.get("/api/clips/{clip_id}/download")
def download_clip(clip_id: str, user: dict = Depends(auth_api.current_user)) -> FileResponse:
    """The edit as an attachment with a readable name."""
    clip = _find_clip(clip_id, user)
    if clip["status"] != "finished":
        raise ApiError(409, "not_finished", f"clip '{clip_id}' is not finished yet")
    if not _has_edit(clip):
        raise ApiError(404, "not_found", f"clip '{clip_id}' has no edit: it broke GLOW's rules")
    return FileResponse(Path(clip["run_dir"]) / EDIT, media_type="video/mp4", filename=download_name(clip))


@router.get("/api/clips/{clip_id}/original")
def original_clip(clip_id: str, user: dict = Depends(auth_api.current_user)) -> FileResponse:
    """The video as the fan uploaded it."""
    clip = _find_clip(clip_id, user)
    path = crew_runs.original(clip)     # BE-13: a crew edit's soundtrack, else a video still there
    if path is None:
        raise ApiError(404, "not_found", f"clip '{clip_id}' has none of its videos any more")
    return FileResponse(path)


@router.get("/api/clips/{clip_id}/poster.jpg")
def clip_poster(clip_id: str, user: dict = Depends(auth_api.current_user)) -> FileResponse:
    clip = _find_clip(clip_id, user)
    path = Path(clip["run_dir"]) / POSTER
    if not path.exists():
        raise ApiError(404, "not_found", f"clip '{clip_id}' has no poster yet")
    return FileResponse(path, media_type="image/jpeg")
