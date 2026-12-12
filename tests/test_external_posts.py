"""Following TikToks made without GLOW (BE-16, US-13): migration 011 on a database that already has posts, the
/api/posts endpoints (follow, list, stop following), a video followed once whatever its origin, the limit of 50, the
per-post stats endpoints and BE-07's clip paths as their aliases, the refresh job and both providers on these posts,
and the totals that leave them out. No network: TikTok is the fake of tests/test_posts.py, or posts.check_link is
replaced."""
import shutil
import sqlite3
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from glow import api, auth, db, posts, posts_api, stats
from glow.posts import Reply
from tests.conftest import sign_up_fan
from tests.test_posts import CANONICAL, FOUND_PAGE, MISSING_PAGE, OEMBED_ANSWER, OEMBED_OF_CANONICAL, SHORT, VIDEO_ID
from tests.test_posts import FakeTikTok, ok_json
from tests.test_stats_api import T0, add_clip, add_post, add_user, post_row, snapshots

POST_KEYS = {"id", "clip_id", "origin", "festival", "platform", "url", "video_id", "author_name", "title",
             "thumbnail_url", "checked", "verified", "status", "linked_at", "demo_verified"}
STATS_KEYS = {"source", "latest", "history", "last_error", "next_refresh_at", "demo_tiktok"}


@pytest.fixture(autouse=True)
def simulated(monkeypatch):
    """The simulated provider on (as in the demo), the default 15-minute interval."""
    monkeypatch.setenv("GLOW_STATS_SIMULATED", "1")
    monkeypatch.delenv("GLOW_STATS_REFRESH_S", raising=False)


@pytest.fixture
def tiktok(monkeypatch):
    """TikTok answers oEmbed and the page for CANONICAL and resolves SHORT to it; tests change answers."""
    fake = FakeTikTok({OEMBED_OF_CANONICAL: ok_json(OEMBED_ANSWER), CANONICAL: FOUND_PAGE,
                       SHORT: Reply(301, f"{CANONICAL}?_r=1")})
    monkeypatch.setattr(posts, "urllib_get", fake)
    return fake


@pytest.fixture
def client():
    """The API, started as in production (migrations on this test's temporary database)."""
    with TestClient(api.app) as c:
        yield c


@pytest.fixture
def fan(client):
    """fan("ana") signs a fan up in a browser of their own, with a finished clip c_<name> from beachplease; `.user` is
    their User."""
    def make(name: str) -> TestClient:
        browser = TestClient(api.app)
        browser.user = sign_up_fan(browser, f"{name}@example.com")
        add_clip(browser.user["id"], f"c_{name}")
        return browser
    return make


def any_video(monkeypatch):
    """posts.check_link without the network: every link is the public TikTok video whose id it ends with."""
    def check_link(text, get=None):
        video_id = text.rsplit("/", 1)[-1]
        return posts.TikTokVideo(url=f"https://www.tiktok.com/@fan/video/{video_id}", video_id=video_id,
                                 author_name="fan", author_url=None, title="", thumbnail_url=None, checked=True)
    monkeypatch.setattr(posts, "check_link", check_link)


def follow(browser, url: str = CANONICAL, festival: str | None = "beachplease"):
    body = {"url": url} if festival is None else {"url": url, "festival": festival}
    return browser.post("/api/posts", json=body)


def all_posts() -> list[dict]:
    return db.connect().execute("SELECT * FROM clip_posts ORDER BY linked_at, id").fetchall()


# --- the migration -------------------------------------------------------------------------------------------------

