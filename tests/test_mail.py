"""How GLOW sends email (glow/mail.py, BE-21): the console provider, the SMTP provider against a fake server, choosing
the provider from the environment, and one retry. Pure unit tests: no database, no HTTP, no network."""
import email
import smtplib
import ssl
from email import policy

import pytest

from glow import mail

TO = "ana.popescu@gmail.com"
MASKED = "a•••@gmail.com"
SUBJECT = "Resetează parola GLOW"
TEXT = ("Linkul funcționează o singură dată: https://glow.example/#/reset/abc123\n"
        "Dacă nu ai fost tu, parola rămâne aceeași. Ș Ț ș ț ă â î")
SMTP_ENV = {"GLOW_SMTP_HOST": "smtp.example.com", "GLOW_SMTP_USER": "glow-mailer",
            "GLOW_SMTP_PASSWORD": "s3cret-smtp-pass", "GLOW_MAIL_FROM": "GLOW <noreply@glow.example>"}


@pytest.fixture(autouse=True)
def no_mail_env(monkeypatch):
    """Every test starts without mail settings, whatever the machine running the tests has."""
    for name in (*SMTP_ENV, "GLOW_SMTP_PORT"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def smtp_env(monkeypatch):
    for name, value in SMTP_ENV.items():
        monkeypatch.setenv(name, value)


class FakeSMTP:
    """Stands in for smtplib.SMTP: records what GLOW asks of the server, sends nothing."""
    implicit_tls = False

    def __init__(self, host, port, timeout=None, context=None):
        self.host, self.port, self.timeout, self.context = host, port, timeout, context
        self.calls, self.sent = [], []
        FakeSMTP.servers.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.calls.append("quit")

    def starttls(self, context=None):
        self.calls.append("starttls")
        self.tls_context = context

    def login(self, user, password):
        self.calls.append(("login", user, password))

    def send_message(self, msg):
        self.calls.append("send")
        self.sent.append(msg)


class FakeSMTPSSL(FakeSMTP):
    """Stands in for smtplib.SMTP_SSL (port 465)."""
    implicit_tls = True


@pytest.fixture
def servers(monkeypatch):
    """The fake servers GLOW connected to in this test, in order."""
    FakeSMTP.servers = []
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTPSSL)
    return FakeSMTP.servers


# --- console provider ----------------------------------------------------------------------------------------------

def test_console_provider_prints_the_email_with_the_recipient_masked(capsys):
    mail.ConsoleProvider().send(TO, SUBJECT, TEXT)
    out = capsys.readouterr().out
    assert MASKED in out
    assert TO not in out and "popescu" not in out
    assert SUBJECT in out
    assert TEXT in out                                  # the body, with the link, is printed on purpose
    assert "console provider" in out and "=" * 72 in out   # easy to spot in the server's output


# --- SMTP provider -------------------------------------------------------------------------------------------------

def test_smtp_on_port_587_switches_to_tls_then_logs_in_then_sends(smtp_env, servers):
    mail.SmtpProvider.from_env().send(TO, SUBJECT, TEXT)
    [server] = servers
    assert (server.host, server.port, server.implicit_tls) == ("smtp.example.com", 587, False)
    assert server.timeout == mail.SMTP_TIMEOUT_S
    assert server.calls == ["starttls", ("login", "glow-mailer", "s3cret-smtp-pass"), "send", "quit"]
    assert isinstance(server.tls_context, ssl.SSLContext)
    assert server.tls_context.verify_mode == ssl.CERT_REQUIRED      # the server's certificate is checked


def test_smtp_on_port_465_uses_tls_from_the_start(smtp_env, servers, monkeypatch):
    monkeypatch.setenv("GLOW_SMTP_PORT", "465")
    mail.SmtpProvider.from_env().send(TO, SUBJECT, TEXT)
    [server] = servers
    assert (server.port, server.implicit_tls) == (465, True)
    assert isinstance(server.context, ssl.SSLContext) and server.context.verify_mode == ssl.CERT_REQUIRED
    assert server.timeout == mail.SMTP_TIMEOUT_S
    assert server.calls == [("login", "glow-mailer", "s3cret-smtp-pass"), "send", "quit"]   # no STARTTLS


