"""Post stats in the database and through real requests (glow/stats.py, glow/stats_api.py, BE-07): the snapshots table,
the first snapshot at link time, the refresh job (due posts only, never old or gone ones, batches of 20, errors kept
next to the last numbers), the endpoints with their ownership checks and the once-a-minute refresh, and the totals.
On a temporary database; clips and posts are written directly, as BE-04 and BE-06 would."""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from glow import api, auth, db, stats, terms

PASSWORD = "Costinesti-2026 drop"
T0 = datetime(2026, 12, 12, 21, 0, tzinfo=timezone.utc)
STATS_KEYS = {"source", "latest", "history", "last_error", "next_refresh_at", "demo_tiktok"}
SNAPSHOT_KEYS = {"fetched_at", "views", "likes", "comments", "shares", "source"}


@pytest.fixture(autouse=True)
def simulated(monkeypatch):
    """The simulated provider on, and the default 15-minute interval."""
    monkeypatch.setenv("GLOW_STATS_SIMULATED", "1")
    monkeypatch.delenv("GLOW_STATS_REFRESH_S", raising=False)


def add_user(user_id: str = "u_fan1") -> str:
    db.connect().execute("INSERT INTO users (id, email, password_hash, created_at, password_changed_at) "
                         "VALUES (?, ?, 'scrypt$x', ?, ?)", (user_id, f"{user_id}@example.com", auth.iso(T0),
                                                              auth.iso(T0)))
    return user_id


def add_clip(user_id: str, clip_id: str = "c_1") -> str:
    db.connect().execute("INSERT INTO clips (id, user_id, original_name, run_dir, festival, context, status, created_at) "
                         "VALUES (?, ?, 'fan.mp4', '/tmp/none', 'beachplease', '{}', 'finished', ?)",
                         (clip_id, user_id, auth.iso(T0)))
    return clip_id


def add_post(user_id: str, clip_id: str | None, post_id: str = "p_1", video_id: str = "7312345678901234567",
             linked_at: datetime = T0, status: str = "active", verified: int = 0, festival: str = "beachplease") -> str:
    """A post of the clip, as BE-06 links it; clip_id None: a post made without GLOW (BE-16)."""
    db.connect().execute(
        "INSERT INTO clip_posts (id, clip_id, user_id, origin, festival, url, video_id, author_name, title, verified,"
        " status, linked_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'fan', '', ?, ?, ?)",
        (post_id, clip_id, user_id, "glow" if clip_id else "external", festival,
         f"https://www.tiktok.com/@fan/video/{video_id}", video_id, verified, status, auth.iso(linked_at)))
    return post_id


def snapshots(post_id: str = "p_1") -> list[dict]:
    return db.connect().execute("SELECT * FROM post_stats WHERE post_id = ? ORDER BY fetched_at", (post_id,)).fetchall()


def post_row(post_id: str = "p_1") -> dict:
    return db.connect().execute("SELECT * FROM clip_posts WHERE id = ?", (post_id,)).fetchone()


def one_post(db, **post) -> str:
    user = add_user()
    return add_post(user, add_clip(user), **post)


# --- the migration -------------------------------------------------------------------------------------------------

def test_the_migration_adds_the_snapshots_table_and_two_columns(db):
    columns = {row["name"] for row in db.execute("PRAGMA table_info(clip_posts)").fetchall()}
    assert {"last_refresh_at", "last_error"} <= columns
    assert [row["name"] for row in db.execute("PRAGMA table_info(post_stats)").fetchall()] == \
        ["post_id", "fetched_at", "views", "likes", "comments", "shares", "source"]


def test_a_snapshot_must_be_tiktok_or_simulated(db):
    one_post(db)
    with pytest.raises(Exception, match="CHECK"):
        db.execute("INSERT INTO post_stats VALUES ('p_1', '2026-12-12T21:00:00Z', 1, 0, 0, 0, 'instagram')")


def test_deleting_a_clip_takes_its_post_and_snapshots_with_it(db):
    one_post(db)
    stats.run_once(T0)
    assert len(snapshots()) == 1
    db.execute("DELETE FROM clips WHERE id = 'c_1'")                  # no foreign-key error
    assert post_row() is None and snapshots() == []


# --- simulated values, end to end ----------------------------------------------------------------------------------

