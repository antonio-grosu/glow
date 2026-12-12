"""Events and their reference recordings (CLAUDE.md section 12; plan: US-14, BE-17). The API is glow/events_api.py.

An event is one night on one stage of a festival. Staff create it and upload one long reference recording (video or
audio). GLOW processes the recording once (the ingest), and fans can upload clips of the event only once it is ready
(glow/festivals.py). A video reference is also the event's stage camera (role `close`).

    event         events row + its set list (event_sets): artist, song, start and end inside the recording
    reference     event_references row. Fans upload into the event's newest *ready* reference that was not replaced
                  (`in_use`); staff see its newest upload (`newest`), whatever its state. A new upload replaces the
                  old reference only once it is ready itself, in one transaction: while it uploads or is processed,
                  and if it fails, fans keep the old one. The old file stays on disk (clips already edited keep
                  using it) and the analysis cache never mixes them: its keys hold the file's sha256 (glow/refcache.py)
    recording_started_at   when the recording starts; not given: NULL, read as the event's starts_at, so it moves
                  with a PATCH of the event
    status        uploading -> processing -> ready | failed (error: needs_audio, unreadable, audio_starts_late,
                  processing_failed). A refused or broken upload leaves no row. A row replaced before its ingest ran
                  stays `processing`, never processed: nobody would use it.
    ingest        on a thread of its own, one at a time, so it never waits behind fan edits: probe (sound?), the
                  late-sound check (a normalised copy when the sound starts over 0.15 s after the picture), the whole
                  sound decoded at 48 kHz (is it silent?), sha256, SYNC's fingerprint through the reference cache,
                  then ready.
                  GLOW_REF_WARM=audio48k,music also fills those cache kinds for the whole recording (off by default:
                  about 920 MB per hour of reference).
    metadata_for  the event's metadata for the agents, in the shape of footage/metadata.json.

Development seed: unless GLOW_ENV=production, an empty database gets the SIMULATED test event of footage/metadata.json
(night 4 of Beach, Please! 2026), with stage_cam.mp4 as its reference once that file is on disk.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from glow import db, festivals, media, refcache
from glow.errors import ApiError
from glow.festivals import iso

ROOT = Path(__file__).resolve().parent.parent
REFS_DIR = ROOT / "runs" / "references"        # <event id>/<reference id>/<file name>
METADATA_DIR = ROOT / "runs" / "events"        # <event id>/metadata-<reference id>.json
SEED_METADATA = ROOT / "footage" / "metadata.json"
VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v"}
AUDIO_SUFFIXES = {".wav", ".m4a", ".mp3"}
MAX_AUDIO_DELAY_S = 0.15     # SYNC cannot place clips in a reference whose sound starts later than this
SILENT_DB = -60.0            # a recording whose loudest moment is below this has no sound
MAX_TEXT = 120               # characters in a stage, night, artist or song
MAX_NAME_BYTES = 200         # a reference's file name (UTF-8); file systems stop at 255
LATEST = timedelta(days=5 * 366)   # event and recording times: from 2020 (festivals.EARLIEST) to 5 years from now
PLACE = "Costinești"         # every festival in FESTIVALS takes place there (CLAUDE.md section 1)
SECTION_KEYS = ("drop_s", "chorus_s", "break_s", "drop2_s", "outro_s")
STATE = {"ready": "ready", "processing": "processing", "uploading": "processing"}   # -> GET /api/festivals

# SIMULATED: when the test event took place. footage/metadata.json says what was played and where its reference is,
# not when. This puts it on night 4 of Beach, Please! 2026, and its 26 s reference where the web app's example clips
# fall inside it (web/src/e/screens/Upload.tsx: fan_01 at "00:41", fan_02 at "00:42", fan_03..06 at "00:44", local
# time): fan_01 starts 1.0 s into the reference (its master offset), so the reference starts at 00:40:59 local time,
# and the others are within festivals.COVERS_SLACK of its span.
SEED_EVENT = {"id": "beachplease-2026-n4-main", "festival": "beachplease", "night": "Noaptea 4",
              "starts_at": "2026-07-09T17:00:00Z", "ends_at": "2026-07-10T01:00:00Z",
              "reference_started_at": "2026-07-09T21:40:59Z"}

logger = logging.getLogger("uvicorn.error").getChild("glow.events")
_ingest_lock = threading.Lock()        # one ingest at a time
_seed_lock = threading.Lock()


class IngestError(Exception):
    """The ingest refuses the recording; the message is the reference's error code."""


