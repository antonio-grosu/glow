"""BE-17: events and their reference recordings (glow/events.py, glow/events_api.py), through real requests to the API
on a temporary database, with small recordings made here by ffmpeg: the contract and every error code, the ingest,
replacing a reference, the agents' metadata, the development seed and the orchestrator's metadata_path.

The footage tests (stage_cam.mp4 as a reference, fan_01's edit) are skipped without the test footage; the 1-hour
reference is `pytest -m slow`.
"""
import hashlib
import json
import shutil
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from glow import api, db, events, events_api, festivals, media, orchestrator, refcache, users
from tests.conftest import ROOT, needs_footage, sign_up_fan

PASSWORD = "Costinesti-2026 drop"
EVENT = {"festival": "beachplease", "stage": "Main Stage", "night": "Noaptea 2",
         "starts_at": "2027-07-08T20:00:00+03:00", "ends_at": "2027-07-09T04:00:00+03:00"}
SETS = [{"artist": "Yeat", "song": "Talk", "ref_start_s": 3600, "ref_end_s": 7200},
        {"artist": "Bucovina", "song": None, "ref_start_s": 7200.5, "ref_end_s": 9000}]
READY_WITHIN_S = 60


@pytest.fixture(autouse=True)
def folders(tmp_path, monkeypatch):
    """References, metadata files and the reference cache in this test's folder; no development seed unless a test
    asks for it."""
    monkeypatch.setattr(events, "REFS_DIR", tmp_path / "references")
    monkeypatch.setattr(events, "METADATA_DIR", tmp_path / "events")
    monkeypatch.setattr(refcache, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setenv("GLOW_ENV", "production")
    monkeypatch.delenv("GLOW_REF_WARM", raising=False)


@pytest.fixture
def client():
    with TestClient(api.app) as c:     # the startup applies the migrations
        yield c


def sign_in(client, role: str) -> dict:
    """A new account with this role, signed in on the client (its cookie replaces the previous one)."""
    user = users.create_user(f"{role}{time.perf_counter_ns()}@beachplease.ro", PASSWORD, role=role)
    client.cookies.clear()
    assert client.post("/api/auth/login", json={"email": user["email"], "password": PASSWORD}).status_code == 200
    return user


@pytest.fixture
def staff(client) -> dict:
    return sign_in(client, "staff")


def make_media(path: Path, *inputs: str, extra: tuple = ()) -> Path:
    """A small file made by ffmpeg from lavfi inputs, e.g. make_media(p, "testsrc=d=3:s=64x64:r=10", "sine=d=3")."""
    cmd = ["ffmpeg", "-v", "error", "-y"]
    for i in inputs:
        cmd += ["-f", "lavfi", "-i", i]
    subprocess.run([*cmd, *extra, "-shortest", str(path)], check=True)
    return path


def video_with_sound(path: Path, seconds: float = 3) -> Path:
    return make_media(path, f"testsrc=d={seconds}:s=64x64:r=10", f"sine=f=440:d={seconds}:r=48000",
                      extra=("-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"))


def create(client, **changes):
    return client.post("/api/staff/events", json={**EVENT, **changes})


def upload(client, event_id: str, file: Path, name: str | None = None, **params):
    return client.post(f"/api/staff/events/{event_id}/reference", params={"name": name or file.name, **params},
                       content=file.read_bytes())


def wait_done(client, event_id: str) -> dict:
    """The event's reference once the ingest has finished with it (ready or failed)."""
    deadline = time.monotonic() + READY_WITHIN_S
    while time.monotonic() < deadline:
        ref = client.get(f"/api/staff/events/{event_id}/reference").json()
        if ref["status"] in ("ready", "failed"):
            return ref
        time.sleep(0.05)
    raise AssertionError(f"the reference of {event_id} is still {ref['status']} after {READY_WITHIN_S} s")


def rows(table: str) -> list[dict]:
    return db.connect().execute(f"SELECT * FROM {table}").fetchall()


def error(r) -> tuple[int, str]:
    return r.status_code, r.json()["code"]


# --------------------------------------------------------------- the migration
def test_012_applies_on_an_empty_database_and_on_top_of_the_others(tmp_path):
    assert "012_events.sql" in db.migrate()                         # empty database: 001, 012, 014, 015 in order
    assert {"events", "event_sets", "event_references"} <= {r["name"] for r in db.connect().execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'")}
    db.close()
    folder = tmp_path / "migrations"
    folder.mkdir()
    for name in ("001_auth.sql", "014_terms.sql", "015_password_resets.sql"):
        shutil.copy(db.MIGRATIONS / name, folder)
    (tmp_path / "glow.sqlite3").unlink()
    assert db.migrate(folder) == ["001_auth.sql", "014_terms.sql", "015_password_resets.sql"]
    shutil.copy(db.MIGRATIONS / "012_events.sql", folder)           # 012 merged after 014 and 015 were applied
    assert db.migrate(folder) == ["012_events.sql"]
    assert db.pending(folder) == []


# --------------------------------------------------------------- who may call
ENDPOINTS = [("post", "/api/staff/events", {"json": EVENT}), ("get", "/api/staff/events?festival=beachplease", {}),
             ("patch", "/api/staff/events/ev_x", {"json": EVENT}),
             ("post", "/api/staff/events/ev_x/reference?name=a.mp4", {"content": b"x"}),
             ("get", "/api/staff/events/ev_x/reference", {})]


@pytest.mark.parametrize("method,url,kwargs", ENDPOINTS)
def test_staff_only(client, method, url, kwargs):
    assert error(getattr(client, method)(url, **kwargs)) == (401, "not_signed_in")
    sign_in(client, "fan")
    assert error(getattr(client, method)(url, **kwargs)) == (403, "forbidden")
    assert rows("events") == [] and rows("event_references") == []


# --------------------------------------------------------------- events
def test_create_list_and_update(client, staff):
    r = create(client, sets=SETS, starts_at="2027-07-08T17:00:00Z")
    assert r.status_code == 201
    event = r.json()
    assert event == {"id": event["id"], "festival": "beachplease", "stage": "Main Stage", "night": "Noaptea 2",
                     "starts_at": "2027-07-08T17:00:00Z", "ends_at": "2027-07-09T01:00:00Z",
                     "sets": [{**SETS[0], "ref_start_s": 3600.0, "ref_end_s": 7200.0}, {**SETS[1], "ref_end_s": 9000.0}],
                     "reference": None, "simulated": False}
    assert event["id"].startswith("ev_")
    [row] = rows("events")
    assert (row["created_by"], row["extra"]) == (staff["id"], "{}")

    later = create(client, night="Noaptea 3", starts_at="2027-07-09T20:00:00+03:00",
                   ends_at="2027-07-10T04:00:00+03:00").json()
    create(client, festival="galaxia")
    listed = client.get("/api/staff/events", params={"festival": "beachplease"}).json()["events"]
    assert [e["id"] for e in listed] == [event["id"], later["id"]]                       # in time order
    assert len(client.get("/api/staff/events").json()["events"]) == 3

    r = client.patch(f"/api/staff/events/{event['id']}", json={"night": "  Noaptea   2 (bis) "})
    assert r.status_code == 200
    assert {**event, "night": "Noaptea 2 (bis)"} == r.json()                            # sets kept when not sent
    r = client.patch(f"/api/staff/events/{event['id']}", json={**EVENT, "sets": []})    # the web app sends them all
    assert (r.json()["night"], r.json()["sets"]) == ("Noaptea 2", [])


@pytest.mark.parametrize("changes,why", [
    ({"stage": " "}, "stage is required"),
    ({"night": None}, "night is required"),
    ({"stage": "x" * 121}, "at most 120 characters"),
    ({"starts_at": "2027-07-08 20:00"}, "with its time zone"),
    ({"starts_at": "tomorrow"}, "ISO 8601"),
    ({"ends_at": EVENT["starts_at"]}, "ends_at must be after starts_at"),
    ({"ends_at": "2027-07-08T19:00:00+03:00"}, "ends_at must be after starts_at"),
    ({"sets": {"artist": "Yeat"}}, "sets must be a list"),
    ({"sets": [{"artist": "", "ref_start_s": 0, "ref_end_s": 1}]}, "sets[0].artist is required"),
    ({"sets": [{"artist": "Yeat", "ref_start_s": -1, "ref_end_s": 1}]}, "sets[0].ref_start_s must be a number"),
    ({"sets": [{"artist": "Yeat", "ref_start_s": True, "ref_end_s": 1}]}, "sets[0].ref_start_s must be a number"),
    ({"sets": [{"artist": "Yeat", "ref_start_s": 5, "ref_end_s": 5}]}, "sets[0] must end after it starts"),
])
def test_bad_event(client, staff, changes, why):
    r = create(client, **changes)
    assert error(r) == (400, "bad_event")
    assert why in r.json()["detail"]
    assert rows("events") == []


@pytest.mark.parametrize("festival", ["nope", "", None, 3, "BEACHPLEASE"])
def test_unknown_festival(client, staff, festival):
    r = create(client, festival=festival)
    assert error(r) == (400, "unknown_festival")
    assert "beachplease, galaxia" in r.json()["detail"]                 # the one list: glow/festivals.py FESTIVALS
    assert error(client.get("/api/staff/events", params={"festival": "nope"})) == (400, "unknown_festival")


def test_event_overlap(client, staff):
    first = create(client).json()
    r = create(client, stage="  main   STAGE ", starts_at="2027-07-09T03:00:00+03:00", ends_at="2027-07-09T06:00:00+03:00")
    assert error(r) == (409, "event_overlap")
    assert r.json()["detail"] == "Main Stage already has an event then: Noaptea 2, 2027-07-08T17:00:00Z to 2027-07-09T01:00:00Z"
    assert create(client, stage="Beach Stage").status_code == 201                          # another stage
    assert create(client, festival="galaxia").status_code == 201                           # another festival
    after = create(client, night="Noaptea 3", starts_at=EVENT["ends_at"], ends_at="2027-07-09T08:00:00+03:00")
    assert after.status_code == 201                                                        # [start, end): touching is fine
    # PATCH: the event itself never counts, another one does
    assert client.patch(f"/api/staff/events/{first['id']}", json={"ends_at": "2027-07-09T04:00:00+03:00"}).status_code == 200
    r = client.patch(f"/api/staff/events/{first['id']}", json={"ends_at": "2027-07-09T05:00:00+03:00"})
    assert error(r) == (409, "event_overlap")
    assert error(client.patch("/api/staff/events/ev_missing", json={"night": "x"})) == (404, "not_found")


# --------------------------------------------------------------- uploading a reference
def test_upload_ingest_and_the_reference(client, staff, tmp_path):
    event = create(client, sets=SETS).json()
    file = video_with_sound(tmp_path / "Stage Cam.MP4", seconds=4)
    r = upload(client, event["id"], file, recording_started_at="2027-07-08T21:00:00+03:00")
    assert r.status_code == 202
    ref = r.json()["reference"]
    assert ref == {"id": ref["id"], "kind": "video", "duration_s": None, "recording_started_at": "2027-07-08T18:00:00Z",
                   "status": "processing", "error": None, "processing_s": None, "covers": None}
    done = wait_done(client, event["id"])
    assert (done["id"], done["status"], done["error"], done["kind"]) == (ref["id"], "ready", None, "video")
    assert abs(done["duration_s"] - 4.0) < 0.1 and 0 < done["processing_s"] < 30
    end = festivals.iso(datetime.fromisoformat("2027-07-08T18:00:00Z") + timedelta(seconds=done["duration_s"]))
    assert done["covers"] == {"from": "2027-07-08T18:00:00Z", "to": end}
    assert client.get("/api/staff/events", params={"festival": "beachplease"}).json()["events"][0]["reference"] == done

    [row] = rows("event_references")
    stored = Path(row["path"])
    assert stored.read_bytes() == file.read_bytes() and stored.name == "Stage Cam.MP4"
    assert row["sha256"] == hashlib.sha256(file.read_bytes()).hexdigest()               # computed once, at the ingest
    assert (row["uploaded_by"], row["replaced_by"]) == (staff["id"], None)
    assert (refcache.CACHE_DIR / row["sha256"] / "fingerprint-v1" / "all.npz").is_file()   # SYNC's, through the cache

    [e] = festivals.events_for("beachplease")                                           # what fans upload into
    assert (e.reference, e.reference_id, e.name) == ("ready", ref["id"], "Beach, Please! 2027")
    assert e.covers == (datetime.fromisoformat("2027-07-08T18:00:00Z"), datetime.fromisoformat(end))


def test_recording_start_defaults_to_the_events_start_and_audio_files_are_kind_audio(client, staff, tmp_path):
    event = create(client).json()
    wav = make_media(tmp_path / "desk.wav", "sine=f=440:d=2:r=48000")
    assert upload(client, event["id"], wav).json()["reference"]["kind"] == "audio"
    done = wait_done(client, event["id"])
    assert (done["status"], done["kind"], done["recording_started_at"]) == ("ready", "audio", "2027-07-08T17:00:00Z")
    meta = json.loads(events.metadata_for(event["id"]).read_text())
    assert meta["cameras"] == [] and meta["reference_audio"] == rows("event_references")[0]["path"]


def test_upload_refusals_leave_nothing(client, staff, tmp_path, monkeypatch):
    event = create(client).json()
    clip = video_with_sound(tmp_path / "cam.mp4")
    silent = make_media(tmp_path / "silent.mp4", "testsrc=d=1:s=64x64:r=10", extra=("-pix_fmt", "yuv420p"))
    checks = [
        (upload(client, "ev_missing", clip), (404, "not_found")),
        (upload(client, event["id"], clip, name="cam.txt"), (400, "bad_type")),
        (upload(client, event["id"], clip, name=".mp4"), (400, "bad_type")),
        (upload(client, event["id"], clip, name="cam.mkv"), (400, "bad_type")),
        (upload(client, event["id"], tmp_path / "cam.mp4", name="cam.mp4", recording_started_at="9 pm"),
         (400, "bad_recording_started_at")),
        (client.post(f"/api/staff/events/{event['id']}/reference", params={"name": "cam.mp4"}, content=b""),
         (400, "empty_upload")),
        (upload(client, event["id"], silent), (400, "needs_audio")),
        (client.post(f"/api/staff/events/{event['id']}/reference", params={"name": "cam.mp4"},
                     content=b"not a video at all"), (400, "bad_type")),
    ]
    for r, expected in checks:
        assert error(r) == expected, r.json()
    monkeypatch.setattr(events_api, "MAX_REFERENCE_BYTES", 1000)
    r = upload(client, event["id"], clip)                                                # Content-Length says so
    assert error(r) == (413, "too_large")
    chunks = (clip.read_bytes()[i:i + 500] for i in range(0, 5000, 500))                 # no Content-Length: streamed
    r = client.post(f"/api/staff/events/{event['id']}/reference", params={"name": "cam.mp4"}, content=chunks)
    assert error(r) == (413, "too_large")
    assert rows("event_references") == []
    assert not any(p.is_file() for p in events.REFS_DIR.rglob("*"))
    assert error(client.get(f"/api/staff/events/{event['id']}/reference")) == (404, "not_found")
    assert error(client.get("/api/staff/events/ev_missing/reference")) == (404, "not_found")


def test_a_silent_recording_fails_with_needs_audio(client, staff, tmp_path):
    event = create(client).json()
    mute = make_media(tmp_path / "mute.mp4", "testsrc=d=2:s=64x64:r=10", "anullsrc=r=48000:cl=mono",
                      extra=("-t", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"))
    assert upload(client, event["id"], mute).status_code == 202                         # it has a sound track...
    done = wait_done(client, event["id"])
    assert (done["status"], done["error"], done["duration_s"]) == ("failed", "needs_audio", None)   # ...of silence
    assert done["processing_s"] is not None
    assert [e.reference for e in festivals.events_for("beachplease")] == ["none"]


def test_sound_that_starts_late_gets_a_normalised_copy(client, staff, tmp_path):
    """SYNC cannot place clips in a reference whose sound starts over 0.15 s after the picture: the ingest writes a
    copy whose sound starts at 0 (silence in front, the picture copied) and uses it. A click stays at its time."""
    event = create(client).json()
    late = tmp_path / "late.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=d=3:s=64x64:r=10",
                    "-itsoffset", "0.5", "-f", "lavfi", "-i", "aevalsrc='if(between(t,1,1.002),0.9,0)':d=2.5:s=48000",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(late)], check=True)
    assert media.audio_delay(late) > 0.4
    upload(client, event["id"], late)
    assert wait_done(client, event["id"])["status"] == "ready"
    [row] = rows("event_references")
    fixed = Path(row["path"])
    assert fixed.name == "late.normalised.mov" and media.audio_delay(fixed) < 0.001
    assert row["sha256"] == refcache.file_hash(fixed)
    assert (fixed.parent / "late.mp4").is_file()                                       # the upload itself is kept
    click = lambda path: np.argmax(np.abs(media.decode_audio(path, 48000, start=1.2, dur=0.6))) / 48000  # noqa: E731
    assert abs(click(fixed) - click(late)) < 0.002 and abs(click(fixed) - 0.3) < 0.03  # still at 1.5 s of the file


def test_a_new_upload_replaces_the_reference(client, staff, tmp_path):
    event = create(client).json()
    first = upload(client, event["id"], video_with_sound(tmp_path / "wrong.mp4")).json()["reference"]
    wait_done(client, event["id"])
    [old_event] = festivals.events_for("beachplease")
    second = upload(client, event["id"], video_with_sound(tmp_path / "right.mp4", seconds=5)).json()["reference"]
    assert client.get(f"/api/staff/events/{event['id']}/reference").json()["id"] == second["id"]
    assert [e.reference for e in festivals.events_for("beachplease")] in (["processing"], ["ready"])
    assert wait_done(client, event["id"])["id"] == second["id"]
    by_id = {r["id"]: r for r in rows("event_references")}
    assert (by_id[first["id"]]["replaced_by"], by_id[second["id"]]["replaced_by"]) == (second["id"], None)
    assert Path(by_id[first["id"]]["path"]).is_file()                                  # edits made with it keep working
    assert by_id[first["id"]]["sha256"] != by_id[second["id"]]["sha256"]               # the cache never mixes them
    [e] = festivals.events_for("beachplease")
    assert e.reference_id == second["id"]
    # a clip resolved before the replacement keeps the reference it was resolved with
    assert json.loads(events.metadata_for(old_event).read_text())["reference_audio"] == by_id[first["id"]]["path"]
    assert json.loads(events.metadata_for(e).read_text())["reference_audio"] == by_id[second["id"]]["path"]


def test_a_refused_replacement_keeps_the_old_reference(client, staff, tmp_path):
    event = create(client).json()
    upload(client, event["id"], video_with_sound(tmp_path / "cam.mp4"))
    ready = wait_done(client, event["id"])
    silent = make_media(tmp_path / "silent.mp4", "testsrc=d=1:s=64x64:r=10", extra=("-pix_fmt", "yuv420p"))
    assert error(upload(client, event["id"], silent)) == (400, "needs_audio")            # refused after it was stored
    assert error(upload(client, event["id"], tmp_path / "cam.mp4", name="cam.txt")) == (400, "bad_type")
    assert client.get(f"/api/staff/events/{event['id']}/reference").json() == ready
    assert [e.reference_id for e in festivals.events_for("beachplease")] == [ready["id"]]


def test_startup_forgets_broken_uploads_and_finishes_ingests(client, staff, tmp_path):
    event = create(client).json()
    ref_id, path = events.start_upload(event["id"], "cut.mp4", None, staff["id"])       # a server stopped mid-upload
    path.write_bytes(b"half")
    video_with_sound(tmp_path / "cam.mp4")
    queued, queued_path = events.start_upload(event["id"], "cam.mp4", None, staff["id"])  # ...and before its ingest
    shutil.copy(tmp_path / "cam.mp4", queued_path)
    db.connect().execute("UPDATE event_references SET status = 'processing' WHERE id = ?", (queued,))
    events.startup()
    assert not path.parent.exists()
    assert wait_done(client, event["id"])["id"] == queued
    assert [r["id"] for r in rows("event_references")] == [queued]


# --------------------------------------------------------------- the agents' metadata
def test_metadata_of_a_staff_event(client, staff, tmp_path):
    from glow.agents import sync as SYNC

    event = create(client, festival="galaxia", sets=SETS).json()
    upload(client, event["id"], video_with_sound(tmp_path / "cam.mp4"))
    wait_done(client, event["id"])
    path = rows("event_references")[0]["path"]
    meta = json.loads(events.metadata_for(event["id"]).read_text())
    assert {k: meta[k] for k in ("event", "festival", "festival_id", "place", "reference_audio")} == {
        "event": "Galaxia 2027", "festival": "Galaxia", "festival_id": "galaxia", "place": "Costinești",
        "reference_audio": path}
    assert meta["cameras"] == [{"name": "cam", "file": path, "kind": "official", "role": "close",
                                "master_offset_s": 0.0, "width": 64, "height": 64}]
    assert festivals.logo(meta["festival_id"], meta["event"]) == "nibiru"              # POW's logo
    assert meta["sets"][1]["song"] is None and meta["sets"][1]["stage"] == "Main Stage"
    # sets without their sections: SYNC names the artist and the song, and no section
    assert SYNC.locate(3700.0, 10.0, meta) == {"artist": "Yeat", "song": "Talk", "stage": "Main Stage",
                                               "section": None, "sections": [], "set_time": "01:40.000"}
    assert SYNC.locate(8000.0, 5.0, meta)["artist"] == "Bucovina"


def test_metadata_of_the_seed_event_is_footage_metadata_json(client, monkeypatch, tmp_path):
    """The seed event's metadata is exactly footage/metadata.json (the reference's size stands in for a probe here:
    the footage test below does it with the real stage_cam.mp4)."""
    monkeypatch.delenv("GLOW_ENV")
    original = json.loads(events.SEED_METADATA.read_text())
    assert events.seed_development() == events.SEED_EVENT["id"]
    if not rows("event_references"):                                # no footage here: the reference stands in
        db.connect().execute("INSERT INTO event_references (id, event_id, path, kind, recording_started_at, status, "
                             "created_at) VALUES ('ref_seed', ?, ?, 'video', ?, 'ready', ?)",
                             (events.SEED_EVENT["id"], original["reference_audio"], events.SEED_EVENT["starts_at"],
                              events.SEED_EVENT["starts_at"]))
    real_probe = media.probe
    monkeypatch.setattr(events.media, "probe", lambda p: {"video": {"width": 1280, "height": 720}}
                        if p.endswith("stage_cam.mp4") else real_probe(p))
    [e] = festivals.events_for("beachplease")
    assert json.loads(festivals.metadata_for(e).read_text()) == original


def test_a_clip_keeps_its_events_metadata(tmp_path):
    """The API writes the event's metadata into the clip's folder at upload; clips from before have none (None: the
    agents read footage/metadata.json, whose event was the only one)."""
    assert festivals.clip_metadata(tmp_path) is None
    (tmp_path / festivals.CLIP_METADATA).write_text("{}")
    assert festivals.clip_metadata(tmp_path) == tmp_path / "event.metadata.json"


def test_the_orchestrator_passes_metadata_path_to_sync_pow_and_hook(tmp_path, monkeypatch, demo_edl):
    calls = {}

    class Agent:
        def __init__(self, name, out):
            self.name, self.out = name, out

        def run(self, *args, **kwargs):
            calls[self.name] = kwargs
            return self.out

        def summary(self, out):
            return None
    monkeypatch.setattr(orchestrator, "with_constant_frame_rate", lambda clip, d: clip)
    for name, out in (("SYNC", {}), ("SENT", {}), ("POW", {}), ("HOOK", {"_edl": demo_edl})):
        monkeypatch.setattr(orchestrator, name, Agent(name, out))
    metadata = tmp_path / "metadata.json"
    orchestrator.run(tmp_path / "clip.mp4", run_dir=tmp_path, render=False, log=lambda *a: None, metadata_path=metadata)
    assert {name: k.get("metadata_path") for name, k in calls.items()} == {
        "SYNC": metadata, "SENT": None, "POW": metadata, "HOOK": metadata}               # SENT reads no metadata


# --------------------------------------------------------------- the development seed
def test_the_seed_without_footage_is_the_event_without_a_reference(client, monkeypatch, tmp_path):
    monkeypatch.delenv("GLOW_ENV")
    meta = json.loads(events.SEED_METADATA.read_text())
    path = tmp_path / "metadata.json"
    path.write_text(json.dumps({**meta, "reference_audio": str(tmp_path / "stage_cam.mp4")}))
    assert events.seed_development(path) == "beachplease-2026-n4-main"
    [e] = festivals.events_for("beachplease")
    assert (e.reference, e.simulated, e.night, e.stage) == ("none", True, "Noaptea 4", "Main Stage")
    sign_in(client, "staff")
    [listed] = client.get("/api/staff/events", params={"festival": "beachplease"}).json()["events"]
    assert (listed["simulated"], listed["reference"], listed["sets"]) == (True, None, [
        {"artist": "Yeat", "song": "Talk", "ref_start_s": 0.0, "ref_end_s": 26.0}])

    video_with_sound(tmp_path / "stage_cam.mp4")                     # the footage arrives: the next start uses it
    events.seed_development(path)
    [e] = festivals.events_for("beachplease")
    assert e.reference == "ready" and json.loads(festivals.metadata_for(e).read_text())["reference_audio"] == \
        str(tmp_path / "stage_cam.mp4")
    assert len(rows("events")) == 1 and len(rows("event_references")) == 1


def test_the_seed_only_in_development_and_only_on_an_empty_database(client, staff, monkeypatch):
    assert events.seed_development() is None                        # GLOW_ENV=production (this file's fixture)
    monkeypatch.setenv("GLOW_ENV", "development")
    ours = create(client).json()
    assert events.seed_development() is None                        # staff events already: not an empty database
    assert [e["id"] for e in client.get("/api/staff/events").json()["events"]] == [ours["id"]]


@pytest.mark.parametrize("content", ["not json", "[]", "{}", '{"sets": "nope"}', '{"sets": [{"artist": "Yeat"}]}',
                                     '{"event": "x", "reference_audio": "footage/official/missing.mp4"}'])
def test_incomplete_metadata_never_breaks_the_api(tmp_path, monkeypatch, content):
    """Review of BE-03, finding 9: a broken footage/metadata.json is skipped or imported as far as it goes; the API
    still starts, GET /api/festivals answers and an upload gets 409 no_reference, never 500."""
    monkeypatch.delenv("GLOW_ENV")
    (tmp_path / "metadata.json").write_text(content)
    monkeypatch.setattr(events, "SEED_METADATA", tmp_path / "metadata.json")
    with TestClient(api.app) as c:
        assert c.get("/api/festivals").status_code == 200
        sign_up_fan(c)
        r = c.post("/api/runs", params={"name": "clip.mp4", "festival": "beachplease"}, content=b"x")
        assert error(r) == (409, "no_reference")


# --------------------------------------------------------------- on the test footage
@needs_footage
def test_stage_cam_becomes_a_ready_reference(client, staff):
    """Done-when 1: a staff account creates an event and uploads the synthetic stage_cam.mp4; it becomes ready."""
    stage_cam = ROOT / "footage" / "official" / "stage_cam.mp4"
    event = create(client).json()
    assert upload(client, event["id"], stage_cam).status_code == 202
    done = wait_done(client, event["id"])
    assert (done["status"], done["kind"], done["error"]) == ("ready", "video", None)
    assert abs(done["duration_s"] - media.probe(str(stage_cam))["duration"]) < 0.01


@needs_footage
def test_fan_01_with_the_seed_events_metadata_gets_todays_edit(client, monkeypatch, tmp_path):
    """Done-when 2: fan_01 edited with metadata_for(the seed event) gives the same EDL as with footage/metadata.json,
    and every glow.verify check passes."""
    monkeypatch.delenv("GLOW_ENV")
    events.seed_development()                                       # the test event, stage_cam.mp4 processed
    [seed] = festivals.events_for("beachplease")
    assert (seed.reference, seed.simulated) == ("ready", True)
    metadata = festivals.metadata_for(seed)
    assert json.loads(metadata.read_text()) == json.loads(events.SEED_METADATA.read_text())
    fan_01 = ROOT / "footage" / "fans" / "fan_01.mp4"
    ours = orchestrator.run(fan_01, run_dir=tmp_path / "event", log=lambda *a: None, metadata_path=metadata)
    today = orchestrator.run(fan_01, run_dir=tmp_path / "today", render=False, log=lambda *a: None)
    assert (ours["ok"], ours["problems"]) == (True, []) and all(c["ok"] for c in ours["checks"])
    assert json.loads((ROOT / ours["edl"]).read_text()) == json.loads((ROOT / today["edl"]).read_text())


# --------------------------------------------------------------- a 1-hour reference
@pytest.mark.slow
def test_a_one_hour_reference(client, staff, tmp_path, capsys):
    """A synthetic 1-hour beat track with a small picture, uploaded and processed; prints the processing time."""
    hour = make_media(tmp_path / "hour.mp4", "color=c=gray:s=64x64:r=5:d=3600",
                      "aevalsrc='0.6*sin(2*PI*55*t)*exp(-12*mod(t,0.4))+0.2*sin(2*PI*(440+110*floor(mod(t,32)/8))*t)"
                      "*lt(mod(t,0.2),0.1)':s=48000:d=3600",
                      extra=("-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-b:a", "128k"))
    event = create(client).json()
    t0 = time.perf_counter()
    upload(client, event["id"], hour)
    uploaded = time.perf_counter() - t0
    deadline = time.monotonic() + 600
    while (ref := client.get(f"/api/staff/events/{event['id']}/reference").json())["status"] == "processing":
        assert time.monotonic() < deadline
        time.sleep(0.5)
    assert ref["status"] == "ready" and abs(ref["duration_s"] - 3600) < 1
    with capsys.disabled():
        print(f"\n1-hour reference: {hour.stat().st_size / 1e6:.0f} MB, upload {uploaded:.1f} s, "
              f"processing_s {ref['processing_s']}")