def test_the_stored_numbers_are_the_simulated_curve_and_say_simulated(db):
    one_post(db)
    for minutes in (0, 15, 30, 45, 60):
        stats.run_once(T0 + timedelta(minutes=minutes))
    rows = snapshots()
    assert [row["fetched_at"] for row in rows] == [auth.iso(T0 + timedelta(minutes=m)) for m in (0, 15, 30, 45, 60)]
    for row, minutes in zip(rows, (0, 15, 30, 45, 60)):
        assert (row["views"], row["likes"], row["comments"], row["shares"]) == \
            stats.simulated_counts("7312345678901234567", minutes * 60)
        assert row["source"] == "simulated"
    assert [row["views"] for row in rows] == sorted(row["views"] for row in rows)
    assert rows[-1]["views"] > rows[0]["views"]


def test_the_first_snapshot_is_fetched_at_link_time(db):
    one_post(db)
    result = stats.refresh_post("p_1", T0 + timedelta(seconds=5))
    assert isinstance(result, stats.Snapshot) and result.source == "simulated"
    assert [(r["fetched_at"], r["views"]) for r in snapshots()] == \
        [(auth.iso(T0 + timedelta(seconds=5)), stats.simulated_counts("7312345678901234567", 5)[0])]
    assert post_row()["last_refresh_at"] == auth.iso(T0 + timedelta(seconds=5))


def test_without_the_simulated_provider_a_post_gets_no_stats(db, monkeypatch):
    monkeypatch.delenv("GLOW_STATS_SIMULATED")
    one_post(db)
    assert stats.refresh_post("p_1", T0) is None
    assert stats.run_once(T0) == 0
    assert snapshots() == [] and post_row()["last_refresh_at"] is None


def test_the_first_snapshot_never_breaks_a_link(db):
    one_post(db)

    def broken(source, clock):
        raise RuntimeError("provider bug")

    assert stats.refresh_post("p_1", T0, provider_for=broken) is None    # logged, not raised
    assert stats.refresh_post("p_unknown", T0) is None


# --- the refresh job -----------------------------------------------------------------------------------------------

def test_the_job_refreshes_a_post_every_15_minutes(db):
    one_post(db)
    assert stats.run_once(T0) == 1
    assert stats.run_once(T0 + timedelta(minutes=14, seconds=59)) == 0       # not yet
    assert stats.run_once(T0 + timedelta(minutes=15)) == 1
    assert len(snapshots()) == 2


def test_a_manual_refresh_pushes_the_next_job_refresh_back(db):
    one_post(db)
    stats.run_once(T0)
    stats.refresh_post("p_1", T0 + timedelta(minutes=10))
    assert stats.run_once(T0 + timedelta(minutes=15)) == 0
    assert stats.run_once(T0 + timedelta(minutes=25)) == 1


def test_the_job_skips_posts_linked_30_days_ago_or_more(db):
    user = add_user()
    add_post(user, add_clip(user, "c_1"), "p_new", "111", linked_at=T0 - timedelta(days=29, hours=23))
    add_post(user, add_clip(user, "c_2"), "p_old", "222", linked_at=T0 - timedelta(days=30))
    add_post(user, add_clip(user, "c_3"), "p_older", "333", linked_at=T0 - timedelta(days=90))
    assert [p["id"] for p in stats.due_posts(T0)] == ["p_new"]
    stats.run_once(T0)
    assert len(snapshots("p_new")) == 1 and snapshots("p_old") == [] and snapshots("p_older") == []


def test_the_job_skips_gone_posts(db):
    one_post(db, status="gone")
    assert stats.run_once(T0) == 0 and snapshots() == []


def test_the_job_asks_providers_in_batches_of_20(db):
    user = add_user()
    for i in range(45):
        add_post(user, add_clip(user, f"c_{i}"), f"p_{i:02}", str(7300000000000000000 + i))
    calls = []

    def counting(source, clock):
        provider = stats.provider_for(source, clock)

        class Counting:
            source = provider.source

            def fetch(self, posts):
                calls.append(len(posts))
                return provider.fetch(posts)
        return Counting()

    assert stats.run_once(T0, provider_for=counting) == 45
    assert calls == [20, 20, 5]
    assert db.execute("SELECT COUNT(*) AS n FROM post_stats WHERE source = 'simulated'").fetchone()["n"] == 45


