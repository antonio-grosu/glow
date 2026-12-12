"""The API answers, reports the same checks as `python -m glow.doctor`, and brings the database up to date at startup.
BE-04: every run is a clip owned by its user, kept in the database, limited to 3 in progress, retried and queued again
after a restart."""
import json
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from glow import api, clips, clips_api, db, festivals, orchestrator
from glow.api import app
from tests.conftest import sign_up_fan
from tests.test_upload_event import make_clip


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


# --------------------------------------------------------------- BE-04: runs are clips owned by their user
EVENT_STEP = {"step": "event", "state": "done", "line": "Beach, Please! · Main Stage · Noaptea 4 (simulat)"}


@pytest.fixture
def owned(tmp_path, monkeypatch):
    """The API with a ready test event, uploads in this test's folder and a signed-in fan; queued clips are recorded in
    owned.queued (their ids), not processed."""
    events_for = festivals.events_for
    monkeypatch.setattr(festivals, "events_for", lambda f: [replace(e, reference="ready") for e in events_for(f)])
    monkeypatch.setattr(api, "RUNS_DIR", tmp_path / "web")
    queued = []
    monkeypatch.setattr(api, "queue", queued.append)
    with TestClient(app) as client:
        sign_up_fan(client)
        client.queued = queued
        client.video = make_clip(tmp_path / "clip.mp4")
        yield client


def upload(client):
    return client.post("/api/runs", params={"name": "clip.mp4", "festival": "beachplease"}, content=client.video)


def fake_orchestrator(files: dict | None = None, error: Exception | None = None):
    """Stands in for the agents: one step, then the report (or the error); writes `files` into the run's folder."""
    def run(clip, run_dir, on_step, **kwargs):
        on_step({"step": "sync", "state": "started"})
        if error:
            raise error
        for name, content in (files or {}).items():
            (run_dir / name).write_text(json.dumps(content))
        return {"ok": True, "problems": [], "checks": [{"name": "loudness", "ok": True}], "seconds": {"total": 0.1}}
    return run


def sse_events(text: str) -> list[dict]:
    return [json.loads(line[len("data: "):]) for line in text.splitlines() if line.startswith("data: ")]


def test_upload_needs_sign_in_and_stores_nothing_without_it(owned):
    owned.post("/api/auth/logout")
    r = upload(owned)
    assert (r.status_code, r.json()["code"]) == (401, "not_signed_in")
    assert not api.RUNS_DIR.exists()
    assert db.connect().execute("SELECT count(*) AS n FROM clips").fetchone()["n"] == 0


def test_an_upload_is_a_queued_clip_of_its_user(owned):
    user = owned.get("/api/me").json()["user"]
    body = upload(owned).json()
    row = db.connect().execute("SELECT * FROM clips").fetchone()
    assert owned.queued == [body["id"]]
    assert {k: row[k] for k in ("id", "user_id", "kind", "original_name", "festival", "event_id", "recorded_at",
                                "recorded_at_source", "status", "ok", "started_at")} == \
        {"id": body["id"], "user_id": user["id"], "kind": "solo", "original_name": "clip.mp4", "festival": "beachplease",
         "event_id": "beachplease-2026-n4-main", "recorded_at": None, "recorded_at_source": None, "status": "queued",
         "ok": None, "started_at": None}
    assert (Path(row["run_dir"]) / "upload" / "clip.mp4").read_bytes() == owned.video
    assert json.loads(row["context"]) == {k: v for k, v in body.items() if k != "id"}
    assert json.loads(row["events"]) == [EVENT_STEP]


def test_process_stores_every_event_and_the_results(owned, monkeypatch):
    files = {"edit.edl.json": {"metrics": {"duration_s": 16.6}},
             "sync.json": {"status": "ok", "artist": "Yeat", "song": "FE!N", "section": "chorus", "confidence": 0.9},
             "hook.json": {"caption": {"text": "POV: drop-ul la Yeat"}}}
    monkeypatch.setattr(orchestrator, "run", fake_orchestrator(files))
    clip_id = upload(owned).json()["id"]
    api.process(clip_id)
    clip = clips.get(clip_id)
    assert (clip["status"], clip["ok"], clip["problems"], clip["failed_checks"]) == ("finished", True, [], [])
    assert (clip["duration_s"], clip["hook_caption"]) == (16.6, "POV: drop-ul la Yeat")
    assert clip["sync"] == {"status": "ok", "artist": "Yeat", "song": "FE!N", "section": "chorus"}
    assert clip["started_at"] and clip["finished_at"]
    assert clip["events"] == [EVENT_STEP, {"step": "sync", "state": "started"},
                              {"state": "finished", "ok": True, "problems": [], "failed_checks": [],
                               "seconds": {"total": 0.1}}]
    assert sse_events(owned.get(f"/api/runs/{clip_id}/events").text) == clip["events"]


