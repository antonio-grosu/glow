"""TikTok connect's endpoints (BE-08, US-06), for now the labelled DEMO stand-in of glow/tiktok.py.

    GET    /api/tiktok/connect    demo mode: the fan is connected to the demo account -> 302 /#/clips?tiktok=connected
                                  otherwise 503 tiktok_not_configured; 401 not_signed_in
    GET    /api/tiktok/callback   TikTok's return address. Nothing sends anyone there yet: whoever arrives goes back to
                                  the app with 302 /#/clips?tiktok=error&reason=token_exchange_failed
    DELETE /api/tiktok            204, also when nothing was connected; 401 not_signed_in

The real connect will send the fan to TikTok's consent screen instead, and TikTok back to
https://glow.grosu-development.com/api/tiktok/callback (docs/tiktok-app-setup.md). GET /api/me shows the connection
(glow/auth_api.py, tiktok.me_block).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from fastapi.responses import RedirectResponse

from glow import auth_api, tiktok
from glow.errors import ApiError

APP_CONNECTED = "/#/clips?tiktok=connected"
APP_TOKEN_EXCHANGE_FAILED = "/#/clips?tiktok=error&reason=token_exchange_failed"

router = APIRouter()


@router.get("/api/tiktok/connect")
def connect(user: dict = Depends(auth_api.current_user)) -> RedirectResponse:
    """"Conectează TikTok". In demo mode the fan is connected to the dummy account at once and sent back to the app."""
    if not tiktok.connect_demo(user["id"]):
        raise ApiError(503, "tiktok_not_configured", "TikTok connect is not set up on this server yet")
    return RedirectResponse(APP_CONNECTED, status_code=302)


@router.get("/api/tiktok/callback")
def callback() -> RedirectResponse:
    """Where TikTok will send the fan back. No token can be exchanged yet, so whatever arrives is the
    token_exchange_failed error, and nothing is stored."""
    return RedirectResponse(APP_TOKEN_EXCHANGE_FAILED, status_code=302)


@router.delete("/api/tiktok", status_code=204)
def disconnect(user: dict = Depends(auth_api.current_user)) -> Response:
    """"Deconectează TikTok": the fan's connection is forgotten. 204 also when there was none."""
    tiktok.disconnect(user["id"])
    return Response(status_code=204)
