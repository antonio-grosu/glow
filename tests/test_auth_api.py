"""Sign-up, login, logout and /api/me through real requests to the API (glow/auth_api.py), on a temporary database:
every status code of the BE-02 contract, the cookie, the rate limit, sessions, roles and what the logs and the database
hold."""
import hashlib
import logging
import threading
from datetime import timedelta

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from glow import api, auth, auth_api, db, errors, terms, users

EMAIL, PASSWORD = "ana.popescu@gmail.com", "Costinesti-2026 drop"
OTHER_EMAIL, OTHER_PASSWORD = "bogdan@yahoo.com", "nibiru la mare 2027"
WRONG = "not my password 123"


@pytest.fixture(autouse=True)
def plain_http_and_default_limits(monkeypatch):
    monkeypatch.delenv("GLOW_HTTPS", raising=False)
    monkeypatch.delenv("GLOW_LOGIN_MAX_PER_IP", raising=False)
    monkeypatch.delenv("GLOW_SIGNUP_MAX_TAKEN_PER_IP", raising=False)


@pytest.fixture
def client():
    """The API, started as in production (the startup applies the migrations)."""
    with TestClient(api.app) as c:
        yield c


def signup(client, email=EMAIL, password=PASSWORD, **extra):
    return client.post("/api/auth/signup", json={"email": email, "password": password,
                                                 "terms_version": terms.current().version, **extra})


def login(client, email=EMAIL, password=PASSWORD):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def rows(table: str) -> list[dict]:
    return db.connect().execute(f"SELECT * FROM {table}").fetchall()


def failures(email: str) -> int:
    return db.connect().execute("SELECT COUNT(*) AS n FROM login_attempts WHERE email = ?", (email,)).fetchone()["n"]


def add_failures(count: int, *, email: str = "", ip: str = "testclient", seconds_ago: int = 60) -> None:
    at = auth.iso(auth.utc_now() - timedelta(seconds=seconds_ago))
    db.connect().executemany("INSERT INTO login_attempts (email, ip, at) VALUES (?, ?, ?)", [(email, ip, at)] * count)


def cookie_header(response) -> str:
    return response.headers["set-cookie"]


@pytest.fixture
def scrypt_calls(monkeypatch):
    """Counts the hashlib.scrypt calls glow.auth makes."""
    calls = []
    real = hashlib.scrypt

    def counting(password, **kwargs):
        calls.append(kwargs["n"])
        return real(password, **kwargs)

    monkeypatch.setattr(auth.hashlib, "scrypt", counting)
    return calls


# --- sign-up -------------------------------------------------------------------------------------------------------

def test_signup_201_signs_in_and_returns_the_user(client):
    r = signup(client, email="  Ana.Popescu@Gmail.COM ", display_name="  Ana  ")
    assert r.status_code == 201
    user = r.json()["user"]
    assert set(user) == {"id", "role", "display_name", "email_masked", "terms"}
    assert user["role"] == "fan" and user["display_name"] == "Ana" and user["email_masked"] == "a•••@gmail.com"
    version = terms.current().version
    assert user["terms"] == {"current_version": version, "accepted_version": version}
    assert user["id"].startswith("u_")
    [row] = rows("users")
    assert row["email"] == EMAIL and row["password_hash"].startswith("scrypt$")
    no_tiktok = {"available": False, "connected": False, "display_name": None, "status": None, "demo": False}
    assert client.get("/api/me").json() == {"user": user, "badges": [], "tiktok": no_tiktok}  # BE-09, BE-08


def test_cookie_flags_without_https(client):
    header = cookie_header(signup(client))
    for part in ("glow_session=", "HttpOnly", "Max-Age=2592000", "Path=/", "SameSite=lax"):
        assert part in header
    assert "Secure" not in header


def test_cookie_flags_with_https(client, monkeypatch):
    monkeypatch.setenv("GLOW_HTTPS", "1")
    for response in (signup(client), login(client), client.post("/api/auth/logout")):
        header = cookie_header(response)
        assert "Secure" in header and "HttpOnly" in header and "SameSite=lax" in header and "Path=/" in header


