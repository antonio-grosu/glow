"""TikTok connect's DEMO stand-in (glow/tiktok.py, glow/tiktok_api.py, BE-08) through real requests: every endpoint with
demo mode on and off, GET /api/me's "tiktok" block, a missing or broken demo account file, no 500 anywhere, and trust:
a demo connection never verifies a post, never makes TikTok numbers and never changes the perks. No network."""
import json
import logging
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from glow import db, posts, stats, tiktok
from glow.api import app
from glow.auth import parse_iso
from tests.conftest import sign_up_fan
from tests.test_api import finished_clip, owned  # noqa: F401  (owned is a fixture)
from tests.test_posts import CANONICAL, FOUND_PAGE, OEMBED_ANSWER, OEMBED_OF_CANONICAL, FakeTikTok, ok_json

DEMO_NAME = "GLOW demo (simulat)"
OFF = {"available": False, "connected": False, "display_name": None, "status": None, "demo": False}
DEMO = {"available": True, "connected": False, "display_name": None, "status": None, "demo": True}
DEMO_CONNECTED = {"available": True, "connected": True, "display_name": DEMO_NAME, "status": "ok", "demo": True}
CONNECTED = "/#/clips?tiktok=connected"
TOKEN_EXCHANGE_FAILED = "/#/clips?tiktok=error&reason=token_exchange_failed"


@pytest.fixture(autouse=True)
def fresh_tiktok():
    """No demo connection and no logged file problem left from another test (as after a restart)."""
    tiktok.forget_all()
    tiktok._warned.clear()
    yield
    tiktok.forget_all()


@pytest.fixture
def demo(monkeypatch):
    """Demo mode on (GLOW_TIKTOK_DEMO=1, no TikTok secrets: tests/conftest.py removes them)."""
    monkeypatch.setenv("GLOW_TIKTOK_DEMO", "1")


@pytest.fixture
def client():
    """The API with a signed-in fan. Any unhandled error would be raised here, so a 500 fails the test."""
    with TestClient(app) as c:
        sign_up_fan(c)
        yield c


def me_tiktok(client) -> dict:
    r = client.get("/api/me")
    assert r.status_code == 200, r.text
    return r.json()["tiktok"]


def connect(client):
    return client.get("/api/tiktok/connect", follow_redirects=False)


# --- configured / demo_enabled ----------------------------------------------------------------------------------------

def test_nothing_is_configured_and_demo_is_off_by_default():
    assert (tiktok.configured(), tiktok.demo_enabled()) == (False, False)


def test_configured_needs_all_three_secrets(monkeypatch):
    for name in tiktok.SECRETS[:-1]:
        monkeypatch.setenv(name, "set")
    assert not tiktok.configured()
    monkeypatch.setenv(tiktok.SECRETS[-1], "  ")      # blank counts as unset
    assert not tiktok.configured()
    monkeypatch.setenv(tiktok.SECRETS[-1], "set")
    assert tiktok.configured()


@pytest.mark.parametrize("value, on", [("1", True), (" 1 ", True), ("0", False), ("", False), ("yes", False)])
def test_only_glow_tiktok_demo_1_turns_demo_mode_on(monkeypatch, value, on):
    monkeypatch.setenv("GLOW_TIKTOK_DEMO", value)
    assert tiktok.demo_enabled() is on


def test_demo_mode_is_off_once_the_real_connect_is_configured(demo, monkeypatch):
    assert tiktok.demo_enabled()
    for name in tiktok.SECRETS:
        monkeypatch.setenv(name, "set")
    assert not tiktok.demo_enabled()


def test_the_demo_account_says_demo_and_is_no_real_account():
    account = tiktok.demo_account()
    assert account == {"display_name": DEMO_NAME}
    assert "demo" in account["display_name"].lower() and "@" not in account["display_name"]


# --- demo mode off ----------------------------------------------------------------------------------------------------

def test_without_demo_me_shows_tiktok_not_available(client):
    assert me_tiktok(client) == OFF


def test_without_demo_connect_is_503_tiktok_not_configured(client):
    r = connect(client)
    assert (r.status_code, r.json()) == (503, {"detail": "TikTok connect is not set up on this server yet",
                                               "code": "tiktok_not_configured"})
    assert me_tiktok(client) == OFF