def fixed(result):
    """A provider_for whose provider answers `result` for every post."""
    def make(source, clock):
        class Fixed:
            def fetch(self, posts):
                return {post.id: result for post in posts}
        Fixed.source = source
        return Fixed()
    return make


def test_a_failed_refresh_keeps_the_last_numbers_with_the_error(db):
    one_post(db)
    stats.run_once(T0)
    error = stats.FetchError("tiktok_unreachable", "TikTok did not answer")
    stats.run_once(T0 + timedelta(minutes=15), provider_for=fixed(error))
    assert len(snapshots()) == 1
    assert post_row()["last_error"] == "TikTok did not answer"
    assert post_row()["last_refresh_at"] == auth.iso(T0 + timedelta(minutes=15))
    stats.run_once(T0 + timedelta(minutes=30))
    assert post_row()["last_error"] is None and len(snapshots()) == 2      # a success clears it


def test_a_crashing_provider_fails_only_its_posts(db):
    one_post(db)

    def crashing(source, clock):
        class Crashing:
            def fetch(self, posts):
                raise RuntimeError("bug")
        Crashing.source = source
        return Crashing()

    assert stats.run_once(T0, provider_for=crashing) == 1
    assert post_row()["last_error"] == "the simulated stats provider failed"


def test_a_gone_video_stops_refreshing(db):
    one_post(db)
    stats.run_once(T0)
    stats.run_once(T0 + timedelta(minutes=15), provider_for=fixed(stats.Gone()))
    assert post_row()["status"] == "gone"
    assert stats.run_once(T0 + timedelta(hours=1)) == 0
    assert len(snapshots()) == 1                                             # the last numbers stay


def test_a_verified_post_of_a_connected_owner_is_never_simulated(db, monkeypatch):
    one_post(db, verified=1)
    monkeypatch.setattr(stats, "connected_owners", lambda user_ids: set(user_ids))
    stats.run_once(T0)
    assert snapshots() == []
    assert "not available yet" in post_row()["last_error"]


def test_the_refresh_loop_snapshots_on_a_shortened_interval(db, monkeypatch):
    """The job as the API runs it, with GLOW_STATS_REFRESH_S=1: about one snapshot a second."""
    monkeypatch.setenv("GLOW_STATS_REFRESH_S", "1")
    one_post(db, linked_at=auth.utc_now())

    async def run_for(seconds):
        job = asyncio.create_task(stats.refresh_loop())
        await asyncio.sleep(seconds)
        job.cancel()

    asyncio.run(run_for(3.6))
    rows = snapshots()
    assert 2 <= len(rows) <= 4
    assert all(row["source"] == "simulated" for row in rows)


def test_the_job_looks_every_minute_or_4_times_per_short_interval():
    assert stats.looks_every_s(900) == 60
    assert stats.looks_every_s(20) == 5
    assert stats.looks_every_s(1) == 1


@pytest.mark.parametrize("value, seconds", [(None, 900), ("30", 30), ("0", 900), ("soon", 900)])
def test_the_interval_comes_from_glow_stats_refresh_s(monkeypatch, value, seconds):
    if value is not None:
        monkeypatch.setenv("GLOW_STATS_REFRESH_S", value)
    assert stats.refresh_every_s() == seconds


# --- the endpoints -------------------------------------------------------------------------------------------------

@pytest.fixture
def client():
    with TestClient(api.app) as c:
        yield c


@pytest.fixture
def fan(client):
    """fan("ana") signs a fan up in a browser of their own, with one finished clip c_<name>; `.user` is their User."""
    def make(name: str) -> TestClient:
        browser = TestClient(api.app)
        r = browser.post("/api/auth/signup", json={"email": f"{name}@example.com", "password": PASSWORD,
                                                   "terms_version": terms.current().version})
        assert r.status_code == 201, r.text
        browser.user = r.json()["user"]
        add_clip(browser.user["id"], f"c_{name}")
        return browser
    return make


def link(browser, name: str, post_id: str, video_id: str = "7312345678901234567", **post) -> str:
    """A post linked to the fan's clip now, with its first snapshot (as BE-06's link endpoint does)."""
    add_post(browser.user["id"], f"c_{name}", post_id, video_id, linked_at=post.pop("linked_at", auth.utc_now()),
             **post)
    stats.refresh_post(post_id)
    return post_id


