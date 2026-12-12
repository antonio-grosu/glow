"""Linking the TikTok post a fan made with their GLOW clip (BE-06, US-04): the endpoints and the clip_posts table.
The link checks (URL, TikTok's hosts, short links, oEmbed) are in glow/posts.py. GLOW never posts (Q6).

    POST   /api/clips/{id}/posts            {"url": "<pasted text with a TikTok link>"}  -> 201 Post
             400 not_a_tiktok_video; 404 not_found; 409 clip_not_finished; 409 already_linked;
             422 tiktok_video_unavailable; 504 tiktok_unreachable
    DELETE /api/clips/{id}/posts/{post_id}  -> 204; 404 not_found

    Post = {"id", "platform": "tiktok", "url", "video_id", "author_name", "title", "thumbnail_url",
            "checked": true, "verified": false, "status": "active", "linked_at"}

`checked`: the video's own page confirmed it exists (glow/posts.py page_check). A page GLOW cannot read still links the
post, with checked false. Perks count only checked or verified posts (BE-09).

GET /api/clips and GET /api/clips/{id} carry each clip's posts (clip_posts_of, glow/clips_api.py). Both endpoints need
a session (401 not_signed_in); another user's clip answers 404 not_found. Nothing is saved unless every check passed.
409 already_linked: the clip already has a TikTok post (unlink it first), or this video is linked to a clip already.
A link does not prove the fan owns the post: `verified` stays false until US-06 (BE-08) confirms it.
"""
from __future__ import annotations

import logging
import secrets
import sqlite3

from fastapi import APIRouter, Depends, Response

from glow import auth, auth_api, clips, db, posts, stats
from glow.errors import ApiError

router = APIRouter()
logger = logging.getLogger("uvicorn.error").getChild("glow.posts")

PLATFORM = "tiktok"
POST_FIELDS = ("id", "platform", "url", "video_id", "author_name", "title", "thumbnail_url", "checked", "verified",
               "status", "linked_at")


def new_post_id() -> str:
    """A short random post id such as "p_4k9x2m"."""
    return "p_" + "".join(secrets.choice(auth.USER_ID_CHARS) for _ in range(6))


def public_post(row: dict) -> dict:
    """The Post of the API: only the contract's fields, `checked` and `verified` as bools."""
    return {**{field: row[field] for field in POST_FIELDS}, "checked": bool(row["checked"]),
            "verified": bool(row["verified"])}


def clip_posts_of(clip_id: str) -> list[dict]:
    """The posts linked to a clip (at most one per platform), as Posts."""
    rows = db.connect().execute("SELECT * FROM clip_posts WHERE clip_id = ? ORDER BY linked_at", (clip_id,))
    return [public_post(row) for row in rows]


def _owned_clip(clip_id: str, user: dict) -> dict:
    clip = clips.get_owned(clip_id, user["id"])
    if clip is None:
        raise ApiError(404, "not_found", f"no clip '{clip_id}'")
    return clip


def _clip_has_post(clip_id: str) -> ApiError:
    return ApiError(409, "already_linked", "this clip already has a TikTok post: unlink it first")


@router.post("/api/clips/{clip_id}/posts", status_code=201)
def link_post(clip_id: str, user: dict = Depends(auth_api.current_user),
              body: dict = Depends(auth_api.json_object)) -> dict:
    """Link the TikTok post the fan made with this clip. The checks that need no network come first; TikTok is asked
    outside any transaction (up to 5 s); the UNIQUE constraints settle two links arriving at the same time."""
    clip = _owned_clip(clip_id, user)
    if clip["status"] != "finished":
        raise ApiError(409, "clip_not_finished", f"clip '{clip_id}' is not finished yet")
    if clip_posts_of(clip_id):
        raise _clip_has_post(clip_id)

    video = posts.check_link(body.get("url"))

    row = {"id": new_post_id(), "clip_id": clip_id, "user_id": user["id"], "platform": PLATFORM, "url": video.url,
           "video_id": video.video_id, "author_name": video.author_name, "author_url": video.author_url,
           "title": video.title, "thumbnail_url": video.thumbnail_url, "checked": int(video.checked), "verified": 0,
           "status": "active",
           "linked_at": auth.iso(auth.utc_now())}
    try:
        with db.transaction() as conn:
            conn.execute("INSERT INTO clip_posts (id, clip_id, user_id, platform, url, video_id, author_name, author_url,"
                         " title, thumbnail_url, checked, verified, status, linked_at) VALUES (:id, :clip_id, :user_id,"
                         " :platform, :url, :video_id, :author_name, :author_url, :title, :thumbnail_url, :checked,"
                         " :verified, :status, :linked_at)", row)
    except sqlite3.IntegrityError as error:
        if "clip_posts.platform, clip_posts.video_id" in str(error):
            raise ApiError(409, "already_linked", "this TikTok video is already linked to a clip") from None
        if "clip_posts.clip_id, clip_posts.platform" in str(error):
            raise _clip_has_post(clip_id) from None
        raise
    logger.info("post %s (TikTok video %s) linked to clip %s by %s", row["id"], video.video_id, clip_id, user["id"])
    stats.refresh_post(row["id"])   # BE-07: the first stats snapshot right away (US-05 AC5); never raises
    return public_post(row)


@router.delete("/api/clips/{clip_id}/posts/{post_id}", status_code=204)
def unlink_post(clip_id: str, post_id: str, user: dict = Depends(auth_api.current_user)) -> Response:
    """Unlink a post from the fan's clip: the row is deleted, so its card disappears and its stats stop."""
    _owned_clip(clip_id, user)
    with db.transaction() as conn:
        deleted = conn.execute("DELETE FROM clip_posts WHERE id = ? AND clip_id = ?", (post_id, clip_id)).rowcount
    if not deleted:
        raise ApiError(404, "not_found", f"no post '{post_id}' on clip '{clip_id}'")
    logger.info("post %s unlinked from clip %s by %s", post_id, clip_id, user["id"])
    return Response(status_code=204)
