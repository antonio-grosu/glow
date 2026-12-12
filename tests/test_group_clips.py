"""Crew videos (BE-11, glow/group_clips.py, glow/group_clips_api.py) through real requests: dropping videos into a
crew (every refusal stores nothing), SYNC on the worker (placed / not_placed / failed), the timeline's overlaps and
can_combine, the video and poster, removing, leaving, restarting, and the migration.

Most tests record the SYNC jobs instead of running them. The end-to-end test runs the real SYNC on the shared worker
over STAND-IN phones (tests/group_clips_cases.py: the synthetic concert's sound, test-pattern pictures, the places of
fan_01 ... fan_04); the same check on the test footage itself needs footage/."""
from __future__ import annotations

import json
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from glow import api, db, festivals, group_clips, group_clips_api, groups, terms
from glow.agents import sync as SYNC
from glow.media import probe
from tests import group_clips_cases as G
from tests.conftest import ROOT, needs_footage

PASSWORD = "Costinesti-2026 drop"
CLIP_KEYS = {"id", "user", "original_name", "duration_s", "status", "sync", "master_start_s", "master_end_s",
             "poster_url", "video_url", "added_at", "mine"}
TIMELINE_KEYS = {"clips", "overlaps", "can_combine", "why_not", "edits"}
EVENT_ID = "beachplease-2026-n4-main"
# The test event (night 4 of Beach, Please! 2026, like festivals.py's SIMULATED_EVENT), its reference ready. Only the
# fields every version of festivals.Event has, so the tests hold whether events come from footage/metadata.json or
# from the database (BE-17).
TEST_EVENT = festivals.Event(id=EVENT_ID, festival="beachplease", name="Beach, Please! 2026 (test mini-event)",
                             stage="Main Stage", night="Noaptea 4", reference="ready",
                             starts_at=datetime.fromisoformat("2026-07-09T20:00:00+03:00"),
                             ends_at=datetime.fromisoformat("2026-07-10T04:00:00+03:00"))
FAN_01_TIME = "2026-07-10T00:41:00+03:00"


# --- fixtures and helpers -------------------------------------------------------------------------------------------

@pytest.fixture(scope="session")
def stand_in() -> dict:
    return G.build()


def with_events(monkeypatch, events: list, metadata: dict | Path) -> None:
    """The beachplease events festivals.resolve sees, and the metadata file (per event id, or one for all) SYNC gets."""
    monkeypatch.setattr(festivals, "events_for", lambda f: list(events) if f == "beachplease" else [])
    monkeypatch.setattr(festivals, "metadata_for", lambda event, out=None:
                        metadata[event.id] if isinstance(metadata, dict) else metadata)


def _env(tmp_path, monkeypatch, stand_in, record_jobs: bool):
    monkeypatch.setattr(api, "RUNS_DIR", tmp_path / "web")
    with_events(monkeypatch, [TEST_EVENT], stand_in["metadata"])        # the stand-in's reference is the concert
    queued: list[str] = []
    if record_jobs:
        monkeypatch.setattr(group_clips_api, "queue", queued.append)
    return queued


@pytest.fixture
def env(tmp_path, monkeypatch, stand_in):
    """The API started as in production, the test event's reference ready, uploads in this test's folder; SYNC jobs
    are recorded in env.queued, not run."""
    queued = _env(tmp_path, monkeypatch, stand_in, record_jobs=True)
    with TestClient(api.app) as client:
        yield SimpleNamespace(client=client, queued=queued, tmp=tmp_path)


@pytest.fixture
def live(tmp_path, monkeypatch, stand_in):
    """Like env, but SYNC really runs on the worker: a one-thread worker of this test's own, stopped afterwards, so no
    thread is left running into later tests (a test that forks processes warns about it)."""
    _env(tmp_path, monkeypatch, stand_in, record_jobs=False)
    worker = ThreadPoolExecutor(max_workers=1)
    monkeypatch.setattr(api, "worker", worker)
    with TestClient(api.app) as client:
        yield SimpleNamespace(client=client, tmp=tmp_path)
    worker.shutdown(wait=True)


def _signup(name: str, display_name: str | None = None) -> TestClient:
    browser = TestClient(api.app)
    body = {"email": f"{name}@example.com", "password": PASSWORD, "terms_version": terms.current().version}
    if display_name:
        body["display_name"] = display_name
    r = browser.post("/api/auth/signup", json=body)
    assert r.status_code == 201, r.text
    browser.user = r.json()["user"]
    return browser


@pytest.fixture
def fan(env):
    """fan("ana") signs a new fan up in a browser of their own; `.user` is their User."""
    return _signup


def crew(owner: TestClient, *members: TestClient, festival: str = "beachplease") -> str:
    group = owner.post("/api/groups", json={"name": "Gașca de la gard", "festival": festival}).json()
    for m in members:
        assert m.post("/api/groups/join", json={"invite_code": group["invite_code"]}).status_code == 200
    return group["id"]


def drop(browser: TestClient, group_id: str, body: bytes, name: str = "clip.mp4", **params):
    return browser.post(f"/api/groups/{group_id}/clips", params={"name": name, **params}, content=body)


def video(folder: Path, tone: int = 440, seconds: float = 1.0, sound: bool = True) -> bytes:
    """A small video with picture (and sound): a different tone gives different bytes."""
    path = folder / f"v_{tone}_{seconds}_{sound}.mp4"
    audio = ["-f", "lavfi", "-i", f"sine=frequency={tone}:duration={seconds}"] if sound else []
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"testsrc=duration={seconds}:size=64x64:rate=10", *audio, "-c:v", "libx264", "-pix_fmt",
                    "yuv420p", *(["-c:a", "aac", "-shortest"] if sound else []), str(path)], check=True)
    return path.read_bytes()


