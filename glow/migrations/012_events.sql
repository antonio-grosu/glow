-- BE-17: events (one night on one stage of a festival) and their reference recordings (glow/events.py).
-- Times are ISO 8601 UTC text, YYYY-MM-DDTHH:MM:SSZ, like 001_auth, so they compare as text.
-- REFERENCES is an SQL keyword, so the plan's `references` table is called event_references here; the API names its
-- fields as the contract does ("reference": {...}).

CREATE TABLE events (
    id         TEXT PRIMARY KEY,                                   -- ev_3f9a1c2b (the development seed: its own id)
    festival   TEXT NOT NULL,                                      -- an id of FESTIVALS in glow/festivals.py
    stage      TEXT NOT NULL,
    night      TEXT NOT NULL,                                      -- "Noaptea 4"
    starts_at  TEXT NOT NULL,
    ends_at    TEXT NOT NULL,                                      -- after starts_at
    created_by TEXT REFERENCES users (id) ON DELETE SET NULL,      -- NULL for the development seed
    created_at TEXT NOT NULL,
    -- JSON object: metadata beyond the contract, copied into the agents' metadata file (events.metadata_for). Empty
    -- for staff events. The development seed keeps here what footage/metadata.json says besides the contract's
    -- fields: its name, place, other official cameras (drone, crowd) and "simulated": true.
    extra      TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX events_festival_starts_at ON events (festival, starts_at);

CREATE TABLE event_sets (
    event_id    TEXT NOT NULL REFERENCES events (id) ON DELETE CASCADE,
    position    INTEGER NOT NULL,                                  -- order in the set list, from 0
    artist      TEXT NOT NULL,
    song        TEXT,
    ref_start_s REAL NOT NULL,                                     -- seconds inside the reference recording
    ref_end_s   REAL NOT NULL,
    extra       TEXT NOT NULL DEFAULT '{}',                        -- JSON: the song's section times (bpm, drop_s,
                                                                   -- chorus_s, ...) when known (development seed)
    PRIMARY KEY (event_id, position)
);

CREATE TABLE event_references (
    id                   TEXT PRIMARY KEY,                         -- ref_8f3k2a9c
    event_id             TEXT NOT NULL REFERENCES events (id) ON DELETE CASCADE,
    path                 TEXT NOT NULL,                            -- the file SYNC and POW read (relative to the repo
                                                                   -- when inside it): the upload, or its normalised copy
    sha256               TEXT,                                     -- of that file (refcache.file_hash), by the ingest
    kind                 TEXT NOT NULL CHECK (kind IN ('video', 'audio')),
    duration_s           REAL,                                     -- NULL until the ingest knows it
    recording_started_at TEXT,                                     -- wall-clock time of the recording's first second;
                                                                   -- NULL: not given, so the event's starts_at (and
                                                                   -- it moves with a PATCH of the event)
    status               TEXT NOT NULL CHECK (status IN ('uploading', 'processing', 'ready', 'failed')),
    error                TEXT,                                     -- a code when failed: needs_audio, unreadable, ...
    processing_s         REAL,                                     -- how long the ingest took
    uploaded_by          TEXT REFERENCES users (id) ON DELETE SET NULL,
    created_at           TEXT NOT NULL,
    replaced_by          TEXT REFERENCES event_references (id)      -- the newer upload that replaced this one, set
                                                                   -- when that one became ready
);
-- Fans' reference of an event: its newest ready row that was not replaced. Staff see its newest upload.
CREATE INDEX event_references_event_id ON event_references (event_id, created_at);
