"""The fan's perks (BE-09, US-07): GET /api/me/perks. The rules, the catalogue and the database are glow/perks.py; the
badges are also in GET /api/me (glow/auth_api.py).

    GET /api/me/perks[?festival=<id>]   -> 200 {"unlocked": [Unlocked], "locked": [Locked]}; 401; 400 unknown_festival

    Unlocked = {"perk_id", "festival", "kind": "digital" | "festival", "effect": "badge" | "priority_lane" |
                "staff_pick_credit" | null, "title", "description", "code": "K7Q29MZD" | null, "demo": bool,
                "used_at": "2026-12-12T21:04:00Z" | null, "unlocked_at", "from_clip_id"}
    Locked   = {"perk_id", "festival", "kind", "title", "description", "rule": {"type", ...},
                "progress": {"current": 2, "target": 3, "unit": "nights" | "views"} | null}

Without `festival`, every festival's perks; with it, only that festival's (empty lists: "Perks în curând"). A DEMO perk
(placeholder, or simulated views) is shown with "demo": true and is never given at the festival. `used_at` is set once
staff redeem a festival perk's code (BE-19, glow/perk_codes_api.py): the app shows it as "folosit".
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from glow import auth_api, festivals, perks

router = APIRouter()


@router.get("/api/me/perks")
def my_perks(festival: str | None = None, user: dict = Depends(auth_api.current_user)) -> dict:
    """The signed-in fan's unlocked and locked perks, in catalogue order."""
    if festival is not None:
        festivals.get(festival)                          # 400 unknown_festival
    return perks.wallet(user["id"], festival)
