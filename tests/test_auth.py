"""Account rules of glow/auth.py (BE-02): emails, passwords, scrypt hashes, session tokens and cookie, the public user
and the login rate limit. Pure unit tests: no database, no HTTP."""
import base64
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone

import pytest

from glow import auth

GOOD_PASSWORD = "Costinesti-2026 drop"


@pytest.fixture(autouse=True)
def default_limits(monkeypatch):
    """The limits of the code, whatever the environment running the tests says."""
    monkeypatch.delenv("GLOW_LOGIN_MAX_PER_IP", raising=False)
    monkeypatch.delenv("GLOW_SIGNUP_MAX_TAKEN_PER_IP", raising=False)


# --- email ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("raw, expected", [
    ("ana@gmail.com", "ana@gmail.com"),
    ("  Ana.Pop@Gmail.COM \n", "ana.pop@gmail.com"),
    ("ANA+glow@sub.example.ro", "ana+glow@sub.example.ro"),
    ("Ștefan@exemplu.ro", "ștefan@exemplu.ro"),
    ("a" * 242 + "@example.com", "a" * 242 + "@example.com"),     # 254 characters: the longest allowed
])
def test_email_is_trimmed_and_lower_case(raw, expected):
    assert auth.normalize_email(raw) == expected


@pytest.mark.parametrize("raw", [
    "", "   ", "ana", "ana@", "@gmail.com", "ana@gmail", "ana@@gmail.com", "ana@b@gmail.com",
    "ana pop@gmail.com", "ana@gmail .com", "ana\t@gmail.com", "ana@gmail.com\x00x", "ana@.ro", "ana@gmail.",
    "ana@gmail..com", "a" * 243 + "@example.com", None, 42, ["ana@gmail.com"],
])
def test_every_invalid_email_shape_is_refused(raw):
    with pytest.raises(auth.AuthInputError) as err:
        auth.normalize_email(raw)
    assert err.value.code == "invalid_email"
    assert isinstance(err.value, ValueError)


@pytest.mark.parametrize("raw", [
    "ana.popescu+glow@gmail.com", "ștefan@exemplu.ro", "o'brien@exemplu.ie", "ana_maria-pop@sub.exemplu.ro",
    "a!#$%&'*+/=?^_`{|}~-b@x-y.ro", "1234@2026.ro",
])
def test_normal_addresses_are_accepted(raw):
    assert auth.normalize_email(raw) == raw


@pytest.mark.parametrize("raw", [
    "x<victim@corp.ro>", "0<victim@corp.ro>", "Ana <ana@corp.ro>",      # a mailer delivers these to victim@ / ana@
    '"victim"@corp.ro', 'a"b@corp.ro', "a,b@corp.ro", "a;b@corp.ro", "a:b@corp.ro", "a(b)@corp.ro",
    "a\\b@corp.ro", "a[b]@corp.ro", "victim@[10.0.0.1]",
    ".ana@corp.ro", "ana.@corp.ro", "an..a@corp.ro",                       # leading, trailing, double dot
    "ana@-corp.ro", "ana@corp-.ro", "ana@cor_p.ro", "ana@exemplu-ș.ro",      # the domain is plain ASCII, no _
    "ana@corp.ro>", "\u0301ana@corp.ro",                 # an accent with no letter to sit on (NFKC cannot join it)
])
def test_addresses_a_mailer_reads_differently_are_refused(raw):
    with pytest.raises(auth.AuthInputError) as err:
        auth.normalize_email(raw)
    assert err.value.code == "invalid_email"


def test_email_is_unicode_normalised():
    """NFKC before lower-casing: "ș" typed as one character or as s + a comma below is one address, one account."""
    composed = "ștefan@exemplu.ro"
    decomposed = composed.replace("ș", "s\u0326")
    assert decomposed != composed and auth.normalize_email(decomposed) == composed
    assert auth.normalize_email("ＡＮＡ@gmail.com") == "ana@gmail.com"          # full-width letters


def test_auth_input_error_carries_code_and_reason():
    err = auth.AuthInputError("weak_password", reason="too_short")
    assert (err.code, err.reason) == ("weak_password", "too_short")
    assert auth.AuthInputError("invalid_email").reason is None


