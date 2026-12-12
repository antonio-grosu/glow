"""Staff check and redeem perk codes through real requests (BE-19, glow/perk_codes_api.py and 013_perk_redemptions.sql):
staff only, valid / used / demo, unknown and malformed codes, two redeems racing, 30 checks a minute, the fan's wallet
showing used_at, and used_by never showing an email address. The fan's perks are written to user_perks directly, as
glow/perks.py (BE-09) writes them when a perk unlocks."""
import threading
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from glow import api, auth, db as database, perk_codes, perks, terms, users

PASSWORD = "Costinesti-2026 drop"
STAFF_EMAIL = "ioana@beachplease.ro"
CODE, DEMO_CODE = "K7Q29MZD", "M4XW8PRT"
BODY_KEYS = {"code", "perk", "status", "used_at", "used_by"}


@pytest.fixture
def client():
    """The API, started as in production (the startup applies the migrations)."""
    with TestClient(api.app) as c:
        yield c


def browser_of(email: str, *, signup: bool = False) -> TestClient:
    """A browser of its own, signed in (a new fan with signup=True)."""
    browser = TestClient(api.app)
    if signup:
        r = browser.post("/api/auth/signup", json={"email": email, "password": PASSWORD,
                                                   "terms_version": terms.current().version})
        assert r.status_code == 201, r.text
    else:
        r = browser.post("/api/auth/login", json={"email": email, "password": PASSWORD})
        assert r.status_code == 200, r.text
    browser.user = r.json()["user"]
    return browser


@pytest.fixture
def fan(client):
    """A fan who has unlocked the charging perk for real (CODE) and the fast lane as DEMO (DEMO_CODE)."""
    browser = browser_of("ana.popescu@gmail.com", signup=True)
    conn = database.connect()
    for perk_id, code, demo in (("bp-charge", CODE, 0), ("bp-fastlane", DEMO_CODE, 1)):
        conn.execute("INSERT INTO user_perks (user_id, perk_id, unlocked_at, code, demo) VALUES (?, ?, ?, ?, ?)",
                     (browser.user["id"], perk_id, "2026-12-12T21:00:00Z", code, demo))
    return browser


@pytest.fixture
def staff(client):
    """Staff accounts are made by the team (python -m glow.users add-staff), then sign in like everyone."""
    users.create_user(STAFF_EMAIL, PASSWORD, role="staff", display_name="Ioana")
    return browser_of(STAFF_EMAIL)


def check(browser, code):
    return browser.get(f"/api/staff/perks/{code}")


def redeem(browser, code):
    return browser.post(f"/api/staff/perks/{code}/redeem")


def wallet_entry(fan, perk_id: str) -> dict:
    return next(p for p in fan.get("/api/me/perks").json()["unlocked"] if p["perk_id"] == perk_id)


# --- staff only ----------------------------------------------------------------------------------------------------

def test_fans_get_403_and_nobody_signed_in_401(client, fan):
    for r in (check(fan, CODE), redeem(fan, CODE)):
        assert (r.status_code, r.json()["code"]) == (403, "forbidden")
    for r in (check(client, CODE), redeem(client, CODE)):
        assert (r.status_code, r.json()["code"]) == (401, "not_signed_in")
    assert wallet_entry(fan, "bp-charge")["used_at"] is None          # the fan could not redeem their own code


# --- check and redeem ----------------------------------------------------------------------------------------------

def test_a_valid_code_typed_in_lower_case_with_a_dash(fan, staff):
    r = check(staff, "k7q2-9mzd")
    assert r.status_code == 200
    assert r.json() == {"code": CODE, "perk": {"perk_id": "bp-charge", "title": "Încărcare gratuită a telefonului",
                                               "festival": "beachplease"},
                        "status": "valid", "used_at": None, "used_by": None}


def test_redeem_once_then_409_already_used_and_the_wallet_shows_used_at(fan, staff):
    r = redeem(staff, "k7q29mzd")
    assert r.status_code == 200
    body = r.json()
    assert (body["status"], body["used_by"], set(body)) == ("used", {"display_name": "Ioana"}, BODY_KEYS)
    assert body["used_at"].endswith("Z")

    again = redeem(staff, CODE)
    assert again.status_code == 409
    assert again.json() == {"detail": f"this code was already used at {body['used_at']}", "code": "already_used",
                            "used_at": body["used_at"], "used_by": {"display_name": "Ioana"}}
    assert check(staff, CODE).json() == body                                   # the check now says used
    assert wallet_entry(fan, "bp-charge")["used_at"] == body["used_at"]        # the app shows "folosit"
    assert wallet_entry(fan, "bp-fastlane")["used_at"] is None
    row = database.connect().execute("SELECT used_at, used_by FROM user_perks WHERE code = ?", (CODE,)).fetchone()
    staff_id = database.connect().execute("SELECT id FROM users WHERE email = ?", (STAFF_EMAIL,)).fetchone()["id"]
    assert row == {"used_at": body["used_at"], "used_by": staff_id}


