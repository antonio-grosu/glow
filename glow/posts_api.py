"""The TikTok posts GLOW follows, with their stats: posts of GLOW clips (BE-06, US-04) and festival TikToks the fan
posted without GLOW (BE-16, US-13). The link checks (URL, TikTok's hosts, short links, oEmbed, the video's page) are in
glow/posts.py, the stats in glow/stats.py. GLOW never posts (Q6). Both kinds live in the clip_posts table.

    POST   /api/clips/{id}/posts            {"url": "<pasted text with a TikTok link>"}  -> 201 Post
             400 not_a_tiktok_video; 404 not_found; 409 clip_not_finished; 409 already_linked;
             422 tiktok_video_unavailable; 504 tiktok_unreachable
    DELETE /api/clips/{id}/posts/{post_id}  -> 204; 404 not_found (also: not the fan who linked it, BE-13)

    POST   /api/posts  {"url": "<pasted text>", "festival": "beachplease"}  -> 201 Post, origin "external", clip_id null
             400 not_a_tiktok_video; 400 unknown_festival; 409 already_tracked; 409 external_post_limit (50 per fan);
             422 tiktok_video_unavailable; 504 tiktok_unreachable
    GET    /api/posts?origin=glow|external|all&limit=20&before=<cursor>
             -> 200 {"posts": [Post + {"latest": snapshot | null, "source"}], "next": cursor | null}, newest first
    DELETE /api/posts/{post_id}             -> 204 (posts made without GLOW); 404 not_found; 409 use_clip_unlink

    Post = {"id", "clip_id", "origin": "glow" | "external", "festival", "platform": "tiktok", "url", "video_id",
            "author_name", "title", "thumbnail_url", "checked": true, "verified": false, "status": "active",
            "linked_at"}

`checked`: the video's own page confirmed it exists (glow/posts.py page_check). A page GLOW cannot read still links the
post, with checked false. Perks count only checked or verified posts of GLOW clips (BE-09): a post made without GLOW is
for analysis only and never counts (team decision Q15).

GET /api/clips and GET /api/clips/{id} carry each clip's posts (clip_posts_of, glow/clips_api.py). Every endpoint needs
a session (401 not_signed_in); another user's clip or post answers 404 not_found. Nothing is saved unless every check
passed. A video is followed once, whatever its origin (UNIQUE(platform, video_id)): linking a video already followed
is 409 already_linked on a clip and 409 already_tracked without one. 409 already_linked also means the clip already has
a TikTok post (unlink it first). A link does not prove the fan owns the post: `verified` stays false until US-06 (BE-08)
confirms it. The per-post stats endpoints are in glow/stats_api.py, the staff comparison in glow/origin_insights_api.py.
"""
from __future__ import annotations

import logging
import secrets
import sqlite3
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response

from glow import auth, auth_api, crew_runs, db, festivals, perks, posts, stats, tiktok
from glow.errors import ApiError

router = APIRouter()
logger = logging.getLogger("uvicorn.error").getChild("glow.posts")

PLATFORM = "tiktok"
POST_FIELDS = ("id", "clip_id", "origin", "festival", "platform", "url", "video_id", "author_name", "title",
               "thumbnail_url", "checked", "verified", "status", "linked_at")
EXTERNAL_POST_LIMIT = 50   # posts made without GLOW one fan can follow (A14)


def new_post_id() -> str:
    """A short random post id such as "p_4k9x2m"."""
    return "p_" + "".join(secrets.choice(auth.USER_ID_CHARS) for _ in range(6))


def public_post(row: dict) -> dict:
    """The Post of the API: only the contract's fields, `checked` and `verified` as bools, and `demo_verified`: shown as
    "verificat · DEMO" while the fan has BE-08's demo connection. `verified`, which GLOW trusts, never changes for it."""
    verified = bool(row["verified"])
    return {**{field: row[field] for field in POST_FIELDS}, "checked": bool(row["checked"]), "verified": verified,
            "demo_verified": not verified and tiktok.demo_connected(row["user_id"])}


def new_row(video: posts.TikTokVideo, user_id: str, festival: str, clip_id: str | None = None) -> dict:
    """The clip_posts row of a checked TikTok video: a post of a GLOW clip (clip_id given) or one made without GLOW."""
    return {"id": new_post_id(), "clip_id": clip_id, "origin": "glow" if clip_id else "external", "festival": festival,
            "user_id": user_id, "platform": PLATFORM, "url": video.url, "video_id": video.video_id,
            "author_name": video.author_name, "author_url": video.author_url, "title": video.title,
            "thumbnail_url": video.thumbnail_url, "checked": int(video.checked), "verified": 0, "status": "active",
            "linked_at": auth.iso(auth.utc_now())}


