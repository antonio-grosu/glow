"""The terms through real requests (glow/terms_api.py, BE-20): GET /api/terms, POST /api/terms/accept, the acceptance
at sign-up, the `terms` block of every User, the upload guard on POST /api/runs, has_usage_clause and the startup
check. On a temporary database and, except for the first test, a temporary terms folder where tests publish versions."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from glow import api, auth, db, terms, users

EMAIL, PASSWORD = "ana.popescu@gmail.com", "Costinesti-2026 drop"
STAFF_EMAIL = "ioana@beachplease.ro"
FIRST, NEW = "2026-12-12", "2027-01-05"
MISSING = object()


@pytest.fixture
def client():
    """The API, started as in production (migrations, then the terms)."""
    with TestClient(api.app) as c:
        yield c


@pytest.fixture
def publish(tmp_path, monkeypatch):
    """A temporary terms folder holding FIRST (with the usage clause); publish(version, usage_clause, draft) adds a
    version, as if GLOW had restarted with a new file in data/terms/."""
    folder = tmp_path / "terms"
    folder.mkdir()
    monkeypatch.setattr(terms, "TERMS_DIR", folder)

    def add(version: str, usage_clause: bool = True, draft: bool = False) -> None:
        (folder / f"{version}.md").write_text(
            f"---\ntitle: Termenii GLOW {version}\nsummary: Rezumat {version}\n"
            f"usage_clause: {str(usage_clause).lower()}\ndraft: {str(draft).lower()}\n---\n\n"
            f"Textul versiunii {version}.\n", encoding="utf-8")
        terms.clear_cache()

    add(FIRST)
    yield add
    terms.clear_cache()


@pytest.fixture
def runs_dir(tmp_path, monkeypatch):
    """Uploads go to a temporary folder; `calls` records every time an upload's body was read."""
    calls = []
    real_save = api.save_upload

    async def save(request, path):
        calls.append(path)
        await real_save(request, path)

    monkeypatch.setattr(api, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(api, "save_upload", save)
    return calls


def unpublish(version: str) -> None:
    """Remove a version's file (a mistake taken back) and restart, as far as the terms go."""
    (terms.TERMS_DIR / f"{version}.md").unlink()
    terms.clear_cache()


def signup(client, email=EMAIL, version=MISSING):
    body = {"email": email, "password": PASSWORD,
            "terms_version": terms.current().version if version is MISSING else version}
    return client.post("/api/auth/signup", json=body)


def accept(client, version):
    return client.post("/api/terms/accept", json={"version": version})


def upload(client, name):
    return client.post("/api/runs", params={"name": name}, content=b"a video's bytes")


def rows(table: str) -> list[dict]:
    return db.connect().execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()


def code(response) -> tuple[int, str]:
    return response.status_code, response.json()["code"]


# --- GET /api/terms ------------------------------------------------------------------------------------------------

def test_get_terms_is_public_and_is_the_current_version(client):
    r = client.get("/api/terms")
    assert r.status_code == 200
    assert r.json() == terms.public(terms.current())
    assert set(r.json()) == {"version", "title", "summary", "text_md", "draft"}


# --- sign-up -------------------------------------------------------------------------------------------------------

def test_signup_records_the_current_version(client, publish):
    r = signup(client)
    assert r.status_code == 201
    user = r.json()["user"]
    assert user["terms"] == {"current_version": FIRST, "accepted_version": FIRST}
    [row] = rows("terms_acceptances")
    assert (row["user_id"], row["version"]) == (user["id"], FIRST)
    accepted, created = auth.parse_iso(row["accepted_at"]), auth.parse_iso(rows("users")[0]["created_at"])
    assert row["accepted_at"].endswith("Z") and timedelta(0) <= accepted - created <= timedelta(seconds=1)


@pytest.mark.parametrize("version", [MISSING, None, "", "v1", "2099-01-01", 20261212, [FIRST]])
def test_signup_without_the_current_version_409_and_no_account(client, publish, version):
    body = {"email": EMAIL, "password": PASSWORD}
    if version is not MISSING:
        body["terms_version"] = version
    r = client.post("/api/auth/signup", json=body)
    assert code(r) == (409, "not_current_version")
    assert "set-cookie" not in r.headers
    assert rows("users") == rows("sessions") == rows("terms_acceptances") == []


def test_signup_with_an_old_version_409(client, publish):
    publish(NEW)
    assert code(signup(client, version=FIRST)) == (409, "not_current_version")
    assert rows("users") == []
    assert signup(client, version=NEW).status_code == 201


def test_account_and_acceptance_are_saved_together(client, publish, monkeypatch):
    """If the acceptance cannot be saved, the account is not saved either (same transaction)."""
    def broken(user_id, version):
        raise RuntimeError("disk full")

    monkeypatch.setattr(terms, "accept", broken)
    with pytest.raises(RuntimeError):
        signup(client)
    assert rows("users") == rows("terms_acceptances") == []


# --- the terms block of User ---------------------------------------------------------------------------------------

def test_terms_block_in_signup_login_and_me(client, publish):
    signed_up = signup(client).json()["user"]
    client.cookies.clear()
    logged_in = client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD}).json()["user"]
    me = client.get("/api/me").json()["user"]
    assert signed_up == logged_in == me
    assert me["terms"] == {"current_version": FIRST, "accepted_version": FIRST}

    publish(NEW)
    assert client.get("/api/me").json()["user"]["terms"] == {"current_version": NEW, "accepted_version": FIRST}


