"""GLOW's accounts in the database (the `users` table), and the command the team uses to manage them.

    python -m glow.users add-staff --email ana@example.com [--name "Ana"] [--random-password]   (then a share-out)
    python -m glow.users list
    python -m glow.users set-password --email ana@example.com [--random-password]   (also ends a login lockout)
    python -m glow.users deactivate --email ana@example.com   (no more clips; their open ones are shared out, BE-15)
    python -m glow.users activate --email ana@example.com     (clips again; the waiting ones are assigned at once)

Staff accounts cannot be made by signing up: the team makes them here. The password is asked for twice (getpass, never
shown); with --random-password, or when no one is typing (stdin is not a terminal), GLOW makes one and prints it once,
to hand over. The password rules of sign-up apply here too. Emails are shown masked only ("a•••@gmail.com").

Test accounts (BE-31): the smoke test (scripts/smoke_test.sh) signs up smoke+<time>@smoke.glow.test after every deploy.
`.test` is reserved for tests (RFC 2606), so no real fan has such an address; earlier smoke runs used
smoke+<time>@example.com, also reserved. A test account's clips never go to staff (assign.consent), never unlock perks
(perks.evaluate), never become ECHO data (clips.finish, echo.backfill) and never count in the staff comparison
(origin_insights_api). In SQL: real_account("c.user_id").
"""
from __future__ import annotations

import argparse
import getpass
import secrets
import sqlite3
import sys

from glow import auth, db, terms

ID_TRIES = 5   # a new user id that is already taken (1 in 2 billion) is drawn again, at most this many times
TEST_DOMAIN = "smoke.glow.test"                  # the smoke test's accounts: smoke+<time>@smoke.glow.test
LEGACY_TEST = ("smoke+", "@example.com")         # the smoke test's accounts before BE-31: smoke+<time>@example.com


class EmailTaken(Exception):
    """There is already an account with this email."""


def create_user(email: str, password: str, *, role: str = "fan", display_name: object = None,
                terms_version: str | None = None) -> dict:
    """Check, hash and save a new account; returns its row without the password hash. `terms_version`, the terms the
    fan accepted at sign-up (BE-20), is saved in the same transaction as the account.

    Raises AuthInputError ("invalid_email", or "weak_password" with the reason) or EmailTaken. Two sign-ups with the
    same email at the same moment are told apart by the UNIQUE constraint of users.email, not by a check before."""
    email = auth.normalize_email(email)
    problem = auth.password_problem(password)
    if problem:
        raise auth.AuthInputError("weak_password", problem)
    now = auth.iso(auth.utc_now())
    row = {"email": email, "role": role, "display_name": auth.clean_display_name(display_name),
           "created_at": now, "password_changed_at": now}
    password_hash = auth.hash_password(password)   # before touching the database: it takes a few tens of ms
    for _ in range(ID_TRIES):
        row["id"] = auth.new_user_id()
        try:
            with db.transaction() as conn:
                conn.execute(
                    "INSERT INTO users (id, email, password_hash, role, display_name, created_at, password_changed_at)"
                    " VALUES (:id, :email, :password_hash, :role, :display_name, :created_at, :password_changed_at)",
                    {**row, "password_hash": password_hash})
                if terms_version is not None:
                    terms.accept(row["id"], terms_version)
            return row
        except sqlite3.IntegrityError as error:
            if "users.email" in str(error):
                raise EmailTaken(auth.mask_email(email)) from None
            if "users.id" not in str(error):
                raise
    raise RuntimeError(f"no free user id after {ID_TRIES} tries")


def is_test_email(email: str) -> bool:
    """True for the smoke test's addresses (module docstring); the same answer as real_account() in SQL."""
    email = str(email).strip().lower()
    return email.endswith("@" + TEST_DOMAIN) or (email.startswith(LEGACY_TEST[0]) and email.endswith(LEGACY_TEST[1]))


def real_account(user_column: str) -> str:
    """SQL that is true when the user in this column (e.g. "c.user_id") is not a test account. Emails are stored
    lower-case (auth.normalize_email), and neither pattern has a LIKE wildcard (_ or %) in its fixed part."""
    prefix, suffix = LEGACY_TEST
    return (f"NOT EXISTS (SELECT 1 FROM users test_user WHERE test_user.id = {user_column}"
            f" AND (test_user.email LIKE '%@{TEST_DOMAIN}' OR test_user.email LIKE '{prefix}%{suffix}'))")


def is_test_account(user_id: str) -> bool:
    """True when this user id is a test account (see is_test_email)."""
    return db.connect().execute(f"SELECT NOT {real_account('?')} AS test", (user_id,)).fetchone()["test"] == 1


def find_user(email: str) -> dict | None:
    """The account with this (normalised) email, password hash included, or None."""
    return db.connect().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()


def list_users() -> list[dict]:
    """Every account, oldest first, without password hashes; `active` says whether a staff member gets clips."""
    return db.connect().execute(
        "SELECT id, email, role, active, display_name, created_at FROM users ORDER BY created_at, id").fetchall()


