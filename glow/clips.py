"""Clips (BE-04): every upload is a row of the `clips` table, owned by the fan who uploaded it.

A clip is `queued` at upload, `processing` while the agents run, then `finished` or `failed`. Its live events are
stored with it, so GET /api/runs/{id}/events replays them from the database, also after a restart. When the server
starts, the clips it left queued or processing are queued again (requeue_unfinished); a failed clip can be queued again
by its owner (requeue_failed). Both start over from the same upload, keeping only the event step of their events.

Another user's clip is not found: get_owned() answers None, and the API 404. Like everything on glow/db.py, these
functions are called from worker threads, never from async code.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from glow import auth, db, users
from glow.agents import echo
from glow.errors import ApiError

MAX_IN_PROGRESS = 3
JSON_COLUMNS = ("context", "problems", "failed_checks", "events", "sync", "edit_features")
SYNC_FIELDS = ("status", "artist", "song", "section")

APPEND_EVENT = "events = json_insert(events, '$[#]', json(:event))"
QUEUED_AGAIN = """
    status = 'queued', ok = NULL, error = NULL, problems = NULL, failed_checks = NULL, duration_s = NULL, sync = NULL,
    hook_caption = NULL, started_at = NULL, finished_at = NULL,
    events = (SELECT json_group_array(json(value)) FROM json_each(events) WHERE json_extract(value, '$.step') = 'event')