def test_migration_011_keeps_every_post_as_a_glow_post_with_its_clips_festival(tmp_path):
    """On a database with a post, its snapshots and its last refresh (migrations up to 010), 011 keeps all of it, adds
    origin 'glow' and the clip's festival, and the cascade from a clip to its post and snapshots still works."""
    before, after = tmp_path / "before", tmp_path / "after"
    before.mkdir()
    for number, file in db.migration_files():
        if number < 11:
            shutil.copy(file, before)
    db.migrate(before)
    conn = db.connect()
    user = add_user()
    conn.execute("INSERT INTO clips (id, user_id, original_name, run_dir, festival, context, status, created_at) "
                 "VALUES ('c_1', ?, 'fan.mp4', '/tmp/none', 'galaxia', '{}', 'finished', ?)", (user, auth.iso(T0)))
    conn.execute("INSERT INTO clip_posts (id, clip_id, user_id, url, video_id, author_name, author_url, title, "
                 "thumbnail_url, checked, verified, status, linked_at, last_refresh_at, last_error) VALUES ('p_1', "
                 "'c_1', ?, 'https://www.tiktok.com/@fan/video/111', '111', 'fan', 'https://www.tiktok.com/@fan', "
                 "'POV', 'https://cdn/x.jpg', 1, 0, 'active', ?, ?, 'TikTok did not answer')",
                 (user, auth.iso(T0), auth.iso(T0)))
    conn.execute("INSERT INTO post_stats VALUES ('p_1', ?, 10, 1, 0, 0, 'simulated')", (auth.iso(T0),))
    old = conn.execute("SELECT * FROM clip_posts").fetchone()

    shutil.copytree(before, after)
    shutil.copy(db.MIGRATIONS / "011_external_posts.sql", after)
    assert db.migrate(after) == ["011_external_posts.sql"]

    new = conn.execute("SELECT * FROM clip_posts").fetchone()
    assert new == {**old, "origin": "glow", "festival": "galaxia"}
    assert len(snapshots()) == 1
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    indexes = {row["name"] for row in conn.execute("PRAGMA index_list(clip_posts)").fetchall()}
    assert {"clip_posts_user_id", "clip_posts_status_linked_at", "clip_posts_festival_origin"} <= indexes
    assert [row["table"] for row in conn.execute("PRAGMA foreign_key_list(post_stats)").fetchall()] == ["clip_posts"]
    conn.execute("DELETE FROM clips WHERE id = 'c_1'")                     # foreign keys on again: the cascade works
    assert all_posts() == [] and snapshots() == []


def test_a_glow_post_needs_its_clip_and_a_post_without_glow_its_festival(db):
    user = add_user()
    add_clip(user, "c_1")
    add_post(user, None, "p_ext", "111")                                 # external: no clip
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):         # a GLOW post without a clip
        db.execute("INSERT INTO clip_posts (id, user_id, origin, festival, url, video_id, author_name, title, "
                   "linked_at) VALUES ('p_2', ?, 'glow', 'beachplease', 'u', '222', 'a', '', ?)", (user, auth.iso(T0)))
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):         # an external post with a clip
        db.execute("INSERT INTO clip_posts (id, clip_id, user_id, origin, festival, url, video_id, author_name, title,"
                   " linked_at) VALUES ('p_3', 'c_1', ?, 'external', 'beachplease', 'u', '333', 'a', '', ?)",
                   (user, auth.iso(T0)))
    with pytest.raises(sqlite3.IntegrityError, match="NOT NULL constraint failed: clip_posts.festival"):
        db.execute("INSERT INTO clip_posts (id, user_id, origin, url, video_id, author_name, title, linked_at) "
                   "VALUES ('p_4', ?, 'external', 'u', '444', 'a', '', ?)", (user, auth.iso(T0)))
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):        # one video, whatever its origin
        add_post(user, "c_1", "p_5", "111")


# --- POST /api/posts -----------------------------------------------------------------------------------------------

