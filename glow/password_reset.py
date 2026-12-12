"""Password reset (BE-21, US-18): the rules as pure functions, no database and no HTTP.

A fan who forgot their password asks for a link by email. The link holds a random token; the database keeps only its
hash (auth.hash_token), so a copy of the database cannot reset anyone's password. The link works once, for 30 minutes,
and at most 3 links go to one email per hour, so the form cannot be used to flood someone's inbox.

    GLOW_PUBLIC_URL   the web app's address, for the link in the email (default: the development server;
                      required, https://, on an HTTPS server: see setup_problem)
"""
from __future__ import annotations

import os
import secrets
from datetime import datetime, timedelta

from glow.auth import hash_token

TOKEN_BYTES = 32                  # US-18: 32 random bytes
RESET_TTL_S = 30 * 60             # 1800: a link works for 30 minutes
MAX_LINKS_PER_HOUR = 3            # US-18 AC5: more requests for one email within an hour send nothing
LINK_WINDOW_S = 3600
DEFAULT_PUBLIC_URL = "http://127.0.0.1:5173"   # the web app in development (web/vite.config.ts)


def new_reset_token() -> tuple[str, str]:
    """(token for the link, its hash for the database). Only the hash is ever stored."""
    token = secrets.token_urlsafe(TOKEN_BYTES)
    return token, hash_token(token)


def reset_expires_at(now: datetime) -> datetime:
    """When a link sent at `now` stops working (30 minutes later)."""
    return now + timedelta(seconds=RESET_TTL_S)


def may_send_link(recent_link_times: list[datetime], now: datetime) -> bool:
    """False when 3 or more links already went to this email in the last hour: the request then sends nothing, and the
    fan sees the same answer as always. Links sent an hour ago or earlier no longer count."""
    in_last_hour = [t for t in recent_link_times if (now - t).total_seconds() < LINK_WINDOW_S]
    return len(in_last_hour) < MAX_LINKS_PER_HOUR


def reset_link(token: str) -> str:
    """The link in the email: <GLOW_PUBLIC_URL>/#/reset/<token>, which opens the web app's reset screen (FE-17)."""
    base = os.environ.get("GLOW_PUBLIC_URL", "").strip() or DEFAULT_PUBLIC_URL
    return f"{base.rstrip('/')}/#/reset/{token}"


def setup_problem() -> str | None:
    """Why this server must not send reset emails, or None. Only an HTTPS server (GLOW_HTTPS=1) is checked: there,
    the console provider would print working links into the server's log, and a missing GLOW_PUBLIC_URL would send
    fans a link to the development address."""
    if os.environ.get("GLOW_HTTPS") != "1":
        return None
    if not os.environ.get("GLOW_SMTP_HOST", "").strip():
        return "password reset needs GLOW_SMTP_HOST on an HTTPS server"
    if not os.environ.get("GLOW_PUBLIC_URL", "").strip().startswith("https://"):
        return "password reset needs GLOW_PUBLIC_URL (the web app's https:// address) on an HTTPS server"
    return None


def reset_email(link: str) -> tuple[str, str]:
    """(subject, text) of the reset email, in Romanian. Only the link and a short explanation (US-18, privacy): no name,
    no email address, no marketing."""
    minutes = RESET_TTL_S // 60
    subject = "Resetează parola GLOW"
    text = (
        "Salut!\n"
        "\n"
        "Cineva a cerut resetarea parolei contului tău GLOW. Dacă ai fost tu, deschide linkul de mai jos și alege "
        "o parolă nouă:\n"
        "\n"
        f"{link}\n"
        "\n"
        f"Linkul funcționează o singură dată, timp de {minutes} de minute.\n"
        "\n"
        "Dacă nu ai fost tu, ignoră acest email: parola ta rămâne aceeași.\n"
        "\n"
        "Echipa GLOW\n"
    )
    return subject, text
