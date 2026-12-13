"""ECHO's edit settings (BE-27): the few numbers POW and HOOK read, with today's rules as version 0.

ECHO proposes a version from what performs (glow/agents/echo.py propose); a staff member applies it (glow/echo_api.py);
every edit started after that reads it once (glow/orchestrator.py) and records it in glow.json. ECHO never applies
anything by itself. The settings only move inside the rules: bounds are checked here, the validator (glow/edl.py)
still has the last word, and no setting can add a sound or a picture that did not happen (CLAUDE.md section 4).

| setting                  | version 0 (today)                     | bounds                      | read by |
| hook_order               | null: SENT's strongest moment first   | kinds of moment HOOK knows  | HOOK    |
| shot_beats               | 2: the scale shot at a drop, in beats | 2-4                         | POW     |
| target_duration_s        | null: the fan's moments decide        | 10-60 s                     | POW     |
| official_share_at_drop   | 0.40: only the fan's 60% limits it    | 0-0.40 (fan >= 60% always)  | POW     |

The agents never read the database: POW.plan / HOOK.plan take the settings as an argument (default: version 0).
active() is the only reader, used by the orchestrator once per run; without a database file or without the
echo_params table (the command line before the API ever ran) it gives version 0.

Storage (migration 017): echo_params holds every version (0 is the migration's row, params {} = every setting at
today's value), echo_params_log every apply and revert, oldest first. The active version is the log replayed as a
stack: apply pushes (unless that version is already active), revert pops; an empty stack is version 0.
"""
from __future__ import annotations

import json
import math
from datetime import datetime

SETTINGS = ("hook_order", "shot_beats", "target_duration_s", "official_share_at_drop")
# The kinds of moment HOOK knows (glow/agents/hook.py TEMPLATES, ECHO's HOOK_TYPES without "none"; a test keeps them equal)
HOOK_KINDS = ("scream_drop", "scream", "singing_chorus", "singing", "cheering")
SHOT_BEATS = (2, 4)
TARGET_DURATION_S = (10.0, 60.0)
OFFICIAL_SHARE_AT_DROP = (0.0, 0.40)       # 1 - glow.edl.MIN_FAN_POV: the fan stays the spine of the clip
V0 = {"hook_order": None, "shot_beats": 2, "target_duration_s": None, "official_share_at_drop": 0.40}
SIMULATED_LABEL = "SIMULAT"
MAX_VERSION = 2**63 - 1                    # SQLite's largest INTEGER: a larger version number names no version


class NotActive(Exception):
    """Revert named a version that is no longer the active one (someone else already reverted or applied)."""

    def __init__(self, version: int, active: int):
        super().__init__(f"version {version} is no longer active (active: {active})")
        self.version, self.active = version, active


class BadParams(ValueError):
    """A setting outside its bounds, or one that does not exist. The message says which, in plain words."""


def _number(name: str, value, lo: float, hi: float, whole: bool = False) -> float | int:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise BadParams(f"{name} must be a number, not {value!r}")
    if whole and value != int(value):
        raise BadParams(f"{name} must be a whole number of beats, not {value!r}")
    if not lo <= value <= hi:
        raise BadParams(f"{name} must be between {lo:g} and {hi:g}, not {value:g}")
    return int(value) if whole else float(value)


def check(params: dict | None) -> dict:
    """The settings, complete and inside their bounds: missing ones get today's value (version 0), so a version stored
    before a setting existed still reads. None gives version 0. Raises BadParams on anything else."""
    params = {} if params is None else params
    if not isinstance(params, dict):
        raise BadParams(f"the settings must be an object, not {type(params).__name__}")
    unknown = sorted(set(params) - set(SETTINGS))
    if unknown:
        raise BadParams(f"unknown setting(s): {', '.join(unknown)}; the settings are {', '.join(SETTINGS)}")
    out = {**V0, **params}

    order = out["hook_order"]
    if order is not None:
        if not isinstance(order, list | tuple) or not order:
            raise BadParams("hook_order must be a non-empty list of kinds of moment, or null for the strongest first")
        wrong = [k for k in order if k not in HOOK_KINDS]
        if wrong:
            raise BadParams(f"hook_order: HOOK knows no moment {wrong[0]!r}; it knows {', '.join(HOOK_KINDS)}")
        if len(set(order)) < len(order):
            raise BadParams("hook_order names a kind of moment twice")
        out["hook_order"] = list(order)
    out["shot_beats"] = _number("shot_beats", out["shot_beats"], *SHOT_BEATS, whole=True)
    if out["target_duration_s"] is not None:
        out["target_duration_s"] = _number("target_duration_s", out["target_duration_s"], *TARGET_DURATION_S)
    out["official_share_at_drop"] = _number("official_share_at_drop", out["official_share_at_drop"],
                                            *OFFICIAL_SHARE_AT_DROP)
    return {k: out[k] for k in SETTINGS}


def for_report(active_: dict) -> dict:
    """What a run's glow.json records: the version, whether it came from simulated data (labelled SIMULAT), the values."""
    return {"version": active_["version"], "simulated": active_["simulated"],
            "label": SIMULATED_LABEL if active_["simulated"] else None, "params": active_["params"]}