def test_a_tiktok_made_without_glow_is_followed_with_its_first_snapshot(fan, tiktok):
    ana = fan("ana")
    r = follow(ana, f"Uite ce am filmat 🔥 {SHORT}", "galaxia")
    assert r.status_code == 201, r.text
    post = r.json()
    assert set(post) == POST_KEYS
    assert post["id"].startswith("p_") and post["linked_at"].endswith("Z")
    assert {k: v for k, v in post.items() if k not in ("id", "linked_at")} == {
        "clip_id": None, "origin": "external", "festival": "galaxia", "platform": "tiktok", "url": CANONICAL,
        "video_id": VIDEO_ID, "author_name": "Ana Pop", "title": OEMBED_ANSWER["title"],
        "thumbnail_url": OEMBED_ANSWER["thumbnail_url"], "checked": True, "verified": False, "status": "active", "demo_verified": False}
    assert tiktok.urls == [SHORT, OEMBED_OF_CANONICAL, CANONICAL]       # BE-06's checks, unchanged
    row, = all_posts()
    assert (row["user_id"], row["clip_id"], row["origin"], row["festival"]) == (ana.user["id"], None, "external",
                                                                              "galaxia")
    first, = snapshots(post["id"])                                       # US-13 AC2: the first snapshot at once
    assert first["source"] == "simulated"
    assert posts_api.clip_posts_of("c_ana") == []                       # it is no clip's post


@pytest.mark.parametrize("festival", [None, "", "untold", 7])
def test_the_festival_is_required_and_must_be_known_400(fan, tiktok, festival):
    ana = fan("ana")
    r = ana.post("/api/posts", json={"url": CANONICAL} if festival is None else {"url": CANONICAL,
                                                                               "festival": festival})
    assert (r.status_code, r.json()["code"]) == (400, "unknown_festival")
    assert "beachplease" in r.json()["detail"]                          # the valid ids
    assert tiktok.calls == [] and all_posts() == []


@pytest.mark.parametrize("url", ["Am postat, e pe contul meu", "https://www.instagram.com/reel/C0abc/",
                                 "https://www.tiktok.com/@ana.pop", None])
def test_not_a_tiktok_video_is_400_and_nothing_is_fetched_or_saved(fan, tiktok, url):
    r = follow(fan("ana"), url)
    assert (r.status_code, r.json()["code"]) == (400, "not_a_tiktok_video")
    assert tiktok.calls == [] and all_posts() == []


@pytest.mark.parametrize("answers, status, code", [
    ({CANONICAL: MISSING_PAGE}, 422, "tiktok_video_unavailable"),
    ({OEMBED_OF_CANONICAL: Reply(404)}, 422, "tiktok_video_unavailable"),
    ({OEMBED_OF_CANONICAL: Reply(503)}, 504, "tiktok_unreachable"),
    ({OEMBED_OF_CANONICAL: TimeoutError("timed out")}, 504, "tiktok_unreachable"),
])
def test_tiktok_saying_no_or_not_answering_saves_nothing(fan, tiktok, answers, status, code):
    tiktok.answers.update(answers)
    r = follow(fan("ana"))
    assert (r.status_code, r.json()["code"]) == (status, code)
    assert all_posts() == []


def test_a_page_glow_cannot_read_follows_the_post_unchecked(fan, tiktok):
    tiktok.answers[CANONICAL] = TimeoutError("timed out")
    r = follow(fan("ana"))
    assert (r.status_code, r.json()["checked"]) == (201, False)


def test_following_needs_sign_in(client, tiktok):
    for method, path in [("POST", "/api/posts"), ("GET", "/api/posts"), ("DELETE", "/api/posts/p_1"),
                         ("GET", "/api/posts/p_1/stats"), ("POST", "/api/posts/p_1/refresh")]:
        r = client.request(method, path, json={"url": CANONICAL, "festival": "beachplease"})
        assert (r.status_code, r.json()["code"]) == (401, "not_signed_in"), path
    assert tiktok.calls == []


# --- a video is followed once, whatever its origin -----------------------------------------------------------------

