"""FastAPI backend for the GLOW web app: upload a fan clip, follow the agents live, fetch the results.

    POST /api/runs?name=<file name>   body: the video's bytes          -> 201 {"id": ...}
    GET  /api/runs/<id>/events        Server-Sent Events, one per step, then "finished" or "failed"; a "heartbeat"
                                      event every 2 s while nothing happens, so a client notices a dead connection
    GET  /api/runs/<id>/files/<name>  final.mp4, sync.json, sent.json, hook.json, edit.edl.json, glow.json
    POST /api/runs/<id>/retry         -> 202 {"id": ...}: a failed clip is edited again from the same upload

Every endpoint needs sign-in (401 not_signed_in). A run is a clip owned by the fan who uploaded it (glow/clips.py):
another user's run answers 404 not_found. A fan has at most 3 clips queued or processing (429 too_many_in_progress).
Runs are processed one at a time, in the order they arrive, except that fans with the priority lane go first (BE-09,
glow/worker.py: at least every second run started is a normal one); their events are stored, and a restarted server
queues again the clips it had not finished. At startup the database is brought up to date (glow/db.py) and the terms are
loaded. A fan who has not accepted the current terms cannot upload: 403 terms_not_accepted (glow/terms_api.py).
Errors answer {"detail": ..., "code": ...} (glow/errors.py).
Run: docker compose up   ->   http://127.0.0.1:8000/health
"""
import asyncio
import contextlib
import json
import logging
import shutil
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from fastapi import Depends, FastAPI, Request
from fastapi.responses import FileResponse, StreamingResponse

from glow import (auth_api, clips, clips_api, db, doctor, errors, groups_api, orchestrator, password_reset_api, perks,
                  perks_api, posts_api, stats, stats_api, terms, terms_api)
from glow.errors import ApiError
from glow.media import FFmpegError, probe, write_frame
from glow.worker import Worker
from glow import events_api, festivals

RUNS_DIR = orchestrator.ROOT / "runs" / "web"
VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v"}
MAX_UPLOAD_BYTES = 1024 ** 3
POSTER_WIDTH = 540
POSTER_FALLBACK_S = 1.0
RESULT_FILES = {"final.mp4", "sync.json", "sent.json", "hook.json", "edit.edl.json", "glow.json"}
END_STATES = {"finished", "failed"}
EVENT_POLL_S = 0.2
HEARTBEAT_S = 2.0

