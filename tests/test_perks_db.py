"""Perks in the database and through the API (BE-09, phase 2): 006_perks.sql, perks.evaluate with each rule end to end,
unlocks once under concurrent calls, the DEMO flag, unchecked posts and posts made without GLOW, the hooks, the
priority lane (its end and the real worker queue), GET /api/me/perks and the badges in GET /api/me.
On a temporary database; users, clips and posts are written directly, as BE-02, BE-04 and BE-06 would."""
import json
import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from glow import api, auth, festivals, perks, stats
from glow.worker import Worker
from tests.test_api import finished_clip, owned  # noqa: F401  (owned is a fixture)
from tests.test_posts_api import link, tiktok  # noqa: F401  (tiktok is a fixture)
from tests.test_posts import CANONICAL

T0 = datetime(2026, 12, 12, 21, 0, tzinfo=timezone.utc)      # 23:00 in Costinești
EVENT_ID = "beachplease-2026-n4-main"
UNLOCKED_KEYS = {"perk_id", "festival", "kind", "effect", "title", "description", "code", "demo", "used_at",
                 "unlocked_at", "from_clip_id"}
LOCKED_KEYS = {"perk_id", "festival", "kind", "title", "description", "rule", "progress"}


def add_user(conn, user_id: str = "u_ana", priority_until: str | None = None) -> str:
    conn.execute("INSERT INTO users (id, email, password_hash, created_at, password_changed_at, priority_until) "
                 "VALUES (?, ?, 'scrypt$x', ?, ?, ?)", (user_id, f"{user_id}@example.com", auth.iso(T0), auth.iso(T0),
                                                       priority_until))
    return user_id


def add_clip(conn, user_id: str, clip_id: str, festival: str = "beachplease", night: str | None = "Noaptea 4",
             status: str = "finished", ok: int | None = 1, minute: int = 0) -> str:
    event = {"id": f"{festival}-{night}", "name": "SIMULATED", "stage": "Main Stage", "night": night} if night else None
    context = {"festival": festival, "event": event, "candidates": 1 if night else 2}
    conn.execute("INSERT INTO clips (id, user_id, original_name, run_dir, festival, event_id, context, status, ok, "
                 "created_at, finished_at) VALUES (?, ?, 'fan.mp4', '/tmp/none', ?, ?, ?, ?, ?, ?, ?)",
                 (clip_id, user_id, festival, event["id"] if event else None, json.dumps(context), status, ok,
                  auth.iso(T0), auth.iso(T0 + timedelta(minutes=minute)) if status == "finished" else None))
    return clip_id


def add_post(conn, user_id: str, clip_id: str, post_id: str = "p_1", video_id: str = "7312345678901234567",
             checked: int = 1, verified: int = 0, linked_at: datetime = T0) -> str:
    conn.execute("INSERT INTO clip_posts (id, clip_id, user_id, url, video_id, author_name, title, checked, verified, "
                 "linked_at, festival) VALUES (?, ?, ?, ?, ?, 'ana', '', ?, ?, ?, "
                 "(SELECT festival FROM clips WHERE id = ?))",   # BE-16: a GLOW post has its clip's festival
                 (post_id, clip_id, user_id, f"https://www.tiktok.com/@ana/video/{video_id}", video_id, checked,
                  verified, auth.iso(linked_at), clip_id))
    return post_id


def add_snapshot(conn, post_id: str, views: int, source: str = "simulated", at: datetime = T0) -> None:
    conn.execute("INSERT INTO post_stats VALUES (?, ?, ?, 0, 0, 0, ?)", (post_id, auth.iso(at), views, source))


def add_post_without_glow(conn, user_id: str, views: int) -> str:
    """A followed post made without GLOW (BE-16): no GLOW clip. With BE-16's columns, clip_id is NULL and origin is
    'external'; before them, a clip id that no clip has (foreign keys off for this one row), which is the same for
    the perks: there is no GLOW clip to join."""
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(clip_posts)").fetchall()}
    if "origin" in columns:
        conn.execute("INSERT INTO clip_posts (id, clip_id, user_id, url, video_id, author_name, title, checked, "
                     "verified, linked_at, origin, festival) VALUES ('p_ext', NULL, ?, 'https://www.tiktok.com/@ana/"
                     "video/7300000000000000001', '7300000000000000001', 'ana', '', 1, 1, ?, 'external', "
                     "'beachplease')", (user_id, auth.iso(T0)))
    else:
        conn.execute("PRAGMA foreign_keys = OFF")
        add_post(conn, user_id, "c_not_a_glow_clip", "p_ext", "7300000000000000001", checked=1, verified=1)
        conn.execute("PRAGMA foreign_keys = ON")
    add_snapshot(conn, "p_ext", views, source="tiktok")
    return "p_ext"


