"""Even assignment of GLOW clips to staff (BE-15, US-12): who reviews which finished edit, and their decision. No HTTP
here (glow/staff_api.py has the endpoints).

The rule (team decision Q10, CLAUDE.md §12):
- **Which clips:** a run that finished with `ok`, whose owner's newest accepted terms have the usage clause (the same
  answer as terms.has_usage_clause, computed in SQL by consent(); a draft counts, see there). Failed and not-ok edits
  are never assigned. A crew edit is one row of `clips` (kind 'crew'), so it counts as one clip.
- **Who:** the active staff member with the fewest `new` clips, never the clip's own owner; on a tie, the one served
  longest ago (never = longest; last_assigned_seq counts assignments, so even ones in the same millisecond are ordered),
  then the oldest account, then the id. Every assignment runs inside db.transaction() (BEGIN IMMEDIATE), so edits
  finishing together are assigned one after the other and the counts stay even.
- **Nobody active:** the clip waits (assigned_to NULL) until someone is activated.
- **activate():** the waiting clips are assigned, one by one, with the same rule.
- **deactivate():** the person's `new` clips wait again and are assigned one by one with the same rule; the clips they
  reviewed stay theirs.
- **Consent taken back** (the fan accepts a newer terms version without the clause): staff no longer see any of the
  fan's clips (queue, counts, files, review: consent() is part of every staff query), and every share-out first
  releases the fan's `new` clips. Reviewed ones stay recorded but hidden.
- **Missed clips** (finished before migration 010, or an error between clips.finish() and assign_finished()) are
  waiting clips too. Every share-out takes all waiting clips, oldest edit first: at API startup (glow/staff_api.py),
  when a staff account is added, activated or deactivated (python -m glow.users), and whenever a run finishes.
"""
from __future__ import annotations

import json
import logging

from glow import auth, db, terms, users

REVIEW_STATUSES = ("new", "approved", "rejected")
DECISIONS = ("approved", "rejected")
WAITING = ("c.status = 'finished' AND c.ok = 1 AND c.assigned_to IS NULL AND c.review_status = 'new'"
           " AND NOT (c.kind = 'crew' AND c.group_id IS NULL)"    # BE-13: a crew edit whose crew was deleted: nobody's
           " AND c.kind != 'choir'")                              # BE-24: a CHOIR run is the festival's own clip
NEXT_STAFF = """
    SELECT u.id FROM users u WHERE u.role = 'staff' AND u.active = 1 AND u.id != :owner
    ORDER BY (SELECT count(*) FROM clips c WHERE c.assigned_to = u.id AND c.review_status = 'new'),
             u.last_assigned_seq IS NOT NULL, u.last_assigned_seq, u.created_at, u.id
    LIMIT 1"""
# 1 if the owner's newest accepted version that GLOW still has has the usage clause, else 0 (terms.has_usage_clause)
CONSENT = """coalesce((SELECT a.version FROM terms_acceptances a WHERE a.user_id = {owner}
                       AND a.version IN (SELECT value FROM json_each(:known_terms)) ORDER BY a.version DESC LIMIT 1)
                      IN (SELECT value FROM json_each(:clause_terms)), 0)"""

# a child of uvicorn's logger, so these lines appear in the server's output
logger = logging.getLogger("uvicorn.error").getChild("glow.assign")


def consent(owner: str) -> str:
    """SQL that is 1 when the user in column `owner` (e.g. "c.user_id") lets the festival use their GLOW clips. Run it
    with consent_params(). A test account never does (BE-31, users.real_account): its clips never reach staff."""
    return f"({CONSENT.format(owner=owner)} AND {users.real_account(owner)})"


def consent_params() -> dict:
    """The terms versions GLOW has, and those with the usage clause, for consent()."""
    versions = terms.all_terms()
    return {"known_terms": json.dumps([t.version for t in versions]),
            "clause_terms": json.dumps([t.version for t in versions if t.usage_clause])}


def ready() -> bool:
    """True when migration 010's columns and the terms table are there (a test may start the API with other
    migrations)."""
    conn = db.connect()
    return conn.execute("SELECT 1 FROM pragma_table_info('clips') WHERE name = 'assigned_to'").fetchone() is not None \
        and conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'terms_acceptances'").fetchone() is not None


def _next_staff(conn, owner_id: str) -> str | None:
    """Who gets the next clip of this owner under the rule above, or None when no other staff member is active."""
    row = conn.execute(NEXT_STAFF, {"owner": owner_id}).fetchone()
    return row["id"] if row else None


def _give(conn, clip_id: str, staff_id: str) -> None:
    now = auth.iso(auth.utc_now())
    conn.execute("UPDATE clips SET assigned_to = ?, assigned_at = ? WHERE id = ?", (staff_id, now, clip_id))
    conn.execute("UPDATE users SET last_assigned_at = ?,"
                 " last_assigned_seq = (SELECT coalesce(max(last_assigned_seq), 0) + 1 FROM users) WHERE id = ?",
                 (now, staff_id))


