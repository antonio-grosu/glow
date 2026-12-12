"""Crew videos (BE-11, US-09): the endpoints. The rules are in glow/group_clips.py.

    POST   /api/groups/{id}/clips?name=<file>&recorded_at=<optional>   video bytes -> 201 GroupClip
             the upload errors of /api/runs (400 bad_type, empty_upload, unreadable_video, needs_audio_and_video;
             413 too_large; 400 unknown_festival, bad_recorded_at; 409 no_reference; 403 terms_not_accepted);
             409 duplicate_clip (+ clip_id); 409 group_clip_limit (20); 429 too_many_in_progress (5 of the fan's
             crew videos already waiting or syncing)
    GET    /api/groups/{id}/timeline              -> 200 {"clips": [GroupClip], "overlaps": [{"start_s", "end_s",
                                                     "clip_ids"}], "can_combine", "why_not", "why_not_code",
                                                     "edits": [crew ClipSummary of the crew's edits, newest first]}
             why_not_code: need_two_videos, none_placed, one_placed, different_events, overlap_too_short (null when
             can_combine); why_not says the same in English
    GET    /api/groups/{id}/clips/{clip_id}/video        -> the video (HTTP Range, so players can seek)
    GET    /api/groups/{id}/clips/{clip_id}/poster.jpg   -> its frame at 1 s; 404 if there is none
    DELETE /api/groups/{id}/clips/{clip_id}       -> 204; 403 not_yours (a friend's video)
    POST   /api/groups/{id}/runs                  -> 201 {"id"}: a crew edit (BE-13, glow/crew_runs.py), queued and
             followed like a solo clip (/api/runs/{id}/events, /files/{name}, /api/clips/{id}/download).
             403 terms_not_accepted; 409 crew_run_in_progress (+ id, the edit to follow); 409 cannot_combine
             (+ why_not, why_not_code). POST /api/runs/{id}/retry: any current member, the same 409 crew_run_in_progress.

    GroupClip = {"id", "user": {"user_id", "display_name"}, "original_name", "duration_s", "status",
                 "sync": {"status", "confidence", "artist", "song", "section"} | null, "master_start_s",
                 "master_end_s", "poster_url", "video_url", "added_at", "mine"}
    sync is set once SYNC is done (placed / not_placed); a not_placed video's artist, song and section are null.
    crew ClipSummary = ClipSummary (glow/clips_api.py) + {"started_by_me", "error_code"}: error_code is
                 "cannot_combine" when CREW refused the videos (add videos rather than try again), else null

Every endpoint needs a session (401 not_signed_in); a crew the caller is not in answers 404 not_found, like one that
does not exist. The event comes from the crew's festival and `recorded_at` (else the file's creation_time), with
BE-03's rules (glow/festivals.py). Everything that can refuse before the body is read (membership, type, festival,
time, no_reference, the 20 and 5 limits) is checked first; a refused upload leaves no file and no row. SYNC then runs
on the crew videos' own worker (`worker` below: one video after the other, beside the solo edits' worker), so a
crew video never waits behind a solo edit. A crew edit's events, files and download are every current member's: a
member who left gets 404 (glow/crew_runs.py readable()).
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
from glow.worker import Worker

router = APIRouter()
logger = logging.getLogger("uvicorn.error").getChild("glow.group_clips")


def new_worker() -> Worker:
    """The crew videos' SYNC worker: one video at a time, first come first served (no priority lane)."""
    return Worker(run=lambda clip_id: group_clips.sync_clip(clip_id), with_priority=lambda jobs: set())


worker = new_worker()


def folder(group_id: str, clip_id: str) -> Path:
    """Where a crew video and its files live: runs/web/groups/<group_id>/<clip_id>/."""
    from glow import api

    return api.RUNS_DIR / "groups" / group_id / clip_id


def queue(clip_id: str) -> None:
    """Hand the video's SYNC to the crew videos' worker. Never raises: the video is saved already, so a failure is
    logged and the video stays `waiting` until the next start queues it again."""
    try:
        worker.submit(clip_id)
    except Exception:
        logger.exception("video %s was not queued for SYNC; it stays waiting until the next start", clip_id)