def development() -> bool:
    """True unless GLOW_ENV=production: the development seed is imported."""
    return os.environ.get("GLOW_ENV", "").strip().lower() != "production"


def _now() -> str:
    return iso(datetime.now().astimezone())


def _new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(4)}"


def _abs(path: str | Path) -> Path:
    """A stored path (relative to the repo, or absolute) as a file on disk."""
    return ROOT / path


# ------------------------------------------------------------------ checking what staff send
def _bad(detail: str) -> ApiError:
    return ApiError(400, "bad_event", detail)


def _text(value: object, field: str, required: bool = True) -> str | None:
    text = " ".join(value.split()) if isinstance(value, str) else ""
    if not text:
        if required:
            raise _bad(f"{field} is required")
        return None
    if len(text) > MAX_TEXT:
        raise _bad(f"{field} can have at most {MAX_TEXT} characters")
    return text


def parse_time(value: object, field: str, code: str = "bad_event") -> datetime:
    """An ISO 8601 time with its time zone (e.g. 2026-07-09T20:00:00+03:00), in UTC, from 2020 to 5 years from now;
    400 `code` otherwise."""
    try:
        t = datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        t = None
    if t is None or t.tzinfo is None:
        raise ApiError(400, code, f"{field} must be an ISO 8601 time with its time zone, like 2026-07-09T20:00:00+03:00")
    latest = datetime.now(timezone.utc) + LATEST
    try:
        t = t.astimezone(timezone.utc)
    except OverflowError:                        # 9999-12-31T23:00:00-05:00 is past the last date Python has
        t = None
    if t is None or not festivals.EARLIEST <= t <= latest:
        raise ApiError(400, code, f"{field} must be between 2020 and {latest.year}")
    return t


