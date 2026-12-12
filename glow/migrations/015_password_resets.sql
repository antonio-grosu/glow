-- BE-21: password reset links (glow/password_reset.py, glow/password_reset_api.py). Only the SHA-256 of the link's
-- token is stored, never the token. A link works once, until expires_at (30 minutes after created_at). A newer link
-- sets used_at on the older unused ones. Times are ISO 8601 UTC text, like 001_auth.

CREATE TABLE password_resets (
    token_hash TEXT PRIMARY KEY,
    user_id    TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,                      -- also counts towards the limit of 3 links per hour
    expires_at TEXT NOT NULL,
    used_at    TEXT                                -- NULL until the link is used, or voided by a newer one
);
CREATE INDEX password_resets_user_created ON password_resets (user_id, created_at);