def rows() -> list[dict]:
    return db.connect().execute("SELECT * FROM group_clips ORDER BY added_at, rowid").fetchall()


def stored_files() -> list[Path]:
    return [p for p in api.RUNS_DIR.rglob("*") if p.is_file()] if api.RUNS_DIR.exists() else []


def code(r) -> tuple[int, str]:
    return r.status_code, r.json().get("code")


def wait_until(condition, timeout: float = 10.0) -> None:
    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.05)


def fake_sync(status: str = "ok", offset: float | None = 12.5, reason: str | None = None, calls: list | None = None,
              by_metadata: dict | None = None, error: Exception | None = None):
    """Stands in for SYNC.run: writes sync.json like it and returns its result (by metadata file, if given)."""
    def run(clip, metadata_path=None, run_dir=None, plot=True):
        if calls is not None:
            calls.append({"clip": Path(clip), "metadata_path": Path(metadata_path), "plot": plot})
        if error:
            raise error
        s, o, why = (by_metadata or {}).get(Path(metadata_path), (status, offset, reason))
        res = {"agent": "SYNC", "clip": str(clip), "status": s, "confidence": 0.97 if s == "ok" else 0.2,
               "master_offset_s": o, "artist": "Yeat", "song": "Talk", "section": "chorus", "reason": why}
        Path(run_dir).mkdir(parents=True, exist_ok=True)
        (Path(run_dir) / "sync.json").write_text(json.dumps(res))
        return {**res, "_run_dir": str(run_dir)}
    return run


# --- the migration --------------------------------------------------------------------------------------------------

def test_the_migration_applies_on_an_empty_database(temp_database):
    applied = db.migrate()
    assert "008_group_clips.sql" in applied
    columns = [c["name"] for c in db.connect().execute("PRAGMA table_info(group_clips)")]
    assert columns == ["id", "group_id", "user_id", "original_name", "path", "sha256", "duration_s", "recorded_at",
                       "recorded_at_source", "status", "sync", "event_id", "master_start_s", "master_end_s",
                       "added_at"]


def test_the_migration_applies_on_top_of_todays_database(temp_database, tmp_path):
    folder = tmp_path / "migrations"
    folder.mkdir()
    today = [f.name for _, f in db.migration_files() if f.name != "008_group_clips.sql"]   # 001, 002, 007, 014, ...
    assert {"001_auth.sql", "002_clips.sql", "007_groups.sql", "014_terms.sql", "015_password_resets.sql"} <= set(today)
    for name in today:
        shutil.copy(db.MIGRATIONS / name, folder / name)
    assert db.migrate(folder) == today
    conn = db.connect()
    conn.execute("INSERT INTO users (id, email, password_hash, created_at, password_changed_at)"
                 " VALUES ('u_1', 'a@example.com', 'x', 't', 't')")
    conn.execute("INSERT INTO groups VALUES ('g_1', 'Gașca', 'beachplease', 'u_1', 'K7Q29MZD', 't')")
    shutil.copy(db.MIGRATIONS / "008_group_clips.sql", folder / "008_group_clips.sql")
    assert db.migrate(folder) == ["008_group_clips.sql"]
    insert = ("INSERT INTO group_clips (id, group_id, user_id, original_name, path, sha256, duration_s, status,"
              " added_at) VALUES (?, 'g_1', 'u_1', 'a.mp4', 'p', ?, 1.0, ?, 't')")
    conn.execute(insert, ("gc_1", "same", "waiting"))
    with pytest.raises(Exception, match="UNIQUE"):
        conn.execute(insert, ("gc_2", "same", "waiting"))                   # the same file twice in one crew
    with pytest.raises(Exception, match="CHECK"):
        conn.execute(insert, ("gc_3", "other", "done"))
    with pytest.raises(Exception, match="FOREIGN KEY"):
        conn.execute(insert.replace("'g_1'", "'g_nope'"), ("gc_4", "x", "waiting"))
    conn.execute("DELETE FROM groups WHERE id = 'g_1'")
    assert conn.execute("SELECT count(*) AS n FROM group_clips").fetchone()["n"] == 0   # a deleted crew takes them


# --- sign-in, membership, terms -------------------------------------------------------------------------------------

def routes(group_id: str, clip_id: str = "gc_x") -> list[tuple[str, str]]:
    return [("POST", f"/api/groups/{group_id}/clips?name=clip.mp4"), ("GET", f"/api/groups/{group_id}/timeline"),
            ("GET", f"/api/groups/{group_id}/clips/{clip_id}/video"),
            ("GET", f"/api/groups/{group_id}/clips/{clip_id}/poster.jpg"),
            ("DELETE", f"/api/groups/{group_id}/clips/{clip_id}")]


def test_every_route_needs_a_session_401(env, fan):
    ana = fan("ana")
    group_id = crew(ana)
    clip_id = drop(ana, group_id, video(env.tmp)).json()["id"]
    for method, url in routes(group_id, clip_id):
        r = env.client.request(method, url, content=b"x")
        assert code(r) == (401, "not_signed_in"), url