# --- password rules ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("password, problem", [
    ("", "too_short"),
    ("glow-Zq", "too_short"),               # 7
    ("glow-Zq7", None),                     # 8
    ("glow-Zq7" * 16, None),                # 128
    ("glow-Zq7" * 16 + "x", "too_long"),    # 129
    (" ab12c  ", None),                     # 8 with spaces: never trimmed, so not too short
    (GOOD_PASSWORD, None),
])
def test_password_length(password, problem):
    assert auth.password_problem(password) == problem


@pytest.mark.parametrize("password", ["password", "PASSWORD", "PassWord", "12345678", "iloveyou", "Sunshine"])
def test_common_password_is_refused_in_any_case(password):
    assert auth.password_problem(password) == "too_common"


def test_common_password_list_is_loaded_once_and_clean():
    words = auth.common_passwords()
    assert words is auth.common_passwords()                         # cached
    assert 300 <= len(words) <= 1000
    assert all(8 <= len(w) <= 128 and w == w.lower() and not w.startswith("#") for w in words)
    raw = [line for line in auth.COMMON_PASSWORDS.read_text().splitlines() if not line.startswith("#")]
    assert len(raw) == len(set(raw)) == len(words)                  # no duplicates, no blank lines


# --- hashing -------------------------------------------------------------------------------------------------------

def test_hash_round_trip():
    stored = auth.hash_password(GOOD_PASSWORD)
    assert auth.verify_password(GOOD_PASSWORD, stored)


def test_hash_names_its_parameters_and_hides_the_password():
    stored = auth.hash_password(GOOD_PASSWORD)
    scheme, n, r, p, salt, digest = stored.split("$")
    assert (scheme, n, r, p) == ("scrypt", "16384", "8", "1")
    assert len(base64.b64decode(salt)) == 16 and len(base64.b64decode(digest)) == 32
    assert GOOD_PASSWORD not in stored and "Costinesti" not in stored


def test_same_password_gives_different_hashes():
    assert auth.hash_password(GOOD_PASSWORD) != auth.hash_password(GOOD_PASSWORD)


@pytest.mark.parametrize("attempt", ["Costinesti-2026 drox", "costinesti-2026 drop", GOOD_PASSWORD + " ", ""])
def test_wrong_password_fails(attempt):
    assert not auth.verify_password(attempt, auth.hash_password(GOOD_PASSWORD))


def _flip_last_char(b64: str) -> str:
    """Change the encoded bytes while keeping valid base64."""
    body = b64.rstrip("=")
    return body[:-2] + ("A" if body[-2] != "A" else "B") + body[-1] + b64[len(body):]


def test_tampered_hash_fails():
    scheme, n, r, p, salt, digest = auth.hash_password(GOOD_PASSWORD).split("$")
    assert not auth.verify_password(GOOD_PASSWORD, "$".join([scheme, n, r, p, salt, _flip_last_char(digest)]))
    assert not auth.verify_password(GOOD_PASSWORD, "$".join([scheme, n, r, p, _flip_last_char(salt), digest]))
    assert not auth.verify_password(GOOD_PASSWORD, "$".join([scheme, "8192", r, p, salt, digest]))


def test_hash_with_older_parameters_still_verifies():
    """The stored string names its parameters, so hashes made with other ones keep working after a change."""
    salt = b"0123456789abcdef"
    digest = hashlib.scrypt(GOOD_PASSWORD.encode(), salt=salt, n=2**12, r=8, p=1, dklen=32)
    stored = f"scrypt$4096$8$1${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"
    assert auth.verify_password(GOOD_PASSWORD, stored)


@pytest.fixture
def scrypt_calls(monkeypatch):
    """Records the parameters of every hashlib.scrypt call made by glow.auth."""
    calls = []
    real = hashlib.scrypt

    def counting(password, **kwargs):
        calls.append({k: kwargs[k] for k in ("n", "r", "p", "dklen")})
        return real(password, **kwargs)

    monkeypatch.setattr(auth.hashlib, "scrypt", counting)
    return calls


