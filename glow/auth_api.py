"""Sign-up, sign-in and sign-out (BE-02), and the dependencies other endpoints use to know who is calling.

    POST /api/auth/signup  {"email", "password", "display_name"?, "terms_version"}  -> 201 {"user": User} + cookie
    POST /api/auth/login   {"email", "password"}                                    -> 200 {"user": User} + cookie
    GET  /api/me                -> 200 {"user": User, "badges": [{"perk_id", "title"}], "tiktok": TikTok}
    POST /api/auth/logout                                                           -> 204, cookie cleared

    User = {"id": "u_8f3k2a", "role": "fan" | "staff", "display_name": str | None, "email_masked": "a•••@gmail.com",
            "terms": {"current_version": "2026-12-12", "accepted_version": str | None},
            "active": bool (staff only: false once deactivated, BE-15)}

Sign-up without the current terms_version answers 409 not_current_version and creates nothing (BE-20, glow/terms.py).
TikTok = {"available", "connected", "display_name", "status", "demo"}: the fan's TikTok connection (BE-08,
glow/tiktok.py), for now only the labelled demo one.

Other endpoints: `user: dict = Depends(current_user)` (401 not_signed_in) or `Depends(require_staff)` (403 forbidden).
The session is the `glow_session` cookie; the database keeps only its SHA-256. Logins are limited to 5 attempts per
email and 20 per IP (GLOW_LOGIN_MAX_PER_IP) in 15 minutes; sign-ups to 10 "email_taken" answers per IP
(GLOW_SIGNUP_MAX_TAKEN_PER_IP). Bodies must be JSON (Content-Type: application/json, 400 invalid_request) of at most
16 KB (413 too_large). Logs name accounts by masked email or id only.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import APIRouter, Depends, Request, Response

from glow import auth, db, perks, terms, tiktok, users
from glow.errors import ApiError

MAX_BODY_BYTES = 16 * 1024   # an email, a password and a name fit many times over


def _forget_old_attempts_at_startup() -> None:
    """Forget attempts older than the window. Skipped when 001_auth.sql's tables are not there (a test may start the
    API with other migrations)."""
    if db.connect().execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'login_attempts'").fetchone():
        forget_old_attempts()


@asynccontextmanager
async def _lifespan(app):
    """At API startup (FastAPI runs it after glow/api.py's migrations). The database is never used from async code
    (glow/db.py), so the cleanup runs in a worker thread."""
    await asyncio.to_thread(_forget_old_attempts_at_startup)
    yield


router = APIRouter(lifespan=_lifespan)
# uvicorn shows only its own loggers; as a child of "uvicorn.error" these lines appear in the server's output
logger = logging.getLogger("uvicorn.error").getChild("glow.auth")

WEAK_PASSWORD = {
    "too_short": f"the password needs at least {auth.MIN_PASSWORD_CHARS} characters",
    "too_long": f"the password can have at most {auth.MAX_PASSWORD_CHARS} characters",
    "too_common": "this password is one of the most common ones: pick another",
}


def _bad_credentials() -> ApiError:
    """The same answer for an unknown email and a wrong password, so nobody learns which emails have accounts."""
    return ApiError(401, "bad_credentials", "wrong email or password")


async def json_object(request: Request) -> dict:
    """The request's JSON object, or {} if the body is empty or is not one. Missing or wrong fields then reach GLOW's
    own checks (invalid_email, weak_password, bad_credentials) instead of FastAPI's 422, which has no `code`.

    Only `Content-Type: application/json` is accepted (400 invalid_request): another website's HTML form can send
    text/plain to GLOW without the browser asking first, and could sign a visitor into the attacker's account (login
    CSRF). At most 16 KB is read (413 too_large), whatever Content-Length says."""
    media_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if media_type != "application/json":
        raise ApiError(400, "invalid_request", "send the body as JSON, with Content-Type: application/json")
    too_large = ApiError(413, "too_large", f"the request is larger than {MAX_BODY_BYTES // 1024} KB")
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_BODY_BYTES:
        raise too_large
    raw = b""
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > MAX_BODY_BYTES:
            raise too_large
    try:
        body = json.loads(raw) if raw else {}
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _text(body: dict, field: str) -> str:
    """A field that must be text; anything else counts as empty."""
    value = body.get(field)
    return value if isinstance(value, str) else ""


def public_user(row) -> dict:
    """The API's User: auth.public_user() plus the terms block (BE-20), and `active` for staff (BE-15). Every response
    with a user is built here."""
    user = {**auth.public_user(row), "terms": terms.user_terms(row["id"])}
    if row["role"] == "staff":
        user["active"] = bool(db.connect().execute("SELECT active FROM users WHERE id = ?", (row["id"],)).fetchone()
                              ["active"])
    return user


def _client_ip(request: Request) -> str:
    # uvicorn runs with --proxy-headers --forwarded-allow-ips="*" (docker-compose.yml, Dockerfile), so behind the host's
    # reverse proxy this is the client named in X-Forwarded-For, not Docker's gateway (README.md, "Accounts")
    return request.client.host if request.client else "unknown"


# --- rate limits ---------------------------------------------------------------------------------------------------

ATTEMPTS = {"email": "SELECT at FROM login_attempts WHERE email = ? AND at > ?",
            "ip": "SELECT at FROM login_attempts WHERE ip = ? AND at > ?",
            "signup_ip": "SELECT at FROM signup_taken WHERE ip = ? AND at > ?"}


def _attempts(by: str, value: str, since: str) -> list:
    """When the login attempts of this email (by="email") or IP (by="ip"), or the sign-ups from this IP answered
    email_taken (by="signup_ip"), happened since `since`."""
    return [auth.parse_iso(row["at"]) for row in db.connect().execute(ATTEMPTS[by], (value, since))]


def forget_old_attempts(now=None) -> None:
    """Delete login attempts and refused sign-ups older than the 15-minute window: they no longer count, and a mistyped
    address (often someone else's real email) should not stay. Runs at startup and on every sign-up and login."""
    cutoff = auth.iso((now or auth.utc_now()) - timedelta(seconds=auth.WINDOW_S))
    conn = db.connect()
    conn.execute("DELETE FROM login_attempts WHERE at <= ?", (cutoff,))
    conn.execute("DELETE FROM signup_taken WHERE at <= ?", (cutoff,))


def _too_many_attempts(wait: int) -> ApiError:
    return ApiError(429, "too_many_attempts", f"too many attempts: try again in {math.ceil(wait / 60)} min",
                    retry_after_s=wait, headers={"Retry-After": str(wait)})


# --- sessions ------------------------------------------------------------------------------------------------------

def _start_session(response: Response, user_id: str, *, password_hash: str | None = None) -> bool:
    """Sign this browser in: a new session row (only the token's hash) and the cookie holding the token.

    After a password check, pass the hash that was checked: the row is then written only if the account still has that
    password, in the same statement. A password changed in between (set-password, a reset), which signs every session
    out, then leaves no session made with the old password. Returns False, with no cookie, when it had changed."""
    now = auth.utc_now()
    token, token_hash = auth.new_session_token()
    conn = db.connect()
    conn.execute("DELETE FROM sessions WHERE user_id = ? AND expires_at <= ?", (user_id, auth.iso(now)))
    created = conn.execute(
        "INSERT INTO sessions (token_hash, user_id, created_at, expires_at, last_seen_at)"
        " SELECT ?, id, ?, ?, ? FROM users WHERE id = ? AND password_hash = coalesce(?, password_hash)",
        (token_hash, auth.iso(now), auth.iso(auth.session_expires_at(now)), auth.iso(now), user_id, password_hash),
    ).rowcount
    if not created:
        return False
    response.set_cookie(**auth.session_cookie(token))
    return True


def current_user(request: Request) -> dict:
    """The signed-in user (id, email, role, display_name, created_at; never the password hash), or 401 not_signed_in.

    Only a session that has not expired counts. Its last_seen_at is written at most once an hour."""
    token = request.cookies.get(auth.SESSION_COOKIE)
    if not token:
        raise ApiError(401, "not_signed_in", "sign in first")
    now = auth.utc_now()
    conn = db.connect()
    token_hash = auth.hash_token(token)
    row = conn.execute(
        "SELECT u.id, u.email, u.role, u.display_name, u.created_at, s.last_seen_at"
        " FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ? AND s.expires_at > ?",
        (token_hash, auth.iso(now))).fetchone()
    if row is None:
        raise ApiError(401, "not_signed_in", "sign in first")
    last_seen = row.pop("last_seen_at")
    if last_seen <= auth.iso(now - timedelta(seconds=auth.LAST_SEEN_EVERY_S)):
        conn.execute("UPDATE sessions SET last_seen_at = ? WHERE token_hash = ?", (auth.iso(now), token_hash))
    return row


def require_staff(user: dict = Depends(current_user)) -> dict:
    """The signed-in staff member; a fan gets 403 forbidden (and no one signed in gets 401)."""
    if user["role"] != "staff":
        raise ApiError(403, "forbidden", "only festival staff can do this")
    return user


# --- endpoints -----------------------------------------------------------------------------------------------------

@router.post("/api/auth/signup", status_code=201)
def signup(request: Request, response: Response, body: dict = Depends(json_object)) -> dict:
    """A new fan account, signed in at once. The fan accepts the current terms in the same call (BE-20): any other
    terms_version, or none, is 409 not_current_version and no account.

    An IP that got 10 "email_taken" answers in 15 minutes gets 429 too_many_attempts, checked before any hashing, so
    the form cannot be used to test which emails have accounts. Successful sign-ups never count (a GLOW stand signs many
    fans up on one Wi-Fi). Only answers already given are counted, so sign-ups still running never block anyone; a burst
    of parallel requests can get a few more answers once, then the IP waits."""
    ip = _client_ip(request)
    now = auth.utc_now()
    forget_old_attempts(now)
    wait = auth.signup_lockout_seconds(
        _attempts("signup_ip", ip, auth.iso(now - timedelta(seconds=auth.WINDOW_S))), now)
    if wait:
        logger.warning("signup refused from %s: too many emails already taken, retry in %d s", ip, wait)
        raise _too_many_attempts(wait)
    if not terms.is_current(body.get("terms_version")):
        raise ApiError(409, "not_current_version", "accept the current terms to create an account")
    try:
        user = users.create_user(body.get("email"), _text(body, "password"), display_name=body.get("display_name"),
                                 terms_version=body["terms_version"])
    except auth.AuthInputError as error:
        if error.code == "weak_password":
            raise ApiError(400, "weak_password", WEAK_PASSWORD[error.reason], reason=error.reason) from None
        raise ApiError(400, "invalid_email", "this is not an email address") from None
    except users.EmailTaken as error:
        db.connect().execute("INSERT INTO signup_taken (ip, at) VALUES (?, ?)", (ip, auth.iso(now)))
        logger.info("signup refused: %s already has an account (from %s)", error, ip)
        raise ApiError(409, "email_taken", "there is already an account with this email") from None
    _start_session(response, user["id"])   # a new account: no password was checked, so there is none to compare
    logger.info("signup %s %s (%s)", user["id"], auth.mask_email(user["email"]), user["role"])
    return {"user": public_user(user)}


@router.post("/api/auth/login")
def login(request: Request, response: Response, body: dict = Depends(json_object)) -> dict:
    """Sign in with email and password. An unknown email and a wrong password get the same 401, after the same scrypt
    work. Too many attempts get 429 with Retry-After; a refused 429 is not counted as another attempt."""
    ip = _client_ip(request)
    try:
        email = auth.normalize_email(body.get("email"))
    except auth.AuthInputError:
        email = ""   # not an email: it can only fail, and it counts for the IP's limit
    who = auth.mask_email(email) if email else "(not an email)"
    password = _text(body, "password")
    now = auth.utc_now()
    window_start = auth.iso(now - timedelta(seconds=auth.WINDOW_S))

    # Count, then write this attempt, in one transaction under the write lock (BEGIN IMMEDIATE): parallel requests
    # cannot all pass the check before any of them is counted, so at most 5 passwords per email are ever tried.
    with db.transaction() as conn:
        forget_old_attempts(now)
        wait = auth.lockout_seconds(_attempts("email", email, window_start) if email else [],
                                    _attempts("ip", ip, window_start), now)
        if not wait:
            conn.execute("INSERT INTO login_attempts (email, ip, at) VALUES (?, ?, ?)", (email, ip, auth.iso(now)))
    if wait:
        logger.warning("login refused for %s from %s: too many attempts, retry in %d s", who, ip, wait)
        raise _too_many_attempts(wait)

    # scrypt runs outside the transaction, so logins do not wait for each other's hashing. A password longer than any
    # GLOW password could be is refused before NFKC and scrypt, and its attempt still counts.
    user = users.find_user(email) if email else None
    if len(password) > auth.MAX_LOGIN_PASSWORD_CHARS or not auth.verify_password(
            password, user["password_hash"] if user else None):
        logger.info("login failed for %s from %s", who, ip)
        raise _bad_credentials()

    if not _start_session(response, user["id"], password_hash=user["password_hash"]):
        logger.info("login failed for %s from %s: the password changed during the check", who, ip)
        raise _bad_credentials()   # as for a wrong password; this attempt stays counted
    db.connect().execute("DELETE FROM login_attempts WHERE email = ?", (email,))   # this email starts again; the IP's
                                                                                   # other attempts still count
    logger.info("login %s %s from %s", user["id"], who, ip)
    return {"user": public_user(user)}


@router.get("/api/me")
def me(user: dict = Depends(current_user)) -> dict:
    """Who is signed in, their badges (BE-09: [{"perk_id", "title"}], first unlocked first) and their TikTok
    connection (BE-08, a labelled demo for now: glow/tiktok.py)."""
    return {"user": public_user(user), "badges": perks.badges(user["id"]), "tiktok": tiktok.me_block(user["id"])}


@router.post("/api/auth/logout", status_code=204)
def logout(request: Request) -> Response:
    """Sign out: the session is deleted on the server and the cookie cleared. 204 also when no one was signed in."""
    token = request.cookies.get(auth.SESSION_COOKIE)
    if token:
        ended = db.connect().execute("DELETE FROM sessions WHERE token_hash = ? RETURNING user_id",
                                     (auth.hash_token(token),)).fetchall()
        for row in ended:
            logger.info("logout %s", row["user_id"])
    response = Response(status_code=204)
    response.delete_cookie(**auth.cleared_session_cookie())
    return response