def test_a_crew_i_am_not_in_is_404_on_every_route_like_an_unknown_one(env, fan):
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = crew(ana)
    clip_id = drop(ana, group_id, video(env.tmp)).json()["id"]
    before = stored_files()
    for gid in (group_id, "g_nope00"):
        for method, url in routes(gid, clip_id):
            r = bogdan.request(method, url, content=video(env.tmp, 550))
            assert code(r) == (404, "not_found"), url
    assert len(rows()) == 1 and stored_files() == before


def test_a_video_not_in_the_crew_is_404(env, fan):
    ana = fan("ana")
    group_id, other = crew(ana), crew(ana)
    clip_id = drop(ana, other, video(env.tmp)).json()["id"]
    for method, url in routes(group_id, clip_id)[2:]:
        assert code(ana.request(method, url)) == (404, "not_found")
    assert len(rows()) == 1


def test_terms_must_be_accepted_before_dropping(env, fan):
    ana = fan("ana")
    group_id = crew(ana)
    db.connect().execute("DELETE FROM terms_acceptances WHERE user_id = ?", (ana.user["id"],))
    r = drop(ana, group_id, video(env.tmp))
    assert code(r) == (403, "terms_not_accepted")
    assert rows() == [] and stored_files() == [] and env.queued == []


# --- dropping a video -----------------------------------------------------------------------------------------------

def test_a_dropped_video_waits_for_sync(env, fan):
    ana = fan("ana", display_name="Ana")
    group_id = crew(ana)
    body = video(env.tmp)
    r = drop(ana, group_id, body, name="IMG_0042.MOV", recorded_at=FAN_01_TIME)
    assert r.status_code == 201, r.text
    clip = r.json()
    assert set(clip) == CLIP_KEYS
    clip_id = clip["id"]
    assert clip_id.startswith("gc_") and env.queued == [clip_id]
    assert clip["user"] == {"user_id": ana.user["id"], "display_name": "Ana"}
    assert (clip["original_name"], clip["status"], clip["sync"], clip["master_start_s"], clip["master_end_s"],
            clip["mine"]) == ("IMG_0042.MOV", "waiting", None, None, None, True)
    base = f"/api/groups/{group_id}/clips/{clip_id}"
    assert (clip["video_url"], clip["poster_url"]) == (f"{base}/video", f"{base}/poster.jpg")
    assert clip["added_at"].endswith("Z") and 0.9 < clip["duration_s"] <= 1.05

    [row] = rows()
    folder = api.RUNS_DIR / "groups" / group_id / clip_id
    assert Path(row["path"]) == folder / "IMG_0042.MOV" and Path(row["path"]).read_bytes() == body
    assert (folder / "poster.jpg").read_bytes()[:2] == b"\xff\xd8"
    import hashlib
    assert {k: row[k] for k in ("group_id", "user_id", "sha256", "recorded_at", "recorded_at_source", "status",
                                "event_id", "sync", "master_start_s")} == \
        {"group_id": group_id, "user_id": ana.user["id"], "sha256": hashlib.sha256(body).hexdigest(),
         "recorded_at": "2026-07-09T21:41:00Z", "recorded_at_source": "fan", "status": "waiting",
         "event_id": EVENT_ID, "sync": None, "master_start_s": None}


def test_the_files_own_time_is_kept_when_the_fan_gives_none(env, fan, tmp_path):
    ana = fan("ana")
    group_id = crew(ana)
    path = tmp_path / "tagged.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=duration=1:size=64x64:rate=10",
                    "-f", "lavfi", "-i", "sine=duration=1", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    "-shortest", "-metadata", "creation_time=2026-07-09T21:41:00Z", str(path)], check=True)
    assert drop(ana, group_id, path.read_bytes()).status_code == 201
    assert (rows()[0]["recorded_at"], rows()[0]["recorded_at_source"]) == ("2026-07-09T21:41:00Z", "file")


@pytest.mark.parametrize("name,expected", [("clip.txt", (400, "bad_type")), (".mp4", (400, "bad_type")),
                                           ("clip.mp4", None)])
def test_the_type_is_checked_before_anything_is_stored(env, fan, name, expected):
    ana = fan("ana")
    group_id = crew(ana)
    r = drop(ana, group_id, video(env.tmp), name=name)
    if expected:
        assert code(r) == expected
        assert rows() == [] and stored_files() == []
    else:
        assert r.status_code == 201


def test_body_errors_store_nothing(env, fan, monkeypatch):
    ana = fan("ana")
    group_id = crew(ana)
    assert code(drop(ana, group_id, b"")) == (400, "empty_upload")
    assert code(drop(ana, group_id, b"this is not a video")) == (400, "unreadable_video")
    assert code(drop(ana, group_id, video(env.tmp, sound=False))) == (400, "needs_audio_and_video")
    monkeypatch.setattr(api, "MAX_UPLOAD_BYTES", 1000)
    r = drop(ana, group_id, video(env.tmp))
    assert code(r) == (413, "too_large")
    assert rows() == [] and stored_files() == [] and env.queued == []


@pytest.mark.parametrize("recorded_at", ["yesterday", "2026-07-10T00:41:00", "2019-07-10T00:41:00+03:00"])
def test_bad_recorded_at_is_400_before_anything_is_stored(env, fan, recorded_at):
    ana = fan("ana")
    group_id = crew(ana)
    assert code(drop(ana, group_id, video(env.tmp), recorded_at=recorded_at)) == (400, "bad_recorded_at")
    assert rows() == [] and stored_files() == []