def insert_row(conn, row: dict) -> None:
    """Write a new_row() into clip_posts. Its UNIQUE constraints raise sqlite3.IntegrityError (_followed_already)."""
    conn.execute(f"INSERT INTO clip_posts ({', '.join(row)}) VALUES ({', '.join(':' + column for column in row)})", row)


def _followed_already(error: sqlite3.IntegrityError) -> bool:
    """The insert failed because this TikTok video is already followed, as a GLOW post or without GLOW."""
    return "clip_posts.platform, clip_posts.video_id" in str(error)


def _video_linked_already(video_id: str) -> ApiError:
    """409 already_linked for a clip's link: the video shows a clip already, or it is followed without GLOW (to move it
    to the clip, the fan stops following it first: there is no "move" in v1)."""
    row = db.connect().execute("SELECT origin FROM clip_posts WHERE platform = ? AND video_id = ?",
                               (PLATFORM, video_id)).fetchone()
    if row and row["origin"] == "external":
        return ApiError(409, "already_linked", "this TikTok video is followed without GLOW: stop following it, then "
                        "link it to the clip")
    return ApiError(409, "already_linked", "this TikTok video is already linked to a clip")


def clip_posts_of(clip_id: str) -> list[dict]:
    """The posts linked to a clip (at most one per platform), as Posts."""
    rows = db.connect().execute("SELECT * FROM clip_posts WHERE clip_id = ? ORDER BY linked_at", (clip_id,))
    return [public_post(row) for row in rows]


def _owned_clip(clip_id: str, user: dict) -> dict:
    clip = crew_runs.mine(clip_id, user["id"])    # BE-13: a crew edit is every current member's; never staff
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

    row = new_row(video, user["id"], clip["festival"], clip_id)
    try:
        with db.transaction() as conn:
            insert_row(conn, row)
    except sqlite3.IntegrityError as error:
        if _followed_already(error):
            raise _video_linked_already(video.video_id) from None
        if "clip_posts.clip_id, clip_posts.platform" in str(error):
            raise _clip_has_post(clip_id) from None
        raise
    logger.info("post %s (TikTok video %s) linked to clip %s by %s", row["id"], video.video_id, clip_id, user["id"])
    stats.refresh_post(row["id"])   # BE-07: the first stats snapshot right away (US-05 AC5); never raises
    perks.hook(user["id"], "link")  # BE-09: first_post (and views) perks; never raises
    return public_post(row)


@router.delete("/api/clips/{clip_id}/posts/{post_id}", status_code=204)
def unlink_post(clip_id: str, post_id: str, user: dict = Depends(auth_api.current_user)) -> Response:
    """Unlink a post from the fan's clip: the row is deleted, so its card disappears and its stats stop. Only the fan
    who linked it (BE-13: on a crew edit, not the other members; still them after they left the crew)."""
    with db.transaction() as conn:
        deleted = conn.execute("DELETE FROM clip_posts WHERE id = ? AND clip_id = ? AND user_id = ?",
                               (post_id, clip_id, user["id"])).rowcount
    if not deleted:
        _owned_clip(clip_id, user)                  # 404 "no clip" for a fan who cannot act on it at all
        raise ApiError(404, "not_found", f"no post '{post_id}' on clip '{clip_id}'")
    logger.info("post %s unlinked from clip %s by %s", post_id, clip_id, user["id"])
    return Response(status_code=204)


# --- BE-16: TikToks the fan posted without GLOW, and every followed post ---------------------------------------------

def _festival_of(body: dict) -> str:
    """The festival the fan picked for a post made without GLOW: required, an id of glow/festivals.py."""
    festival = body.get("festival")
    if not isinstance(festival, str) or not festival:
        raise ApiError(400, "unknown_festival", f"pick the video's festival: one of {', '.join(festivals.BY_ID)}")
    return festivals.get(festival).id                                                   # 400 unknown_festival


def _external_posts(conn, user_id: str) -> int:
    return conn.execute("SELECT COUNT(*) AS n FROM clip_posts WHERE user_id = ? AND origin = 'external'",
                        (user_id,)).fetchone()["n"]


def _external_post_limit() -> ApiError:
    return ApiError(409, "external_post_limit", f"you follow {EXTERNAL_POST_LIMIT} TikToks made without GLOW, the "
                    "most GLOW follows: stop following one first")


