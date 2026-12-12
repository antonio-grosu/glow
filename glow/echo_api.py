"""ECHO's staff endpoint (BE-14, US-11 "Ce funcționează"): which kinds of edit get the most views and shares.

    GET /api/staff/insights/edits?source=real|simulated&festival=<id>   (staff only)
        -> 200 {"source", "simulated", "festival", "n_clips", "min_n", "overall", "dimensions", "headline"}
        401 not_signed_in; 403 forbidden (a fan); 400 bad_source; 400 unknown_festival (detail lists the valid ids)

The numbers come from glow.agents.echo.insights (medians per group, low_sample, headline; no completion rate).
The headline is null unless a group with enough clips beats the average clip (vs_overall > 1); on a tie the first in
panel order wins. One festival's slice of the simulated data needs 20 clips in the headline group and 20 outside it.
- source=simulated (the default): the SIMULATED dataset data/echo_mock.csv, labelled "simulated": true.
- source=real: clips with a linked post whose latest snapshot comes from TikTok. GLOW has no clips or posts tables yet
  (BE-04, BE-06, BE-07), so today this is always the empty answer: n_clips 0, overall null, no dimensions, no
  headline, "simulated": false. Simulated rows never count as real.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from glow import auth_api
from glow.agents import echo
from glow.errors import ApiError

router = APIRouter()


@router.get("/api/staff/insights/edits", dependencies=[Depends(auth_api.require_staff)])
def edit_insights(source: str = "simulated", festival: str | None = None) -> dict:
    """Median views and shares per kind of edit, for all festivals or one (an empty festival means all)."""
    if source not in echo.SOURCES:
        raise ApiError(400, "bad_source", f"source must be 'real' or 'simulated', not '{source}'")
    festival = festival or None
    if festival is not None and festival not in echo.FESTIVALS:
        raise ApiError(400, "unknown_festival", f"unknown festival '{festival}': use one of {', '.join(echo.FESTIVALS)}")
    rows = echo.load_simulated() if source == "simulated" else []   # real rows: none until BE-04/06/07
    return echo.insights(rows, source, festival)
