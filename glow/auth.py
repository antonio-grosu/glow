"""Accounts (BE-02): email and password rules, password hashing, session tokens, the session cookie and the login
rate limit.

Pure functions on Python's standard library: no database and no HTTP here, so every rule can be tested on its own.
The routes (glow/auth_api.py) turn an AuthInputError into the error format `{"detail", "code"}` of glow/errors.py;
the users table is glow/users.py.

Privacy (CLAUDE.md §4): a password is never stored, logged or returned; it is kept only as a salted scrypt hash. A full
email address is never logged or returned either: only mask_email() ("a•••@gmail.com").
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import math
import os
import secrets
import string
import unicodedata
from datetime import datetime, timedelta, timezone
from email.utils import parseaddr
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMMON_PASSWORDS = ROOT / "data" / "common_passwords.txt"

MAX_EMAIL_CHARS = 254
MIN_PASSWORD_CHARS = 8
MAX_PASSWORD_CHARS = 128
MAX_LOGIN_PASSWORD_CHARS = 4 * MAX_PASSWORD_CHARS   # longer is refused at login before NFKC or scrypt even run
MAX_DISPLAY_NAME_CHARS = 40

# scrypt cost of new hashes: 16 MiB of memory and a few tens of milliseconds per password.
# Trade-off, for the team to decide: OWASP's Password Storage Cheat Sheet gives N=2^14, r=8, p=5 as the 16 MiB
# equivalent of its minimum (N=2^17, p=1). p=5 makes each guess 5 times more expensive for an attacker who stole the
# database, and each login about 4 times slower here (median 121 ms instead of 28 ms on the team's 16-core laptop),
# so a flood of logins also costs the server 4 times more CPU. We keep p=1 for now; the hash names its parameters,
# so hashes made today still verify after a change.
SCRYPT_N, SCRYPT_R, SCRYPT_P, SCRYPT_DKLEN = 2**14, 8, 1, 32
SALT_BYTES = 16
MAX_SCRYPT_MEMORY = 64 * 2**20   # stored hashes that would need more are refused, not computed

SESSION_COOKIE = "glow_session"
SESSION_MAX_AGE_S = 30 * 24 * 3600   # 2592000: a fan stays signed in for 30 days
LAST_SEEN_EVERY_S = 3600             # sessions.last_seen_at is written at most once an hour

WINDOW_S = 15 * 60    # failed logins (and refused sign-ups) count for 15 minutes
MAX_PER_EMAIL = 5     # failures for one email within the window
MAX_PER_IP = 20       # failures from one IP within the window; GLOW_LOGIN_MAX_PER_IP overrides it
MAX_TAKEN_PER_IP = 10   # sign-ups answered "email_taken" from one IP within the window; GLOW_SIGNUP_MAX_TAKEN_PER_IP

# What an address may hold: what a mail system reads exactly as typed. The local part (before @) allows non-ASCII
# letters too, so names with diacritics stay possible; the domain is plain ASCII.
LOCAL_PART_SYMBOLS = frozenset(".!#$%&'*+/=?^_`{|}~-")
DOMAIN_CHARS = frozenset(string.ascii_lowercase + string.digits + "-.")

USER_ID_CHARS = string.ascii_lowercase + string.digits
MASK = "•••"


class AuthInputError(ValueError):
    """Sign-up or login input GLOW refuses. `code` is the API error code (e.g. "invalid_email"), `reason` the detail
    (e.g. "too_short" for "weak_password")."""

    def __init__(self, code: str, reason: str | None = None):
        super().__init__(code if reason is None else f"{code}: {reason}")
        self.code = code
        self.reason = reason


# --- time ----------------------------------------------------------------------------------------------------------

def utc_now() -> datetime:
    """Now, in UTC, to the second (the precision of the times in the database)."""
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso(moment: datetime) -> str:
    """A time as the database stores it: "2026-12-12T20:00:00Z" (UTC, so the text sorts like the time)."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(text: str) -> datetime:
    """The time a database column holds (the reverse of iso())."""
    return datetime.fromisoformat(text)