def _seconds(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise _bad(f"{field} must be a number of seconds, 0 or more")
    return float(value)


def _sets(value: object) -> list[dict]:
    """The set list: artist (required), song (or null), start and end in seconds inside the recording."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise _bad("sets must be a list")
    out = []
    for i, s in enumerate(value):
        if not isinstance(s, dict):
            raise _bad(f"sets[{i}] must be an object")
        start, end = _seconds(s.get("ref_start_s"), f"sets[{i}].ref_start_s"), _seconds(s.get("ref_end_s"), f"sets[{i}].ref_end_s")
        if end <= start:
            raise _bad(f"sets[{i}] must end after it starts")
        out.append({"artist": _text(s.get("artist"), f"sets[{i}].artist"),
                    "song": _text(s.get("song"), f"sets[{i}].song", required=False), "ref_start_s": start, "ref_end_s": end})
    return out


def clean_event(body: dict, old: dict | None = None) -> dict:
    """The event's fields from a request (PATCH: over the old ones; sets kept unless sent).
    400 unknown_festival (the ids of glow/festivals.py FESTIVALS) or 400 bad_event."""
    given = {**(old or {}), **body}
    festival = festivals.get(given["festival"] if isinstance(given.get("festival"), str) else "")
    starts, ends = parse_time(given.get("starts_at"), "starts_at"), parse_time(given.get("ends_at"), "ends_at")
    event = {"festival": festival.id, "stage": _text(given.get("stage"), "stage"), "night": _text(given.get("night"), "night"),
             "starts_at": iso(starts), "ends_at": iso(ends)}
    if ends <= starts:
        raise _bad("ends_at must be after starts_at")
    if "sets" in body or old is None:
        event["sets"] = _sets(body.get("sets"))
    return event


def _same_stage(a: str, b: str) -> bool:
    return " ".join(a.split()).casefold() == " ".join(b.split()).casefold()


def _check_overlap(conn: sqlite3.Connection, event: dict, event_id: str = "") -> None:
    """409 event_overlap: another event of the festival on the same stage (any case) overlaps [starts_at, ends_at)."""
    others = conn.execute("SELECT stage, night, starts_at, ends_at FROM events WHERE festival = ? AND id != ? AND "
                          "starts_at < ? AND ends_at > ?",
                          (event["festival"], event_id, event["ends_at"], event["starts_at"])).fetchall()
    for o in others:
        if _same_stage(o["stage"], event["stage"]):
            raise ApiError(409, "event_overlap", f"{o['stage']} already has an event then: {o['night']}, "
                           f"{o['starts_at']} to {o['ends_at']}")


# ------------------------------------------------------------------ events
def _event_row(conn: sqlite3.Connection, event_id: str) -> dict:
    row = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
    if row is None:
        raise ApiError(404, "not_found", f"no event '{event_id}'")
    return row


def newest(conn: sqlite3.Connection, event_id: str) -> dict | None:
    """What staff see as the event's reference: its newest upload that was not replaced, in any state (None: no upload
    yet)."""
    return conn.execute("SELECT * FROM event_references WHERE event_id = ? AND replaced_by IS NULL "
                        "ORDER BY created_at DESC, rowid DESC LIMIT 1", (event_id,)).fetchone()


def in_use(conn: sqlite3.Connection, event_id: str) -> dict | None:
    """The reference fans' clips are placed in: the event's newest ready one that was not replaced. A replacement that
    is still uploading or processing, or that failed, does not count."""
    return conn.execute("SELECT * FROM event_references WHERE event_id = ? AND status = 'ready' AND replaced_by IS NULL "
                        "ORDER BY created_at DESC, rowid DESC LIMIT 1", (event_id,)).fetchone()


def _replace_older(conn: sqlite3.Connection, event_id: str) -> None:
    """Inside the transaction that makes a reference ready: the event's newest ready reference replaces every older row
    that was not replaced (ready, failed, or still waiting for its ingest). Uploads still arriving are left alone."""
    win = conn.execute("SELECT id, created_at, rowid FROM event_references WHERE event_id = ? AND status = 'ready' AND "
                       "replaced_by IS NULL ORDER BY created_at DESC, rowid DESC LIMIT 1", (event_id,)).fetchone()
    if win:
        conn.execute("UPDATE event_references SET replaced_by = ? WHERE event_id = ? AND replaced_by IS NULL AND "
                     "status != 'uploading' AND (created_at < ? OR (created_at = ? AND rowid < ?))",
                     (win["id"], event_id, win["created_at"], win["created_at"], win["rowid"]))


def started_at(ref: dict, event: dict) -> str:
    """When the recording starts: as given at upload, else the event's start (as it is now, after any PATCH)."""
    return ref["recording_started_at"] or event["starts_at"]


def reference_json(ref: dict, event: dict) -> dict:
    """The API's Reference. covers = the wall-clock span the recording holds, null until its duration is known."""
    start, covers = started_at(ref, event), None
    if ref["duration_s"] is not None:
        covers = {"from": start, "to": iso(datetime.fromisoformat(start) + timedelta(seconds=ref["duration_s"]))}
    return {"id": ref["id"], "kind": ref["kind"], "duration_s": ref["duration_s"], "recording_started_at": start,
            "status": ref["status"], "error": ref["error"], "processing_s": ref["processing_s"], "covers": covers}


def event_json(conn: sqlite3.Connection, row: dict) -> dict:
    """The API's Event, with its set list and its newest reference upload (or null). "simulated": true marks the
    development seed."""
    sets = conn.execute("SELECT artist, song, ref_start_s, ref_end_s FROM event_sets WHERE event_id = ? "
                        "ORDER BY position", (row["id"],)).fetchall()
    ref = newest(conn, row["id"])
    return {"id": row["id"], "festival": row["festival"], "stage": row["stage"], "night": row["night"],
            "starts_at": row["starts_at"], "ends_at": row["ends_at"], "sets": sets,
            "reference": reference_json(ref, row) if ref else None,
            "simulated": bool(json.loads(row["extra"]).get("simulated"))}


