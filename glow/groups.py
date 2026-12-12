"""Crews (BE-10, US-08): friends from the festival in one group, joined with an invite code, at most 8 members (A7).

The rules and the database work; the routes are glow/groups_api.py. Errors are ApiErrors with the contract's codes
(docs/planning/user-stories-plan.md, BE-10), so BE-11's crew clips can use member_group() for their 404.

- An invite code is 8 characters from ABCDEFGHJKMNPQRSTUVWXYZ23456789, so there is no 0/O or 1/I/L to mix up. The app
  shows it as K7Q2-9MZD; a fan may type it in any case, with or without the dash and spaces.
- Joining checks the member count inside BEGIN IMMEDIATE (db.transaction()). When two fans take the last place at the
  same moment, one waits for the other, so only one gets in.
- Leaving: an owner who leaves passes the crew to the longest-standing member; the last member leaving deletes it.
- Members see each other's display names only. A member without one is "Fan #<last 4 of the id>", never an email.
"""
from __future__ import annotations

import logging
import secrets
import sqlite3
import unicodedata

from glow import auth, db, festivals
from glow.errors import ApiError

MEMBER_LIMIT = 8                                  # A7
MAX_NAME_CHARS = 40
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0, O, 1, I, L
CODE_LENGTH = 8
NEW_ROW_TRIES = 5     # a new id or invite code that is already taken is drawn again, at most this many times
ZWJ = "‍"        # the zero-width joiner makes one emoji of several (👨‍👩‍👧): the only invisible character kept

logger = logging.getLogger("uvicorn.error").getChild("glow.groups")


# --- ids, invite codes and names (no database) ------------------------------------------------------------------------

def new_group_id() -> str:
    """A short random crew id such as "g_4k9x2m"."""
    return "g_" + "".join(secrets.choice(auth.USER_ID_CHARS) for _ in range(6))


def new_invite_code() -> str:
    """8 random characters of CODE_ALPHABET, as stored: "K7Q29MZD"."""
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def normalize_code(raw: object) -> str | None:
    """A typed code as stored ("k7q2-9mzd", " K7Q2 9MZD " -> "K7Q29MZD"), or None if it cannot be an invite code."""
    if not isinstance(raw, str):
        return None
    code = "".join(raw.split()).replace("-", "").upper()
    if len(code) != CODE_LENGTH or not set(code) <= set(CODE_ALPHABET):
        return None
    return code


def show_code(code: str) -> str:
    """"K7Q29MZD" -> "K7Q2-9MZD", as the app shows it."""
    return f"{code[:4]}-{code[4:]}"


def _bad_name() -> ApiError:
    return ApiError(400, "bad_name", f"the crew's name needs 1 to {MAX_NAME_CHARS} characters")


def _kept(c: str) -> bool:
    """Control, format and surrogate characters are dropped from a name (a right-to-left override would make it read
    backwards), except the zero-width joiner inside emoji."""
    return c == ZWJ or unicodedata.category(c) not in ("Cc", "Cf", "Cs")


def clean_name(raw: object) -> str:
    """The crew's name as stored, or 400 bad_name.

    Unicode NFC, every run of whitespace becomes one space, invisible characters are dropped (_kept), then it is
    trimmed. It must keep 1 to 40 characters, counted as code points: 👍 counts 1, 👨‍👩‍👧 counts 5. Emoji are welcome;
    a name of joiners and accents alone is refused."""
    if not isinstance(raw, str):
        raise _bad_name()
    text = unicodedata.normalize("NFC", raw)
    name = " ".join("".join(c if c.isspace() or _kept(c) else "" for c in text).split())
    visible = any(unicodedata.category(c) not in ("Cf", "Mn", "Me", "Zs") for c in name)
    if not visible or len(name) > MAX_NAME_CHARS:
        raise _bad_name()
    return name


def check_festival(raw: object) -> str:
    """The festival's id, or 400 unknown_festival (the festivals of glow/festivals.py)."""
    return festivals.get(raw if isinstance(raw, str) else "").id