# --- email ---------------------------------------------------------------------------------------------------------

def _local_char_ok(c: str) -> bool:
    return (c.isascii() and c.isalnum()) or c in LOCAL_PART_SYMBOLS or (not c.isascii() and c.isalpha())


def normalize_email(raw: object) -> str:
    """The address as stored in `users.email`: Unicode NFKC, trimmed, lower-case. Only the format is checked (no DNS, no
    confirmation email), and only a conservative shape is accepted, so the stored address is exactly the one a mail
    system delivers to: "x<victim@corp.ro>" would reach victim@corp.ro, so it is refused.

    - before @: letters (diacritics too), digits and .!#$%&'*+/=?^_`{|}~- ; no leading, trailing or double dot;
    - after @: ASCII letters, digits, - and . ; at least two labels, none empty, none starting or ending with -;
    - nothing else: no <>"(),;:\\[] and no spaces; at most 254 characters;
    - and email.utils.parseaddr() must read back the same address."""
    if not isinstance(raw, str):
        raise AuthInputError("invalid_email")
    email = unicodedata.normalize("NFKC", raw).strip().lower()   # "ș" typed as one character or as s + comma below
    local, _, domain = email.partition("@")
    labels = domain.split(".")
    if (len(email) > MAX_EMAIL_CHARS
            or email.count("@") != 1
            or not local or local.startswith(".") or local.endswith(".") or ".." in local
            or not all(_local_char_ok(c) for c in local)
            or not set(domain) <= DOMAIN_CHARS
            or len(labels) < 2 or not all(labels)          # "a@gmail", "a@.ro", "a@gmail.", "a@gmail..ro"
            or any(label.startswith("-") or label.endswith("-") for label in labels)
            or parseaddr(email)[1] != email):              # what a mail system reads is this very address
        raise AuthInputError("invalid_email")
    return email


def mask_email(email: str) -> str:
    """The only form of an email that may appear in logs or responses: "ana@gmail.com" -> "a•••@gmail.com"."""
    local, at, domain = str(email).strip().lower().rpartition("@")
    if not at:
        return MASK                      # not an address: show nothing of it
    return f"{local[:1]}{MASK}@{domain}"


# --- password ------------------------------------------------------------------------------------------------------

@lru_cache(maxsize=1)
def common_passwords() -> frozenset[str]:
    """The most common passwords (data/common_passwords.txt), lower-case, read once. Lines starting with # are
    comments."""
    lines = COMMON_PASSWORDS.read_text(encoding="utf-8").splitlines()
    return frozenset(line.strip().lower() for line in lines if line.strip() and not line.startswith("#"))


def normalize_password(password: str) -> str:
    """Unicode NFKC, as NIST 800-63B advises: "ș" typed as one character or as "s" + a comma below, or a "ﬁ" ligature,
    give the same password on every keyboard. Applied before every check and every hash; nothing is trimmed."""
    return unicodedata.normalize("NFKC", password)


def password_problem(password: str) -> str | None:
    """Why a new password is refused ("too_short", "too_long", "too_common"), or None if it is fine. Any character is
    allowed, spaces too, and the password is never trimmed."""
    password = normalize_password(password)
    if len(password) < MIN_PASSWORD_CHARS:
        return "too_short"
    if len(password) > MAX_PASSWORD_CHARS:
        return "too_long"
    if password.lower() in common_passwords():
        return "too_common"
    return None


def _utf8(text: str) -> bytes:
    # surrogatepass: a lone surrogate (valid in JSON, not in UTF-8) must not crash a login
    return text.encode("utf-8", "surrogatepass")


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _format_hash(n: int, r: int, p: int, salt: bytes, digest: bytes) -> str:
    return f"scrypt${n}${r}${p}${_b64(salt)}${_b64(digest)}"


