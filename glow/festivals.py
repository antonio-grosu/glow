"""Festivals and their events: which event (festival, stage, night) a fan's clip is from, and whether that event has a
reference recording SYNC can search (CLAUDE.md section 12; plan: BE-03).

FESTIVALS mirrors `FESTIVALS` in web/src/shared/data.ts (id, name, family): it is the one list of festivals on the
backend. Change both together.

The events and their references are in the database (glow/events.py, BE-17): `events_for()` reads them and
`metadata_for()` writes an event's metadata for the agents. The rules of `pick()`:

1. A time from the fan is strict: the events whose [starts_at - 1 h, ends_at + 1 h] contains it must have a reference
   that is ready (and covers that time, when its span is known). None of them: 409 no_reference, before the upload is
   stored. Only some of them: those are the candidates, and none is named as certain (the clip may be from another).
2. A time from the file (`creation_time`) is a hint: ignored when implausible, outside every event, or outside the
   span of the events' ready recordings (phone clocks and re-encoded files are often wrong, and the clip is already
   uploaded). Inside an event whose reference is not ready it counts like the fan's time and refuses the clip (409,
   after the upload; the API deletes it) instead of sending it to another night.
3. No usable time: the festival's events with a ready reference are the candidates (newest first, at most 8).
   None: 409 no_reference. With several, the worker (glow/api.py, before the agents) SYNCs the clip against each one's
   reference, newest first, until one is `ok`, and that event becomes the clip's (place_by_sync). None ok: the best
   answer is kept (unsure before not_found, then the newest) with no event, and the edit uses the fan's own footage.

DEMO fallback (GLOW_DEMO_NO_REFERENCE=1, on in docker-compose.yml for the 12 Dec 2026 demo, off in the tests): instead
of 409 no_reference the upload is accepted with no event and context "reference": "demo_none". SYNC then finds
nothing, so the edit uses the fan's own footage only (no official cameras). Labelled in the clip's first step.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from glow.errors import ApiError

WINDOW_SLACK = timedelta(hours=1)      # a clip up to 1 h before an event starts or after it ends still belongs to it
COVERS_SLACK = timedelta(minutes=10)   # phone clocks are often minutes off: this close to the reference's span counts
CLOCK_SKEW = timedelta(minutes=5)      # this far "in the future" is a phone clock ahead of the server's, not an error
EARLIEST = datetime(2020, 1, 1, tzinfo=timezone.utc)
MAX_CANDIDATES = 8

# uvicorn shows only its own loggers; as a child of "uvicorn.error" these lines appear in the server's output
logger = logging.getLogger("uvicorn.error").getChild("glow.festivals")


@dataclass(frozen=True)
class Festival:
    id: str
    name: str
    family: str            # "Beach, Please!" or "NIBIRU": decides the logo


FESTIVALS = [
    Festival("beachplease", "Beach, Please!", "Beach, Please!"),
    Festival("galaxia", "Galaxia", "NIBIRU"),
    Festival("nebulax", "Nebula X", "NIBIRU"),
    Festival("rockdays", "Rock Days", "NIBIRU"),
    Festival("stardust", "Stardust", "NIBIRU"),
    Festival("zilelemarii", "Zilele Mării", "NIBIRU"),
    Festival("retrograde", "Retrograde", "NIBIRU"),
    Festival("kpopdays", "KPOP Days", "NIBIRU"),
]
BY_ID = {f.id: f for f in FESTIVALS}


@dataclass(frozen=True)
class Event:
    """One night on one stage of a festival, and the state of its reference recording."""
    id: str
    festival: str
    name: str
    stage: str
    night: str
    starts_at: datetime
    ends_at: datetime
    reference: str = "none"                           # "ready" | "processing" | "none"
    covers: tuple[datetime, datetime] | None = None   # the span the reference records; None: not known
    simulated: bool = False                           # the development seed (glow/events.py): labelled in the API
    reference_id: str | None = None                   # the ready reference the agents get (metadata_for)

    def public(self) -> dict:
        return {"id": self.id, "name": self.name, "stage": self.stage, "night": self.night, "simulated": self.simulated}

    def listing(self) -> dict:
        return {**self.public(), "starts_at": iso(self.starts_at), "ends_at": iso(self.ends_at),
                "reference": self.reference}

    def around(self, t: datetime) -> bool:
        """t is inside the event, give or take WINDOW_SLACK."""
        return self.starts_at - WINDOW_SLACK <= t <= self.ends_at + WINDOW_SLACK

    def usable_at(self, t: datetime | None) -> bool:
        """Its reference is ready and, when both t and the reference's span are known, covers t."""
        if self.reference != "ready":
            return False
        if t is None or self.covers is None:
            return True
        return self.covers[0] - COVERS_SLACK <= t <= self.covers[1] + COVERS_SLACK


