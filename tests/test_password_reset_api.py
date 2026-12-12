"""Password reset through real requests to the API (glow/password_reset_api.py, BE-21), on a temporary database, with a
fake mail provider that keeps the emails: the same 202 for every email, at most 3 links per hour, a new link voiding
the old ones, single use, 30 minutes, sessions revoked, two confirms at once, a failing provider, and what the logs and
the database hold."""
import logging
import re
import smtplib
import threading
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from glow import api, auth, db, mail, terms, users

EMAIL, PASSWORD = "ana.popescu@gmail.com", "Costinesti-2026 drop"
NEW_PASSWORD = "nibiru pana dimineata 2027"
MASKED = "a•••@gmail.com"
EXPIRED = {"detail": "this link has expired or was already used: ask for a new one", "code": "reset_link_expired"}


class FakeProvider:
    """Keeps every email instead of sending it; fails the first `failures` attempts."""

    def __init__(self, failures: int = 0):
        self.failures, self.attempts, self.sent = failures, 0, []

    def send(self, to, subject, text):
        self.attempts += 1
        if self.attempts <= self.failures:
            raise smtplib.SMTPRecipientsRefused({to: (550, b"5.1.1 mailbox unavailable")})
        self.sent.append({"to": to, "subject": subject, "text": text})


@pytest.fixture(autouse=True)
def plain_http(monkeypatch):
    monkeypatch.delenv("GLOW_HTTPS", raising=False)
    monkeypatch.delenv("GLOW_PUBLIC_URL", raising=False)


@pytest.fixture
def outbox(monkeypatch):
    provider = FakeProvider()
    monkeypatch.setattr(mail, "provider_from_env", lambda: provider)
    return provider


@pytest.fixture
def client():
    """The API, started as in production (the startup applies the migrations)."""
    with TestClient(api.app) as c:
        yield c


def browser() -> TestClient:
    """Another browser, with its own cookies, on the API the `client` fixture started."""
    return TestClient(api.app)


def signup(client, email=EMAIL, password=PASSWORD):
    r = client.post("/api/auth/signup", json={"email": email, "password": password,
                                              "terms_version": terms.current().version})
    assert r.status_code == 201
    return r


def ask(client, email=EMAIL):
    return client.post("/api/auth/password-reset", json={"email": email})


def confirm(client, token, password=NEW_PASSWORD):
    return client.post("/api/auth/password-reset/confirm", json={"token": token, "password": password})


def token_in(email: dict) -> str:
    return re.search(r"/#/reset/([A-Za-z0-9_-]+)$", email["text"], re.M)[1]


def resets() -> list[dict]:
    return db.connect().execute("SELECT * FROM password_resets ORDER BY created_at, rowid").fetchall()


def age_links(minutes: int) -> None:
    """Move every link `minutes` into the past, as if it had been asked for then."""
    for row in resets():
        db.connect().execute(
            "UPDATE password_resets SET created_at = ?, expires_at = ? WHERE token_hash = ?",
            (auth.iso(auth.parse_iso(row["created_at"]) - timedelta(minutes=minutes)),
             auth.iso(auth.parse_iso(row["expires_at"]) - timedelta(minutes=minutes)), row["token_hash"]))


# --- asking for a link ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("body", [{"email": "ana"}, {"email": "ana@gmail"}, {"email": 42}, {}])
def test_a_malformed_email_is_400(client, outbox, body):
    r = client.post("/api/auth/password-reset", json=body)
    assert r.status_code == 400 and r.json()["code"] == "invalid_email"
    assert outbox.sent == []


def test_an_unknown_email_gets_202_and_nothing_is_sent(client, outbox):
    r = ask(client, "nobody@gmail.com")
    assert r.status_code == 202 and r.json() == {"sent": True}
    assert outbox.sent == [] and resets() == []


def test_a_known_email_gets_the_same_202_and_one_email_with_a_working_link(client, outbox):
    signup(client)
    r = ask(client, "  Ana.Popescu@GMAIL.com ")
    assert r.status_code == 202 and r.json() == {"sent": True}
    [email] = outbox.sent
    assert email["to"] == EMAIL and email["subject"] == "Resetează parola GLOW"
    token = token_in(email)
    assert f"http://127.0.0.1:5173/#/reset/{token}" in email["text"]
    [row] = resets()
    assert row["token_hash"] == auth.hash_token(token) and row["used_at"] is None
    assert auth.parse_iso(row["expires_at"]) - auth.parse_iso(row["created_at"]) == timedelta(minutes=30)
    assert confirm(browser(), token).status_code == 200


