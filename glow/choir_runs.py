"""CHOIR runs (BE-24, US-22): a staff member makes one CHOIR clip from the event's fans' phones at one part of the
concert, through the API (routes: glow/choir_api.py). Like everything on glow/db.py, these functions run in worker
threads, never in async code. It works like crew edits (glow/crew_runs.py):

- A CHOIR run is a row of `clips` (glow/clips.py) with kind = 'choir', event_id = the event and user_id = the staff
  member who started it. It goes where a crew edit goes: the editing worker's queue (glow.api.queue: one job at a time,
  with the fans' clips; always the normal lane), whose process() sends it here (dispatch()), the stored events and their
  stream (GET /api/runs/{id}/events), the run folder runs/web/<id>/, clips.finish (ClipSummary). A restart queues it
  again (clips.requeue_unfinished) and it still runs CHOIR. Every staff member reads it (clips.get_readable); a fan
  gets 404, as for any clip that is not theirs.
- It is the festival's clip, never a fan's: not in "my clips" nor in the 3-in-progress limit (both count solo clips
  only), never assigned to staff for review (assign.WAITING), no perks (perks.after_run, perks.with_priority), no ECHO
  edit features (clips.finish(features=False), echo.backfill), no TikTok post (crew_runs.mine).
- The phones (survey()): the event's solo clips that are finished and placed by their own SYNC on the event's current
  reference, whose recording covers the whole part on the master timeline. `phones` counts them; `usable` those that
  also pass every rule: SYNC `ok`, the fan accepted terms with the usage clause (Q21: assign.consent, the SQL of
  terms.has_usage_clause) and a usable picture inside the part (LOOK, as POW stored it in pow.json) for a stretch that
  holds a whole beat at any tempo POW hears (or the whole part, if shorter). The same video uploaded twice by one fan
  counts once (its first upload). CHOIR itself refuses fewer than 2 such phones, so coverage never promises a run that
  CHOIR would refuse for that.
- Starting one (start()) refuses, in this order: 404 not_found (no such event), 400 invalid_request (the part: a
  section the set list does not know, a range that is not one), 409 not_enough_phones (+ why_not and why_not_code) when
  fewer than 2 phones are usable, 409 choir_run_in_progress (+ id) while a CHOIR run of the event is queued or
  processing. The usable phones' videos are hard-linked into a staging folder (a copy can take long, so never under
  the write lock), checked again inside BEGIN IMMEDIATE, where the row is saved and the folder renamed into place: two
  staff members pressing at once get one run and one 409 choir_run_in_progress.
- Its files: NN_<8 hex>.<ext> in the run's upload/ folder, never the fan's file name nor the clip's id (which holds
  that name); context.choir.videos says which clip and fan each file is. The event's metadata is kept with them.
- Left out, and the report says so (context.choir.left_out, the run's first event line): the event's clips still being
  edited, placed on an older reference, or whose video is gone, and the phones that cover the part but break a rule,
  counted per reason (no fan named); and, when the job starts, phones whose clip is gone or no longer finished, or whose
  fan took the usage clause back while the run waited (their links are dropped then).
- The job (process()): orchestrator.run_choir on the phones still there. CHOIR's refusal (ChoirError: e.g. no beat
  heard in the part, or fewer than 2 usable pictures) fails the run with CHOIR's reason and error_code
  'choir_not_possible', so the app offers another part instead of a retry that would fail the same way.
- The event's CHOIR list (runs()): ClipSummary + part + credits, from the finished run's choir.json, one per fan who
  still consents: fan_label ("Fan 1", "Fan 2", … of this run only: never the email, the name nor BE-15's Fan #<hash>,
  so staff cannot tie a credit to the fan's clips in their review queue), tiktok (the @handle of an account proven to
  be the fan's; null until BE-08, as BE-15's fan_tiktok), and seconds on screen.
- A fan who takes the usage clause back after the run: staff no longer get their raw video (original() is None, so
  /api/clips/{id}/original is 404 and before_url null when theirs is the "before"), and the credits drop them. The
  rendered clip stays as it is: whether it must be re-made or withdrawn is the team's open question Q21.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from glow import assign, auth, clips, db, events, festivals
from glow.errors import ApiError

UPLOAD = "upload"
IN_PROGRESS = ("queued", "processing")
START_TRIES = 3              # a chosen clip changed while the run was starting: survey and link again
MIN_PHONES = 2               # as CHOIR (glow/agents/choir.py MIN_PHONES)
EDGE_S = 1e-3                # as CHOIR: SYNC's sub-millisecond offsets
SLOWEST_BEAT_S = 60 / 90     # POW folds every tempo into 90-180 BPM (glow/music.py): no beat is longer
MIN_USABLE_S = 2 * SLOWEST_BEAT_S   # a usable stretch this long always holds a whole beat, whatever the tempo
SAME_VIDEO_S = 0.05          # a fan's two clips at one offset (1 ms), as long (50 ms): one video uploaded twice
CHOIR_NOT_POSSIBLE = "choir_not_possible"
PART_KEYS = ("section", "song", "artist", "from_s", "to_s")

WHY_NOT_PHONE = {            # why a phone that covers the part is not usable; counted, never named
    "sync_unsure": "SYNC is not sure where it sits in the concert",
    "no_usage_clause": "the fan has not accepted the terms' usage clause",
    "picture_unusable": "the picture is unusable during the part (LOOK)",
}

logger = logging.getLogger("uvicorn.error").getChild("glow.choir_runs")


# --- the part -------------------------------------------------------------------------------------------------------

def _number(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ApiError(400, "invalid_request", f"part.{name} must be a number of seconds on the concert")
    return float(value)


def parse_part(raw: object) -> dict:
    """What staff asked for: {"section": "chorus"} (optionally with "song", when several songs have that section) or
    {"from_s", "to_s"} on the master timeline. 400 invalid_request otherwise."""
    if not isinstance(raw, dict):
        raise ApiError(400, "invalid_request", 'part must be {"section": "chorus"} or {"from_s": 14.0, "to_s": 19.6}')
    section = raw.get("section")
    if section is not None:
        if not isinstance(section, str) or not section.strip():
            raise ApiError(400, "invalid_request", "part.section must be the name of a section, e.g. chorus")
        song = raw.get("song")
        if song is not None and (not isinstance(song, str) or not song.strip()):
            raise ApiError(400, "invalid_request", "part.song must be the name of a song of the set list")
        return {"section": section.strip().lower(), **({"song": song.strip()} if song else {})}
    if raw.get("from_s") is None or raw.get("to_s") is None:
        raise ApiError(400, "invalid_request", "part needs a section (e.g. chorus) or from_s and to_s")
    a, b = _number(raw["from_s"], "from_s"), _number(raw["to_s"], "to_s")
    if a < 0 or b <= a:
        raise ApiError(400, "invalid_request", f"part must start at 0 s or later and end after it starts "
                                               f"(from {a:g} s to {b:g} s)")
    return {"from_s": a, "to_s": b}


def part_from_query(section: str | None, song: str | None, from_s: float | None, to_s: float | None) -> dict:
    """The coverage endpoint's query parameters as a part, checked later by parse_part (after the event: 404 first)."""
    if section is not None:
        return {"section": section, "song": song}
    return {"from_s": from_s, "to_s": to_s}