def test_configured_but_not_built_yet_connect_is_still_503(client, demo, monkeypatch):
    for name in tiktok.SECRETS:
        monkeypatch.setenv(name, "set")
    assert (connect(client).status_code, me_tiktok(client)) == (503, OFF)


def test_without_demo_disconnect_is_204(client):
    assert client.delete("/api/tiktok").status_code == 204
    assert me_tiktok(client) == OFF


# --- demo mode on -----------------------------------------------------------------------------------------------------

def test_in_demo_me_shows_tiktok_available_and_not_connected(client, demo):
    assert me_tiktok(client) == DEMO


def test_in_demo_connect_connects_and_goes_back_to_the_app(client, demo):
    r = connect(client)
    assert (r.status_code, r.headers["location"]) == (302, CONNECTED)
    assert me_tiktok(client) == DEMO_CONNECTED


def test_in_demo_connecting_twice_is_fine(client, demo):
    assert connect(client).status_code == 302 and connect(client).status_code == 302
    assert me_tiktok(client) == DEMO_CONNECTED


def test_in_demo_disconnect_is_204_and_idempotent(client, demo):
    connect(client)
    assert client.delete("/api/tiktok").status_code == 204
    assert me_tiktok(client) == DEMO
    assert client.delete("/api/tiktok").status_code == 204
    assert me_tiktok(client) == DEMO


def test_a_connection_is_the_fans_own(client, demo):
    connect(client)
    sign_up_fan(client, "bogdan@yahoo.com")              # another fan on the same browser
    assert me_tiktok(client) == DEMO


def test_a_restart_forgets_demo_connections(client, demo):
    connect(client)
    tiktok.forget_all()
    assert me_tiktok(client) == DEMO


def test_turning_demo_off_hides_an_earlier_demo_connection(client, demo, monkeypatch):
    connect(client)
    monkeypatch.setenv("GLOW_TIKTOK_DEMO", "0")
    assert me_tiktok(client) == OFF


# --- the callback, sign-in, and no 500 --------------------------------------------------------------------------------

@pytest.mark.parametrize("params", [{}, {"code": "abc", "state": "xyz"}, {"error": "access_denied"},
                                    {"code": "", "state": "", "scopes": "user.info.basic"}])