def test_unknown_email_runs_scrypt_like_a_wrong_password(scrypt_calls):
    """Same work, so similar timing: nobody can tell from the answer time which emails have accounts."""
    stored = auth.hash_password(GOOD_PASSWORD)
    scrypt_calls.clear()
    assert not auth.verify_password("wrong password", stored)
    assert not auth.verify_password(GOOD_PASSWORD, None)
    assert len(scrypt_calls) == 2
    assert scrypt_calls[0] == scrypt_calls[1] == {"n": 2**14, "r": 8, "p": 1, "dklen": 32}


@pytest.mark.parametrize("stored", [
    "", "not a hash", "bcrypt$16384$8$1$AAAA$AAAA", "scrypt$16384$8$1$AAAA", "scrypt$abc$8$1$AAAA$AAAA",
    "scrypt$16384$8$1$!!!!$AAAA", "scrypt$1000$8$1$AAAAAAAAAAAAAAAAAAAAAA==$" + "A" * 44,       # n not a power of 2
    "scrypt$1048576$8$1$AAAAAAAAAAAAAAAAAAAAAA==$" + "A" * 44,                                 # 1 GiB: refused
])
def test_unreadable_hash_fails_without_crashing_and_still_hashes(stored, scrypt_calls):
    assert not auth.verify_password(GOOD_PASSWORD, stored)
    assert scrypt_calls == [{"n": 2**14, "r": 8, "p": 1, "dklen": 32}]


def test_password_is_unicode_normalised_before_hashing():
    """NFKC: the same password typed on two keyboards gives the same hash check (NIST 800-63B)."""
    composed, decomposed = "Costinești 2026", "Costineşti 2026".replace("ş", "s\u0326")   # ș vs s + comma below
    assert composed != decomposed and auth.normalize_password(decomposed) == composed
    assert auth.verify_password(decomposed, auth.hash_password(composed))
    assert auth.verify_password("drop la ﬁnal 2026", auth.hash_password("drop la final 2026"))    # ligature ﬁ
    assert not auth.verify_password("drop la final 2026 ", auth.hash_password("drop la final 2026"))  # never trimmed


def test_password_rules_apply_after_normalising():
    assert auth.password_problem("ＰＡＳＳＷＯＲＤ") == "too_common"      # full-width letters are "PASSWORD"
    assert auth.password_problem("ﬁﬁﬁﬁ") is None                      # 4 ligatures are 8 letters: length counts after


def test_lone_surrogate_does_not_crash():
    """JSON allows "\\ud800"; UTF-8 does not. A login with it must answer, not crash."""
    stored = auth.hash_password("\ud800 glow-Zq7")
    assert auth.verify_password("\ud800 glow-Zq7", stored)
    assert not auth.verify_password("\ud800", None)


# --- sessions ------------------------------------------------------------------------------------------------------

def test_session_token_hash_is_sha256_of_the_token():
    token, token_hash = auth.new_session_token()
    assert token_hash == hashlib.sha256(token.encode()).hexdigest() == auth.hash_token(token)
    assert re.fullmatch(r"[0-9a-f]{64}", token_hash)
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", token)                  # 32 random bytes, URL-safe
    assert token not in token_hash


def test_session_tokens_are_unique():
    tokens = [auth.new_session_token()[0] for _ in range(200)]
    assert len(set(tokens)) == 200


def test_session_lasts_30_days():
    now = datetime(2026, 12, 12, 20, 0, tzinfo=timezone.utc)
    assert auth.SESSION_MAX_AGE_S == 2592000
    assert auth.session_expires_at(now) == datetime(2027, 1, 11, 20, 0, tzinfo=timezone.utc)


def test_cookie_flags_without_https(monkeypatch):
    monkeypatch.delenv("GLOW_HTTPS", raising=False)
    assert auth.session_cookie("tok") == {"key": "glow_session", "value": "tok", "max_age": 2592000, "path": "/",
                                          "secure": False, "httponly": True, "samesite": "lax"}
    monkeypatch.setenv("GLOW_HTTPS", "true")                          # only "1" turns it on
    assert auth.session_cookie("tok")["secure"] is False


def test_cookie_flags_with_https(monkeypatch):
    monkeypatch.setenv("GLOW_HTTPS", "1")
    assert auth.session_cookie("tok")["secure"] is True


def test_cleared_cookie_has_the_same_name_path_and_flags(monkeypatch):
    for https in ("0", "1"):
        monkeypatch.setenv("GLOW_HTTPS", https)
        cookie, cleared = auth.session_cookie("tok"), auth.cleared_session_cookie()
        assert cleared == {k: v for k, v in cookie.items() if k not in ("value", "max_age")}


