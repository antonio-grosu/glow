"""ECHO's staff endpoints: which kinds of edit perform (BE-14, US-11 "Ce funcționează"), and ECHO's edit settings
(BE-27, US-24): a proposal from those numbers, applied by a staff member, used by every edit started after.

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

    POST /api/staff/echo/proposals {"source": "real" | "simulated", "festival": <id> | null}   (staff only)
        -> 201 {"version", "params", "evidence": [{"setting", "value", "groups", "n", "vs_overall", "sentence"}],
                "simulated", "source", "festival"}
        409 not_enough_data (no setting has a group of >= 5 clips that beats the average clip; source=real today);
        400 bad_source; 400 unknown_festival (festival: null or left out = every festival); 401; 403 forbidden
    POST /api/staff/echo/proposals/{version}/apply   -> 200 {"active": version}; 404 not_found; 401; 403
    POST /api/staff/echo/revert [{"version": N}]     -> 200 {"active": previous}; 409 nothing_to_revert;
        409 version_not_active (+ "active": the version that is) when N is no longer active; 401; 403
    GET  /api/staff/echo/params   -> 200 {"active": {"version", "params", "evidence", "simulated", "label", "source",
                                                     "festival", "proposed_at", "applied_at", "applied_by"},
                                          "history": [{"version", "action", "at", "by", "simulated", "source",
                                                       "festival", "params"}]}

A proposal is stored as the next version but changes nothing until a staff member applies it: ECHO never applies
settings by itself. Version 0 is today's rules. Applying runs under BEGIN IMMEDIATE: of two applies at once the last one
wins, and the history (newest first) shows both, with who (display name, never an email) and when. Revert returns to
the version that was active before; the web app sends the version it shows as active, so two staff reverting at once
undo one version, not two (a revert without a body still works, as before). A proposal from the simulated dataset is "simulated": true, its sentences and the
run reports of the edits that use it say SIMULAT. The rules: glow/agents/echo.py (propose), glow/style_params.py.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from glow import auth, auth_api, db, style_params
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


@router.post("/api/staff/echo/proposals", status_code=201)
def propose(staff: dict = Depends(auth_api.require_staff), body: dict = Depends(auth_api.json_object)) -> dict:
    """ECHO's proposal from the insights of one source (and festival): stored as the next version, not applied."""
    source, festival = body.get("source"), body.get("festival")     # only null or no festival means every festival
    if source not in echo.SOURCES:
        raise ApiError(400, "bad_source", f"source must be 'real' or 'simulated', not {source!r}")
    if festival is not None and (not isinstance(festival, str) or festival not in echo.FESTIVALS):
        raise ApiError(400, "unknown_festival", f"unknown festival {festival!r}: use one of {', '.join(echo.FESTIVALS)}"
                                                " or null for every festival")
    try:
        proposal = echo.propose(echo.insights(echo.rows_for(source), source, festival))
    except echo.NotEnoughData as e:
        raise ApiError(409, "not_enough_data", f"not enough data to propose edit settings: {e}") from None
    with db.transaction() as conn:
        version = style_params.store_proposal(conn, proposal["params"], proposal["evidence"], proposal["simulated"],
                                              auth.utc_now(), proposal["source"], proposal["festival"])
    return {"version": version, **proposal}


@router.post("/api/staff/echo/proposals/{version}/apply")
def apply(version: int, staff: dict = Depends(auth_api.require_staff)) -> dict:
    """Make a version active for every edit started from now on (0: today's rules)."""
    with db.transaction() as conn:
        active = style_params.apply(conn, version, staff["id"], auth.utc_now())
    if active is None:
        raise ApiError(404, "not_found", f"no edit settings version {version}")
    return {"active": active}


async def optional_json(request: Request) -> dict:
    """An optional JSON body: none at all (no Content-Type, nothing sent) is {}; anything else is read as every JSON
    body is (auth_api.json_object: application/json only, at most 16 KB)."""
    if not request.headers.get("content-type") and request.headers.get("content-length", "0") in ("", "0"):
        return {}
    return await auth_api.json_object(request)


@router.post("/api/staff/echo/revert")
def revert(staff: dict = Depends(auth_api.require_staff), body: dict = Depends(optional_json)) -> dict:
    """Make the version that was active before the current one active again. {"version": N}: only if N is still the
    active version (409 version_not_active otherwise)."""
    version = body.get("version")
    if version is not None and (isinstance(version, bool) or not isinstance(version, int)):
        raise ApiError(400, "invalid_request", f"version must be a whole number, not {version!r}")
    try:
        with db.transaction() as conn:
            previous = style_params.revert(conn, staff["id"], auth.utc_now(), version)
    except style_params.NotActive as e:
        raise ApiError(409, "version_not_active", f"version {e.version} is no longer active: version {e.active} is",
                       active=e.active) from None
    if previous is None:
        raise ApiError(409, "nothing_to_revert", "today's rules (version 0) are active: there is nothing to revert")
    return {"active": previous}


@router.get("/api/staff/echo/params", dependencies=[Depends(auth_api.require_staff)])
def params() -> dict:
    """The active edit settings in full, and every apply and revert, newest first."""
    return style_params.overview(db.connect())
