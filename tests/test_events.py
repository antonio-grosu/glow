"""BE-17: events and their reference recordings (glow/events.py, glow/events_api.py), through real requests to the API
on a temporary database, with small recordings made here by ffmpeg: the contract and every error code, the ingest,
replacing a reference, the agents' metadata, the development seed and the orchestrator's metadata_path.

The footage tests (stage_cam.mp4 as a reference, fan_01's edit) are skipped without the test footage; the 1-hour
reference is `pytest -m slow`.
"""
import hashlib
import json
import shutil
import sqlite3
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
    ({"starts_at": "9999-12-31T23:00:00-05:00"}, "between 2020 and"),     # review of PR #37, finding 6: was a 500
    ({"starts_at": "0001-01-01T00:00:00+14:00"}, "between 2020 and"),     # (OverflowError)
    ({"starts_at": "1900-01-01T00:00:00Z"}, "between 2020 and"),
    ({"ends_at": "2099-01-01T00:00:00Z"}, "between 2020 and"),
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


def test_a_set_list_of_500_songs_fits(client, staff):
    """Review of PR #37, finding 13: the 16 KB body of auth_api.json_object held about 180 songs."""
    name = "Ștefan Bănică ș.a. " * 6                                                     # 114 characters, escaped in JSON
    sets = [{"artist": name, "song": name, "ref_start_s": i * 60, "ref_end_s": i * 60 + 59} for i in range(500)]
    r = create(client, sets=sets)
    assert r.status_code == 201, r.json()
    assert len(r.json()["sets"]) == 500 and r.json()["sets"][499]["ref_end_s"] == 29999
    huge = [{"artist": "x" * 120, "song": "y" * 120, "ref_start_s": 0, "ref_end_s": 1}] * 5000   # about 1.3 MB
    assert error(client.patch(f"/api/staff/events/{r.json()['id']}", json={"sets": huge})) == (413, "too_large")
    assert error(client.post("/api/staff/events", content=b"{}", headers={"content-type": "text/plain"})) == \
        (400, "invalid_request")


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


def test_an_audio_file_with_cover_art_is_kind_audio(client, staff, tmp_path):
    """Review of PR #37, finding 12: the album cover of an .mp4 with sound only is no stage camera."""
    event = create(client).json()
    cover = make_media(tmp_path / "cover.png", "color=c=red:s=64x64:d=1", extra=("-frames:v", "1"))
    song = tmp_path / "desk.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=440:d=2:r=48000", "-i", str(cover),
                    "-map", "0:a", "-map", "1:v", "-c:a", "aac", "-c:v", "png", "-disposition:v:0", "attached_pic",
                    str(song)], check=True)
    assert media.probe(str(song))["video"] is not None                                   # what probe() alone says
    assert upload(client, event["id"], song).json()["reference"]["kind"] == "audio"
    assert wait_done(client, event["id"])["status"] == "ready"
    assert json.loads(events.metadata_for(event["id"]).read_text())["cameras"] == []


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
        # review of PR #37: finding 6 (a time past Python's last date) and finding 7 (names the disk refuses) were 500s
        (upload(client, event["id"], clip, recording_started_at="9999-12-31T23:00:00-05:00"),
         (400, "bad_recording_started_at")),
        (upload(client, event["id"], clip, recording_started_at="2019-12-31T23:00:00Z"), (400, "bad_recording_started_at")),
        (upload(client, event["id"], clip, name="a\x00b.mp4"), (400, "bad_type")),
        (upload(client, event["id"], clip, name="x" * 300 + ".mp4"), (400, "bad_type")),
        (upload(client, event["id"], clip, name="ș" * 99 + ".mp4"), (400, "bad_type")),     # 202 bytes in UTF-8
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


def fans_reference() -> list[tuple[str, str | None]]:
    """What fans upload into (glow/festivals.py): each event's reference state and the reference used."""
    return [(e.reference, e.reference_id) for e in festivals.events_for("beachplease")]


def replaced_by() -> dict[str, str | None]:
    return {r["id"]: r["replaced_by"] for r in rows("event_references")}


def test_a_new_upload_replaces_the_reference(client, staff, tmp_path):
    event = create(client).json()
    first = upload(client, event["id"], video_with_sound(tmp_path / "wrong.mp4")).json()["reference"]
    wait_done(client, event["id"])
    [old_event] = festivals.events_for("beachplease")
    with events._ingest_lock:                       # the new upload's ingest waits: it is processing
        second = upload(client, event["id"], video_with_sound(tmp_path / "right.mp4", seconds=5)).json()["reference"]
        assert client.get(f"/api/staff/events/{event['id']}/reference").json() == second     # staff: the newest upload
        assert fans_reference() == [("ready", first["id"])]                                  # fans: the old one, still
        assert replaced_by() == {first["id"]: None, second["id"]: None}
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