@pytest.mark.parametrize("https, secure", [("0", False), ("1", True)])
def test_cookie_arguments_fit_starlette(monkeypatch, https, secure):
    """The dict is passed as is to Response.set_cookie in the API; check the header it makes (no server needed)."""
    responses = pytest.importorskip("starlette.responses")
    monkeypatch.setenv("GLOW_HTTPS", https)
    response = responses.Response()
    response.set_cookie(**auth.session_cookie("tok123"))
    header = response.headers["set-cookie"]
    for part in ("glow_session=tok123", "HttpOnly", "Max-Age=2592000", "Path=/", "SameSite=lax"):
        assert part in header
    assert ("Secure" in header) is secure
    response = responses.Response()
    response.delete_cookie(**auth.cleared_session_cookie())
    cleared = response.headers["set-cookie"]
    for part in ('glow_session=""', "Max-Age=0", "HttpOnly", "Path=/", "SameSite=lax"):
        assert part in cleared
    assert ("Secure" in cleared) is secure


def test_times_are_utc_text_to_the_second():
    bucharest = timezone(timedelta(hours=2))
    moment = datetime(2026, 12, 12, 22, 0, 5, 999, tzinfo=bucharest)
    assert auth.iso(moment) == "2026-12-12T20:00:05Z"
    assert auth.parse_iso("2026-12-12T20:00:05Z") == datetime(2026, 12, 12, 20, 0, 5, tzinfo=timezone.utc)
    now = auth.utc_now()
    assert now.tzinfo is not None and now.microsecond == 0 and auth.parse_iso(auth.iso(now)) == now


# --- users ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("email, masked", [
    ("ana@gmail.com", "a•••@gmail.com"),
    ("Ana.Popescu@Gmail.com", "a•••@gmail.com"),
    ("x@y.ro", "x•••@y.ro"),
    ("not an email", "•••"),
    ("@gmail.com", "•••@gmail.com"),
])
def test_mask_email(email, masked):
    assert auth.mask_email(email) == masked


def test_public_user_has_no_email_and_no_hash():
    stored = auth.hash_password(GOOD_PASSWORD)
    row = {"id": "u_8f3k2a", "email": "ana.popescu@gmail.com", "password_hash": stored, "role": "fan",
           "display_name": "Ana", "created_at": "2026-12-12T20:00:00Z", "password_changed_at": None}
    user = auth.public_user(row)
    assert user == {"id": "u_8f3k2a", "role": "fan", "display_name": "Ana", "email_masked": "a•••@gmail.com"}
    text = json.dumps(user, ensure_ascii=False)
    assert "ana.popescu" not in text and stored not in text and "scrypt" not in text


def test_public_user_without_display_name():
    row = {"id": "u_000001", "email": "staff@glow.ro", "password_hash": "x", "role": "staff", "display_name": None}
    assert auth.public_user(row)["display_name"] is None


@pytest.mark.parametrize("raw, name", [
    ("Ana", "Ana"),
    ("  Ana   Maria \n Pop\t", "Ana Maria Pop"),
    ("Ana\x00\x1b[31m", "Ana[31m"),
    ("Ana\u202eortsa\u202c", "Anaortsa"),        # right-to-left override (format character, Cf): would read "Anaastro"
    ("A\u200bna\u2066x\u2069", "Anax"),          # zero-width space, bidi isolates
    ("Ștefan 🎉", "Ștefan 🎉"),
    ("x" * 41, "x" * 40),
    ("A" * 39 + " B", "A" * 39),          # cut at 40, then trimmed again
    ("   ", None), ("", None), ("\x00\x07", None), (None, None), (42, None), ("\ud800", None),
])
def test_display_name_is_cleaned(raw, name):
    assert auth.clean_display_name(raw) == name


def test_new_user_id_format():
    ids = [auth.new_user_id() for _ in range(200)]
    assert all(re.fullmatch(r"u_[a-z0-9]{6}", i) for i in ids)
    assert len(set(ids)) > 190


# --- login rate limit ----------------------------------------------------------------------------------------------

NOW = 1_000_000.0


