-- BE-07: the stats snapshots of linked posts (glow/stats.py, glow/stats_api.py). GLOW never updates or deletes a
-- snapshot: the history is kept indefinitely (team decision Q12). A snapshot goes only with its post: a post goes when
-- its clip is deleted (003_posts.sql cascades), and a foreign key without CASCADE would then block that.
-- Times are ISO 8601 UTC text, like 001_auth.

CREATE TABLE post_stats (
    post_id    TEXT NOT NULL REFERENCES clip_posts (id) ON DELETE CASCADE,
    fetched_at TEXT NOT NULL,
    views      INTEGER NOT NULL CHECK (views >= 0),
    likes      INTEGER NOT NULL CHECK (likes >= 0),
    comments   INTEGER NOT NULL CHECK (comments >= 0),
    shares     INTEGER NOT NULL CHECK (shares >= 0),
    source     TEXT NOT NULL CHECK (source IN ('tiktok', 'simulated')),   -- 'simulated' is shown as "simulat"
    PRIMARY KEY (post_id, fetched_at)
);

ALTER TABLE clip_posts ADD COLUMN last_refresh_at TEXT;   -- the last attempt, whoever made it (link, job or fan)
ALTER TABLE clip_posts ADD COLUMN last_error TEXT;        -- why that attempt failed; NULL after a success

-- The refresh job looks for active posts linked in the last 30 days.
CREATE INDEX clip_posts_status_linked_at ON clip_posts (status, linked_at);
