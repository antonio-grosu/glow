-- BE-04: every upload is a clip owned by the fan who uploaded it, kept with its live events, so a restarted server
-- finishes it and only its owner can read it (glow/clips.py, glow/api.py). Times are ISO 8601 UTC text, like 001_auth.
-- context, problems, failed_checks, events, sync and edit_features hold JSON text.

CREATE TABLE clips (
    id                 TEXT PRIMARY KEY,
    user_id            TEXT NOT NULL REFERENCES users (id),
    kind               TEXT NOT NULL DEFAULT 'solo' CHECK (kind IN ('solo', 'crew')),
    original_name      TEXT NOT NULL,
    run_dir            TEXT NOT NULL,

    festival           TEXT NOT NULL,
    event_id           TEXT,
    recorded_at        TEXT,
    recorded_at_source TEXT CHECK (recorded_at_source IN ('fan', 'file')),
    context            TEXT NOT NULL,

    status             TEXT NOT NULL DEFAULT 'queued'
                       CHECK (status IN ('queued', 'processing', 'finished', 'failed')),
    ok                 INTEGER,
    error              TEXT,
    problems           TEXT,
    failed_checks      TEXT,
    events             TEXT NOT NULL DEFAULT '[]',

    duration_s         REAL,
    sync               TEXT,
    hook_caption       TEXT,
    edit_features      TEXT,

    created_at         TEXT NOT NULL,
    started_at         TEXT,
    finished_at        TEXT
);
CREATE INDEX clips_user_id_created_at ON clips (user_id, created_at DESC);
