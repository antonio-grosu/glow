"""Festivals and their events: which event (festival, stage, night) a fan's clip is from, and whether that event has a
reference recording SYNC can search (CLAUDE.md section 12; plan: BE-03).

FESTIVALS mirrors `FESTIVALS` in web/src/shared/data.ts (id, name, family): it is the one list of festivals on the
backend. Change both together.

Until BE-17 moves events into the database, the catalogue holds one SIMULATED event: footage/metadata.json says what was
played and where its reference is, SIMULATED_EVENT below says when. BE-17 replaces `events_for()` and `metadata_for()`;
the rules in `pick()` stay:

1. A time from the fan is strict: the event whose [starts_at - 1 h, ends_at + 1 h] contains it, and whose reference is
   ready (and covers that time, when its span is known). Otherwise 409 no_reference, before the upload is stored.
2. A time from the file (`creation_time`) is only a hint: used when it is plausible and lands in such an event, else
   ignored. Phone clocks and re-encoded files are often wrong, and refusing after the upload would waste it.
3. No usable time: the festival's events with a ready reference are the candidates (newest first, at most 8).
   None: 409 no_reference.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from glow.errors import ApiError

ROOT = Path(__file__).resolve().parent.parent
METADATA = ROOT / "footage" / "metadata.json"

WINDOW_SLACK = timedelta(hours=1)      # a clip up to 1 h before an event starts or after it ends still belongs to it
COVERS_SLACK = timedelta(minutes=10)   # phone clocks are often minutes off: this close to the reference's span counts
CLOCK_SKEW = timedelta(minutes=5)      # this far "in the future" is a phone clock ahead of the server's, not an error
EARLIEST = datetime(2020, 1, 1, tzinfo=timezone.utc)
MAX_CANDIDATES = 8

logger = logging.getLogger("glow.festivals")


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
    covers: tuple[datetime, datetime] | None = None   # the span the reference records (BE-17); None: not known
    metadata: Path = METADATA                         # shaped like footage/metadata.json, for SYNC, POW and HOOK

    def public(self) -> dict:
        return {"id": self.id, "name": self.name, "stage": self.stage, "night": self.night}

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

    @property
    def event(self) -> Event | None:
        return self.candidates[0] if len(self.candidates) == 1 else None

    def public(self) -> dict:
        """The upload's answer (POST /api/runs, without the id) and the context kept in glow.json."""
        return {"festival": self.festival.id, "event": self.event.public() if self.event else None,
                "candidates": len(self.candidates), "recorded_at": iso(self.recorded_at) if self.recorded_at else None,
                "recorded_at_source": self.recorded_at_source}

    def step(self) -> dict:
        """The run's first live step: the event, as "Beach, Please! · Main Stage · Noaptea 4"."""
        first = self.candidates[0]
        line = f"{self.festival.name} · {first.stage} · {first.night}"
        if len(self.candidates) > 1:
            line += f" (first of {len(self.candidates)} possible events)"
        return {"step": "event", "state": "done", "line": line}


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


def pick(festival: Festival, events: list[Event], recorded_at: datetime | None = None,
         file_time: datetime | None = None, now: datetime | None = None) -> Resolution:
    """The rules of the module docstring, on a given list of the festival's events (no files, no database)."""
    events = sorted(events, key=lambda e: e.starts_at, reverse=True)
    if recorded_at is not None:
        around = [e for e in events if e.around(recorded_at)]
        if not around:
            raise ApiError(409, "no_reference", f"{festival.name} has no event at {iso(recorded_at)}")
        usable = [e for e in around if e.usable_at(recorded_at)]
        if not usable:
            raise ApiError(409, "no_reference", f"the official recording of {festival.name} at {iso(recorded_at)} "
                           "is not ready yet: try again later")
        return Resolution(festival, tuple(usable[:MAX_CANDIDATES]), recorded_at, "fan")
    if file_time is not None:
        problem = implausible(file_time, now)
        usable = [] if problem else [e for e in events if e.around(file_time) and e.usable_at(file_time)]
        if usable:
            return Resolution(festival, tuple(usable[:MAX_CANDIDATES]), file_time.astimezone(timezone.utc), "file")
        logger.info("the file's time %s is ignored: %s", iso(file_time),
                    problem or f"no {festival.name} event with a ready reference then")
    usable = [e for e in events if e.usable_at(None)]
    if not usable:
        raise ApiError(409, "no_reference", f"{festival.name} has no event with an official recording yet: "
                       "try again later")
    return Resolution(festival, tuple(usable[:MAX_CANDIDATES]))


def resolve(festival_id: str, recorded_at: datetime | None = None, file_time: datetime | None = None) -> Resolution:
    """The event of a clip from this festival: 400 unknown_festival, 409 no_reference (see pick)."""
    festival = get(festival_id)
    return pick(festival, events_for(festival.id), recorded_at, file_time)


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


# --------------------------------------------------------------- the interim catalogue (until BE-17's events table)
# SIMULATED: when the test event took place. footage/metadata.json says what was played and where the reference is,
# not when. This puts it on night 4 of Beach, Please! 2026, so the web app's example clip (fan_01, "10 iul · 00:41")
# falls inside it.
SIMULATED_EVENT = {"id": "beachplease-2026-n4-main", "festival": "beachplease", "night": "Noaptea 4",
                   "starts_at": "2026-07-09T20:00:00+03:00", "ends_at": "2026-07-10T04:00:00+03:00"}


def events_for(festival_id: str) -> list[Event]:
    """The festival's events, newest first. Interim: the SIMULATED test event, for beachplease only; its reference is
    ready when the metadata's reference_audio file is on disk. BE-17 reads the events table instead."""
    if festival_id != SIMULATED_EVENT["festival"] or not METADATA.exists():
        return []
    meta = json.loads(METADATA.read_text())
    reference = meta.get("reference_audio")
    return [Event(id=SIMULATED_EVENT["id"], festival=festival_id, name=meta["event"], stage=meta["sets"][0]["stage"],
                  night=SIMULATED_EVENT["night"], starts_at=datetime.fromisoformat(SIMULATED_EVENT["starts_at"]),
                  ends_at=datetime.fromisoformat(SIMULATED_EVENT["ends_at"]),
                  reference="ready" if reference and (ROOT / reference).exists() else "none", metadata=METADATA)]


def metadata_for(event: Event) -> Path:
    """The event's metadata file for the agents (shaped like footage/metadata.json). Interim: that file itself."""
    return event.metadata
