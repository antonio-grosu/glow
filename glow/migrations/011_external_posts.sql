-- BE-16: GLOW also follows festival TikToks a fan posted without GLOW (US-13). They live in clip_posts next to the
-- posts of GLOW clips, so the link checks, the stats providers and the refresh job (BE-06, BE-07) serve both unchanged.
-- Posts made without GLOW are for analysis only: they never count for perks (team decision Q15).
--
-- clip_id becomes nullable, which SQLite can only do by rebuilding the table (lang_altertable.html#otheralter, in the
-- order it gives): create clip_posts_new, copy the rows, drop clip_posts, rename clip_posts_new to clip_posts, then
-- recreate the indexes. Foreign keys are off while a migration runs (glow/migrations/README.md), so the DROP neither
-- deletes nor blocks the rows that point here: post_stats (ON DELETE CASCADE) and BE-09's user_perks.source_post_id.
-- They name clip_posts, which is the new table once renamed; glow/db.py checks every reference before saving.
--
-- New columns:
--   origin    'glow' (the post shows a GLOW clip, clip_id set) or 'external' (made without GLOW, clip_id NULL)
--   festival  an id of glow/festivals.py; copied from the clip for GLOW posts, picked by the fan for external ones
-- Every existing row is a GLOW post. Every existing column is kept, `checked` included.

CREATE TABLE clip_posts_new (
    id              TEXT PRIMARY KEY,                          -- p_4k9x2m
    clip_id         TEXT REFERENCES clips (id) ON DELETE CASCADE,   -- NULL for a post made without GLOW
    user_id         TEXT NOT NULL REFERENCES users (id),       -- who linked or follows it
    origin          TEXT NOT NULL DEFAULT 'glow' CHECK (origin IN ('glow', 'external')),
    festival        TEXT NOT NULL,                             -- beachplease, galaxia, ...: the comparison is per festival
    platform        TEXT NOT NULL DEFAULT 'tiktok' CHECK (platform IN ('tiktok')),
    url             TEXT NOT NULL,                             -- canonical: https://www.tiktok.com/@<user>/video/<id>
    video_id        TEXT NOT NULL,                             -- TikTok's id, digits
    author_name     TEXT NOT NULL,                             -- from oEmbed or the video's page
    author_url      TEXT,
    title           TEXT NOT NULL,                             -- the post's caption, '' when it has none
    thumbnail_url   TEXT,                                      -- TikTok's signed CDN link: it expires
    checked         INTEGER NOT NULL DEFAULT 0 CHECK (checked IN (0, 1)),    -- 1 = the video's page confirmed it exists
    verified        INTEGER NOT NULL DEFAULT 0 CHECK (verified IN (0, 1)),   -- 1 once US-06 proves the fan owns it
    status          TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'gone')),
    linked_at       TEXT NOT NULL,
    last_refresh_at TEXT,                                      -- 004_post_stats.sql: the last stats attempt
    last_error      TEXT,                                      -- why that attempt failed; NULL after a success
    UNIQUE (platform, video_id),                               -- a video is followed once, whatever its origin
    UNIQUE (clip_id, platform),                                -- one post per clip and platform (NULLs never clash)
    CHECK ((origin = 'glow') = (clip_id IS NOT NULL))          -- a GLOW post shows a clip; an external one never does
);

-- A clip's festival is NOT NULL, and every post's clip exists (foreign keys are on outside migrations): a post without
-- one would stop this migration on festival's NOT NULL rather than be dropped silently.
INSERT INTO clip_posts_new (id, clip_id, user_id, origin, festival, platform, url, video_id, author_name, author_url,
                            title, thumbnail_url, checked, verified, status, linked_at, last_refresh_at, last_error)
SELECT p.id, p.clip_id, p.user_id, 'glow', (SELECT c.festival FROM clips c WHERE c.id = p.clip_id), p.platform, p.url,
       p.video_id, p.author_name, p.author_url, p.title, p.thumbnail_url, p.checked, p.verified, p.status, p.linked_at,
       p.last_refresh_at, p.last_error
FROM clip_posts p;

DROP TABLE clip_posts;
ALTER TABLE clip_posts_new RENAME TO clip_posts;

CREATE INDEX clip_posts_user_id ON clip_posts (user_id, origin);                 -- my posts; my external posts (limit 50)
CREATE INDEX clip_posts_status_linked_at ON clip_posts (status, linked_at);      -- the refresh job (004_post_stats.sql)
CREATE INDEX clip_posts_festival_origin ON clip_posts (festival, origin);        -- the staff comparison
