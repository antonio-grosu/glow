"""Even assignment of GLOW clips to staff (BE-15, US-12): who reviews which finished edit, and their decision. No HTTP
here (glow/staff_api.py has the endpoints).

The rule (team decision Q10, CLAUDE.md §12):
- **Which clips:** a run that finished with `ok`, whose owner's newest accepted terms have the usage clause
  (terms.has_usage_clause; a draft counts, see there). Failed and not-ok edits are never assigned. A crew edit is one
  row of `clips` (kind 'crew'), so it counts as one clip.
- **Who:** the active staff member with the fewest `new` clips; on a tie, the one whose last clip came longest ago
  (never = longest), then the oldest account, then the id. Every assignment runs inside db.transaction() (BEGIN
  IMMEDIATE), so edits finishing together are assigned one after the other and the counts stay even.
- **Nobody active:** the clip waits (assigned_to NULL) until someone is activated.
- **activate():** the waiting clips are assigned, one by one, with the same rule.
- **deactivate():** the person's `new` clips wait again and are assigned one by one with the same rule; the clips they
  reviewed stay theirs.
- **Missed clips** (finished before migration 010, or a crash between clips.finish() and assign_finished()) are waiting
  clips too. Every share-out takes all waiting clips, oldest edit first: at API startup (glow/staff_api.py), on every
  activation and deactivation, and whenever a run finishes.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from glow import auth, db, terms

REVIEW_STATUSES = ("new", "approved", "rejected")
DECISIONS = ("approved", "rejected")
WAITING = "status = 'finished' AND ok = 1 AND assigned_to IS NULL AND review_status = 'new'"
OPEN_COUNT = "SELECT count(*) FROM clips c WHERE c.assigned_to = u.id AND c.review_status = 'new'"
NEXT_STAFF = f"""
    SELECT u.id FROM users u WHERE u.role = 'staff' AND u.active = 1
    ORDER BY ({OPEN_COUNT}), u.last_assigned_at IS NOT NULL, u.last_assigned_at, u.created_at, u.id
    LIMIT 1"""

# a child of uvicorn's logger, so these lines appear in the server's output
logger = logging.getLogger("uvicorn.error").getChild("glow.assign")


def _now_ms() -> str:
    """Now as last_assigned_at stores it: to the millisecond, so staff served in the same second are still ordered."""
    now = datetime.now(timezone.utc)
    return f"{now:%Y-%m-%dT%H:%M:%S}.{now.microsecond // 1000:03d}Z"


def ready() -> bool:
    """True when migration 010's columns are there (a test may start the API with other migrations)."""
    return db.connect().execute("SELECT 1 FROM pragma_table_info('clips') WHERE name = 'assigned_to'").fetchone() \
        is not None


def _next_staff(conn) -> str | None:
    """Who gets the next clip under the rule above, or None when no staff member is active."""
    row = conn.execute(NEXT_STAFF).fetchone()
    return row["id"] if row else None


def _give(conn, clip_id: str, staff_id: str) -> None:
    conn.execute("UPDATE clips SET assigned_to = ?, assigned_at = ? WHERE id = ?",
                 (staff_id, auth.iso(auth.utc_now()), clip_id))
    conn.execute("UPDATE users SET last_assigned_at = ? WHERE id = ?", (_now_ms(), staff_id))


def assign_finished(clip_id: str) -> str | None:
    """Called when a run finishes (glow/api.py process): assign the waiting clips, this one included, one by one. So a
    clip missed earlier (a crash, or a staff account added while nobody was active) goes out at the next finished run
    at the latest. Returns who got this clip, or None (not eligible, already assigned, or nobody active: it waits)."""
    with db.transaction() as conn:
        made, waiting = _assign_waiting(conn)
    for assigned, staff_id in made:
        logger.info("clip %s assigned to %s", assigned, staff_id)
    if waiting:
        logger.info("%d clip(s) wait: no staff member is active", waiting)
    return dict(made).get(clip_id)