def test_a_video_followed_without_glow_cannot_be_linked_to_a_clip_409(fan, tiktok):
    ana = fan("ana")
    assert follow(ana).status_code == 201
    r = ana.post("/api/clips/c_ana/posts", json={"url": SHORT})
    assert (r.status_code, r.json()["code"]) == (409, "already_linked")
    assert "stop following it" in r.json()["detail"]
    bob = fan("bob")                                                    # anyone's clip
    assert bob.post("/api/clips/c_bob/posts", json={"url": CANONICAL}).json()["code"] == "already_linked"
    assert [row["origin"] for row in all_posts()] == ["external"]


def test_a_video_linked_to_a_clip_cannot_be_followed_without_glow_409(fan, tiktok):
    ana = fan("ana")
    assert ana.post("/api/clips/c_ana/posts", json={"url": CANONICAL}).status_code == 201
    for browser in (ana, fan("bob")):
        r = follow(browser, SHORT)
        assert (r.status_code, r.json()) == (409, {"detail": "this TikTok video is already followed in GLOW",
                                                   "code": "already_tracked"})
    assert [row["origin"] for row in all_posts()] == ["glow"]


def test_a_video_is_followed_without_glow_once_by_anyone_409(fan, tiktok):
    assert follow(fan("ana")).status_code == 201
    r = follow(fan("bob"), festival="stardust")
    assert (r.status_code, r.json()["code"]) == (409, "already_tracked")
    assert len(all_posts()) == 1


def test_to_move_a_post_to_a_clip_the_fan_stops_following_it_first(fan, tiktok):
    ana = fan("ana")
    post_id = follow(ana).json()["id"]
    assert ana.delete(f"/api/posts/{post_id}").status_code == 204
    r = ana.post("/api/clips/c_ana/posts", json={"url": CANONICAL})
    assert (r.status_code, r.json()["origin"], r.json()["clip_id"]) == (201, "glow", "c_ana")
    assert r.json()["festival"] == "beachplease"                        # copied from the clip


# --- the limit of 50 ----------------------------------------------------------------------------------------------

def test_at_most_50_posts_without_glow_per_fan_409(fan, tiktok, monkeypatch):
    ana = fan("ana")
    for i in range(posts_api.EXTERNAL_POST_LIMIT):
        add_post(ana.user["id"], None, f"p_{i:02}", str(7300000000000000000 + i))
    r = follow(ana)
    assert (r.status_code, r.json()["code"]) == (409, "external_post_limit")
    assert tiktok.calls == []                                           # refused before TikTok is asked
    assert follow(fan("bob")).status_code == 201                        # the limit is per fan
    ana.delete("/api/posts/p_00")
    any_video(monkeypatch)
    assert follow(ana, "https://www.tiktok.com/@fan/video/7400000000000000001").status_code == 201


def test_posts_of_glow_clips_do_not_count_towards_the_limit(fan, monkeypatch):
    any_video(monkeypatch)
    ana = fan("ana")
    for i in range(posts_api.EXTERNAL_POST_LIMIT - 1):
        add_post(ana.user["id"], None, f"p_{i:02}", str(7300000000000000000 + i))
    assert ana.post("/api/clips/c_ana/posts", json={"url": "https://www.tiktok.com/@fan/video/111"}).status_code == 201
    assert follow(ana, "https://www.tiktok.com/@fan/video/222").status_code == 201      # the 50th
    assert follow(ana, "https://www.tiktok.com/@fan/video/333").json()["code"] == "external_post_limit"


def test_the_limit_is_checked_again_under_the_write_lock(fan, monkeypatch):
    """Two follows racing for the 50th place: the one that saves second is refused and saves nothing."""
    ana = fan("ana")
    for i in range(posts_api.EXTERNAL_POST_LIMIT - 1):
        add_post(ana.user["id"], None, f"p_{i:02}", str(7300000000000000000 + i))

    def check_link_while_another_follow_saves(text, get=None):
        add_post(ana.user["id"], None, "p_other", "7499999999999999999")        # the other request wins the place
        return posts.TikTokVideo(url=CANONICAL, video_id=VIDEO_ID, author_name="a", author_url=None, title="",
                                 thumbnail_url=None)
    monkeypatch.setattr(posts, "check_link", check_link_while_another_follow_saves)
    r = follow(ana)
    assert (r.status_code, r.json()["code"]) == (409, "external_post_limit")
    assert VIDEO_ID not in {row["video_id"] for row in all_posts()}