@router.post("/api/posts", status_code=201)
def follow_post(user: dict = Depends(auth_api.current_user), body: dict = Depends(auth_api.json_object)) -> dict:
    """Follow a festival TikTok the fan posted without GLOW: the same checks as a clip's link (BE-06) and the same
    stats (its first snapshot now), but no clip, and it never counts for perks. The festival and the limit of 50 are
    checked before TikTok is asked; the limit again, with the UNIQUE constraint, under the write lock."""
    festival = _festival_of(body)
    if _external_posts(db.connect(), user["id"]) >= EXTERNAL_POST_LIMIT:
        raise _external_post_limit()

    video = posts.check_link(body.get("url"))

    row = new_row(video, user["id"], festival)
    try:
        with db.transaction() as conn:
            if _external_posts(conn, user["id"]) >= EXTERNAL_POST_LIMIT:
                raise _external_post_limit()
            insert_row(conn, row)
    except sqlite3.IntegrityError as error:
        if _followed_already(error):
            raise ApiError(409, "already_tracked", "this TikTok video is already followed in GLOW") from None
        raise
    logger.info("post %s (TikTok video %s, %s) followed without GLOW by %s", row["id"], video.video_id, festival,
                user["id"])
    stats.refresh_post(row["id"])   # BE-07: the first stats snapshot right away, as for a clip's post
    return public_post(row)


def posts_page(user_id: str, origin: str, limit: int, before: str | None = None) -> tuple[list[dict], str | None]:
    """The user's followed posts of this origin ("all" for both), newest first, `limit` of them, after the post whose
    id is `before`; each with its latest snapshot (or None). And the next page's cursor (the last post's id), or None
    on the last page. A cursor that is not one of the user's posts gives an empty page, as for clips."""
    rows = db.connect().execute(
        "SELECT p.*, s.fetched_at AS s_fetched_at, s.views AS s_views, s.likes AS s_likes, s.comments AS s_comments,"
        " s.shares AS s_shares, s.source AS s_source FROM clip_posts p"
        " LEFT JOIN post_stats s ON s.post_id = p.id"
        " AND s.fetched_at = (SELECT MAX(fetched_at) FROM post_stats WHERE post_id = p.id)"
        " WHERE p.user_id = :user AND (:origin = 'all' OR p.origin = :origin) AND (:before IS NULL OR"
        " (p.linked_at, p.id) < (SELECT linked_at, id FROM clip_posts WHERE id = :before AND user_id = :user))"
        " ORDER BY p.linked_at DESC, p.id DESC LIMIT :limit",
        {"user": user_id, "origin": origin, "before": before, "limit": limit + 1}).fetchall()
    found = rows[:limit]
    return found, found[-1]["id"] if len(rows) > limit else None


def listed_post(row: dict) -> dict:
    """A Post of GET /api/posts: the Post, its latest snapshot (as in BE-07's stats, with its source) and `source`, the
    latest snapshot's, else the provider's that will make the first one (null: no stats)."""
    latest = None
    if row["s_fetched_at"] is not None:
        latest = {key: row[f"s_{key}"] for key in ("fetched_at", "views", "likes", "comments", "shares", "source")}
    return {**public_post(row), "latest": latest, "source": latest["source"] if latest else stats.source_of(row)}


@router.get("/api/posts")
def list_posts(origin: Literal["glow", "external", "all"] = "all", limit: int = Query(20, ge=1, le=50),
               before: str | None = None, user: dict = Depends(auth_api.current_user)) -> dict:
    """The posts GLOW follows for the fan: of GLOW clips, made without GLOW, or both, with their latest numbers."""
    found, next_cursor = posts_page(user["id"], origin, limit, before)
    return {"posts": [listed_post(row) for row in found], "next": next_cursor}


@router.delete("/api/posts/{post_id}", status_code=204)
def unfollow_post(post_id: str, user: dict = Depends(auth_api.current_user)) -> Response:
    """"Nu mai urmări": stop following a post made without GLOW; the row and its snapshots are deleted. A post of a
    GLOW clip is unlinked from its clip instead (BE-06): 409 use_clip_unlink."""
    with db.transaction() as conn:
        post = conn.execute("SELECT origin, clip_id FROM clip_posts WHERE id = ? AND user_id = ?",
                            (post_id, user["id"])).fetchone()
        if post is None:
            raise ApiError(404, "not_found", f"no post '{post_id}'")
        if post["origin"] != "external":
            raise ApiError(409, "use_clip_unlink", f"post '{post_id}' shows a GLOW clip: unlink it from the clip, "
                           f"DELETE /api/clips/{post['clip_id']}/posts/{post_id}", clip_id=post["clip_id"])
        conn.execute("DELETE FROM clip_posts WHERE id = ?", (post_id,))
    logger.info("post %s (made without GLOW) unfollowed by %s", post_id, user["id"])
    return Response(status_code=204)
