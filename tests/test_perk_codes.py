"""Perk code rules of glow/perk_codes.py (BE-19, phase 1): the typed code, its status, the staff answer, the redeem
decision and the limit of 30 checks a minute. Pure unit tests: no database, no HTTP route."""
import asyncio
import dataclasses
import json
from datetime import datetime, timedelta, timezone

import pytest

from glow import perk_codes
from glow.errors import ApiError, handle_api_error
from glow.perk_codes import PerkCode

CHARGE = PerkCode(code="K7Q29MZD", perk_id="bp-charge", title="Încărcare gratuită a telefonului",
                  festival="beachplease")
USED_AT = "2026-12-12T21:04:00Z"


def answer(error: ApiError) -> tuple[int, dict, dict]:
    """(status, body, headers) the API sends for this error, through glow/errors.py's own handler."""
    response = asyncio.run(handle_api_error(None, error))
    return response.status_code, json.loads(response.body), dict(response.headers)


# --- the typed code ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("typed", [
    "K7Q29MZD",
    "k7q29mzd",                 # case is ignored
    "k7Q2-9mZd",
    "k7q2-9mzd",                # the way a fan's screen may show it
    "K7Q2 9MZD",
    "  k7q2 - 9mzd \n",
    "K7-Q2-9M-ZD",
    "K7Q2–9MZD",           # en dash, as a phone keyboard may type it
    "K7Q2—9MZD",           # em dash
    "K7Q2 9MZD",           # no-break space, as pasted from a web page
])
def test_typed_code_is_normalised(typed):
    assert perk_codes.normalize_code(typed) == "K7Q29MZD"


@pytest.mark.parametrize("typed", [
    "", "   ", "-", "----",
    "K7Q29MZ", "K7Q2-9MZ",                          # 7 characters
    "K7Q29MZDA", "K7Q2-9MZD-A",                     # 9 characters
    "K7Q29MZ0", "K7Q29MZO", "k7q29mzo",             # look-alikes: zero and the letter O are in no code
    "K7Q21MZD", "K7Q2IMZD", "k7q2imzd",             # one and the letter I
    "K7Q2LMZD", "k7q2lmzd",                         # L (lower-case l looks like 1)
    "K7Q2_9MZD", "K7Q2.9MZD", "K7Q2/9MZD", "K7Q29MZ!", "K7Q29MZ%",
    "K7Q29MZß",            # ß: upper-cases to "SS"
    "K7Q29MZſ",            # long s: upper-cases to "S"
    "Ｋ7Q29MZD",            # full-width K
    "K7Q29MZD\x00",
    "K" + " " * 40 + "7Q29MZD",                     # longer than anyone types: refused before it is looked at
    None, 42, b"K7Q29MZD", ["K7Q29MZD"],
])
def test_what_cannot_be_a_code_is_invalid_code(typed):
    with pytest.raises(ApiError) as caught:
        perk_codes.normalize_code(typed)
    assert (caught.value.status, caught.value.code) == (404, "invalid_code")


def test_the_code_alphabet_has_no_look_alikes():
    assert len(perk_codes.CODE_ALPHABET) == len(perk_codes.CODE_CHARS) == 31
    assert not set("0O1IL") & perk_codes.CODE_CHARS
    assert set("K7Q29MZD") <= perk_codes.CODE_CHARS                  # BE-09's example code
    assert set(perk_codes.CODE_ALPHABET) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")


def test_every_code_character_is_accepted_in_either_case():
    for c in perk_codes.CODE_ALPHABET:
        assert perk_codes.normalize_code(c * 8) == c * 8
        assert perk_codes.normalize_code(c.lower() * 8) == c * 8


def test_unknown_code_gets_the_same_answer_as_an_impossible_one():
    with pytest.raises(ApiError) as caught:
        perk_codes.normalize_code("K7Q29MZ0")
    assert answer(caught.value)[:2] == answer(perk_codes.invalid_code())[:2]
    assert answer(perk_codes.invalid_code())[:2] == (404, {"detail": "no perk has this code", "code": "invalid_code"})


