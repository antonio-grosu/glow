"""Crew videos (BE-11, US-09): the endpoints. The rules are in glow/group_clips.py.

    POST   /api/groups/{id}/clips?name=<file>&recorded_at=<optional>   video bytes -> 201 GroupClip
             the upload errors of /api/runs (400 bad_type, empty_upload, unreadable_video, needs_audio_and_video;
             413 too_large; 400 unknown_festival, bad_recorded_at; 409 no_reference; 403 terms_not_accepted);
             409 duplicate_clip (+ clip_id); 409 group_clip_limit (20)
    GET    /api/groups/{id}/timeline              -> 200 {"clips": [GroupClip], "overlaps": [{"start_s", "end_s",
                                                     "clip_ids"}], "can_combine", "why_not",
                                                     "edits": [ClipSummary of the crew's edits, newest first]}
    GET    /api/groups/{id}/clips/{clip_id}/video        -> the video (HTTP Range, so players can seek)
    GET    /api/groups/{id}/clips/{clip_id}/poster.jpg   -> its frame at 1 s; 404 if there is none
    DELETE /api/groups/{id}/clips/{clip_id}       -> 204; 403 not_yours (a friend's video)
    POST   /api/groups/{id}/runs                  -> 201 {"id"}: a crew edit (BE-13, glow/crew_runs.py) on the shared
             worker; follow it like a solo run (/api/runs/{id}/events, /files/{name}, /api/clips/{id}/download).
             409 cannot_combine (+ why_not); 409 crew_run_in_progress (+ id, the edit to follow)

    GroupClip = {"id", "user": {"user_id", "display_name"}, "original_name", "duration_s", "status",
                 "sync": {"status", "confidence", "artist", "song", "section"} | null, "master_start_s",
                 "master_end_s", "poster_url", "video_url", "added_at", "mine"}

Every endpoint needs a session (401 not_signed_in); a crew the caller is not in answers 404 not_found, like one that
does not exist. The event comes from the crew's festival and `recorded_at` (else the file's creation_time), with
BE-03's rules (glow/festivals.py). Everything that can refuse before the body is read (membership, type, festival,
time, no_reference, the 20 limit) is checked first; a refused upload leaves no file and no row. SYNC then runs on the
shared worker (glow.api.worker), one video after the other, between the solo edits. A crew edit's events, files
and download are every current member's: a member who left gets 404 (glow/crew_runs.py readable()).
"""
from __future__ import annotations

import asyncio
import logging
import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import FileResponse

from glow import auth_api, clips_api, crew_runs, group_clips, groups, terms_api
from glow.errors import ApiError

router = APIRouter()
logger = logging.getLogger("uvicorn.error").getChild("glow.group_clips")


def folder(group_id: str, clip_id: str) -> Path:
    """Where a crew video and its files live: runs/web/groups/<group_id>/<clip_id>/."""
    from glow import api

    return api.RUNS_DIR / "groups" / group_id / clip_id


def queue(clip_id: str) -> None:
    """Hand the video's SYNC to the shared worker, behind whatever it is doing."""
    from glow import api

    api.worker.submit(group_clips.sync_clip, clip_id).add_done_callback(api.log_crash)


def queue_run(run_id: str) -> None:
    """Hand a crew edit (BE-13) to the shared worker: CREW, never the solo chain (also for a retry, glow/api.py)."""
    from glow import api

    api.worker.submit(crew_runs.process, run_id).add_done_callback(api.log_crash)


async def requeue_at_startup() -> None:
    """Called by glow.api's lifespan after the solo clips: videos a stopped server left waiting or syncing, then the
    crew edits it left queued or processing, are queued again."""
    unfinished = await asyncio.to_thread(group_clips.requeue_unfinished)
    if unfinished:
        logger.info("crew videos queued again after a restart: %s", ", ".join(unfinished))
    for clip_id in unfinished:
        queue(clip_id)
    edits = await asyncio.to_thread(crew_runs.requeue_unfinished)
    if edits:
        logger.info("crew edits queued again after a restart: %s", ", ".join(edits))
    for run_id in edits:
        queue_run(run_id)