@pytest.mark.parametrize("why", ["no event at that time", "no ready reference", "a festival without events"])
def test_no_reference_is_409_before_anything_is_stored(env, fan, monkeypatch, why):
    ana = fan("ana")
    group_id = crew(ana, festival="galaxia" if why == "a festival without events" else "beachplease")
    params = {"recorded_at": "2026-08-01T22:00:00+03:00"} if why == "no event at that time" else {}
    if why == "no ready reference":                    # the event is there, its reference is not ready (yet)
        with_events(monkeypatch, [replace(TEST_EVENT, reference="processing")], env.tmp / "unused.json")
    read = []
    monkeypatch.setattr(api, "save_upload", lambda request, path: read.append(path))     # never reached
    r = drop(ana, group_id, video(env.tmp), **params)
    assert code(r) == (409, "no_reference")
    assert read == [] and rows() == [] and stored_files() == [] and env.queued == []
    assert not (api.RUNS_DIR / "groups").exists()


def test_a_crew_of_an_unknown_festival_is_400(env, fan):
    ana = fan("ana")
    group_id = crew(ana)
    db.connect().execute("UPDATE groups SET festival = 'untold' WHERE id = ?", (group_id,))
    assert code(drop(ana, group_id, video(env.tmp))) == (400, "unknown_festival")
    assert rows() == [] and stored_files() == []


def test_the_same_video_twice_is_409_duplicate_clip_with_the_crews_copy(env, fan):
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = crew(ana, bogdan)
    body = video(env.tmp)
    first = drop(ana, group_id, body).json()["id"]
    r = drop(bogdan, group_id, body, name="other_name.mov")                          # same bytes, another name
    assert r.status_code == 409
    assert r.json() == {"detail": "this video is already in the crew", "code": "duplicate_clip", "clip_id": first}
    assert [row["id"] for row in rows()] == [first] and env.queued == [first]
    assert len(stored_files()) == 2                                                   # the first video and its poster
    assert drop(ana, crew(ana), body).status_code == 201                              # another crew may have it too