def test_a_demo_code_is_shown_as_demo_and_never_redeemed(fan, staff):
    assert check(staff, DEMO_CODE.lower()).json()["status"] == "demo"
    r = redeem(staff, DEMO_CODE)
    assert (r.status_code, r.json()["code"]) == (409, "demo_code")
    assert check(staff, DEMO_CODE).json()["status"] == "demo"
    assert wallet_entry(fan, "bp-fastlane")["used_at"] is None


@pytest.mark.parametrize("code", ["K7Q29MZE", "AAAAAAAA"])
def test_an_unknown_code_is_404_invalid_code(fan, staff, code):
    for r in (check(staff, code), redeem(staff, code)):
        assert r.status_code == 404 and r.json() == {"detail": "no perk has this code", "code": "invalid_code"}


@pytest.mark.parametrize("code", ["K7Q29MZ", "K7Q29MZDA", "K7Q29MZO", "K7Q2-9MZ0", "k7q2%209mz!"])
def test_a_malformed_code_is_404_invalid_code(fan, staff, code):
    for r in (check(staff, code), redeem(staff, code)):
        assert (r.status_code, r.json()["code"]) == (404, "invalid_code")


def test_a_code_typed_with_a_space(fan, staff):
    assert check(staff, "K7Q2%209MZD").json()["status"] == "valid"


def test_every_code_glow_draws_normalises_to_itself():
    for _ in range(500):
        code = perks.new_code()
        assert perk_codes.normalize_code(code) == code
        assert perk_codes.normalize_code(f"{code[:4].lower()}-{code[4:].lower()}") == code


# --- two redeems at the same moment --------------------------------------------------------------------------------

def test_two_redeems_racing_give_one_200_and_one_409(fan, staff):
    users.create_user("mihai@beachplease.ro", PASSWORD, role="staff", display_name="Mihai")
    browsers = [staff, browser_of("mihai@beachplease.ro")]
    start = threading.Barrier(2)
    answers = []

    def go(browser):
        start.wait()
        answers.append(redeem(browser, CODE))

    threads = [threading.Thread(target=go, args=(b,)) for b in browsers]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert sorted(r.status_code for r in answers) == [200, 409]
    won = next(r.json() for r in answers if r.status_code == 200)
    lost = next(r.json() for r in answers if r.status_code == 409)
    assert lost["code"] == "already_used"
    assert (lost["used_at"], lost["used_by"]) == (won["used_at"], won["used_by"])   # the winner, not the loser
    assert wallet_entry(fan, "bp-charge")["used_at"] == won["used_at"]


# --- used_by never shows an email ----------------------------------------------------------------------------------

def test_used_by_is_a_display_name_never_an_email(fan, client):
    users.create_user("anon.staff@beachplease.ro", PASSWORD, role="staff")              # no display name
    anon = browser_of("anon.staff@beachplease.ro")
    answers = [redeem(anon, CODE), redeem(anon, CODE), check(anon, CODE)]
    assert [r.status_code for r in answers] == [200, 409, 200]
    for r in answers:
        assert r.json()["used_by"] == {"display_name": None}
        assert "@" not in r.text and "beachplease.ro" not in r.text and "anon" not in r.text


def test_a_deleted_staff_account_leaves_the_code_used(fan, staff):
    used_at = redeem(staff, CODE).json()["used_at"]
    database.connect().execute("DELETE FROM users WHERE role = 'staff'")
    users.create_user("mihai@beachplease.ro", PASSWORD, role="staff", display_name="Mihai")
    body = check(browser_of("mihai@beachplease.ro"), CODE).json()
    assert (body["status"], body["used_at"], body["used_by"]) == ("used", used_at, {"display_name": None})


# --- at most 30 checks a minute per staff member -------------------------------------------------------------------

def test_30_checks_a_minute_then_429_until_the_minute_passes(fan, staff, monkeypatch):
    now = auth.utc_now()
    monkeypatch.setattr(auth, "utc_now", lambda: now)
    for i in range(29):                                       # look-ups, unknown and malformed codes all count
        assert check(staff, [CODE, "AAAAAAAA", "nope"][i % 3]).status_code in (200, 404)
    assert check(staff, CODE).status_code == 200              # the 30th
    for _ in range(2):                                        # the 31st, and a redeem, are refused and not counted
        for r in (check(staff, CODE), redeem(staff, CODE)):
            assert r.status_code == 429
            assert r.json() == {"detail": "too many code checks: try again in 60 s", "code": "too_many_checks",
                                "retry_after_s": 60}
            assert r.headers["retry-after"] == "60"
    assert wallet_entry(fan, "bp-charge")["used_at"] is None  # the refused redeem changed nothing

    users.create_user("mihai@beachplease.ro", PASSWORD, role="staff", display_name="Mihai")
    assert check(browser_of("mihai@beachplease.ro"), CODE).status_code == 200    # the limit is per staff member

    monkeypatch.setattr(auth, "utc_now", lambda: now + timedelta(seconds=59))
    assert check(staff, CODE).headers["retry-after"] == "1"
    monkeypatch.setattr(auth, "utc_now", lambda: now + timedelta(seconds=60))
    assert redeem(staff, CODE).status_code == 200             # the minute has passed
    left = database.connect().execute("SELECT COUNT(*) AS n FROM perk_code_checks").fetchone()["n"]
    assert left == 1                                          # only this redeem: the minute's checks are forgotten
