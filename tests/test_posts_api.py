"""Linking a TikTok post to a clip through the API (glow/posts_api.py, BE-06, US-04): every status of the contract,
ownership, a clip that is not finished, a video already linked by anyone, unlinking, and posts in the clip responses.
No network: TikTok is the fake of tests/test_posts.py."""
import pytest

from glow import clips, db, posts
from tests.conftest import sign_up_fan
from tests.test_api import finished_clip, owned, upload  # noqa: F401  (owned is a fixture)
from tests.test_posts import (BARE_OEMBED, CANONICAL, FOUND_PAGE, MISSING_PAGE, OEMBED_ANSWER, OEMBED_OF_CANONICAL,
                              SHORT, VIDEO_ID, FakeTikTok, ok_json)
from glow.posts import Reply

POST_KEYS = {"id", "clip_id", "origin", "festival", "platform", "url", "video_id", "author_name", "title",
             "thumbnail_url", "checked", "verified", "status", "linked_at", "demo_verified"}
OTHER_VIDEO = "https://www.tiktok.com/@ana.pop/video/7399999999999999999"


@pytest.fixture
def tiktok(monkeypatch):
    """TikTok answers oEmbed and the page for CANONICAL and resolves SHORT to it; tests change answers. Replaces the
    real fetcher."""
    fake = FakeTikTok({OEMBED_OF_CANONICAL: ok_json(OEMBED_ANSWER), CANONICAL: FOUND_PAGE,
                       SHORT: Reply(301, f"{CANONICAL}?_r=1")})
    monkeypatch.setattr(posts, "urllib_get", fake)
    return fake


def link(client, clip_id: str, text: str):
    return client.post(f"/api/clips/{clip_id}/posts", json={"url": text})


def saved_posts() -> list[dict]:
    return db.connect().execute("SELECT * FROM clip_posts").fetchall()


def test_a_desktop_link_is_linked_and_shown_on_the_clip(owned, monkeypatch, tiktok):
    clip_id = finished_clip(owned, monkeypatch)
    r = link(owned, clip_id, f"{CANONICAL}?is_from_webapp=1&sender_device=pc")
    assert r.status_code == 201, r.text
    post = r.json()
    assert set(post) == POST_KEYS
    assert post["id"].startswith("p_") and post["linked_at"].endswith("Z")
    assert {k: v for k, v in post.items() if k not in ("id", "linked_at")} == {
        "clip_id": clip_id, "origin": "glow", "festival": clips.get(clip_id)["festival"],
        "platform": "tiktok", "url": CANONICAL, "video_id": VIDEO_ID, "author_name": "Ana Pop",
        "title": OEMBED_ANSWER["title"], "thumbnail_url": OEMBED_ANSWER["thumbnail_url"], "checked": True,
        "verified": False, "status": "active", "demo_verified": False}
    row, = saved_posts()
    assert (row["clip_id"], row["user_id"], row["author_url"]) == (clip_id, clips.get(clip_id)["user_id"],
                                                                   "https://www.tiktok.com/@ana.pop")
    assert owned.get(f"/api/clips/{clip_id}").json()["posts"] == [post]
    assert owned.get("/api/clips").json()["clips"][0]["posts"] == [post]
    assert row["checked"] == 1
    assert tiktok.urls == [OEMBED_OF_CANONICAL, CANONICAL]


def test_a_share_text_with_a_short_link_is_resolved_then_linked(owned, monkeypatch, tiktok):
    clip_id = finished_clip(owned, monkeypatch)
    r = link(owned, clip_id, f"Uite ce am filmat la Beach, Please! 🔥 {SHORT} #beachplease")
    assert (r.status_code, r.json()["url"]) == (201, CANONICAL)
    assert tiktok.urls == [SHORT, OEMBED_OF_CANONICAL, CANONICAL]


