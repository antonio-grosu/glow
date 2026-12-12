-- BE-20: which version of the terms each user accepted, and when (glow/terms.py). The texts are files,
-- data/terms/<version>.md. Accepting a version again keeps the first time. Times are ISO 8601 UTC text, like 001_auth.

CREATE TABLE terms_acceptances (
    user_id     TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    version     TEXT NOT NULL,                     -- 2026-12-12: the name of the version's file
    accepted_at TEXT NOT NULL,                     -- YYYY-MM-DDTHH:MM:SSZ
    PRIMARY KEY (user_id, version)
);
