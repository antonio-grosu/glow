"""GLOW's database: one SQLite file, changed only by numbered SQL migrations.

    python -m glow.db migrate     apply the migrations that are missing (the API also does it when it starts)

The file is runs/glow.sqlite3, or the path in the GLOW_DB environment variable (the tests use a temporary file).
A migration is glow/migrations/NNN_<name>.sql: plain SQL, without BEGIN, COMMIT or ROLLBACK (they are refused). It runs
once, in one transaction together with its row in schema_migrations, so it is applied completely or not at all.

Rule: never use the database from `async def` code. Every async request runs on the event loop's one thread, so they
would all share one connection and one transaction. Use it from `def` endpoints (FastAPI runs them in worker threads)
or through `await asyncio.to_thread(...)`; connect() refuses to run on the event loop.
"""
from __future__ import annotations

import asyncio
import os
import re
import sqlite3
import sys
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PATH = ROOT / "runs" / "glow.sqlite3"
MIGRATIONS = Path(__file__).resolve().parent / "migrations"
MIGRATION_NAME = re.compile(r"(\d{3})_[a-z0-9_]+\.sql")
SCHEMA_MIGRATIONS = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version    INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    applied_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
)"""

_local = threading.local()  # this thread's open connections, one per database file


def path() -> Path:
    """The database file: $GLOW_DB if it is set, else runs/glow.sqlite3."""
    return Path(os.environ.get("GLOW_DB") or DEFAULT_PATH).resolve()


def _row_as_dict(cursor: sqlite3.Cursor, row: tuple) -> dict:
    return {column[0]: value for column, value in zip(cursor.description, row)}


def _on_event_loop() -> bool:
    """True in async code: an event loop is running on this thread."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


def connect() -> sqlite3.Connection:
    """This thread's connection to the database, opened on first use: WAL mode, foreign keys on, rows as dicts.

    Every statement is saved on its own; statements that belong together go in `transaction()`."""
    if _on_event_loop():
        raise RuntimeError("glow.db cannot be used from async code: every async request would share this thread's "
                           "connection and transaction. Use a `def` endpoint, or `await asyncio.to_thread(...)`.")
    file = path()
    if not hasattr(_local, "conns"):
        _local.conns = {}
    if file not in _local.conns:
        file.parent.mkdir(parents=True, exist_ok=True)
        # autocommit=True: sqlite3 never opens or commits a transaction behind our back (not even in executescript)
        conn = sqlite3.connect(file, autocommit=True, timeout=5)
        conn.row_factory = _row_as_dict
        conn.execute("PRAGMA journal_mode = WAL")  # readers never wait for the writer
        conn.execute("PRAGMA foreign_keys = ON")
        _local.conns[file] = conn
    return _local.conns[file]


def close() -> None:
    """Close this thread's connections (the tests do it after every test)."""
    for conn in getattr(_local, "conns", {}).values():
        conn.close()
    _local.conns = {}


@contextmanager
def transaction() -> Iterator[sqlite3.Connection]:
    """`with db.transaction() as conn:` saves everything the block does, or nothing if it raises.

    BEGIN IMMEDIATE takes the write lock at the start: a second writer waits (up to 5 s) instead of failing halfway."""
    conn = connect()
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def migration_files(folder: Path | str | None = None) -> list[tuple[int, Path]]:
    """The migrations in `folder` (default glow/migrations/) as (number, file), in order."""
    found = []
    for file in Path(folder or MIGRATIONS).glob("*.sql"):
        match = MIGRATION_NAME.fullmatch(file.name)
        if not match:
            raise ValueError(f"migration '{file.name}' is not named NNN_<name>.sql (e.g. 001_auth.sql)")
        found.append((int(match[1]), file))
    numbers = [number for number, _ in found]
    if len(set(numbers)) < len(numbers):
        twice = sorted(f.name for n, f in found if numbers.count(n) > 1)
        raise ValueError(f"migrations share a number: {', '.join(twice)}")
    return sorted(found)


def _applied(conn: sqlite3.Connection) -> set[int]:
    """Numbers of the migrations already applied (none while schema_migrations does not exist)."""
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'").fetchone():
        return set()
    return {row["version"] for row in conn.execute("SELECT version FROM schema_migrations")}


def pending(folder: Path | str | None = None) -> list[str]:
    """Names of the migrations not applied yet, in the order migrate() would apply them."""
    done = _applied(connect())
    return [file.name for number, file in migration_files(folder) if number not in done]


def _run_script(conn: sqlite3.Connection, file: Path) -> None:
    """Run a migration's SQL inside the open transaction. BEGIN, COMMIT and ROLLBACK are refused before they run, so a
    migration can never save part of itself."""
    refused = []

    def no_transaction_control(action: int, *_) -> int:
        if action == sqlite3.SQLITE_TRANSACTION:
            refused.append(action)
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    conn.set_authorizer(no_transaction_control)
    try:
        conn.executescript(file.read_text())
    except sqlite3.DatabaseError as e:
        if refused:
            raise RuntimeError(f"migration {file.name} must not contain BEGIN, COMMIT or ROLLBACK") from e
        raise
    finally:
        conn.set_authorizer(None)


def _check_references(conn: sqlite3.Connection, file: Path) -> None:
    """Refuse a migration that leaves a row pointing at a row that does not exist."""
    broken = conn.execute("PRAGMA foreign_key_check").fetchall()
    if broken:
        where = sorted({f"{row['table']} -> {row['parent']}" for row in broken})
        raise sqlite3.IntegrityError(
            f"migration {file.name} leaves {len(broken)} broken reference(s): {', '.join(where)}")


def migrate(folder: Path | str | None = None) -> list[str]:
    """Apply the migrations that are missing, in order, each in its own transaction. Returns the names applied.

    A migration that fails is undone completely (its tables and its schema_migrations row) and stops the run with its
    error; the migrations before it stay applied.

    Foreign keys are off while a migration runs, as SQLite's way to change a table requires
    (https://www.sqlite.org/lang_altertable.html#otheralter): a table rebuild's DROP TABLE then neither deletes nor
    blocks the rows that point at the table. Every reference is checked before the migration is saved."""
    conn = connect()
    conn.execute(SCHEMA_MIGRATIONS)
    applied = []
    for number, file in migration_files(folder):
        conn.execute("PRAGMA foreign_keys = OFF")  # before BEGIN: SQLite ignores it inside a transaction
        try:
            with transaction():
                if number in _applied(conn):  # checked under the write lock: another process may have just applied it
                    continue
                _run_script(conn, file)
                _check_references(conn, file)
                conn.execute("INSERT INTO schema_migrations (version, name) VALUES (?, ?)", (number, file.name))
        finally:
            conn.execute("PRAGMA foreign_keys = ON")
        applied.append(file.name)
    return applied


def main() -> None:
    if sys.argv[1:] != ["migrate"]:
        sys.exit("usage: python -m glow.db migrate")
    applied = migrate()
    print(f"{path()}: " + (f"applied {', '.join(applied)}" if applied else "up to date, nothing to apply"))


if __name__ == "__main__":
    main()
