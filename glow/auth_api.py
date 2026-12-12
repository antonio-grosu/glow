"""Sign-up, sign-in and sign-out (BE-02), and the dependencies other endpoints use to know who is calling.

    POST /api/auth/signup  {"email", "password", "display_name"?, "terms_version"}  -> 201 {"user": User} + cookie
    POST /api/auth/login   {"email", "password"}                                    -> 200 {"user": User} + cookie
    GET  /api/me                                                                    -> 200 {"user": User}
    POST /api/auth/logout                                                           -> 204, cookie cleared

    User = {"id": "u_8f3k2a", "role": "fan" | "staff", "display_name": str | None, "email_masked": "a•••@gmail.com"}

Other endpoints: `user: dict = Depends(current_user)` (401 not_signed_in) or `Depends(require_staff)` (403 forbidden).
The session is the `glow_session` cookie; the database keeps only its SHA-256. Logins are limited to 5 failures per email
and 20 per IP in 15 minutes (glow/auth.py). Logs name accounts by masked email or id only.
"""
from __future__ import annotations

import logging
import math
from datetime import timedelta

from fastapi import APIRouter, Depends, Request, Response

from glow import auth, db, users
from glow.errors import ApiError

router = APIRouter()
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
    """The request's JSON object, or {} if the body is missing or is not one. Missing or wrong fields then reach GLOW's
    own checks (invalid_email, weak_password, bad_credentials) instead of FastAPI's 422, which has no `code`."""
    try:
        body = await request.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _text(body: dict, field: str) -> str:
    """A field that must be text; anything else counts as empty."""
    value = body.get(field)
    return value if isinstance(value, str) else ""


def _client_ip(request: Request) -> str:
    # behind a proxy, uvicorn's --proxy-headers --forwarded-allow-ips=<proxy> puts the real client here (README.md)
    return request.client.host if request.client else "unknown"


# --- sessions ------------------------------------------------------------------------------------------------------

def _start_session(response: Response, user_id: str) -> None:
    """Sign this browser in: a new session row (only the token's hash) and the cookie holding the token."""
    now = auth.utc_now()
    token, token_hash = auth.new_session_token()
    conn = db.connect()
    conn.execute("DELETE FROM sessions WHERE user_id = ? AND expires_at <= ?", (user_id, auth.iso(now)))
    conn.execute("INSERT INTO sessions (token_hash, user_id, created_at, expires_at, last_seen_at)"
                 " VALUES (?, ?, ?, ?, ?)",
                 (token_hash, user_id, auth.iso(now), auth.iso(auth.session_expires_at(now)), auth.iso(now)))
    response.set_cookie(**auth.session_cookie(token))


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
def signup(response: Response, body: dict = Depends(json_object)) -> dict:
    """A new fan account, signed in at once. terms_version is accepted and not checked yet (BE-20)."""
    try:
        user = users.create_user(body.get("email"), _text(body, "password"), display_name=body.get("display_name"))
    except auth.AuthInputError as error:
        if error.code == "weak_password":
            raise ApiError(400, "weak_password", WEAK_PASSWORD[error.reason], reason=error.reason) from None
        raise ApiError(400, "invalid_email", "this is not an email address") from None
    except users.EmailTaken as error:
        logger.info("signup refused: %s already has an account", error)
        raise ApiError(409, "email_taken", "there is already an account with this email") from None
    _start_session(response, user["id"])
    logger.info("signup %s %s (%s)", user["id"], auth.mask_email(user["email"]), user["role"])
    return {"user": auth.public_user(user)}


FAILURES = {"email": "SELECT at FROM login_attempts WHERE email = ? AND at > ?",
            "ip": "SELECT at FROM login_attempts WHERE ip = ? AND at > ?"}


def _failures(by: str, value: str, since: str) -> list:
    """When the failed logins of this email (by="email") or IP (by="ip") since `since` happened."""
    return [auth.parse_iso(row["at"]) for row in db.connect().execute(FAILURES[by], (value, since))]


@router.post("/api/auth/login")
def login(request: Request, response: Response, body: dict = Depends(json_object)) -> dict:
    """Sign in with email and password. An unknown email and a wrong password get the same 401, after the same scrypt
    work. Too many failures get 429 with Retry-After; a refused 429 is not counted as another failure."""
    ip = _client_ip(request)
    try:
        email = auth.normalize_email(body.get("email"))
    except auth.AuthInputError:
        email = ""   # not an email: it can only fail, and it counts for the IP's limit
    who = auth.mask_email(email) if email else "(not an email)"
    now = auth.utc_now()
    window_start = auth.iso(now - timedelta(seconds=auth.WINDOW_S))
    conn = db.connect()
    conn.execute("DELETE FROM login_attempts WHERE at <= ?", (window_start,))   # out of the window: forget them

    wait = auth.lockout_seconds(_failures("email", email, window_start) if email else [],
                                _failures("ip", ip, window_start), now)
    if wait:
        logger.warning("login refused for %s from %s: too many failures, retry in %d s", who, ip, wait)
        raise ApiError(429, "too_many_attempts", f"too many failed attempts: try again in {math.ceil(wait / 60)} min",
                       retry_after_s=wait, headers={"Retry-After": str(wait)})

    user = users.find_user(email) if email else None
    if not auth.verify_password(_text(body, "password"), user["password_hash"] if user else None):
        conn.execute("INSERT INTO login_attempts (email, ip, at) VALUES (?, ?, ?)", (email, ip, auth.iso(now)))
        logger.info("login failed for %s from %s", who, ip)
        raise _bad_credentials()

    conn.execute("DELETE FROM login_attempts WHERE email = ?", (email,))   # this email starts again; the IP's other
    _start_session(response, user["id"])                                   # failures still count
    logger.info("login %s %s from %s", user["id"], who, ip)
    return {"user": auth.public_user(user)}


@router.get("/api/me")
def me(user: dict = Depends(current_user)) -> dict:
    """Who is signed in."""
    return {"user": auth.public_user(user)}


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