@pytest.mark.parametrize("email", [None, 42, "", "ana", "ana@gmail", "ana pop@gmail.com", "@gmail.com"])
def test_signup_invalid_email_400(client, email):
    body = {"password": PASSWORD} if email is None else {"email": email, "password": PASSWORD}
    r = client.post("/api/auth/signup", json={**body, "terms_version": terms.current().version})
    assert r.status_code == 400
    assert r.json() == {"detail": "this is not an email address", "code": "invalid_email"}
    assert rows("users") == []


@pytest.mark.parametrize("body, reason", [
    ({"email": EMAIL}, "too_short"),                              # missing password: not FastAPI's 422
    ({"email": EMAIL, "password": 12345678}, "too_short"),        # not text
    ({"email": EMAIL, "password": "glow-Zq"}, "too_short"),
    ({"email": EMAIL, "password": "x" * 129}, "too_long"),
    ({"email": EMAIL, "password": "Password"}, "too_common"),
    ({"email": EMAIL, "password": "ＰＡＳＳＷＯＲＤ"}, "too_common"),   # NFKC first
])
def test_signup_weak_password_400_with_reason(client, body, reason):
    r = client.post("/api/auth/signup", json={**body, "terms_version": terms.current().version})
    assert r.status_code == 400
    assert r.json()["code"] == "weak_password" and r.json()["reason"] == reason and r.json()["detail"]
    assert rows("users") == [] and rows("sessions") == []


@pytest.mark.parametrize("content", [b"", b"not json", b"[1, 2]", b"null"])
def test_signup_without_a_json_object_is_not_a_422(client, content):
    r = client.post("/api/auth/signup", content=content, headers={"content-type": "application/json"})
    assert (r.status_code, r.json()["code"]) == (409, "not_current_version")   # no terms_version: checked first


def test_signup_same_email_409(client):
    assert signup(client).status_code == 201
    r = signup(client, email="ANA.popescu@gmail.com ", password=OTHER_PASSWORD)
    assert r.status_code == 409
    assert r.json() == {"detail": "there is already an account with this email", "code": "email_taken"}
    assert len(rows("users")) == 1