# --- POST /api/terms/accept ----------------------------------------------------------------------------------------

def test_accept_204_and_again(client, publish):
    signup(client)
    publish(NEW)
    r = accept(client, NEW)
    assert r.status_code == 204 and r.content == b""
    first_time = rows("terms_acceptances")
    assert [row["version"] for row in first_time] == [FIRST, NEW]
    assert accept(client, NEW).status_code == 204                      # again: fine, the first time is kept
    assert rows("terms_acceptances") == first_time
    assert client.get("/api/me").json()["user"]["terms"] == {"current_version": NEW, "accepted_version": NEW}


@pytest.mark.parametrize("version", [FIRST, "2099-01-01", "", None, 5, MISSING])
def test_accept_409_for_an_old_unknown_or_missing_version(client, publish, version):
    signup(client)
    publish(NEW)
    r = accept(client, version) if version is not MISSING else client.post("/api/terms/accept", json={})
    assert code(r) == (409, "not_current_version")
    assert [row["version"] for row in rows("terms_acceptances")] == [FIRST]


def test_accept_without_a_json_body_409(client, publish):
    signup(client)
    r = client.post("/api/terms/accept", content=b"not json", headers={"content-type": "application/json"})
    assert code(r) == (409, "not_current_version")


def test_accept_signed_out_401(client, publish):
    assert code(accept(client, FIRST)) == (401, "not_signed_in")
    client.cookies.set("glow_session", "made-up-token")
    assert code(accept(client, FIRST)) == (401, "not_signed_in")
    assert rows("terms_acceptances") == []


# --- the upload guard ----------------------------------------------------------------------------------------------

def test_upload_refused_until_the_new_version_is_accepted(client, publish, runs_dir):
    signup(client)
    assert code(upload(client, "clip.txt")) == (400, "bad_type")      # current version accepted: past the guard

    publish(NEW)
    r = upload(client, "clip.mp4")
    assert code(r) == (403, "terms_not_accepted")
    assert runs_dir == [] and not api.RUNS_DIR.exists()                 # refused before the body was read

    assert accept(client, NEW).status_code == 204
    assert code(upload(client, "clip.txt")) == (400, "bad_type")      # past the guard again


def test_a_removed_version_does_not_lock_the_fan_out(client, publish, runs_dir):
    """A version published by mistake, accepted, then removed: the fan is asked for the current version and, once
    they accept it, can upload again (it used to stay 403 for good)."""
    publish("2099-01-01")
    signup(client)                                                      # accepts 2099-01-01, current at that moment
    unpublish("2099-01-01")
    assert client.get("/api/me").json()["user"]["terms"] == {"current_version": FIRST, "accepted_version": None}
    assert code(upload(client, "clip.mp4")) == (403, "terms_not_accepted")
    assert accept(client, FIRST).status_code == 204
    assert client.get("/api/me").json()["user"]["terms"] == {"current_version": FIRST, "accepted_version": FIRST}
    assert code(upload(client, "clip.txt")) == (400, "bad_type")      # past the guard


