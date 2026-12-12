-- BE-02: accounts, sessions and the login rate limit (glow/auth.py, glow/auth_api.py, glow/users.py).
-- Times are ISO 8601 UTC text, YYYY-MM-DDTHH:MM:SSZ, so they compare as text.

CREATE TABLE users (
    id                  TEXT PRIMARY KEY,                  -- u_8f3k2a
    email               TEXT NOT NULL UNIQUE,              -- lower-case (auth.normalize_email)
    password_hash       TEXT NOT NULL,                     -- scrypt$16384$8$1$<salt>$<hash>: never the password
    role                TEXT NOT NULL DEFAULT 'fan' CHECK (role IN ('fan', 'staff')),
    display_name        TEXT,                              -- NULL unless the fan typed one
    created_at          TEXT NOT NULL,
    password_changed_at TEXT NOT NULL
);

-- Login attempts that count against the limit, kept for the 15-minute window. Each is written before the password is
-- checked, and a successful login deletes its email's rows. email is '' when what was typed was not an email address.
CREATE TABLE login_attempts (
    email TEXT NOT NULL,
    ip    TEXT NOT NULL,
    at    TEXT NOT NULL
);
CREATE INDEX login_attempts_email_at ON login_attempts (email, at);
CREATE INDEX login_attempts_ip_at ON login_attempts (ip, at);

-- Sign-ups answered "409 email_taken", per IP, kept for the 15-minute window: too many from one IP get 429, so the
-- sign-up form cannot be used to test which emails have accounts. No email is stored here.
CREATE TABLE signup_taken (
    ip TEXT NOT NULL,
    at TEXT NOT NULL
);
CREATE INDEX signup_taken_ip_at ON signup_taken (ip, at);

-- One row per signed-in browser. token_hash is the SHA-256 of the cookie's token: the token itself is never stored.
CREATE TABLE sessions (
    token_hash   TEXT PRIMARY KEY,
    user_id      TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    created_at   TEXT NOT NULL,
    expires_at   TEXT NOT NULL,
    last_seen_at TEXT NOT NULL                             -- updated at most once an hour
);
CREATE INDEX sessions_user_id ON sessions (user_id);
