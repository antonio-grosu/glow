"""FastAPI backend for the GLOW web app: upload a fan clip, follow the agents live, fetch the results.

    POST /api/runs?name=<file name>   body: the video's bytes          -> 201 {"id": ...}
    GET  /api/runs/<id>/events        Server-Sent Events, one per step, then "finished" or "failed"; a "heartbeat"
                                      event every 2 s while nothing happens, so a client notices a dead connection
    GET  /api/runs/<id>/files/<name>  final.mp4, sync.json, sent.json, hook.json, edit.edl.json, glow.json

Runs are processed one at a time, in the order they arrive, and are kept in memory: a restarted server forgets them
(their files stay in runs/web/). At startup the database is brought up to date (glow/db.py) and the terms are loaded.
A signed-in fan who has not accepted the current terms cannot upload: 403 terms_not_accepted (glow/terms_api.py).
Errors answer {"detail": ..., "code": ...} (glow/errors.py).
Run: docker compose up   ->   http://127.0.0.1:8000/health
"""
import asyncio
import json
import logging
import shutil
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from fastapi import Depends, FastAPI, Request
from fastapi.responses import FileResponse, StreamingResponse

from glow import auth_api, db, doctor, errors, orchestrator, password_reset_api, terms, terms_api
from glow.errors import ApiError
from glow.media import FFmpegError, probe

RUNS_DIR = orchestrator.ROOT / "runs" / "web"
VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v"}
MAX_UPLOAD_BYTES = 1024 ** 3
RESULT_FILES = {"final.mp4", "sync.json", "sent.json", "hook.json", "edit.edl.json", "glow.json"}
END_STATES = {"finished", "failed"}
EVENT_POLL_S = 0.2
HEARTBEAT_S = 2.0

logger = logging.getLogger("glow.api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """At startup: apply the database migrations that are missing, then load the terms (a broken file stops GLOW)."""
    applied = await asyncio.to_thread(db.migrate)
    logger.info("database %s: %s", db.path(), f"applied {', '.join(applied)}" if applied else "up to date")
    logger.info("terms: current version %s", terms.current().version)   # reads and checks every version
    yield


app = FastAPI(title="GLOW", lifespan=lifespan)
errors.install(app)
app.include_router(auth_api.router)   # accounts: /api/auth/*, /api/me (glow/auth_api.py)
app.include_router(terms_api.router)  # terms: /api/terms, /api/terms/accept (glow/terms_api.py)
app.include_router(password_reset_api.router)  # /api/auth/password-reset[/confirm] (glow/password_reset_api.py)
worker = ThreadPoolExecutor(max_workers=1)


@dataclass
class Run:
    id: str
    dir: Path
    clip: Path
    events: list[dict] = field(default_factory=list)
    context: dict = field(default_factory=dict)  # festival, event, recorded_at (+ source), candidates; in glow.json
    event_step: dict | None = None               # the first live step: which event (festival · stage · night)


runs: dict[str, Run] = {}


@app.get("/health")
def health() -> dict:
    """Same checks as `python -m glow.doctor`, as JSON."""
    return doctor.as_dict(doctor.run_checks())


@app.post("/api/runs", status_code=201, dependencies=[Depends(terms_api.require_terms)])
async def create_run(request: Request, name: str) -> dict:
    """Store the uploaded clip and queue it for the agents."""
    from glow import festivals, media

    clip_name = Path(name).name
    if Path(clip_name).suffix.lower() not in VIDEO_SUFFIXES or clip_name.startswith("."):
        raise ApiError(400, "bad_type", f"GLOW takes {', '.join(sorted(VIDEO_SUFFIXES))} videos, not '{name}'")
    # ?festival= and ?recorded_at= are read here rather than as parameters, so the route's signature stays as it is.
    # Both are checked, and the event found, before the body is stored: a refused upload writes nothing.
    festival_id = request.query_params.get("festival")
    if not festival_id:
        logger.warning("upload without a festival: using beachplease until the web app sends one (FE-02)")
        festival_id = "beachplease"
    festival = festivals.get(festival_id)                                               # 400 unknown_festival
    fan_time = festivals.parse_recorded_at(request.query_params.get("recorded_at"))    # 400 bad_recorded_at
    resolution = festivals.resolve(festival.id, fan_time)                               # 409 no_reference
    run_id = f"{Path(clip_name).stem}_{datetime.now():%Y%m%d-%H%M%S}_{uuid4().hex[:6]}"
    run_dir = RUNS_DIR / run_id
    clip = run_dir / "upload" / clip_name
    clip.parent.mkdir(parents=True)
    try:
        await save_upload(request, clip)
        await asyncio.to_thread(check_video, clip)
        if fan_time is None:     # the file's own recording time may name the event; it never refuses (festivals.py)
            file_time = await asyncio.to_thread(media.creation_time, clip)
            resolution = festivals.resolve(festival.id, file_time=file_time)
    except Exception:
        shutil.rmtree(run_dir)
        raise
    run = Run(id=run_id, dir=run_dir, clip=clip, context=resolution.public(), event_step=resolution.step())
    runs[run_id] = run
    worker.submit(process, run)
    return {"id": run_id, **run.context}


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


def process(run: Run) -> None:
    """Runs in the worker thread: the whole chain, every step reported as an event."""
    if run.event_step:
        run.events.append(run.event_step)    # first: the event the clip is from (glow/festivals.py)
        if run.context.get("candidates", 1) > 1:
            logger.info("run %s: %s", run.id, run.event_step["line"])
    try:
        report = orchestrator.run(run.clip, run_dir=run.dir, log=logger.info, on_step=run.events.append,
                                  context=run.context or None)
    except Exception as e:
        logger.exception("run %s failed", run.id)
        run.events.append({"state": "failed", "error": f"{type(e).__name__}: {e}"})
        return
    failed_checks = [c["name"] for c in report.get("checks", []) if not c["ok"]]
    run.events.append({"state": "finished", "ok": report["ok"], "problems": report["problems"],
                       "failed_checks": failed_checks, "seconds": report["seconds"]})


def find_run(run_id: str) -> Run:
    if run_id not in runs:
        raise ApiError(404, "not_found", f"no run '{run_id}' (runs are forgotten when the server restarts)")
    return runs[run_id]


@app.get("/api/runs/{run_id}/events")
def run_events(run_id: str) -> StreamingResponse:
    """Every event of the run so far, then the new ones as they happen; the stream ends after the last one."""
    run = find_run(run_id)

    async def stream():
        sent = 0
        quiet_s = 0.0
        while True:
            for event in run.events[sent:]:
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
def run_file(run_id: str, file_name: str) -> FileResponse:
    run = find_run(run_id)
    path = run.dir / file_name
    if file_name not in RESULT_FILES or not path.exists():
        raise ApiError(404, "not_found", f"run '{run_id}' has no file '{file_name}' (yet)")
    return FileResponse(path)