def _write_sets(conn: sqlite3.Connection, event_id: str, sets: list[dict], extras: list[dict] | None = None) -> None:
    conn.execute("DELETE FROM event_sets WHERE event_id = ?", (event_id,))
    conn.executemany("INSERT INTO event_sets (event_id, position, artist, song, ref_start_s, ref_end_s, extra) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?)",
                     [(event_id, i, s["artist"], s["song"], s["ref_start_s"], s["ref_end_s"],
                       json.dumps(extras[i] if extras else {}, ensure_ascii=False)) for i, s in enumerate(sets)])


def create_event(body: dict, user_id: str | None, *, event_id: str | None = None, extra: dict | None = None,
                 set_extras: list[dict] | None = None) -> dict:
    """A new event (POST /api/staff/events): 400 unknown_festival, 400 bad_event, 409 event_overlap.
    event_id, extra and set_extras are for the development seed only."""
    event = clean_event(body)
    with db.transaction() as conn:
        _check_overlap(conn, event)
        event_id = event_id or _new_id("ev")
        conn.execute("INSERT INTO events (id, festival, stage, night, starts_at, ends_at, created_by, created_at, extra) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (event_id, event["festival"], event["stage"], event["night"], event["starts_at"],
                      event["ends_at"], user_id, _now(), json.dumps(extra or {}, ensure_ascii=False)))
        _write_sets(conn, event_id, event["sets"], set_extras)
        return event_json(conn, _event_row(conn, event_id))


def update_event(event_id: str, body: dict) -> dict:
    """Change an event (PATCH /api/staff/events/{id}): only the fields sent. 404, 400 as create, 409 event_overlap
    (the event itself never counts)."""
    with db.transaction() as conn:
        event = clean_event(body, _event_row(conn, event_id))
        _check_overlap(conn, event, event_id)
        conn.execute("UPDATE events SET festival = ?, stage = ?, night = ?, starts_at = ?, ends_at = ? WHERE id = ?",
                     (event["festival"], event["stage"], event["night"], event["starts_at"], event["ends_at"], event_id))
        if "sets" in event:
            _write_sets(conn, event_id, event["sets"])
        return event_json(conn, _event_row(conn, event_id))


def list_events(festival_id: str | None = None) -> list[dict]:
    """The festival's events (every event without one), in time order. 400 unknown_festival."""
    conn = db.connect()
    if festival_id is None:
        rows = conn.execute("SELECT * FROM events ORDER BY starts_at, stage").fetchall()
    else:
        rows = conn.execute("SELECT * FROM events WHERE festival = ? ORDER BY starts_at, stage",
                            (festivals.get(festival_id).id,)).fetchall()
    return [event_json(conn, row) for row in rows]


def get_event(event_id: str) -> dict:
    conn = db.connect()
    return event_json(conn, _event_row(conn, event_id))


def get_reference(event_id: str) -> dict:
    """The event's reference (GET /api/staff/events/{id}/reference); 404 when the event or its reference is missing."""
    conn = db.connect()
    event = _event_row(conn, event_id)
    ref = newest(conn, event_id)
    if ref is None:
        raise ApiError(404, "not_found", f"event '{event_id}' has no reference recording yet")
    return reference_json(ref, event)


# ------------------------------------------------------------------ the catalogue fans upload into (glow/festivals.py)
def catalogue(festival_id: str) -> list[festivals.Event]:
    """The festival's events for festivals.pick(): each with the state of the reference fans would use (ready while a
    replacement is on its way; else the newest upload's state) and the span it covers."""
    conn = db.connect()
    try:
        rows = conn.execute("SELECT * FROM events WHERE festival = ? ORDER BY starts_at DESC", (festival_id,)).fetchall()
    except sqlite3.OperationalError as e:     # only a missing events table (a test started without migrations):
        if "no such table" not in str(e):     # a locked or broken database is an error, not "no events"
            raise
        return []
    festival = festivals.get(festival_id)
    out = []
    for row in rows:
        extra, ready = json.loads(row["extra"]), in_use(conn, row["id"])
        upload = ready or newest(conn, row["id"])
        covers = reference_json(ready, row)["covers"] if ready else None
        starts = datetime.fromisoformat(row["starts_at"])
        out.append(festivals.Event(
            id=row["id"], festival=festival_id, name=extra.get("event") or f"{festival.name} {starts.year}",
            stage=row["stage"], night=row["night"], starts_at=starts, ends_at=datetime.fromisoformat(row["ends_at"]),
            reference=STATE.get(upload["status"], "none") if upload else "none",
            covers=(datetime.fromisoformat(covers["from"]), datetime.fromisoformat(covers["to"])) if covers else None,
            simulated=bool(extra.get("simulated")), reference_id=ready["id"] if ready else None))
    return out


