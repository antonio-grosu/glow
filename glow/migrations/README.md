# Database migrations

Every change to the database is a file here: `NNN_<name>.sql` (e.g. `001_auth.sql`), plain SQL without `BEGIN`,
`COMMIT` or `ROLLBACK` (they are refused). `glow/db.py` applies the files that are not yet in the `schema_migrations`
table, in number order, each in one transaction: a file is applied completely or not at all. The API does it when it
starts; by hand:

```bash
docker compose run --rm glow python -m glow.db migrate
```

Foreign keys are off while a migration runs, as SQLite's way to rebuild a table requires
([lang_altertable.html#otheralter](https://www.sqlite.org/lang_altertable.html#otheralter)): a `DROP TABLE` then neither
deletes nor blocks the rows that point at that table. Before it is saved, `PRAGMA foreign_key_check` must find no
broken reference, or the migration is rolled back. Writing `PRAGMA foreign_keys` in a migration does nothing.
Never edit a migration that is already merged: add a new one. Numbers 001–015 are reserved per ticket
(`docs/planning/user-stories-plan.md`, "API conventions").