def insert_clips(group_id: str, user_id: str, n: int, folder: Path, **values) -> list[str]:
    """n videos straight into the table (no files needed), one second apart."""
    ids = []
    for i in range(n):
        clip_id = f"gc_fill{i:04d}"
        row = {"id": clip_id, "group_id": group_id, "user_id": user_id, "original_name": f"{i}.mp4",
               "path": str(folder / clip_id / f"{i}.mp4"), "sha256": f"fill{i}-{group_id}", "duration_s": 10.0,
               "status": "waiting", "added_at": f"2026-07-09T21:{i // 60:02d}:{i % 60:02d}Z", **values}
        db.connect().execute(f"INSERT INTO group_clips ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                             tuple(row.values()))
        ids.append(clip_id)
    return ids


def test_the_21st_video_is_409_group_clip_limit_before_it_is_stored(env, fan):
    ana = fan("ana")
    group_id = crew(ana)
    insert_clips(group_id, ana.user["id"], 20, env.tmp)
    r = drop(ana, group_id, video(env.tmp))
    assert r.json() == {"detail": "the crew already has 20 videos", "code": "group_clip_limit"}
    assert r.status_code == 409 and len(rows()) == 20 and stored_files() == []


def test_two_uploads_racing_for_the_20th_place_only_one_gets_in(env, fan, monkeypatch):
    """19 videos, 2 members drop one each at the same moment. Both pass the early check (a barrier holds them there
    until both have), and counting takes a while: without the lock both would count 19. With BEGIN IMMEDIATE the
    second waits for the first, counts 20 and gets group_clip_limit; its file is removed."""
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = crew(ana, bogdan)
    insert_clips(group_id, ana.user["id"], 19, env.tmp)
    barrier = threading.Barrier(2, timeout=10)
    real_check, real_count = group_clips.check_room, group_clips._count

    def check_then_wait(gid):
        real_check(gid)
        barrier.wait()

    def count_slowly(conn, gid):
        n = real_count(conn, gid)
        time.sleep(0.3)
        return n

    monkeypatch.setattr(group_clips, "check_room", check_then_wait)
    monkeypatch.setattr(group_clips, "_count", count_slowly)
    bodies = {ana: video(env.tmp, 440), bogdan: video(env.tmp, 660)}
    answers = []
    threads = [threading.Thread(target=lambda b=b: answers.append(drop(b, group_id, bodies[b]))) for b in bodies]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert sorted(r.status_code for r in answers) == [201, 409]
    assert [r.json()["code"] for r in answers if r.status_code == 409] == ["group_clip_limit"]
    assert len(rows()) == 20 and len(env.queued) == 1
    winner = next(r.json()["id"] for r in answers if r.status_code == 201)
    assert {p.parent.name for p in stored_files()} == {winner}


def test_a_member_who_left_during_the_upload_gets_404_and_nothing_is_kept(env, fan, monkeypatch):
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = crew(ana, bogdan)
    real_facts = group_clips.file_facts

    def leave_meanwhile(path):
        groups.leave(group_id, bogdan.user["id"])
        return real_facts(path)

    monkeypatch.setattr(group_clips, "file_facts", leave_meanwhile)
    assert code(drop(bogdan, group_id, video(env.tmp))) == (404, "not_found")
    assert rows() == [] and stored_files() == [] and env.queued == []


# --- SYNC on the worker ---------------------------------------------------------------------------------------------

def dropped(env, fan, **params) -> tuple[TestClient, str, str]:
    ana = fan("ana")
    group_id = crew(ana)
    r = drop(ana, group_id, video(env.tmp), **params)
    assert r.status_code == 201, r.text
    return ana, group_id, r.json()["id"]


def test_sync_ok_places_the_video(env, fan, monkeypatch, stand_in):
    calls = []
    monkeypatch.setattr(SYNC, "run", fake_sync("ok", 12.5, calls=calls))
    ana, group_id, clip_id = dropped(env, fan)
    seen = []
    real_save = group_clips._save
    monkeypatch.setattr(group_clips, "_save", lambda *a, **k: seen.append(rows()[0]["status"]) or real_save(*a, **k))
    group_clips.sync_clip(clip_id)
    assert seen == ["syncing"]
    row = rows()[0]
    assert (row["status"], row["event_id"], row["master_start_s"]) == ("placed", EVENT_ID, 12.5)
    assert row["master_end_s"] == pytest.approx(12.5 + row["duration_s"], abs=1e-6)
    assert json.loads(row["sync"]) == {"status": "ok", "confidence": 0.97, "artist": "Yeat", "song": "Talk",
                                       "section": "chorus", "reason": None}
    assert [(c["clip"], c["metadata_path"], c["plot"]) for c in calls] == \
        [(Path(row["path"]), stand_in["metadata"], False)]
    written = json.loads((Path(row["path"]).parent / "sync.json").read_text())
    assert (written["status"], written["event_id"], "_run_dir" in written) == ("ok", EVENT_ID, False)
    [clip] = ana.get(f"/api/groups/{group_id}/timeline").json()["clips"]
    assert (clip["status"], clip["master_start_s"], clip["sync"]) == \
        ("placed", 12.5, {"status": "ok", "confidence": 0.97, "artist": "Yeat", "song": "Talk", "section": "chorus"})


@pytest.mark.parametrize("status", ["unsure", "not_found"])
def test_sync_unsure_or_not_found_is_not_placed_with_the_reason(env, fan, monkeypatch, status):
    monkeypatch.setattr(SYNC, "run", fake_sync(status, 7.0 if status == "unsure" else None, reason="another place"))
    ana, group_id, clip_id = dropped(env, fan)
    group_clips.sync_clip(clip_id)
    row = rows()[0]
    assert (row["status"], row["master_start_s"], row["master_end_s"]) == ("not_placed", None, None)
    assert json.loads(row["sync"])["reason"] == "another place"
    [clip] = ana.get(f"/api/groups/{group_id}/timeline").json()["clips"]
    assert (clip["status"], clip["sync"]["status"], clip["master_start_s"]) == ("not_placed", status, None)


def test_a_crash_in_sync_fails_the_video_and_is_logged(env, fan, monkeypatch, caplog):
    monkeypatch.setattr(SYNC, "run", fake_sync(error=RuntimeError("no sound")))
    ana, group_id, clip_id = dropped(env, fan)
    with caplog.at_level("ERROR"):
        group_clips.sync_clip(clip_id)
    row = rows()[0]
    assert (row["status"], json.loads(row["sync"])) == ("failed", {"error": "RuntimeError: no sound"})
    assert f"SYNC failed on video {clip_id}" in caplog.text and "no sound" in caplog.text
    [clip] = ana.get(f"/api/groups/{group_id}/timeline").json()["clips"]
    assert (clip["status"], clip["sync"]) == ("failed", None)


def test_a_reference_gone_before_sync_is_not_placed(env, fan, monkeypatch):
    ana, group_id, clip_id = dropped(env, fan)
    with_events(monkeypatch, [], env.tmp / "unused.json")
    group_clips.sync_clip(clip_id)
    row = rows()[0]
    assert row["status"] == "not_placed" and "no event with an official recording" in json.loads(row["sync"])["reason"]


def test_sync_searches_the_candidate_events_newest_first_until_one_places_it(env, fan, monkeypatch, tmp_path):
    """Two events (stages) are candidates: the newest's reference does not have the video, the other's does."""
    small_meta, main_meta = tmp_path / "small.json", tmp_path / "main.json"
    small = replace(TEST_EVENT, id="small-stage", stage="Small Stage", starts_at=TEST_EVENT.starts_at.replace(hour=21))
    with_events(monkeypatch, [TEST_EVENT, small], {"small-stage": small_meta, EVENT_ID: main_meta})
    calls = []
    monkeypatch.setattr(SYNC, "run", fake_sync(calls=calls, by_metadata={small_meta: ("not_found", None, "nowhere"),
                                                                         main_meta: ("ok", 3.25, None)}))
    ana, group_id, clip_id = dropped(env, fan)
    assert rows()[0]["event_id"] is None                       # two candidates at upload
    group_clips.sync_clip(clip_id)
    assert [c["metadata_path"] for c in calls] == [small_meta, main_meta]
    row = rows()[0]
    assert (row["status"], row["event_id"], row["master_start_s"]) == ("placed", EVENT_ID, 3.25)


def test_a_video_removed_while_sync_runs_leaves_no_files(env, fan, monkeypatch):
    def remove_meanwhile(clip, metadata_path=None, run_dir=None, plot=True):
        group_clips.delete(group_id, clip_id, ana.user["id"])
        return fake_sync()(clip, metadata_path, run_dir, plot)              # writes sync.json: the folder is back

    monkeypatch.setattr(SYNC, "run", remove_meanwhile)
    ana, group_id, clip_id = dropped(env, fan)
    group_clips.sync_clip(clip_id)
    assert rows() == [] and stored_files() == []
    group_clips.sync_clip(clip_id)                                          # a stale job does nothing


def test_a_restart_queues_waiting_and_syncing_videos_again_first_added_first(tmp_path, monkeypatch, stand_in, db):
    db.execute("INSERT INTO users (id, email, password_hash, created_at, password_changed_at)"
               " VALUES ('u_1', 'a@example.com', 'x', 't', 't')")
    db.execute("INSERT INTO groups VALUES ('g_1', 'Gașca', 'beachplease', 'u_1', 'K7Q29MZD', 't')")
    statuses = ["placed", "syncing", "failed", "waiting", "not_placed"]
    ids = insert_clips("g_1", "u_1", 5, tmp_path)
    for clip_id, status in zip(ids, statuses):
        db.execute("UPDATE group_clips SET status = ? WHERE id = ?", (status, clip_id))
    queued = _env(tmp_path, monkeypatch, stand_in, record_jobs=True)
    with TestClient(api.app):
        pass
    assert queued == [ids[1], ids[3]]
    assert [r["status"] for r in rows()] == ["placed", "waiting", "failed", "waiting", "not_placed"]


def test_the_restart_requeue_skips_a_database_without_the_table(temp_database):
    assert group_clips.requeue_unfinished() == []                # e.g. an API test started with other migrations


# --- the timeline ---------------------------------------------------------------------------------------------------

def clip(id: str, start: float, end: float, event: str = EVENT_ID) -> dict:
    return {"id": id, "event_id": event, "master_start_s": start, "master_end_s": end}


def pieces(*placed) -> list[tuple]:
    return [(p["start_s"], p["end_s"], p["clip_ids"]) for p in group_clips.overlaps(list(placed))]


def test_overlaps_split_where_the_set_of_videos_changes():
    # the places of fan_01 ... fan_04 (footage/ground_truth.json)
    a, b, c, d = clip("a", 1.0, 25.0), clip("b", 3.0, 23.0), clip("c", 12.0, 22.4), clip("d", 12.0, 22.4)
    assert pieces(a, b, c, d) == [(3.0, 12.0, ["a", "b"]), (12.0, 22.4, ["a", "b", "c", "d"]),
                                  (22.4, 23.0, ["a", "b"])]
    assert pieces(a, b) == [(3.0, 23.0, ["a", "b"])]
    assert pieces(d, a) == [(12.0, 22.4, ["d", "a"])]                    # clip_ids keep the order given


def test_no_overlap_when_videos_are_apart_touch_or_alone():
    assert pieces() == [] and pieces(clip("a", 0, 10)) == []
    assert pieces(clip("a", 0, 10), clip("b", 11, 20)) == []
    assert pieces(clip("a", 0, 10), clip("b", 10, 20)) == []            # one ends where the other starts


def test_a_video_inside_another():
    assert pieces(clip("a", 0, 10), clip("b", 2, 5)) == [(2.0, 5.0, ["a", "b"])]


def test_boundaries_less_than_1_ms_apart_are_one():
    """SYNC places two phones that started together a few microseconds apart: no sliver between them."""
    a, b = clip("a", 1.000003, 25.000003), clip("b", 3.0, 23.0)
    c, d = clip("c", 12.00003, 22.40003), clip("d", 11.99998, 22.39998)
    got = pieces(a, b, c, d)
    assert [ids for _, _, ids in got] == [["a", "b"], ["a", "b", "c", "d"], ["a", "b"]]
    assert [s for s, _, _ in got] == pytest.approx([3.0, 12.0, 22.4], abs=1e-4)
    assert [e for _, e, _ in got] == pytest.approx([12.0, 22.4, 23.0], abs=1e-4)
    assert pieces(clip("a", 0, 10), clip("b", 9.9995, 20)) == []        # 0.5 ms of overlap: the same boundary
    assert pieces(clip("a", 0, 10), clip("b", 9.998, 20)) == [(9.998, 10.0, ["a", "b"])]


def test_videos_of_different_events_never_overlap():
    assert pieces(clip("a", 0, 10, "night-3"), clip("b", 0, 10, "night-4")) == []
    assert pieces(clip("a", 0, 10, "n3"), clip("b", 5, 10, "n4"), clip("c", 5, 15, "n4")) == [(5.0, 10.0, ["b", "c"])]


def test_longest_shared_is_one_videos_stretch_with_a_friend():
    # a records 2-8 s with a friend the whole time, though the set of friends changes at 4 and 6 s
    nested = group_clips.overlaps([clip("a", 0, 10), clip("b", 2, 8), clip("c", 4, 6)])
    assert group_clips.longest_shared(nested) == 6.0
    # a chain: 2+ phones record from 1 to 4 s, but no single phone records 3 s of it with a friend
    chain = group_clips.overlaps([clip("a", 0, 2), clip("b", 1, 3), clip("c", 2, 4), clip("d", 3, 5)])
    assert [(p["start_s"], p["end_s"]) for p in chain] == [(1, 2), (2, 3), (3, 4)]
    assert group_clips.longest_shared(chain) == 2.0


def placed(*spans, status: str = "placed", event: str = EVENT_ID) -> list[dict]:
    return [{**clip(f"c{i}", a, b, event), "status": status} for i, (a, b) in enumerate(spans)]


@pytest.mark.parametrize("clips,reason", [
    ([], "Drop at least 2 videos filmed at the same moment"),
    (placed((0, 10)), "Drop at least 2 videos filmed at the same moment"),
    (placed((0, 10), (0, 10), status="waiting"), "No video is placed on the concert yet"),
    (placed((0, 10)) + placed((0, 10), status="not_placed"), "Only one video is placed"),
    (placed((0, 10), event="n3") + [{**placed((0, 10), event="n4")[0], "id": "x"}],
     "Your placed videos are from different events"),
    (placed((0, 10), (8, 20)), "Your videos do not overlap for 3 s"),
    (placed((0, 10), (7.001, 20)), "Your videos do not overlap for 3 s"),
    (placed((0, 2), (1, 3), (2, 4), (3, 5)), "Your videos do not overlap for 3 s"),
    (placed((0, 10), (7, 20)), None),                                     # exactly 3 s
    (placed((0, 10), (0, 10)) + placed((0, 10), status="syncing"), None),
])
def test_can_combine_and_why_not(clips, reason):
    pieces_ = group_clips.overlaps([c for c in clips if c["status"] == "placed"])
    assert group_clips.why_not(clips, pieces_) == reason


def test_the_timeline_shows_every_members_videos_without_emails(env, fan, monkeypatch):
    ana, bogdan = fan("ana", display_name="Ana"), fan("bogdan")
    group_id = crew(ana, bogdan)
    first = drop(ana, group_id, video(env.tmp, 440)).json()["id"]
    second = drop(bogdan, group_id, video(env.tmp, 660), name="b.mp4").json()["id"]
    r = bogdan.get(f"/api/groups/{group_id}/timeline")
    assert r.status_code == 200
    body = r.json()
    assert set(body) == TIMELINE_KEYS and body["edits"] == [] and body["overlaps"] == []
    assert (body["can_combine"], body["why_not"]) == (False, "No video is placed on the concert yet")
    assert [(c["id"], c["user"]["display_name"], c["mine"]) for c in body["clips"]] == \
        [(first, "Ana", False), (second, f"Fan #{bogdan.user['id'][-4:]}", True)]
    assert "@" not in r.text and "@" not in drop(ana, group_id, video(env.tmp, 880)).text

    monkeypatch.setattr(SYNC, "run", fake_sync("ok", 10.0))
    for clip_id in (first, second):
        group_clips.sync_clip(clip_id)
    body = ana.get(f"/api/groups/{group_id}/timeline").json()
    end = 10.0 + rows()[0]["duration_s"]
    assert body["overlaps"] == [{"start_s": 10.0, "end_s": pytest.approx(end, abs=1e-6), "clip_ids": [first, second]}]
    assert (body["can_combine"], body["why_not"]) == (False, "Your videos do not overlap for 3 s")   # 1 s videos


# --- the video, the poster, removing --------------------------------------------------------------------------------

def test_every_member_can_play_a_video_with_range(env, fan):
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = crew(ana, bogdan)
    body = video(env.tmp)
    clip = drop(ana, group_id, body).json()
    r = bogdan.get(clip["video_url"])
    assert (r.status_code, r.content, r.headers["content-type"]) == (200, body, "video/mp4")
    r = bogdan.get(clip["video_url"], headers={"Range": "bytes=10-109"})
    assert r.status_code == 206 and r.content == body[10:110]
    assert r.headers["content-range"] == f"bytes 10-109/{len(body)}"
    r = bogdan.get(clip["poster_url"])
    assert (r.status_code, r.headers["content-type"], r.content[:2]) == (200, "image/jpeg", b"\xff\xd8")


def test_a_video_without_a_poster_is_404_for_the_poster(env, fan):
    ana = fan("ana")
    group_id = crew(ana)
    clip = drop(ana, group_id, video(env.tmp)).json()
    (api.RUNS_DIR / "groups" / group_id / clip["id"] / "poster.jpg").unlink()
    assert code(ana.get(clip["video_url"].replace("/video", "/poster.jpg"))) == (404, "not_found")
    assert ana.get(f"/api/groups/{group_id}/timeline").json()["clips"][0]["poster_url"] is None


def test_a_member_removes_their_own_video_not_a_friends(env, fan):
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = crew(ana, bogdan)
    mine = drop(ana, group_id, video(env.tmp, 440)).json()["id"]
    theirs = drop(bogdan, group_id, video(env.tmp, 660)).json()["id"]
    r = ana.delete(f"/api/groups/{group_id}/clips/{theirs}")
    assert r.json() == {"detail": "only the member who dropped this video can remove it", "code": "not_yours"}
    assert r.status_code == 403
    assert ana.delete(f"/api/groups/{group_id}/clips/{mine}").status_code == 204
    assert [row["id"] for row in rows()] == [theirs]
    assert not (api.RUNS_DIR / "groups" / group_id / mine).exists()
    assert (api.RUNS_DIR / "groups" / group_id / theirs).exists()
    assert code(ana.delete(f"/api/groups/{group_id}/clips/{mine}")) == (404, "not_found")      # already gone


def test_leaving_removes_the_leavers_videos_and_the_last_member_removes_all(env, fan):
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = crew(ana, bogdan)
    mine = drop(ana, group_id, video(env.tmp, 440)).json()["id"]
    theirs = [drop(bogdan, group_id, video(env.tmp, tone)).json()["id"] for tone in (660, 880)]
    folder = api.RUNS_DIR / "groups" / group_id
    assert bogdan.delete(f"/api/groups/{group_id}/members/me").status_code == 204
    assert [row["id"] for row in rows()] == [mine]
    wait_until(lambda: not any((folder / t).exists() for t in theirs))
    assert (folder / mine).exists()

    assert ana.delete(f"/api/groups/{group_id}/members/me").status_code == 204
    assert rows() == []
    wait_until(lambda: not folder.exists())
    assert stored_files() == []


def test_a_rolled_back_leave_keeps_the_files(env, fan):
    ana = fan("ana")
    group_id = crew(ana)
    clip_id = drop(ana, group_id, video(env.tmp)).json()["id"]
    with pytest.raises(RuntimeError):
        with db.transaction():
            groups.remove_clips(group_id, ana.user["id"])
            assert rows() == []
            raise RuntimeError("the leave failed after the clips")
    time.sleep(0.5)                                         # the helper thread has had its turn
    assert [row["id"] for row in rows()] == [clip_id]
    assert (api.RUNS_DIR / "groups" / group_id / clip_id / "clip.mp4").exists()


# --- end to end with the real SYNC ----------------------------------------------------------------------------------

def settle(browser: TestClient, group_id: str, timeout: float = 180.0) -> dict:
    """The timeline once no video is waiting or syncing."""
    end = time.monotonic() + timeout
    while True:
        body = browser.get(f"/api/groups/{group_id}/timeline").json()
        if all(c["status"] not in ("waiting", "syncing") for c in body["clips"]):
            return body
        assert time.monotonic() < end, f"SYNC did not finish: {[c['status'] for c in body['clips']]}"
        time.sleep(0.25)


def expected_overlaps(spans: dict[str, tuple[float, float]]) -> list[tuple[float, float, set[str]]]:
    """The overlaps of known spans, by brute force on every boundary (independent of group_clips.overlaps)."""
    points = sorted({t for span in spans.values() for t in span})
    out = []
    for a, b in zip(points, points[1:]):
        names = {n for n, (s, e) in spans.items() if s <= a and b <= e}
        if len(names) < 2:
            continue
        if out and out[-1][2] == names and out[-1][1] == a:
            out[-1] = (out[-1][0], b, names)
        else:
            out.append((a, b, names))
    return out


def crew_drop_and_check(browsers: list[TestClient], files: dict[str, Path], spans: dict[str, tuple[float, float]],
                        unrelated: Path | None = None) -> dict:
    """Members drop the files (alternating), SYNC runs on the worker; master places and overlaps are checked against
    the known spans within 1 ms. Returns the settled timeline."""
    group_id = crew(*browsers)
    ids = {}
    for i, (name, path) in enumerate(files.items()):
        r = drop(browsers[i % len(browsers)], group_id, path.read_bytes(), name=f"{name}.mp4")
        assert r.status_code == 201, r.text
        ids[name] = r.json()["id"]
    if unrelated:
        ids["unrelated"] = drop(browsers[-1], group_id, unrelated.read_bytes(), name="unrelated.mp4").json()["id"]
    body = settle(browsers[0], group_id)
    by_id = {c["id"]: c for c in body["clips"]}
    for name, (start, end) in spans.items():
        c = by_id[ids[name]]
        assert c["status"] == "placed", (name, c)
        assert c["master_start_s"] == pytest.approx(start, abs=1e-3), name
        assert c["master_end_s"] == pytest.approx(end, abs=1e-3), name
    if unrelated:
        assert (by_id[ids["unrelated"]]["status"], by_id[ids["unrelated"]]["sync"]["status"]) == \
            ("not_placed", "not_found")
    name_of = {v: k for k, v in ids.items()}
    got = [(o["start_s"], o["end_s"], {name_of[i] for i in o["clip_ids"]}) for o in body["overlaps"]]
    want = expected_overlaps(spans)
    assert [names for _, _, names in got] == [names for _, _, names in want]
    for (a, b, _), (x, y, _) in zip(got, want):
        assert a == pytest.approx(x, abs=1e-3) and b == pytest.approx(y, abs=1e-3)
    assert (body["can_combine"], body["why_not"]) == (True, None)
    assert "@" not in json.dumps(body)
    body["_ids"] = ids
    return body


def test_end_to_end_the_stand_in_phones_land_where_they_were_filmed(live, stand_in):
    """2 members drop 4 stand-in phones and an unrelated clip; the real SYNC runs on the shared worker."""
    ana, bogdan = _signup("ana", "Ana"), _signup("bogdan")
    body = crew_drop_and_check([ana, bogdan], stand_in["phones"], stand_in["spans"], stand_in["unrelated"])
    for row in rows():
        folder = Path(row["path"]).parent
        written = json.loads((folder / "sync.json").read_text())
        assert written["status"] == ("not_found" if row["id"] == body["_ids"]["unrelated"] else "ok")
        assert row["event_id"] == EVENT_ID


@needs_footage
def test_end_to_end_fan_01_to_fan_04_overlap_as_in_the_ground_truth(tmp_path, monkeypatch):
    """BE-11's done-when: dropping fan_01 ... fan_04 gives the overlaps of footage/ground_truth.json within 1 ms."""
    monkeypatch.setattr(api, "RUNS_DIR", tmp_path / "web")
    with_events(monkeypatch, [TEST_EVENT], ROOT / "footage" / "metadata.json")
    worker = ThreadPoolExecutor(max_workers=1)
    monkeypatch.setattr(api, "worker", worker)
    truth = json.loads((ROOT / "footage" / "ground_truth.json").read_text())["fans"]
    files = {f"fan_0{i}": ROOT / "footage" / "fans" / f"fan_0{i}.mp4" for i in range(1, 5)}
    spans = {}
    for name, path in files.items():
        info = probe(str(path))
        start = truth[name]["master_offset_s"]
        spans[name] = (start, start + min(info["video"]["duration"], info["audio"]["duration"]))
    with TestClient(api.app):
        crew_drop_and_check([_signup("ana"), _signup("bogdan")], files, spans)
    worker.shutdown(wait=True)