def ago(*seconds) -> list[float]:
    """Failure times, given as seconds before NOW."""
    return [NOW - s for s in seconds]


def test_four_email_failures_are_allowed():
    assert auth.lockout_seconds(ago(100, 90, 80, 70), [], NOW) == 0


def test_fifth_email_failure_locks_until_the_oldest_leaves_the_window():
    # the oldest failure is 100 s old: it leaves the 15-minute window in 800 s
    assert auth.lockout_seconds(ago(100, 90, 80, 70, 60), [], NOW) == 800
    # order does not matter
    assert auth.lockout_seconds(ago(60, 100, 70, 90, 80), [], NOW) == 800


def test_lock_ends_exactly_when_the_window_frees_a_place():
    failures = ago(100, 90, 80, 70, 60)
    assert auth.lockout_seconds(failures, [], NOW + 799) == 1
    assert auth.lockout_seconds(failures, [], NOW + 800) == 0


def test_more_than_five_failures_wait_for_enough_of_them_to_leave():
    # 7 in the window: 3 must leave so that only 4 remain; the third oldest (80 s old) leaves in 820 s
    assert auth.lockout_seconds(ago(100, 90, 80, 70, 60, 50, 40), [], NOW) == 820


def test_wait_is_rounded_up_and_at_least_one_second():
    assert auth.lockout_seconds(ago(899.75, 10, 10, 10, 10), [], NOW) == 1
    assert auth.lockout_seconds(ago(100.5, 10, 10, 10, 10), [], NOW) == 800


def test_failures_older_than_15_minutes_are_ignored():
    assert auth.lockout_seconds(ago(900, 1000, 2000, 5000, 9000), [], NOW) == 0
    assert auth.lockout_seconds(ago(901, 950, 1000, 10, 20, 30, 40), [], NOW) == 0     # only 4 recent


def test_ip_limit_is_20():
    assert auth.lockout_seconds([], ago(*range(100, 119)), NOW) == 0                    # 19
    assert auth.lockout_seconds([], ago(*range(100, 120)), NOW) == 900 - 119            # 20: the oldest is 119 s old


@pytest.mark.parametrize("value, limit", [("50", 50), ("1", 1), ("abc", 20), ("0", 20), ("-3", 20), ("", 20)])
def test_ip_limit_comes_from_the_environment(monkeypatch, value, limit):
    monkeypatch.setenv("GLOW_LOGIN_MAX_PER_IP", value)
    assert auth.login_max_per_ip() == limit
    assert auth.lockout_seconds([], ago(*range(100, 100 + limit - 1)), NOW) == 0
    assert auth.lockout_seconds([], ago(*range(100, 100 + limit)), NOW) > 0


def test_ip_limit_default_is_20():
    assert auth.login_max_per_ip() == 20


def test_signup_limit_counts_email_taken_answers(monkeypatch):
    assert auth.signup_lockout_seconds(ago(*range(100, 109)), NOW) == 0          # 9
    assert auth.signup_lockout_seconds(ago(*range(100, 110)), NOW) == 900 - 109  # 10: the oldest leaves in 791 s
    assert auth.signup_lockout_seconds(ago(*range(1000, 1010)), NOW) == 0        # all older than 15 minutes
    monkeypatch.setenv("GLOW_SIGNUP_MAX_TAKEN_PER_IP", "3")
    assert auth.signup_lockout_seconds(ago(10, 20, 30), NOW) == 870


def test_the_larger_wait_wins():
    email = ago(100, 90, 80, 70, 60)             # waits 800 s
    ip = ago(*range(50, 70))                     # waits 900 - 69 = 831 s
    assert auth.lockout_seconds(email, ip, NOW) == 831
    assert auth.lockout_seconds(ago(10, 10, 10, 10, 10), ip, NOW) == 890


def test_rate_limit_accepts_datetimes():
    now = datetime(2026, 12, 12, 21, 0, tzinfo=timezone.utc)
    failures = [now - timedelta(seconds=s) for s in (100, 90, 80, 70, 60)]
    assert auth.lockout_seconds(failures, [], now) == 800
    assert auth.lockout_seconds(failures[:4], [], now) == 0
    assert auth.lockout_seconds([now - timedelta(minutes=16)] * 5, [], now) == 0
