"""Post stats (BE-07, US-05; BE-16): the endpoints. The providers, the snapshots and the refresh job are in glow/stats.py.

    GET  /api/posts/{post_id}/stats                -> 200 Stats; 404 not_found
    POST /api/posts/{post_id}/refresh              -> 200 Stats, after fetching now; 404 not_found;
                                                      429 refresh_too_soon (+ retry_after_s, Retry-After): once a minute
    GET  /api/clips/{id}/posts/{post_id}/stats     BE-07's paths, kept as aliases: the same answers, for the post of
    POST /api/clips/{id}/posts/{post_id}/refresh   that clip only
    GET  /api/me/stats                             -> 200 {"posts", "views", "likes", "comments", "shares", "simulated"}

    Stats = {"source": "tiktok" | "simulated" | null,
             "latest": {"fetched_at", "views", "likes", "comments", "shares", "source"} | null,
             "history": [the same, at most 200, oldest first], "last_error": string | null,
             "next_refresh_at": time | null}

The per-post paths serve every post GLOW follows for the fan: of a GLOW clip or made without GLOW (BE-16). Every
endpoint needs sign-in (401 not_signed_in). Another user's post, or (on the clip paths) a post of another clip, answers
404 not_found, like one that does not exist. Simulated numbers always say so: `source` on every snapshot, `simulated`
on the totals. The totals count posts of GLOW clips only.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from glow import auth_api, stats
from glow.auth import utc_now
from glow.errors import ApiError

router = APIRouter()


def _find_post(post_id: str, user: dict, clip_id: str | None = None) -> dict:
    post = stats.get_post(clip_id, post_id, user["id"])
    if post is None:
        raise ApiError(404, "not_found", f"no post '{post_id}'" + (f" on clip '{clip_id}'" if clip_id else ""))
    return post


def _refresh(post_id: str, user: dict, clip_id: str | None = None) -> dict:
    """"Reîmprospătează": fetch the numbers now, at most once a minute per post (US-05 AC4). A post that is gone or has
    no provider is answered as it is, without fetching."""
    post = _find_post(post_id, user, clip_id)
    now = utc_now()
    if post["status"] == "active" and stats.source_of(post) is not None:
        wait = stats.claim_manual_refresh(post["id"], now)
        if wait:
            raise ApiError(429, "refresh_too_soon", f"this post was refreshed less than a minute ago: try again in "
                           f"{wait} s", retry_after_s=wait, headers={"Retry-After": str(wait)})
        stats.save(stats.fetch_all([post], now), now)
        post = _find_post(post_id, user, clip_id)
    return stats.stats_body(post, now)


@router.get("/api/posts/{post_id}/stats")
def post_stats(post_id: str, user: dict = Depends(auth_api.current_user)) -> dict:
    """A followed post's latest numbers, their history and when they refresh next (with or without GLOW)."""
    return stats.stats_body(_find_post(post_id, user), utc_now())


@router.post("/api/posts/{post_id}/refresh")
def refresh_post(post_id: str, user: dict = Depends(auth_api.current_user)) -> dict:
    """Refresh a followed post's numbers now (see _refresh)."""
    return _refresh(post_id, user)


@router.get("/api/clips/{clip_id}/posts/{post_id}/stats")
def clip_post_stats(clip_id: str, post_id: str, user: dict = Depends(auth_api.current_user)) -> dict:
    """BE-07's path, an alias of GET /api/posts/{post_id}/stats for the post of this clip."""
    return stats.stats_body(_find_post(post_id, user, clip_id), utc_now())


@router.post("/api/clips/{clip_id}/posts/{post_id}/refresh")
def refresh_clip_post(clip_id: str, post_id: str, user: dict = Depends(auth_api.current_user)) -> dict:
    """BE-07's path, an alias of POST /api/posts/{post_id}/refresh for the post of this clip."""
    return _refresh(post_id, user, clip_id)


@router.get("/api/me/stats")
def my_stats(user: dict = Depends(auth_api.current_user)) -> dict:
    """The totals of "Clipurile mele": the user's linked posts and the sum of their latest numbers."""
    return stats.totals(user["id"])