def _parse_hash(stored: str) -> tuple[int, int, int, bytes, bytes] | None:
    """(n, r, p, salt, digest) of a stored hash, or None if it is not one GLOW wrote or would cost too much."""
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        n, r, p = int(n), int(r), int(p)
        salt, digest = base64.b64decode(salt, validate=True), base64.b64decode(digest, validate=True)
    except (AttributeError, TypeError, ValueError, binascii.Error):
        return None
    sane = (scheme == "scrypt" and n > 1 and n & (n - 1) == 0 and 1 <= r and 1 <= p <= 16
            and 128 * n * r <= MAX_SCRYPT_MEMORY and salt and 16 <= len(digest) <= 64)
    return (n, r, p, salt, digest) if sane else None


def _scrypt(password: str, n: int, r: int, p: int, salt: bytes, dklen: int) -> bytes:
    return hashlib.scrypt(_utf8(normalize_password(password)), salt=salt, n=n, r=r, p=p, dklen=dklen, maxmem=2 * MAX_SCRYPT_MEMORY)


def hash_password(password: str) -> str:
    """A salted scrypt hash that names its own parameters, so they can change later:
    "scrypt$16384$8$1$<salt base64>$<hash base64>". The password itself is not in it."""
    salt = secrets.token_bytes(SALT_BYTES)
    return _format_hash(SCRYPT_N, SCRYPT_R, SCRYPT_P, salt,
                        _scrypt(password, SCRYPT_N, SCRYPT_R, SCRYPT_P, salt, SCRYPT_DKLEN))


# Checked when the email is unknown (or the stored hash unreadable), so that "no such account" takes as long as "wrong
# password" and nobody can learn from the timing which emails have accounts. No password hashes to 32 zero bytes, and
# the answer is False anyway.
_DUMMY = (SCRYPT_N, SCRYPT_R, SCRYPT_P, bytes(SALT_BYTES), bytes(SCRYPT_DKLEN))


def verify_password(password: str, stored: str | None) -> bool:
    """True if `password` matches the stored hash. With `stored=None` (unknown email) scrypt still runs once on a
    dummy hash and the answer is False: the same work, so about the same time, as a wrong password."""
    parsed = _parse_hash(stored) if stored is not None else None
    n, r, p, salt, digest = parsed or _DUMMY
    matches = hmac.compare_digest(_scrypt(password, n, r, p, salt, len(digest)), digest)
    return matches and parsed is not None


# --- sessions ------------------------------------------------------------------------------------------------------

def hash_token(token: str) -> str:
    """SHA-256 (hex) of a session token: what `sessions.token_hash` holds. The database never holds the token."""
    return hashlib.sha256(_utf8(token)).hexdigest()


def new_session_token() -> tuple[str, str]:
    """(token for the cookie, its hash for the database). 32 random bytes, URL-safe."""
    token = secrets.token_urlsafe(32)
    return token, hash_token(token)


def session_expires_at(now: datetime) -> datetime:
    """When a session started at `now` ends (30 days later)."""
    return now + timedelta(seconds=SESSION_MAX_AGE_S)


def session_cookie(token: str) -> dict:
    """Keyword arguments for Starlette's `Response.set_cookie`. JavaScript cannot read the cookie (HttpOnly), other
    sites do not send it (SameSite=Lax), and it goes over HTTPS only when the server runs on HTTPS (GLOW_HTTPS=1)."""
    return {"key": SESSION_COOKIE, "value": token, "max_age": SESSION_MAX_AGE_S, **_cookie_scope()}


def cleared_session_cookie() -> dict:
    """Keyword arguments for Starlette's `Response.delete_cookie` at sign-out: the same cookie (name, path, flags) as
    session_cookie(), or the browser would keep it."""
    return {"key": SESSION_COOKIE, **_cookie_scope()}


def _cookie_scope() -> dict:
    return {"path": "/", "secure": os.environ.get("GLOW_HTTPS") == "1", "httponly": True, "samesite": "lax"}


# --- users ---------------------------------------------------------------------------------------------------------

