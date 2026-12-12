"""Password reset by email (BE-21, US-18): ask for a link, then set a new password with it.

    POST /api/auth/password-reset          {"email"}             -> 202 {"sent": true}, always the same
    POST /api/auth/password-reset/confirm  {"token", "password"} -> 200 {"user": User} + cookie

Asking for a link answers 202 whether or not the account exists and whether or not the limit is reached, so the form
does not reveal who has an account and cannot flood an inbox (at most 3 links per email per hour). The email goes out
after the response (BackgroundTasks), so the answer's timing does not reveal it either.

Confirming checks the password rules first (400 weak_password, the link stays usable), then claims the link in one
statement, so it works only once. An unknown, expired or used link gets the same 410 reset_link_expired. A new
password signs the account out everywhere and signs this browser in.

The database keeps only the token's hash; logs name accounts by masked email or id, never the token or the link.
"""
from __future__ import annotations

import logging
from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, Response

from glow import auth, db, mail, password_reset, users
from glow.auth_api import WEAK_PASSWORD, _start_session, json_object, public_user
from glow.errors import ApiError

router = APIRouter()
# uvicorn shows only its own loggers; as a child of "uvicorn.error" these lines appear in the server's output
logger = logging.getLogger("uvicorn.error").getChild("glow.password_reset")

SENT = {"sent": True}   # the one answer to every well-formed request


def _send_reset_email(email: str, subject: str, text: str) -> None:
    """Runs after the response. A broken mail setup is logged here instead of changing the answer."""
    try:
        provider = mail.provider_from_env()
    except ValueError as error:   # the message names the variable, never a secret
        logger.error("password reset email to %s not sent: %s", auth.mask_email(email), error)
        return
    mail.send_with_retry(provider, email, subject, text)


@router.post("/api/auth/password-reset", status_code=202)
def request_reset(background: BackgroundTasks, body: dict = Depends(json_object)) -> dict:
    """Send a reset link to this email if it has an account and fewer than 3 links went to it in the last hour. A new
    link voids the older unused ones. 400 invalid_email only for something that is not an email address."""
    try:
        email = auth.normalize_email(body.get("email"))
    except auth.AuthInputError:
        raise ApiError(400, "invalid_email", "this is not an email address") from None
    who = auth.mask_email(email)
    user = users.find_user(email)
    if user is None:
        logger.info("password reset for %s: no account, nothing sent", who)
        return SENT

    now = auth.utc_now()
    token, token_hash = password_reset.new_reset_token()
    window_start = auth.iso(now - timedelta(seconds=password_reset.LINK_WINDOW_S))
    with db.transaction() as conn:   # counted and saved under the write lock: parallel requests cannot pass 3
        recent = [auth.parse_iso(row["created_at"]) for row in conn.execute(
            "SELECT created_at FROM password_resets WHERE user_id = ? AND created_at > ?", (user["id"], window_start))]
        allowed = password_reset.may_send_link(recent, now)
        if allowed:
            conn.execute("UPDATE password_resets SET used_at = ? WHERE user_id = ? AND used_at IS NULL",
                         (auth.iso(now), user["id"]))
            conn.execute("INSERT INTO password_resets (token_hash, user_id, created_at, expires_at)"
                         " VALUES (?, ?, ?, ?)",
                         (token_hash, user["id"], auth.iso(now), auth.iso(password_reset.reset_expires_at(now))))
    if not allowed:
        logger.warning("password reset for %s %s: %d links in the last hour, nothing sent",
                       user["id"], who, len(recent))
        return SENT

    subject, text = password_reset.reset_email(password_reset.reset_link(token))
    background.add_task(_send_reset_email, email, subject, text)
    logger.info("password reset for %s %s: link created, email queued", user["id"], who)
    return SENT


@router.post("/api/auth/password-reset/confirm")
def confirm_reset(response: Response, body: dict = Depends(json_object)) -> dict:
    """Set a new password with a reset link: the account is signed out everywhere, and this browser signed in."""
    password = body.get("password") if isinstance(body.get("password"), str) else ""
    problem = auth.password_problem(password)
    if problem:   # before the link is claimed, so the fan can try another password with the same link
        raise ApiError(400, "weak_password", WEAK_PASSWORD[problem], reason=problem)

    token = body.get("token") if isinstance(body.get("token"), str) else ""
    now = auth.iso(auth.utc_now())
    # One statement claims the link: of two confirms at the same moment, only one finds used_at still empty.
    claimed = db.connect().execute(
        "UPDATE password_resets SET used_at = ? WHERE token_hash = ? AND used_at IS NULL AND expires_at > ?"
        " RETURNING user_id", (now, auth.hash_token(token), now)).fetchone()
    if claimed is None:
        logger.info("password reset refused: unknown, expired or used link")
        raise ApiError(410, "reset_link_expired", "this link has expired or was already used: ask for a new one")

    user = db.connect().execute("SELECT * FROM users WHERE id = ?", (claimed["user_id"],)).fetchone()
    ended = users.set_password(user["email"], password)   # also ends every session of the account
    _start_session(response, user["id"])
    logger.info("password reset for %s %s: new password, %d session(s) signed out",
                user["id"], auth.mask_email(user["email"]), ended)
    return {"user": public_user(user)}