@dataclass(frozen=True)
class Resolution:
    """Which event a clip is from: exactly one, or the candidates when nothing tells them apart."""
    festival: Festival
    candidates: tuple[Event, ...]          # newest first
    recorded_at: datetime | None = None
    recorded_at_source: str | None = None  # "fan" | "file" | None
    certain: bool = True                   # False: another event at that time has no usable reference
    reference: str = "ready"               # "demo_none": no event has a reference (DEMO fallback, module docstring)

    @property
    def event(self) -> Event | None:
        return self.candidates[0] if len(self.candidates) == 1 and self.certain else None

    def public(self) -> dict:
        """The upload's answer (POST /api/runs, without the id) and the context kept in glow.json."""
        answer = {"festival": self.festival.id, "event": self.event.public() if self.event else None,
                  "candidates": len(self.candidates), "recorded_at": iso(self.recorded_at) if self.recorded_at else None,
                  "recorded_at_source": self.recorded_at_source}
        if self.reference != "ready":
            answer["reference"] = self.reference
        return answer

    def step(self) -> dict:
        """The run's first live step: the event, as "Beach, Please! · Main Stage · Noaptea 4"."""
        if not self.candidates:
            return {"step": "event", "state": "done",
                    "line": f"{self.festival.name} · DEMO: no official recording yet, the edit uses your footage only"}
        line = where(self.festival, self.candidates[0])
        if len(self.candidates) > 1:
            line += f" (first of {len(self.candidates)} possible events)"
        elif not self.certain:
            line += " (not certain: another event at this time has no official recording yet)"
        return {"step": "event", "state": "done", "line": line}


def where(festival: Festival, event: Event) -> str:
    """The event as the event steps name it: "Beach, Please! · Main Stage · Noaptea 4", plus " (simulat)" when it is
    the SIMULATED seed."""
    return f"{festival.name} · {event.stage} · {event.night}" + (" (simulat)" if event.simulated else "")


def iso(t: datetime) -> str:
    """ISO 8601 in UTC, as the API answers: 2026-07-09T21:41:00Z."""
    return t.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def get(festival_id: str) -> Festival:
    """The festival with this id; 400 unknown_festival (with the valid ids) otherwise."""
    if festival_id not in BY_ID:
        raise ApiError(400, "unknown_festival", f"unknown festival '{festival_id}': use one of {', '.join(BY_ID)}")
    return BY_ID[festival_id]


def implausible(t: datetime, now: datetime | None = None) -> str | None:
    """Why t cannot be when a clip was filmed ("before 2020", "in the future"), or None if it can."""
    if t < EARLIEST:
        return "before 2020"
    if t > (now or datetime.now(timezone.utc)) + CLOCK_SKEW:
        return "in the future"
    return None


def parse_recorded_at(text: str | None, now: datetime | None = None) -> datetime | None:
    """The fan's recording time (ISO 8601 with its offset) in UTC, or None if not given.
    400 bad_recorded_at when it is not ISO 8601, has no time zone, is in the future or is before 2020."""
    if not text:
        return None
    try:
        t = datetime.fromisoformat(text)
    except ValueError:
        raise ApiError(400, "bad_recorded_at", f"recorded_at '{text}' is not an ISO 8601 time like "
                       "2026-07-10T00:41:00+03:00 (in a URL the '+' is written %2B)") from None
    if t.tzinfo is None:
        raise ApiError(400, "bad_recorded_at", f"recorded_at '{text}' has no time zone: add it, e.g. +03:00")
    problem = implausible(t, now)
    if problem:
        raise ApiError(400, "bad_recorded_at", f"recorded_at '{text}' is {problem}")
    return t.astimezone(timezone.utc)


def _at(festival: Festival, events: list[Event], t: datetime, source: str) -> Resolution | None:
    """The events around t whose reference is usable then (rules 1 and 2); None when no event is around t, or when
    the time is the file's and only falls outside the events' ready recordings. 409 no_reference when none is usable."""
    around = [e for e in events if e.around(t)]
    if not around:
        return None
    usable = [e for e in around if e.usable_at(t)]
    if not usable:
        if all(e.reference == "ready" for e in around):      # ready, but the recording does not reach that time
            if source == "file":                             # a phone clock minutes off: a hint, not a refusal
                return None
            raise ApiError(409, "no_reference", f"the official recording of {festival.name} does not cover "
                           f"{iso(t)}: GLOW cannot place clips from outside it")
        raise ApiError(409, "no_reference", f"the official recording of {festival.name} at {iso(t)} "
                       "is not ready yet: try again later")
    return Resolution(festival, tuple(usable[:MAX_CANDIDATES]), t.astimezone(timezone.utc), source,
                      certain=len(usable) == len(around))