def test_smtp_on_another_port_still_uses_starttls(smtp_env, servers, monkeypatch):
    monkeypatch.setenv("GLOW_SMTP_PORT", "2525")
    mail.SmtpProvider.from_env().send(TO, SUBJECT, TEXT)
    assert servers[0].port == 2525 and servers[0].calls[0] == "starttls"


def test_smtp_logs_in_only_when_a_user_is_set(smtp_env, servers, monkeypatch):
    monkeypatch.delenv("GLOW_SMTP_USER")
    monkeypatch.delenv("GLOW_SMTP_PASSWORD")
    mail.SmtpProvider.from_env().send(TO, SUBJECT, TEXT)
    assert servers[0].calls == ["starttls", "send", "quit"]


def test_the_email_has_its_headers_and_a_utf8_plain_text_body(smtp_env, servers):
    mail.SmtpProvider.from_env().send(TO, SUBJECT, TEXT)
    [msg] = servers[0].sent
    assert msg["From"] == "GLOW <noreply@glow.example>"
    assert msg["To"] == TO
    assert msg["Subject"] == SUBJECT
    assert msg["Date"] and msg["Message-ID"].endswith("@glow.example>")
    assert msg.get_content_type() == "text/plain" and msg.get_content_charset() == "utf-8"
    assert not msg.is_multipart()

    # On the wire the whole email is ASCII (subject RFC 2047, body quoted-printable) ...
    wire = msg.as_bytes()
    assert wire.isascii()
    # ... and read back, the diacritics are intact.
    received = email.message_from_bytes(wire, policy=policy.default)
    assert received["Subject"] == SUBJECT
    assert received.get_content().rstrip("\n") == TEXT


def test_an_smtp_failure_raises(smtp_env, servers, monkeypatch):
    def refuse(self, msg):
        raise smtplib.SMTPServerDisconnected("Connection unexpectedly closed")
    monkeypatch.setattr(FakeSMTP, "send_message", refuse)
    with pytest.raises(smtplib.SMTPServerDisconnected):
        mail.SmtpProvider.from_env().send(TO, SUBJECT, TEXT)


@pytest.mark.parametrize("name, value, problem", [
    ("GLOW_MAIL_FROM", "", "GLOW_MAIL_FROM"),
    ("GLOW_MAIL_FROM", "GLOW", "GLOW_MAIL_FROM"),
    ("GLOW_SMTP_PORT", "smtp", "GLOW_SMTP_PORT"),
    ("GLOW_SMTP_PORT", "70000", "GLOW_SMTP_PORT"),
    ("GLOW_SMTP_HOST", "  ", "GLOW_SMTP_HOST"),
])
def test_incomplete_smtp_settings_are_refused_by_name(smtp_env, monkeypatch, name, value, problem):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match=problem):
        mail.SmtpProvider.from_env()


def test_the_smtp_password_is_not_in_the_providers_repr(smtp_env):
    assert "s3cret-smtp-pass" not in repr(mail.SmtpProvider.from_env())


# --- choosing the provider -----------------------------------------------------------------------------------------

def test_without_an_smtp_host_emails_go_to_the_console():
    assert isinstance(mail.provider_from_env(), mail.ConsoleProvider)


def test_with_an_smtp_host_emails_go_through_smtp(smtp_env):
    provider = mail.provider_from_env()
    assert isinstance(provider, mail.SmtpProvider)
    assert (provider.host, provider.port, provider.user) == ("smtp.example.com", 587, "glow-mailer")
    assert provider.sender == "GLOW <noreply@glow.example>"


def test_the_smtp_port_comes_from_the_environment(smtp_env, monkeypatch):
    monkeypatch.setenv("GLOW_SMTP_PORT", "465")
    assert mail.provider_from_env().port == 465


# --- one retry -----------------------------------------------------------------------------------------------------

class FlakyProvider:
    """Fails `failures` times with `error`, then sends. Counts the attempts."""

    def __init__(self, failures=0, error=None):
        self.failures, self.attempts, self.sent = failures, 0, []
        # an error whose message holds the full address, as smtplib's own do: it must not reach the log
        self.error = error or smtplib.SMTPRecipientsRefused({TO: (550, b"5.1.1 mailbox unavailable")})

    def send(self, to, subject, text):
        self.attempts += 1
        if self.attempts <= self.failures:
            raise self.error
        self.sent.append((to, subject, text))


