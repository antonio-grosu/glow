"""The database layer: connections, transactions and the migration runner (glow/db.py), and the doctor's check.

Every test runs on its own temporary database (tests/conftest.py) and its own temporary migrations folder.
"""
import asyncio
import os
import re
import sqlite3
import threading
import time
from contextlib import closing

import pytest

from glow import db, doctor


def write_migrations(folder, files: dict[str, str]):
    folder.mkdir(exist_ok=True)
    for name, sql in files.items():
        (folder / name).write_text(sql)
    return folder


def tables() -> set[str]:
    """Tables saved in the database file, read through a separate connection: only what was really committed."""
    with closing(sqlite3.connect(db.path())) as other:
        return {name for (name,) in other.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def schema_migrations() -> list[dict]:
    return db.connect().execute("SELECT version, name, applied_at FROM schema_migrations ORDER BY version").fetchall()


def test_tests_never_touch_the_real_database(tmp_path):
    assert db.path() == tmp_path / "glow.sqlite3"
    assert db.path() != db.DEFAULT_PATH


def test_glow_db_overrides_the_default_path(tmp_path, monkeypatch):
    monkeypatch.delenv("GLOW_DB")
    assert db.path() == db.ROOT / "runs" / "glow.sqlite3"  # only the name: this test opens nothing there

    elsewhere = tmp_path / "elsewhere" / "other.sqlite3"
    monkeypatch.setenv("GLOW_DB", str(elsewhere))
    assert db.path() == elsewhere
    db.connect().execute("CREATE TABLE t (x)")
    assert elsewhere.exists()


def test_connection_settings():
    conn = db.connect()
    row = conn.execute("SELECT 1 AS one, 'GLOW' AS name").fetchone()
    assert type(row) is dict and row == {"one": 1, "name": "GLOW"}
    assert conn.execute("PRAGMA journal_mode").fetchone() == {"journal_mode": "wal"}
    assert conn.execute("PRAGMA foreign_keys").fetchone() == {"foreign_keys": 1}


def test_foreign_keys_are_enforced():
    conn = db.connect()
    conn.execute("CREATE TABLE parent (id INTEGER PRIMARY KEY)")
    conn.execute("CREATE TABLE child (parent_id INTEGER REFERENCES parent (id))")
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        conn.execute("INSERT INTO child VALUES (42)")


def test_one_connection_per_thread_and_per_file(tmp_path, monkeypatch):
    first = db.connect()
    assert db.connect() is first
    other_thread = []
    worker = threading.Thread(target=lambda: (other_thread.append(db.connect()), db.close()))
    worker.start()
    worker.join()
    assert other_thread[0] is not first

    monkeypatch.setenv("GLOW_DB", str(tmp_path / "second.sqlite3"))
    assert db.connect() is not first


def test_async_code_cannot_use_the_database():
    """Every async request runs on the event loop's thread: one shared connection would mix their transactions."""
    async def from_async_code():
        db.connect()

    with pytest.raises(RuntimeError, match="cannot be used from async code"):
        asyncio.run(from_async_code())

    async def through_a_thread():
        return await asyncio.to_thread(lambda: db.connect().execute("SELECT 1 AS one").fetchone())

    assert asyncio.run(through_a_thread()) == {"one": 1}


def test_transaction_saves_everything_or_nothing():
    conn = db.connect()
    conn.execute("CREATE TABLE t (x INTEGER)")
    with db.transaction() as tx:
        tx.execute("INSERT INTO t VALUES (1)")
        tx.execute("INSERT INTO t VALUES (2)")
    with pytest.raises(ZeroDivisionError):
        with db.transaction() as tx:
            tx.execute("INSERT INTO t VALUES (3)")
            1 / 0
    assert not conn.in_transaction
    with closing(sqlite3.connect(db.path())) as other:
        assert other.execute("SELECT x FROM t ORDER BY x").fetchall() == [(1,), (2,)]


def test_migrations_apply_in_order(tmp_path):
    folder = write_migrations(tmp_path / "migrations", {
        "010_c.sql": "ALTER TABLE b ADD COLUMN note TEXT;",
        "001_a.sql": "CREATE TABLE a (id INTEGER PRIMARY KEY);",
        "002_b.sql": "CREATE TABLE b (a_id INTEGER REFERENCES a (id));\nINSERT INTO a (id) VALUES (7);",
        "README.md": "not a migration",
    })
    assert db.pending(folder) == ["001_a.sql", "002_b.sql", "010_c.sql"]
    assert db.migrate(folder) == ["001_a.sql", "002_b.sql", "010_c.sql"]
    rows = schema_migrations()
    assert [(r["version"], r["name"]) for r in rows] == [(1, "001_a.sql"), (2, "002_b.sql"), (10, "010_c.sql")]
    assert all(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", r["applied_at"]) for r in rows)
    assert {"a", "b", "schema_migrations"} <= tables()
    assert db.pending(folder) == []


def test_migrating_twice_changes_nothing(tmp_path):
    folder = write_migrations(tmp_path / "migrations", {
        "001_a.sql": "CREATE TABLE a (id INTEGER PRIMARY KEY, name TEXT);\nINSERT INTO a (name) VALUES ('once');",
    })
    assert db.migrate(folder) == ["001_a.sql"]
    before = schema_migrations()
    assert db.migrate(folder) == []
    assert schema_migrations() == before
    assert db.connect().execute("SELECT count(*) AS n FROM a").fetchone() == {"n": 1}


def test_a_failing_migration_is_rolled_back_completely(tmp_path):
    folder = write_migrations(tmp_path / "migrations", {
        "001_good.sql": "CREATE TABLE good (x);",
        # several statements succeed before the last one fails: none of them may stay
        "002_bad.sql": "CREATE TABLE half (x);\nINSERT INTO half VALUES (1);\nINSERT INTO missing_table VALUES (1);",
        "003_after.sql": "CREATE TABLE after (x);",
    })
    with pytest.raises(sqlite3.OperationalError, match="missing_table"):
        db.migrate(folder)
    assert not db.connect().in_transaction
    assert "good" in tables()
    assert "half" not in tables() and "after" not in tables()
    assert [r["name"] for r in schema_migrations()] == ["001_good.sql"]
    assert db.pending(folder) == ["002_bad.sql", "003_after.sql"]

    (folder / "002_bad.sql").write_text("CREATE TABLE half (x);\nINSERT INTO half VALUES (1);")
    assert db.migrate(folder) == ["002_bad.sql", "003_after.sql"]
    assert {"good", "half", "after"} <= tables()


@pytest.mark.parametrize("sql", [
    "CREATE TABLE t (x);\nCOMMIT;",
    "CREATE TABLE t (x);\nCOMMIT;\nBEGIN;\nCREATE TABLE u (x);",
    "CREATE TABLE t (x);\nROLLBACK;\nCREATE TABLE u (x);",
    "BEGIN;\nCREATE TABLE t (x);",
])
def test_a_migration_may_not_control_the_transaction(tmp_path, sql):
    """BEGIN, COMMIT and ROLLBACK are refused before they run: nothing of the migration is saved."""
    folder = write_migrations(tmp_path / "migrations", {"001_a.sql": "CREATE TABLE a (x);", "002_commits.sql": sql})
    for _ in range(2):  # the next run fails the same clear way, not with "table t already exists"
        with pytest.raises(RuntimeError, match="002_commits.sql must not contain BEGIN, COMMIT or ROLLBACK"):
            db.migrate(folder)
        assert "t" not in tables() and "u" not in tables()
        assert [r["name"] for r in schema_migrations()] == ["001_a.sql"]
    (folder / "002_commits.sql").write_text("CREATE TABLE t (x);")
    assert db.migrate(folder) == ["002_commits.sql"]


AUTH = """
CREATE TABLE users (id TEXT PRIMARY KEY, email TEXT NOT NULL);
CREATE TABLE sessions (token TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE);
CREATE TABLE clips (id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users (id));
INSERT INTO users VALUES ('u1', 'a@x.ro'), ('u2', 'b@x.ro');
INSERT INTO sessions VALUES ('s1', 'u1'), ('s2', 'u2');
INSERT INTO clips VALUES ('c1', 'u1');
"""


def test_a_table_rebuild_keeps_the_rows_that_point_at_it(tmp_path):
    """SQLite's way to change a table (new table, copy, DROP, RENAME): the sessions (ON DELETE CASCADE) and the clips
    (no action) that point at users must neither be deleted nor block the DROP."""
    folder = write_migrations(tmp_path / "migrations", {"001_auth.sql": AUTH, "002_rebuild_users.sql": """
PRAGMA foreign_keys = OFF;  -- what SQLite's procedure says; ignored inside the migration's transaction
CREATE TABLE users_new (id TEXT PRIMARY KEY, email TEXT NOT NULL CHECK (email = lower(email)), terms TEXT);
INSERT INTO users_new (id, email) SELECT id, email FROM users;
DROP TABLE users;
ALTER TABLE users_new RENAME TO users;
"""})
    assert db.migrate(folder) == ["001_auth.sql", "002_rebuild_users.sql"]
    conn = db.connect()
    assert conn.execute("SELECT count(*) AS n FROM users").fetchone() == {"n": 2}
    assert conn.execute("SELECT token FROM sessions ORDER BY token").fetchall() == [{"token": "s1"}, {"token": "s2"}]
    assert conn.execute("SELECT id FROM clips").fetchall() == [{"id": "c1"}]
    assert conn.execute("PRAGMA foreign_keys").fetchone() == {"foreign_keys": 1}
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        conn.execute("INSERT INTO sessions VALUES ('s3', 'nobody')")


def test_a_migration_that_breaks_a_reference_is_rolled_back(tmp_path):
    folder = write_migrations(tmp_path / "migrations", {
        "001_auth.sql": AUTH,
        "002_drop_u1.sql": "CREATE TABLE extra (x);\nDELETE FROM users WHERE id = 'u1';",  # s1 and c1 point at u1
    })
    with pytest.raises(sqlite3.IntegrityError, match=r"002_drop_u1.sql leaves 2 broken reference\(s\): "
                                                     r"clips -> users, sessions -> users"):
        db.migrate(folder)
    conn = db.connect()
    assert conn.execute("SELECT id FROM users ORDER BY id").fetchall() == [{"id": "u1"}, {"id": "u2"}]
    assert "extra" not in tables()
    assert [r["name"] for r in schema_migrations()] == ["001_auth.sql"]
    assert conn.execute("PRAGMA foreign_keys").fetchone() == {"foreign_keys": 1}


@pytest.mark.parametrize("files, problem", [
    ({"1_short.sql": ""}, "is not named NNN_<name>.sql"),
    ({"001_a.sql": "", "001_b.sql": ""}, "share a number: 001_a.sql, 001_b.sql"),
])
def test_badly_named_migrations_are_refused(tmp_path, files, problem):
    folder = write_migrations(tmp_path / "migrations", files)
    with pytest.raises(ValueError, match=re.escape(problem)):
        db.migrate(folder)


def test_the_repo_migrations_folder_is_valid():
    """glow/migrations/ exists, and every file in it is named and numbered correctly."""
    assert db.MIGRATIONS.is_dir()
    db.migration_files()


def test_cli_migrate(tmp_path, monkeypatch, capsys):
    folder = write_migrations(tmp_path / "migrations", {"001_a.sql": "CREATE TABLE a (x);"})
    monkeypatch.setattr(db, "MIGRATIONS", folder)
    monkeypatch.setattr("sys.argv", ["glow.db", "migrate"])
    db.main()
    db.main()
    assert capsys.readouterr().out.splitlines() == [f"{db.path()}: applied 001_a.sql",
                                                    f"{db.path()}: up to date, nothing to apply"]


@pytest.mark.usefixtures("db")   # migrated: once glow/migrations/ has files, an empty database is behind
def test_doctor_database_ok():
    check = doctor.database_check()
    assert (check.name, check.status) == ("database", "OK")
    assert str(db.path()) in check.detail


def test_doctor_reports_pending_migrations_without_applying_them(tmp_path, monkeypatch):
    folder = write_migrations(tmp_path / "migrations", {"001_a.sql": "CREATE TABLE a (x);"})
    monkeypatch.setattr(db, "MIGRATIONS", folder)
    check = doctor.database_check()
    assert check.status == "ERROR"
    assert check.detail == "1 migration(s) not applied: 001_a.sql"
    assert "python -m glow.db migrate" in check.fix
    assert db.pending() == ["001_a.sql"] and "a" not in tables()


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write anywhere")
def test_doctor_reports_a_database_it_cannot_write(tmp_path, monkeypatch):
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o555)
    monkeypatch.setenv("GLOW_DB", str(locked / "glow.sqlite3"))
    try:
        check = doctor.database_check()
    finally:
        locked.chmod(0o755)
    assert check.status == "ERROR"
    assert "unable to open database file" in check.detail
    assert "GLOW_DB" in check.fix


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write anywhere")
def test_doctor_reports_a_read_only_database_file():
    with closing(sqlite3.connect(db.path())) as setup:
        setup.execute("PRAGMA journal_mode = WAL")
        setup.execute("CREATE TABLE t (x)")
    db.path().chmod(0o444)
    check = doctor.database_check()
    assert check.status == "ERROR"
    assert "attempt to write a readonly database" in check.detail


def test_doctor_does_not_wait_for_a_busy_database():
    """Someone else's write that lasts: the check answers at once with a WARN, from a new thread's new connection too."""
    db.migrate()
    with closing(sqlite3.connect(db.path(), isolation_level=None)) as writer:
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("CREATE TABLE long_write (x)")
        result = {}

        def check():
            start = time.monotonic()
            result["check"] = doctor.database_check()
            result["seconds"] = time.monotonic() - start
            db.close()

        thread = threading.Thread(target=check)
        thread.start()
        thread.join()
        writer.execute("ROLLBACK")
    assert result["seconds"] < 1
    assert result["check"].status == "WARN" and "busy" in result["check"].detail
    assert doctor.database_check().status == "OK"
    assert db.connect().execute("PRAGMA busy_timeout").fetchone() == {"timeout": 5000}  # restored after the check


def test_pending_migrations_are_an_error_on_the_command_line_and_a_warn_for_health(tmp_path, monkeypatch, capsys):
    folder = write_migrations(tmp_path / "migrations", {"001_a.sql": "CREATE TABLE a (x);"})
    monkeypatch.setattr(db, "MIGRATIONS", folder)
    health = {c.name: c for c in doctor.run_checks()}  # what /health returns
    assert health["database"].status == "WARN" and "001_a.sql" in health["database"].detail

    monkeypatch.setattr("sys.argv", ["glow.doctor"])
    with pytest.raises(SystemExit) as exit_code:
        doctor.main()
    assert exit_code.value.code == 1
    assert "ERROR  database" in capsys.readouterr().out
    assert db.pending() == ["001_a.sql"]
