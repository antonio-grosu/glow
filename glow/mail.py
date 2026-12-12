"""How GLOW sends email (BE-21): a small provider interface, a console provider for development, tests and the offline
demo, an SMTP provider for the server, and one retry when sending fails.

The email provider is not chosen yet (planning question Q16). Almost every provider accepts SMTP, so SmtpProvider works
with whichever one the team picks. Its settings come from environment variables, never from the repo:

    GLOW_SMTP_HOST      the SMTP server; when it is not set, emails are printed to the console instead
    GLOW_SMTP_PORT      587 (default): STARTTLS; 465: TLS from the start
    GLOW_SMTP_USER      login user; no login when it is not set
    GLOW_SMTP_PASSWORD  login password
    GLOW_MAIL_FROM      the sender, e.g. "GLOW <noreply@example.com>"

Privacy (CLAUDE.md §4): a log never holds a full email address (only mask_email()), a password or the email's text.
Standard library only.
"""
from __future__ import annotations

import logging
import os
import smtplib
import ssl
import sys
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr
from typing import Mapping, Protocol

from glow.auth import mask_email

# uvicorn shows only its own loggers; as a child of "uvicorn.error" these lines appear in the server's output
logger = logging.getLogger("uvicorn.error").getChild("glow.mail")

STARTTLS_PORT = 587       # starts in plain text, then switches to TLS before logging in
IMPLICIT_TLS_PORT = 465   # TLS from the first byte
SMTP_TIMEOUT_S = 10       # per network operation: a stuck server must not hold a request for long
ATTEMPTS = 2              # US-18 AC6: if sending fails, try once more


class MailProvider(Protocol):
    """Anything that can send one plain-text email. `send` raises if the email was not accepted."""

    def send(self, to: str, subject: str, text: str) -> None: ...


def check_recipient(to: str) -> None:
    """Raise ValueError unless `to` is one plain address, so the email goes exactly where it says. An address such as
    "x<victim@corp.ro>" would be delivered to victim@corp.ro: many such accounts could flood one inbox (US-18 AC5).
    The error names no address."""
    if not isinstance(to, str) or "@" not in to or parseaddr(to)[1] != to:
        raise ValueError("the recipient is not one plain email address")


class ConsoleProvider:
    """Development, tests and the offline demo: prints the email to stdout instead of sending it. The recipient is
    masked; the text, with its link, is printed on purpose, so the developer can open the link."""

    def send(self, to: str, subject: str, text: str) -> None:
        check_recipient(to)
        bar = "=" * 72
        print(f"\n{bar}\n"
              f"GLOW email · console provider, nothing was sent\n"
              f"To:      {mask_email(to)}\n"
              f"Subject: {subject}\n"
              f"{'-' * 72}\n"
              f"{text.rstrip()}\n"
              f"{bar}\n", flush=True)


class SmtpProvider:
    """Sends a plain-text UTF-8 email through any SMTP server. Never in plain text: port 465 uses TLS from the start,
    every other port switches to TLS with STARTTLS before logging in. Logs in only when a user is set."""

    def __init__(self, host: str, sender: str, port: int = STARTTLS_PORT, user: str | None = None,
                 password: str | None = None, timeout: float = SMTP_TIMEOUT_S):
        self.host, self.sender, self.port = host, sender, port
        self.user, self.password, self.timeout = user, password, timeout

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> SmtpProvider:
        """The provider described by the GLOW_SMTP_* and GLOW_MAIL_FROM variables. Raises ValueError if they are
        incomplete; the reset flow logs that and sends nothing."""
        env = os.environ if env is None else env
        host = env.get("GLOW_SMTP_HOST", "").strip()
        sender = env.get("GLOW_MAIL_FROM", "").strip()
        port = env.get("GLOW_SMTP_PORT", "").strip() or str(STARTTLS_PORT)
        if not host:
            raise ValueError("GLOW_SMTP_HOST is not set")
        if "@" not in parseaddr(sender)[1]:
            raise ValueError("GLOW_MAIL_FROM must be the sender's address, e.g. 'GLOW <noreply@example.com>'")
        if not port.isdigit() or not 0 < int(port) < 65536:
            raise ValueError(f"GLOW_SMTP_PORT must be a port number, not {port!r}")
        return cls(host, sender, int(port), user=env.get("GLOW_SMTP_USER") or None,
                   password=env.get("GLOW_SMTP_PASSWORD") or None)

    def __repr__(self) -> str:   # never shows the password
        return f"SmtpProvider(host={self.host!r}, port={self.port}, user={self.user!r}, sender={self.sender!r})"

    def message(self, to: str, subject: str, text: str) -> EmailMessage:
        """The email as sent: From, To, Subject, Date, Message-ID and a UTF-8 text body. Quoted-printable keeps the
        body plain ASCII on the wire, so diacritics survive any server."""
        msg = EmailMessage()
        msg["From"] = self.sender
        msg["To"] = to
        msg["Subject"] = subject
        msg["Date"] = formatdate(localtime=False)
        msg["Message-ID"] = make_msgid(domain=parseaddr(self.sender)[1].rpartition("@")[2] or "localhost")
        msg.set_content(text, charset="utf-8", cte="quoted-printable")
        return msg

    def send(self, to: str, subject: str, text: str) -> None:
        check_recipient(to)   # before connecting: nothing reaches the server
        msg = self.message(to, subject, text)
        context = ssl.create_default_context()
        if self.port == IMPLICIT_TLS_PORT:
            server = smtplib.SMTP_SSL(self.host, self.port, timeout=self.timeout, context=context)
        else:
            server = smtplib.SMTP(self.host, self.port, timeout=self.timeout)
        with server:
            if self.port != IMPLICIT_TLS_PORT:
                server.starttls(context=context)
            if self.user:
                server.login(self.user, self.password or "")
            server.send_message(msg)


def provider_from_env() -> MailProvider:
    """SmtpProvider when GLOW_SMTP_HOST is set, else ConsoleProvider (development, tests, the offline demo)."""
    if os.environ.get("GLOW_SMTP_HOST", "").strip():
        return SmtpProvider.from_env()
    return ConsoleProvider()


def send_with_retry(provider: MailProvider, to: str, subject: str, text: str) -> bool:
    """Send the email; if the provider fails, log it and try once more (US-18 AC6). Returns whether it was sent and
    never raises, so whoever asked for the email gets the same answer whatever happens.

    The log names the masked recipient and the error's type (and SMTP code) only: an error's message can hold the full
    address or the server's reply."""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            provider.send(to, subject, text)
            return True
        except Exception as error:   # any failure: network, TLS, login, refused recipient, a bug in a provider
            code = getattr(error, "smtp_code", None)
            reason = type(error).__name__ + (f" {code}" if isinstance(code, int) else "")
            if attempt < ATTEMPTS:
                logger.warning("email to %s failed (%s), trying once more", mask_email(to), reason)
            else:
                logger.error("email to %s not sent after %d attempts (%s)", mask_email(to), ATTEMPTS, reason)
    return False
