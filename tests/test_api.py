"""The API answers and reports the same checks as `python -m glow.doctor`."""
from fastapi.testclient import TestClient

from glow.api import app


def test_health():
    r = TestClient(app).get("/health")
    assert r.status_code == 200
    body = r.json()
    names = {c["name"] for c in body["checks"]}
    assert {"python", "ffmpeg", "ffmpeg features", "caption font", "footage", "runs/ writable"} <= names
    assert body["ok"] is True
