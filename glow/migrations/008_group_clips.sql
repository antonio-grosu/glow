-- BE-11: the raw videos members drop into a crew, each placed on the concert by SYNC (glow/group_clips.py,
-- glow/group_clips_api.py). At most 20 per crew, checked when one is added. Times are ISO 8601 UTC text, like 001_auth.
-- sync holds JSON text: what SYNC found ({"status", "confidence", "artist", "song", "section", "reason"}) or the error.

CREATE TABLE group_clips (
    id                 TEXT PRIMARY KEY,                       -- gc_4k9x2m7q
    group_id           TEXT NOT NULL REFERENCES groups (id) ON DELETE CASCADE,
    user_id            TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,   -- who dropped it
    original_name      TEXT NOT NULL,
    path               TEXT NOT NULL,          -- the video: runs/web/groups/<group_id>/<id>/<original_name>
    sha256             TEXT NOT NULL,          -- of the file's bytes: the same video twice in one crew is refused
    duration_s         REAL NOT NULL,          -- where it has both picture and sound
    recorded_at        TEXT,                   -- from the fan, else the file's creation_time if it named an event
    recorded_at_source TEXT CHECK (recorded_at_source IN ('fan', 'file')),

    status             TEXT NOT NULL DEFAULT 'waiting'
                       CHECK (status IN ('waiting', 'syncing', 'placed', 'not_placed', 'failed')),
    sync               TEXT,
    event_id           TEXT,                   -- the event SYNC placed it in (or the only candidate at upload)
    master_start_s     REAL,                   -- placed clips only: seconds on that event's master timeline
    master_end_s       REAL,

    added_at           TEXT NOT NULL,
    UNIQUE (group_id, sha256)
);
CREATE INDEX group_clips_group_added ON group_clips (group_id, added_at);
CREATE INDEX group_clips_status ON group_clips (status);