def display_name(user_id: str, name: str | None) -> str:
    """What other members see: the fan's display name, or "Fan #3k2a" (the id's last 4 characters). Never an email."""
    return name or f"Fan #{user_id[-4:]}"


# --- reading crews --------------------------------------------------------------------------------------------------

def _members(group_id: str) -> list[dict]:
    """The crew's members, longest-standing first (joined_at, then the row inserted first)."""
    return db.connect().execute(
        "SELECT m.user_id, u.display_name, m.joined_at FROM group_members m JOIN users u ON u.id = m.user_id"
        " WHERE m.group_id = ? ORDER BY m.joined_at, m.rowid", (group_id,)).fetchall()


def _member_count(group_id: str) -> int:
    return db.connect().execute(
        "SELECT COUNT(*) AS n FROM group_members WHERE group_id = ?", (group_id,)).fetchone()["n"]


def _is_member(group_id: str, user_id: str) -> bool:
    return db.connect().execute(
        "SELECT 1 FROM group_members WHERE group_id = ? AND user_id = ?", (group_id, user_id)).fetchone() is not None


def public_group(row: dict) -> dict:
    """The API's Group, from a `groups` row."""
    members = [{"user_id": m["user_id"], "display_name": display_name(m["user_id"], m["display_name"]),
                "is_owner": m["user_id"] == row["owner_id"], "joined_at": m["joined_at"]}
               for m in _members(row["id"])]
    return {"id": row["id"], "name": row["name"], "festival": row["festival"], "owner_id": row["owner_id"],
            "invite_code": show_code(row["invite_code"]), "invite_url": f"/#/join/{row['invite_code']}",
            "members": members, "member_limit": MEMBER_LIMIT, "created_at": row["created_at"]}


def member_group(group_id: str, user_id: str) -> dict:
    """The `groups` row of a crew `user_id` is in. Otherwise 404 not_found, the same answer as for a crew that does not
    exist, so nobody learns which crews exist."""
    row = db.connect().execute(
        "SELECT g.* FROM groups g JOIN group_members m ON m.group_id = g.id WHERE g.id = ? AND m.user_id = ?",
        (group_id, user_id)).fetchone()
    if row is None:
        raise ApiError(404, "not_found", f"you are not in a crew '{group_id}'")
    return row


def get(group_id: str, user_id: str) -> dict:
    """GET /api/groups/{id}: the crew, if `user_id` is in it (404 not_found otherwise)."""
    return public_group(member_group(group_id, user_id))


def mine(user_id: str) -> list[dict]:
    """GET /api/groups: the crews `user_id` is in, the one joined last first."""
    rows = db.connect().execute(
        "SELECT g.* FROM groups g JOIN group_members m ON m.group_id = g.id WHERE m.user_id = ?"
        " ORDER BY m.joined_at DESC, m.rowid DESC", (user_id,)).fetchall()
    return [public_group(row) for row in rows]


def _group_with_code(code: str | None) -> dict:
    """The `groups` row of a normalised invite code, or 404 bad_invite."""
    row = db.connect().execute("SELECT * FROM groups WHERE invite_code = ?", (code,)).fetchone() if code else None
    if row is None:
        raise ApiError(404, "bad_invite", "this invite code is not valid")
    return row


def preview(raw_code: object, user_id: str) -> dict:
    """GET /api/groups/invite/{code}: what the invite shows before joining. 404 bad_invite."""
    row = _group_with_code(normalize_code(raw_code))
    return {"name": row["name"], "festival": row["festival"], "member_count": _member_count(row["id"]),
            "is_member": _is_member(row["id"], user_id)}


# --- changing crews -------------------------------------------------------------------------------------------------