def test_stats_of_my_post(fan):
    ana = fan("ana")
    link(ana, "ana", "p_1")
    r = ana.get("/api/clips/c_ana/posts/p_1/stats")
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == STATS_KEYS
    assert body["source"] == "simulated"
    assert set(body["latest"]) == SNAPSHOT_KEYS and body["latest"]["source"] == "simulated"
    assert body["history"] == [body["latest"]]
    assert body["last_error"] is None
    next_at = datetime.fromisoformat(body["next_refresh_at"])
    fetched = datetime.fromisoformat(body["latest"]["fetched_at"])
    assert next_at - fetched == timedelta(minutes=15)


def test_the_history_holds_the_latest_200_oldest_first(fan):
    ana = fan("ana")
    add_post(ana.user["id"], "c_ana", "p_1", linked_at=T0)
    rows = [("p_1", auth.iso(T0 + timedelta(minutes=15 * i)), i, 0, 0, 0, "simulated") for i in range(1, 251)]
    db.connect().executemany("INSERT OR IGNORE INTO post_stats VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    history = ana.get("/api/clips/c_ana/posts/p_1/stats").json()["history"]
    assert len(history) == 200
    assert [h["views"] for h in history] == list(range(51, 251))
    assert all(h["source"] == "simulated" for h in history)


def test_a_post_without_a_snapshot_yet(fan, monkeypatch):
    ana = fan("ana")
    add_post(ana.user["id"], "c_ana", "p_1", linked_at=auth.utc_now())
    body = ana.get("/api/clips/c_ana/posts/p_1/stats").json()
    assert body["source"] == "simulated" and body["latest"] is None and body["history"] == []
    monkeypatch.delenv("GLOW_STATS_SIMULATED")
    body = ana.get("/api/clips/c_ana/posts/p_1/stats").json()
    assert body["source"] is None and body["next_refresh_at"] is None          # no provider: no stats


def test_a_gone_post_keeps_its_numbers_and_is_not_refreshed(fan):
    ana = fan("ana")
    link(ana, "ana", "p_1")
    db.connect().execute("UPDATE clip_posts SET status = 'gone' WHERE id = 'p_1'")
    body = ana.get("/api/clips/c_ana/posts/p_1/stats").json()
    assert body["latest"] is not None and body["next_refresh_at"] is None
    assert ana.post("/api/clips/c_ana/posts/p_1/refresh").status_code == 200    # answered as it is
    assert len(snapshots()) == 1


def test_someone_elses_post_another_clips_post_and_an_unknown_post_are_404(fan):
    ana, bob = fan("ana"), fan("bob")
    link(ana, "ana", "p_1")
    add_clip(ana.user["id"], "c_ana2")
    for browser, path in [(bob, "/api/clips/c_ana/posts/p_1"), (bob, "/api/clips/c_bob/posts/p_1"),
                          (ana, "/api/clips/c_ana2/posts/p_1"), (ana, "/api/clips/c_ana/posts/p_nope")]:
        for method, suffix in [("GET", "/stats"), ("POST", "/refresh")]:
            r = browser.request(method, path + suffix)
            assert r.status_code == 404 and r.json()["code"] == "not_found", (path, suffix)


@pytest.mark.parametrize("method, path", [("GET", "/api/clips/c_1/posts/p_1/stats"),
                                          ("POST", "/api/clips/c_1/posts/p_1/refresh"), ("GET", "/api/me/stats")])
def test_every_endpoint_needs_a_session_401(client, method, path):
    r = client.request(method, path)
    assert r.status_code == 401 and r.json()["code"] == "not_signed_in"


def test_refresh_at_most_once_a_minute_429(fan):
    ana = fan("ana")
    link(ana, "ana", "p_1")                                         # the first snapshot counts as a refresh
    r = ana.post("/api/clips/c_ana/posts/p_1/refresh")
    assert r.status_code == 429
    body = r.json()
    assert body["code"] == "refresh_too_soon" and 55 <= body["retry_after_s"] <= 60
    assert r.headers["Retry-After"] == str(body["retry_after_s"])
    assert len(snapshots()) == 1


def test_refresh_after_a_minute_fetches_now(fan):
    ana = fan("ana")
    link(ana, "ana", "p_1", linked_at=auth.utc_now() - timedelta(hours=2))
    db.connect().execute("UPDATE clip_posts SET last_refresh_at = ? WHERE id = 'p_1'",
                         (auth.iso(auth.utc_now() - timedelta(seconds=61)),))
    db.connect().execute("UPDATE post_stats SET fetched_at = '2026-01-01T00:00:00Z' WHERE post_id = 'p_1'")
    r = ana.post("/api/clips/c_ana/posts/p_1/refresh")
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["history"]) == 2 and body["latest"]["source"] == "simulated"
    linked = datetime.fromisoformat(post_row()["linked_at"])
    fetched = datetime.fromisoformat(body["latest"]["fetched_at"])
    assert body["latest"]["views"] == stats.simulated_counts("7312345678901234567", (fetched - linked).total_seconds())[0]
    assert ana.post("/api/clips/c_ana/posts/p_1/refresh").status_code == 429


