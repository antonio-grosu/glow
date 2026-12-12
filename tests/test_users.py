"""The `python -m glow.users` command (add-staff, list, set-password) on a temporary database."""
import os
import re
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from glow import api, auth, db, terms, users

pytestmark = pytest.mark.usefixtures("db")   # every test starts from a migrated, empty database

STAFF_EMAIL, PASSWORD, NEW_PASSWORD = "Ioana.Staff@BeachPlease.ro", "scena mare 2026!", "costinesti noaptea 7"


@pytest.fixture
def typed(monkeypatch):
    """Someone at a terminal who types these answers to the password prompts."""
    answers = []
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(users.getpass, "getpass", lambda prompt="": answers.pop(0))
    return answers


def run(*argv) -> None:
    users.main(list(argv))


def stored_hash(email: str) -> str:
    return users.find_user(auth.normalize_email(email))["password_hash"]


def printed_password(out: str) -> str:
    return re.search(r"password \(shown only now, hand it over\): (\S+)", out)[1]


def test_add_staff_with_a_typed_password(typed, capsys):
    typed += [PASSWORD, PASSWORD]
    run("add-staff", "--email", STAFF_EMAIL, "--name", " Ioana ")
    out = capsys.readouterr().out
    assert re.search(r"staff account u_[a-z0-9]{6} created for i•••@beachplease\.ro", out)
    assert PASSWORD not in out and "ioana.staff" not in out.lower()
    user = users.find_user("ioana.staff@beachplease.ro")
    assert user["role"] == "staff" and user["display_name"] == "Ioana"
    assert auth.verify_password(PASSWORD, user["password_hash"])


def test_add_staff_with_random_password_prints_it_once(capsys):
    run("add-staff", "--email", STAFF_EMAIL, "--random-password")
    out = capsys.readouterr().out
    password = printed_password(out)
    assert out.count(password) == 1 and len(password) >= 16 and auth.password_problem(password) is None
    assert auth.verify_password(password, stored_hash(STAFF_EMAIL))


def test_add_staff_without_a_terminal_makes_a_password(monkeypatch, capsys):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    monkeypatch.setattr(users.getpass, "getpass", lambda prompt="": pytest.fail("must not prompt"))
    run("add-staff", "--email", STAFF_EMAIL)
    assert auth.verify_password(printed_password(capsys.readouterr().out), stored_hash(STAFF_EMAIL))


@pytest.mark.parametrize("answers, email, message", [
    ([PASSWORD, PASSWORD + "x"], STAFF_EMAIL, "the two passwords are different"),
    (["password", "password"], STAFF_EMAIL, "not created: too_common"),
    (["short", "short"], STAFF_EMAIL, "not created: too_short"),
    ([PASSWORD, PASSWORD], "not-an-email", "not created: invalid_email"),
])
def test_add_staff_refuses_bad_input(typed, answers, email, message):
    typed += answers
    with pytest.raises(SystemExit, match=message):
        run("add-staff", "--email", email)
    assert db.connect().execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"] == 0


def test_add_staff_with_a_taken_email(typed):
    users.create_user(STAFF_EMAIL, PASSWORD)
    typed += [NEW_PASSWORD, NEW_PASSWORD]
    with pytest.raises(SystemExit, match="already an account with i•••@beachplease.ro"):
        run("add-staff", "--email", STAFF_EMAIL.upper())


def test_list_shows_masked_emails_only(capsys):
    fan = users.create_user("ana.popescu@gmail.com", PASSWORD, display_name="Ana")
    staff = users.create_user(STAFF_EMAIL, PASSWORD, role="staff")
    run("list")
    out = capsys.readouterr().out
    assert "a•••@gmail.com" in out and "i•••@beachplease.ro" in out and "2 account(s)" in out
    assert fan["id"] in out and staff["id"] in out and "Ana" in out and fan["created_at"] in out
    assert re.search(rf"{staff['id']}\s+staff", out) and re.search(rf"{fan['id']}\s+fan", out)
    assert "ana.popescu" not in out and "ioana.staff" not in out.lower() and "scrypt" not in out


def test_set_password_changes_it_and_signs_out_everywhere(typed, capsys):
    users.create_user(STAFF_EMAIL, PASSWORD, role="staff")
    with TestClient(api.app) as browser:
        assert browser.post("/api/auth/login", json={"email": STAFF_EMAIL, "password": PASSWORD}).status_code == 200
        typed += [NEW_PASSWORD, NEW_PASSWORD]
        run("set-password", "--email", STAFF_EMAIL)
        assert "1 session(s) signed out" in capsys.readouterr().out
        assert browser.get("/api/me").status_code == 401
        assert browser.post("/api/auth/login", json={"email": STAFF_EMAIL, "password": PASSWORD}).status_code == 401
        assert browser.post("/api/auth/login", json={"email": STAFF_EMAIL, "password": NEW_PASSWORD}).status_code == 200
    user = users.find_user(auth.normalize_email(STAFF_EMAIL))
    assert user["password_changed_at"] >= user["created_at"]


def test_set_password_refuses_weak_passwords_and_unknown_emails(typed):
    users.create_user(STAFF_EMAIL, PASSWORD)
    typed += ["iloveyou", "iloveyou"]
    with pytest.raises(SystemExit, match="not changed: too_common"):
        run("set-password", "--email", STAFF_EMAIL)
    assert auth.verify_password(PASSWORD, stored_hash(STAFF_EMAIL))
    typed += [NEW_PASSWORD, NEW_PASSWORD]
    with pytest.raises(SystemExit, match="no account with n•••@gmail.com"):
        run("set-password", "--email", "nobody@gmail.com")


def test_staff_made_by_the_command_signs_in_as_staff(capsys):
    """The real command, as the team runs it (stdin is not a terminal, so the password is generated and printed)."""
    done = subprocess.run([sys.executable, "-m", "glow.users", "add-staff", "--email", STAFF_EMAIL, "--name", "Ioana"],
                          capture_output=True, text=True, stdin=subprocess.DEVNULL, env=os.environ, check=True)
    password = printed_password(done.stdout)
    listing = subprocess.run([sys.executable, "-m", "glow.users", "list"], capture_output=True, text=True,
                             env=os.environ, check=True).stdout
    assert "i•••@beachplease.ro" in listing and "staff" in listing and "ioana.staff" not in listing.lower()
    with TestClient(api.app) as browser:
        r = browser.post("/api/auth/login", json={"email": STAFF_EMAIL, "password": password})
        assert r.status_code == 200
        assert r.json()["user"] == {"id": r.json()["user"]["id"], "role": "staff", "display_name": "Ioana",
                                    "email_masked": "i•••@beachplease.ro",
                                    "terms": {"current_version": terms.current().version, "accepted_version": None},
                                    "active": True}


def test_set_password_ends_a_login_lockout(typed, capsys):
    """A locked-out fan asks staff for a new password: it works at once, not 15 minutes later."""
    users.create_user(STAFF_EMAIL, PASSWORD)
    with TestClient(api.app) as browser:
        for _ in range(5):
            browser.post("/api/auth/login", json={"email": STAFF_EMAIL, "password": "wrong password 1"})
        assert browser.post("/api/auth/login", json={"email": STAFF_EMAIL, "password": PASSWORD}).status_code == 429
        typed += [NEW_PASSWORD, NEW_PASSWORD]
        run("set-password", "--email", STAFF_EMAIL)
        assert browser.post("/api/auth/login", json={"email": STAFF_EMAIL, "password": NEW_PASSWORD}).status_code == 200