logger = logging.getLogger("glow.api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """At startup: apply the database migrations that are missing, load the terms (a broken file stops GLOW), queue
    again the clips the last server did not finish, and start the stats refresh job (glow/stats.py), stopped at
    shutdown."""
    applied = await asyncio.to_thread(db.migrate)
    logger.info("database %s: %s", db.path(), f"applied {', '.join(applied)}" if applied else "up to date")
    logger.info("terms: current version %s", terms.current().version)   # reads and checks every version
    unfinished = await asyncio.to_thread(requeue_at_startup)
    if unfinished:
        logger.info("queued again after a restart: %s", ", ".join(unfinished))
    for clip_id in unfinished:
        queue(clip_id)
    await group_clips_api.requeue_at_startup()   # BE-11: crew videos left waiting or syncing
    await asyncio.to_thread(crew_runs.sweep, RUNS_DIR)   # BE-13: leavers' raw videos, staging folders left behind
    await asyncio.to_thread(choir_runs.sweep, RUNS_DIR)  # BE-24: staging folders of CHOIR starts a stop cut off
    stats_job = asyncio.create_task(stats.refresh_loop())
    yield
    stats_job.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await stats_job


def requeue_at_startup() -> list[str]:
    """clips.requeue_unfinished(), skipped when 002_clips.sql's table is not there (a test may start the API with
    other migrations)."""
    if not db.connect().execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'clips'").fetchone():
        return []
    return clips.requeue_unfinished()


app = FastAPI(title="GLOW", lifespan=lifespan)
errors.install(app)
app.include_router(auth_api.router)   # accounts: /api/auth/*, /api/me (glow/auth_api.py)
app.include_router(terms_api.router)  # terms: /api/terms, /api/terms/accept (glow/terms_api.py)
from glow import crew_runs, group_clips_api  # noqa: E402
app.include_router(group_clips_api.router)  # crew videos: /api/groups/{id}/clips, /timeline (glow/group_clips_api.py)
app.include_router(password_reset_api.router)  # /api/auth/password-reset[/confirm] (glow/password_reset_api.py)
app.include_router(events_api.router)  # staff: events and reference recordings, /api/staff/events (glow/events_api.py)
app.include_router(clips_api.router)  # my clips: /api/clips[/{id}[/download|/original|/poster.jpg]] (glow/clips_api.py)
app.include_router(groups_api.router)  # crews: /api/groups/* (glow/groups_api.py)
app.include_router(posts_api.router)   # TikTok posts: /api/clips/{id}/posts[/{post_id}] (glow/posts_api.py)
app.include_router(stats_api.router)   # post stats: /api/clips/{id}/posts/{post_id}/stats|refresh, /api/me/stats
app.include_router(perks_api.router)   # perks: /api/me/perks (glow/perks_api.py)
from glow import assign, staff_api  # noqa: E402
app.include_router(staff_api.router)  # staff review queue: /api/staff/clips, /workload (glow/staff_api.py)
from glow import choir_api, choir_runs  # noqa: E402
app.include_router(choir_api.router)  # staff: CHOIR runs, /api/staff/events/{id}/choir[/coverage] (BE-24)
worker = Worker(run=lambda clip_id: run_job(clip_id), with_priority=perks.with_priority)   # two lanes (BE-09)



@app.get("/health")
def health() -> dict:
    """Same checks as `python -m glow.doctor`, as JSON."""
    return doctor.as_dict(doctor.run_checks())


@app.post("/api/runs", status_code=201, dependencies=[Depends(terms_api.require_terms)])
async def create_run(request: Request, name: str, festival: str | None = None, recorded_at: str | None = None,
                     user: dict = Depends(auth_api.current_user)) -> dict:
    """Store the uploaded clip as the user's clip and queue it for the agents. Everything that can refuse it (type,
    festival, time, event, the 3-in-progress limit) is checked before the body is stored: a refused upload writes
    nothing."""
    from glow import festivals, media

    clip_name = Path(name).name
    if Path(clip_name).suffix.lower() not in VIDEO_SUFFIXES or clip_name.startswith("."):
        raise ApiError(400, "bad_type", f"GLOW takes {', '.join(sorted(VIDEO_SUFFIXES))} videos, not '{name}'")
    if not festival:
        logger.warning("upload without a festival: using beachplease until the web app sends one (FE-02)")
        festival = "beachplease"
    festival_id = festivals.get(festival).id                                            # 400 unknown_festival
    fan_time = festivals.parse_recorded_at(recorded_at)                                 # 400 bad_recorded_at
    resolution = await asyncio.to_thread(festivals.resolve, festival_id, fan_time)     # 409 no_reference
    await asyncio.to_thread(clips.check_room, user["id"])                               # 429 too_many_in_progress
    run_id = f"{Path(clip_name).stem}_{datetime.now():%Y%m%d-%H%M%S}_{uuid4().hex[:6]}"
    run_dir = RUNS_DIR / run_id
    clip = run_dir / "upload" / clip_name
    clip.parent.mkdir(parents=True)
    try:
        await save_upload(request, clip)
        await asyncio.to_thread(check_video, clip)
        if fan_time is None:     # the file's own time may name the event; 409 if that one is not ready (festivals.py)
            file_time = await asyncio.to_thread(media.creation_time, clip)
            resolution = await asyncio.to_thread(festivals.resolve, festival_id, file_time=file_time)
        context = resolution.public()
        # the event's metadata as resolved now, its reference included, is kept with the clip for the agents
        if resolution.candidates:   # the DEMO fallback (GLOW_DEMO_NO_REFERENCE) has no event: agents read footage/metadata.json
            await asyncio.to_thread(festivals.metadata_for, resolution.candidates[0], run_dir / festivals.CLIP_METADATA)
        await asyncio.to_thread(clips.create, run_id, user["id"], clip_name, run_dir, context, resolution.step())
    except Exception:
        shutil.rmtree(run_dir)
        raise
    queue(run_id)
    return {"id": run_id, **context}


async def save_upload(request: Request, path: Path) -> None:
    size = 0
    with path.open("wb") as out:
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_UPLOAD_BYTES:
                raise ApiError(413, "too_large", f"the clip is larger than {MAX_UPLOAD_BYTES // 1024 ** 2} MB")
            out.write(chunk)
    if size == 0:
        raise ApiError(400, "empty_upload", "the upload is empty")


def check_video(path: Path) -> None:
    try:
        info = probe(str(path))
    except FFmpegError as e:
        raise ApiError(400, "unreadable_video", "the file is not a video GLOW can read") from e
    if info["video"] is None or info["audio"] is None:
        raise ApiError(400, "needs_audio_and_video",
                       "the clip needs both picture and sound: SYNC finds the moment from the sound")


@app.get("/api/festivals")
def list_festivals() -> dict:
    """Every festival with its events and each event's reference status: fans can upload only where it is ready."""
    from glow import festivals

    return {"festivals": festivals.catalogue()}