def test_a_crash_in_the_agents_fails_the_clip(owned, monkeypatch):
    monkeypatch.setattr(orchestrator, "run", fake_orchestrator(error=RuntimeError("no sound")))
    clip_id = upload(owned).json()["id"]
    api.process(clip_id)
    clip = clips.get(clip_id)
    assert (clip["status"], clip["error"]) == ("failed", "RuntimeError: no sound")
    assert clip["events"][-1] == {"state": "failed", "error": "RuntimeError: no sound"}
    assert sse_events(owned.get(f"/api/runs/{clip_id}/events").text)[-1]["state"] == "failed"


def test_another_users_run_is_not_found(owned, monkeypatch):
    monkeypatch.setattr(orchestrator, "run", fake_orchestrator({"glow.json": {}}))
    clip_id = upload(owned).json()["id"]
    api.process(clip_id)
    assert owned.get(f"/api/runs/{clip_id}/files/glow.json").status_code == 200
    sign_up_fan(owned, "bogdan@yahoo.com")
    for method, url in (("GET", f"/api/runs/{clip_id}/events"), ("GET", f"/api/runs/{clip_id}/files/glow.json"),
                        ("POST", f"/api/runs/{clip_id}/retry")):
        r = owned.request(method, url)
        assert (r.status_code, r.json()) == (404, {"detail": f"no run '{clip_id}'", "code": "not_found"})
    owned.post("/api/auth/logout")
    assert owned.get(f"/api/runs/{clip_id}/events").json()["code"] == "not_signed_in"


def test_a_fourth_clip_in_progress_is_429_before_it_is_stored(owned, monkeypatch):
    ids = [upload(owned).json()["id"] for _ in range(3)]
    r = upload(owned)
    assert (r.status_code, r.json()["code"]) == (429, "too_many_in_progress")
    assert sorted(path.name for path in api.RUNS_DIR.iterdir()) == sorted(ids)

    monkeypatch.setattr(orchestrator, "run", fake_orchestrator())
    api.process(ids[0])
    assert upload(owned).status_code == 201
    sign_up_fan(owned, "bogdan@yahoo.com")
    assert upload(owned).status_code == 201


def test_the_limit_holds_when_the_check_before_the_upload_is_passed(owned, monkeypatch):
    """Uploads read in parallel all pass the early check: the one that would be the fourth is refused when saved."""
    monkeypatch.setattr(clips, "check_room", lambda user_id: None)
    for _ in range(3):
        upload(owned)
    r = upload(owned)
    assert (r.status_code, r.json()["code"]) == (429, "too_many_in_progress")
    assert len(list(api.RUNS_DIR.iterdir())) == 3


def test_retry_queues_a_failed_clip_again_from_the_same_upload(owned, monkeypatch):
    monkeypatch.setattr(orchestrator, "run", fake_orchestrator(error=RuntimeError("no sound")))
    clip_id = upload(owned).json()["id"]
    api.process(clip_id)

    r = owned.post(f"/api/runs/{clip_id}/retry")
    assert (r.status_code, r.json()) == (202, {"id": clip_id})
    assert owned.queued == [clip_id, clip_id]
    clip = clips.get(clip_id)
    assert (clip["status"], clip["error"], clip["finished_at"], clip["events"]) == ("queued", None, None, [EVENT_STEP])

    monkeypatch.setattr(orchestrator, "run", fake_orchestrator())
    api.process(clip_id)
    assert clips.get(clip_id)["status"] == "finished"
    r = owned.post(f"/api/runs/{clip_id}/retry")
    assert (r.status_code, r.json()["code"]) == (409, "not_failed")


