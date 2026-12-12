# Database migrations

Every change to the database is a file here: `NNN_<name>.sql` (e.g. `001_auth.sql`), plain SQL without `BEGIN` or
`COMMIT`. `glow/db.py` applies the files that are not yet in the `schema_migrations` table, in number order, each in one
transaction: a file is applied completely or not at all. The API does it when it starts; by hand:

```bash
docker compose run --rm glow python -m glow.db migrate
```

Foreign keys stay on while a migration runs (SQLite ignores `PRAGMA foreign_keys` inside a transaction).
Never edit a migration that is already merged: add a new one. Numbers 001–015 are reserved per ticket
(`docs/planning/user-stories-plan.md`, "API conventions").
