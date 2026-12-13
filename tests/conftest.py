"""Shared test setup. Tests that need video files are skipped (with the reason) when footage/ is empty.
Every test gets its own empty database file (GLOW_DB), so no test touches runs/glow.sqlite3."""
import copy
import json
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DEMO_EDL = ROOT / "demo" / "fan_01.edl.json"
HAVE_FOOTAGE = (ROOT / "footage" / "fans" / "fan_01.mp4").exists() and (ROOT / "footage" / "official" / "drone.mp4").exists()

needs_footage = pytest.mark.skipif(
    not HAVE_FOOTAGE,
    reason="no test footage: run `docker compose run --rm glow python scripts/use_synthetic_footage.py` (see README.md)",
)


# Switches docker-compose.yml (or a server's env file) may set for the demo. Every test starts without them, so the
# suite gives the same answers in any container; a test that needs one sets it itself.
DEMO_SWITCHES = ("GLOW_STATS_SIMULATED", "GLOW_TIKTOK_DEMO", "GLOW_DEMO_NO_REFERENCE",
                 "TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET", "GLOW_SECRET", "ANTHROPIC_API_KEY", "GLOW_PLAN_TIMEOUT_S")


def pytest_configure(config):
    """Remove DEMO_SWITCHES for the whole session too: module- and session-scoped fixtures run before the function
    fixture below, and with ANTHROPIC_API_KEY they would call Claude for real (tests/test_choir.py's stand-in)."""
    for name in DEMO_SWITCHES:
        os.environ.pop(name, None)


@pytest.fixture(autouse=True)
def without_demo_switches(monkeypatch):
    """Remove DEMO_SWITCHES from the environment for this test."""
    for name in DEMO_SWITCHES:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def temp_database(tmp_path, monkeypatch):
    """Point GLOW_DB at a fresh file in this test's temporary folder; close this thread's connections afterwards."""
    from glow import db as database

    monkeypatch.setenv("GLOW_DB", str(tmp_path / "glow.sqlite3"))
    yield
    database.close()


@pytest.fixture
def db(temp_database):
    """A connection to this test's database, with every migration in glow/migrations/ applied."""
    from glow import db as database

    database.migrate()
    return database.connect()


def sign_up_fan(client, email: str = "ana.popescu@gmail.com") -> dict:
    """Sign a new fan up on this client, the current terms accepted; the client keeps the session. Returns the User."""
    from glow import terms

    r = client.post("/api/auth/signup", json={"email": email, "password": "Costinesti-2026 drop",
                                              "terms_version": terms.current().version})
    assert r.status_code == 201, r.text
    return r.json()["user"]


@pytest.fixture
def demo_edl() -> dict:
    """A fresh copy of the hand-written demo EDL (tests may change it)."""
    return copy.deepcopy(json.loads(DEMO_EDL.read_text()))


@pytest.fixture(scope="session")
def demo_render(tmp_path_factory):
    """Render the demo EDL once per test session; returns (edl dict, path of the mp4, render report)."""
    if not HAVE_FOOTAGE:
        pytest.skip("no test footage")
    from glow.render import render

    edl = json.loads(DEMO_EDL.read_text())
    out = tmp_path_factory.mktemp("demo") / "final.mp4"
    report = render(edl, out)
    return edl, out, report


FANS = [f"fan_0{i}" for i in range(1, 7)]


@pytest.fixture(scope="session")
def pow_runs(tmp_path_factory):
    """SYNC + SENT + POW once per test phone (shared by test_pow and test_hook): {fan: (sync, sent, pow result)}."""
    if not HAVE_FOOTAGE:
        pytest.skip("no test footage")
    from glow.agents import pow as POW
    from glow.agents import sent as SENT
    from glow.agents import sync as SYNC

    out = {}
    for fan in FANS:
        d = tmp_path_factory.mktemp(fan)
        clip = ROOT / "footage" / "fans" / f"{fan}.mp4"
        sync = SYNC.run(clip, run_dir=d, plot=False)
        sent = SENT.run(clip, sync=sync, run_dir=d, plot=False)
        out[fan] = (sync, sent, POW.run(clip, sync=sync, sent=sent, run_dir=d, plot=False))
    return out
