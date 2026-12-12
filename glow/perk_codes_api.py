"""Staff check and redeem a fan's festival-perk code (BE-19, US-16 "Validează perk"). The rules are glow/perk_codes.py;
the codes are drawn by glow/perks.py (BE-09) when a fan unlocks a festival perk.

    GET  /api/staff/perks/{code}         -> 200 Check; 404 invalid_code; 429 too_many_checks; 401; 403 forbidden
    POST /api/staff/perks/{code}/redeem  -> 200 Check (status "used"); 409 already_used (+ "used_at", "used_by");
                                            409 demo_code; 404 invalid_code; 429 too_many_checks; 401; 403 forbidden

    Check = {"code": "K7Q29MZD", "perk": {"perk_id", "title", "festival"}, "status": "valid" | "used" | "demo",
             "used_at": "2026-12-12T21:04:00Z" | null, "used_by": {"display_name"} | null}

Staff only: a fan gets 403. Codes are case-insensitive, and spaces and dashes are ignored ("k7q2-9mzd"). Every call
counts as one check, even one with a malformed code: at most 30 a minute per staff member (table perk_code_checks,
kept for one minute), so codes cannot be guessed by trying. A redeem runs inside BEGIN IMMEDIATE, so of two redeems
of one code at the same moment exactly one succeeds and the other gets 409 already_used. `used_by` is a display name,
never an email address. The redeem's log line names the perk and the staff member's id, not the code (the server's
access log does show the path).
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends

from glow import auth, auth_api, db, perk_codes, perks
from glow.perk_codes import PerkCode

router = APIRouter()
logger = logging.getLogger("glow.perk_codes_api")

LOOKUP = ("SELECT up.code, up.perk_id, up.demo, up.used_at, s.display_name AS used_by_name"
          " FROM user_perks up LEFT JOIN users s ON s.id = up.used_by WHERE up.code = ?")


def _count_check(staff_id: str, now: datetime) -> None:
    """Count one check for this staff member, or 429 too_many_checks when 30 were made in the last minute (a refused
    check is not counted). Checks older than the minute are forgotten."""
    cutoff = auth.iso(now - timedelta(seconds=perk_codes.CHECK_WINDOW_S))
    with db.transaction() as conn:
        conn.execute("DELETE FROM perk_code_checks WHERE at <= ?", (cutoff,))
        recent = [auth.parse_iso(row["at"]) for row in
                  conn.execute("SELECT at FROM perk_code_checks WHERE staff_id = ?", (staff_id,))]
        perk_codes.require_check_allowed(recent, now)
        conn.execute("INSERT INTO perk_code_checks (staff_id, at) VALUES (?, ?)", (staff_id, auth.iso(now)))


def _find(conn, typed: str) -> PerkCode:
    """The fan's perk with this code. 404 invalid_code for a code that cannot exist, that no fan has, or whose perk is
    no longer in the catalogue (staff could not tell what to give)."""
    row = conn.execute(LOOKUP, (perk_codes.normalize_code(typed),)).fetchone()
    perk = perks.by_id().get(row["perk_id"]) if row else None
    if perk is None:
        raise perk_codes.invalid_code()
    return PerkCode(code=row["code"], perk_id=perk.id, title=perk.title, festival=perk.festival,
                    demo=bool(row["demo"]), used_at=row["used_at"], used_by_name=row["used_by_name"])


@router.get("/api/staff/perks/{code}")
def check_code(code: str, staff: dict = Depends(auth_api.require_staff)) -> dict:
    """Which perk the code gives and whether it can be given now: valid, already used (when, by whom) or DEMO."""
    _count_check(staff["id"], auth.utc_now())
    return perk_codes.check_body(_find(db.connect(), code))


@router.post("/api/staff/perks/{code}/redeem")
def redeem_code(code: str, staff: dict = Depends(auth_api.require_staff)) -> dict:
    """Mark the code used, now, by this staff member: once. Read and written under one write lock, so a second
    redeem of the same code waits and then sees it used."""
    now = auth.utc_now()
    _count_check(staff["id"], now)
    with db.transaction() as conn:
        used = perk_codes.redeem(_find(conn, code), at=now, by_name=staff["display_name"])
        conn.execute("UPDATE user_perks SET used_at = ?, used_by = ? WHERE code = ?",
                     (used.used_at, staff["id"], used.code))
    logger.info("perk %s redeemed by staff %s", used.perk_id, staff["id"])
    return perk_codes.check_body(used)
