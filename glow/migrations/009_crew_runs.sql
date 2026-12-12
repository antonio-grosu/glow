-- BE-13: a crew edit is a row of clips with kind = 'crew' (002_clips.sql already allows it), its crew in group_id and
-- the member who started it in user_id (glow/crew_runs.py). Solo clips have no group_id. The rows outlive their crew:
-- when the last member leaves and the crew is deleted, group_id becomes NULL, and with no member left nobody reads them.

ALTER TABLE clips ADD COLUMN group_id TEXT REFERENCES groups (id) ON DELETE SET NULL;
CREATE INDEX clips_group_id_created_at ON clips (group_id, created_at DESC);
