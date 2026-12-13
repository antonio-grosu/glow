"""The staff comparison "Cu GLOW vs fără GLOW" (BE-16, US-13 AC7): do fans' TikToks made with GLOW reach more people
than the festival TikToks they posted without it?

    GET /api/staff/insights/origin?festival=<id>&source=real|simulated   (staff only)
        -> 200 {"source", "simulated", "festival", "min_n": 5,
                "groups": [{"origin": "glow", "n", "median_views", "median_shares", "low_sample"},
                           {"origin": "external", ...}],
                "vs_external": 1.8 | null}
        401 not_signed_in; 403 forbidden (a fan); 400 bad_source; 400 unknown_festival (detail lists the valid ids)

Each followed post (glow/posts_api.py) counts once, with its latest snapshot (glow/stats.py):
- source=real: posts whose latest snapshot comes from TikTok and that are verified on the fan's connected account
  (BE-08). Until TikTok connect exists there are none, so both groups are empty: "simulated": false.
- source=simulated (the default, as on ECHO's panel): posts whose latest snapshot is simulated, labelled
  "simulated": true. Simulated numbers never count as real, and real ones never as simulated.
- A post with no snapshot yet is left out. A post whose video was removed keeps its last numbers and counts.
- festival: one festival's posts (an empty value means every festival).

Medians are rounded half up, and vs_external (the GLOW group's median views / the other group's, to 2 decimals, half
up) is rounded as ECHO's vs_overall (glow/agents/echo.py), so the two cards of "Ce funcționează" agree. A group with
fewer than min_n posts is `low_sample` (greyed out); vs_external is null unless both groups have min_n posts and the
posts made without GLOW have views. Staff only ever see these aggregates, never a fan's posts (US-13).
"""
from __future__ import annotations

import math
import statistics
from collections.abc import Iterable
from fractions import Fraction

from fastapi import APIRouter, Depends

from glow import auth_api, db, festivals, users
from glow.errors import ApiError

router = APIRouter()

MIN_N = 5                              # posts a group needs before it is compared (US-13 AC7)
ORIGINS = ("glow", "external")         # the order of `groups`
SOURCES = {"real": "tiktok", "simulated": "simulated"}   # this endpoint's source -> the snapshots' source


def median(values: list[int]) -> int | None:
    """The median, rounded to a whole number (half up); None without values."""
    return math.floor(statistics.median(values) + 0.5) if values else None


def ratio(a: int, b: int) -> float:
    """a / b to 2 decimals, half up, with exact fractions (a ratio exactly on a half never depends on float error)."""
    return math.floor(Fraction(a * 100, b) + Fraction(1, 2)) / 100


def latest_numbers(source: str, festival: str | None = None) -> list[dict]:
    """Every followed post that counts for `source`, as {"origin", "views", "shares"} from its latest snapshot."""
    return db.connect().execute(
        "SELECT p.origin, s.views, s.shares FROM clip_posts p"
        " JOIN post_stats s ON s.post_id = p.id"
        " AND s.fetched_at = (SELECT MAX(fetched_at) FROM post_stats WHERE post_id = p.id)"
        " WHERE s.source = :snapshots AND (:snapshots = 'simulated' OR p.verified = 1)"
        " AND (:festival IS NULL OR p.festival = :festival)"
        f" AND {users.real_account('p.user_id')}",   # BE-31: the smoke test's accounts never count
        {"snapshots": SOURCES[source], "festival": festival}).fetchall()


def comparison(rows: Iterable[dict], source: str, festival: str | None = None, min_n: int = MIN_N) -> dict:
    """The endpoint's answer for these posts (no database: the maths alone)."""
    rows = list(rows)
    groups = []
    for origin in ORIGINS:
        members = [row for row in rows if row["origin"] == origin]
        groups.append({"origin": origin, "n": len(members), "median_views": median([r["views"] for r in members]),
                       "median_shares": median([r["shares"] for r in members]), "low_sample": len(members) < min_n})
    glow, external = groups
    comparable = not glow["low_sample"] and not external["low_sample"] and external["median_views"] > 0
    return {"source": source, "simulated": source == "simulated", "festival": festival, "min_n": min_n,
            "groups": groups,
            "vs_external": ratio(glow["median_views"], external["median_views"]) if comparable else None}


@router.get("/api/staff/insights/origin", dependencies=[Depends(auth_api.require_staff)])
def origin_insights(source: str = "simulated", festival: str | None = None) -> dict:
    """Median views and shares of the posts made with GLOW and without it, for one festival or all of them."""
    if source not in SOURCES:
        raise ApiError(400, "bad_source", f"source must be 'real' or 'simulated', not '{source}'")
    festival = festivals.get(festival).id if festival else None                      # 400 unknown_festival
    return comparison(latest_numbers(source, festival), source, festival)