def pick(festival: Festival, events: list[Event], recorded_at: datetime | None = None,
         file_time: datetime | None = None, now: datetime | None = None) -> Resolution:
    """The rules of the module docstring, on a given list of the festival's events (no files, no database)."""
    events = sorted(events, key=lambda e: e.starts_at, reverse=True)
    if recorded_at is not None:
        found = _at(festival, events, recorded_at, "fan")
        if found is None:
            raise ApiError(409, "no_reference", f"{festival.name} has no event at {iso(recorded_at)}")
        return found
    if file_time is not None:
        problem = implausible(file_time, now)
        found = None if problem else _at(festival, events, file_time, "file")
        if found:
            return found
        logger.info("the file's time %s is ignored: %s", file_time.isoformat(),     # iso() fails on years like 0001
                    problem or (f"outside the official recording of {festival.name}"
                                if any(e.around(file_time) for e in events) else f"no {festival.name} event then"))
    usable = [e for e in events if e.usable_at(None)]
    if not usable:
        raise ApiError(409, "no_reference", f"{festival.name} has no event with an official recording yet: "
                       "try again later")
    return Resolution(festival, tuple(usable[:MAX_CANDIDATES]))


def demo_no_reference() -> bool:
    """GLOW_DEMO_NO_REFERENCE=1: accept uploads when no event has a reference (DEMO fallback, module docstring)."""
    return os.environ.get("GLOW_DEMO_NO_REFERENCE") == "1"


def resolve(festival_id: str, recorded_at: datetime | None = None, file_time: datetime | None = None) -> Resolution:
    """The event of a clip from this festival: 400 unknown_festival, 409 no_reference (see pick), or with
    GLOW_DEMO_NO_REFERENCE no event at all ("reference": "demo_none") instead of 409."""
    festival = get(festival_id)
    try:
        return pick(festival, events_for(festival.id), recorded_at, file_time)
    except ApiError as error:
        if error.code != "no_reference" or not demo_no_reference():
            raise
        logger.warning("DEMO: %s; accepted without a reference (GLOW_DEMO_NO_REFERENCE)", error.detail)
        return Resolution(festival, (), recorded_at, "fan" if recorded_at else None, reference="demo_none")


def catalogue() -> list[dict]:
    """GET /api/festivals: every festival, its events and each event's reference status."""
    return [{"id": f.id, "name": f.name, "family": f.family, "events": [e.listing() for e in events_for(f.id)]}
            for f in FESTIVALS]


def logo(festival_id: str | None, event_name: str = "") -> str:
    """The logo of the festival's family, as the EDL names it ("beachplease" or "nibiru"). Metadata without a
    festival_id: guessed from the event's name."""
    if festival_id in BY_ID:
        return "beachplease" if BY_ID[festival_id].family == "Beach, Please!" else "nibiru"
    return "nibiru" if "nibiru" in event_name.lower() else "beachplease"


# --------------------------------------------------------------- the catalogue: the events table (glow/events.py)
def events_for(festival_id: str) -> list[Event]:
    """The festival's events, newest first, each with its reference's state and span (glow/events.py)."""
    from glow import events     # glow.events imports this module

    return events.catalogue(festival_id)


CLIP_METADATA = "event.metadata.json"   # in a clip's run folder: its event's metadata, written at upload


def metadata_for(event: Event, out: Path | None = None) -> Path:
    """The event's metadata file for SYNC, POW and HOOK (shaped like footage/metadata.json), with the reference the
    event was resolved with; written to `out` when given (the API keeps it in the clip's folder)."""
    from glow import events

    return events.metadata_for(event, out)


def clip_metadata(run_dir: Path) -> Path | None:
    """The event metadata kept with a clip at upload (glow/api.py), for the agents. None for clips uploaded before
    events were in the database: their event was the test event, and the agents read footage/metadata.json."""
    path = Path(run_dir) / CLIP_METADATA
    return path if path.exists() else None