def create(user_id: str, name: object, festival: object) -> dict:
    """POST /api/groups: a new crew, with `user_id` as its owner and first member. Returns its Group.
    400 bad_name, then 400 unknown_festival."""
    name, festival = clean_name(name), check_festival(festival)
    now = auth.iso(auth.utc_now())
    for _ in range(NEW_ROW_TRIES):
        row = {"id": new_group_id(), "name": name, "festival": festival, "owner_id": user_id,
               "invite_code": new_invite_code(), "created_at": now}
        try:
            with db.transaction() as conn:
                conn.execute("INSERT INTO groups (id, name, festival, owner_id, invite_code, created_at)"
                             " VALUES (:id, :name, :festival, :owner_id, :invite_code, :created_at)", row)
                conn.execute("INSERT INTO group_members (group_id, user_id, joined_at) VALUES (?, ?, ?)",
                             (row["id"], user_id, now))
        except sqlite3.IntegrityError as error:
            if "groups.id" not in str(error) and "groups.invite_code" not in str(error):
                raise
            continue
        logger.info("crew %s created by %s (%s)", row["id"], user_id, festival)
        return public_group(row)
    raise RuntimeError(f"no free crew id and invite code after {NEW_ROW_TRIES} tries")


def join(raw_code: object, user_id: str) -> dict:
    """POST /api/groups/join: `user_id` joins the crew of this invite code. Returns its Group.

    404 bad_invite; 409 already_member (with the crew's group_id, so the app opens it); 409 group_full. The checks and
    the new row are one BEGIN IMMEDIATE transaction: a second join of the same moment waits until the first is saved,
    then counts again. A code that cannot be one is refused before taking the lock."""
    code = normalize_code(raw_code)
    with db.transaction() as conn:
        row = _group_with_code(code)
        if _is_member(row["id"], user_id):
            raise ApiError(409, "already_member", "you are already in this crew", group_id=row["id"])
        if _member_count(row["id"]) >= MEMBER_LIMIT:
            raise ApiError(409, "group_full", f"the crew is full ({MEMBER_LIMIT}/{MEMBER_LIMIT})")
        conn.execute("INSERT INTO group_members (group_id, user_id, joined_at) VALUES (?, ?, ?)",
                     (row["id"], user_id, auth.iso(auth.utc_now())))
        group = public_group(row)
    logger.info("crew %s joined by %s (%d/%d)", row["id"], user_id, len(group["members"]), MEMBER_LIMIT)
    return group


def remove_clips(group_id: str, user_id: str | None = None) -> None:
    """Hook for BE-11: remove from the crew the clips `user_id` dropped in it, or every clip of the crew when user_id is
    None (the crew is about to be deleted). leave() calls it inside its transaction.

    Crews have no clips until BE-11 adds them (008_group_clips.sql): it deletes their rows here, and their files once
    the transaction is saved."""
    from glow import group_clips   # imported here: group_clips imports this module

    group_clips.remove_from_crew(group_id, user_id)


def leave(group_id: str, user_id: str) -> None:
    """DELETE /api/groups/{id}/members/me: `user_id` leaves the crew, and the clips they dropped in it leave with them.
    404 not_found if they are not in it.

    If they owned it, the longest-standing member becomes the owner. If they were the last member, the crew is
    deleted, with its clips."""
    with db.transaction() as conn:
        group = member_group(group_id, user_id)
        conn.execute("DELETE FROM group_members WHERE group_id = ? AND user_id = ?", (group_id, user_id))
        longest_standing = conn.execute(
            "SELECT user_id FROM group_members WHERE group_id = ? ORDER BY joined_at, rowid LIMIT 1",
            (group_id,)).fetchone()
        if longest_standing is None:
            remove_clips(group_id)
            conn.execute("DELETE FROM groups WHERE id = ?", (group_id,))
            outcome = "; no members left, crew deleted"
        else:
            remove_clips(group_id, user_id)
            outcome = ""
            if group["owner_id"] == user_id:
                conn.execute("UPDATE groups SET owner_id = ? WHERE id = ?", (longest_standing["user_id"], group_id))
                outcome = f"; owner now {longest_standing['user_id']}"
    logger.info("crew %s left by %s%s", group_id, user_id, outcome)