def test_a_restart_queues_the_unfinished_clips_again_oldest_first(owned, monkeypatch):
    monkeypatch.setattr(orchestrator, "run", fake_orchestrator())
    finished, processing, queued = (upload(owned).json()["id"] for _ in range(3))
    api.process(finished)
    clips.start(processing)
    clips.append_event(processing, {"step": "sync", "state": "started"})
    db.connect().execute("UPDATE clips SET created_at = '2026-01-01T00:00:00Z' WHERE id = ?", (queued,))
    owned.queued.clear()

    with TestClient(app):
        pass
    assert owned.queued == [queued, processing]
    for clip_id in (processing, queued):
        clip = clips.get(clip_id)
        assert (clip["status"], clip["started_at"], clip["events"]) == ("queued", None, [EVENT_STEP])
    assert clips.get(finished)["status"] == "finished"

    api.process(processing)
    assert sse_events(owned.get(f"/api/runs/{processing}/events").text)[-1]["state"] == "finished"


# --------------------------------------------------------------- BE-05: list, detail and download my clips
HOOK_JSON = {"hook": {"in_s": 0.4}, "moment": {"t": 0.5}, "caption": {"text": "POV: drop-ul la Yeat"}}


def finished_clip(client, monkeypatch, files: dict | None = None) -> str:
    """Upload a clip and run it through the stand-in agents; `files` land in its run folder (final.mp4 as bytes)."""
    monkeypatch.setattr(orchestrator, "run", fake_orchestrator({k: v for k, v in (files or {}).items()
                                                                 if not isinstance(v, bytes)}))
    clip_id = upload(client).json()["id"]
    run_dir = Path(clips.get(clip_id)["run_dir"])
    for name, content in (files or {}).items():
        if isinstance(content, bytes):
            (run_dir / name).write_bytes(content)
    api.process(clip_id)
    return clip_id


def test_the_list_is_mine_newest_first_and_paged(owned, monkeypatch):
    ids = [finished_clip(owned, monkeypatch) for _ in range(5)]
    for i, clip_id in enumerate(ids):
        db.connect().execute("UPDATE clips SET created_at = ? WHERE id = ?", (f"2026-07-1{i}T00:00:00Z", clip_id))
    sign_up_fan(owned, "bogdan@yahoo.com")
    other = finished_clip(owned, monkeypatch)
    assert [c["id"] for c in owned.get("/api/clips").json()["clips"]] == [other]
    owned.post("/api/auth/login", json={"email": "ana.popescu@gmail.com", "password": "Costinesti-2026 drop"})

    seen, cursor = [], None
    while True:
        body = owned.get("/api/clips", params={"limit": 2, **({"before": cursor} if cursor else {})}).json()
        seen.append([c["id"] for c in body["clips"]])
        cursor = body["next"]
        if cursor is None:
            break
    assert seen == [ids[4:2:-1], ids[2:0:-1], ids[:1]]
    assert owned.get("/api/clips", params={"before": other}).json() == {"clips": [], "next": None}
    for limit in (0, 51):
        r = owned.get("/api/clips", params={"limit": limit})
        assert (r.status_code, r.json()["code"]) == (400, "invalid_request")
    owned.post("/api/auth/logout")
    assert owned.get("/api/clips").json()["code"] == "not_signed_in"


def test_a_finished_clips_summary_and_detail(owned, monkeypatch):
    files = {"final.mp4": b"the edit", "hook.json": HOOK_JSON, "edit.edl.json": {"metrics": {"duration_s": 16.6}},
             "sync.json": {"status": "ok", "artist": "Yeat", "song": "Talk", "section": "chorus"},
             "glow.json": {"lines": ["SYNC: Talk, chorus"], "seconds": {"total": 14.8}}}
    clip_id = finished_clip(owned, monkeypatch, files)
    [listed] = owned.get("/api/clips").json()["clips"]
    detail = owned.get(f"/api/clips/{clip_id}").json()
    clip = clips.get(clip_id)
    assert listed == {
        "id": clip_id, "kind": "solo", "original_name": "clip.mp4", "festival": "beachplease",
        "event": {"id": "beachplease-2026-n4-main", "name": "Beach, Please! 2026 (test mini-event)",
                  "stage": "Main Stage", "night": "Noaptea 4", "simulated": True},
        "recorded_at": None, "status": "finished", "ok": True, "error": None, "created_at": clip["created_at"],
        "finished_at": clip["finished_at"], "duration_s": 16.6,
        "sync": {"status": "ok", "artist": "Yeat", "song": "Talk", "section": "chorus"},
        "caption": "POV: drop-ul la Yeat", "poster_url": f"/api/clips/{clip_id}/poster.jpg",
        "before_url": f"/api/clips/{clip_id}/original", "after_url": f"/api/runs/{clip_id}/files/final.mp4",
        "download_url": f"/api/clips/{clip_id}/download", "posts": []}
    assert detail == {**listed, "lines": ["SYNC: Talk, chorus"], "problems": [], "failed_checks": [],
                      "seconds": {"total": 14.8}}


