"""Every API error answers {"detail": "<plain-language message>", "code": "<snake_case>"} (glow/errors.py).

The upload errors are produced by real requests to the API; the detail texts are the ones the web app already shows.
"""
import subprocess

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from glow import api
from glow.errors import ApiError, install


@pytest.fixture
def client(tmp_path, monkeypatch):
    """The API, started as in production (migrations included), keeping its uploads in this test's folder."""
    monkeypatch.setattr(api, "RUNS_DIR", tmp_path / "web")
    with TestClient(api.app) as c:
        yield c


def upload(client, name: str, body: bytes):
    return client.post("/api/runs", params={"name": name}, content=body)


def test_bad_type(client):
    r = upload(client, "clip.txt", b"hello")
    assert r.status_code == 400
    assert r.json() == {"detail": "GLOW takes .m4v, .mov, .mp4 videos, not 'clip.txt'", "code": "bad_type"}


def test_empty_upload(client):
    r = upload(client, "clip.mp4", b"")
    assert r.status_code == 400
    assert r.json() == {"detail": "the upload is empty", "code": "empty_upload"}


def test_unreadable_video(client):
    r = upload(client, "clip.mp4", b"this is not a video")
    assert r.status_code == 400
    assert r.json() == {"detail": "the file is not a video GLOW can read", "code": "unreadable_video"}


def test_needs_audio_and_video(client, tmp_path):
    silent = tmp_path / "silent.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=duration=1:size=64x64:rate=10",
                    "-pix_fmt", "yuv420p", str(silent)], check=True)
    r = upload(client, "silent.mp4", silent.read_bytes())
    assert r.status_code == 400
    assert r.json() == {"detail": "the clip needs both picture and sound: SYNC finds the moment from the sound",
                        "code": "needs_audio_and_video"}


def test_too_large(client, monkeypatch):
    monkeypatch.setattr(api, "MAX_UPLOAD_BYTES", 1024 ** 2)
    r = upload(client, "clip.mp4", b"x" * (1024 ** 2 + 1))
    assert r.status_code == 413
    assert r.json() == {"detail": "the clip is larger than 1 MB", "code": "too_large"}


def test_failed_uploads_leave_no_files(client, tmp_path):
    upload(client, "clip.mp4", b"this is not a video")
    assert list((tmp_path / "web").iterdir()) == []


def test_not_found(client, tmp_path, monkeypatch):
    for url in ("/api/runs/nope/events", "/api/runs/nope/files/final.mp4"):
        r = client.get(url)
        assert r.status_code == 404
        assert r.json() == {"detail": "no run 'nope' (runs are forgotten when the server restarts)",
                            "code": "not_found"}

    monkeypatch.setitem(api.runs, "r1", api.Run(id="r1", dir=tmp_path, clip=tmp_path / "clip.mp4"))
    r = client.get("/api/runs/r1/files/final.mp4")
    assert r.status_code == 404
    assert r.json() == {"detail": "run 'r1' has no file 'final.mp4' (yet)", "code": "not_found"}


@pytest.fixture
def small_app():
    """A tiny app with GLOW's error handler, for the parts of ApiError the GLOW endpoints do not use yet."""
    app = FastAPI()
    install(app)

    @app.get("/weak")
    def weak():
        raise ApiError(400, "weak_password", "the password is too short", reason="too_short")

    @app.get("/slow-down")
    def slow_down():
        raise ApiError(429, "too_many_attempts", "too many attempts", retry_after_s=120, headers={"Retry-After": "120"})

    @app.get("/sneaky")
    def sneaky():
        error = ApiError(400, "bad_type", "the real text")
        error.extra.update(detail="other text", code="other_code")
        raise error

    return TestClient(app)


def test_extra_fields_go_in_the_body(small_app):
    r = small_app.get("/weak")
    assert r.status_code == 400
    assert r.json() == {"detail": "the password is too short", "code": "weak_password", "reason": "too_short"}


def test_headers_go_with_the_response(small_app):
    r = small_app.get("/slow-down")
    assert r.status_code == 429
    assert r.headers["Retry-After"] == "120"
    assert r.json() == {"detail": "too many attempts", "code": "too_many_attempts", "retry_after_s": 120}


def test_extra_fields_never_replace_detail_or_code(small_app):
    with pytest.raises(TypeError):
        ApiError(400, "bad_type", "text", code="other")
    assert small_app.get("/sneaky").json() == {"detail": "the real text", "code": "bad_type"}


@pytest.mark.parametrize("code", ["BadType", "bad-type", "bad type", ""])
def test_codes_are_snake_case(code):
    with pytest.raises(ValueError, match="snake_case"):
        ApiError(400, code, "text")