def test_my_totals_add_up_the_latest_numbers_of_my_posts(fan):
    ana, bob = fan("ana"), fan("bob")
    add_clip(ana.user["id"], "c_ana2")
    for clip, post in (("c_ana", "p_1"), ("c_ana2", "p_2")):
        add_post(ana.user["id"], clip, post, video_id=post[-1] * 5, linked_at=T0)
    add_post(bob.user["id"], "c_bob", "p_3", video_id="99999", linked_at=T0)
    stats.run_once(T0)
    stats.run_once(T0 + timedelta(hours=1))
    expected = [stats.simulated_counts(v, 3600) for v in ("11111", "22222")]
    r = ana.get("/api/me/stats")
    assert r.status_code == 200
    assert r.json() == {"posts": 2, "views": expected[0][0] + expected[1][0], "likes": expected[0][1] + expected[1][1],
                        "comments": expected[0][2] + expected[1][2], "shares": expected[0][3] + expected[1][3],
                        "simulated": True}


def test_totals_without_posts_are_zero_and_not_simulated(fan):
    assert fan("ana").get("/api/me/stats").json() == \
        {"posts": 0, "views": 0, "likes": 0, "comments": 0, "shares": 0, "simulated": False}


def test_a_post_waiting_for_its_first_snapshot_counts_with_zero(fan, monkeypatch):
    monkeypatch.delenv("GLOW_STATS_SIMULATED")
    ana = fan("ana")
    add_post(ana.user["id"], "c_ana", "p_1")
    assert ana.get("/api/me/stats").json() == \
        {"posts": 1, "views": 0, "likes": 0, "comments": 0, "shares": 0, "simulated": False}


# --- through BE-06's link and unlink endpoints ---------------------------------------------------------------------

def fake_check(monkeypatch, video_id="7312345678901234567"):
    """posts.check_link without the network: the link is a public TikTok video."""
    from glow import posts

    def check_link(text, get=None):
        return posts.TikTokVideo(url=f"https://www.tiktok.com/@fan/video/{video_id}", video_id=video_id,
                                 author_name="fan", author_url=None, title="", thumbnail_url=None)
    monkeypatch.setattr(posts, "check_link", check_link)


def test_linking_a_post_fetches_its_first_snapshot(fan, monkeypatch):
    fake_check(monkeypatch)
    ana = fan("ana")
    r = ana.post("/api/clips/c_ana/posts", json={"url": "https://www.tiktok.com/@fan/video/7312345678901234567"})
    assert r.status_code == 201, r.text
    post_id = r.json()["id"]
    body = ana.get(f"/api/clips/c_ana/posts/{post_id}/stats").json()
    assert len(body["history"]) == 1 and body["latest"]["source"] == "simulated"
    linked = datetime.fromisoformat(r.json()["linked_at"])
    fetched = datetime.fromisoformat(body["latest"]["fetched_at"])
    assert body["latest"]["views"] == stats.simulated_counts("7312345678901234567", (fetched - linked).total_seconds())[0]
    assert ana.post(f"/api/clips/c_ana/posts/{post_id}/refresh").status_code == 429


def test_unlinking_a_post_with_stats_works_and_its_stats_go_with_it(fan, monkeypatch):
    fake_check(monkeypatch)
    ana = fan("ana")
    post_id = ana.post("/api/clips/c_ana/posts", json={"url": "x"}).json()["id"]
    assert len(snapshots(post_id)) == 1
    assert ana.delete(f"/api/clips/c_ana/posts/{post_id}").status_code == 204       # no foreign-key error
    assert snapshots(post_id) == []
    assert ana.get(f"/api/clips/c_ana/posts/{post_id}/stats").status_code == 404
    assert ana.get("/api/me/stats").json()["posts"] == 0