def _no_sections(start: float, end: float) -> dict:
    """Section times that cover nothing, for a set whose sections are not known: SYNC (glow/agents/sync.py, `locate`)
    needs every section's time, and with these it names the artist and song and no section."""
    return {"drop_s": start, "chorus_s": [start, start], "break_s": [start, start], "drop2_s": end, "outro_s": end}


def metadata_for(event: festivals.Event | str, out: Path | None = None) -> Path:
    """Write the event's metadata for SYNC, SENT, POW and HOOK, in the shape of footage/metadata.json, to `out`
    (default runs/events/<event>/metadata-<reference>.json) and return the file. Its reference is the one the event
    was resolved with (event.reference_id), else the current ready one; a video reference is the stage camera (role
    close, master_offset_s 0: the master timeline is the recording's time)."""
    event_id = event if isinstance(event, str) else event.id
    conn = db.connect()
    row = _event_row(conn, event_id)
    ref_id = None if isinstance(event, str) else event.reference_id
    ref = (conn.execute("SELECT * FROM event_references WHERE id = ?", (ref_id,)).fetchone() if ref_id else
           in_use(conn, event_id))
    extra = json.loads(row["extra"])
    festival = festivals.get(row["festival"])
    meta = {k: v for k, v in extra.items() if k not in ("cameras", "simulated", "_reference")}
    meta.update(event=extra.get("event") or f"{festival.name} {row['starts_at'][:4]}", festival=festival.name,
                festival_id=festival.id, place=extra.get("place", PLACE))
    meta["sets"] = []
    for s in conn.execute("SELECT * FROM event_sets WHERE event_id = ? ORDER BY position", (event_id,)).fetchall():
        one = {"artist": s["artist"], "song": s["song"], "stage": row["stage"], "master_start_s": s["ref_start_s"],
               "master_end_s": s["ref_end_s"], **json.loads(s["extra"])}
        if not all(k in one for k in SECTION_KEYS):
            one.update(_no_sections(s["ref_start_s"], s["ref_end_s"]))
        meta["sets"].append(one)
    cameras = []
    if ref is not None:
        meta["reference_audio"] = ref["path"]
        video = media.probe(str(_abs(ref["path"])))["video"] if ref["kind"] == "video" else None
        if video:
            cameras.append({"name": Path(ref["path"]).stem, "file": ref["path"], "kind": "official", "role": "close",
                            "master_offset_s": 0.0, "width": video["width"], "height": video["height"]})
    meta["cameras"] = cameras + extra.get("cameras", [])
    out = out or METADATA_DIR / event_id / f"metadata-{ref['id'] if ref else 'none'}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(f".{out.name}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n")
    os.replace(tmp, out)
    return out


# ------------------------------------------------------------------ uploading a reference
def kind_of(name: str) -> str:
    """'video' or 'audio' from the file's extension; 400 bad_type for anything else, and for a name the disk cannot
    take (a NUL byte, more than MAX_NAME_BYTES)."""
    if "\x00" in name or len(Path(name).name.encode()) > MAX_NAME_BYTES:
        raise ApiError(400, "bad_type", f"the file's name must have at most {MAX_NAME_BYTES} bytes and no NUL byte")
    suffix = Path(name).suffix.lower()
    if suffix in VIDEO_SUFFIXES and not Path(name).name.startswith("."):
        return "video"
    if suffix in AUDIO_SUFFIXES and not Path(name).name.startswith("."):
        return "audio"
    raise ApiError(400, "bad_type", f"GLOW takes {', '.join(sorted(VIDEO_SUFFIXES | AUDIO_SUFFIXES))} references, "
                   f"not '{name}'")