def test_fans_keep_the_reference_while_a_replacement_uploads(client, staff, tmp_path):
    """Review of PR #37, finding 2: a 10 GB replacement takes minutes to arrive; fan uploads go on meanwhile."""
    event = create(client).json()
    upload(client, event["id"], video_with_sound(tmp_path / "cam.mp4"))
    ready = wait_done(client, event["id"])
    [stored] = rows("event_references")
    ref_id, _ = events.start_upload(event["id"], "next.mp4", None, staff["id"])          # its bytes still arriving
    assert client.get(f"/api/staff/events/{event['id']}/reference").json()["status"] == "uploading"
    assert fans_reference() == [("ready", ready["id"])]
    assert festivals.resolve("beachplease").event.reference_id == ready["id"]
    assert json.loads(events.metadata_for(event["id"]).read_text())["reference_audio"] == stored["path"]
    events.drop_upload(ref_id)                                                            # it broke off
    assert client.get(f"/api/staff/events/{event['id']}/reference").json() == ready


def test_a_replacement_that_fails_leaves_fans_the_old_reference(client, staff, tmp_path):
    """Review of PR #37, finding 3: the old reference is replaced only when the new one is ready."""
    event = create(client).json()
    upload(client, event["id"], video_with_sound(tmp_path / "cam.mp4"))
    first = wait_done(client, event["id"])
    mute = make_media(tmp_path / "mute.mp4", "testsrc=d=2:s=64x64:r=10", "anullsrc=r=48000:cl=mono",
                      extra=("-t", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"))
    assert upload(client, event["id"], mute).status_code == 202                         # a sound track of silence
    failed = wait_done(client, event["id"])
    assert (failed["status"], failed["error"]) == ("failed", "needs_audio")             # staff see what went wrong
    assert fans_reference() == [("ready", first["id"])]                                 # fans keep the old one
    assert festivals.resolve("beachplease", datetime.fromisoformat("2027-07-08T20:01:00+03:00")).event.reference_id \
        == first["id"]
    assert replaced_by() == {first["id"]: None, failed["id"]: None}
    third = upload(client, event["id"], video_with_sound(tmp_path / "good.mp4")).json()["reference"]
    assert wait_done(client, event["id"])["status"] == "ready"
    assert replaced_by() == {first["id"]: third["id"], failed["id"]: third["id"], third["id"]: None}
    assert fans_reference() == [("ready", third["id"])]


def test_an_older_upload_ready_last_does_not_replace_a_newer_one(client, staff, tmp_path, monkeypatch):
    """Two replacements in flight: the newest upload is the reference, whichever ingest ends first; an ingest whose
    row was replaced while it waited is never run (review of PR #37, finding 8)."""
    event = create(client).json()
    older, older_path = events.start_upload(event["id"], "older.mp4", None, staff["id"])
    shutil.copy(video_with_sound(tmp_path / "older.mp4"), older_path)
    newer, newer_path = events.start_upload(event["id"], "newer.mp4", None, staff["id"])
    shutil.copy(video_with_sound(tmp_path / "newer.mp4", seconds=4), newer_path)
    db.connect().execute("UPDATE event_references SET status = 'processing'")
    assert events.ingest(newer)["status"] == "ready"
    assert replaced_by() == {older: newer, newer: None}                                  # replaced before its ingest
    assert events.ingest(older)["processing_s"] is None                                  # ...which is never run
    assert fans_reference() == [("ready", newer)]
    queued = []
    monkeypatch.setattr(events, "queue_ingest", queued.append)
    events.startup()
    assert queued == []                                                                  # nor queued again at startup


def test_a_recording_start_not_given_moves_with_the_event(client, staff, tmp_path):
    """Review of PR #37, finding 4: the event was created at 20:00Z (+03:00 forgotten), its reference uploaded without
    a start, then the event was corrected: the recording's span moves with it. A start that was given stays."""
    event = create(client, starts_at="2027-07-08T20:00:00Z", ends_at="2027-07-09T04:00:00Z").json()
    upload(client, event["id"], video_with_sound(tmp_path / "cam.mp4"))
    assert wait_done(client, event["id"])["covers"]["from"] == "2027-07-08T20:00:00Z"
    fixed = client.patch(f"/api/staff/events/{event['id']}", json={"starts_at": "2027-07-08T20:00:00+03:00",
                                                                    "ends_at": "2027-07-09T04:00:00+03:00"}).json()
    ref = fixed["reference"]
    assert (ref["recording_started_at"], ref["covers"]["from"]) == ("2027-07-08T17:00:00Z", "2027-07-08T17:00:00Z")
    assert client.get(f"/api/staff/events/{event['id']}/reference").json() == ref
    [e] = festivals.events_for("beachplease")
    assert e.covers[0] == datetime.fromisoformat("2027-07-08T17:00:00Z")
    assert festivals.resolve("beachplease", datetime.fromisoformat("2027-07-08T20:00:01+03:00")).event.id == event["id"]
    assert rows("event_references")[0]["recording_started_at"] is None

    other = create(client, stage="Beach Stage").json()
    upload(client, other["id"], tmp_path / "cam.mp4", recording_started_at="2027-07-08T22:00:00+03:00")
    wait_done(client, other["id"])
    moved = client.patch(f"/api/staff/events/{other['id']}", json={"starts_at": "2027-07-08T18:00:00+03:00"}).json()
    assert moved["reference"]["recording_started_at"] == "2027-07-08T19:00:00Z"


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


def test_a_database_error_is_not_no_events(monkeypatch):
    """Review of PR #37, finding 11: only a missing events table means "no events"; a locked database is an error."""
    class Locked:
        def execute(self, *args):
            raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(events.db, "connect", Locked)
    with pytest.raises(sqlite3.OperationalError):
        events.catalogue("beachplease")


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


@pytest.fixture
def seed_stand_in(tmp_path, monkeypatch) -> Path:
    """A 26 s, 1280x720 stand-in for footage/official/stage_cam.mp4 where the development seed looks for it (events.ROOT
    points at this test's folder), and development mode: the seed's real ingest runs without the test footage."""
    cam = tmp_path / "repo" / "footage" / "official" / "stage_cam.mp4"
    cam.parent.mkdir(parents=True)
    make_media(cam, "testsrc=d=26:s=1280x720:r=5", "sine=f=440:d=26:r=48000",
               extra=("-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac"))
    monkeypatch.setattr(events, "ROOT", tmp_path / "repo")
    monkeypatch.delenv("GLOW_ENV")
    return cam


# the web app's example clips, filmed on 10 July (local time): fan_01, fan_02, fan_03..06 (web/src/e/screens/Upload.tsx)
UPLOAD_TSX_TIMES = ["00:41", "00:42", "00:44"]


def test_the_seed_reference_covers_the_web_apps_example_clips(seed_stand_in, tmp_path, monkeypatch):
    """Review of PR #37, finding 1: with its 26 s reference ingested for real, the seed event takes an upload filmed
    at fan_01's time (it covered only 20:00:00 to 20:00:26 local time before, so that was 409)."""
    monkeypatch.setattr(api, "RUNS_DIR", tmp_path / "web")
    queued = []
    monkeypatch.setattr(api, "queue", queued.append)
    with TestClient(api.app) as c:                        # the startup imports the seed and ingests its reference
        sign_up_fan(c)
        clip = video_with_sound(tmp_path / "clip.mp4", seconds=1)
        r = c.post("/api/runs", params={"name": "clip.mp4", "festival": "beachplease",
                                        "recorded_at": "2026-07-10T00:41:00+03:00"}, content=clip.read_bytes())
        assert r.status_code == 201, r.json()
        assert (r.json()["event"]["id"], r.json()["event"]["simulated"], len(queued)) == (events.SEED_EVENT["id"], True, 1)
    [ref] = rows("event_references")
    assert (ref["status"], ref["path"], ref["recording_started_at"]) == ("ready", "footage/official/stage_cam.mp4",
                                                                         "2026-07-09T21:40:59Z")
    [e] = festivals.events_for("beachplease")
    for hhmm in UPLOAD_TSX_TIMES:
        at = datetime.fromisoformat(f"2026-07-10T{hhmm}:00+03:00")
        assert e.usable_at(at) and festivals.resolve("beachplease", at).event == e, hhmm


def test_metadata_of_the_seed_event_is_footage_metadata_json(seed_stand_in, client):
    """The seed event's metadata is exactly footage/metadata.json, its reference (the stand-in) ingested for real."""
    original = json.loads(events.SEED_METADATA.read_text())
    assert events.seed_development() == events.SEED_EVENT["id"]
    [e] = festivals.events_for("beachplease")
    assert (e.reference, e.covers[0]) == ("ready", datetime.fromisoformat("2026-07-09T21:40:59Z"))
    assert abs((e.covers[1] - e.covers[0]).total_seconds() - 26) <= 1
    assert json.loads(festivals.metadata_for(e).read_text()) == original


def test_the_seed_survives_restarts_of_the_api(seed_stand_in):
    for _ in range(3):
        with TestClient(api.app) as c:
            assert [e["reference"] for e in c.get("/api/festivals").json()["festivals"][0]["events"]] == ["ready"]
    assert [r["id"] for r in rows("events")] == [events.SEED_EVENT["id"]]
    assert [r["status"] for r in rows("event_references")] == ["ready"]


def test_the_seed_ingests_while_holding_the_ingest_lock(client, seed_stand_in, monkeypatch):
    """Review of PR #37, finding 8: the seed's ingest waits for the ones startup() queued (one ingest at a time)."""
    held = []
    real = events.ingest
    monkeypatch.setattr(events, "ingest", lambda ref_id: held.append(events._ingest_lock.locked()) or real(ref_id))
    assert events._ingest_lock.acquire(timeout=30)          # no other test's ingest holds it: only the seed can
    events._ingest_lock.release()
    events.seed_development()
    assert held == [True] and [r["status"] for r in rows("event_references")] == ["ready"]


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
    ours_edl, today_edl = (json.loads((ROOT / r["edl"]).read_text()) for r in (ours, today))
    # audio.near_stem is each run's own near.wav (SENT writes it into its run folder): the same sound, another folder
    stems = [ROOT / e["audio"].pop("near_stem") for e in (ours_edl, today_edl)]
    assert [s.parent.name for s in stems] == ["event", "today"]
    assert stems[0].read_bytes() == stems[1].read_bytes()
    assert ours_edl == today_edl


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
