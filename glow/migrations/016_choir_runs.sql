-- BE-24: a CHOIR run is a row of clips with kind = 'choir' (glow/choir_runs.py): one montage of many fans' phones at
-- one part of an event's concert, started by a staff member (user_id) for the event in event_id. clips.event_id is
-- already there (002_clips.sql), so only kind's CHECK changes: it also allows 'choir'.
--
-- SQLite cannot change a CHECK in place, so the table is rebuilt, in the order of lang_altertable.html#otheralter (as
-- 011_external_posts.sql does for clip_posts): create clips_new with the whole schema clips has after 002-015 (the
-- columns 009_crew_runs.sql and 010_staff.sql added are at the end, in their order, with the same types, defaults,
-- CHECKs and REFERENCES), copy every row with its rowid (crew edits and the restart order by created_at, rowid), drop
-- clips, rename clips_new to clips, then create every index of clips again with the same definition.
-- Foreign keys are off while a migration runs (glow/migrations/README.md), so the DROP neither deletes nor blocks the
-- rows that point at clips: clip_posts.clip_id (ON DELETE CASCADE) and user_perks.source_clip_id (ON DELETE SET NULL).
-- They name clips, which is the new table once renamed; glow/db.py checks every reference before saving.

CREATE TABLE clips_new (
    id                 TEXT PRIMARY KEY,
    user_id            TEXT NOT NULL REFERENCES users (id),
    kind               TEXT NOT NULL DEFAULT 'solo' CHECK (kind IN ('solo', 'crew', 'choir')),
    original_name      TEXT NOT NULL,
    run_dir            TEXT NOT NULL,

    festival           TEXT NOT NULL,
    event_id           TEXT,                                -- a CHOIR run: the event whose fans' phones it cuts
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
    finished_at        TEXT,

    -- 009_crew_runs.sql
    group_id           TEXT REFERENCES groups (id) ON DELETE SET NULL,
    error_code         TEXT,

    -- 010_staff.sql
    assigned_to        TEXT REFERENCES users (id),
    assigned_at        TEXT,
    review_status      TEXT NOT NULL DEFAULT 'new' CHECK (review_status IN ('new', 'approved', 'rejected')),
    review_note        TEXT,
    reviewed_by        TEXT REFERENCES users (id),
    reviewed_at        TEXT
);

INSERT INTO clips_new (rowid, id, user_id, kind, original_name, run_dir, festival, event_id, recorded_at,
                       recorded_at_source, context, status, ok, error, problems, failed_checks, events, duration_s,
                       sync, hook_caption, edit_features, created_at, started_at, finished_at, group_id, error_code,
                       assigned_to, assigned_at, review_status, review_note, reviewed_by, reviewed_at)
SELECT rowid, id, user_id, kind, original_name, run_dir, festival, event_id, recorded_at, recorded_at_source, context,
       status, ok, error, problems, failed_checks, events, duration_s, sync, hook_caption, edit_features, created_at,
       started_at, finished_at, group_id, error_code, assigned_to, assigned_at, review_status, review_note, reviewed_by,
       reviewed_at
FROM clips;

DROP TABLE clips;
ALTER TABLE clips_new RENAME TO clips;

-- every index clips had, as 002_clips.sql, 009_crew_runs.sql and 010_staff.sql created it
CREATE INDEX clips_user_id_created_at ON clips (user_id, created_at DESC);
CREATE INDEX clips_group_id_created_at ON clips (group_id, created_at DESC);
CREATE INDEX clips_assigned_to_review ON clips (assigned_to, review_status, created_at DESC);
CREATE INDEX clips_waiting ON clips (finished_at) WHERE assigned_to IS NULL AND status = 'finished' AND ok = 1;

-- new: an event's clips by kind (CHOIR's coverage reads the event's solo clips; one CHOIR run in progress per event;
-- the event's CHOIR list)
CREATE INDEX clips_event_id_kind ON clips (event_id, kind, created_at DESC);