def set_password(email: str, password: str) -> int:
    """Give an account a new password, sign it out everywhere and end its login lockout (the fan can sign in with the
    new password at once). Returns how many sessions ended.

    Raises AuthInputError ("invalid_email", "weak_password") or LookupError when there is no such account."""
    email = auth.normalize_email(email)
    problem = auth.password_problem(password)
    if problem:
        raise auth.AuthInputError("weak_password", problem)
    password_hash = auth.hash_password(password)
    with db.transaction() as conn:
        user = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if user is None:
            raise LookupError(auth.mask_email(email))
        conn.execute("UPDATE users SET password_hash = ?, password_changed_at = ? WHERE id = ?",
                     (password_hash, auth.iso(auth.utc_now()), user["id"]))
        conn.execute("DELETE FROM login_attempts WHERE email = ?", (email,))
        return conn.execute("DELETE FROM sessions WHERE user_id = ?", (user["id"],)).rowcount


# --- command line --------------------------------------------------------------------------------------------------

def _new_password(random: bool) -> tuple[str, bool]:
    """(password, made by GLOW?): typed twice by the person at the terminal, or random when asked or no one types."""
    if random or not sys.stdin.isatty():
        return secrets.token_urlsafe(12), True
    password = getpass.getpass("New password: ")
    if getpass.getpass("Same password again: ") != password:
        sys.exit("the two passwords are different: nothing changed")
    return password, False


def _show_password_once(password: str) -> None:
    print(f"password (shown only now, hand it over): {password}")


def _add_staff(args) -> None:
    password, generated = _new_password(args.random_password)
    try:
        user = create_user(args.email, password, role="staff", display_name=args.name)
    except auth.AuthInputError as error:
        sys.exit(f"not created: {error.reason or error.code}")
    except EmailTaken as error:
        sys.exit(f"not created: there is already an account with {error}")
    print(f"staff account {user['id']} created for {auth.mask_email(user['email'])}")
    if generated:
        _show_password_once(password)
    from glow import assign   # here, not at the top: only the staff commands need it
    made, waiting = assign.assign_waiting()   # BE-15: a new staff member gets the clips that wait for someone
    _print_share_out(assign.shares_of(made), waiting)


def _list(args) -> None:
    rows = list_users()
    print(f"{'id':<10} {'role':<6} {'active':<6} {'email':<32} {'display name':<20} created")
    for row in rows:
        active = ("yes" if row["active"] else "no") if row["role"] == "staff" else "-"
        print(f"{row['id']:<10} {row['role']:<6} {active:<6} {auth.mask_email(row['email']):<32} "
              f"{row['display_name'] or '-':<20} {row['created_at']}")
    print(f"{len(rows)} account(s)")


def _set_password(args) -> None:
    password, generated = _new_password(args.random_password)
    try:
        ended = set_password(args.email, password)
    except auth.AuthInputError as error:
        sys.exit(f"not changed: {error.reason or error.code}")
    except LookupError as error:
        sys.exit(f"not changed: there is no account with {error}")
    print(f"password changed for {auth.mask_email(args.email)}; {ended} session(s) signed out")
    if generated:
        _show_password_once(password)


def _set_active(args) -> None:
    """Activate or deactivate a staff account (BE-15), then say where the clips went. Only ids and masked emails."""
    from glow import assign   # here, not at the top: assign is only needed by these two commands

    try:
        user = find_user(auth.normalize_email(args.email))
    except auth.AuthInputError:
        sys.exit("not changed: this is not an email address")
    who = auth.mask_email(args.email)
    if user is None:
        sys.exit(f"not changed: there is no account with {who}")
    if user["role"] != "staff":
        sys.exit(f"not changed: {who} is not a staff account")
    result = (assign.activate if args.active else assign.deactivate)(user["id"])
    print(f"staff account {user['id']} ({who}) {'activated' if args.active else 'deactivated'}")
    if not args.active:
        print(f"{result['released']} open clip(s) released to be shared out again")
    _print_share_out(result["assigned"], result["waiting"])


def _print_share_out(assigned: dict[str, int], waiting: int) -> None:
    shares = ", ".join(f"{staff_id} +{n}" for staff_id, n in sorted(assigned.items())) or "none"
    print(f"clips assigned: {shares}; {waiting} waiting for an active staff member")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m glow.users", description="Manage GLOW accounts.")
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("add-staff", help="create a staff account")
    add.add_argument("--email", required=True)
    add.add_argument("--name", help="display name")
    add.add_argument("--random-password", action="store_true", help="make a password and print it once")
    add.set_defaults(run=_add_staff)
    commands.add_parser("list", help="every account, emails masked").set_defaults(run=_list)
    change = commands.add_parser("set-password",
                                 help="new password; signs the account out everywhere and ends a login lockout")
    change.add_argument("--email", required=True)
    change.add_argument("--random-password", action="store_true", help="make a password and print it once")
    change.set_defaults(run=_set_password)
    for name, active, text in (("deactivate", False, "a staff member gets no more clips; their open ones go to others"),
                               ("activate", True, "a staff member gets clips again; waiting clips are assigned")):
        command = commands.add_parser(name, help=text)
        command.add_argument("--email", required=True)
        command.set_defaults(run=_set_active, active=active)
    args = parser.parse_args(argv)
    db.migrate()   # the tables exist even if the API never ran
    args.run(args)


if __name__ == "__main__":
    main()