# --- GET /api/posts -----------------------------------------------------------------------------------------------

def test_the_list_filters_by_origin_newest_first_with_the_latest_numbers(fan, monkeypatch):
    ana, bob = fan("ana"), fan("bob")
    add_clip(ana.user["id"], "c_ana2")
    now = auth.utc_now()
    add_post(ana.user["id"], "c_ana", "p_g1", "101", linked_at=now - timedelta(hours=3))
    add_post(ana.user["id"], None, "p_e1", "102", linked_at=now - timedelta(hours=2), festival="galaxia")
    add_post(ana.user["id"], "c_ana2", "p_g2", "103", linked_at=now - timedelta(hours=1))
    add_post(ana.user["id"], None, "p_e2", "104", linked_at=now)                 # no snapshot yet
    add_post(bob.user["id"], None, "p_bob", "105", linked_at=now)
    stats.save({"p_g1": stats.simulated_snapshot(stats.post_ref(post_row("p_g1")), now),
                "p_e1": stats.simulated_snapshot(stats.post_ref(post_row("p_e1")), now)}, now)

    def ids(origin=None, **params):
        r = ana.get("/api/posts", params={**({"origin": origin} if origin else {}), **params})
        assert r.status_code == 200, r.text
        return [post["id"] for post in r.json()["posts"]], r.json()["next"]

    assert ids() == (["p_e2", "p_g2", "p_e1", "p_g1"], None)                    # all, by default
    assert ids("all") == ids()
    assert ids("glow") == (["p_g2", "p_g1"], None)
    assert ids("external") == (["p_e2", "p_e1"], None)

    listed = {post["id"]: post for post in ana.get("/api/posts").json()["posts"]}
    assert set(listed["p_e1"]) == POST_KEYS | {"latest", "source"}
    assert (listed["p_e1"]["origin"], listed["p_e1"]["clip_id"], listed["p_e1"]["festival"]) == (
        "external", None, "galaxia")
    views, likes, comments, shares = stats.simulated_counts("102", 2 * 3600)
    assert listed["p_e1"]["latest"] == {"fetched_at": auth.iso(now), "views": views, "likes": likes,
                                        "comments": comments, "shares": shares, "source": "simulated"}
    assert listed["p_e1"]["source"] == "simulated"
    assert (listed["p_e2"]["latest"], listed["p_e2"]["source"]) == (None, "simulated")    # the provider to come
    assert listed["p_g1"]["clip_id"] == "c_ana" and listed["p_g1"]["origin"] == "glow"


def test_the_list_is_paged_with_a_cursor(fan):
    ana = fan("ana")
    for i in range(5):
        add_post(ana.user["id"], None, f"p_{i}", str(7300000000000000000 + i), linked_at=T0 + timedelta(minutes=i))
    first = ana.get("/api/posts", params={"limit": 2}).json()
    assert ([p["id"] for p in first["posts"]], first["next"]) == (["p_4", "p_3"], "p_3")
    second = ana.get("/api/posts", params={"limit": 2, "before": first["next"]}).json()
    assert ([p["id"] for p in second["posts"]], second["next"]) == (["p_2", "p_1"], "p_1")
    last = ana.get("/api/posts", params={"limit": 2, "before": second["next"]}).json()
    assert ([p["id"] for p in last["posts"]], last["next"]) == (["p_0"], None)
    bob = fan("bob")
    assert bob.get("/api/posts", params={"before": "p_3"}).json() == {"posts": [], "next": None}   # not bob's cursor