def start_upload(event_id: str, name: str, recording_started_at: str | None, user_id: str) -> tuple[str, Path]:
    """A row for an upload that is starting (status uploading) and where to write its bytes. 404 for an unknown event,
    400 bad_type, 400 bad_recording_started_at. recording_started_at not given: NULL, the event's start."""
    conn = db.connect()
    _event_row(conn, event_id)
    file_name, kind = Path(name).name, kind_of(name)
    started = (iso(parse_time(recording_started_at, "recording_started_at", "bad_recording_started_at"))
               if recording_started_at else None)
    ref_id = _new_id("ref")
    path = REFS_DIR / event_id / ref_id / file_name
    path.parent.mkdir(parents=True)
    conn.execute("INSERT INTO event_references (id, event_id, path, kind, recording_started_at, status, uploaded_by, "
                 "created_at) VALUES (?, ?, ?, ?, ?, 'uploading', ?, ?)",
                 (ref_id, event_id, media.show_path(path), kind, started, user_id, _now()))
    return ref_id, path


def drop_upload(ref_id: str) -> None:
    """Forget an upload that was refused or broke off: its row and its folder."""
    conn = db.connect()
    ref = conn.execute("SELECT path FROM event_references WHERE id = ? AND status = 'uploading'", (ref_id,)).fetchone()
    if ref:
        shutil.rmtree(_abs(ref["path"]).parent, ignore_errors=True)
        conn.execute("DELETE FROM event_references WHERE id = ?", (ref_id,))


def has_moving_picture(path: Path) -> bool:
    """The file has a video stream that is not cover art (disposition attached_pic: one still image, as in an audio
    file with its album cover). media.probe() counts cover art as video."""
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries",
                          "stream=index:stream_disposition=attached_pic", "-of", "json", str(path)],
                         capture_output=True, text=True)
    streams = json.loads(out.stdout or "{}").get("streams", []) if out.returncode == 0 else []
    return any(s.get("disposition", {}).get("attached_pic") != 1 for s in streams)


def finish_upload(ref_id: str) -> dict:
    """The upload is on disk: 400 bad_type if GLOW cannot read it as video or audio, 400 needs_audio if it has no
    sound. Otherwise its ingest is queued (status processing); it replaces the event's reference once it is ready."""
    conn = db.connect()
    ref = conn.execute("SELECT * FROM event_references WHERE id = ?", (ref_id,)).fetchone()
    path = _abs(ref["path"])
    try:
        info = media.probe(str(path))
    except media.FFmpegError:
        raise ApiError(400, "bad_type", "GLOW cannot read this file as video or audio") from None
    if info["audio"] is None:
        raise ApiError(400, "needs_audio", "the reference has no sound: SYNC finds every fan clip in it by its sound")
    video = info["video"] is not None and path.suffix.lower() in VIDEO_SUFFIXES and has_moving_picture(path)
    conn.execute("UPDATE event_references SET status = 'processing', kind = ? WHERE id = ?",
                 ("video" if video else "audio", ref_id))
    ref = conn.execute("SELECT * FROM event_references WHERE id = ?", (ref_id,)).fetchone()
    queue_ingest(ref_id)
    return reference_json(ref, _event_row(conn, ref["event_id"]))


# ------------------------------------------------------------------ the ingest
def queue_ingest(ref_id: str) -> threading.Thread:
    """Process the reference on a thread of its own: one ingest at a time, never behind fan edits. The thread ends
    with its ingest, so none is left running between uploads."""
    def job():
        with _ingest_lock:
            try:
                ingest(ref_id)
            finally:
                db.close()                # this thread's connections
    thread = threading.Thread(target=job, name=f"glow-ingest-{ref_id}", daemon=True)
    thread.start()
    return thread


def _normalised(path: Path) -> Path:
    """A copy whose sound starts at time 0 of the file, like its picture: silence in front of the sound (re-encoded
    as PCM), the picture copied as it is. IngestError audio_starts_late if that does not help."""
    out = path.with_name(f"{path.stem}.normalised.mov")
    media.run(["ffmpeg", "-y", "-v", "error", "-i", str(path), "-map", "0:v:0?", "-map", "0:a:0", "-c:v", "copy",
               "-af", "aresample=async=1:first_pts=0", "-c:a", "pcm_s16le", str(out)])
    if media.audio_delay(out) > MAX_AUDIO_DELAY_S:
        raise IngestError("audio_starts_late")
    return out


