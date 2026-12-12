"""Every API error answers {"detail": "<plain-language message>", "code": "<snake_case>"} (glow/errors.py).

The upload errors are produced by real requests to the API; the detail texts are the ones the web app already shows.
"""
import logging
import subprocess

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException as StarletteHTTPException

from glow import api
from glow.errors import ApiError, install
from tests.conftest import sign_up_fan


@pytest.fixture
def client(tmp_path, monkeypatch):
    """The API, started as in production (migrations included), keeping its uploads in this test's folder, with a
    signed-in fan."""
    monkeypatch.setattr(api, "RUNS_DIR", tmp_path / "web")
    # An upload is refused (409 no_reference) before its body is read unless its event has a ready reference, which
    # needs the test footage: give the test event one, so these tests reach the checks of the body (glow/festivals.py).
    from dataclasses import replace

    from glow import festivals
    events_for = festivals.events_for
    monkeypatch.setattr(festivals, "events_for", lambda f: [replace(e, reference="ready") for e in events_for(f)])
    with TestClient(api.app) as c:
        sign_up_fan(c)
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
        assert r.json() == {"detail": "no run 'nope'", "code": "not_found"}

    monkeypatch.setattr(api, "queue", lambda clip_id: None)
    clip = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=duration=1:size=64x64:rate=10",
                    "-f", "lavfi", "-i", "sine=duration=1", "-pix_fmt", "yuv420p", "-shortest", str(clip)], check=True)
    run_id = upload(client, "clip.mp4", clip.read_bytes()).json()["id"]
    r = client.get(f"/api/runs/{run_id}/files/final.mp4")
    assert r.status_code == 404
    assert r.json() == {"detail": f"run '{run_id}' has no file 'final.mp4' (yet)", "code": "not_found"}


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

    @app.get("/teapot")
    def teapot():
        raise HTTPException(418, "short and stout")

    @app.get("/down")
    def down():
        raise StarletteHTTPException(503)

    @app.get("/count")
    def count(n: int):
        return {"n": n}

    @app.get("/bug")
    def bug():
        return 1 / 0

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


def test_a_request_fastapi_cannot_read_is_400_invalid_request(client, small_app):
    r = client.post("/api/runs", content=b"x")  # no ?name=
    assert r.status_code == 400
    assert r.json() == {"detail": "query.name: Field required", "code": "invalid_request"}
    r = small_app.get("/count", params={"n": "many"})
    assert r.status_code == 400
    assert r.json() == {"detail": "query.n: Input should be a valid integer, unable to parse string as an integer",
                        "code": "invalid_request"}


def test_an_unknown_route_is_not_found(client):
    r = client.get("/api/nothing")
    assert r.status_code == 404
    assert r.json() == {"detail": "Not Found", "code": "not_found"}


def test_a_wrong_method_is_method_not_allowed(client):
    r = client.delete("/health")
    assert r.status_code == 405
    assert r.json() == {"detail": "Method Not Allowed", "code": "method_not_allowed"}
    assert r.headers["Allow"] == "GET"


def test_other_http_errors_get_their_code_from_the_status(small_app):
    r = small_app.get("/teapot")
    assert (r.status_code, r.json()) == (418, {"detail": "short and stout", "code": "i_m_a_teapot"})
    r = small_app.get("/down")
    assert (r.status_code, r.json()) == (503, {"detail": "Service Unavailable", "code": "service_unavailable"})


def test_a_bug_is_500_internal_error_and_its_traceback_is_logged(small_app, caplog):
    client = TestClient(small_app.app, raise_server_exceptions=False)
    with caplog.at_level(logging.ERROR, logger="glow.errors"):
        r = client.get("/bug")
    assert r.status_code == 500
    assert r.headers["content-type"] == "application/json"
    assert r.json() == {"detail": "something went wrong on the GLOW server", "code": "internal_error"}
    [record] = [rec for rec in caplog.records if rec.name == "glow.errors"]
    assert record.getMessage() == "unhandled error in GET /bug"
    assert record.exc_info[0] is ZeroDivisionError