def _sections(meta: dict) -> list[str]:
    """The sections the event's set list knows (with a length), as SYNC names them."""
    from glow.agents import choir as CHOIR

    return sorted({name for s in meta.get("sets", []) for name, a, b in CHOIR._set_sections(s) if b > a})


def _find(asked: dict, meta: dict, spans: list[tuple[float, float]]) -> dict:
    """The part on the master timeline, as CHOIR will find it (CHOIR.find_part: among songs that all have the section,
    the one the most phones record whole); 400 invalid_request when the set list does not know it."""
    from glow.agents import choir as CHOIR

    try:
        found = CHOIR.find_part(asked, meta, spans)
    except ValueError:
        known = _sections(meta)
        where = f" of the song {asked['song']!r}" if asked.get("song") else ""
        raise ApiError(400, "invalid_request", f"the event's set list has no section {asked['section']!r}{where} "
                       + (f"(it knows: {', '.join(known)})" if known else "(it has no section times: give from_s "
                                                                         "and to_s)")) from None
    return {key: (round(found[key], 3) if key in ("from_s", "to_s") else found.get(key)) for key in PART_KEYS}


def label(part: dict) -> str:
    """'the chorus of Talk' or '14.00-19.60 s of the concert'."""
    if part.get("section"):
        return f"the {part['section']}" + (f" of {part['song']}" if part.get("song") else "")
    return f"{part['from_s']:.2f}-{part['to_s']:.2f} s of the concert"


SECTION_RO = {"chorus": "refrenul", "build-up": "build-up-ul", "drop": "drop-ul", "break": "pauza",
              "drop 2": "al doilea drop", "outro": "outro-ul"}   # as the app names them (web/src/shared/choir.ts)


def label_ro(part: dict) -> str:
    """The part in Romanian, for the studio's event line: 'refrenul «Talk»' or '14,00–19,60 s din concert'."""
    if part.get("section"):
        return SECTION_RO.get(part["section"], part["section"]) + (f" «{part['song']}»" if part.get("song") else "")
    return f"{part['from_s']:.2f}–{part['to_s']:.2f} s din concert".replace(".", ",")


def _ro_count(n: int, one: str, many: str) -> str:
    """'1 telefon', '2 telefoane', '20 de telefoane' (Romanian: 'de' from 20 up)."""
    return f"{n} {one}" if n == 1 else f"{n} {'de ' if n % 100 >= 20 or n % 100 == 0 and n else ''}{many}"


