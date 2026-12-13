-- BE-27: ECHO's edit settings (glow/style_params.py, glow/echo_api.py). Times are ISO 8601 UTC text, like 001_auth.

-- Every version of the settings POW and HOOK read. Version 0 is today's rules: params '{}' means every setting at the
-- value glow/style_params.py gives it (V0), so the code stays the only place today's values are written. Versions 1, 2,
-- ... are ECHO's proposals, stored complete, with their evidence (one plain sentence per value). simulated = 1: built
-- from the SIMULATED dataset, labelled SIMULAT wherever it shows. source and festival: the slice it learned from
-- (festival NULL = every festival; both NULL for version 0, which learned nothing). applied_by / applied_at: the latest
-- time staff applied this version; reverted_at: the latest time it was reverted (cleared when it is applied again).
CREATE TABLE echo_params (
    version     INTEGER PRIMARY KEY,
    params      TEXT NOT NULL CHECK (json_valid(params)),
    evidence    TEXT NOT NULL CHECK (json_valid(evidence)),
    simulated   INTEGER NOT NULL CHECK (simulated IN (0, 1)),
    source      TEXT CHECK (source IN ('real', 'simulated')),
    festival    TEXT,
    proposed_at TEXT NOT NULL,
    applied_by  TEXT REFERENCES users (id),
    applied_at  TEXT,
    reverted_at TEXT
);
INSERT INTO echo_params (version, params, evidence, simulated, proposed_at)
    VALUES (0, '{}', '[]', 0, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));

-- Every apply and revert, oldest first, never changed: the audit trail (who, when) and the history staff see. Two staff
-- applying at once both get a row; the later one is active. The active version is this log replayed as a stack (apply
-- pushes, unless that version is already active; revert pops; empty = version 0), so revert always returns to the
-- version that was active before.
CREATE TABLE echo_params_log (
    seq     INTEGER PRIMARY KEY AUTOINCREMENT,
    version INTEGER NOT NULL REFERENCES echo_params (version),
    action  TEXT NOT NULL CHECK (action IN ('apply', 'revert')),
    user_id TEXT REFERENCES users (id),
    at      TEXT NOT NULL
);