"""


def _now() -> str:
    return auth.iso(auth.utc_now())


def _decoded(row: dict | None) -> dict | None:
    """A clips row with its JSON columns parsed and `ok` as a bool (or None)."""
    if row is None:
        return None
    parsed = {column: json.loads(row[column]) for column in JSON_COLUMNS if row[column] is not None}
    return {**row, **parsed, "ok": None if row["ok"] is None else bool(row["ok"])}


def _check_room(conn, user_id: str) -> None:
    in_progress = conn.execute("SELECT count(*) AS n FROM clips WHERE user_id = ? AND kind = 'solo'"  # BE-13: solo only
                               " AND status IN ('queued', 'processing')", (user_id,)).fetchone()["n"]
    if in_progress >= MAX_IN_PROGRESS:
        raise ApiError(429, "too_many_in_progress",
                       f"you already have {MAX_IN_PROGRESS} clips being edited: wait until one is ready")


def check_room(user_id: str) -> None:
    """429 too_many_in_progress when the user already has 3 clips queued or processing."""
    _check_room(db.connect(), user_id)


def create(clip_id: str, user_id: str, original_name: str, run_dir: Path, context: dict, event_step: dict) -> None:
    """Save a new queued clip whose first event is the event step. The limit is checked again under the write lock, so
    parallel uploads of one fan cannot get past 3 together."""
    event = context["event"]
    with db.transaction() as conn:
        _check_room(conn, user_id)
        conn.execute(
            "INSERT INTO clips (id, user_id, original_name, run_dir, festival, event_id, recorded_at,"
            " recorded_at_source, context, events, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, json_array(json(?)), ?)",
            (clip_id, user_id, original_name, str(run_dir), context["festival"], event["id"] if event else None,
             context["recorded_at"], context["recorded_at_source"], json.dumps(context, ensure_ascii=False),
             json.dumps(event_step, ensure_ascii=False), _now()))


def get(clip_id: str) -> dict | None:
    return _decoded(db.connect().execute("SELECT * FROM clips WHERE id = ?", (clip_id,)).fetchone())


def get_owned(clip_id: str, user_id: str) -> dict | None:
    """The clip if it belongs to this user, else None (also when it does not exist)."""
    return _decoded(db.connect().execute("SELECT * FROM clips WHERE id = ? AND user_id = ?",
                                         (clip_id, user_id)).fetchone())


def page(user_id: str, limit: int, before: str | None = None) -> tuple[list[dict], str | None]:
    """The user's clips, newest first, `limit` of them, after the clip whose id is `before`; and the next page's cursor
    (the last clip's id), or None on the last page. A cursor that is not one of the user's clips gives an empty page."""
    rows = db.connect().execute(
        "SELECT * FROM clips WHERE user_id = :user AND kind = 'solo'"     # BE-13: crew edits are on the crew page (A8)
        " AND (:before IS NULL OR (created_at, id) <"
        " (SELECT created_at, id FROM clips WHERE id = :before AND user_id = :user))"
        " ORDER BY created_at DESC, id DESC LIMIT :limit",
        {"user": user_id, "before": before, "limit": limit + 1}).fetchall()
    found = [_decoded(row) for row in rows[:limit]]
    return found, found[-1]["id"] if len(rows) > limit else None


def events(clip_id: str) -> list[dict]:
    """The clip's events so far, in order."""
    return json.loads(db.connect().execute("SELECT events FROM clips WHERE id = ?", (clip_id,)).fetchone()["events"])


def start(clip_id: str) -> dict:
    """Mark the clip as processing and return it."""
    return _decoded(db.connect().execute(
        "UPDATE clips SET status = 'processing', started_at = ? WHERE id = ? RETURNING *", (_now(), clip_id)).fetchone())


def append_event(clip_id: str, event: dict) -> None:
    db.connect().execute(f"UPDATE clips SET {APPEND_EVENT} WHERE id = :id",
                         {"event": json.dumps(event, ensure_ascii=False), "id": clip_id})


def set_event(clip_id: str, event_id: str | None, context: dict, event_step: dict) -> None:
    """After the upload, SYNC chose among several candidate events (glow/festivals.py, place_by_sync): store the event
    (event_id and context, as create() does) and add its event step, in one statement. The step is not added when the
    last event step already says the same: a clip queued again keeps its event steps and chooses again, and the web app
    shows the last event step, so A, then B, then A again adds A's step again."""
    db.connect().execute(
        "UPDATE clips SET event_id = :event_id, context = :context, events = CASE WHEN (SELECT json_extract(value,"
        " '$.line') FROM json_each(events) WHERE json_extract(value, '$.step') = 'event' ORDER BY key DESC LIMIT 1)"
        " IS :line THEN events ELSE json_insert(events, '$[#]', json(:event)) END WHERE id = :id",
        {"event_id": event_id, "context": json.dumps(context, ensure_ascii=False), "line": event_step["line"],
         "event": json.dumps(event_step, ensure_ascii=False), "id": clip_id})


def _read_json(path: Path) -> dict | None:
    return json.loads(path.read_text()) if path.exists() else None


def _results(run_dir: Path, ok: bool) -> dict:
    """What the list of clips shows of an edit: its length, what SYNC found and HOOK's caption; and, for an ok edit,
    its features for ECHO's staff panel (BE-14, echo.features_from_run). The features never fail the finish: if they
    cannot be computed, the error is logged and edit_features stays NULL."""
    edl = _read_json(run_dir / "edit.edl.json")
    sync = _read_json(run_dir / "sync.json")
    hook = _read_json(run_dir / "hook.json")
    caption = (hook or {}).get("caption") or {}
    features = None
    if ok:
        try:
            features = echo.features_from_run(run_dir)
        except Exception:
            logging.getLogger("uvicorn.error").getChild("glow.clips").exception(
                "edit features of %s not computed: stored as NULL", run_dir)
    return {"duration_s": edl["metrics"]["duration_s"] if edl else None,
            "sync": json.dumps({field: sync.get(field) for field in SYNC_FIELDS}, ensure_ascii=False) if sync else None,
            "hook_caption": caption.get("text"),
            "edit_features": json.dumps(features, ensure_ascii=False) if features else None}


def finish(clip_id: str, run_dir: Path, report: dict, features: bool = True) -> None:
    """Save the orchestrator's report and the edit's results, and add the `finished` event, in one statement.
    features=False (a CHOIR run, BE-24: the festival's clip, not a fan's edit) stores no ECHO edit features."""
    failed_checks = [check["name"] for check in report.get("checks", []) if not check["ok"]]
    event = {"state": "finished", "ok": report["ok"], "problems": report["problems"], "failed_checks": failed_checks,
             "seconds": report["seconds"]}
    db.connect().execute(
        "UPDATE clips SET status = 'finished', ok = :ok, problems = :problems, failed_checks = :failed_checks,"
        " duration_s = :duration_s, sync = :sync, hook_caption = :hook_caption,"
        f" edit_features = CASE WHEN {users.real_account('clips.user_id')} THEN :edit_features END,"   # BE-31
        f" finished_at = :now, {APPEND_EVENT}"
        " WHERE id = :id",
        {"ok": int(report["ok"]), "problems": json.dumps(report["problems"], ensure_ascii=False),
         "failed_checks": json.dumps(failed_checks), **_results(run_dir, report["ok"] and features), "now": _now(),
         "event": json.dumps(event, ensure_ascii=False), "id": clip_id})


def fail(clip_id: str, error: str) -> None:
    """Mark the clip as failed with this error, and add the `failed` event, in one statement."""
    db.connect().execute(
        f"UPDATE clips SET status = 'failed', error = :error, finished_at = :now, {APPEND_EVENT} WHERE id = :id",
        {"error": error, "now": _now(), "event": json.dumps({"state": "failed", "error": error}, ensure_ascii=False),
         "id": clip_id})


def requeue_failed(clip_id: str) -> bool:
    """Queue a failed clip again; False when it is not failed."""
    return db.connect().execute(f"UPDATE clips SET {QUEUED_AGAIN} WHERE id = ? AND status = 'failed'",
                                (clip_id,)).rowcount == 1


def requeue_unfinished() -> list[str]:
    """At startup: queue again every clip the last server left queued or processing; their ids, oldest first."""
    with db.transaction() as conn:
        ids = [row["id"] for row in conn.execute(
            "SELECT id FROM clips WHERE status IN ('queued', 'processing') ORDER BY created_at, rowid")]
        conn.execute(f"UPDATE clips SET {QUEUED_AGAIN} WHERE status IN ('queued', 'processing')")
    return ids


# --- staff (BE-15) -------------------------------------------------------------------------------------------------

def get_readable(clip_id: str, user: dict) -> dict | None:
    """The clip if this user may read it: its owner, or the staff member it is assigned to (glow/assign.py) while its
    fan still lets the festival use it, or any staff member for a CHOIR run (BE-24); else None (also when it does not
    exist), so the API answers 404 for all."""
    from glow import assign   # here, not at the top: the import block is BE-14's

    return _decoded(db.connect().execute(
        "SELECT * FROM clips WHERE id = :id AND (user_id = :user OR (kind = 'choir' AND :role = 'staff')"  # BE-24
        " OR (assigned_to = :user AND :role = 'staff'"
        f" AND {assign.consent('clips.user_id')}))",
        {"id": clip_id, "user": user["id"], "role": user["role"], **assign.consent_params()}).fetchone())


def assigned_page(staff_id: str, limit: int, before: str | None = None, *, review_status: str | None = None,
                  festival: str | None = None) -> tuple[list[dict], str | None]:
    """The clips assigned to this staff member whose fans consent, newest first (created_at, like page()), optionally
    only one review status and one festival; and the next page's cursor, or None. The cursor only has to be one of
    their clips, so a clip reviewed between two pages of `new` clips still marks where the next page starts."""
    from glow import assign   # here, not at the top: the import block is BE-14's

    rows = db.connect().execute(
        "SELECT * FROM clips WHERE assigned_to = :staff"
        " AND (:status IS NULL OR review_status = :status) AND (:festival IS NULL OR festival = :festival)"
        f" AND {assign.consent('clips.user_id')} AND (:before IS NULL OR (created_at, id) <"
        " (SELECT created_at, id FROM clips WHERE id = :before AND assigned_to = :staff))"
        " ORDER BY created_at DESC, id DESC LIMIT :limit",
        {"staff": staff_id, "status": review_status, "festival": festival, "before": before, "limit": limit + 1,
         **assign.consent_params()}).fetchall()
    found = [_decoded(row) for row in rows[:limit]]
    return found, found[-1]["id"] if len(rows) > limit else None
