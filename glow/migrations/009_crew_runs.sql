-- BE-13: a crew edit is a row of clips with kind = 'crew' (002_clips.sql already allows it), its crew in group_id and
-- the member who started it in user_id (glow/crew_runs.py). Solo clips have no group_id. When the last member leaves
-- and the crew is deleted, its edits stay (CLAUDE.md §12: edits, posts and stats are kept), with group_id NULL: nobody
-- may read them any more and no list shows them; glow/crew_runs.py removes their raw videos (upload/).
-- error_code: a stable code next to `error` for a failure the app handles itself: 'cannot_combine' when CREW refused
-- the videos (trying again would fail the same way: add videos instead). NULL otherwise, and for every solo clip.

ALTER TABLE clips ADD COLUMN group_id TEXT REFERENCES groups (id) ON DELETE SET NULL;
ALTER TABLE clips ADD COLUMN error_code TEXT;
CREATE INDEX clips_group_id_created_at ON clips (group_id, created_at DESC);