async def requeue_at_startup() -> None:
    """Called by glow.api's lifespan after the solo clips: videos a stopped server left waiting or syncing are queued
    again, and video folders without a row (an upload cut off by the stop) are removed."""
    from glow import api

    removed = await asyncio.to_thread(group_clips.sweep, api.RUNS_DIR / "groups")
    if removed:
        logger.info("crew video folders without a video removed: %s", ", ".join(p.name for p in removed))
    unfinished = await asyncio.to_thread(group_clips.requeue_unfinished)
    if unfinished:
        logger.info("crew videos queued again after a restart: %s", ", ".join(unfinished))
    for clip_id in unfinished:
        queue(clip_id)


def _store(clip_id: str, group_id: str, user_id: str, video: Path, festival_id: str, fan_time, resolution) -> dict:
    """Check and save an uploaded video, then queue its SYNC. In one worker thread, so a request cancelled meanwhile
    cannot split it: the row is either saved with its files and queued, or not saved and the folder removed."""
    from glow import api, festivals, media

    try:
        api.check_video(video)                                          # 400 unreadable_video, needs_audio_and_video
        facts = group_clips.file_facts(video)
        if fan_time is None:     # the file's own recording time may name the event; it never refuses (festivals.py)
            resolution = festivals.resolve(festival_id, None, media.creation_time(video))
        group_clips.write_poster(video, facts["duration_s"])
        clip = group_clips.add(clip_id, group_id, user_id, video, facts, resolution.public())
    except BaseException:        # 409 duplicate_clip, group_clip_limit; 429 too_many_in_progress; 404 left meanwhile
        group_clips.discard_upload(clip_id, video.parent)
        raise
    queue(clip_id)
    return clip


def _make_folder(clip_dir: Path) -> None:
    for attempt in range(3):     # a crew folder emptied by a removal at this very moment is made again
        try:
            clip_dir.mkdir(parents=True)
            return
        except FileNotFoundError:
            if attempt == 2:
                raise


@router.post("/api/groups/{group_id}/clips", status_code=201, dependencies=[Depends(terms_api.require_terms)])
async def add_clip(group_id: str, request: Request, name: str, recorded_at: str | None = None,
                   user: dict = Depends(auth_api.current_user)) -> dict:
    """Store a member's video in the crew and queue its SYNC."""
    from glow import api, festivals

    group = await asyncio.to_thread(groups.member_group, group_id, user["id"])        # 404 not_found
    clip_name = Path(name).name
    if Path(clip_name).suffix.lower() not in api.VIDEO_SUFFIXES or clip_name.startswith("."):
        raise ApiError(400, "bad_type", f"GLOW takes {', '.join(sorted(api.VIDEO_SUFFIXES))} videos, not '{name}'")
    festival_id = festivals.get(group["festival"]).id                                   # 400 unknown_festival
    fan_time = festivals.parse_recorded_at(recorded_at)                                 # 400 bad_recorded_at
    resolution = await asyncio.to_thread(festivals.resolve, festival_id, fan_time)      # 409 no_reference
    await asyncio.to_thread(group_clips.check_room, group_id, user["id"])   # 409 group_clip_limit, 429
    clip_id = group_clips.new_clip_id()
    clip_dir = folder(group_id, clip_id)
    video = clip_dir / clip_name
    _make_folder(clip_dir)
    try:
        await api.save_upload(request, video)                          # 413 too_large, 400 empty_upload
    except BaseException:        # nothing can have saved a row yet
        shutil.rmtree(clip_dir, ignore_errors=True)
        group_clips.prune(clip_dir.parent)
        raise
    clip = await asyncio.to_thread(_store, clip_id, group_id, user["id"], video, festival_id, fan_time, resolution)
    return group_clips.public(clip, user["id"])


@router.get("/api/groups/{group_id}/timeline")
def crew_timeline(group_id: str, user: dict = Depends(auth_api.current_user)) -> dict:
    """The crew's videos on the concert's timeline, where they overlap, whether a crew edit is possible, and the
    crew's edits as crew ClipSummaries."""
    body = group_clips.timeline(group_id, user["id"])
    return {**body, "edits": [clips_api.summary(clip, user["id"]) for clip in crew_runs.edits(group_id)]}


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


@router.post("/api/groups/{group_id}/runs", status_code=201, dependencies=[Depends(terms_api.require_terms)])
def start_crew_run(group_id: str, user: dict = Depends(auth_api.current_user)) -> dict:
    """Start a crew edit of the crew's placed videos and queue it on the editing worker, with the solo clips
    (glow.api.queue; its process() runs CREW for it); the app then follows /api/runs/{id}/events."""
    from glow import api

    run_id = crew_runs.start(group_id, user["id"], api.RUNS_DIR)
    api.queue(run_id)
    return {"id": run_id}