def test_two_signups_at_the_same_moment_one_201_one_409(client, monkeypatch):
    """Both requests pass every check before either saves (a barrier in the hashing step holds them there): only
    the UNIQUE constraint of users.email can tell them apart."""
    barrier = threading.Barrier(2, timeout=10)
    real_hash = auth.hash_password

    def hash_then_wait(password):
        stored = real_hash(password)
        barrier.wait()
        return stored

    monkeypatch.setattr(auth, "hash_password", hash_then_wait)
    statuses = []
    threads = [threading.Thread(target=lambda: statuses.append(signup(client).status_code)) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    assert sorted(statuses) == [201, 409]
    assert len(rows("users")) == 1


def test_signup_cannot_make_staff(client):
    r = signup(client, role="staff")
    assert r.json()["user"]["role"] == "fan"


def test_signup_draws_a_new_id_when_one_is_taken(client, monkeypatch):
    ids = iter(["u_aaaaaa", "u_aaaaaa", "u_aaaaaa", "u_bbbbbb"])
    monkeypatch.setattr(auth, "new_user_id", lambda: next(ids))
    assert signup(client).json()["user"]["id"] == "u_aaaaaa"
    client.cookies.clear()
    assert signup(client, email=OTHER_EMAIL).json()["user"]["id"] == "u_bbbbbb"


# --- /api/me -------------------------------------------------------------------------------------------------------

def test_me_without_a_session_401(client):
    r = client.get("/api/me")
    assert r.status_code == 401
    assert r.json() == {"detail": "sign in first", "code": "not_signed_in"}
    client.cookies.set("glow_session", "made-up-token")
    assert client.get("/api/me").status_code == 401


def test_expired_session_401(client):
    signup(client)
    db.connect().execute("UPDATE sessions SET expires_at = ?", (auth.iso(auth.utc_now() - timedelta(seconds=1)),))
    assert client.get("/api/me").status_code == 401


def test_session_lasts_30_days_and_stores_only_the_hash(client):
    signup(client)
    token = client.cookies.get("glow_session")
    [session] = rows("sessions")
    assert session["token_hash"] == auth.hash_token(token) and token not in str(session)
    created, expires = auth.parse_iso(session["created_at"]), auth.parse_iso(session["expires_at"])
    assert expires - created == timedelta(days=30)


def test_last_seen_is_written_at_most_once_an_hour(client):
    signup(client)
    recent = auth.iso(auth.utc_now() - timedelta(minutes=30))
    old = auth.iso(auth.utc_now() - timedelta(hours=2))
    db.connect().execute("UPDATE sessions SET last_seen_at = ?", (recent,))
    client.get("/api/me")
    assert rows("sessions")[0]["last_seen_at"] == recent
    db.connect().execute("UPDATE sessions SET last_seen_at = ?", (old,))
    client.get("/api/me")
    assert rows("sessions")[0]["last_seen_at"] > recent


# --- login ---------------------------------------------------------------------------------------------------------

def test_login_200_with_cookie(client):
    signup(client)
    client.cookies.clear()
    r = login(client, email=" ANA.Popescu@gmail.com")
    assert r.status_code == 200
    assert r.json()["user"]["email_masked"] == "a•••@gmail.com"
    assert "glow_session=" in cookie_header(r)
    assert client.get("/api/me").status_code == 200
    assert len(rows("sessions")) == 2       # the sign-up's session and this one


def test_login_with_a_password_typed_differently_but_equal_after_nfkc(client):
    signup(client, password="Costinești 2026")
    assert login(client, password="Costineşti 2026".replace("ş", "ș")).status_code == 200


def test_unknown_email_and_wrong_password_get_the_same_answer_after_the_same_work(client, scrypt_calls):
    signup(client)
    scrypt_calls.clear()
    wrong = login(client, password=WRONG)
    unknown = login(client, email="nobody@gmail.com", password=WRONG)
    malformed = login(client, email="not an email", password=WRONG)
    assert wrong.status_code == unknown.status_code == malformed.status_code == 401
    assert wrong.json() == unknown.json() == malformed.json() == {"detail": "wrong email or password",
                                                                  "code": "bad_credentials"}
    assert scrypt_calls == [2**14] * 3      # one full scrypt check each, also for the unknown and malformed email


@pytest.mark.parametrize("body", [{}, {"email": EMAIL}, {"email": EMAIL, "password": None}, {"password": PASSWORD}])
def test_login_with_missing_fields_is_bad_credentials_not_422(client, body):
    signup(client)
    r = client.post("/api/auth/login", json=body)
    assert (r.status_code, r.json()["code"]) == (401, "bad_credentials")


def test_sixth_try_is_refused_429_and_not_recorded(client):
    signup(client)
    for _ in range(5):
        assert login(client, password=WRONG).status_code == 401
    r = login(client)                       # even the right password waits
    assert r.status_code == 429
    body = r.json()
    assert body["code"] == "too_many_attempts" and 890 <= body["retry_after_s"] <= 900
    assert r.headers["retry-after"] == str(body["retry_after_s"])
    assert failures(EMAIL) == 5             # the refused attempt is not one more failure
    assert login(client, password=WRONG).status_code == 429
    assert failures(EMAIL) == 5
    signup(client, email=OTHER_EMAIL, password=OTHER_PASSWORD)
    assert login(client, OTHER_EMAIL, OTHER_PASSWORD).status_code == 200   # other emails from this IP still work


def test_lock_ends_when_the_failures_leave_the_window(client):
    signup(client)
    add_failures(5, email=EMAIL, seconds_ago=auth.WINDOW_S - 30)
    r = login(client)
    assert r.status_code == 429 and 29 <= r.json()["retry_after_s"] <= 31
    db.connect().execute("UPDATE login_attempts SET at = ?", (auth.iso(auth.utc_now() - timedelta(minutes=16)),))
    assert login(client).status_code == 200
    assert rows("login_attempts") == []    # rows out of the window were deleted


def test_success_clears_the_emails_failures_but_not_the_ips(client):
    signup(client)
    signup(client, email=OTHER_EMAIL, password=OTHER_PASSWORD)
    for _ in range(4):
        login(client, password=WRONG)
    for _ in range(3):
        login(client, OTHER_EMAIL, WRONG)
    assert login(client).status_code == 200
    assert failures(EMAIL) == 0 and failures(OTHER_EMAIL) == 3
    for _ in range(4):                      # the count starts again: 4 more failures are still allowed
        assert login(client, password=WRONG).status_code == 401
    assert login(client).status_code == 200


def test_ip_limit_is_20_failures(client):
    signup(client)
    add_failures(19, email="someone@else.ro")
    assert login(client).status_code == 200                         # 19 failures from this IP: allowed
    add_failures(1, email="")                                       # a 20th (a login that was not an email)
    r = login(client)
    assert r.status_code == 429 and r.json()["code"] == "too_many_attempts"
    add_failures(20, ip="10.0.0.9")                                 # another IP's failures do not count here
    assert failures(EMAIL) == 0


def test_a_login_that_is_not_an_email_counts_for_the_ip(client):
    login(client, email="not an email", password=WRONG)
    assert rows("login_attempts") == [{"email": "", "ip": "testclient", "at": rows("login_attempts")[0]["at"]}]


# --- logout --------------------------------------------------------------------------------------------------------

def test_logout_204_revokes_the_session_and_clears_the_cookie(client):
    signup(client)
    token = client.cookies.get("glow_session")
    r = client.post("/api/auth/logout")
    assert r.status_code == 204 and r.content == b""
    header = cookie_header(r)
    assert 'glow_session=""' in header and "Max-Age=0" in header and "Path=/" in header and "HttpOnly" in header
    assert rows("sessions") == []
    client.cookies.set("glow_session", token)    # the old cookie, sent again
    assert client.get("/api/me").status_code == 401


def test_logout_without_a_session_204(client):
    assert client.post("/api/auth/logout").status_code == 204


def test_logout_ends_only_this_browsers_session(client):
    signup(client)
    with TestClient(api.app) as phone:
        login(phone)
        assert client.post("/api/auth/logout").status_code == 204
        assert phone.get("/api/me").status_code == 200
        assert client.get("/api/me").status_code == 401


# --- roles ---------------------------------------------------------------------------------------------------------

@pytest.fixture
def staff_app(db):
    """An app with the account routes and one staff-only endpoint, as later tickets will write them."""
    app = FastAPI()
    errors.install(app)
    app.include_router(auth_api.router)

    @app.get("/staff-only")
    def staff_only(user: dict = Depends(auth_api.require_staff)) -> dict:
        return {"hello": user["id"]}

    with TestClient(app) as c:
        yield c


def test_require_staff_403_for_a_fan_401_for_no_one_and_passes_staff(staff_app):
    assert staff_app.get("/staff-only").json()["code"] == "not_signed_in"
    signup(staff_app)
    r = staff_app.get("/staff-only")
    assert r.status_code == 403
    assert r.json() == {"detail": "only festival staff can do this", "code": "forbidden"}
    staff = users.create_user("ioana@beachplease.ro", OTHER_PASSWORD, role="staff", display_name="Ioana")
    staff_app.cookies.clear()
    assert login(staff_app, "ioana@beachplease.ro", OTHER_PASSWORD).json()["user"]["role"] == "staff"
    assert staff_app.get("/staff-only").json() == {"hello": staff["id"]}


# --- what is stored and logged -------------------------------------------------------------------------------------

def test_no_row_and_no_database_byte_holds_a_password_or_a_token(client):
    signup(client)
    token = client.cookies.get("glow_session")
    login(client, password=WRONG)
    login(client, email="nobody@gmail.com", password=OTHER_PASSWORD)
    login(client)
    every_row = str([rows(t) for t in ("users", "sessions", "login_attempts")])
    for secret in (PASSWORD, WRONG, OTHER_PASSWORD, token):
        assert secret not in every_row
    files = [db.path(), db.path().with_name(db.path().name + "-wal")]
    data = b"".join(f.read_bytes() for f in files if f.exists())
    for secret in (PASSWORD, WRONG, OTHER_PASSWORD, token):
        assert secret.encode() not in data


def test_logs_name_accounts_by_masked_email_only(client, caplog):
    caplog.set_level(logging.INFO, logger=auth_api.logger.name)
    signup(client)
    signup(client)                                  # 409
    login(client, email="nobody@gmail.com", password=WRONG)
    for _ in range(5):
        login(client, password=WRONG)
    login(client)                                   # 429
    client.post("/api/auth/logout")
    text = caplog.text
    assert "a•••@gmail.com" in text and "n•••@gmail.com" in text
    assert "login refused" in text and "signup refused" in text and "logout" in text
    for full in (EMAIL, "nobody@gmail.com", "ana.popescu", PASSWORD, WRONG):
        assert full not in text


# --- review fixes: the client's IP, parallel logins, JSON only, sign-up limit, body size, cleanup -----------------

@pytest.fixture
def proxied():
    """The API behind uvicorn's proxy-headers middleware, trusting every forwarder, as docker-compose.yml runs it."""
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

    with TestClient(ProxyHeadersMiddleware(api.app, trusted_hosts="*")) as c:
        yield c


def login_from(client, ip, email=EMAIL, password=PASSWORD):
    return client.post("/api/auth/login", json={"email": email, "password": password},
                       headers={"X-Forwarded-For": ip})


def test_the_ip_limit_counts_the_forwarded_client_not_the_proxy(proxied):
    signup(proxied)
    for i in range(20):                                         # one client mistypes 20 different emails
        assert login_from(proxied, "203.0.113.7", email=f"fan{i}@yahoo.com", password=WRONG).status_code == 401
    assert login_from(proxied, "203.0.113.7").status_code == 429
    assert login_from(proxied, "198.51.100.9").status_code == 200   # another client is not locked out
    ips = db.connect().execute("SELECT ip, COUNT(*) AS n FROM login_attempts GROUP BY ip").fetchall()
    assert ips == [{"ip": "203.0.113.7", "n": 20}]


def test_the_ip_limit_can_be_raised_for_shared_wifi(client, monkeypatch):
    monkeypatch.setenv("GLOW_LOGIN_MAX_PER_IP", "30")
    signup(client)
    add_failures(29, email="someone@else.ro")
    assert login(client).status_code == 200
    add_failures(30, email="someone@else.ro")
    assert login(client).status_code == 429


def test_parallel_guesses_check_at_most_5_passwords(client, monkeypatch):
    """12 wrong guesses at once for one email. Each attempt is counted before its password is checked, so only 5 are
    checked; the 5 that are, are held together inside the check (a barrier), so all 12 arrive while they are running."""
    signup(client)
    barrier = threading.Barrier(5, timeout=10)
    real_verify = auth.verify_password
    checked = []

    def verify_together(password, stored):
        checked.append(password)
        barrier.wait()
        return real_verify(password, stored)

    monkeypatch.setattr(auth, "verify_password", verify_together)
    statuses = []

    def guess(i):
        statuses.append(login(client, password=f"guess {i:02d} x").status_code)

    threads = [threading.Thread(target=guess, args=(i,)) for i in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert sorted(statuses) == [401] * 5 + [429] * 7
    assert len(checked) == 5 and failures(EMAIL) == 5
    assert login(client).status_code == 429                    # even the right password now waits


@pytest.mark.parametrize("content_type", ["text/plain", "application/x-www-form-urlencoded", "multipart/form-data",
                                          None, "application/jsonx"])
def test_only_json_bodies_are_accepted(client, content_type):
    """An HTML form on another website can send text/plain without asking first (login CSRF): refused, no cookie."""
    users.create_user("attacker@evil.ro", PASSWORD)
    headers = {"content-type": content_type} if content_type else {}
    for path, email in (("/api/auth/login", "attacker@evil.ro"), ("/api/auth/signup", "made.for@victim.ro")):
        form_body = f'{{"email":"{email}","password":"{PASSWORD}","x":"="}}\r\n'.encode()   # what the form sends
        r = client.post(path, content=form_body, headers=headers)
        assert r.status_code == 400
        assert r.json() == {"detail": "send the body as JSON, with Content-Type: application/json",
                            "code": "invalid_request"}
        assert "set-cookie" not in r.headers
    assert rows("sessions") == [] and len(rows("users")) == 1


def test_json_with_a_charset_is_accepted(client):
    r = client.post("/api/auth/signup", content=f'{{"email": "{EMAIL}", "password": "{PASSWORD}", '
                    f'"terms_version": "{terms.current().version}"}}'.encode(),
                    headers={"content-type": "Application/JSON; charset=utf-8"})
    assert r.status_code == 201


def test_sign_up_answers_email_taken_at_most_10_times_per_ip(client, scrypt_calls):
    signup(client)
    client.cookies.clear()
    for _ in range(10):
        assert signup(client, password=OTHER_PASSWORD).status_code == 409
    scrypt_calls.clear()
    r = signup(client, email=OTHER_EMAIL, password=OTHER_PASSWORD)     # even a new email waits now
    assert r.status_code == 429
    body = r.json()
    assert body["code"] == "too_many_attempts" and 890 <= body["retry_after_s"] <= 900
    assert r.headers["retry-after"] == str(body["retry_after_s"])
    assert scrypt_calls == []                                          # refused before any hashing
    assert len(rows("signup_taken")) == 10                             # the 429 is not one more
    assert set(rows("signup_taken")[0]) == {"ip", "at"}                # no email is stored


def test_many_successful_sign_ups_from_one_ip_are_fine(client, monkeypatch):
    """A GLOW stand signs many fans up on one Wi-Fi: only email_taken answers count."""
    monkeypatch.setenv("GLOW_SIGNUP_MAX_TAKEN_PER_IP", "2")
    for i in range(6):
        client.cookies.clear()
        assert signup(client, email=f"fan{i}@gmail.com").status_code == 201
    assert signup(client, email="fan0@gmail.com").status_code == 409
    assert signup(client, email="fan9@gmail.com").status_code == 201
    assert signup(client, email="fan1@gmail.com").status_code == 409
    assert signup(client, email="fan8@gmail.com").status_code == 429


def test_sign_up_limit_is_per_ip(proxied, monkeypatch):
    monkeypatch.setenv("GLOW_SIGNUP_MAX_TAKEN_PER_IP", "2")
    signup(proxied)

    def signup_from(ip, email):
        return proxied.post("/api/auth/signup", json={"email": email, "password": PASSWORD,
                                                     "terms_version": terms.current().version},
                            headers={"X-Forwarded-For": ip}).status_code

    assert [signup_from("203.0.113.7", EMAIL) for _ in range(2)] == [409, 409]
    assert signup_from("203.0.113.7", OTHER_EMAIL) == 429
    assert signup_from("198.51.100.9", OTHER_EMAIL) == 201


def test_bodies_over_16_kb_are_413(client, scrypt_calls):
    signup(client)
    scrypt_calls.clear()
    big = b'{"email": "%s", "password": "%s"}' % (EMAIL.encode(), b"a" * (16 * 1024))
    r = client.post("/api/auth/login", content=big, headers={"content-type": "application/json"})
    assert r.status_code == 413
    assert r.json() == {"detail": "the request is larger than 16 KB", "code": "too_large"}

    def chunks():                                               # no Content-Length: the stream itself is capped
        yield b'{"email": "ana@gmail.com", "password": "'
        for _ in range(64):
            yield b"a" * 1024

    r = client.post("/api/auth/login", content=chunks(), headers={"content-type": "application/json"})
    assert "content-length" not in r.request.headers and r.status_code == 413
    assert scrypt_calls == [] and rows("login_attempts") == []


def test_overlong_login_password_is_bad_credentials_without_scrypt(client, scrypt_calls):
    signup(client)
    scrypt_calls.clear()
    r = login(client, password="x" * 513)
    assert (r.status_code, r.json()["code"]) == (401, "bad_credentials")
    assert scrypt_calls == [] and failures(EMAIL) == 1         # refused before NFKC and scrypt, and counted
    assert login(client, password="x" * 512).status_code == 401
    assert scrypt_calls == [2**14]                              # 512 characters are still checked


def test_email_typed_in_another_unicode_form_is_the_same_account(client):
    composed = "ștefan@exemplu.ro"
    decomposed = composed.replace("ș", "ș")
    assert signup(client, email=composed).status_code == 201
    client.cookies.clear()
    assert login(client, email=decomposed).status_code == 200
    assert signup(client, email=decomposed, password=OTHER_PASSWORD).status_code == 409
    assert len(rows("users")) == 1


def test_display_name_loses_format_characters(client):
    r = signup(client, display_name="Ana‮ortsa‬")
    assert r.json()["user"]["display_name"] == "Anaortsa"


def test_old_attempts_are_deleted_at_startup_and_on_sign_up(db):
    old = auth.iso(auth.utc_now() - timedelta(minutes=20))
    recent = auth.iso(auth.utc_now() - timedelta(minutes=5))

    def add_rows():
        db.execute("INSERT INTO login_attempts VALUES ('bogdan.typo@gmial.com', '10.0.0.1', ?),"
                   " ('a@b.ro', '10.0.0.1', ?)", (old, recent))
        db.execute("INSERT INTO signup_taken VALUES ('10.0.0.1', ?), ('10.0.0.1', ?)", (old, recent))

    add_rows()
    with TestClient(api.app) as c:                              # startup
        assert [r["email"] for r in rows("login_attempts")] == ["a@b.ro"]
        assert [r["at"] for r in rows("signup_taken")] == [recent]
        add_rows()
        signup(c)
        assert [r["email"] for r in rows("login_attempts")] == ["a@b.ro", "a@b.ro"]
        assert [r["at"] for r in rows("signup_taken")] == [recent, recent]


# --- review of BE-21: a password change during a login, addresses a mailer reads differently --------------------

def test_a_password_change_between_the_check_and_the_session_leaves_no_session(client, monkeypatch):
    """The login has checked the old password; before it writes its session, staff (or a reset) set a new one and sign
    every session out. The login must not then add a session made with the old password."""
    signup(client)
    client.cookies.clear()
    real_verify = auth.verify_password

    def verify_then_password_changes(password, stored):
        ok = real_verify(password, stored)
        if ok:
            users.set_password(EMAIL, OTHER_PASSWORD)   # runs exactly between the check and the session insert
        return ok

    monkeypatch.setattr(auth, "verify_password", verify_then_password_changes)
    r = login(client)
    assert r.status_code == 401
    assert r.json() == {"detail": "wrong email or password", "code": "bad_credentials"}
    assert "set-cookie" not in r.headers and rows("sessions") == []
    assert failures(EMAIL) == 0                         # the password change also ended the email's lockout count
    monkeypatch.setattr(auth, "verify_password", real_verify)
    assert login(client).status_code == 401             # the old password is gone
    assert login(client, password=OTHER_PASSWORD).status_code == 200


@pytest.mark.parametrize("email", ["x<victim@corp.ro>", "Ana <victim@corp.ro>", '"victim"@corp.ro', "a,b@corp.ro"])
def test_sign_up_refuses_addresses_a_mailer_reads_differently(client, email):
    r = signup(client, email=email)
    assert (r.status_code, r.json()["code"]) == (400, "invalid_email")
    assert rows("users") == []