def queue(clip_id: str) -> None:
    """Hand the clip to the worker (glow/worker.py). A crash outside the agents (the database, say) is logged there."""
    worker.submit(clip_id)


def run_job(clip_id: str) -> None:
    """The worker's job: edit the clip, then its owner's perks see the finished edit (BE-09: nights; never raises)."""
    process(clip_id)
    perks.after_run(clip_id)


def process(clip_id: str) -> None:
    """Runs in the worker thread, on its own database connection: the whole chain, every step stored as an event."""
    if crew_runs.dispatch(clip_id):   # BE-13: a crew edit runs CREW (glow/crew_runs.py); a clip that is gone is skipped
        return
    if choir_runs.dispatch(clip_id):  # BE-24: a CHOIR run runs CHOIR (glow/choir_runs.py)
        return
    clip = clips.start(clip_id)
    run_dir = Path(clip["run_dir"])
    if clip["context"]["candidates"] > 1:
        logger.info("run %s: %s", clip_id, clip["events"][0]["line"])
    try:
        context = choose_event(clip, run_dir)
        report = orchestrator.run(run_dir / "upload" / clip["original_name"], run_dir=run_dir, log=logger.info,
                                  on_step=lambda event: clips.append_event(clip_id, event), context=context,
                                  metadata_path=festivals.clip_metadata(run_dir))
    except Exception as e:
        logger.exception("run %s failed", clip_id)
        clips.fail(clip_id, f"{type(e).__name__}: {e}")
        return
    write_poster(run_dir, run_dir / "upload" / clip["original_name"])
    clips.finish(clip_id, run_dir, report)
    assign.assign_finished(clip_id)  # BE-15: to the next staff member, if ok and the fan accepted the usage clause


def choose_event(clip: dict, run_dir: Path) -> dict:
    """BE-03 rule 3: a clip with no time and several candidate events goes to the first one SYNC places it in
    (festivals.place_by_sync), recorded in the clip and named in a new event step. Returns the context for the
    orchestrator (glow.json). A clip with one candidate, or with a time, keeps the event it got at upload; so does a
    clip whose choice fails (logged): choosing must never fail the clip."""
    context = clip["context"]
    if context["candidates"] <= 1 or context["recorded_at"] is not None:
        return context

    def placed_context(placed: festivals.Placement) -> dict:
        return {**context, "event": placed.event.public() if placed.event else None}

    def record(placed: festivals.Placement) -> None:
        clips.set_event(clip["id"], placed.event.id if placed.event else None, placed_context(placed), placed.step)
    try:
        placed = festivals.place_by_sync(context["festival"], run_dir / "upload" / clip["original_name"], run_dir,
                                         record)
    except Exception:
        logger.exception("run %s: choosing among the candidate events failed: the event of the upload is kept",
                         clip["id"])
        return context
    return context if placed.step is None else placed_context(placed)