def test_a_clip_without_posts_has_an_empty_list(owned, monkeypatch, tiktok):
    clip_id = finished_clip(owned, monkeypatch)
    assert owned.get(f"/api/clips/{clip_id}").json()["posts"] == []


@pytest.mark.parametrize("body", [
    {"url": "Am postat, e pe contul meu"}, {"url": "https://www.instagram.com/reel/C0abc/"},
    {"url": "https://www.tiktok.com/@ana.pop"}, {"url": f"https://tiktok.com@evil.com/@ana.pop/video/{VIDEO_ID}"},
    {"url": None}, {"url": 123}, {},
])
def test_not_a_tiktok_video_is_400_and_nothing_is_fetched_or_saved(owned, monkeypatch, tiktok, body):
    clip_id = finished_clip(owned, monkeypatch)
    r = owned.post(f"/api/clips/{clip_id}/posts", json=body)
    assert (r.status_code, r.json()["code"]) == (400, "not_a_tiktok_video")
    assert tiktok.calls == [] and saved_posts() == []


def test_a_body_that_is_not_json_is_400_invalid_request(owned, monkeypatch, tiktok):
    clip_id = finished_clip(owned, monkeypatch)
    r = owned.post(f"/api/clips/{clip_id}/posts", content=CANONICAL, headers={"Content-Type": "text/plain"})
    assert (r.status_code, r.json()["code"]) == (400, "invalid_request")


def test_linking_needs_sign_in(owned, monkeypatch, tiktok):
    clip_id = finished_clip(owned, monkeypatch)
    owned.post("/api/auth/logout")
    assert link(owned, clip_id, CANONICAL).json()["code"] == "not_signed_in"
    assert owned.delete(f"/api/clips/{clip_id}/posts/p_abcdef").status_code == 401
    assert tiktok.calls == []


def test_an_unknown_or_another_users_clip_is_404(owned, monkeypatch, tiktok):
    clip_id = finished_clip(owned, monkeypatch)
    assert link(owned, "c_nothere", CANONICAL).json() == {"detail": "no clip 'c_nothere'", "code": "not_found"}
    sign_up_fan(owned, "bogdan@yahoo.com")
    r = link(owned, clip_id, CANONICAL)
    assert (r.status_code, r.json()) == (404, {"detail": f"no clip '{clip_id}'", "code": "not_found"})
    assert tiktok.calls == [] and saved_posts() == []


def test_a_clip_that_is_not_finished_is_409(owned, tiktok):
    clip_id = upload(owned).json()["id"]                         # queued, never processed
    r = link(owned, clip_id, CANONICAL)
    assert (r.status_code, r.json()["code"]) == (409, "clip_not_finished")
    assert tiktok.calls == [] and saved_posts() == []


def test_a_video_already_linked_by_anyone_is_409(owned, monkeypatch, tiktok):
    first = finished_clip(owned, monkeypatch)
    assert link(owned, first, CANONICAL).status_code == 201
    sign_up_fan(owned, "bogdan@yahoo.com")                       # another fan pastes the same video
    second = finished_clip(owned, monkeypatch)
    r = link(owned, second, SHORT)
    assert (r.status_code, r.json()) == (409, {"detail": "this TikTok video is already linked to a clip",
                                               "code": "already_linked"})
    assert len(saved_posts()) == 1 and owned.get(f"/api/clips/{second}").json()["posts"] == []


def test_a_clip_that_already_has_a_post_is_409_without_asking_tiktok(owned, monkeypatch, tiktok):
    clip_id = finished_clip(owned, monkeypatch)
    assert link(owned, clip_id, CANONICAL).status_code == 201
    asked = len(tiktok.calls)
    r = link(owned, clip_id, OTHER_VIDEO)
    assert (r.status_code, r.json()["code"]) == (409, "already_linked")
    assert "unlink it first" in r.json()["detail"]
    assert len(tiktok.calls) == asked and len(saved_posts()) == 1


