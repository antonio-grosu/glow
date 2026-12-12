"""GET /api/staff/insights/edits through real requests (glow/echo_api.py, BE-14): staff only, the simulated numbers
checked against data/echo_mock.csv without ECHO's code, the festival filter, the empty real answer and the errors."""
import csv

import pytest
from fastapi.testclient import TestClient

from glow import api, terms, users
from glow.agents import echo
from tests.conftest import ROOT

PATH = "/api/staff/insights/edits"
PASSWORD = "Costinesti-2026 drop"
FAN_EMAIL, STAFF_EMAIL = "ana.popescu@gmail.com", "ioana@beachplease.ro"


@pytest.fixture
def client():
    """The API, started as in production (migrations on this test's temporary database)."""
    with TestClient(api.app) as c:
        yield c


@pytest.fixture
def fan(client):
    r = client.post("/api/auth/signup", json={"email": FAN_EMAIL, "password": PASSWORD,
                                               "terms_version": terms.current().version})
    assert r.status_code == 201 and r.json()["user"]["role"] == "fan"
    return client


@pytest.fixture
def staff(client):
    """Staff accounts are made by the team (python -m glow.users add-staff), then sign in like everyone."""
    users.create_user(STAFF_EMAIL, PASSWORD, role="staff", display_name="Ioana")
    r = client.post("/api/auth/login", json={"email": STAFF_EMAIL, "password": PASSWORD})
    assert r.status_code == 200 and r.json()["user"]["role"] == "staff"
    return client


def csv_rows() -> list[dict]:
    with open(ROOT / "data" / "echo_mock.csv", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def median(values: list[int]) -> int:
    """By hand: sort, take the middle (or the mean of the two middles), round half up."""
    v, n = sorted(values), len(values)
    m = v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2
    return int(m + 0.5)


def official_bucket(ratio: str) -> str:
    """The card's buckets, written again here: 0% only with no official frame; (0, 20%]; (20%, 40%]."""
    r = float(ratio)
    return "0%" if r == 0 else "1–20%" if r <= 0.20 else "21–40%"


# --- who may ask ---------------------------------------------------------------------------------------------------

def test_401_without_a_session(client):
    r = client.get(PATH)
    assert r.status_code == 401 and r.json() == {"detail": "sign in first", "code": "not_signed_in"}


def test_403_for_a_fan(fan):
    for query in ({}, {"source": "real"}, {"source": "nonsense"}, {"festival": "untold"}):  # before any other check
        r = fan.get(PATH, params=query)
        assert r.status_code == 403 and r.json() == {"detail": "only festival staff can do this", "code": "forbidden"}


# --- the simulated numbers -----------------------------------------------------------------------------------------

def test_staff_get_the_simulated_panel_by_default(staff):
    r = staff.get(PATH)
    assert r.status_code == 200
    body = r.json()
    assert (body["source"], body["simulated"], body["festival"], body["n_clips"], body["min_n"]) == ("simulated", True, None, 600, 5)
    assert [d["key"] for d in body["dimensions"]] == ["hook_type", "duration_bucket", "cut_len_bucket", "official_bucket", "slow_motion"]
    assert body == echo.insights(echo.load_simulated(), "simulated")
    assert staff.get(PATH, params={"source": "simulated", "festival": ""}).json() == body   # empty festival: all
    assert "completion" not in r.text


def test_one_dimension_matches_the_csv_computed_by_hand(staff):
    """official_bucket, from the CSV with csv + sorted only."""
    rows = csv_rows()
    all_views = median([int(r["views"]) for r in rows])
    assert staff.get(PATH).json()["overall"] == {"median_views": all_views,
                                                 "median_shares": median([int(r["shares"]) for r in rows])}
    expected = []
    for value in ("0%", "1–20%", "21–40%"):
        group = [r for r in rows if official_bucket(r["official_ratio"]) == value]
        views = median([int(r["views"]) for r in group])
        expected.append({"value": value, "label": value, "n": len(group), "median_views": views,
                         "median_shares": median([int(r["shares"]) for r in group]),
                         "vs_overall": round(views / all_views, 2), "low_sample": len(group) < 5})
    got = next(d for d in staff.get(PATH).json()["dimensions"] if d["key"] == "official_bucket")
    assert got == {"key": "official_bucket", "label": "Imagini oficiale", "groups": expected}
    assert sum(g["n"] for g in got["groups"]) == 600


def test_festival_filter(staff):
    rows = [r for r in csv_rows() if r["festival"] == "beachplease"]
    body = staff.get(PATH, params={"festival": "beachplease"}).json()
    assert (body["festival"], body["n_clips"], body["simulated"]) == ("beachplease", len(rows), True)
    assert body["overall"]["median_views"] == median([int(r["views"]) for r in rows])
    for d in body["dimensions"]:
        assert sum(g["n"] for g in d["groups"]) == len(rows)
    small = staff.get(PATH, params={"festival": "kpopdays"}).json()
    assert small["n_clips"] == sum(r["festival"] == "kpopdays" for r in csv_rows())
    assert any(g["low_sample"] for d in small["dimensions"] for g in d["groups"])     # a small festival has thin groups
    h = small["headline"]
    if h:                                                                              # never a thin group
        assert not next(g for d in small["dimensions"] if d["key"] == h["dimension"]
                        for g in d["groups"] if g["value"] == h["value"])["low_sample"]


# --- real data and errors ------------------------------------------------------------------------------------------

def test_real_has_no_clips_yet(staff):
    for festival, expected in ((None, None), ("galaxia", "galaxia")):
        r = staff.get(PATH, params={"source": "real", **({"festival": festival} if festival else {})})
        assert r.status_code == 200
        assert r.json() == {"source": "real", "simulated": False, "festival": expected, "n_clips": 0, "min_n": 5,
                            "overall": None, "dimensions": [], "headline": None}


def test_bad_source(staff):
    r = staff.get(PATH, params={"source": "tiktok"})
    assert r.status_code == 400 and r.json() == {"detail": "source must be 'real' or 'simulated', not 'tiktok'",
                                                 "code": "bad_source"}


def test_unknown_festival_lists_the_valid_ids(staff):
    r = staff.get(PATH, params={"festival": "untold"})
    assert r.status_code == 400 and r.json()["code"] == "unknown_festival"
    assert "'untold'" in r.json()["detail"] and all(f in r.json()["detail"] for f in echo.FESTIVALS)
