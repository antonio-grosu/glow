-- BE-09: the perks each fan has unlocked (glow/perks.py, glow/perks_api.py); the catalogue is data/perks.json. A row
-- is written once, the first time the fan earns the perk (PRIMARY KEY), and is never deleted: a perk is never taken
-- back (US-07 AC7), even when the clip or post that unlocked it goes. Times are ISO 8601 UTC text, like 001_auth.

CREATE TABLE user_perks (
    user_id        TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    perk_id        TEXT NOT NULL,                                       -- an id of data/perks.json: bp-badge
    source_clip_id TEXT REFERENCES clips (id) ON DELETE SET NULL,       -- the clip that unlocked it ("from_clip_id")
    source_post_id TEXT REFERENCES clip_posts (id) ON DELETE SET NULL,  -- the post, for first_post and views_at_least
    unlocked_at    TEXT NOT NULL,
    code           TEXT UNIQUE,         -- festival perks only: K7Q29MZD (glow/perk_codes.py); NULL for a digital perk
    demo           INTEGER NOT NULL DEFAULT 0 CHECK (demo IN (0, 1)),   -- 1: placeholder perk or simulated views; never
                                                                        -- given at the festival
    PRIMARY KEY (user_id, perk_id)
);

-- The priority lane: until this time the fan's queued clips start first (glow/worker.py). NULL: no priority lane.
ALTER TABLE users ADD COLUMN priority_until TEXT;