def perks_of(conn, user_id: str = "u_ana") -> dict[str, dict]:
    return {row["perk_id"]: row for row in conn.execute("SELECT * FROM user_perks WHERE user_id = ?",
                                                         (user_id,)).fetchall()}


# --- the migration --------------------------------------------------------------------------------------------------

def test_the_migration_adds_user_perks_and_the_priority_lane(db):
    assert [row["name"] for row in db.execute("PRAGMA table_info(user_perks)").fetchall()] == [
        "user_id", "perk_id", "source_clip_id", "source_post_id", "unlocked_at", "code", "demo",
        "used_at", "used_by"]                                       # the last two from BE-19's 013_perk_redemptions
    assert "priority_until" in {row["name"] for row in db.execute("PRAGMA table_info(users)").fetchall()}


# --- first_post -----------------------------------------------------------------------------------------------------

def test_a_first_checked_post_unlocks_the_badge_the_lane_and_a_demo_charge_once(db):
    add_post(db, add_user(db), add_clip(db, "u_ana", "c_1"))
    unlocks = perks.evaluate("u_ana", "link", now=T0)
    assert [(u.perk_id, u.clip_id, u.post_id, u.demo) for u in unlocks] == [
        ("bp-badge", "c_1", "p_1", False), ("bp-priority", "c_1", "p_1", False), ("bp-charge", "c_1", "p_1", True)]
    rows = perks_of(db)
    assert rows["bp-badge"]["code"] is None and rows["bp-priority"]["code"] is None
    charge = rows["bp-charge"]
    assert len(charge["code"]) == 8 and set(charge["code"]) <= set(perks.CODE_ALPHABET)
    assert (charge["demo"], charge["source_clip_id"], charge["source_post_id"], charge["unlocked_at"]) == (
        1, "c_1", "p_1", "2026-12-12T21:00:00Z")
    assert perks.evaluate("u_ana", "link", now=T0 + timedelta(hours=1)) == []
    assert perks_of(db) == rows


def test_an_unchecked_post_unlocks_nothing(db):
    add_post(db, add_user(db), add_clip(db, "u_ana", "c_1"), checked=0)
    add_snapshot(db, "p_1", 1_000_000)
    assert perks.evaluate("u_ana", "link", now=T0) == []
    earlybird = next(p for p in perks.wallet("u_ana", "beachplease")["locked"] if p["perk_id"] == "bp-earlybird")
    assert earlybird["progress"] == {"current": 0, "target": 50_000, "unit": "views"}


def test_a_verified_post_counts_without_the_page_check(db):
    add_post(db, add_user(db), add_clip(db, "u_ana", "c_1"), checked=0, verified=1)
    assert {u.perk_id for u in perks.evaluate("u_ana", "link", now=T0)} == {"bp-badge", "bp-priority", "bp-charge"}


def test_a_post_made_without_glow_never_counts(db):
    add_clip(db, add_user(db), "c_1")                       # a GLOW edit without a post
    post_id = add_post_without_glow(db, "u_ana", views=1_000_000)
    assert perks.evaluate("u_ana", "link", now=T0) == []
    perks.after_refresh([post_id])                          # the stats hook finds no GLOW clip, so no owner
    assert perks_of(db) == {}
    earlybird = next(p for p in perks.wallet("u_ana")["locked"] if p["perk_id"] == "bp-earlybird")
    assert earlybird["progress"]["current"] == 0


def test_only_the_clips_festival_counts(db):
    add_post(db, add_user(db), add_clip(db, "u_ana", "c_1", festival="galaxia"))
    assert {u.perk_id for u in perks.evaluate("u_ana", "link", now=T0)} == {
        "galaxia-badge", "galaxia-priority", "galaxia-charge"}