# --- status --------------------------------------------------------------------------------------------------------

def test_status_of_an_unused_code_is_valid():
    assert perk_codes.code_status(CHARGE) == "valid"


def test_status_of_a_redeemed_code_is_used():
    assert perk_codes.code_status(dataclasses.replace(CHARGE, used_at=USED_AT, used_by_name="Ana")) == "used"


def test_status_of_a_demo_code_is_demo():
    assert perk_codes.code_status(dataclasses.replace(CHARGE, demo=True)) == "demo"
    assert perk_codes.code_status(dataclasses.replace(CHARGE, demo=1)) == "demo"     # SQLite gives 0 / 1


def test_a_used_code_stays_used_even_if_marked_demo_later():
    """What happened at the gate is a fact: the answer says when and by whom, whatever the flag says now."""
    perk = dataclasses.replace(CHARGE, demo=True, used_at=USED_AT, used_by_name="Ana")
    assert perk_codes.code_status(perk) == "used"


# --- the answer ----------------------------------------------------------------------------------------------------

def test_body_of_a_valid_code():
    assert perk_codes.check_body(CHARGE) == {
        "code": "K7Q29MZD",
        "perk": {"perk_id": "bp-charge", "title": "Încărcare gratuită a telefonului", "festival": "beachplease"},
        "status": "valid",
        "used_at": None,
        "used_by": None,
    }


def test_body_of_a_used_code_says_when_and_by_whom():
    body = perk_codes.check_body(dataclasses.replace(CHARGE, used_at=USED_AT, used_by_name="Ana"))
    assert body["status"] == "used"
    assert body["used_at"] == USED_AT
    assert body["used_by"] == {"display_name": "Ana"}


def test_body_of_a_code_used_by_staff_without_a_display_name():
    body = perk_codes.check_body(dataclasses.replace(CHARGE, used_at=USED_AT))
    assert body["used_by"] == {"display_name": None}


def test_body_of_a_demo_code():
    body = perk_codes.check_body(dataclasses.replace(CHARGE, demo=True))
    assert (body["status"], body["used_at"], body["used_by"]) == ("demo", None, None)


def test_body_has_no_email_address():
    """Staff are named by display name only: a PerkCode cannot even hold an email address."""
    assert not any("email" in field.name for field in dataclasses.fields(PerkCode))
    with pytest.raises(TypeError):
        PerkCode(code="K7Q29MZD", perk_id="bp-charge", title="t", festival="beachplease", used_by_email="ana@gmail.com")
    body = perk_codes.check_body(dataclasses.replace(CHARGE, used_at=USED_AT, used_by_name="Ana"))
    assert set(body) == {"code", "perk", "status", "used_at", "used_by"}
    assert set(body["used_by"]) == {"display_name"}
    assert "@" not in json.dumps(body) and "email" not in json.dumps(body)


# --- redeem --------------------------------------------------------------------------------------------------------

REDEEM_AT = datetime(2026, 12, 12, 21, 4, 0, tzinfo=timezone.utc)


def test_redeeming_a_valid_code_marks_it_used_with_the_time_and_name():
    used = perk_codes.redeem(CHARGE, at=REDEEM_AT, by_name="Ana")
    assert (used.used_at, used.used_by_name) == ("2026-12-12T21:04:00Z", "Ana")
    assert perk_codes.check_body(used) == {**perk_codes.check_body(CHARGE), "status": "used",
                                           "used_at": "2026-12-12T21:04:00Z", "used_by": {"display_name": "Ana"}}
    assert CHARGE.used_at is None                                    # the record it was given stays as it was


def test_redeem_time_is_answered_in_utc():
    bucharest = timezone(timedelta(hours=2))
    used = perk_codes.redeem(CHARGE, at=datetime(2026, 12, 12, 23, 4, 0, tzinfo=bucharest), by_name="Ana")
    assert used.used_at == "2026-12-12T21:04:00Z"