# --- the phones -----------------------------------------------------------------------------------------------------

@dataclass
class Survey:
    """An event's phones for one part: who covers it, who is usable, and what is left out."""
    event: festivals.Event
    asked: dict                  # what CHOIR gets: {"section", "song"} or {"from_s", "to_s"}
    part: dict                   # where it is: section, song, artist, from_s, to_s
    phones: list[dict]           # the clips that cover the part, each with its why_not code (None: usable)
    being_edited: int            # the event's solo clips still queued or processing
    older_reference: int         # finished clips SYNC placed on a reference the event no longer uses
    gone: int                    # finished clips placed on it whose video is no longer on the server
    usable: list[dict] = field(init=False)

    def __post_init__(self) -> None:
        self.usable = [p for p in self.phones if p["why_not"] is None]

    def why_not_code(self) -> str | None:
        if len(self.usable) >= MIN_PHONES:
            return None
        return {0: "no_phones", 1: "one_phone"}.get(len(self.phones), "too_few_usable")

    def why_not(self) -> str | None:
        """None when CHOIR can run; else why not, in plain words (English; why_not_code is the stable code)."""
        code, where = self.why_not_code(), label(self.part)
        if code is None:
            return None
        if code == "no_phones":
            return f"No phone filmed {where}"
        if code == "one_phone":
            return f"Only one phone filmed {where}" + (f": {self._reasons()}" if not self.usable else "")
        return (f"{'Only one' if self.usable else 'None'} of the {len(self.phones)} phones that filmed {where} "
                f"can be used: {self._reasons()}")

    def _reasons(self) -> str:
        """'the fan has not accepted the terms' usage clause (2); SYNC is not sure ... (1)'."""
        counts: dict[str, int] = {}
        for p in self.phones:
            if p["why_not"]:
                counts[p["why_not"]] = counts.get(p["why_not"], 0) + 1
        return "; ".join(f"{WHY_NOT_PHONE[code]} ({n})" for code, n in counts.items())

    def left_out(self) -> list[str]:
        """What the run leaves out, in plain words (no fan named)."""
        lines = []
        if self.being_edited:
            lines.append(f"{self.being_edited} clip(s) of this event still being edited")
        if self.older_reference:
            lines.append(f"{self.older_reference} clip(s) placed on an older reference recording of the event")
        if self.gone:
            lines.append(f"{self.gone} clip(s) of this event whose video is no longer on the server")
        if any(p["why_not"] for p in self.phones):
            lines.append(f"{len(self.phones) - len(self.usable)} phone(s) that filmed the part: {self._reasons()}")
        return lines

    def left_out_ro(self) -> list[str]:
        """left_out(), counted only and in Romanian, for the studio's event line (the reasons stay in left_out())."""
        lines = []
        if self.being_edited:
            lines.append(_ro_count(self.being_edited, "clip încă în montaj", "clipuri încă în montaj"))
        if self.older_reference:
            lines.append(_ro_count(self.older_reference, "clip pe o înregistrare mai veche",
                                   "clipuri pe o înregistrare mai veche"))
        if self.gone:
            lines.append(_ro_count(self.gone, "clip fără video pe server", "clipuri fără video pe server"))
        if len(self.phones) > len(self.usable):
            lines.append(_ro_count(len(self.phones) - len(self.usable), "telefon care nu poate fi folosit",
                                   "telefoane care nu pot fi folosite"))
        return lines

    def coverage(self) -> dict:
        """GET /api/staff/events/{id}/choir/coverage."""
        return {"part": self.part, "phones": len(self.phones), "usable": len(self.usable), "why_not": self.why_not(),
                "why_not_code": self.why_not_code()}


