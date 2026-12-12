"""Password reset by email (BE-21, US-18): ask for a link, then set a new password with it.

    POST /api/auth/password-reset          {"email"}             -> 202 {"sent": true}, always the same
    POST /api/auth/password-reset/confirm  {"token", "password"} -> 200 {"user": User} + cookie

Asking for a link answers 202 whether or not the account exists and whether or not the limit is reached, so the form
does not reveal who has an account. Before answering, the request does the same work for every well-formed email: it
checks the format and queues the rest (BackgroundTasks). Finding the account, the limit of 3 links per hour, the link
and the email all run after the response, so the answer's timing does not tell accounts apart either.

A new link voids the older ones only once its email went out. If sending fails, the new link is deleted, so it neither
counts towards the 3 per hour nor voids anything, and the link already in the fan's inbox keeps working. On an HTTPS server (GLOW_HTTPS=1) nothing is sent without
GLOW_SMTP_HOST and an https:// GLOW_PUBLIC_URL (password_reset.setup_problem), so working links never go to the log.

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


@router.post("/api/auth/password-reset", status_code=202)
def request_reset(background: BackgroundTasks, body: dict = Depends(json_object)) -> dict:
    """Check the email's format (400 invalid_email), queue send_reset_link and answer 202. Nothing here depends on
    whether the account exists."""
    try:
        email = auth.normalize_email(body.get("email"))
    except auth.AuthInputError:
        raise ApiError(400, "invalid_email", "this is not an email address") from None
    background.add_task(send_reset_link, email)
    return SENT


def send_reset_link(email: str) -> None:
    """Runs after the 202: send a reset link if the email has an account and fewer than 3 links went to it in the last
    hour. Once the email is sent, the older unused links stop working; if sending fails, the new link is deleted.
    Every outcome is logged by masked email; a failed send is logged, not raised: the fan already has their answer."""
    who = auth.mask_email(email)
    problem = password_reset.setup_problem()
    if problem:
        logger.error("%s: nothing sent to %s", problem, who)
        return
    try:
        provider = mail.provider_from_env()
    except ValueError as error:   # the message names the variable, never a secret
        logger.error("password reset email to %s not sent: %s", who, error)
        return

    user = users.find_user(email)
    if user is None:
        logger.info("password reset for %s: no account, nothing sent", who)
        return
    now = auth.utc_now()
    token, token_hash = password_reset.new_reset_token()
    window_start = auth.iso(now - timedelta(seconds=password_reset.LINK_WINDOW_S))
    with db.transaction() as conn:   # counted and saved under the write lock: parallel requests cannot pass 3
        recent = [auth.parse_iso(row["created_at"]) for row in conn.execute(
            "SELECT created_at FROM password_resets WHERE user_id = ? AND created_at > ?", (user["id"], window_start))]
        allowed = password_reset.may_send_link(recent, now)
        if allowed:
            conn.execute("INSERT INTO password_resets (token_hash, user_id, created_at, expires_at)"
                         " VALUES (?, ?, ?, ?)",
                         (token_hash, user["id"], auth.iso(now), auth.iso(password_reset.reset_expires_at(now))))
    if not allowed:
        logger.warning("password reset for %s %s: %d links in the last hour, nothing sent",
                       user["id"], who, len(recent))
        return

    subject, text = password_reset.reset_email(password_reset.reset_link(token))
    conn = db.connect()
    if not mail.send_with_retry(provider, email, subject, text):
        conn.execute("DELETE FROM password_resets WHERE token_hash = ?", (token_hash,))
        logger.warning("password reset for %s %s: email not sent, link deleted", user["id"], who)
        return
    # The new link is in the fan's inbox: the links made before it stop working. rowid gives the order the links were
    # made in (created_at has whole seconds), so of two links sent at the same moment the newer one always survives.
    conn.execute("UPDATE password_resets SET used_at = ? WHERE user_id = ? AND used_at IS NULL"
                 " AND rowid < (SELECT rowid FROM password_resets WHERE token_hash = ?)",
                 (auth.iso(auth.utc_now()), user["id"], token_hash))
    logger.info("password reset for %s %s: link sent", user["id"], who)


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