def test_the_link_uses_glow_public_url(client, outbox, monkeypatch):
    monkeypatch.setenv("GLOW_PUBLIC_URL", "https://glow.example.ro/")
    signup(client)
    ask(client)
    assert f"https://glow.example.ro/#/reset/{token_in(outbox.sent[0])}" in outbox.sent[0]["text"]


def test_the_4th_request_within_an_hour_gets_202_and_sends_nothing(client, outbox):
    signup(client)
    statuses = [ask(client).status_code for _ in range(4)]
    assert statuses == [202] * 4
    assert len(outbox.sent) == 3 and len(resets()) == 3
    # the refused request voided nothing: the third link still works
    assert confirm(browser(), token_in(outbox.sent[2])).status_code == 200


def test_links_older_than_an_hour_no_longer_count(client, outbox):
    signup(client)
    for _ in range(3):
        ask(client)
    age_links(61)
    ask(client)
    assert len(outbox.sent) == 4


def test_a_new_link_voids_the_older_ones(client, outbox):
    signup(client)
    ask(client)
    ask(client)
    first, second = (token_in(e) for e in outbox.sent)
    assert [row["used_at"] is not None for row in resets()] == [True, False]
    assert confirm(browser(), first).json() == EXPIRED
    assert confirm(browser(), second).status_code == 200


def test_staff_accounts_use_the_same_flow(client, outbox):
    users.create_user("dj@example.com", PASSWORD, role="staff")
    ask(client, "dj@example.com")
    r = confirm(browser(), token_in(outbox.sent[0]))
    assert r.status_code == 200 and r.json()["user"]["role"] == "staff"


# --- confirming ----------------------------------------------------------------------------------------------------

def test_confirm_sets_the_password_signs_out_everywhere_and_signs_this_browser_in(client, outbox):
    phone = client
    signup(phone)                                           # session 1
    laptop = browser()
    assert laptop.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD}).status_code == 200   # session 2
    ask(phone)

    reset_browser = browser()
    r = confirm(reset_browser, token_in(outbox.sent[0]))
    assert r.status_code == 200
    user = r.json()["user"]
    assert user["email_masked"] == MASKED and user["role"] == "fan" and "terms" in user
    assert auth.SESSION_COOKIE in r.cookies
    assert reset_browser.get("/api/me").json()["user"]["id"] == user["id"]

    for old in (phone, laptop):
        assert old.get("/api/me").status_code == 401
    assert len(db.connect().execute("SELECT * FROM sessions").fetchall()) == 1
    assert browser().post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD}).status_code == 401
    assert browser().post("/api/auth/login", json={"email": EMAIL, "password": NEW_PASSWORD}).status_code == 200


def test_the_same_link_twice_is_410(client, outbox):
    signup(client)
    ask(client)
    token = token_in(outbox.sent[0])
    assert confirm(browser(), token).status_code == 200
    r = confirm(browser(), token, password="yet another password 99")
    assert r.status_code == 410 and r.json() == EXPIRED
    assert browser().post("/api/auth/login", json={"email": EMAIL, "password": NEW_PASSWORD}).status_code == 200


def test_an_expired_link_is_410(client, outbox):
    signup(client)
    ask(client)
    db.connect().execute("UPDATE password_resets SET expires_at = ?",
                         (auth.iso(auth.utc_now() - timedelta(seconds=1)),))
    r = confirm(browser(), token_in(outbox.sent[0]))
    assert r.status_code == 410 and r.json() == EXPIRED
    assert resets()[0]["used_at"] is None                   # nothing was claimed


@pytest.mark.parametrize("token", ["no-such-token", "", None, 42])
def test_an_unknown_or_missing_token_is_the_same_410(client, outbox, token):
    signup(client)
    r = client.post("/api/auth/password-reset/confirm", json={"token": token, "password": NEW_PASSWORD})
    assert r.status_code == 410 and r.json() == EXPIRED