def new_user_id() -> str:
    """A short random user id such as "u_8f3k2a" (6 lower-case letters or digits)."""
    return "u_" + "".join(secrets.choice(USER_ID_CHARS) for _ in range(6))


def clean_display_name(raw: object) -> str | None:
    """The display name as stored: whitespace collapsed to single spaces, control and format characters removed (e.g. a
    right-to-left override that would make a name read backwards), trimmed, cut to 40 characters. Empty (or not text)
    gives None: no name is stored unless the fan typed one (CLAUDE.md §4, minors)."""
    if not isinstance(raw, str):
        return None
    name = " ".join(raw.split())                                                  # newlines and tabs become spaces
    name = "".join(c for c in name if unicodedata.category(c) not in ("Cc", "Cf", "Cs"))  # control, format, surrogate
    name = name.strip()[:MAX_DISPLAY_NAME_CHARS].strip()
    return name or None


def public_user(row) -> dict:
    """The `User` object of the API from a `users` row: id, role, display name and the masked email. Never the email
    or the password hash."""
    return {"id": row["id"], "role": row["role"], "display_name": row["display_name"],
            "email_masked": mask_email(row["email"])}


# --- login rate limit ----------------------------------------------------------------------------------------------

def _seconds(delta) -> float:
    """A time difference in seconds, for times given as datetimes or as numbers of seconds (time.time())."""
    return delta.total_seconds() if isinstance(delta, timedelta) else float(delta)


def _wait(failures: list, limit: int, now) -> float:
    """Seconds until fewer than `limit` of `failures` are inside the window (0 if that is already so)."""
    recent = sorted(t for t in failures if _seconds(now - t) < WINDOW_S)
    if len(recent) < limit:
        return 0.0
    # the next attempt is allowed once this failure (and every older one) has left the window
    leaves_window = recent[len(recent) - limit]
    return WINDOW_S - _seconds(now - leaves_window)


def _whole_seconds(wait: float) -> int:
    return max(1, math.ceil(wait)) if wait > 0 else 0


def env_limit(name: str, default: int) -> int:
    """A limit the server may change in its environment (e.g. GLOW_LOGIN_MAX_PER_IP=500): a whole number of at least 1,
    otherwise the default."""
    try:
        value = int(os.environ.get(name, default))
    except ValueError:
        return default
    return value if value >= 1 else default


def login_max_per_ip() -> int:
    """Failed logins allowed from one IP per window: 20, or GLOW_LOGIN_MAX_PER_IP. Raise it where thousands of fans
    share one IP (festival Wi-Fi, mobile carrier NAT)."""
    return env_limit("GLOW_LOGIN_MAX_PER_IP", MAX_PER_IP)


def signup_max_taken_per_ip() -> int:
    """Sign-ups answered "email_taken" from one IP per window: 10, or GLOW_SIGNUP_MAX_TAKEN_PER_IP."""
    return env_limit("GLOW_SIGNUP_MAX_TAKEN_PER_IP", MAX_TAKEN_PER_IP)


def lockout_seconds(email_failures: list, ip_failures: list, now) -> int:
    """How long a login must wait, in whole seconds: 0 = allowed. At most 5 failures per email and 20 per IP (or
    GLOW_LOGIN_MAX_PER_IP) within 15 minutes; older failures are ignored. Times are datetimes or seconds, all of the
    same kind as `now`."""
    return _whole_seconds(max(_wait(email_failures, MAX_PER_EMAIL, now), _wait(ip_failures, login_max_per_ip(), now)))


def signup_lockout_seconds(taken_answers: list, now) -> int:
    """How long sign-up from one IP must wait after too many "email_taken" answers (10 in 15 minutes, or
    GLOW_SIGNUP_MAX_TAKEN_PER_IP): 0 = allowed. Successful sign-ups never count: a GLOW stand signs many fans up on one
    Wi-Fi."""
    return _whole_seconds(_wait(taken_answers, signup_max_taken_per_ip(), now))