@pytest.mark.parametrize("mode", ["off", "demo"])
def test_the_callback_always_goes_back_with_token_exchange_failed(client, monkeypatch, params, mode):
    if mode == "demo":
        monkeypatch.setenv("GLOW_TIKTOK_DEMO", "1")
    r = client.get("/api/tiktok/callback", params=params, follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == (302, TOKEN_EXCHANGE_FAILED)
    assert me_tiktok(client) == (DEMO if mode == "demo" else OFF)      # nothing stored


@pytest.mark.parametrize("mode", ["off", "demo"])
def test_connect_and_disconnect_need_sign_in(client, monkeypatch, mode):
    if mode == "demo":
        monkeypatch.setenv("GLOW_TIKTOK_DEMO", "1")
    client.post("/api/auth/logout")
    for r in (connect(client), client.delete("/api/tiktok")):
        assert (r.status_code, r.json()["code"]) == (401, "not_signed_in")
    r = client.get("/api/tiktok/callback", follow_redirects=False)      # TikTok's redirect carries no GLOW session
    assert (r.status_code, r.headers["location"]) == (302, TOKEN_EXCHANGE_FAILED)


@pytest.mark.parametrize("mode", ["off", "demo", "configured", "broken file"])
def test_no_endpoint_answers_500(monkeypatch, tmp_path, mode):
    if mode != "off":
        monkeypatch.setenv("GLOW_TIKTOK_DEMO", "1")
    if mode == "configured":
        for name in tiktok.SECRETS:
            monkeypatch.setenv(name, "set")
    if mode == "broken file":
        (tmp_path / "broken.json").write_text("{not json")
        monkeypatch.setattr(tiktok, "DEMO_ACCOUNT_FILE", tmp_path / "broken.json")
    with TestClient(app, raise_server_exceptions=False) as c:
        requests = [("GET", "/api/tiktok/connect"), ("GET", "/api/tiktok/callback?code=x&state=y"),
                    ("DELETE", "/api/tiktok"), ("GET", "/api/me")]
        statuses = [c.request(m, p, follow_redirects=False).status_code for m, p in requests]   # signed out
        sign_up_fan(c)
        statuses += [c.request(m, p, follow_redirects=False).status_code for m, p in requests * 2]  # twice, signed in
    assert all(s < 500 or s == 503 for s in statuses), statuses      # 503 only as tiktok_not_configured


# --- a missing or broken demo account file ----------------------------------------------------------------------------

@pytest.mark.parametrize("content", [
    None,                                                 # missing
    b"{not json",
    b"\xff\xfe not utf-8",
    b"[]",
    b"{}",
    json.dumps({"display_name": ""}).encode(),
    json.dumps({"display_name": 42}).encode(),
    json.dumps({"display_name": "Ana Popescu"}).encode(),     # does not say demo: could pass for a real person
    json.dumps({"display_name": "demo " + "x" * 80}).encode(),
], ids=["missing", "not-json", "not-utf8", "list", "no-name", "empty-name", "number", "no-demo", "too-long"])
def test_a_missing_or_broken_demo_file_turns_demo_off_with_one_warning(client, demo, monkeypatch, tmp_path, caplog,
                                                                       content):
    path = tmp_path / "tiktok_demo.json"
    if content is not None:
        path.write_bytes(content)
    monkeypatch.setattr(tiktok, "DEMO_ACCOUNT_FILE", path)
    with caplog.at_level(logging.WARNING, logger="uvicorn.error.glow.tiktok"):
        assert me_tiktok(client) == OFF
        assert connect(client).json()["code"] == "tiktok_not_configured"
        assert client.delete("/api/tiktok").status_code == 204
        assert me_tiktok(client) == OFF
    warnings = [rec.getMessage() for rec in caplog.records if rec.name == "uvicorn.error.glow.tiktok"]
    assert len(warnings) == 1 and warnings[0].startswith("TikTok demo mode is off: cannot use tiktok_demo.json")


def test_a_directory_instead_of_the_file_turns_demo_off(client, demo, monkeypatch, tmp_path):
    monkeypatch.setattr(tiktok, "DEMO_ACCOUNT_FILE", tmp_path)
    assert me_tiktok(client) == OFF


def test_a_file_broken_after_connecting_hides_the_connection(client, demo, monkeypatch, tmp_path):
    connect(client)
    monkeypatch.setattr(tiktok, "DEMO_ACCOUNT_FILE", tmp_path / "gone.json")
    assert me_tiktok(client) == OFF


# --- trust: a demo connection proves nothing --------------------------------------------------------------------------

@pytest.fixture
def tiktok_site(monkeypatch):
    """TikTok's public pages answer for CANONICAL (the fake of tests/test_posts.py): no network."""
    monkeypatch.setattr(posts, "urllib_get", FakeTikTok({OEMBED_OF_CANONICAL: ok_json(OEMBED_ANSWER),
                                                         CANONICAL: FOUND_PAGE}))


def link_and_refresh(client, monkeypatch) -> tuple[str, dict]:
    """Link CANONICAL to a new finished clip of the signed-in fan, then let the stats job refresh it an hour later.
    Returns the clip id and the Post."""
    clip_id = finished_clip(client, monkeypatch)
    r = client.post(f"/api/clips/{clip_id}/posts", json={"url": CANONICAL})
    assert r.status_code == 201, r.text
    post = r.json()
    later = parse_iso(post["linked_at"]) + timedelta(hours=1)
    assert stats.run_once(now=later) == 1
    return clip_id, post


def perks_summary(client) -> dict:
    """What the fan's perks are, without ids, codes or times: unlocked (perk, demo) and locked (perk, progress)."""
    body = client.get("/api/me/perks").json()
    return {"unlocked": sorted((p["perk_id"], p["demo"]) for p in body["unlocked"]),
            "locked": sorted((p["perk_id"], json.dumps(p["progress"])) for p in body["locked"])}


def test_a_demo_connection_leaves_posts_unverified_and_stats_simulated(owned, demo, monkeypatch, tiktok_site):
    monkeypatch.setenv("GLOW_STATS_SIMULATED", "1")
    assert connect(owned).status_code == 302 and me_tiktok(owned)["connected"]
    user_id = owned.get("/api/me").json()["user"]["id"]

    clip_id, post = link_and_refresh(owned, monkeypatch)
    assert post["verified"] is False
    row = db.connect().execute("SELECT verified FROM clip_posts WHERE id = ?", (post["id"],)).fetchone()
    assert row["verified"] == 0
    sources = [r["source"] for r in db.connect().execute("SELECT source FROM post_stats WHERE post_id = ?",
                                                         (post["id"],)).fetchall()]
    assert sources == ["simulated", "simulated"]                    # at link time, and the job's refresh
    body = owned.get(f"/api/clips/{clip_id}/posts/{post['id']}/stats").json()
    assert body["source"] == "simulated" and {s["source"] for s in body["history"]} == {"simulated"}
    assert owned.get("/api/me/stats").json()["simulated"] is True
    assert owned.get(f"/api/clips/{clip_id}").json()["posts"][0]["verified"] is False
    assert stats.connected_owners([user_id]) == set()               # the stats never see a demo connection
    assert me_tiktok(owned) == DEMO_CONNECTED                       # still connected, and still nothing verified


def test_a_demo_connection_does_not_change_the_perks(owned, demo, monkeypatch, tiktok_site):
    """The same post, linked once by a fan with the demo connection and once by a fan without: the same perks."""
    monkeypatch.setenv("GLOW_STATS_SIMULATED", "1")
    connect(owned)
    clip_id, post = link_and_refresh(owned, monkeypatch)
    connected = perks_summary(owned)
    assert owned.delete(f"/api/clips/{clip_id}/posts/{post['id']}").status_code == 204   # free the video

    sign_up_fan(owned, "bogdan@yahoo.com")                          # never connects
    link_and_refresh(owned, monkeypatch)
    assert me_tiktok(owned) == DEMO
    assert perks_summary(owned) == connected
    assert connected["unlocked"]                                    # the link did unlock something to compare


# --- what a demo connection shows: DEMO flags only, computed at answer time --------------------------------------------

def test_a_demo_connection_shows_posts_as_demo_verified_and_stats_as_demo_tiktok(owned, demo, monkeypatch, tiktok_site):
    monkeypatch.setenv("GLOW_STATS_SIMULATED", "1")
    clip_id, post = link_and_refresh(owned, monkeypatch)
    stats_url = f"/api/clips/{clip_id}/posts/{post['id']}/stats"
    assert post["demo_verified"] is False and owned.get(stats_url).json()["demo_tiktok"] is False   # not connected yet

    connect(owned)
    shown = owned.get(f"/api/clips/{clip_id}").json()["posts"][0]
    body = owned.get(stats_url).json()
    assert (shown["verified"], shown["demo_verified"]) == (False, True)
    assert (body["demo_tiktok"], body["source"]) == (True, "simulated")
    assert owned.get("/api/posts").json()["posts"][0]["demo_verified"] is True
    row = db.connect().execute("SELECT verified FROM clip_posts WHERE id = ?", (post["id"],)).fetchone()
    assert row["verified"] == 0                                       # nothing stored

    assert owned.delete("/api/tiktok").status_code == 204
    assert owned.get(f"/api/clips/{clip_id}").json()["posts"][0]["demo_verified"] is False
    assert owned.get(stats_url).json()["demo_tiktok"] is False


def test_the_demo_flags_are_the_fans_own_and_off_without_demo_mode(owned, demo, monkeypatch, tiktok_site):
    monkeypatch.setenv("GLOW_STATS_SIMULATED", "1")
    connect(owned)
    clip_id, post = link_and_refresh(owned, monkeypatch)
    user_id = owned.get("/api/me").json()["user"]["id"]
    assert tiktok.demo_connected(user_id) is True and tiktok.demo_connected("u_someoneelse") is False
    monkeypatch.setenv("GLOW_TIKTOK_DEMO", "0")
    assert owned.get(f"/api/clips/{clip_id}").json()["posts"][0]["demo_verified"] is False
    assert tiktok.demo_connected(user_id) is False