def test_a_queued_clip_has_no_edit_yet(owned):
    clip_id = upload(owned).json()["id"]
    [listed] = owned.get("/api/clips").json()["clips"]
    assert (listed["status"], listed["poster_url"], listed["after_url"], listed["download_url"]) == \
        ("queued", None, None, None)
    r = owned.get(f"/api/clips/{clip_id}/download")
    assert (r.status_code, r.json()["code"]) == (409, "not_finished")
    r = owned.get(f"/api/clips/{clip_id}/poster.jpg")
    assert (r.status_code, r.json()["code"]) == (404, "not_found")
    assert owned.get(f"/api/clips/{clip_id}").json()["lines"] == []


def test_download_has_a_readable_name(owned, monkeypatch):
    clip_id = finished_clip(owned, monkeypatch, {"final.mp4": b"the edit"})
    db.connect().execute("UPDATE clips SET recorded_at = '2026-07-09T21:41:00Z' WHERE id = ?", (clip_id,))
    r = owned.get(f"/api/clips/{clip_id}/download")
    assert r.status_code == 200 and r.content == b"the edit"
    assert r.headers["content-type"] == "video/mp4"
    assert r.headers["content-disposition"] == 'attachment; filename="GLOW_BeachPlease_2026-07-10_0041.mp4"'


def test_the_download_name_without_a_recording_time_and_with_diacritics():
    clip = {"festival": "zilelemarii", "recorded_at": None, "created_at": "2026-08-20T19:05:00Z"}
    assert clips_api.download_name(clip) == "GLOW_ZileleMarii_2026-08-20_2205.mp4"


def test_a_finished_clip_without_an_edit_has_no_download(owned, monkeypatch):
    clip_id = finished_clip(owned, monkeypatch)
    r = owned.get(f"/api/clips/{clip_id}/download")
    assert (r.status_code, r.json()["code"]) == (404, "not_found")


def test_the_original_answers_range_requests(owned):
    clip_id = upload(owned).json()["id"]
    whole = owned.get(f"/api/clips/{clip_id}/original")
    assert whole.status_code == 200 and whole.content == owned.video
    part = owned.get(f"/api/clips/{clip_id}/original", headers={"Range": "bytes=100-199"})
    assert part.status_code == 206 and part.content == owned.video[100:200]
    assert part.headers["content-range"] == f"bytes 100-199/{len(owned.video)}"


def test_the_poster_is_the_hook_moment_else_the_frame_at_1_s(owned, monkeypatch):
    calls = []
    monkeypatch.setattr(api, "write_frame", lambda video, t, out, width: calls.append((video.name, t, width)))
    finished_clip(owned, monkeypatch, {"hook.json": HOOK_JSON})
    finished_clip(owned, monkeypatch, {"hook.json": {"hook": None}})
    assert calls == [("clip.mp4", 0.5, 540), ("clip.mp4", 1.0, 540)]


def test_the_poster_is_a_jpeg_written_when_the_run_finishes(owned, monkeypatch):
    clip_id = finished_clip(owned, monkeypatch, {"hook.json": HOOK_JSON})
    r = owned.get(f"/api/clips/{clip_id}/poster.jpg")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert r.content[:3] == b"\xff\xd8\xff"


def test_a_poster_that_cannot_be_made_does_not_fail_the_clip(owned, monkeypatch, caplog):
    clip_id = finished_clip(owned, monkeypatch, {"hook.json": {"hook": {"in_s": 0.0}, "moment": {"t": 99.0}}})
    assert clips.get(clip_id)["status"] == "finished"
    assert owned.get("/api/clips").json()["clips"][0]["poster_url"] is None
    assert "no poster" in caplog.text


def test_another_users_clip_is_not_found(owned, monkeypatch):
    clip_id = finished_clip(owned, monkeypatch, {"final.mp4": b"the edit", "hook.json": HOOK_JSON})
    sign_up_fan(owned, "bogdan@yahoo.com")
    for path in ("", "/download", "/original", "/poster.jpg"):
        r = owned.get(f"/api/clips/{clip_id}{path}")
        assert (r.status_code, r.json()) == (404, {"detail": f"no clip '{clip_id}'", "code": "not_found"})
