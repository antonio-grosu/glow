"""ECHO learns (BE-27): proposals of edit settings, staff apply and revert them, POW and HOOK read them.

- settings  glow/style_params.py: version 0 is today's rules, the bounds, active() without a database
- propose   glow/agents/echo.py: the best group per setting, a group under 5 clips never drives a value, the sentences,
            SIMULAT, not_enough_data
- storage   apply / revert / history (migration 017), the last apply wins and both are in the history, also from two
            threads at once
- API       the four endpoints through real requests, 401 / 403 / 404 / 409
- footage   version 0 gives exactly origin/main's EDLs on the six synthetic phones; every bound still gives a valid
            edit with the fan >= 60%, and each setting does what it says; the orchestrator records the version in
            glow.json, and revert gives today's edit again
"""
from __future__ import annotations

import copy
import hashlib
import json
import threading
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from glow import api, auth, orchestrator, style_params, users
from glow import db as database
from glow import edl as E
from glow.agents import echo
from glow.agents import hook as HOOK
from glow.agents import pow as POW
from tests.conftest import FANS, ROOT, needs_footage, sign_up_fan

PASSWORD = "Costinesti-2026 drop"
STAFF = [("ioana@beachplease.ro", "Ioana"), ("mihai@beachplease.ro", "Mihai")]
V0 = style_params.V0


# ------------------------------------------------------------------ settings
def test_version_0_is_todays_rules():
    assert V0 == {"hook_order": None, "shot_beats": POW.SCALE_SHOT_BEATS, "target_duration_s": None,
                  "official_share_at_drop": pytest.approx(1 - E.MIN_FAN_POV)}
    assert max(E.MIN_FAN_POV, 1 - V0["official_share_at_drop"]) == E.MIN_FAN_POV     # POW's limit, exactly
    assert style_params.HOOK_KINDS == tuple(HOOK.TEMPLATES) == tuple(k for k in echo.HOOK_TYPES if k != "none")
    assert style_params.check(None) == style_params.check({}) == V0


def test_missing_settings_get_todays_value():
    assert style_params.check({"shot_beats": 3}) == {**V0, "shot_beats": 3}
    assert style_params.check({"hook_order": ("singing", "scream")})["hook_order"] == ["singing", "scream"]


@pytest.mark.parametrize("params", [
    {"shot_beats": 2}, {"shot_beats": 4}, {"shot_beats": 3.0}, {"target_duration_s": 10}, {"target_duration_s": 60},
    {"official_share_at_drop": 0}, {"official_share_at_drop": 0.4},
    *({"hook_order": [k]} for k in style_params.HOOK_KINDS), {"hook_order": list(style_params.HOOK_KINDS)}])
def test_every_bound_is_allowed(params):
    assert style_params.check(params) == {**V0, **{k: (list(v) if k == "hook_order" else v) for k, v in params.items()}}


@pytest.mark.parametrize("params, words", [
    ({"shot_beats": 1}, "shot_beats must be between 2 and 4, not 1"),
    ({"shot_beats": 5}, "shot_beats must be between 2 and 4, not 5"),
    ({"shot_beats": 2.5}, "whole number of beats"),
    ({"shot_beats": True}, "must be a number"),
    ({"shot_beats": "3"}, "must be a number"),
    ({"target_duration_s": 9.9}, "target_duration_s must be between 10 and 60, not 9.9"),
    ({"target_duration_s": 61}, "between 10 and 60"),
    ({"target_duration_s": float("nan")}, "must be a number"),
    ({"official_share_at_drop": 0.41}, "official_share_at_drop must be between 0 and 0.4, not 0.41"),
    ({"official_share_at_drop": -0.1}, "between 0 and 0.4"),
    ({"hook_order": []}, "non-empty list"),
    ({"hook_order": "scream"}, "non-empty list"),
    ({"hook_order": ["scream", "dance"]}, "HOOK knows no moment 'dance'"),
    ({"hook_order": ["scream", "scream"]}, "twice"),
    ({"loudness": -10}, "unknown setting(s): loudness"),
])
def test_out_of_bounds_is_refused_in_plain_words(params, words):
    with pytest.raises(style_params.BadParams) as e:
        style_params.check(params)
    assert words in str(e.value)


def test_without_a_database_the_settings_are_version_0_and_no_file_is_made(tmp_path):
    assert not database.path().exists()
    assert style_params.active() == {"version": 0, "simulated": False, "params": V0}
    assert not database.path().exists()


def test_a_database_without_the_table_gives_version_0():
    database.connect().execute("CREATE TABLE something (x)")
    assert style_params.active()["version"] == 0


def _scale(a: int, b: int, rise: float) -> dict:
    return {"a": a, "b": b, "kind": "official", "role": "wide", "drop": a / POW.FPS, "rise": rise, "reason": "scale"}