@pytest.mark.parametrize("answer, status, code", [
    (Reply(400, None, b'{"code":400,"message":"Something went wrong"}'), 422, "tiktok_video_unavailable"),
    (Reply(404), 422, "tiktok_video_unavailable"),
    (Reply(503), 504, "tiktok_unreachable"),
    (TimeoutError("timed out"), 504, "tiktok_unreachable"),
])
def test_tiktok_saying_no_or_not_answering_saves_nothing(owned, monkeypatch, tiktok, answer, status, code):
    tiktok.answers[OEMBED_OF_CANONICAL] = answer
    clip_id = finished_clip(owned, monkeypatch)
    r = link(owned, clip_id, CANONICAL)
    assert (r.status_code, r.json()["code"]) == (status, code)
    assert saved_posts() == []


def test_a_video_whose_page_says_it_does_not_exist_is_422(owned, monkeypatch, tiktok):
    tiktok.answers.update({OEMBED_OF_CANONICAL: ok_json(BARE_OEMBED), CANONICAL: MISSING_PAGE})
    clip_id = finished_clip(owned, monkeypatch)
    r = link(owned, clip_id, CANONICAL)
    assert (r.status_code, r.json()["code"]) == (422, "tiktok_video_unavailable")
    assert saved_posts() == []


def test_a_page_glow_cannot_read_links_the_post_unchecked(owned, monkeypatch, tiktok):
    tiktok.answers.update({OEMBED_OF_CANONICAL: ok_json(BARE_OEMBED), CANONICAL: TimeoutError("timed out")})
    clip_id = finished_clip(owned, monkeypatch)
    r = link(owned, clip_id, CANONICAL)
    assert (r.status_code, r.json()["checked"], r.json()["author_name"]) == (201, False, "")
    assert saved_posts()[0]["checked"] == 0


def test_with_todays_bare_oembed_the_post_takes_its_author_from_the_page(owned, monkeypatch, tiktok):
    tiktok.answers[OEMBED_OF_CANONICAL] = ok_json(BARE_OEMBED)
    clip_id = finished_clip(owned, monkeypatch)
    post = link(owned, clip_id, CANONICAL).json()
    assert (post["checked"], post["author_name"], post["title"]) == (
        True, "ana.pop", "POV: refrenul cu tot Costineștiul #beachplease")


def test_unlink_deletes_the_post_and_the_video_can_be_linked_again(owned, monkeypatch, tiktok):
    clip_id = finished_clip(owned, monkeypatch)
    post_id = link(owned, clip_id, CANONICAL).json()["id"]
    r = owned.delete(f"/api/clips/{clip_id}/posts/{post_id}")
    assert (r.status_code, r.content) == (204, b"")
    assert saved_posts() == [] and owned.get(f"/api/clips/{clip_id}").json()["posts"] == []
    assert owned.delete(f"/api/clips/{clip_id}/posts/{post_id}").json()["code"] == "not_found"   # already gone
    other = finished_clip(owned, monkeypatch)
    assert link(owned, other, CANONICAL).status_code == 201


def test_unlink_is_404_for_another_users_clip_or_a_post_of_another_clip(owned, monkeypatch, tiktok):
    clip_id = finished_clip(owned, monkeypatch)
    other_clip = finished_clip(owned, monkeypatch)
    post_id = link(owned, clip_id, CANONICAL).json()["id"]
    assert owned.delete(f"/api/clips/{other_clip}/posts/{post_id}").status_code == 404
    assert owned.delete(f"/api/clips/{clip_id}/posts/p_nothere").status_code == 404
    sign_up_fan(owned, "bogdan@yahoo.com")
    r = owned.delete(f"/api/clips/{clip_id}/posts/{post_id}")
    assert (r.status_code, r.json()) == (404, {"detail": f"no clip '{clip_id}'", "code": "not_found"})
    assert len(saved_posts()) == 1