def test_an_email_sent_the_first_time_is_not_sent_again(caplog):
    provider = FlakyProvider()
    assert mail.send_with_retry(provider, TO, SUBJECT, TEXT) is True
    assert provider.attempts == 1 and provider.sent == [(TO, SUBJECT, TEXT)]
    assert caplog.records == []


def test_after_one_failure_the_email_is_sent_once_more(caplog):
    provider = FlakyProvider(failures=1)
    assert mail.send_with_retry(provider, TO, SUBJECT, TEXT) is True
    assert provider.attempts == 2 and len(provider.sent) == 1
    [record] = caplog.records
    assert record.levelname == "WARNING" and record.name == mail.logger.name


def test_after_two_failures_it_gives_up_without_raising(caplog):
    provider = FlakyProvider(failures=5)
    assert mail.send_with_retry(provider, TO, SUBJECT, TEXT) is False
    assert provider.attempts == 2 and provider.sent == []
    assert [r.levelname for r in caplog.records] == ["WARNING", "ERROR"]


def test_any_provider_error_is_caught():
    assert mail.send_with_retry(FlakyProvider(failures=2, error=RuntimeError(TO)), TO, SUBJECT, TEXT) is False
    assert mail.send_with_retry(FlakyProvider(failures=1, error=OSError("network")), TO, SUBJECT, TEXT) is True


def test_the_log_names_the_masked_recipient_and_the_error_type_only(caplog):
    mail.send_with_retry(FlakyProvider(failures=2), TO, SUBJECT, TEXT)
    log = caplog.text
    assert MASKED in log and "SMTPRecipientsRefused" in log
    assert TO not in log and "popescu" not in log
    assert "mailbox unavailable" not in log             # the server's reply can quote the address
    assert SUBJECT not in log and "reset/abc123" not in log


def test_the_log_gives_the_smtp_code_when_there_is_one(caplog):
    error = smtplib.SMTPAuthenticationError(535, b"5.7.8 Username and Password not accepted")
    mail.send_with_retry(FlakyProvider(failures=2, error=error), TO, SUBJECT, TEXT)
    assert "SMTPAuthenticationError 535" in caplog.text
    assert "Password not accepted" not in caplog.text


def test_the_console_provider_works_through_the_retry(capsys):
    assert mail.send_with_retry(mail.provider_from_env(), TO, SUBJECT, TEXT) is True
    assert MASKED in capsys.readouterr().out


# --- the recipient is one plain address ----------------------------------------------------------------------------

ELSEWHERE = ["x<victim@corp.ro>", "Ana <ana@gmail.com>", "ana@gmail.com, victim@corp.ro", "victim@corp.ro (x)", ""]


@pytest.mark.parametrize("to", ELSEWHERE)
def test_the_console_provider_refuses_an_address_delivered_elsewhere(capsys, to):
    with pytest.raises(ValueError):
        mail.ConsoleProvider().send(to, SUBJECT, TEXT)
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("to", ELSEWHERE)
def test_smtp_refuses_an_address_delivered_elsewhere_before_connecting(smtp_env, servers, to):
    with pytest.raises(ValueError) as error:
        mail.SmtpProvider.from_env().send(to, SUBJECT, TEXT)
    assert servers == []                                    # no connection, so nothing reached the server
    assert "victim" not in str(error.value)


def test_a_refused_recipient_is_logged_without_the_address(caplog):
    assert mail.send_with_retry(mail.ConsoleProvider(), "x<victim@corp.ro>", SUBJECT, TEXT) is False
    assert "ValueError" in caplog.text and "x•••@corp.ro>" in caplog.text and "victim" not in caplog.text


def test_plain_addresses_still_go_out(smtp_env, servers):
    for to in (TO, "ana+glow@sub.example.ro", "ștefan@exemplu.ro"):
        mail.SmtpProvider.from_env().send(to, SUBJECT, TEXT)
    assert [s.sent[0]["To"] for s in servers] == [TO, "ana+glow@sub.example.ro", "ștefan@exemplu.ro"]