def _read(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _longest_usable(look: dict, offset: float, duration: float, a: float, b: float) -> float:
    """The longest stretch of [a, b] (master seconds) the phone records with a usable picture (LOOK's unusable
    intervals are in the clip's own seconds)."""
    lo, hi = max(a, offset), min(b, offset + duration)
    best, x = 0.0, lo
    for u in sorted(look.get("unusable", []), key=lambda u: u["start"]):
        s, e = u["start"] + offset, u["end"] + offset
        if e <= x:
            continue
        best = max(best, min(s, hi) - x)
        x = max(x, e)
        if x >= hi:
            break
    return max(best, hi - x, 0.0)


def _reference_key(reference: str | None) -> str | None:
    """The reference as SYNC names it in sync.json (media.show_path of the file)."""
    from glow.media import show_path

    if not reference:
        return None
    return show_path(Path(reference) if Path(reference).is_absolute() else events.ROOT / reference)


def _placed(row: dict, sync: dict) -> dict:
    """The clip on the master timeline, as its own SYNC placed it on the event's current reference: its upload, SYNC
    status, offset and the run folder's LOOK."""
    run_dir = Path(row["run_dir"])
    return {"clip_id": row["id"], "user_id": row["user_id"], "path": run_dir / UPLOAD / row["original_name"],
            "original_name": row["original_name"], "recorded_at": row["recorded_at"],
            "recorded_at_source": row["recorded_at_source"], "consents": bool(row["consents"]),
            "sync_status": sync.get("status"), "offset": float(sync["master_offset_s"]),
            "look": (_read(run_dir / "pow.json") or {}).get("look")}


def _why_not(p: dict, part: dict) -> str | None:
    """Why a phone that covers the part is not usable (a WHY_NOT_PHONE code), or None."""
    if p["sync_status"] != "ok":
        return "sync_unsure"
    if not p["consents"]:
        return "no_usage_clause"
    need = min(MIN_USABLE_S, part["to_s"] - part["from_s"])      # a shorter part: usable throughout
    if p["look"] is None or _longest_usable(p["look"], p["offset"], p["duration"], part["from_s"],
                                            part["to_s"]) < need - 1e-9:
        return "picture_unusable"
    return None


def _same_video(p: dict, phones: list[dict]) -> bool:
    """One fan's video uploaded twice: their other clip at the same offset (1 ms), as long (50 ms)."""
    return any(o["user_id"] == p["user_id"] and abs(o["offset"] - p["offset"]) <= EDGE_S
               and abs(o["duration"] - p["duration"]) <= SAME_VIDEO_S for o in phones)


def _duration(p: dict) -> float | None:
    from glow.media import FFmpegError, probe

    try:
        return float(probe(str(p["path"]))["duration"])
    except (FFmpegError, KeyError, TypeError, ValueError, OSError):
        return None


def event_of(event_id: str) -> festivals.Event:
    """The event as the agents see it (festivals.Event, its ready reference included); 404 not_found."""
    row = db.connect().execute("SELECT festival FROM events WHERE id = ?", (event_id,)).fetchone()
    found = next((e for e in festivals.events_for(row["festival"]) if e.id == event_id), None) if row else None
    if found is None:
        raise ApiError(404, "not_found", f"no event '{event_id}'")
    return found


def _rows(conn, event_id: str) -> list[dict]:
    """The event's solo clips that are stored or still being edited, oldest first, with their fan's consent."""
    return conn.execute(
        "SELECT c.id, c.user_id, c.run_dir, c.original_name, c.status, c.recorded_at, c.recorded_at_source,"
        f" {assign.consent('c.user_id')} AS consents FROM clips c"
        " WHERE c.event_id = :event AND c.kind = 'solo' AND c.status IN ('queued', 'processing', 'finished')"
        " ORDER BY c.created_at, c.rowid", {"event": event_id, **assign.consent_params()}).fetchall()


def survey(event_id: str, raw_part: object) -> Survey:
    """The event's phones for the part (module docstring). 404 not_found, 400 invalid_request."""
    event = event_of(event_id)
    asked = parse_part(raw_part)
    meta = json.loads(festivals.metadata_for(event).read_text())   # what SYNC, SENT and CHOIR will get
    reference = _reference_key(meta.get("reference_audio"))
    rows = _rows(db.connect(), event_id)
    stored = [r for r in rows if r["status"] == "finished"]
    placed, older = [], 0
    for row in stored:
        sync = _read(Path(row["run_dir"]) / "sync.json") or {}
        if sync.get("master_offset_s") is None:
            continue
        if reference is None or sync.get("reference") != reference:
            older += 1                                   # placed on a reference the event no longer uses
            continue
        placed.append(_placed(row, sync))
    sure = [p for p in placed if p["sync_status"] == "ok" and p["consents"] and p["path"].is_file()]
    for p in sure:
        p["duration"] = _duration(p)
    part = _find(asked, meta, [(p["offset"], p["offset"] + p["duration"]) for p in sure if p["duration"]])
    if asked.get("section"):          # CHOIR gets the song coverage found, so it cuts the same part
        asked = {"section": asked["section"], **({"song": part["song"]} if part.get("song") else {})}
    phones, gone = [], 0
    for p in placed:
        if not p["path"].is_file():                      # its length, and so whether it covers the part, is unknown
            gone += 1
            continue
        if p["offset"] > part["from_s"] + EDGE_S:        # starts after the part: never covers it
            continue
        if "duration" not in p:
            p["duration"] = _duration(p)
        if p["duration"] is None or part["to_s"] - EDGE_S > p["offset"] + p["duration"] or _same_video(p, phones):
            continue
        p.update(why_not=_why_not(p, part), master_start_s=round(p["offset"], 3),
                 master_end_s=round(p["offset"] + p["duration"], 3))
        phones.append(p)
    return Survey(event, asked, part, phones, being_edited=len(rows) - len(stored), older_reference=older, gone=gone)


def coverage(event_id: str, raw_part: object) -> dict:
    """GET /api/staff/events/{id}/choir/coverage: {"part", "phones", "usable", "why_not", "why_not_code"}."""
    return survey(event_id, raw_part).coverage()


# --- starting a run -------------------------------------------------------------------------------------------------

def new_run_id(event_id: str) -> str:
    """choir_<event>_20260710-004100_3fa2c1: the event, when, and a random end (the run folder's name too)."""
    return f"choir_{event_id}_{datetime.now():%Y%m%d-%H%M%S}_{uuid4().hex[:6]}"


def _in_progress(conn, event_id: str) -> dict | None:
    return conn.execute("SELECT id FROM clips WHERE event_id = ? AND kind = 'choir' AND status IN (?, ?)"
                        " ORDER BY created_at DESC, rowid DESC LIMIT 1", (event_id, *IN_PROGRESS)).fetchone()


def _refuse_in_progress(conn, event_id: str) -> None:
    running = _in_progress(conn, event_id)
    if running:
        raise ApiError(409, "choir_run_in_progress", "a CHOIR clip of this event is already being made: follow it",
                       id=running["id"])


def _refuse(s: Survey) -> None:
    """409 not_enough_phones (+ why_not, why_not_code), then 409 choir_run_in_progress (+ id): the contract's order."""
    code = s.why_not_code()
    if code:
        reason = s.why_not()
        raise ApiError(409, "not_enough_phones", reason, why_not=reason, why_not_code=code)
    _refuse_in_progress(db.connect(), s.event.id)


def _file_name(run_id: str, i: int, p: dict) -> str:
    """NN_<8 hex>.<ext>: never the fan's file name nor the clip id (which holds it). Different in every run, as HOOK
    picks its caption by the soundtrack's file name."""
    tag = hashlib.sha256(f"{run_id}/{p['clip_id']}".encode()).hexdigest()[:8]
    return f"{i + 1:02d}_{tag}{Path(p['original_name']).suffix.lower()}"


def _link(phones: list[dict], folder: Path, run_id: str) -> list[Path]:
    """Each phone's upload into the run's upload/ folder: a hard link, which takes no space and outlives the fan's
    clip; a copy where a link is not possible."""
    folder.mkdir(parents=True)
    files = []
    for i, p in enumerate(phones):
        target = folder / _file_name(run_id, i, p)
        try:
            os.link(p["path"], target)
        except OSError:
            shutil.copyfile(p["path"], target)
        files.append(target)
    return files


def _still_usable(conn, clip_ids: list[str]) -> set[str]:
    """Of these clips, those still finished solo clips whose fan still consents (the database facts of a usable
    phone; their files and SYNC do not change once a clip is finished)."""
    if not clip_ids:
        return set()
    return {row["id"] for row in conn.execute(
        "SELECT c.id FROM clips c WHERE c.id IN (SELECT value FROM json_each(:ids)) AND c.kind = 'solo'"
        f" AND c.status = 'finished' AND {assign.consent('c.user_id')}",
        {"ids": json.dumps(clip_ids), **assign.consent_params()})}


def _context(s: Survey, files: list[Path]) -> tuple[dict, dict]:
    """The run's context (the shape of a solo clip's, plus `choir`: the part, which clip and fan each file is, what
    was left out) and its first event step. recorded_at: the earliest time a fan gave or a file had, else None."""
    festival = festivals.get(s.event.festival)
    timed = sorted((p["recorded_at"], p["recorded_at_source"]) for p in s.usable if p["recorded_at"])
    recorded_at, source = timed[0] if timed else (None, None)
    left_out = s.left_out()
    context = {"festival": festival.id, "event": s.event.public(), "candidates": 1, "recorded_at": recorded_at,
               "recorded_at_source": source,
               "choir": {"event_id": s.event.id, "asked": s.asked, "part": s.part, "left_out": left_out,
                         "videos": [{"clip_id": p["clip_id"], "user_id": p["user_id"], "file": f.name,
                                     "master_start_s": p["master_start_s"], "master_end_s": p["master_end_s"]}
                                    for p, f in zip(s.usable, files, strict=True)]}}
    # the studio shows this line as it is (web/src/shared/backend.ts): Romanian, like a solo clip's event line
    line = (f"{festival.name} · {s.event.stage} · {s.event.night}" + (" (simulat)" if s.event.simulated else "")
            + f" · CHOIR din {_ro_count(len(files), 'telefon', 'telefoane')}, {label_ro(s.part)}")
    if left_out:
        line += f" (lăsate deoparte: {'; '.join(s.left_out_ro())})"
    return context, {"step": "event", "state": "done", "line": line}


def start(event_id: str, raw_part: object, staff_id: str, runs_dir: Path) -> str:
    """POST /api/staff/events/{id}/choir: save a queued CHOIR run started by `staff_id`, its phones linked into
    runs_dir/<id>/upload/; returns its id. Errors: see the module docstring. A refused or broken start leaves no
    folder."""
    for _ in range(START_TRIES):
        run_id = _start_once(event_id, raw_part, staff_id, runs_dir)
        if run_id:
            return run_id
    raise RuntimeError(f"event {event_id}: its clips kept changing while the CHOIR run was starting")


def _start_once(event_id: str, raw_part: object, staff_id: str, runs_dir: Path) -> str | None:
    """One try of start(); None if a chosen clip changed between the linking and the write lock."""
    s = survey(event_id, raw_part)                           # early, without the lock: a refusal costs nothing
    _refuse(s)
    run_id = new_run_id(event_id)
    run_dir, staging = runs_dir / run_id, runs_dir / f".{run_id}.staging"
    try:
        files = _link(s.usable, staging / UPLOAD, run_id)
        festivals.metadata_for(s.event, staging / festivals.CLIP_METADATA)   # kept for a retry or a restart
        context, step = _context(s, files)
        with db.transaction() as conn:
            chosen = [p["clip_id"] for p in s.usable]
            if _still_usable(conn, chosen) != set(chosen):   # again, under the lock
                logger.info("event %s: a clip changed while the CHOIR run was starting; surveying again", event_id)
                return None
            _refuse_in_progress(conn, event_id)
            conn.execute(
                "INSERT INTO clips (id, user_id, kind, original_name, run_dir, festival, event_id, recorded_at,"
                " recorded_at_source, context, events, created_at)"
                " VALUES (?, ?, 'choir', ?, ?, ?, ?, ?, ?, ?, json_array(json(?)), ?)",
                (run_id, staff_id, files[0].name, str(run_dir), s.event.festival, event_id, context["recorded_at"],
                 context["recorded_at_source"], json.dumps(context, ensure_ascii=False),
                 json.dumps(step, ensure_ascii=False), auth.iso(auth.utc_now())))
            staging.rename(run_dir)                          # in place before anyone can read the row
    except BaseException:
        shutil.rmtree(run_dir, ignore_errors=True)
        raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    logger.info("event %s: CHOIR run %s of %s started by %s (%d phones)", event_id, run_id, label(s.part), staff_id,
                len(files))
    return run_id


# --- reading: the event's CHOIR list and its credits ----------------------------------------------------------------

def is_choir(clip_id: str) -> bool:
    """glow.api.retry_run: whether this clip is a CHOIR run."""
    row = db.connect().execute("SELECT 1 FROM clips WHERE id = ? AND kind = 'choir'", (clip_id,)).fetchone()
    return row is not None


def handle(url: str) -> str | None:
    """'@ana' from a linked post's canonical URL (https://www.tiktok.com/@ana/video/<id>), else None."""
    from glow import posts

    match = posts.VIDEO_PATH.fullmatch(urlsplit(url).path)
    return f"@{match['user']}" if match else None


def tiktok_of(user_id: str, clip_ids: list[str]) -> str | None:
    """The fan's TikTok @handle, only from a post they linked to a GLOW clip on an account proven to be theirs
    (`verified`, BE-08; a checked post only proves the video exists): the post of a clip in this run first, then the
    newest. None otherwise, which is every fan until BE-08's real connect exists (as BE-15's fan_tiktok)."""
    row = db.connect().execute(
        "SELECT url FROM clip_posts WHERE user_id = ? AND origin = 'glow' AND status = 'active' AND verified = 1"
        " ORDER BY clip_id IN (SELECT value FROM json_each(?)) DESC, linked_at DESC, id LIMIT 1",
        (user_id, json.dumps(clip_ids))).fetchone()
    return handle(row["url"]) if row else None


def _consenting(user_ids: list[str]) -> set[str]:
    """Of these fans, those whose newest accepted terms have the usage clause (assign.consent, as BE-15 decides)."""
    if not user_ids:
        return set()
    return {row["id"] for row in db.connect().execute(
        "SELECT u.id FROM users u WHERE u.id IN (SELECT value FROM json_each(:ids))"
        f" AND {assign.consent('u.id')}", {"ids": json.dumps(user_ids), **assign.consent_params()})}


def credited(clip: dict) -> list[tuple[str, float]]:
    """(fan's user id, seconds on screen) of a finished run, from its choir.json (counted on the final clip, HOOK
    included): every fan whose phone's picture or sound is in it and who still lets the festival use their clips,
    most seconds first, ties in an order of this run's own. [] before it finishes. Never served: credits() is."""
    choir = _read(Path(clip["run_dir"]) / "choir.json") if clip["status"] == "finished" else None
    if not choir or choir.get("error"):
        return []
    videos = {v["file"]: v for v in clip["context"]["choir"]["videos"]}
    seconds: dict[str, float] = {}
    for row in choir.get("clips", []):
        video = videos.get(Path(row["clip"]).name)      # the file CHOIR got (a constant frame rate copy keeps it)
        if row.get("used") and video:
            seconds[video["user_id"]] = seconds.get(video["user_id"], 0.0) + float(row.get("seconds_on_screen") or 0)
    still = _consenting(list(seconds))                  # a fan who took the usage clause back is no longer credited

    def tie(user_id: str) -> str:
        return hashlib.sha256(f"{clip['id']}/{user_id}".encode()).hexdigest()
    return [(user_id, round(seconds[user_id], 2))
            for user_id in sorted(still, key=lambda user_id: (-seconds[user_id], tie(user_id)))]


def credits(clip: dict) -> list[dict]:
    """The run's credits: per fan a label of this run's own ("Fan 1", "Fan 2", … in the order of credited(): never
    BE-15's Fan #<hash>, so a credit cannot be tied to the fan's clips in the review queue), the @handle of an account
    proven to be theirs (tiktok_of: null until BE-08) and the seconds on screen."""
    clip_ids: dict[str, list[str]] = {}
    for v in clip["context"]["choir"]["videos"]:
        clip_ids.setdefault(v["user_id"], []).append(v["clip_id"])
    return [{"fan_label": f"Fan {n}", "tiktok": tiktok_of(user_id, clip_ids.get(user_id, [])),
             "seconds_on_screen": seconds} for n, (user_id, seconds) in enumerate(credited(clip), start=1)]


def original(clip: dict) -> Path | None:
    """What GET /api/clips/{id}/original plays for a CHOIR run (crew_runs.original): its "before", the soundtrack
    phone's video once CHOIR picked it (else the first phone still linked), while that file is there and its fan still
    lets the festival use their clips; else None (404), as BE-15 hides a withdrawn fan's own clips. The rendered clip
    is not touched (Q21)."""
    path = Path(clip["run_dir"]) / UPLOAD / clip["original_name"]
    owner = next((v["user_id"] for v in clip["context"]["choir"]["videos"] if v["file"] == clip["original_name"]), None)
    return path if path.is_file() and owner in _consenting([owner] if owner else []) else None


def run_summary(clip: dict, viewer_id: str) -> dict:
    """One item of the event's CHOIR list: the ClipSummary, the part, the credits, what was left out, and error_code
    ('choir_not_possible' when CHOIR refused the phones)."""
    from glow import clips_api

    choir = clip["context"]["choir"]
    return {**clips_api.summary(clip, viewer_id), "part": choir["part"], "credits": credits(clip),
            "left_out": choir.get("left_out", []), "error_code": clip.get("error_code")}


def runs(event_id: str, viewer_id: str) -> list[dict]:
    """GET /api/staff/events/{id}/choir: the event's CHOIR runs, the newest first. 404 not_found."""
    event_of(event_id)
    found = db.connect().execute("SELECT id FROM clips WHERE event_id = ? AND kind = 'choir'"
                                 " ORDER BY created_at DESC, rowid DESC", (event_id,)).fetchall()
    return [run_summary(clips.get(row["id"]), viewer_id) for row in found]


# --- trying again, and the startup sweep ----------------------------------------------------------------------------

def retry(run_id: str, user: dict) -> None:
    """POST /api/runs/{id}/retry for a CHOIR run (glow/api.py), by any staff member: queue it again. Inside BEGIN
    IMMEDIATE: 404 not_found (a fan), 409 not_failed, 409 choir_run_in_progress (+ id) while another CHOIR run of the
    event is queued or processing. It is made again from its phones still usable (process())."""
    with db.transaction() as conn:
        clip = clips.get(run_id)
        if clip is None or clip["kind"] != "choir" or user["role"] != "staff":
            raise ApiError(404, "not_found", f"no run '{run_id}'")
        if clip["status"] != "failed":
            raise ApiError(409, "not_failed", f"run '{run_id}' did not fail: only a failed run can be tried again")
        _refuse_in_progress(conn, clip["event_id"])
        conn.execute(f"UPDATE clips SET {clips.QUEUED_AGAIN}, error_code = NULL WHERE id = ?", (run_id,))
    logger.info("CHOIR run %s queued again by %s", run_id, user["id"])


def sweep(runs_dir: Path) -> list[str]:
    """At startup (glow/api.py): the staging folders of starts a stopped server cut off are removed; their names."""
    removed = []
    for staging in sorted(Path(runs_dir).glob(".choir_*.staging")):
        shutil.rmtree(staging, ignore_errors=True)
        removed.append(staging.name)
    if removed:
        logger.info("CHOIR runs' staging folders left by a stopped start removed: %s", ", ".join(removed))
    return removed


# --- the job on the shared worker -----------------------------------------------------------------------------------

def dispatch(clip_id: str) -> bool:
    """glow.api.process: True when the job is a CHOIR run, made here (process()); False for any other clip."""
    row = db.connect().execute("SELECT kind FROM clips WHERE id = ?", (clip_id,)).fetchone()
    if row is None or row["kind"] != "choir":
        return False
    process(clip_id)
    return True


def _fail(run_id: str, error: str, code: str | None = None) -> None:
    """clips.fail, with error_code set in the same transaction."""
    with db.transaction() as conn:
        clips.fail(run_id, error)
        conn.execute("UPDATE clips SET error_code = ? WHERE id = ?", (code, run_id))


def _keep_soundtrack(run_id: str, run_dir: Path, files: list[Path], report: dict) -> Path:
    """The phone whose sound plays under the clip (report["clip"]) becomes the run's original, the "before" of
    /api/clips/{id}/original; its SYNC and SENT results are copied to the run folder, where clips.finish and
    /api/runs/{id}/files read a solo clip's (the song in the ClipSummary)."""
    from glow.agents import choir as CHOIR

    i = next(k for k, f in enumerate(files) if f.name == Path(report["clip"]).name)
    for result in ("sync.json", "sent.json"):
        source = CHOIR.clip_dir(run_dir, i, files[i]) / result
        if source.exists():
            shutil.copyfile(source, run_dir / result)
    db.connect().execute("UPDATE clips SET original_name = ? WHERE id = ?", (files[i].name, run_id))
    return files[i]


def _leave_out_gone(run_id: str, run_dir: Path, videos: list[dict]) -> set[str]:
    """When the job starts (a retry and a restart too): the phones whose clip is gone or no longer finished, or whose
    fan took the usage clause back, are left out, their links dropped and the report told. Returns the clip ids kept."""
    with db.transaction() as conn:
        kept = _still_usable(conn, [v["clip_id"] for v in videos])
        unlinked = [v for v in videos if v["clip_id"] not in kept and (run_dir / UPLOAD / v["file"]).exists()]
        for v in unlinked:                  # only those still linked: a retry or a restart does not tell it again
            (run_dir / UPLOAD / v["file"]).unlink()
        if unlinked:
            line = (f"{len(unlinked)} phone(s) whose clip was removed, or whose fan took the usage clause back, "
                    "before the run started")
            conn.execute("UPDATE clips SET context = json_insert(context, '$.choir.left_out[#]', ?) WHERE id = ?",
                         (line, run_id))
            logger.info("CHOIR run %s: %s", run_id, line)
            linked = [v["file"] for v in videos if v["clip_id"] in kept and (run_dir / UPLOAD / v["file"]).exists()]
            if linked:                      # the "before" (original_name) is a phone still linked
                conn.execute("UPDATE clips SET original_name = ? WHERE id = ? AND original_name IN"
                             " (SELECT value FROM json_each(?))",
                             (linked[0], run_id, json.dumps([v["file"] for v in unlinked])))
    return kept


def process(run_id: str) -> None:
    """A CHOIR run's job on the editing worker (dispatch()): orchestrator.run_choir on its phones still usable (the
    others' links are dropped first), with the event's metadata kept at the start, every step stored as an event; then
    the soundtrack, the poster and clips.finish, without ECHO's edit features. No staff share-out and no perks: it is
    the festival's clip. CHOIR's refusal fails the run with CHOIR's reason and error_code choir_not_possible; any other
    error (the poster and finish included) fails it with the error, so a crash never leaves the event's run in
    progress."""
    from glow import api, orchestrator
    from glow.agents import choir as CHOIR

    clip = clips.start(run_id)
    if clip is None:
        return
    run_dir = Path(clip["run_dir"])
    choir = clip["context"]["choir"]
    videos = choir["videos"]
    try:
        kept = _leave_out_gone(run_id, run_dir, videos)
        files = [run_dir / UPLOAD / v["file"] for v in videos
                 if v["clip_id"] in kept and (run_dir / UPLOAD / v["file"]).is_file()]
        if len(files) < MIN_PHONES:
            raise CHOIR.ChoirError(f"CHOIR needs at least {MIN_PHONES} phones; {len(files)} of this run's "
                                   f"{len(videos)} can still be used: start a new run", [])
        metadata = festivals.clip_metadata(run_dir)
        if metadata is None:
            raise LookupError(f"the metadata of event '{clip['event_id']}' was not kept with the run")
        report = orchestrator.run_choir(files, choir["asked"], run_dir=run_dir, metadata_path=metadata,
                                        log=logger.info, on_step=lambda event: clips.append_event(run_id, event))
        soundtrack = _keep_soundtrack(run_id, run_dir, files, report)
        api.write_poster(run_dir, soundtrack)
        clips.finish(run_id, run_dir, report, features=False)
    except CHOIR.ChoirError as error:
        logger.warning("CHOIR run %s: CHOIR cannot make it: %s", run_id, error)
        _fail(run_id, str(error), CHOIR_NOT_POSSIBLE)
    except Exception as error:
        logger.exception("CHOIR run %s failed", run_id)
        _fail(run_id, f"{type(error).__name__}: {error}")