@pytest.mark.parametrize("password, reason", [("short", "too_short"), ("x" * 129, "too_long"),
                                              ("iloveyou", "too_common"), (None, "too_short")])
def test_a_weak_password_is_400_and_the_link_still_works(client, outbox, password, reason):
    signup(client)
    ask(client)
    token = token_in(outbox.sent[0])
    r = client.post("/api/auth/password-reset/confirm", json={"token": token, "password": password})
    assert r.status_code == 400 and r.json()["code"] == "weak_password" and r.json()["reason"] == reason
    assert resets()[0]["used_at"] is None
    assert confirm(browser(), token).status_code == 200


def test_two_confirms_of_one_link_at_the_same_moment_one_200_one_410(client, outbox, monkeypatch):
    """Both requests pass the password check before either claims the link (a barrier holds them there): only the
    claiming UPDATE can tell them apart."""
    signup(client)
    ask(client)
    token = token_in(outbox.sent[0])
    barrier, lock, waiting = threading.Barrier(2, timeout=10), threading.Lock(), [2]
    real_problem = auth.password_problem

    def check_then_wait(password):
        problem = real_problem(password)
        with lock:
            wait, waiting[0] = waiting[0] > 0, waiting[0] - 1
        if wait:                                            # only the two confirm checks wait, not set_password's
            barrier.wait()
        return problem

    monkeypatch.setattr(auth, "password_problem", check_then_wait)
    statuses = []
    threads = [threading.Thread(target=lambda: statuses.append(confirm(browser(), token).status_code))
               for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    assert sorted(statuses) == [200, 410]
    assert len(db.connect().execute("SELECT * FROM sessions").fetchall()) == 1


# --- mail failures, logs and the database ----------------------------------------------------------------------------

def test_a_provider_that_fails_twice_still_gets_202_and_is_logged_masked(client, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    provider = FakeProvider(failures=2)
    monkeypatch.setattr(mail, "provider_from_env", lambda: provider)
    signup(client)
    r = ask(client)
    assert r.status_code == 202 and r.json() == {"sent": True}
    assert provider.attempts == 2 and provider.sent == []
    mail_lines = [rec.getMessage() for rec in caplog.records if rec.name == mail.logger.name]
    assert len(mail_lines) == 2 and all(MASKED in line and "SMTPRecipientsRefused" in line for line in mail_lines)
    assert EMAIL not in caplog.text and "mailbox unavailable" not in caplog.text


def test_a_broken_mail_setup_still_gets_202_and_is_logged(client, monkeypatch, caplog):
    monkeypatch.setenv("GLOW_SMTP_HOST", "smtp.example.com")       # but no GLOW_MAIL_FROM
    monkeypatch.delenv("GLOW_MAIL_FROM", raising=False)
    signup(client)
    assert ask(client).status_code == 202
    assert "GLOW_MAIL_FROM" in caplog.text and MASKED in caplog.text and EMAIL not in caplog.text


def test_logs_hold_no_token_link_or_full_email(client, outbox, caplog):
    caplog.set_level(logging.INFO)
    signup(client)
    ask(client)
    ask(client, "nobody@gmail.com")
    token = token_in(outbox.sent[0])
    confirm(client, "weak", password="short")
    confirm(client, token)
    confirm(client, token)                                  # 410
    for _ in range(3):
        ask(client)                                         # the last one is over the limit
    text = caplog.text
    assert MASKED in text and "n•••@gmail.com" in text
    assert "link created" in text and "no account" in text and "nothing sent" in text and "new password" in text
    for secret in (token, "/#/reset/", EMAIL, "ana.popescu", "nobody@gmail.com", PASSWORD, NEW_PASSWORD):
        assert secret not in text


def test_the_database_holds_only_the_tokens_hash(client, outbox):
    signup(client)
    ask(client)
    ask(client)
    tokens = [token_in(e) for e in outbox.sent]
    confirm(client, tokens[1])
    files = [db.path(), db.path().with_name(db.path().name + "-wal")]
    data = b"".join(f.read_bytes() for f in files if f.exists())
    for token in tokens:
        assert token.encode() not in data
        assert auth.hash_token(token).encode() in data