# --------------------------------------------------------------- rule 3 in the worker: SYNC decides among the candidates
CANDIDATES_DIR = "candidates"         # in a clip's run folder: <event id>/metadata.json and sync.json of each try
CANDIDATES_LOG = "candidates.json"    # in a clip's run folder: every event tried, SYNC's status and its seconds
SYNC_RANK = {"ok": 3, "unsure": 2, "not_found": 1, "error": 0}   # as glow/group_clips.py, plus a SYNC that raised


@dataclass(frozen=True)
class Placement:
    """What place_by_sync found: the event SYNC is ok in (None: none), and the event step that says so (None: there
    was no candidate to try, so nothing changes)."""
    event: Event | None
    step: dict | None


def place_by_sync(festival_id: str, clip: Path, run_dir: Path,
                  record: Callable[[Placement], None] = lambda placed: None) -> Placement:
    """Rule 3 after the upload, for a clip with no time and several candidates: SYNC the clip against each candidate
    event's reference, newest first, and stop at the first `ok`. None ok: the best answer is kept, as
    glow/group_clips.py does (unsure, then not_found, then a SYNC that raised; the newest of equals), so the edit uses
    the fan's own footage. The kept event's metadata becomes the clip's (CLIP_METADATA).

    The candidates are read again, as glow/group_clips.py does for crew videos: a reference made ready since the upload
    is tried too. Each try's metadata and sync.json are kept in run_dir/candidates/<event id>/ (emptied first), every
    try (event, SYNC status, seconds) and their total in run_dir/candidates.json and in the log; a try whose SYNC
    raises is logged and skipped. Only an event whose metadata was written in this run can be kept; none: nothing
    changes (Placement(None, None)).

    The writes, in order: candidates.json, then `record(placement)` (the API stores the event in the clip's row), then
    the metadata, last and atomically. So a failure before the row is updated leaves the clip as the upload had it."""
    from glow.agents import sync as SYNC

    run_dir = Path(run_dir)
    festival = get(festival_id)
    started = time.perf_counter()
    try:
        candidates = pick(festival, events_for(festival.id)).candidates
    except ApiError as error:                       # every reference went away since the upload
        logger.warning("%s: no candidate event to try (%s): the event of the upload is kept", run_dir.name,
                       error.detail)
        candidates = ()
    shutil.rmtree(run_dir / CANDIDATES_DIR, ignore_errors=True)    # nothing left from an earlier run is used
    tried, written, chosen, best = [], {}, None, None
    for event in candidates:
        folder = run_dir / CANDIDATES_DIR / event.id
        t0 = time.perf_counter()
        try:
            written[event.id] = metadata_for(event, folder / "metadata.json")
            res = SYNC.run(clip, metadata_path=written[event.id], run_dir=folder, plot=False)
            found = {"status": res["status"], "confidence": res["confidence"], "reason": res.get("reason")}
        except Exception as error:
            logger.exception("%s: SYNC failed against candidate event %s", run_dir.name, event.id)
            found = {"status": "error", "confidence": None, "reason": f"{type(error).__name__}: {error}"}
        tried.append({"event": event.id, **found, "seconds": round(time.perf_counter() - t0, 2)})
        logger.info("%s: candidate event %s (%s): SYNC %s in %.2f s (%.2f s in all)", run_dir.name, event.id,
                    where(festival, event), found["status"], tried[-1]["seconds"], time.perf_counter() - started)
        if event.id in written and (best is None or SYNC_RANK.get(found["status"], 0) > SYNC_RANK.get(best[1], 0)):
            best = (event, found["status"])
        if found["status"] == "ok":
            chosen = event
            break
    kept = best[0] if best else None
    (run_dir / CANDIDATES_LOG).write_text(json.dumps(
        {"festival": festival.id, "candidates": [e.id for e in candidates], "tried": tried,
         "chosen": chosen.id if chosen else None, "kept": kept.id if kept else None,
         "total_s": round(time.perf_counter() - started, 2)}, indent=2, ensure_ascii=False) + "\n")
    if kept is None:
        return Placement(None, None)
    n = len(candidates)
    line = where(festival, kept) + (f" (found by SYNC among {n} possible events)" if chosen else
                                    f" (SYNC could not place the clip in any of the {n} possible events: "
                                    "the edit uses your footage only)")
    placed = Placement(chosen, {"step": "event", "state": "done", "line": line})
    tmp = run_dir / f".{CLIP_METADATA}.tmp"
    try:
        shutil.copyfile(written[kept.id], tmp)
        record(placed)
        os.replace(tmp, run_dir / CLIP_METADATA)
    finally:
        tmp.unlink(missing_ok=True)
    return placed