def _assign_waiting(conn) -> tuple[list[tuple[str, str]], int]:
    """Inside an open transaction: assign every waiting clip whose owner accepted the usage clause, oldest edit first,
    one by one. Returns the (clip, staff member) pairs made and how many such clips still wait (nobody active)."""
    consent: dict[str, bool] = {}
    eligible = []
    for clip in conn.execute(f"SELECT id, user_id FROM clips WHERE {WAITING} ORDER BY finished_at, created_at, id"):
        if clip["user_id"] not in consent:
            consent[clip["user_id"]] = terms.has_usage_clause(clip["user_id"])
        if consent[clip["user_id"]]:
            eligible.append(clip["id"])
    made = []
    for clip_id in eligible:
        staff_id = _next_staff(conn)
        if staff_id is None:
            break
        _give(conn, clip_id, staff_id)
        made.append((clip_id, staff_id))
    return made, len(eligible) - len(made)


def assign_waiting() -> tuple[list[tuple[str, str]], int]:
    """Assign the clips that wait for someone (at API startup); see _assign_waiting."""
    with db.transaction() as conn:
        return _assign_waiting(conn)


def _set_active(staff_id: str, active: bool) -> dict:
    """Activate or deactivate a staff member, then share out the waiting clips. LookupError if no staff has this id."""
    with db.transaction() as conn:
        if conn.execute("UPDATE users SET active = ? WHERE id = ? AND role = 'staff'",
                        (int(active), staff_id)).rowcount == 0:
            raise LookupError(staff_id)
        released = 0
        if not active:
            released = conn.execute("UPDATE clips SET assigned_to = NULL, assigned_at = NULL"
                                    " WHERE assigned_to = ? AND review_status = 'new'", (staff_id,)).rowcount
        made, waiting = _assign_waiting(conn)
    shares: dict[str, int] = {}
    for _, to in made:
        shares[to] = shares.get(to, 0) + 1
    logger.info("%s %s: %d open clip(s) released, %d assigned %s, %d waiting", staff_id,
                "activated" if active else "deactivated", released, len(made), shares, waiting)
    return {"released": released, "assigned": shares, "waiting": waiting}


def activate(staff_id: str) -> dict:
    """The staff member gets clips again; the waiting ones are assigned at once (to them first: they have the fewest).
    Returns {"released": 0, "assigned": {staff_id: n}, "waiting": n}."""
    return _set_active(staff_id, True)


def deactivate(staff_id: str) -> dict:
    """The staff member gets no more clips; their `new` clips are shared out again, one by one, among the active ones
    (or wait if there are none). Returns {"released": n, "assigned": {staff_id: n}, "waiting": n}."""
    return _set_active(staff_id, False)


# --- the review ----------------------------------------------------------------------------------------------------

def review(clip_id: str, staff_id: str, decision: str, note: str | None) -> bool:
    """Save a staff member's decision ("approved" or "rejected") and note on a clip assigned to them, with who and when.
    A decision can be changed; it never goes back to `new`. False when the clip is not assigned to them."""
    if decision not in DECISIONS:
        raise ValueError(f"decision must be one of {DECISIONS}, not {decision!r}")
    return db.connect().execute(
        "UPDATE clips SET review_status = ?, review_note = ?, reviewed_by = ?, reviewed_at = ?"
        " WHERE id = ? AND assigned_to = ?",
        (decision, note, staff_id, auth.iso(auth.utc_now()), clip_id, staff_id)).rowcount == 1


def open_count(staff_id: str) -> int:
    """How many clips this staff member still has to review."""
    return db.connect().execute("SELECT count(*) AS n FROM clips WHERE assigned_to = ? AND review_status = 'new'",
                                (staff_id,)).fetchone()["n"]


def workload() -> list[dict]:
    """Every staff member, oldest account first: open (still `new`) and reviewed clips, active or not."""
    rows = db.connect().execute(
        f"SELECT u.id AS user_id, u.display_name, u.active, ({OPEN_COUNT}) AS open,"
        " (SELECT count(*) FROM clips c WHERE c.reviewed_by = u.id) AS reviewed"
        " FROM users u WHERE u.role = 'staff' ORDER BY u.created_at, u.id").fetchall()
    return [{**row, "active": bool(row["active"])} for row in rows]


def display_names(user_ids: set[str]) -> dict[str, str | None]:
    """{user id: display name (or None)} of these accounts: how a review names who decided."""
    if not user_ids:
        return {}
    marks = ", ".join("?" * len(user_ids))
    return {row["id"]: row["display_name"] for row in db.connect().execute(
        f"SELECT id, display_name FROM users WHERE id IN ({marks})", tuple(user_ids))}
