"""The terms endpoints (BE-20, US-17) and the upload guard.

    GET  /api/terms          (anyone)   -> 200 {"version", "title", "summary", "text_md", "draft"}
    POST /api/terms/accept   {"version"} -> 204; 409 not_current_version; 401 not_signed_in

Sign-up accepts the current terms in the same call (glow/auth_api.py), and every User carries
"terms": {"current_version", "accepted_version"}, so the app knows when to show a new version.

Upload guard: every upload route gets `dependencies=[Depends(terms_api.require_terms)]`: today `POST /api/runs`, and
`POST /api/groups/{id}/clips` when BE-11 adds it. A signed-in fan who has not accepted the current version gets 403
terms_not_accepted before the upload is read.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Request, Response

from glow import auth, auth_api, terms
from glow.errors import ApiError

router = APIRouter()
logger = logging.getLogger("uvicorn.error").getChild("glow.terms")


@router.get("/api/terms")
def current_terms() -> dict:
    """The current version of the terms, full text included. No sign-in needed: the terms page is always reachable."""
    return terms.public(terms.current())


@router.post("/api/terms/accept", status_code=204)
def accept_terms(user: dict = Depends(auth_api.current_user), body: dict = Depends(auth_api.json_object)) -> Response:
    """The signed-in user accepts the current version. Accepting it again is fine (the first time is kept)."""
    version = body.get("version")
    if not terms.is_current(version):
        raise ApiError(409, "not_current_version", "this is not the current version of the terms")
    terms.accept(user["id"], version)
    logger.info("terms %s accepted by %s", version, user["id"])
    return Response(status_code=204)


def require_terms(request: Request) -> None:
    """Upload guard (US-17): 403 terms_not_accepted when a signed-in fan's newest accepted version is not the current
    one. Staff are not asked: the team makes their accounts and they do not upload fan clips.

    Uploads without a valid session pass as before: until runs have owners (BE-03/BE-04), the demo upload works
    signed out. As a route dependency it runs before the endpoint reads the body."""
    if not request.cookies.get(auth.SESSION_COOKIE):
        return
    try:
        user = auth_api.current_user(request)
    except ApiError:
        return                                      # expired or unknown session: treated as signed out
    if user["role"] == "fan" and terms.accepted_version(user["id"]) != terms.current().version:
        raise ApiError(403, "terms_not_accepted", "accept the current terms before uploading")