def test_version_0_keeps_the_fan_limit_at_60_percent_exactly():
    """POW's fan limit from the settings, on constructed shots in a 300-frame window: version 0 keeps 35% and 38%
    official (as main does) and drops the weakest scale shot only at 45%. (38%: with a 65% limit it would be dropped.)"""
    assert POW.fan_limit(V0) == E.MIN_FAN_POV
    assert POW.fan_limit({**V0, "official_share_at_drop": 0.2}) == pytest.approx(0.8)
    assert POW.fan_limit({**V0, "official_share_at_drop": 0}) == 1.0
    for official, kept in ((105, 2), (114, 2), (135, 1)):                 # 35%, 38%, 45% of 300 frames
        shots = [_scale(30, 30 + official - 60, rise=9.0), _scale(200, 260, rise=5.0)]
        notes: list[str] = []
        out = POW._keep_fan_share(shots, (0, 300), [], notes, min_fan=POW.fan_limit(V0))
        assert len(out) == kept, official
        if kept == 1:
            assert out[0]["rise"] == 9.0                                  # the weaker drop goes
            assert notes == ["scale shot at the drop 6.7 s dropped to keep the fan >= 60%"]
    notes = []
    POW._keep_fan_share([_scale(30, 60, 9.0)], (0, 300), [], notes, min_fan=POW.fan_limit({**V0, "official_share_at_drop": 0.05}))
    assert notes == ["scale shot at the drop 1.0 s dropped to keep official footage <= 5% (ECHO's setting)"]