def write_poster(run_dir: Path, upload: Path) -> None:
    """poster.jpg for the list of clips: the upload's frame at HOOK's moment, else at 1 s. A clip without a poster is
    still finished, so a failure is logged, not raised."""
    hook_path = run_dir / "hook.json"
    hook = json.loads(hook_path.read_text()) if hook_path.exists() else {}
    at = hook["moment"]["t"] if hook.get("hook") else POSTER_FALLBACK_S
    try:
        write_frame(upload, at, run_dir / clips_api.POSTER, POSTER_WIDTH)
    except FFmpegError:
        logger.exception("run %s: no poster", run_dir.name)


def find_run(run_id: str, user: dict) -> dict:
    """The clip with this id if the user may read it: its owner, or the staff member it is assigned to (BE-15). 404 for
    a clip that does not exist and for anyone else's alike."""
    clip = crew_runs.readable(run_id, user)    # BE-13: a crew edit is also every current crew member's
    if clip is None:
        raise ApiError(404, "not_found", f"no run '{run_id}'")
    return clip


@app.get("/api/runs/{run_id}/events")
def run_events(run_id: str, user: dict = Depends(auth_api.current_user)) -> StreamingResponse:
    """Every event of the run so far, then the new ones as they happen; the stream ends after the last one. The events
    are read from the database, so a stream opened after a restart replays them all."""
    find_run(run_id, user)

    async def stream():
        sent = 0
        quiet_s = 0.0
        while True:
            for event in (await asyncio.to_thread(clips.events, run_id))[sent:]:
                sent += 1
                quiet_s = 0.0
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                if event["state"] in END_STATES:
                    return
            await asyncio.sleep(EVENT_POLL_S)
            quiet_s += EVENT_POLL_S
            if quiet_s >= HEARTBEAT_S:
                quiet_s = 0.0
                yield "event: heartbeat\ndata: {}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@app.get("/api/runs/{run_id}/files/{file_name}")
def run_file(run_id: str, file_name: str, user: dict = Depends(auth_api.current_user)) -> FileResponse:
    path = Path(find_run(run_id, user)["run_dir"]) / file_name
    if file_name not in RESULT_FILES or not path.exists():
        raise ApiError(404, "not_found", f"run '{run_id}' has no file '{file_name}' (yet)")
    return FileResponse(path)


@app.post("/api/runs/{run_id}/retry", status_code=202)
def retry_run(run_id: str, user: dict = Depends(auth_api.current_user)) -> dict:
    """Edit a failed clip again from the same upload; 409 not_failed for a clip that did not fail. Owner only: the staff
    member a clip is assigned to may read it (find_run), not edit it again."""
    if crew_runs.is_crew(run_id):            # BE-13: any current crew member, one crew edit at a time
        crew_runs.retry(run_id, user)        # 404 not_found, 409 not_failed, 409 crew_run_in_progress (+ id)
    elif choir_runs.is_choir(run_id):        # BE-24: any staff member, one CHOIR run of the event at a time
        choir_runs.retry(run_id, user)       # 404 not_found, 409 not_failed, 409 choir_run_in_progress (+ id)
    elif clips.get_owned(run_id, user["id"]) is None:
        raise ApiError(404, "not_found", f"no run '{run_id}'")
    elif not clips.requeue_failed(run_id):
        raise ApiError(409, "not_failed", f"run '{run_id}' did not fail: only a failed run can be tried again")
    queue(run_id)
    return {"id": run_id}


from glow import echo_api  # noqa: E402
app.include_router(echo_api.router)  # staff: GET /api/staff/insights/edits (glow/echo_api.py, BE-14)
from glow import origin_insights_api  # noqa: E402
app.include_router(origin_insights_api.router)  # staff: GET /api/staff/insights/origin, with vs without GLOW (BE-16)
from glow import perk_codes_api  # noqa: E402
app.include_router(perk_codes_api.router)  # staff: GET /api/staff/perks/{code}, POST .../redeem (BE-19)
from glow import tiktok_api  # noqa: E402
app.include_router(tiktok_api.router)  # /api/tiktok/connect|callback, DELETE /api/tiktok: DEMO stand-in (BE-08)