@pytest.mark.parametrize("params", [{"origin": "instagram"}, {"limit": 0}, {"limit": 51}])
def test_a_bad_origin_or_limit_is_400(fan, params):
    r = fan("ana").get("/api/posts", params=params)
    assert (r.status_code, r.json()["code"]) == (400, "invalid_request")


# --- DELETE /api/posts/{post_id} -----------------------------------------------------------------------------------

def test_stop_following_deletes_the_post_and_its_snapshots(fan, tiktok):
    ana = fan("ana")
    post_id = follow(ana).json()["id"]
    assert len(snapshots(post_id)) == 1
    r = ana.delete(f"/api/posts/{post_id}")
    assert (r.status_code, r.content) == (204, b"")
    assert all_posts() == [] and snapshots(post_id) == []
    assert ana.get(f"/api/posts/{post_id}/stats").json()["code"] == "not_found"
    assert ana.delete(f"/api/posts/{post_id}").json()["code"] == "not_found"       # already gone


def test_a_post_of_a_glow_clip_is_unlinked_from_its_clip_409(fan, tiktok):
    ana = fan("ana")
    post_id = ana.post("/api/clips/c_ana/posts", json={"url": CANONICAL}).json()["id"]
    r = ana.delete(f"/api/posts/{post_id}")
    assert (r.status_code, r.json()["code"], r.json()["clip_id"]) == (409, "use_clip_unlink", "c_ana")
    assert f"/api/clips/c_ana/posts/{post_id}" in r.json()["detail"]
    assert len(all_posts()) == 1


def test_someone_elses_or_an_unknown_post_is_404(fan, tiktok):
    ana, bob = fan("ana"), fan("bob")
    post_id = follow(ana).json()["id"]
    for path in (f"/api/posts/{post_id}", "/api/posts/p_nothere"):
        r = bob.delete(path)
        assert (r.status_code, r.json()["code"]) == (404, "not_found")
        for method, suffix in [("GET", "/stats"), ("POST", "/refresh")]:
            r = bob.request(method, path + suffix)
            assert (r.status_code, r.json()["code"]) == (404, "not_found"), (path, suffix)
    assert bob.get("/api/posts").json()["posts"] == []
    assert len(all_posts()) == 1


# --- per-post stats; BE-07's clip paths are aliases ----------------------------------------------------------------

def test_a_post_without_glow_has_the_stats_of_a_glow_post(fan, tiktok):
    ana = fan("ana")
    post_id = follow(ana).json()["id"]
    body = ana.get(f"/api/posts/{post_id}/stats").json()
    assert set(body) == STATS_KEYS
    assert body["source"] == "simulated" and body["history"] == [body["latest"]]
    assert body["last_error"] is None and body["next_refresh_at"] is not None
    r = ana.post(f"/api/posts/{post_id}/refresh")                       # the first snapshot counts as a refresh
    assert (r.status_code, r.json()["code"]) == (429, "refresh_too_soon")
    assert 55 <= r.json()["retry_after_s"] <= 60 and r.headers["Retry-After"] == str(r.json()["retry_after_s"])
    db.connect().execute("UPDATE clip_posts SET last_refresh_at = ? WHERE id = ?",
                         (auth.iso(auth.utc_now() - timedelta(seconds=61)), post_id))
    db.connect().execute("UPDATE post_stats SET fetched_at = '2026-01-01T00:00:00Z' WHERE post_id = ?", (post_id,))
    r = ana.post(f"/api/posts/{post_id}/refresh")
    assert r.status_code == 200 and len(r.json()["history"]) == 2