def test_a_removed_newer_version_does_not_hide_the_current_one(client, publish, runs_dir):
    """Signed up with the current version, then accepted a newer one that was later removed: still allowed."""
    signup(client)
    publish("2099-01-01")
    assert accept(client, "2099-01-01").status_code == 204
    unpublish("2099-01-01")
    assert client.get("/api/me").json()["user"]["terms"] == {"current_version": FIRST, "accepted_version": FIRST}
    assert code(upload(client, "clip.txt")) == (400, "bad_type")


def test_staff_are_not_asked_to_accept(client, publish, runs_dir):
    users.create_user(STAFF_EMAIL, PASSWORD, role="staff")
    user = client.post("/api/auth/login", json={"email": STAFF_EMAIL, "password": PASSWORD}).json()["user"]
    assert user["terms"] == {"current_version": FIRST, "accepted_version": None}
    assert code(upload(client, "clip.txt")) == (400, "bad_type")


def test_uploads_without_a_valid_session_are_401(client, publish, runs_dir):
    """Uploads have owners (BE-04): without a valid session nothing is read, whatever the terms say."""
    signup(client)
    token = client.cookies.get("glow_session")
    client.post("/api/auth/logout")
    assert code(upload(client, "clip.mp4")) == (401, "not_signed_in")  # no cookie
    for cookie in ("made-up-token", token):                             # unknown, and signed out
        client.cookies.set("glow_session", cookie)
        assert code(upload(client, "clip.mp4")) == (401, "not_signed_in")
    assert runs_dir == [] and not api.RUNS_DIR.exists()


# --- has_usage_clause ----------------------------------------------------------------------------------------------

def test_has_usage_clause_both_ways(db, publish):
    publish("2026-12-01", usage_clause=False)                           # an older version without the clause
    fan = users.create_user(EMAIL, PASSWORD)["id"]
    other = users.create_user("bogdan@yahoo.com", PASSWORD)["id"]
    assert terms.has_usage_clause(fan) is False                         # nothing accepted
    terms.accept(fan, "2026-12-01")
    assert terms.has_usage_clause(fan) is False                         # only a version without the clause
    terms.accept(fan, FIRST)
    assert terms.has_usage_clause(fan) is True
    assert terms.has_usage_clause(other) is False
    assert terms.has_usage_clause("u_nobody") is False


def test_has_usage_clause_follows_the_newest_accepted_version(db, publish):
    """Accepting a newer version without the clause takes the consent back (it used to stay True for good)."""
    fan = users.create_user(EMAIL, PASSWORD, terms_version=FIRST)["id"]
    assert terms.has_usage_clause(fan) is True
    publish(NEW, usage_clause=False)
    assert terms.has_usage_clause(fan) is True                          # not accepted yet: FIRST still decides
    terms.accept(fan, NEW)
    assert terms.accepted_version(fan) == NEW and terms.has_usage_clause(fan) is False


def test_a_draft_counts_as_consent(db, publish):
    """Until the festival's legal text arrives (Q19), accepting the draft is enough for BE-15 (team to decide)."""
    publish(NEW, usage_clause=True, draft=True)
    fan = users.create_user(EMAIL, PASSWORD, terms_version=NEW)["id"]
    assert terms.current().draft is True and terms.has_usage_clause(fan) is True


def test_a_removed_version_gives_no_consent(db, publish):
    publish("2099-01-01")
    fan = users.create_user(EMAIL, PASSWORD, terms_version="2099-01-01")["id"]
    unpublish("2099-01-01")
    assert terms.accepted_version(fan) is None and terms.has_usage_clause(fan) is False


def test_only_a_known_version_can_be_recorded(db, publish):
    fan = users.create_user(EMAIL, PASSWORD)["id"]
    with pytest.raises(ValueError, match="2099-01-01"):
        terms.accept(fan, "2099-01-01")


# --- startup -------------------------------------------------------------------------------------------------------

def test_startup_fails_on_a_broken_terms_file(publish):
    (terms.TERMS_DIR / f"{NEW}.md").write_text("---\ntitle: T\nsummary: S\nusage_clause: maybe\ndraft: false\n---\nT\n")
    terms.clear_cache()
    with pytest.raises(terms.TermsError, match=f"{NEW}.md"):
        with TestClient(api.app):
            pass
