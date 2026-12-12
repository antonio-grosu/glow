"""Password reset rules of glow/password_reset.py (BE-21, US-18): the token and its hash, the 30-minute expiry, at most
3 links per email per hour, the link and the Romanian email. Pure unit tests: no database, no HTTP."""
import base64
import hashlib
import re
from datetime import datetime, timedelta, timezone

import pytest

from glow import auth, password_reset as reset

NOW = datetime(2026, 12, 12, 21, 30, tzinfo=timezone.utc)
TOKEN = "Zm9vYmFyLXRva2VuLWZvci10ZXN0cy0xMjM0NTY3ODk"


@pytest.fixture(autouse=True)
def no_public_url(monkeypatch):
    monkeypatch.delenv("GLOW_PUBLIC_URL", raising=False)


def ago(minutes: float) -> datetime:
    return NOW - timedelta(minutes=minutes)


# --- token ---------------------------------------------------------------------------------------------------------

def test_a_reset_token_is_32_random_bytes_url_safe():
    token, _ = reset.new_reset_token()
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", token)                 # 32 bytes in URL-safe base64, no padding
    assert len(base64.urlsafe_b64decode(token + "=")) == 32


def test_only_the_tokens_hash_is_stored():
    token, token_hash = reset.new_reset_token()
    assert token_hash == auth.hash_token(token) == hashlib.sha256(token.encode()).hexdigest()
    assert re.fullmatch(r"[0-9a-f]{64}", token_hash) and token not in token_hash


def test_every_token_is_different():
    tokens = [reset.new_reset_token()[0] for _ in range(1000)]
    assert len(set(tokens)) == 1000


# --- expiry --------------------------------------------------------------------------------------------------------

def test_a_link_works_for_30_minutes():
    assert reset.RESET_TTL_S == 1800
    assert reset.reset_expires_at(NOW) - NOW == timedelta(minutes=30)
    assert reset.reset_expires_at(NOW).tzinfo == timezone.utc


# --- at most 3 links per email per hour ----------------------------------------------------------------------------

@pytest.mark.parametrize("minutes_ago, allowed", [
    ([], True),
    ([5, 40], True),                    # 2 links in the last hour: a third may go
    ([1, 20, 59], False),               # 3 within the hour: nothing more is sent
    ([0, 1, 2, 3], False),
    ([10, 30, 61], True),               # the third is older than an hour: it no longer counts
    ([60, 90, 300], True),              # sent exactly an hour ago or earlier
    ([59.99, 30, 10], False),
])
def test_at_most_3_links_per_email_per_hour(minutes_ago, allowed):
    assert reset.may_send_link([ago(m) for m in minutes_ago], NOW) is allowed


def test_the_limit_frees_up_as_links_age():
    sent = [ago(50), ago(30), ago(10)]
    assert reset.may_send_link(sent, NOW) is False
    assert reset.may_send_link(sent, NOW + timedelta(minutes=10)) is True     # the first one is now an hour old


# --- the link ------------------------------------------------------------------------------------------------------

def test_the_link_points_at_the_development_web_app_by_default():
    assert reset.reset_link(TOKEN) == f"http://127.0.0.1:5173/#/reset/{TOKEN}"


@pytest.mark.parametrize("public_url", ["https://glow.example.ro", "https://glow.example.ro/", " https://glow.example.ro// "])
def test_the_link_uses_glow_public_url_without_a_double_slash(monkeypatch, public_url):
    monkeypatch.setenv("GLOW_PUBLIC_URL", public_url)
    assert reset.reset_link(TOKEN) == f"https://glow.example.ro/#/reset/{TOKEN}"


def test_an_empty_glow_public_url_falls_back_to_the_default(monkeypatch):
    monkeypatch.setenv("GLOW_PUBLIC_URL", "")
    assert reset.reset_link(TOKEN).startswith("http://127.0.0.1:5173/#/reset/")


# --- the email -----------------------------------------------------------------------------------------------------

LINK = f"https://glow.example.ro/#/reset/{TOKEN}"


def test_the_email_holds_the_link_on_its_own_line():
    _, text = reset.reset_email(LINK)
    assert LINK in text.splitlines()                 # alone on its line, so mail apps make it clickable


def test_the_email_says_once_30_minutes_and_ignore_if_it_was_not_you():
    subject, text = reset.reset_email(LINK)
    assert "GLOW" in subject
    assert "30 de minute" in text and "o singură dată" in text
    assert "Dacă nu ai fost tu, ignoră" in text and "rămâne aceeași" in text


def test_the_email_uses_comma_below_s_and_t_only():
    subject, text = reset.reset_email(LINK)
    words = subject + text
    assert not set("şţŞŢ") & set(words)              # cedilla forms are wrong in Romanian
    assert {"ș", "ț"} <= set(words)


def test_the_email_holds_no_email_address_and_stays_short():
    subject, text = reset.reset_email(LINK)
    assert "@" not in subject + text
    assert len(text) < 500


# --- what an HTTPS server needs ------------------------------------------------------------------------------------

@pytest.fixture
def server_env(monkeypatch):
    for name in ("GLOW_HTTPS", "GLOW_SMTP_HOST"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_development_needs_nothing(server_env):
    assert reset.setup_problem() is None                    # console provider, the development link


def test_an_https_server_needs_smtp(server_env):
    server_env.setenv("GLOW_HTTPS", "1")
    server_env.setenv("GLOW_PUBLIC_URL", "https://glow.example.ro")
    assert reset.setup_problem() == "password reset needs GLOW_SMTP_HOST on an HTTPS server"


@pytest.mark.parametrize("public_url", [None, "", "http://glow.example.ro", "glow.example.ro"])
def test_an_https_server_needs_its_https_public_url(server_env, public_url):
    server_env.setenv("GLOW_HTTPS", "1")
    server_env.setenv("GLOW_SMTP_HOST", "smtp.example.com")
    if public_url is not None:
        server_env.setenv("GLOW_PUBLIC_URL", public_url)
    assert "GLOW_PUBLIC_URL" in reset.setup_problem()


def test_an_https_server_with_both_is_ready(server_env):
    server_env.setenv("GLOW_HTTPS", "1")
    server_env.setenv("GLOW_SMTP_HOST", "smtp.example.com")
    server_env.setenv("GLOW_PUBLIC_URL", " https://glow.example.ro/ ")
    assert reset.setup_problem() is None