def test_redeeming_a_used_code_is_409_already_used_with_when_and_by_whom():
    used = perk_codes.redeem(CHARGE, at=REDEEM_AT, by_name="Ana")
    with pytest.raises(ApiError) as caught:
        perk_codes.redeem(used, at=REDEEM_AT + timedelta(seconds=5), by_name="Mihai")
    status, body, _ = answer(caught.value)
    assert status == 409
    assert body == {"detail": "this code was already used at 2026-12-12T21:04:00Z", "code": "already_used",
                    "used_at": "2026-12-12T21:04:00Z", "used_by": {"display_name": "Ana"}}


def test_redeeming_a_demo_code_is_409_demo_code():
    with pytest.raises(ApiError) as caught:
        perk_codes.redeem(dataclasses.replace(CHARGE, demo=True), at=REDEEM_AT, by_name="Ana")
    status, body, _ = answer(caught.value)
    assert (status, body["code"]) == (409, "demo_code")
    assert "DEMO" in body["detail"]


def test_a_used_demo_code_answers_already_used():
    perk = dataclasses.replace(CHARGE, demo=True, used_at=USED_AT, used_by_name="Ana")
    with pytest.raises(ApiError) as caught:
        perk_codes.redeem(perk, at=REDEEM_AT, by_name="Mihai")
    assert caught.value.code == "already_used"


# --- at most 30 checks a minute ------------------------------------------------------------------------------------

NOW = 10_000.0


def ago(*seconds) -> list:
    """Check times that many seconds before NOW."""
    return [NOW - s for s in seconds]


def test_29_checks_in_a_minute_leave_room_for_the_30th():
    assert perk_codes.check_wait_s(ago(*range(50, 21, -1)), NOW) == 0          # 29 checks, 50 to 22 s ago
    perk_codes.require_check_allowed(ago(*range(50, 21, -1)), NOW)            # does not raise


def test_30_checks_in_a_minute_stop_the_31st_until_the_oldest_leaves_the_minute():
    checks = ago(*range(50, 20, -1))                                          # 30 checks, 50 to 21 s ago
    assert len(checks) == 30
    assert perk_codes.check_wait_s(checks, NOW) == 10                         # the one 50 s ago leaves in 10 s
    with pytest.raises(ApiError) as caught:
        perk_codes.require_check_allowed(checks, NOW)
    status, body, headers = answer(caught.value)
    assert status == 429
    assert body == {"detail": "too many code checks: try again in 10 s", "code": "too_many_checks",
                    "retry_after_s": 10}
    assert headers["retry-after"] == "10"


def test_31_checks_in_a_minute_wait_for_the_second_oldest():
    checks = ago(55, *range(50, 20, -1))                                      # 31 checks
    assert perk_codes.check_wait_s(checks, NOW) == 10                         # not 5: 30 are still in the minute then


def test_after_the_minute_passes_checks_are_allowed_again():
    checks = ago(*range(50, 20, -1))
    assert perk_codes.check_wait_s(checks, NOW + 9) == 1
    assert perk_codes.check_wait_s(checks, NOW + 9.5) == 1                    # rounded up to a whole second
    assert perk_codes.check_wait_s(checks, NOW + 10) == 0                     # exactly 60 s ago no longer counts
    assert perk_codes.check_wait_s(checks, NOW + 120) == 0


def test_only_the_last_minute_counts():
    old = ago(*range(1000, 60, -10))                                          # 94 checks, all a minute or more ago
    assert perk_codes.check_wait_s(old + ago(*range(29)), NOW) == 0
    assert perk_codes.checks_in_window(old + ago(3, 1, 2), NOW) == ago(3, 2, 1)


def test_check_times_in_any_order():
    checks = ago(*range(50, 20, -1))
    assert perk_codes.check_wait_s(list(reversed(checks)), NOW) == 10


def test_check_times_as_datetimes():
    now = datetime(2026, 12, 12, 21, 4, 0, tzinfo=timezone.utc)
    checks = [now - timedelta(seconds=s) for s in range(50, 20, -1)]
    assert perk_codes.check_wait_s(checks, now) == 10
    assert perk_codes.check_wait_s(checks[1:], now) == 0
