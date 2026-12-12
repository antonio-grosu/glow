"""Perk codes at the festival (BE-19, US-16): the rules for a staff member who checks a fan's festival-perk code and
redeems it, once.

Pure functions: no database and no HTTP route here, so every rule can be tested on its own. A festival perk (BE-09)
carries a random 8-character code such as "K7Q29MZD". The fan shows it at a gate, stand or merch point and a staff
member types it. The staff endpoints (`GET /api/staff/perks/{code}` and `POST /api/staff/perks/{code}/redeem`) use
these functions in this order:

    perk_codes.require_check_allowed(recent_checks, now)   # 429 too_many_checks: at most 30 checks a minute
    code = perk_codes.normalize_code(typed)                # 404 invalid_code, before any lookup
    perk = ...                                             # the fan's perk with this code, or 404 invalid_code
    perk_codes.check_body(perk)                            # GET: status valid / used / demo
    perk_codes.check_body(perk_codes.redeem(perk, at=now, by_name=staff_name))   # POST: 409 already_used / demo_code

Privacy (CLAUDE.md §4): the answer names the staff member who redeemed a code by display name only. A PerkCode has
no place for an email address, so none can reach the answer.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from glow import auth
from glow.errors import ApiError

CODE_LENGTH = 8                                      # US-07: "codes are random, 8 characters"
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"    # BE-10's invite-code alphabet: no 0/O, no 1/I/L
CODE_CHARS = frozenset(CODE_ALPHABET)
TYPED_CHARS = CODE_CHARS | frozenset(CODE_ALPHABET.lower())
DASHES = "-–—"     # "-", and the en and em dash a phone keyboard may put in its place
MAX_TYPED_CHARS = 32         # longer input is refused before it is even looked at

VALID, USED, DEMO = "valid", "used", "demo"

CHECKS_PER_MINUTE = 30       # per staff member, so codes cannot be guessed by trying (US-16)
CHECK_WINDOW_S = 60


@dataclass(frozen=True)
class PerkCode:
    """One fan's festival perk, as the staff endpoints need it: its code, which perk it is and whether it was used.

    `demo` is BE-09's flag (a placeholder perk, or one unlocked on simulated stats): such a perk is never given at the
    festival. `used_at` is when it was redeemed ("2026-12-12T21:04:00Z") or None; `used_by_name` is the display name of
    the staff member who redeemed it (None if they have no display name)."""
    code: str
    perk_id: str
    title: str
    festival: str
    demo: bool = False
    used_at: str | None = None
    used_by_name: str | None = None


# --- the typed code ------------------------------------------------------------------------------------------------

def invalid_code() -> ApiError:
    """404 invalid_code: the same answer for a code that cannot exist and for one no fan has ("Cod invalid")."""
    return ApiError(404, "invalid_code", "no perk has this code")


def normalize_code(typed: object) -> str:
    """The code as stored ("K7Q29MZD") from what the staff member typed: case is ignored, and so are spaces and dashes
    ("k7q2-9mzd", " K7Q2 9MZD "). Anything that cannot be a code is 404 invalid_code without a lookup: a wrong length,
    or a character no code has, such as the look-alikes 0, O, 1, I and L."""
    if not isinstance(typed, str) or len(typed) > MAX_TYPED_CHARS:
        raise invalid_code()
    compact = "".join(c for c in typed if not c.isspace() and c not in DASHES)
    if len(compact) != CODE_LENGTH or not set(compact) <= TYPED_CHARS:
        raise invalid_code()
    return compact.upper()


# --- status, answer and redeem -------------------------------------------------------------------------------------

def code_status(perk: PerkCode) -> str:
    """"used" once redeemed, else "demo" for a DEMO perk, else "valid"."""
    if perk.used_at:
        return USED
    return DEMO if perk.demo else VALID


def _used_by(perk: PerkCode) -> dict | None:
    """Who redeemed the code, by display name only (never an email), or None while it is unused."""
    return {"display_name": perk.used_by_name} if perk.used_at else None


def check_body(perk: PerkCode) -> dict:
    """The answer of both staff endpoints: the code, which perk it is, its status, and when and by whom it was used."""
    return {
        "code": perk.code,
        "perk": {"perk_id": perk.perk_id, "title": perk.title, "festival": perk.festival},
        "status": code_status(perk),
        "used_at": perk.used_at,
        "used_by": _used_by(perk),
    }


def redeem(perk: PerkCode, *, at: datetime, by_name: str | None) -> PerkCode:
    """The perk once this staff member has redeemed it at `at`. A code is redeemed once: 409 already_used if it was
    used before (the body also says when and by whom, for "Folosit deja la <ora>"), 409 demo_code for a DEMO perk,
    which is never given."""
    status = code_status(perk)
    if status == USED:
        raise ApiError(409, "already_used", f"this code was already used at {perk.used_at}",
                       used_at=perk.used_at, used_by=_used_by(perk))
    if status == DEMO:
        raise ApiError(409, "demo_code", "this is a DEMO perk: it is not given at the festival")
    return replace(perk, used_at=auth.iso(at), used_by_name=by_name)


# --- at most 30 checks a minute per staff member -------------------------------------------------------------------

def _seconds(delta) -> float:
    """A time difference in seconds, for times given as datetimes or as numbers of seconds."""
    return delta.total_seconds() if isinstance(delta, timedelta) else float(delta)


def checks_in_window(checks, now) -> list:
    """The checks of the last minute, oldest first. Older ones no longer count and may be forgotten."""
    return sorted(t for t in checks if _seconds(now - t) < CHECK_WINDOW_S)


def check_wait_s(checks, now) -> int:
    """How long this staff member must wait before their next check, in whole seconds: 0 = allowed.

    `checks` are the times of their earlier allowed checks (a look-up or a redeem), datetimes or seconds of the same
    kind as `now`. With 30 of them in the last 60 seconds the next one waits until the oldest that counts leaves the
    minute."""
    recent = checks_in_window(checks, now)
    if len(recent) < CHECKS_PER_MINUTE:
        return 0
    leaves_window = recent[len(recent) - CHECKS_PER_MINUTE]
    return math.ceil(CHECK_WINDOW_S - _seconds(now - leaves_window))   # at least 1: it is still inside the minute


def require_check_allowed(checks, now) -> None:
    """429 too_many_checks, with `retry_after_s` and a Retry-After header, when this staff member is over the limit."""
    wait = check_wait_s(checks, now)
    if wait:
        raise ApiError(429, "too_many_checks", f"too many code checks: try again in {wait} s",
                       retry_after_s=wait, headers={"Retry-After": str(wait)})
