-- BE-06: the TikTok post a fan made with a GLOW clip and linked to it (glow/posts.py, glow/posts_api.py). GLOW never
-- posts (Q6). Only public post metadata from TikTok's oEmbed is kept. Times are ISO 8601 UTC text, like 001_auth.

CREATE TABLE clip_posts (
    id            TEXT PRIMARY KEY,                          -- p_4k9x2m
    clip_id       TEXT NOT NULL REFERENCES clips (id) ON DELETE CASCADE,
    user_id       TEXT NOT NULL REFERENCES users (id),       -- the clip's owner, who linked it
    platform      TEXT NOT NULL DEFAULT 'tiktok' CHECK (platform IN ('tiktok')),
    url           TEXT NOT NULL,                             -- canonical: https://www.tiktok.com/@<user>/video/<id>
    video_id      TEXT NOT NULL,                             -- TikTok's id, digits
    author_name   TEXT NOT NULL,                             -- from oEmbed
    author_url    TEXT,
    title         TEXT NOT NULL,                             -- the post's caption, '' when it has none
    thumbnail_url TEXT,                                      -- TikTok's signed CDN link: it expires
    checked       INTEGER NOT NULL DEFAULT 0 CHECK (checked IN (0, 1)),    -- 1 = the video's page confirmed it exists
    verified      INTEGER NOT NULL DEFAULT 0 CHECK (verified IN (0, 1)),   -- 1 once US-06 proves the fan owns it
    status        TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'gone')),
    linked_at     TEXT NOT NULL,
    UNIQUE (platform, video_id),                             -- one TikTok video is linked to one clip only
    UNIQUE (clip_id, platform)                               -- one post per clip and platform
);
CREATE INDEX clip_posts_user_id ON clip_posts (user_id);