# ------------------------------------------------------------------ storage (migration 017)
def _version_zero() -> dict:
    return {"version": 0, "simulated": False, "params": check(None)}


def _stack(conn) -> list[int]:
    """The applied versions, oldest first, from the log: apply pushes (not the version already on top), revert pops."""
    stack: list[int] = []
    for row in conn.execute("SELECT version, action FROM echo_params_log ORDER BY seq"):
        if row["action"] == "apply":
            if row["version"] != (stack[-1] if stack else 0):
                stack.append(row["version"])
        elif stack:
            stack.pop()
    return stack


def active_version(conn) -> int:
    stack = _stack(conn)
    return stack[-1] if stack else 0


def _row(conn, version: int) -> dict | None:
    if not 0 <= version <= MAX_VERSION:
        return None
    row = conn.execute("SELECT * FROM echo_params WHERE version = ?", (version,)).fetchone()
    if row is None:
        return None
    return {**row, "params": check(json.loads(row["params"])), "evidence": json.loads(row["evidence"]),
            "simulated": bool(row["simulated"])}


def active() -> dict:
    """{"version", "simulated", "params"}: the version staff applied last and did not revert. Version 0 when there is no
    database file or no echo_params table yet (it never creates either)."""
    from glow import db

    if not db.path().exists():
        return _version_zero()
    conn = db.connect()
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'echo_params'").fetchone():
        return _version_zero()
    row = _row(conn, active_version(conn))
    return {"version": row["version"], "simulated": row["simulated"], "params": row["params"]}


def store_proposal(conn, params: dict, evidence: list[dict], simulated: bool, now: datetime,
                   source: str | None = None, festival: str | None = None) -> int:
    """Save a proposal as the next version (not applied), with the slice it learned from. Returns its number."""
    from glow import auth

    cur = conn.execute("INSERT INTO echo_params (params, evidence, simulated, source, festival, proposed_at)"
                       " VALUES (?, ?, ?, ?, ?, ?)",
                       (json.dumps(check(params)), json.dumps(evidence, ensure_ascii=False), int(simulated), source,
                        festival, auth.iso(now)))
    return cur.lastrowid


def apply(conn, version: int, user_id: str, now: datetime) -> int | None:
    """Make `version` active for every edit started from now on; None if there is no such version. Call it inside
    db.transaction(): of two applies at once the last one wins, and the log keeps both."""
    from glow import auth

    if _row(conn, version) is None:
        return None
    conn.execute("INSERT INTO echo_params_log (version, action, user_id, at) VALUES (?, 'apply', ?, ?)",
                 (version, user_id, auth.iso(now)))
    conn.execute("UPDATE echo_params SET applied_by = ?, applied_at = ?, reverted_at = NULL WHERE version = ?",
                 (user_id, auth.iso(now), version))
    return version


def revert(conn, user_id: str, now: datetime, version: int | None = None) -> int | None:
    """Make the version that was active before the current one active again; None when version 0 is active (nothing
    to revert). version: the one the staff member means to undo; NotActive if it is no longer active, so two staff
    reverting at once undo one version, not two. Inside db.transaction()."""
    from glow import auth

    stack = _stack(conn)
    if not stack:
        return None
    top = stack[-1]
    if version is not None and version != top:
        raise NotActive(version, top)
    conn.execute("INSERT INTO echo_params_log (version, action, user_id, at) VALUES (?, 'revert', ?, ?)",
                 (top, user_id, auth.iso(now)))
    conn.execute("UPDATE echo_params SET reverted_at = ? WHERE version = ?", (auth.iso(now), top))
    return stack[-2] if len(stack) > 1 else 0


def overview(conn) -> dict:
    """GET /api/staff/echo/params: the active version in full, and every apply and revert, newest first, with who
    did it (display name, never an email) and the version's values."""
    row = _row(conn, active_version(conn))
    versions: dict[int, dict] = {}
    history = []
    for e in conn.execute("SELECT l.version, l.action, l.at, l.user_id, u.display_name FROM echo_params_log l"
                          " LEFT JOIN users u ON u.id = l.user_id ORDER BY l.seq DESC").fetchall():
        v = versions.setdefault(e["version"], _row(conn, e["version"]))
        history.append({"version": e["version"], "action": e["action"], "at": e["at"],
                        "by": {"id": e["user_id"], "display_name": e["display_name"]},
                        "simulated": v["simulated"], "source": v["source"], "festival": v["festival"],
                        "params": v["params"]})
    applied_by = None
    if row["applied_by"]:
        name = conn.execute("SELECT display_name FROM users WHERE id = ?", (row["applied_by"],)).fetchone()
        applied_by = {"id": row["applied_by"], "display_name": name["display_name"] if name else None}
    return {"active": {"version": row["version"], "params": row["params"], "evidence": row["evidence"],
                       "simulated": row["simulated"], "label": SIMULATED_LABEL if row["simulated"] else None,
                       "source": row["source"], "festival": row["festival"], "proposed_at": row["proposed_at"], "applied_at": row["applied_at"], "applied_by": applied_by},
            "history": history}
