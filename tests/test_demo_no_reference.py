"""DEMO fallback GLOW_DEMO_NO_REFERENCE (glow/festivals.py): with no reference recording, an upload is accepted and
edited from the fan's own footage only. Without the switch: 409 no_reference, as before. The pipeline itself must
finish on a server with no footage at all (no metadata.json, no reference, no official cameras)."""
import json
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from glow import api, clips, db, festivals, orchestrator
from glow.agents import hook as HOOK
from glow.agents import pow as POW
from glow.agents import sync as SYNC
from glow.api import app
from glow.media import probe
from tests.conftest import sign_up_fan
from tests.test_upload_event import make_clip

DEMO_STEP = {"step": "event", "state": "done",
             "line": "Beach, Please! · DEMO: no official recording yet, the edit uses your footage only"}


@pytest.fixture
def no_reference(tmp_path, monkeypatch):
    """The API where the test event's reference is not ready (as on a server without the footage), uploads in this
    test's folder and a signed-in fan; queued clips are recorded in client.queued, not processed."""
    events_for = festivals.events_for
    monkeypatch.setattr(festivals, "events_for", lambda f: [replace(e, reference="none") for e in events_for(f)])
    monkeypatch.setattr(api, "RUNS_DIR", tmp_path / "web")
    queued = []
    monkeypatch.setattr(api, "queue", queued.append)
    with TestClient(app) as client:
        sign_up_fan(client)
        client.queued = queued
        client.video = make_clip(tmp_path / "clip.mp4")
        yield client


def upload(client, **params):
    return client.post("/api/runs", params={"name": "clip.mp4", "festival": "beachplease", **params},
                       content=client.video)


def test_without_the_switch_no_reference_is_still_409_and_stores_nothing(no_reference):
    r = upload(no_reference)
    assert (r.status_code, r.json()["code"]) == (409, "no_reference")
    assert not api.RUNS_DIR.exists() and no_reference.queued == []
    assert db.connect().execute("SELECT count(*) AS n FROM clips").fetchone()["n"] == 0


@pytest.mark.parametrize("value", ["0", ""])
def test_only_1_turns_the_switch_on(no_reference, monkeypatch, value):
    monkeypatch.setenv("GLOW_DEMO_NO_REFERENCE", value)
    assert upload(no_reference).status_code == 409


def test_with_the_switch_the_upload_is_accepted_and_labelled(no_reference, monkeypatch):
    monkeypatch.setenv("GLOW_DEMO_NO_REFERENCE", "1")
    r = upload(no_reference)
    assert r.status_code == 201, r.text
    body = r.json()
    assert {k: v for k, v in body.items() if k != "id"} == {
        "festival": "beachplease", "event": None, "candidates": 0, "recorded_at": None, "recorded_at_source": None,
        "reference": "demo_none"}
    assert no_reference.queued == [body["id"]]
    clip = clips.get(body["id"])
    assert (clip["status"], clip["event_id"], clip["context"]["reference"]) == ("queued", None, "demo_none")
    assert clip["events"] == [DEMO_STEP]


def test_with_the_switch_a_fan_time_outside_every_event_is_kept(no_reference, monkeypatch):
    monkeypatch.setenv("GLOW_DEMO_NO_REFERENCE", "1")
    body = upload(no_reference, recorded_at="2026-08-01T22:00:00+03:00").json()
    assert (body["recorded_at"], body["recorded_at_source"], body["reference"]) == \
        ("2026-08-01T19:00:00Z", "fan", "demo_none")


def test_with_the_switch_a_ready_reference_is_used_as_before(no_reference, monkeypatch):
    monkeypatch.setenv("GLOW_DEMO_NO_REFERENCE", "1")
    events_for = festivals.events_for
    monkeypatch.setattr(festivals, "events_for", lambda f: [replace(e, reference="ready") for e in events_for(f)])
    body = upload(no_reference).json()
    assert body["event"]["id"] == "beachplease-2026-n4-main" and "reference" not in body


def test_the_switch_never_hides_other_refusals(no_reference, monkeypatch):
    monkeypatch.setenv("GLOW_DEMO_NO_REFERENCE", "1")
    r = no_reference.post("/api/runs", params={"name": "clip.mp4", "festival": "glastonbury"},
                          content=no_reference.video)
    assert (r.status_code, r.json()["code"]) == (400, "unknown_festival")


# --------------------------------------------------------------- the whole chain without any footage
def fan_clip(path: Path, seconds: int = 6) -> Path:
    """A vertical phone-like clip: a test picture, a low tone under pink noise (a pure tone alone is periodic, so
    glow.verify could not tell where its sound sits)."""
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=size=360x640:rate=30:duration={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency=220:duration={seconds}",
                    "-f", "lavfi", "-i", f"anoisesrc=color=pink:amplitude=0.3:duration={seconds}:seed=7",
                    "-filter_complex", "[1:a][2:a]amix=inputs=2[a]", "-map", "0:v", "-map", "[a]",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)], check=True)
    return path


def test_the_pipeline_finishes_with_no_footage_at_all(tmp_path, monkeypatch):
    """No footage/metadata.json, no reference, no official camera: SYNC finds nothing, the edit is the fan's own
    footage, it renders and passes every check."""
    for agent in (SYNC, POW, HOOK):
        monkeypatch.setattr(agent, "ROOT", tmp_path / "no-footage")
    clip = fan_clip(tmp_path / "fan.mp4")
    events = []
    report = orchestrator.run(clip, run_dir=tmp_path / "run", log=lambda line: None, on_step=events.append,
                              context={"reference": "demo_none"})
    sync = json.loads((tmp_path / "run" / "sync.json").read_text())
    assert (sync["status"], sync["reference"], sync["reason"]) == ("not_found", None, "no reference recording is set")
    assert [e["step"] for e in events if e["state"] == "done"] == \
        ["constant_fps", "sync", "sent", "pow", "hook", "plan", "render", "verify"]
    assert report["ok"] and report["problems"] == [] and report["reference"] == "demo_none"
    edl = json.loads((tmp_path / "run" / "edit.edl.json").read_text())
    assert {s["kind"] for s in edl["sources"].values()} == {"fan"}
    info = probe(str(tmp_path / "run" / "final.mp4"))
    assert info["video"] and info["audio"] and info["duration"] > 1


def test_sync_says_not_found_when_the_reference_file_is_missing(tmp_path):
    metadata = tmp_path / "metadata.json"
    metadata.write_text(json.dumps({"reference_audio": str(tmp_path / "stage_cam.mp4"), "cameras": []}))
    res = SYNC.run(make_clip_path(tmp_path), metadata_path=metadata, run_dir=tmp_path / "run")
    assert (res["status"], res["master_offset_s"], res["usable_for_official_cameras"]) == ("not_found", None, False)
    assert res["reason"] == "no reference recording on this server"


def make_clip_path(tmp_path: Path) -> Path:
    make_clip(tmp_path / "short.mp4")
    return tmp_path / "short.mp4"
