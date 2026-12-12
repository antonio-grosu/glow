"""The staff comparison "Cu GLOW vs fără GLOW" (glow/origin_insights_api.py, BE-16, US-13 AC7): the maths (medians
half up, low_sample, vs_external), which posts count for real and simulated numbers (the latest snapshot only), the
festival filter, and staff only. On a temporary database; posts and snapshots are written directly."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from glow import api, auth, db, terms, users
from glow.origin_insights_api import comparison, latest_numbers
from tests.test_stats_api import T0, add_clip, add_post, add_user

PATH = "/api/staff/insights/origin"
PASSWORD = "Costinesti-2026 drop"


def rows(origin: str, *views_and_shares: tuple[int, int]) -> list[dict]:
    return [{"origin": origin, "views": views, "shares": shares} for views, shares in views_and_shares]


def snap(post_id: str, views: int, shares: int, source: str = "simulated", minutes: int = 0) -> None:
    db.connect().execute("INSERT INTO post_stats VALUES (?, ?, ?, 0, 0, ?, ?)",
                         (post_id, auth.iso(T0 + timedelta(minutes=minutes)), views, shares, source))


# --- the maths -----------------------------------------------------------------------------------------------------

def test_medians_per_origin_and_how_much_more_glow_posts_reach():
    data = rows("glow", (100, 1), (300, 3), (200, 2), (500, 5), (400, 4), (1000, 10)) + \
        rows("external", (100, 1), (150, 2), (200, 3), (250, 4), (50, 0))
    out = comparison(data, "simulated", "beachplease")
    assert out == {"source": "simulated", "simulated": True, "festival": "beachplease", "min_n": 5,
                   "groups": [{"origin": "glow", "n": 6, "median_views": 350, "median_shares": 4, "low_sample": False},
                              {"origin": "external", "n": 5, "median_views": 150, "median_shares": 2,
                               "low_sample": False}],
                   "vs_external": 2.33}                                   # 350 / 150 = 2.333…


def test_medians_and_the_ratio_round_half_up():
    data = rows("glow", *[(v, 1) for v in (10, 11, 12, 13, 14, 15)]) + rows("external", *[(8, 0)] * 5)
    out = comparison(data, "simulated")
    assert out["groups"][0]["median_views"] == 13                         # (12 + 13) / 2 = 12.5 -> 13
    assert out["groups"][0]["median_shares"] == 1
    assert out["vs_external"] == 1.63                                     # 13 / 8 = 1.625 -> 1.63


def test_a_group_under_5_posts_is_low_sample_and_there_is_no_ratio():
    out = comparison(rows("glow", *[(1000, 10)] * 5) + rows("external", *[(100, 1)] * 4), "simulated")
    assert [g["low_sample"] for g in out["groups"]] == [False, True]
    assert out["groups"][1]["median_views"] == 100                       # shown, greyed out
    assert out["vs_external"] is None
    out = comparison(rows("glow", *[(1000, 10)] * 4) + rows("external", *[(100, 1)] * 5), "simulated")
    assert [g["low_sample"] for g in out["groups"]] == [True, False] and out["vs_external"] is None


def test_no_posts_gives_both_groups_empty():
    out = comparison([], "real")
    assert out == {"source": "real", "simulated": False, "festival": None, "min_n": 5,
                   "groups": [{"origin": "glow", "n": 0, "median_views": None, "median_shares": None,
                               "low_sample": True},
                              {"origin": "external", "n": 0, "median_views": None, "median_shares": None,
                               "low_sample": True}],
                   "vs_external": None}


def test_no_ratio_when_posts_made_without_glow_have_no_views():
    out = comparison(rows("glow", *[(10, 0)] * 5) + rows("external", *[(0, 0)] * 5), "simulated")
    assert out["groups"][1]["median_views"] == 0 and out["vs_external"] is None


# --- which posts count ---------------------------------------------------------------------------------------------

@pytest.fixture
def followed(db):
    """Posts of two fans at two festivals, with their snapshots (each post's latest is the one that counts)."""
    ana, bob = add_user("u_ana"), add_user("u_bob")
    add_post(ana, add_clip(ana, "c_1"), "p_glow", "101")                                  # simulated, 2 snapshots
    snap("p_glow", 100, 1, minutes=0)
    snap("p_glow", 900, 9, minutes=15)
    add_post(ana, None, "p_ext", "102")                                                    # simulated
    snap("p_ext", 50, 2)
    add_post(bob, add_clip(bob, "c_2"), "p_real", "103", verified=1)                       # real: TikTok + verified
    snap("p_real", 7000, 70, source="tiktok")
    add_post(bob, None, "p_unverified", "104", verified=0)                                 # TikTok, not verified
    snap("p_unverified", 8000, 80, source="tiktok")
    add_post(bob, None, "p_was_real", "105", verified=1)                                   # latest is simulated
    snap("p_was_real", 6000, 60, source="tiktok", minutes=0)
    snap("p_was_real", 10, 1, source="simulated", minutes=15)
    add_post(bob, None, "p_new", "106")                                                    # no snapshot yet
    add_post(bob, None, "p_galaxia", "107", festival="galaxia")
    snap("p_galaxia", 30, 3)
    add_post(bob, None, "p_gone", "108", status="gone")                                    # keeps its last numbers
    snap("p_gone", 40, 4)


def by_origin(found: list[dict]) -> dict:
    return {origin: sorted(row["views"] for row in found if row["origin"] == origin) for origin in ("glow", "external")}


def test_simulated_counts_each_posts_latest_simulated_snapshot(followed):
    assert by_origin(latest_numbers("simulated")) == {"glow": [900], "external": [10, 30, 40, 50]}


def test_real_counts_only_verified_posts_whose_latest_snapshot_is_tiktoks(followed):
    assert by_origin(latest_numbers("real")) == {"glow": [7000], "external": []}


def test_the_festival_filter(followed):
    assert by_origin(latest_numbers("simulated", "galaxia")) == {"glow": [], "external": [30]}
    assert by_origin(latest_numbers("simulated", "beachplease")) == {"glow": [900], "external": [10, 40, 50]}


# --- the endpoint --------------------------------------------------------------------------------------------------

@pytest.fixture
def client():
    with TestClient(api.app) as c:
        yield c


@pytest.fixture
def staff(client):
    """Staff accounts are made by the team (python -m glow.users add-staff), then sign in like everyone."""
    users.create_user("ioana@beachplease.ro", PASSWORD, role="staff", display_name="Ioana")
    r = client.post("/api/auth/login", json={"email": "ioana@beachplease.ro", "password": PASSWORD})
    assert r.status_code == 200 and r.json()["user"]["role"] == "staff"
    return client


def test_staff_see_the_comparison_of_simulated_numbers_by_default(staff):
    fan = add_user("u_fan")
    for i, views in enumerate((100, 200, 300, 400, 500)):
        add_post(fan, add_clip(fan, f"c_{i}"), f"p_g{i}", str(100 + i))
        snap(f"p_g{i}", views, views // 100)
    for i, views in enumerate((40, 50, 60, 70, 80)):
        add_post(fan, None, f"p_e{i}", str(200 + i))
        snap(f"p_e{i}", views, 0)
    r = staff.get(PATH, params={"festival": "beachplease"})
    assert r.status_code == 200, r.text
    assert r.json() == {"source": "simulated", "simulated": True, "festival": "beachplease", "min_n": 5,
                        "groups": [{"origin": "glow", "n": 5, "median_views": 300, "median_shares": 3,
                                    "low_sample": False},
                                   {"origin": "external", "n": 5, "median_views": 60, "median_shares": 0,
                                    "low_sample": False}],
                        "vs_external": 5.0}
    assert staff.get(PATH).json()["festival"] is None                    # every festival
    assert staff.get(PATH, params={"festival": ""}).json()["festival"] is None
    real = staff.get(PATH, params={"source": "real"}).json()
    assert (real["simulated"], [g["n"] for g in real["groups"]], real["vs_external"]) == (False, [0, 0], None)


@pytest.mark.parametrize("params, code", [({"source": "tiktok"}, "bad_source"), ({"festival": "untold"},
                                                                                   "unknown_festival")])
def test_a_bad_source_or_festival_is_400(staff, params, code):
    r = staff.get(PATH, params=params)
    assert (r.status_code, r.json()["code"]) == (400, code)


def test_staff_only(client):
    r = client.get(PATH)
    assert (r.status_code, r.json()["code"]) == (401, "not_signed_in")
    r = client.post("/api/auth/signup", json={"email": "ana@example.com", "password": PASSWORD,
                                               "terms_version": terms.current().version})
    assert r.status_code == 201
    r = client.get(PATH)
    assert (r.status_code, r.json()["code"]) == (403, "forbidden")