def peak_db(path: Path) -> float:
    """Decode the whole sound at 48 kHz, as SYNC and SENT hear it, and return its loudest sample in dBFS."""
    log = media.run(["ffmpeg", "-v", "info", "-nostats", "-i", str(path), "-vn", "-ac", "1", "-ar", "48000",
                     "-af", "volumedetect", "-f", "null", "-"])
    found = re.search(r"max_volume: (-?[\d.]+|-inf) dB", log)
    return float(found[1]) if found else -math.inf


def warm_kinds() -> list[str]:
    """The cache kinds GLOW_REF_WARM asks the ingest to fill for the whole recording (default: none)."""
    return [k.strip() for k in os.environ.get("GLOW_REF_WARM", "").split(",") if k.strip()]


def ingest(ref_id: str) -> dict:
    """Process one reference once; returns its row. Sets status ready (and, in the same transaction, the event's older
    references replaced_by it), or failed with the error's code: then fans keep the reference they had."""
    t0 = time.perf_counter()
    conn = db.connect()
    ref = conn.execute("SELECT * FROM event_references WHERE id = ?", (ref_id,)).fetchone()
    if ref is None or ref["status"] != "processing" or ref["replaced_by"] is not None:
        return ref                                # already done (queued twice), forgotten, or replaced while queued
    done = {"status": "failed", "error": "processing_failed"}
    try:
        path = _abs(ref["path"])
        try:
            info = media.probe(str(path))
        except media.FFmpegError:
            raise IngestError("unreadable") from None
        if info["audio"] is None:
            raise IngestError("needs_audio")
        delay = media.audio_delay(path)
        if delay > MAX_AUDIO_DELAY_S:
            logger.info("reference %s: its sound starts %.3f s after the picture; using a normalised copy", ref_id, delay)
            path = _normalised(path)
            info = media.probe(str(path))
        if peak_db(path) < SILENT_DB:
            raise IngestError("needs_audio")
        sha = refcache.file_hash(path)
        from glow.agents import sync as SYNC     # registers the "fingerprint" cache kind
        SYNC.reference_fingerprint(path)
        import glow.music  # noqa: F401  registers the "music" cache kind
        for kind in warm_kinds():
            if kind in refcache.KINDS:
                refcache.get(path, kind, 0.0, info["duration"])
            else:
                logger.warning("GLOW_REF_WARM: no cache kind %r (known: %s)", kind, ", ".join(refcache.KINDS))
        done = {"status": "ready", "error": None, "sha256": sha, "duration_s": round(info["duration"], 3),
                "path": ref["path"] if path == _abs(ref["path"]) else media.show_path(path)}   # the normalised copy
    except IngestError as e:
        done["error"] = str(e)
    except Exception:  # noqa: BLE001  any other failure: the reference is failed, the staff member can upload again
        logger.exception("reference %s: processing failed", ref_id)
    done["processing_s"] = round(time.perf_counter() - t0, 2)
    with db.transaction() as conn:
        conn.execute(f"UPDATE event_references SET {', '.join(f'{k} = :{k}' for k in done)} WHERE id = :id",
                     {**done, "id": ref_id})
        if done["status"] == "ready":
            _replace_older(conn, ref["event_id"])
    logger.info("reference %s of event %s: %s in %.1f s", ref_id, ref["event_id"], done.get("error") or "ready",
                done["processing_s"])
    return conn.execute("SELECT * FROM event_references WHERE id = ?", (ref_id,)).fetchone()


