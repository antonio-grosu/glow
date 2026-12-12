"""Shared test setup. Tests that need video files are skipped (with the reason) when footage/ is empty."""
import copy
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DEMO_EDL = ROOT / "demo" / "fan_01.edl.json"
HAVE_FOOTAGE = (ROOT / "footage" / "fans" / "fan_01.mp4").exists() and (ROOT / "footage" / "official" / "drone.mp4").exists()

needs_footage = pytest.mark.skipif(
    not HAVE_FOOTAGE,
    reason="no test footage: run `docker compose run --rm glow python scripts/use_synthetic_footage.py` (see README.md)",
)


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