# ------------------------------------------------------------------ propose
def row(hook="scream_drop", duration="15–30 s", cut="1–2 s", official="1–20%", views=1000, simulated=True,
        festival="beachplease") -> dict:
    features = {"hook_type": hook, "duration_bucket": duration, "cut_len_bucket": cut, "official_bucket": official,
                "slow_motion": False}
    return echo.insight_row(features, views, views // 100, festival, simulated=simulated)


def test_the_simulated_proposal():
    out = echo.propose(echo.insights(echo.load_simulated(), "simulated"))
    assert (out["simulated"], out["source"], out["festival"]) == (True, "simulated", None)
    # the generator's invented effects: scream at the drop 1.40 > scream 1.15 > chorus 1.08 > 1 > the rest;
    # 15-30 s 1.08 (with up to 15 s 1.12, but more long clips around it); 1-20% official 1.12; shot length: no value
    assert out["params"] == {"hook_order": ["scream_drop", "scream", "singing_chorus"], "shot_beats": 2,
                             "target_duration_s": 22.0, "official_share_at_drop": 0.2}
    assert [e["setting"] for e in out["evidence"]] == list(style_params.SETTINGS)
    for e in out["evidence"]:
        assert set(e) == {"setting", "value", "groups", "n", "vs_overall", "sentence"}
        assert e["value"] == out["params"][e["setting"]]
        assert e["sentence"].endswith(".") and "datele simulate din toate festivalurile" in e["sentence"]
        assert all(set(g) == {"value", "label", "n", "vs_overall", "low_sample"} for g in e["groups"])
        if e["setting"] != "shot_beats":
            assert e["n"] >= echo.MIN_N and e["vs_overall"] > 1
            assert f"(n = {e['n']}, SIMULAT)" in e["sentence"]
    hook = out["evidence"][0]
    assert hook["sentence"].startswith("În datele simulate din toate festivalurile, clipurile care încep cu țipătul "
                                       "de la drop au de 1,33 ori mai multe vizualizări")
    assert "HOOK deschide întâi cu: țipătul de la drop, un țipăt, refrenul cântat" in hook["sentence"]
    shots = out["evidence"][1]
    assert (shots["n"], shots["vs_overall"]) == (None, None)
    assert "(n = 263, SIMULAT), dar GLOW nu are încă o setare care să scurteze cadrele" in shots["sentence"]
    assert "rămâne valoarea de azi: cadrul larg de la drop ține 2 bătăi" in shots["sentence"]
    assert "POW țintește 22 s" in out["evidence"][2]["sentence"] and "niciodată prin vorbit" in out["evidence"][2]["sentence"]
    assert "cel mult 20% din clip; fanul rămâne cel puțin 60%" in out["evidence"][3]["sentence"]


@pytest.mark.parametrize("festival", [None, *echo.FESTIVALS])
def test_no_proposal_ever_changes_shot_beats(festival):
    """The evidence is the clip's average shot, which shot_beats does not move: it stays today's in every proposal."""
    try:
        out = echo.propose(echo.insights(echo.load_simulated(), "simulated", festival))
    except echo.NotEnoughData:
        return
    assert out["params"]["shot_beats"] == V0["shot_beats"]
    assert out["festival"] == festival
    name = "toate festivalurile" if festival is None else f"festivalului {echo.festivals.BY_ID[festival].name}"
    assert all(name in e["sentence"] for e in out["evidence"])
    for best in ("< 1 s", "1–2 s", "2–4 s", "> 4 s"):     # whichever shot length performs
        rows = [row(cut=best, hook="scream", views=4000) for _ in range(6)] + [row(cut="> 4 s" if best != "> 4 s" else "< 1 s",
                                                                                   hook="singing", views=500) for _ in range(8)]
        assert echo.propose(echo.insights(rows, "simulated"))["params"]["shot_beats"] == V0["shot_beats"]


def test_a_too_large_group_on_a_festival_slice_says_so():
    """On one festival's simulated slice a group needs 20 clips and 20 outside it: the sentence says both."""
    rows = [row(hook="scream", duration="15–30 s", views=5000, festival="galaxia") for _ in range(20)]
    rows += [row(hook="singing", duration="15–30 s", views=3000, festival="galaxia") for _ in range(10)]
    rows += [row(hook="singing", duration="≤15 s", views=500, festival="galaxia") for _ in range(15)]
    out = echo.propose(echo.insights(rows, "simulated", "galaxia"))
    assert out["params"]["hook_order"] == ["scream"]                     # n = 20, 25 outside: drives a value
    target = out["evidence"][2]
    assert {g["value"]: g["n"] for g in target["groups"]}["15–30 s"] == 30                # x1.67, but 15 outside
    assert target["value"] is None and target["n"] is None
    assert "(cel puțin 20 în grup și 20 în afara lui)" in target["sentence"]
    assert target["sentence"].startswith("Lungimea clipului: în datele simulate ale festivalului Galaxia niciun grup")


def test_a_group_under_5_clips_never_drives_a_value():
    # 4 clips opening with cheering have 50x the views: n = 4 < 5, so cheering is not in the order
    rows = [row(hook="cheering", views=50_000) for _ in range(4)]
    rows += [row(hook="scream", views=3000) for _ in range(6)] + [row(hook="singing", views=500) for _ in range(10)]
    out = echo.propose(echo.insights(rows, "simulated"))
    assert out["params"]["hook_order"] == ["scream"]
    assert {g["value"]: g["low_sample"] for g in out["evidence"][0]["groups"]}["cheering"] is True
    # every group under 5: nothing to learn from
    with pytest.raises(echo.NotEnoughData):
        echo.propose(echo.insights([row(hook=k, views=100 * i) for i, k in enumerate(style_params.HOOK_KINDS)], "simulated"))


def test_a_setting_with_nothing_to_learn_keeps_todays_value():
    # every clip has the same length, shots and official share: only the opening moment differs
    rows = [row(hook="singing", views=3000) for _ in range(5)] + [row(hook="scream", views=1000) for _ in range(5)]
    out = echo.propose(echo.insights(rows, "simulated"))
    assert out["params"] == {**V0, "hook_order": ["singing"]}
    kept = out["evidence"][1:]
    assert all(e["n"] is None and e["vs_overall"] is None and "rămâne" in e["sentence"] for e in kept)
    assert kept[0]["value"] == 2 and "2 bătăi" in kept[0]["sentence"]
    assert "niciun grup cu destule clipuri (cel puțin 5) nu bate clipul obișnuit" in kept[1]["sentence"]


def test_opening_with_no_moment_is_never_proposed():
    rows = [row(hook="none", views=9000) for _ in range(5)] + [row(hook="scream", views=3000) for _ in range(5)]
    rows += [row(hook="singing", views=500) for _ in range(10)]
    assert echo.propose(echo.insights(rows, "simulated"))["params"]["hook_order"] == ["scream"]


def test_real_stats_are_not_labelled_simulated():
    rows = [row(hook="singing", views=3000, simulated=False) for _ in range(5)]
    rows += [row(hook="scream", views=1000, simulated=False) for _ in range(5)]
    out = echo.propose(echo.insights(rows, "real"))
    assert out["simulated"] is False
    assert "(n = 5)" in out["evidence"][0]["sentence"] and "SIMULAT" not in json.dumps(out, ensure_ascii=False)
    assert out["evidence"][0]["sentence"].startswith("În datele reale din toate festivalurile, ")


def test_not_enough_data():
    with pytest.raises(echo.NotEnoughData):                     # no real rows yet
        echo.propose(echo.insights(echo.rows_for("real"), "real"))
    with pytest.raises(echo.NotEnoughData):                     # 24 simulated clips: no group of 20 with 20 outside
        echo.propose(echo.insights(echo.load_simulated(), "simulated", "kpopdays"))


# ------------------------------------------------------------------ storage
@pytest.fixture
def staff_ids(db) -> list[str]:
    return [users.create_user(email, PASSWORD, role="staff", display_name=name)["id"] for email, name in STAFF]


def _propose(simulated: bool = True, **params) -> int:
    with database.transaction() as conn:
        return style_params.store_proposal(conn, {**V0, **params}, [], simulated, auth.utc_now())


def _apply(version: int, user: str):
    with database.transaction() as conn:
        return style_params.apply(conn, version, user, auth.utc_now())


def _revert(user: str):
    with database.transaction() as conn:
        return style_params.revert(conn, user, auth.utc_now())


def test_migration_017_has_version_0(db):
    row = db.execute("SELECT * FROM echo_params").fetchone()
    assert (row["version"], row["params"], row["evidence"], row["simulated"], row["applied_at"]) == (0, "{}", "[]", 0, None)
    assert style_params.active() == {"version": 0, "simulated": False, "params": V0}


def test_a_proposal_changes_nothing_until_applied(staff_ids):
    v = _propose(shot_beats=4)
    assert v == 1 and style_params.active()["version"] == 0
    assert _apply(v, staff_ids[0]) == 1
    assert style_params.active() == {"version": 1, "simulated": True, "params": {**V0, "shot_beats": 4}}


def test_revert_goes_back_one_version_at_a_time(staff_ids):
    a, b = _propose(shot_beats=3), _propose(shot_beats=4)
    _apply(a, staff_ids[0])
    _apply(b, staff_ids[1])
    assert _revert(staff_ids[0]) == a and style_params.active()["version"] == a
    assert _revert(staff_ids[0]) == 0 and style_params.active()["version"] == 0
    assert _revert(staff_ids[0]) is None                                 # nothing to revert
    assert _apply(99, staff_ids[0]) is None                              # no such version


def test_two_staff_applying_the_same_version_both_show_and_one_revert_goes_back(staff_ids):
    a, b = _propose(shot_beats=3), _propose(shot_beats=4)
    _apply(a, staff_ids[0])
    _apply(b, staff_ids[0])
    _apply(b, staff_ids[1])
    history = style_params.overview(database.connect())["history"]
    assert [(h["version"], h["action"], h["by"]["display_name"]) for h in history] == [
        (b, "apply", "Mihai"), (b, "apply", "Ioana"), (a, "apply", "Ioana")]
    assert style_params.overview(database.connect())["active"]["applied_by"]["display_name"] == "Mihai"   # the latest
    assert _revert(staff_ids[0]) == a                                    # not b again


def test_applying_from_two_threads_at_once_the_last_one_wins_and_both_are_in_the_history(staff_ids):
    a, b = _propose(shot_beats=3), _propose(shot_beats=4)
    barrier, out = threading.Barrier(2), {}

    def worker(version, user):
        barrier.wait()
        try:
            out[version] = _apply(version, user)
        finally:
            database.close()

    threads = [threading.Thread(target=worker, args=(a, staff_ids[0])), threading.Thread(target=worker, args=(b, staff_ids[1]))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert out == {a: a, b: b}
    log = database.connect().execute("SELECT version FROM echo_params_log ORDER BY seq").fetchall()
    assert sorted(r["version"] for r in log) == [a, b]
    assert style_params.active()["version"] == log[-1]["version"]       # the later one


def test_revert_names_the_version_it_undoes(staff_ids):
    a, b = _propose(shot_beats=3), _propose(shot_beats=4)
    _apply(a, staff_ids[0])
    _apply(b, staff_ids[0])
    with database.transaction() as conn:                                 # two staff revert "b" at the same moment
        assert style_params.revert(conn, staff_ids[0], auth.utc_now(), version=b) == a
    with pytest.raises(style_params.NotActive) as e, database.transaction() as conn:
        style_params.revert(conn, staff_ids[1], auth.utc_now(), version=b)
    assert (e.value.version, e.value.active) == (b, a) and style_params.active()["version"] == a   # a stays


def test_a_version_past_sqlites_range_is_no_version(staff_ids):
    assert _apply(2**63, staff_ids[0]) is None and _apply(-1, staff_ids[0]) is None


def test_version_0_can_be_applied_too(staff_ids):
    _apply(_propose(shot_beats=4), staff_ids[0])
    assert _apply(0, staff_ids[1]) == 0 and style_params.active()["params"] == V0
    assert _revert(staff_ids[1]) == 1


# ------------------------------------------------------------------ API
@pytest.fixture
def client():
    with TestClient(api.app) as c:
        yield c


def _staff_client(email: str, name: str) -> TestClient:
    users.create_user(email, PASSWORD, role="staff", display_name=name)
    c = TestClient(api.app)
    r = c.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200
    return c


@pytest.fixture
def staff(client):
    return _staff_client(*STAFF[0])


ENDPOINTS = [("post", "/api/staff/echo/proposals", {"source": "simulated"}), ("post", "/api/staff/echo/proposals/1/apply", None),
             ("post", "/api/staff/echo/revert", None), ("get", "/api/staff/echo/params", None)]


@pytest.mark.parametrize("method, path, body", ENDPOINTS)
def test_401_without_a_session_and_403_for_a_fan(client, method, path, body):
    r = getattr(client, method)(path, **({"json": body} if body else {}))
    assert r.status_code == 401 and r.json()["code"] == "not_signed_in"
    sign_up_fan(client)
    r = getattr(client, method)(path, **({"json": body} if body else {}))
    assert r.status_code == 403 and r.json() == {"detail": "only festival staff can do this", "code": "forbidden"}


def test_propose_apply_params_revert_through_the_api(staff):
    r = staff.post("/api/staff/echo/proposals", json={"source": "simulated", "festival": None})
    assert r.status_code == 201
    body = r.json()
    assert set(body) == {"version", "params", "evidence", "simulated", "source", "festival"}
    assert (body["version"], body["simulated"], body["source"], body["festival"]) == (1, True, "simulated", None)
    assert body["params"] == echo.propose(echo.insights(echo.load_simulated(), "simulated"))["params"]
    assert staff.get("/api/staff/echo/params").json()["active"]["version"] == 0     # proposed, not applied

    r = staff.post("/api/staff/echo/proposals/1/apply")
    assert r.status_code == 200 and r.json() == {"active": 1}
    p = staff.get("/api/staff/echo/params").json()
    active = p["active"]
    assert (active["version"], active["simulated"], active["label"], active["params"]) == (1, True, "SIMULAT", body["params"])
    assert (active["source"], active["festival"]) == ("simulated", None)
    assert active["evidence"] == body["evidence"] and active["applied_by"]["display_name"] == "Ioana"
    assert active["applied_at"].endswith("Z") and active["proposed_at"].endswith("Z")
    assert [(h["version"], h["action"], h["by"]["display_name"], h["simulated"], h["source"], h["festival"])
            for h in p["history"]] == [(1, "apply", "Ioana", True, "simulated", None)]
    assert "@" not in json.dumps(p)                                                 # no email address

    r = staff.post("/api/staff/echo/revert")
    assert r.status_code == 200 and r.json() == {"active": 0}
    p = staff.get("/api/staff/echo/params").json()
    assert p["active"]["version"] == 0 and p["active"]["params"] == V0 and p["active"]["label"] is None
    assert [h["action"] for h in p["history"]] == ["revert", "apply"]
    r = staff.post("/api/staff/echo/revert")
    assert r.status_code == 409 and r.json()["code"] == "nothing_to_revert"


def test_two_staff_apply_at_once_the_last_wins_and_the_history_shows_both(staff):
    other = _staff_client(*STAFF[1])
    for _ in range(2):
        assert staff.post("/api/staff/echo/proposals", json={"source": "simulated"}).status_code == 201
    assert staff.post("/api/staff/echo/proposals/1/apply").json() == {"active": 1}
    assert other.post("/api/staff/echo/proposals/2/apply").json() == {"active": 2}
    p = staff.get("/api/staff/echo/params").json()
    assert p["active"]["version"] == 2 and p["active"]["applied_by"]["display_name"] == "Mihai"
    assert [(h["version"], h["by"]["display_name"]) for h in p["history"]] == [(2, "Mihai"), (1, "Ioana")]


@pytest.mark.parametrize("body, status, code", [
    ({"source": "real"}, 409, "not_enough_data"),
    ({"source": "simulated", "festival": "kpopdays"}, 409, "not_enough_data"),
    ({"source": "nonsense"}, 400, "bad_source"),
    ({}, 400, "bad_source"),
    ({"source": "simulated", "festival": "untold"}, 400, "unknown_festival"),
    *(({"source": "simulated", "festival": f}, 400, "unknown_festival") for f in (0, False, "", [], {})),
])
def test_proposal_errors(staff, body, status, code):
    r = staff.post("/api/staff/echo/proposals", json=body)
    assert r.status_code == status and r.json()["code"] == code, r.text
    assert database.connect().execute("SELECT count(*) AS n FROM echo_params").fetchone()["n"] == 1   # nothing stored


def test_apply_an_unknown_version_is_404(staff):
    r = staff.post("/api/staff/echo/proposals/7/apply")
    assert r.status_code == 404 and r.json() == {"detail": "no edit settings version 7", "code": "not_found"}
    for version in (2**63, 99999999999999999999):                       # past SQLite's INTEGER: no version, not 500
        r = staff.post(f"/api/staff/echo/proposals/{version}/apply")
        assert r.status_code == 404 and r.json()["code"] == "not_found"


def test_a_festival_proposal_records_its_slice(staff):
    r = staff.post("/api/staff/echo/proposals", json={"source": "simulated", "festival": "beachplease"})
    assert r.status_code == 201
    body = r.json()
    assert (body["source"], body["festival"]) == ("simulated", "beachplease")
    assert all("datele simulate ale festivalului Beach, Please!" in e["sentence"] for e in body["evidence"])
    staff.post(f"/api/staff/echo/proposals/{body['version']}/apply")
    p = staff.get("/api/staff/echo/params").json()
    assert (p["active"]["source"], p["active"]["festival"]) == ("simulated", "beachplease")
    assert (p["history"][0]["source"], p["history"][0]["festival"]) == ("simulated", "beachplease")


def test_revert_with_the_version_it_means(staff):
    other = _staff_client(*STAFF[1])
    for _ in range(2):
        staff.post("/api/staff/echo/proposals", json={"source": "simulated"})
    staff.post("/api/staff/echo/proposals/1/apply")
    staff.post("/api/staff/echo/proposals/2/apply")
    assert staff.post("/api/staff/echo/revert", json={"version": 2}).json() == {"active": 1}
    r = other.post("/api/staff/echo/revert", json={"version": 2})                   # pressed at the same moment
    assert r.status_code == 409 and r.json() == {"detail": "version 2 is no longer active: version 1 is",
                                                  "code": "version_not_active", "active": 1}
    assert staff.get("/api/staff/echo/params").json()["active"]["version"] == 1      # 1 stays
    for bad in ({"version": "2"}, {"version": True}, {"version": 1.5}):
        r = staff.post("/api/staff/echo/revert", json=bad)
        assert r.status_code == 400 and r.json()["code"] == "invalid_request"
    r = staff.post("/api/staff/echo/revert", content=b"version=1", headers={"Content-Type": "text/plain"})
    assert r.status_code == 400 and r.json()["code"] == "invalid_request"            # a body must be JSON
    assert staff.post("/api/staff/echo/revert").json() == {"active": 0}              # no body: as before
    r = staff.post("/api/staff/echo/revert", json={"version": 1})
    assert r.status_code == 409 and r.json()["code"] == "nothing_to_revert"


# ------------------------------------------------------------------ footage: version 0 = today, the bounds, the runs
# sha256 (first 16 hex) of POW's EDL and HOOK's EDL per phone, written by origin/main d068cfd's own code (POW.run, then
# HOOK.plan with footage/metadata.json) in the glow-backend image on Linux x86-64, the synthetic footage of
# scripts/use_synthetic_footage.py; the near stem's folder is left out (each run has its own). If the synthetic footage
# is regenerated these change: regenerate them with origin/main's code, never with this branch's.
TODAY = {
    "fan_01": ("f03c24a01f81df86", "a76bf15f8dfe0542"),
    "fan_02": ("6e1e13e687e5a5d1", "185767fff2caa906"),
    "fan_03": ("0a566a3cb1c7df36", "f3bb56f4b0d1b973"),
    "fan_04": ("1d74e7e7b83c10df", "a1cc4c7ff8d73363"),
    "fan_05": ("963a96c0f3935883", "65a417c75cdb535c"),
    "fan_06": ("1350eec90af19c5a", "297ea023807a570c"),
}
META = json.loads((ROOT / "footage" / "metadata.json").read_text()) if (ROOT / "footage" / "metadata.json").exists() else {}


def signature(edl: dict) -> str:
    e = copy.deepcopy(edl)
    e.pop("metrics", None)
    if e.get("audio", {}).get("near_stem"):
        e["audio"]["near_stem"] = Path(e["audio"]["near_stem"]).name
    return hashlib.sha256(json.dumps(e, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def clip(fan: str) -> Path:
    return ROOT / "footage" / "fans" / f"{fan}.mp4"


@pytest.fixture(scope="session")
def plan_inputs(pow_runs, tmp_path_factory):
    """POW.plan's inputs per phone (music and LOOK as POW.run measures them), caught once: {fan: (sync, sent, music, look)}."""
    out = {}
    original = POW.plan
    for fan, (sync, sent, _) in pow_runs.items():
        def spy(clip_, sync_, sent_, music, look, metadata, params=None, fan=fan):
            out[fan] = (sync_, sent_, music, look)
            return original(clip_, sync_, sent_, music, look, metadata, params)
        POW.plan = spy
        try:
            POW.run(clip(fan), sync=sync, sent=sent, run_dir=tmp_path_factory.mktemp(f"echo_{fan}"), plot=False)
        finally:
            POW.plan = original
    return out


def edit(plan_inputs, fan: str, params: dict | None) -> tuple[dict, dict, dict]:
    """POW then HOOK with these settings, as POW.run and the orchestrator chain them: (POW result, HOOK result, EDL)."""
    sync, sent, music, look = plan_inputs[fan]
    p = POW.plan(clip(fan), sync, sent, music, look, META, params)
    edl, drops = p.pop("edl"), p.pop("drops")
    pow_res = {**p, "music": {"drops": drops}, "look": {"unusable": look["unusable"]}, "_edl": edl}
    hook = HOOK.plan(clip(fan), sync, sent, pow_res, META, params)
    return pow_res, hook, hook["_edl"]


@needs_footage
@pytest.mark.parametrize("fan", FANS)
def test_version_0_gives_exactly_todays_edls(pow_runs, plan_inputs, fan):
    sync, sent, pow_res = pow_runs[fan]
    assert (signature(pow_res["_edl"]), signature(HOOK.plan(clip(fan), sync, sent, pow_res, META)["_edl"])) == TODAY[fan]
    pow_v0, _, edl_v0 = edit(plan_inputs, fan, dict(V0))                 # version 0 passed explicitly
    assert (signature(pow_v0["_edl"]), signature(edl_v0)) == TODAY[fan]


CORNERS = [{"shot_beats": 2}, {"shot_beats": 4}, {"target_duration_s": 10}, {"target_duration_s": 60},
           {"official_share_at_drop": 0}, {"official_share_at_drop": 0.4},
           *({"hook_order": [k]} for k in style_params.HOOK_KINDS),
           *({"shot_beats": b, "target_duration_s": t, "official_share_at_drop": o, "hook_order": [k]}
             for b, t, o, k in [(2, 10, 0, "scream"), (4, 60, 0.4, "cheering"), (4, 10, 0.4, "singing_chorus"),
                                (2, 60, 0, "singing"), (4, 10, 0, "scream_drop"), (2, 60, 0.4, "scream")])]


@needs_footage
@pytest.mark.parametrize("fan", FANS)
def test_every_bound_still_gives_a_valid_edit_with_the_fan_the_spine(plan_inputs, fan):
    for params in CORNERS:
        pow_res, hook, edl = edit(plan_inputs, fan, params)
        assert E.validate(edl) == [], (fan, params)
        assert E.compute_metrics(E.parse(edl))["fan_pov_ratio"] >= E.MIN_FAN_POV, (fan, params)
        assert all(s.speed in (0.5, 1.0) for s in E.parse(edl).segments)          # nothing faster, nothing new


def _official(edl: dict, roles=("drone.mp4", "behind.mp4")) -> list[dict]:
    return [s for s in edl["segments"] if s["source"].startswith("official:") and s["source"].split(":")[1] in roles]


@needs_footage
def test_shot_beats_sets_the_scale_shot_at_the_drop(plan_inputs):
    beat = 60 / plan_inputs["fan_01"][2]["bpm"]
    for beats in (2, 3, 4):
        scale = _official(edit(plan_inputs, "fan_01", {"shot_beats": beats})[2])
        assert scale and all(abs((s["out_s"] - s["in_s"]) - beats * beat) <= 1.5 / POW.FPS for s in scale), beats


@needs_footage
@pytest.mark.parametrize("fan", FANS)
def test_target_duration_moves_the_window_towards_it(plan_inputs, fan):
    """choose_window: never further from the target than today's window (which it could also have chosen). The final
    window: the rules after it (room for the slow motion, a bar back on the fan) may still add up to about a second."""
    sync, sent, music, look = plan_inputs[fan]
    n = POW._f(POW.probe(str(clip(fan)))["duration"])
    beats = sorted({POW._f(t) for t in music["beats"] if 0 <= POW._f(t) <= n})
    args = (POW.value_per_frame(sent, n), beats, sent.get("peaks", []), POW._f(60.0 / music["bpm"]))
    a0, b0, _ = POW.choose_window(*args)
    today = edit(plan_inputs, fan, None)[0]["window"]["seconds"]
    for target in (10, 15, 22, 45, 60):
        a, b, _ = POW.choose_window(*args, target_s=target)
        assert abs((b - a) / POW.FPS - target) <= abs((b0 - a0) / POW.FPS - target) + 1e-9, (fan, target)
        window = edit(plan_inputs, fan, {"target_duration_s": target})[0]["window"]
        assert abs(window["seconds"] - target) <= abs(today - target) + 1.0, (fan, target, window, today)
        assert f"aimed at {target} s" in window["why"]


@needs_footage
def test_official_share_caps_the_scale_shots_never_the_stage_camera_over_a_blocked_view(plan_inputs):
    none = edit(plan_inputs, "fan_01", {"official_share_at_drop": 0})[2]
    assert _official(none) == []                                                  # no scale shot at the drops
    assert _official(none, ("stage_cam.mp4",))                                    # the blocked view stays covered
    for share in (0.05, 0.1, 0.2, 0.4):
        _, _, edl = edit(plan_inputs, "fan_01", {"official_share_at_drop": share})
        m = E.compute_metrics(E.parse(edl))
        cover = sum(s["out_s"] - s["in_s"] for s in _official(edl, ("stage_cam.mp4",)))
        assert 1 - m["fan_pov_ratio"] <= max(share, cover / m["duration_s"]) + 0.01, share


@needs_footage
@pytest.mark.parametrize("fan", FANS)
def test_the_target_never_takes_in_talking_todays_window_leaves_out(plan_inputs, fan):
    sync, sent, music, look = plan_inputs[fan]
    n = POW._f(POW.probe(str(clip(fan)))["duration"])
    beats = sorted({POW._f(t) for t in music["beats"] if 0 <= POW._f(t) <= n})
    args = (POW.value_per_frame(sent, n), beats, sent.get("peaks", []), POW._f(60.0 / music["bpm"]))
    talky = POW.talking_frames(sent, n)
    a0, b0, _ = POW.choose_window(*args)
    allowed = set(np.flatnonzero(talky[a0:b0]) + a0)
    for target in range(10, 61, 2):
        a, b, _ = POW.choose_window(*args, target_s=target, talky=talky)
        assert set(np.flatnonzero(talky[a:b]) + a) <= allowed, (fan, target)


@needs_footage
def test_fan_01_with_the_proposed_22_s_keeps_the_talking_out(plan_inputs):
    """fan_01 has nearby talking at 3.04-5.77 s that today's window (7.4-24.0 s) leaves out; aiming at 22 s must not
    bring it back (it did before the review: window 0.6-24.0 s)."""
    sent = plan_inputs["fan_01"][1]
    [(t0, t1)] = [(e["start"], e["end"]) for e in sent["events"] if e["type"] == "speech"]
    assert (round(t0, 2), round(t1, 2)) == (3.04, 5.77)
    for target in (12, 22, 45, 60):
        w = edit(plan_inputs, "fan_01", {"target_duration_s": target})[0]["window"]
        assert w["start"] >= t1 or w["end"] <= t0, (target, w)
        assert "talking left out" in w["why"]
    assert edit(plan_inputs, "fan_01", {"target_duration_s": 22})[0]["window"]["start"] == 5.8


@needs_footage
@pytest.mark.parametrize("fan", FANS)
def test_a_dropped_scale_shot_leaves_no_extension_and_no_note_behind(plan_inputs, fan):
    """With the share at 0 every scale shot goes: the window and the notes are those of the same phone with no scale
    camera at all (before the review fan_01 kept a 1.4 s extension and "window extended ... after the scale shot")."""
    no_scale = {**META, "cameras": [c for c in META["cameras"] if c["role"] == "close"]}
    sync, sent, music, look = plan_inputs[fan]
    for beats in (2, 3, 4):
        a = POW.plan(clip(fan), sync, sent, music, look, META, {"official_share_at_drop": 0.0, "shot_beats": beats})
        b = POW.plan(clip(fan), sync, sent, music, look, no_scale, {"shot_beats": beats})
        assert a["window"] == b["window"], (fan, beats)
        assert not [n for n in a["notes"] if n.startswith("window extended")]
        assert [s for s in a["shots"] if s["role"] in ("wide", "crowd")] == []


@needs_footage
@pytest.mark.parametrize("fan", FANS)
def test_hook_order_opens_with_its_first_kind_when_one_can(plan_inputs, fan):
    today = edit(plan_inputs, fan, None)[1]
    for kind in style_params.HOOK_KINDS:
        pow_res, hook, _ = edit(plan_inputs, fan, {"hook_order": [kind]})
        sync, sent = plan_inputs[fan][:2]
        beats = pow_res["beats_in_window"]
        drops = [d["t"] for d in pow_res["music"]["drops"]]
        mine = [p for p in sent["peaks"] if HOOK.kind_of(p, sync, drops, beats[1] - beats[0]) == kind]
        can = HOOK.choose_moment({**sent, "peaks": mine}, pow_res)[0] is not None
        assert hook["moment"]["kind"] == (kind if can else today["moment"]["kind"]), (fan, kind)
        if can:
            assert "ECHO's order" in hook["_edl"]["segments"][0]["reason"]


@needs_footage
def test_the_orchestrator_uses_the_applied_settings_and_revert_gives_todays_edit(staff_ids, tmp_path):
    staff = staff_ids[0]
    proposal = echo.propose(echo.insights(echo.load_simulated(), "simulated"))
    with database.transaction() as conn:
        version = style_params.store_proposal(conn, proposal["params"], proposal["evidence"], True, auth.utc_now())
    _apply(version, staff)
    report = orchestrator.run(clip("fan_01"), run_dir=tmp_path / "v1", log=lambda line: None)
    assert report["ok"], report.get("checks")
    saved = json.loads((tmp_path / "v1" / "glow.json").read_text())["style_params"]
    assert saved == {"version": version, "simulated": True, "label": "SIMULAT", "params": proposal["params"]}
    assert json.loads((tmp_path / "v1" / "pow.json").read_text())["style_params"] == proposal["params"]
    edl = json.loads((tmp_path / "v1" / "edit.edl.json").read_text())
    assert signature(edl) != TODAY["fan_01"][1]

    _revert(staff)
    report = orchestrator.run(clip("fan_01"), run_dir=tmp_path / "v0", render=False, log=lambda line: None)
    assert report["style_params"] == {"version": 0, "simulated": False, "label": None, "params": V0}
    assert signature(json.loads((tmp_path / "v0" / "edit.edl.json").read_text())) == TODAY["fan_01"][1]
