-- BE-10: crews of friends (glow/groups.py, glow/groups_api.py). At most 8 members (A7), checked when someone joins.
-- Times are ISO 8601 UTC text, like 001_auth.

CREATE TABLE groups (
    id          TEXT PRIMARY KEY,                          -- g_4k9x2m
    name        TEXT NOT NULL,                             -- 1-40 characters, emoji allowed (groups.clean_name)
    festival    TEXT NOT NULL,                             -- an id of glow/festivals.py: beachplease, galaxia, ...
    owner_id    TEXT NOT NULL REFERENCES users (id),       -- always one of its members
    invite_code TEXT NOT NULL UNIQUE,                      -- K7Q29MZD: 8 characters, stored without the dash
    created_at  TEXT NOT NULL
);

-- Who is in which crew. Leaving deletes the row; the last member leaving deletes the crew. The longest-standing member
-- is the earliest joined_at, then the lowest rowid (the row inserted first), since joined_at is to the second.
CREATE TABLE group_members (
    group_id  TEXT NOT NULL REFERENCES groups (id) ON DELETE CASCADE,
    user_id   TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    joined_at TEXT NOT NULL,
    PRIMARY KEY (group_id, user_id)
);
CREATE INDEX group_members_user_id ON group_members (user_id);