def assign_finished(clip_id: str) -> str | None:
    """Called when a run finishes (glow/api.py process): a share-out, which assigns the waiting clips, this one
    included. So a clip missed earlier goes out at the next finished run at the latest. Returns who got this clip, or
    None (not eligible, already assigned, or nobody active: it waits).

    Never raises: the run is finished either way. An error (say the database stays locked) is logged with the clip,
    and the clip waits for the next share-out."""
    try:
        with db.transaction() as conn:
            made, waiting = _assign_waiting(conn)
    except Exception:
        logger.exception("clip %s finished but is not assigned yet: the next share-out takes it", clip_id)
        return None
    for assigned, staff_id in made:
        logger.info("clip %s assigned to %s", assigned, staff_id)
    if waiting:
        logger.info("%d clip(s) wait: no staff member is active", waiting)
    return dict(made).get(clip_id)


def _assign_waiting(conn) -> tuple[list[tuple[str, str]], int]:
    """Inside an open transaction: release the `new` clips of fans who took their consent back, then assign every
    waiting clip whose owner consents, oldest edit first, one by one. Returns the (clip, staff member) pairs made and
    how many of those clips still wait (no other staff member active)."""
    params = consent_params()
    released = conn.execute(
        "UPDATE clips SET assigned_to = NULL, assigned_at = NULL WHERE assigned_to IS NOT NULL"
        f" AND review_status = 'new' AND NOT {consent('clips.user_id')}", params).rowcount
    if released:
        logger.info("%d new clip(s) taken back from staff: their fans withdrew the usage clause or are test accounts",
                    released)
    made, waiting = [], 0
    for clip in conn.execute(f"SELECT c.id, c.user_id FROM clips c WHERE {WAITING} AND {consent('c.user_id')}"
                             " ORDER BY c.finished_at, c.created_at, c.id", params).fetchall():
        staff_id = _next_staff(conn, clip["user_id"])
        if staff_id is None:
            waiting += 1
            continue
        _give(conn, clip["id"], staff_id)
        made.append((clip["id"], staff_id))
    return made, waiting


def assign_waiting() -> tuple[list[tuple[str, str]], int]:
    """A share-out on its own (API startup, a new staff account); see _assign_waiting."""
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
    logger.info("%s %s: %d open clip(s) released, %d assigned %s, %d waiting", staff_id,
                "activated" if active else "deactivated", released, len(made), shares_of(made), waiting)
    return {"released": released, "assigned": shares_of(made), "waiting": waiting}


def shares_of(made: list[tuple[str, str]]) -> dict[str, int]:
    """{staff id: how many clips they got} of a share-out's pairs."""
    shares: dict[str, int] = {}
    for _, to in made:
        shares[to] = shares.get(to, 0) + 1
    return shares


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
    A decision can be changed; it never goes back to `new`. False when the clip is not assigned to them, or its fan no
    longer consents (then it can never be approved)."""
    if decision not in DECISIONS:
        raise ValueError(f"decision must be one of {DECISIONS}, not {decision!r}")
    return db.connect().execute(
        "UPDATE clips SET review_status = :decision, review_note = :note, reviewed_by = :staff, reviewed_at = :now"
        f" WHERE id = :id AND assigned_to = :staff AND {consent('clips.user_id')}",
        {"decision": decision, "note": note, "staff": staff_id, "now": auth.iso(auth.utc_now()), "id": clip_id,
         **consent_params()}).rowcount == 1


def open_count(staff_id: str) -> int:
    """How many clips this staff member still has to review (only those of fans who consent)."""
    return db.connect().execute(
        "SELECT count(*) AS n FROM clips c WHERE c.assigned_to = :staff AND c.review_status = 'new'"
        f" AND {consent('c.user_id')}", {"staff": staff_id, **consent_params()}).fetchone()["n"]


def workload() -> list[dict]:
    """Every staff member, oldest account first: open (still `new`) and reviewed clips, active or not. Clips of fans
    who took consent back are not counted."""
    rows = db.connect().execute(
        "SELECT u.id AS user_id, u.display_name, u.active,"
        " (SELECT count(*) FROM clips c WHERE c.assigned_to = u.id AND c.review_status = 'new'"
        f"  AND {consent('c.user_id')}) AS open,"
        f" (SELECT count(*) FROM clips c WHERE c.reviewed_by = u.id AND {consent('c.user_id')}) AS reviewed"
        " FROM users u WHERE u.role = 'staff' ORDER BY u.created_at, u.id", consent_params()).fetchall()
    return [{**row, "active": bool(row["active"])} for row in rows]


def display_names(user_ids: set[str]) -> dict[str, str | None]:
    """{user id: display name (or None)} of these accounts: how a review names who decided."""
    if not user_ids:
        return {}
    marks = ", ".join("?" * len(user_ids))
    return {row["id"]: row["display_name"] for row in db.connect().execute(
        f"SELECT id, display_name FROM users WHERE id IN ({marks})", tuple(user_ids))}
