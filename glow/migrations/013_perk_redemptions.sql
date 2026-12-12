-- BE-19: staff redeem a fan's festival-perk code once (glow/perk_codes.py, glow/perk_codes_api.py). Times are ISO 8601
-- UTC text, like 001_auth.

-- When the code was redeemed, and by which staff member: both NULL until then. A staff account that is deleted leaves
-- the time (the perk stays used) and only forgets who.
ALTER TABLE user_perks ADD COLUMN used_at TEXT;
ALTER TABLE user_perks ADD COLUMN used_by TEXT REFERENCES users (id) ON DELETE SET NULL;

-- Each staff member's code checks (a look-up or a redeem), kept only for the 1-minute window: at most 30 a minute, so
-- codes cannot be guessed by trying (US-16).
CREATE TABLE perk_code_checks (
    staff_id TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    at       TEXT NOT NULL
);
CREATE INDEX perk_code_checks_staff_at ON perk_code_checks (staff_id, at);