def test_the_clip_paths_answer_exactly_as_the_per_post_ones(fan, tiktok):
    ana = fan("ana")
    post_id = ana.post("/api/clips/c_ana/posts", json={"url": CANONICAL}).json()["id"]
    by_post = ana.get(f"/api/posts/{post_id}/stats")
    by_clip = ana.get(f"/api/clips/c_ana/posts/{post_id}/stats")
    assert (by_post.status_code, by_clip.status_code) == (200, 200)
    assert by_post.json() == by_clip.json()
    assert by_clip.json()["latest"]["source"] == "simulated"
    too_soon = ana.post(f"/api/clips/c_ana/posts/{post_id}/refresh")
    assert (too_soon.status_code, too_soon.json()["code"]) == (429, "refresh_too_soon")
    assert ana.post(f"/api/posts/{post_id}/refresh").json()["code"] == "refresh_too_soon"   # one limit for both
    assert ana.get(f"/api/clips/c_ana/posts/{post_id}/stats").json() == by_clip.json()


def test_the_clip_paths_only_serve_that_clips_post(fan, tiktok, monkeypatch):
    ana = fan("ana")
    external = follow(ana).json()["id"]
    add_clip(ana.user["id"], "c_ana2")
    any_video(monkeypatch)
    on_clip = ana.post("/api/clips/c_ana/posts", json={"url": "https://www.tiktok.com/@fan/video/111"}).json()["id"]
    for path in (f"/api/clips/c_ana/posts/{external}", f"/api/clips/c_ana2/posts/{on_clip}"):
        for method, suffix in [("GET", "/stats"), ("POST", "/refresh")]:
            r = ana.request(method, path + suffix)
            assert (r.status_code, r.json()["code"]) == (404, "not_found"), (path, suffix)


# --- the refresh job and both providers, unchanged -----------------------------------------------------------------

def test_the_job_refreshes_posts_without_glow_like_glow_posts(db):
    user = add_user()
    add_post(user, add_clip(user), "p_glow", "111")
    add_post(user, None, "p_ext", "222")
    add_post(user, None, "p_old", "333", linked_at=T0 - timedelta(days=30))     # its 30 days are over
    add_post(user, None, "p_gone", "444", status="gone")
    assert [post["id"] for post in stats.due_posts(T0)] == ["p_ext", "p_glow"]
    assert stats.run_once(T0) == 2 and stats.run_once(T0 + timedelta(minutes=14)) == 0
    assert stats.run_once(T0 + timedelta(minutes=15)) == 2
    assert [(row["views"], row["source"]) for row in snapshots("p_ext")] == [
        (stats.simulated_counts("222", 0)[0], "simulated"), (stats.simulated_counts("222", 900)[0], "simulated")]
    assert snapshots("p_old") == [] and snapshots("p_gone") == []


def test_a_verified_post_without_glow_goes_to_the_tiktok_provider(db, monkeypatch):
    """choose_source does not look at the origin: a verified post of a connected owner is TikTok's, so it is never
    simulated (TikTokNotAvailable until BE-08)."""
    user = add_user()
    add_post(user, None, "p_ext", "222", verified=1)
    monkeypatch.setattr(stats, "connected_owners", lambda user_ids: set(user_ids))
    assert stats.run_once(T0) == 1
    assert snapshots("p_ext") == []
    assert post_row("p_ext")["last_error"] == stats.TIKTOK_NOT_AVAILABLE.detail
    monkeypatch.delenv("GLOW_STATS_SIMULATED")
    monkeypatch.setattr(stats, "connected_owners", lambda user_ids: set())
    assert stats.source_of(post_row("p_ext")) is None                    # no provider: no stats


def test_my_totals_count_only_posts_of_glow_clips(fan, tiktok, monkeypatch):
    ana = fan("ana")
    follow(ana)
    assert ana.get("/api/me/stats").json() == \
        {"posts": 0, "views": 0, "likes": 0, "comments": 0, "shares": 0, "simulated": False}
    any_video(monkeypatch)
    post_id = ana.post("/api/clips/c_ana/posts", json={"url": "https://www.tiktok.com/@fan/video/111"}).json()["id"]
    latest = snapshots(post_id)[-1]
    assert ana.get("/api/me/stats").json() == {"posts": 1, "views": latest["views"], "likes": latest["likes"],
                                               "comments": latest["comments"], "shares": latest["shares"],
                                               "simulated": True}