# --- views_at_least -------------------------------------------------------------------------------------------------

def big_video_id(views: int, after_s: float) -> str:
    """A video id whose simulated curve (glow/stats.py) has at least `views` after `after_s` seconds."""
    return next(video_id for video_id in (f"73{i:017d}" for i in range(1, 2000))
                if stats.simulated_counts(video_id, after_s)[0] >= views)


def test_a_simulated_views_threshold_through_the_refresh_job_unlocks_a_demo_perk(db, monkeypatch):
    monkeypatch.setenv("GLOW_STATS_SIMULATED", "1")
    later = timedelta(days=20)
    add_post(db, add_user(db), add_clip(db, "u_ana", "c_1"), video_id=big_video_id(60_000, later.total_seconds()))
    assert stats.run_once(T0 + later) == 1                  # the job's snapshot calls the hook (glow/stats.py)
    latest = db.execute("SELECT views, source FROM post_stats").fetchone()
    assert latest["views"] >= 50_000 and latest["source"] == "simulated"
    earlybird = perks_of(db)["bp-earlybird"]
    assert (earlybird["demo"], earlybird["source_post_id"], len(earlybird["code"])) == (1, "p_1", 8)


@pytest.fixture
def views_badge(monkeypatch):
    """A catalogue with one real (not placeholder) digital perk at 10,000 views."""
    catalogue = perks.parse([{"id": "bp-10k", "festival": "beachplease", "kind": "digital", "effect": "badge",
                              "title": "10.000 de vizualizări", "description": "Insignă de test.",
                              "rule": {"type": "views_at_least", "views": 10_000}}])
    monkeypatch.setattr(perks, "catalogue", lambda: catalogue)


@pytest.mark.parametrize("checked, verified, source, demo", [
    (0, 1, "tiktok", 0),            # TikTok's own numbers for a verified post: real
    (1, 0, "simulated", 1),         # simulated stats: DEMO
    (1, 1, "simulated", 1),         # verified, but the numbers are simulated: DEMO
    (1, 0, "tiktok", 1),            # TikTok's numbers for a post nobody proved is the fan's: DEMO
])
def test_views_are_real_only_on_tiktoks_numbers_for_a_verified_post(db, views_badge, checked, verified, source, demo):
    add_post(db, add_user(db), add_clip(db, "u_ana", "c_1"), checked=checked, verified=verified)
    add_snapshot(db, "p_1", 9_000, source="tiktok", at=T0)
    add_snapshot(db, "p_1", 12_000, source=source, at=T0 + timedelta(minutes=15))     # the latest one counts
    assert [(u.perk_id, u.demo) for u in perks.evaluate("u_ana", "stats", now=T0)] == [("bp-10k", bool(demo))]
    assert perks_of(db)["bp-10k"]["demo"] == demo


def test_views_under_the_threshold_show_progress(db, views_badge):
    add_post(db, add_user(db), add_clip(db, "u_ana", "c_1"), verified=1)
    add_snapshot(db, "p_1", 4_200, source="tiktok")
    assert perks.evaluate("u_ana", "stats", now=T0) == []
    assert perks.wallet("u_ana")["locked"][0]["progress"] == {"current": 4_200, "target": 10_000, "unit": "views"}


# --- nights, at the end of a run ------------------------------------------------------------------------------------

def test_nights_unlock_when_a_run_finishes_on_the_third_night(db):
    add_user(db)
    add_clip(db, "u_ana", "c_1", night="Noaptea 1", minute=1)
    add_clip(db, "u_ana", "c_2", night="Noaptea 1", minute=2)
    add_clip(db, "u_ana", "c_3", night="Noaptea 2", minute=3)
    add_clip(db, "u_ana", "c_bad", night="Noaptea 5", ok=0, minute=4)        # finished, but not checked: no night
    add_clip(db, "u_ana", "c_fail", night="Noaptea 6", status="failed", ok=None)
    add_clip(db, "u_ana", "c_many", night=None, minute=5)                    # matched several events: night unknown
    for clip_id in ("c_3", "c_bad", "c_fail", "c_many"):
        perks.after_run(clip_id)
    assert perks_of(db) == {}
    assert next(p for p in perks.wallet("u_ana")["locked"] if p["perk_id"] == "bp-merch")["progress"] == {
        "current": 2, "target": 3, "unit": "nights"}
    add_clip(db, "u_ana", "c_4", night="Noaptea 3", minute=6)
    perks.after_run("c_4")
    merch = perks_of(db)["bp-merch"]
    assert (merch["source_clip_id"], merch["demo"], len(merch["code"])) == ("c_4", 1, 8)