@router.post("/api/groups/{group_id}/clips", status_code=201, dependencies=[Depends(terms_api.require_terms)])
async def add_clip(group_id: str, request: Request, name: str, recorded_at: str | None = None,
                   user: dict = Depends(auth_api.current_user)) -> dict:
    """Store a member's video in the crew and queue its SYNC."""
    from glow import api, festivals, media

    group = await asyncio.to_thread(groups.member_group, group_id, user["id"])        # 404 not_found
    clip_name = Path(name).name
    if Path(clip_name).suffix.lower() not in api.VIDEO_SUFFIXES or clip_name.startswith("."):
        raise ApiError(400, "bad_type", f"GLOW takes {', '.join(sorted(api.VIDEO_SUFFIXES))} videos, not '{name}'")
    festival_id = festivals.get(group["festival"]).id                                   # 400 unknown_festival
    fan_time = festivals.parse_recorded_at(recorded_at)                                 # 400 bad_recorded_at
    resolution = await asyncio.to_thread(festivals.resolve, festival_id, fan_time)      # 409 no_reference
    await asyncio.to_thread(group_clips.check_room, group_id)                           # 409 group_clip_limit
    clip_id = group_clips.new_clip_id()
    clip_dir = folder(group_id, clip_id)
    video = clip_dir / clip_name
    clip_dir.mkdir(parents=True)
    try:
        await api.save_upload(request, video)                          # 413 too_large, 400 empty_upload
        await asyncio.to_thread(api.check_video, video)                # 400 unreadable_video, needs_audio_and_video
        facts = await asyncio.to_thread(group_clips.file_facts, video)
        if fan_time is None:     # the file's own recording time may name the event; it never refuses (festivals.py)
            file_time = await asyncio.to_thread(media.creation_time, video)
            resolution = await asyncio.to_thread(festivals.resolve, festival_id, None, file_time)
        await asyncio.to_thread(group_clips.write_poster, video, facts["duration_s"])
        clip = await asyncio.to_thread(group_clips.add, clip_id, group_id, user["id"], video, facts,
                                       resolution.public())            # 409 duplicate_clip, group_clip_limit
    except BaseException:
        shutil.rmtree(clip_dir, ignore_errors=True)
        raise
    queue(clip_id)
    return group_clips.public(clip, user["id"])


@router.get("/api/groups/{group_id}/timeline")
def crew_timeline(group_id: str, user: dict = Depends(auth_api.current_user)) -> dict:
    """The crew's videos on the concert's timeline, where they overlap, whether a crew edit is possible, and the
    crew's edits as /api/clips lists clips."""
    body = group_clips.timeline(group_id, user["id"])
    return {**body, "edits": [clips_api.summary(clip) for clip in crew_runs.edits(group_id)]}


@router.get("/api/groups/{group_id}/clips/{clip_id}/video")
def clip_video(group_id: str, clip_id: str, user: dict = Depends(auth_api.current_user)) -> FileResponse:
    """The video as the member dropped it, for every member's preview."""
    path = Path(group_clips.member_clip(group_id, clip_id, user["id"])["path"])
    if not path.exists():
        raise ApiError(404, "not_found", f"video '{clip_id}' has no file")
    return FileResponse(path)


@router.get("/api/groups/{group_id}/clips/{clip_id}/poster.jpg")
def clip_poster(group_id: str, clip_id: str, user: dict = Depends(auth_api.current_user)) -> FileResponse:
    path = Path(group_clips.member_clip(group_id, clip_id, user["id"])["path"]).parent / group_clips.POSTER
    if not path.exists():
        raise ApiError(404, "not_found", f"video '{clip_id}' has no poster")
    return FileResponse(path, media_type="image/jpeg")


@router.delete("/api/groups/{group_id}/clips/{clip_id}", status_code=204)
def delete_clip(group_id: str, clip_id: str, user: dict = Depends(auth_api.current_user)) -> Response:
    """Remove one of the caller's own videos from the crew, with its files."""
    group_clips.delete(group_id, clip_id, user["id"])
    return Response(status_code=204)


@router.post("/api/groups/{group_id}/runs", status_code=201)
def start_crew_run(group_id: str, user: dict = Depends(auth_api.current_user)) -> dict:
    """Start a crew edit of the crew's placed videos and queue it; the app then follows /api/runs/{id}/events."""
    from glow import api

    run_id = crew_runs.start(group_id, user["id"], api.RUNS_DIR)
    queue_run(run_id)
    return {"id": run_id}
