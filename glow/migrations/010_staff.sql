-- BE-15: every finished, checked GLOW edit is assigned to one active staff member, evenly, and reviewed by them
-- (glow/assign.py, glow/staff_api.py). Times are ISO 8601 UTC text, like 001_auth.

-- Only staff use these. `active` = 0: gets no new clips (python -m glow.users deactivate). last_assigned_seq breaks
-- ties between staff with as many open clips: the one served longest ago (NULL, never served, first). It is a counter,
-- one more than the highest so far at every assignment (glow/assign.py), so it orders even assignments made in the
-- same millisecond; last_assigned_at says when, for people.
ALTER TABLE users ADD COLUMN active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1));
ALTER TABLE users ADD COLUMN last_assigned_at TEXT;
ALTER TABLE users ADD COLUMN last_assigned_seq INTEGER;

-- assigned_to: the staff member who reviews the clip; NULL until one is (no one active, or not eligible: failed, not
-- ok, the owner did not accept the usage clause). A deactivated member's `new` clips go back to NULL, then to someone
-- else; reviewed clips stay with whoever reviewed them. reviewed_by and reviewed_at say who decided, and when.
ALTER TABLE clips ADD COLUMN assigned_to TEXT REFERENCES users (id);
ALTER TABLE clips ADD COLUMN assigned_at TEXT;
ALTER TABLE clips ADD COLUMN review_status TEXT NOT NULL DEFAULT 'new'
    CHECK (review_status IN ('new', 'approved', 'rejected'));
ALTER TABLE clips ADD COLUMN review_note TEXT;                      -- at most 500 characters (glow/staff_api.py)
ALTER TABLE clips ADD COLUMN reviewed_by TEXT REFERENCES users (id);
ALTER TABLE clips ADD COLUMN reviewed_at TEXT;

-- the next last_assigned_seq is max() + 1: found in the index, not by reading every user
CREATE INDEX users_last_assigned_seq ON users (last_assigned_seq);
-- a staff member's queue, newest first, and the open count of the assignment rule
CREATE INDEX clips_assigned_to_review ON clips (assigned_to, review_status, created_at DESC);
-- the clips waiting for someone: assigned when a staff member is activated, and at startup
CREATE INDEX clips_waiting ON clips (finished_at) WHERE assigned_to IS NULL AND status = 'finished' AND ok = 1;