# --- once, under concurrent calls, and never taken back -------------------------------------------------------------

def test_concurrent_evaluations_unlock_each_perk_once(db):
    add_post(db, add_user(db), add_clip(db, "u_ana", "c_1"))
    start = threading.Barrier(8)
    results, errors = [], []

    def evaluate():
        try:
            start.wait()
            results.append(perks.evaluate("u_ana", "link"))
        except Exception as error:      # noqa: BLE001  (reported below)
            errors.append(error)
        finally:
            from glow import db as database
            database.close()

    threads = [threading.Thread(target=evaluate) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert errors == []
    assert sorted(u.perk_id for unlocks in results for u in unlocks) == ["bp-badge", "bp-charge", "bp-priority"]
    assert len(perks_of(db)) == 3


def test_a_perk_is_never_taken_back(db):
    add_post(db, add_user(db), add_clip(db, "u_ana", "c_1"))
    perks.evaluate("u_ana", "link", now=T0)
    db.execute("DELETE FROM clip_posts WHERE id = 'p_1'")                    # the fan unlinks the post
    assert perks.evaluate("u_ana", "link") == []
    rows = perks_of(db)
    assert set(rows) == {"bp-badge", "bp-priority", "bp-charge"}
    assert rows["bp-badge"]["source_post_id"] is None and rows["bp-badge"]["source_clip_id"] == "c_1"


def test_a_code_drawn_twice_is_drawn_again(db, monkeypatch):
    codes = iter(["K7Q29MZD", "K7Q29MZD", "ZZ2345AB"])
    monkeypatch.setattr(perks, "new_code", lambda: next(codes))
    for n, user_id in enumerate(("u_ana", "u_ion")):
        add_post(db, add_user(db, user_id), add_clip(db, user_id, f"c_{n}"), f"p_{n}",
                 video_id=f"731234567890000000{n}")
        perks.evaluate(user_id, "link", now=T0)
    assert perks_of(db, "u_ana")["bp-charge"]["code"] == "K7Q29MZD"
    assert perks_of(db, "u_ion")["bp-charge"]["code"] == "ZZ2345AB"


# --- the hooks never fail what they follow --------------------------------------------------------------------------

def test_the_hooks_never_raise(db, monkeypatch, caplog):
    add_post(db, add_user(db), add_clip(db, "u_ana", "c_1"))

    def broken(*args, **kwargs):
        raise RuntimeError("perks are down")

    monkeypatch.setattr(perks, "evaluate", broken)
    assert perks.hook("u_ana", "link") == []
    perks.after_refresh(["p_1"])
    perks.after_run("c_1")
    assert [r.getMessage() for r in caplog.records if r.levelname == "ERROR"] == [
        "perks of u_ana not evaluated after link", "perks of u_ana not evaluated after stats",
        "perks of u_ana not evaluated after run"]


def test_a_link_still_succeeds_when_perks_fail(owned, monkeypatch, tiktok):
    clip_id = finished_clip(owned, monkeypatch)
    monkeypatch.setattr(perks, "evaluate", lambda *a, **k: 1 / 0)
    assert link(owned, clip_id, CANONICAL).status_code == 201


# --- the priority lane ----------------------------------------------------------------------------------------------

def event(ends_at: datetime) -> festivals.Event:
    return festivals.Event(id=EVENT_ID, festival="beachplease", name="SIMULATED", stage="Main Stage",
                           night="Noaptea 4", starts_at=ends_at - timedelta(hours=8), ends_at=ends_at)


def test_the_lane_closes_at_the_end_of_the_events_night_when_it_is_ahead(monkeypatch):
    ends = datetime(2026, 12, 13, 2, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(festivals, "events_for", lambda festival: [event(ends)])
    assert perks.night_end("beachplease", EVENT_ID, T0) == ends


@pytest.mark.parametrize("now, end", [
    (T0, "2026-12-13T04:00:00Z"),                                              # 23:00 local -> 06:00 local (UTC+2)
    (datetime(2026, 12, 13, 3, 0, tzinfo=timezone.utc), "2026-12-13T04:00:00Z"),   # 05:00 local -> 06:00
    (datetime(2026, 12, 13, 5, 0, tzinfo=timezone.utc), "2026-12-14T04:00:00Z"),   # 07:00 local -> next 06:00
    (datetime(2027, 7, 9, 22, 0, tzinfo=timezone.utc), "2027-07-10T03:00:00Z"),    # summer time: UTC+3
])
def test_otherwise_the_lane_closes_at_the_next_6_am_in_romania(monkeypatch, now, end):
    over = datetime(2026, 7, 10, 1, tzinfo=timezone.utc)
    monkeypatch.setattr(festivals, "events_for", lambda festival: [event(over)])
    assert auth.iso(perks.night_end("beachplease", EVENT_ID, now)) == end        # the event is long over
    assert auth.iso(perks.night_end("beachplease", "unknown-event", now)) == end


def test_unlocking_the_lane_opens_it_and_keeps_a_later_end(db):
    add_post(db, add_user(db), add_clip(db, "u_ana", "c_1"))
    add_post(db, add_user(db, "u_ion", priority_until="2027-01-01T00:00:00Z"), add_clip(db, "u_ion", "c_2"), "p_2",
             video_id="7312345678901234999")
    perks.evaluate("u_ana", "link", now=T0)
    perks.evaluate("u_ion", "link", now=T0)
    until = {row["id"]: row["priority_until"] for row in db.execute("SELECT id, priority_until FROM users")}
    assert until == {"u_ana": "2026-12-13T04:00:00Z", "u_ion": "2027-01-01T00:00:00Z"}


def test_with_priority_names_the_clips_of_fans_whose_lane_is_open(db):
    add_clip(db, add_user(db, "u_open", "2026-12-13T04:00:00Z"), "c_open", status="queued", ok=None)
    add_clip(db, add_user(db, "u_closed", "2026-12-12T20:00:00Z"), "c_closed", status="queued", ok=None)
    add_clip(db, add_user(db, "u_never"), "c_never", status="queued", ok=None)
    assert perks.with_priority(["c_open", "c_closed", "c_never", "c_missing"], now=T0) == {"c_open"}
    assert perks.with_priority([], now=T0) == set()


@pytest.fixture
def lanes(db, monkeypatch):
    """api.queue on a fresh two-lane worker whose process() records the start order. The first clip holds the worker
    until lanes.release is set, so the others queue up behind it."""
    started, holding, release = [], threading.Event(), threading.Event()

    def process(clip_id):
        started.append(clip_id)
        if len(started) == 1:
            holding.set()
            release.wait(10)

    monkeypatch.setattr(api, "process", process)
    worker = Worker(run=lambda clip_id: api.run_job(clip_id), with_priority=perks.with_priority)
    monkeypatch.setattr(api, "worker", worker)
    yield SimpleNamespace(started=started, holding=holding, release=release, worker=worker)
    release.set()
    worker.stop()


def test_the_real_queue_starts_priority_first_but_every_second_clip_is_normal(db, lanes):
    add_user(db, "u_vip", priority_until=auth.iso(auth.utc_now() + timedelta(hours=2)))
    add_user(db, "u_ana")
    for clip_id in ("n0", "n1", "n2"):
        add_clip(db, "u_ana", clip_id, status="queued", ok=None)
    for clip_id in ("p1", "p2", "p3"):
        add_clip(db, "u_vip", clip_id, status="queued", ok=None)
    api.queue("n0")
    assert lanes.holding.wait(10)
    for clip_id in ("n1", "n2", "p1", "p2", "p3"):
        api.queue(clip_id)
    lanes.release.set()
    assert lanes.worker.wait_idle(10)
    assert lanes.started == ["n0", "p1", "n1", "p2", "n2", "p3"]


def test_linking_a_first_post_puts_that_fans_next_upload_before_a_normal_one_queued_earlier(db, lanes):
    add_user(db, "u_ana")
    add_post(db, add_user(db, "u_ion"), add_clip(db, "u_ion", "c_done"))      # finished and linked, not evaluated yet
    for clip_id, user_id in (("n0", "u_ana"), ("n1", "u_ana"), ("ion_next", "u_ion")):
        add_clip(db, user_id, clip_id, status="queued", ok=None)
    api.queue("n0")
    assert lanes.holding.wait(10)
    api.queue("n1")                       # a normal clip, queued first
    api.queue("ion_next")                 # Ion's next upload, still in the normal lane
    assert {u.perk_id for u in perks.hook("u_ion", "link")} >= {"bp-badge", "bp-priority"}    # the link's hook
    lanes.release.set()
    assert lanes.worker.wait_idle(10)
    assert lanes.started == ["n0", "ion_next", "n1"]


def test_the_worker_survives_a_failing_job_and_a_failing_priority_check(monkeypatch):
    started = []

    def run(job):
        started.append(job)
        if job == "a":
            raise RuntimeError("agent crash")

    def broken(jobs):
        raise RuntimeError("database locked")

    worker = Worker(run=run, with_priority=broken)
    for job in ("a", "b", "c"):
        worker.submit(job)
    assert worker.wait_idle(10)
    assert started == ["a", "b", "c"] and worker.waiting() == []
    worker.stop()
    assert not worker._thread.is_alive()


# --- GET /api/me/perks and the badges in GET /api/me ----------------------------------------------------------------

def test_my_perks_needs_sign_in(owned):
    owned.post("/api/auth/logout")
    r = owned.get("/api/me/perks")
    assert (r.status_code, r.json()["code"]) == (401, "not_signed_in")


def test_linking_through_the_api_fills_the_wallet_and_the_badges(owned, monkeypatch, tiktok):
    assert owned.get("/api/me").json()["badges"] == []
    clip_id = finished_clip(owned, monkeypatch)
    assert link(owned, clip_id, CANONICAL).status_code == 201
    body = owned.get("/api/me/perks").json()
    unlocked = {p["perk_id"]: p for p in body["unlocked"]}
    assert set(unlocked) == {"bp-badge", "bp-priority", "bp-charge"}
    assert all(set(p) == UNLOCKED_KEYS for p in body["unlocked"])
    assert all(set(p) == LOCKED_KEYS for p in body["locked"])
    assert len(body["unlocked"]) + len(body["locked"]) == 64
    badge, charge = unlocked["bp-badge"], unlocked["bp-charge"]
    assert {k: badge[k] for k in ("kind", "effect", "title", "code", "demo", "used_at", "from_clip_id")} == {
        "kind": "digital", "effect": "badge", "title": "Creator Beach, Please! 2027", "code": None, "demo": False,
        "used_at": None, "from_clip_id": clip_id}
    assert (charge["kind"], charge["effect"], charge["demo"], len(charge["code"])) == ("festival", None, True, 8)
    assert badge["unlocked_at"].endswith("Z")
    merch = next(p for p in body["locked"] if p["perk_id"] == "bp-merch")
    assert (merch["rule"], merch["progress"]) == ({"type": "nights", "nights": 3},
                                                  {"current": 1, "target": 3, "unit": "nights"})
    picked = next(p for p in body["locked"] if p["perk_id"] == "bp-picked")
    assert (picked["rule"], picked["progress"]) == ({"type": "staff_pick"}, None)
    assert owned.get("/api/me").json()["badges"] == [{"perk_id": "bp-badge", "title": "Creator Beach, Please! 2027"}]


def test_my_perks_for_one_festival(owned):
    body = owned.get("/api/me/perks", params={"festival": "galaxia"}).json()
    assert body["unlocked"] == [] and [p["perk_id"] for p in body["locked"]][:2] == ["galaxia-badge",
                                                                                      "galaxia-priority"]
    assert {p["festival"] for p in body["locked"]} == {"galaxia"}
    r = owned.get("/api/me/perks", params={"festival": "nibiru"})
    assert (r.status_code, r.json()["code"]) == (400, "unknown_festival")
