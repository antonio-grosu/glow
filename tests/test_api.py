"""The API answers, reports the same checks as `python -m glow.doctor`, and brings the database up to date at startup."""
from fastapi.testclient import TestClient

from glow import db
from glow.api import app


def test_health():
    with TestClient(app) as client:  # runs the startup (migrations) as in production
        r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    names = {c["name"] for c in body["checks"]}
    assert {"python", "ffmpeg", "ffmpeg features", "caption font", "footage", "runs/ writable", "database"} <= names
    assert body["ok"] is True


def test_startup_applies_the_migrations(tmp_path, monkeypatch):
    folder = tmp_path / "migrations"
    folder.mkdir()
    (folder / "001_test.sql").write_text("CREATE TABLE startup_test (x);")
    monkeypatch.setattr(db, "MIGRATIONS", folder)
    assert not db.path().exists()
    with TestClient(app):
        pass
    assert db.path().exists()
    assert db.pending() == []
    assert db.connect().execute("SELECT name FROM schema_migrations").fetchall() == [{"name": "001_test.sql"}]


def test_health_stays_ok_with_a_migration_added_after_startup(tmp_path, monkeypatch):
    """The web app reads `ok: false` as "backend unreachable": a pending migration is reported, as a WARN."""
    folder = tmp_path / "migrations"
    folder.mkdir()
    monkeypatch.setattr(db, "MIGRATIONS", folder)
    with TestClient(app) as client:
        (folder / "001_late.sql").write_text("CREATE TABLE late (x);")
        body = client.get("/health").json()
    database = next(c for c in body["checks"] if c["name"] == "database")
    assert body["ok"] is True
    assert database["status"] == "WARN" and database["detail"] == "1 migration(s) not applied: 001_late.sql"
    assert "python -m glow.db migrate" in database["fix"]