# ------------------------------------------------------------------ startup and the development seed
def startup() -> None:
    """At API startup: forget uploads the previous process was receiving, queue again the ingests it did not finish,
    import the development seed. Skipped when 012_events.sql is not applied (a test may start the API without it)."""
    conn = db.connect()
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'events'").fetchone():
        return
    for ref in conn.execute("SELECT id FROM event_references WHERE status = 'uploading'").fetchall():
        drop_upload(ref["id"])
    for ref in conn.execute("SELECT id FROM event_references WHERE status = 'processing' AND replaced_by IS NULL "
                            "ORDER BY created_at, rowid").fetchall():
        queue_ingest(ref["id"])
    seed_development()


def seed_development(metadata: Path | None = None) -> str | None:
    """In development (GLOW_ENV is not production), on an empty events table: import the SIMULATED test event of
    footage/metadata.json, and give it its reference (processed here, before the API answers) as soon as that file is
    on disk. Missing or incomplete metadata imports nothing and logs why. Returns the seed event's id, if any."""
    if not development():
        return None
    with _seed_lock:
        conn = db.connect()
        if not conn.execute("SELECT 1 FROM events WHERE id = ?", (SEED_EVENT["id"],)).fetchone():
            if conn.execute("SELECT 1 FROM events LIMIT 1").fetchone():
                return None                                     # not an empty database: staff events only
            meta = _seed_metadata(metadata or SEED_METADATA)
            if meta is None or not _import_seed(meta):
                return None
        row = conn.execute("SELECT extra FROM events WHERE id = ?", (SEED_EVENT["id"],)).fetchone()
        reference = json.loads(row["extra"]).get("_reference")
        has_ref = conn.execute("SELECT 1 FROM event_references WHERE event_id = ?", (SEED_EVENT["id"],)).fetchone()
        if isinstance(reference, str) and not has_ref and _abs(reference).is_file():
            kind = "audio" if Path(reference).suffix.lower() in AUDIO_SUFFIXES else "video"
            ref_id = _new_id("ref")
            conn.execute("INSERT INTO event_references (id, event_id, path, kind, recording_started_at, status, "
                         "created_at) VALUES (?, ?, ?, ?, ?, 'processing', ?)",
                         (ref_id, SEED_EVENT["id"], reference, kind, SEED_EVENT["reference_started_at"], _now()))
            logger.info("development seed: %s is the SIMULATED test event's reference", reference)
            with _ingest_lock:                                  # one ingest at a time, the queued ones included
                ingest(ref_id)
        return SEED_EVENT["id"]


def _seed_metadata(path: Path) -> dict | None:
    try:
        meta = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        logger.warning("development seed skipped: cannot read %s (%s)", media.show_path(path), e)
        return None
    if not isinstance(meta, dict) or not isinstance(meta.get("sets", []), list):
        logger.warning("development seed skipped: %s is not shaped like footage/metadata.json", media.show_path(path))
        return None
    return meta


def _import_seed(meta: dict) -> bool:
    """The test event from footage/metadata.json: its sets (with their sections) and, in `extra`, what the contract
    has no field for (name, place, other cameras), "simulated": true and where its reference file is. False (and a
    warning) when the metadata cannot make an event."""
    reference = meta.get("reference_audio")
    sets = [s for s in meta.get("sets", []) if isinstance(s, dict)]
    known = {"artist", "song", "master_start_s", "master_end_s"}
    extra = {k: v for k, v in meta.items() if k not in ("sets", "cameras", "reference_audio", "festival", "festival_id")}
    extra.update(simulated=True, _reference=reference,
                 cameras=[c for c in meta.get("cameras", []) if isinstance(c, dict) and c.get("file") != reference])
    body = {**SEED_EVENT, "festival": meta.get("festival_id", SEED_EVENT["festival"]),
            "stage": next((s["stage"] for s in sets if s.get("stage")), "Main Stage"),
            "sets": [{"artist": s.get("artist"), "song": s.get("song"), "ref_start_s": s.get("master_start_s"),
                      "ref_end_s": s.get("master_end_s")} for s in sets]}
    try:
        create_event(body, None, event_id=SEED_EVENT["id"], extra=extra,
                     set_extras=[{k: v for k, v in s.items() if k not in known} for s in sets])
    except ApiError as e:
        logger.warning("development seed skipped: footage/metadata.json: %s", e.detail)
        return False
    logger.info("development seed: imported the SIMULATED test event %s", SEED_EVENT["id"])
    return True
