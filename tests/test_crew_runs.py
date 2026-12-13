"""Crew edits (BE-13, glow/crew_runs.py) through real requests: POST /api/groups/{id}/runs and its errors (401, 403,
404, 409 cannot_combine with BE-11's why_not and why_not_code, 409 crew_run_in_progress, also for two members pressing
at once), the edit as a `clips` row and its linked videos, who reads it (every current member and the staff member it
is assigned to; a member who left and a non-member get 404), retry (any current member, one crew edit at a time), the
raw videos of a member who removed theirs or left, the last member leaving, the crew ClipSummary, "my clips", the
TikTok post of a crew edit, perks, the restart and the migration.

Most tests place the videos with a stand-in SYNC and record the editing queue's jobs instead of running them; the
crew edit's job (glow.api.process, which sends a crew edit to crew_runs.process) runs with a stand-in for
orchestrator.run_crew. test_a_crew_edit_streams_on_the_shared_worker runs it on the real editing Worker; the slow
test (pytest -m slow, about 2 minutes) runs the real SYNC and CREW chain, render and checks included, on the stand-in
phones of tests/group_clips_cases.py.
"""
from __future__ import annotations

import errno
import json
import logging
import shutil
import sqlite3
import threading
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from glow import api, assign, clips, crew_runs, db, festivals, group_clips, orchestrator, perks, users
from glow.agents import crew as CREW
from glow.agents import sync as SYNC
from glow.media import show_path, write_frame
from glow.worker import Worker
from tests.test_api import sse_events
from tests.test_group_clips import (EVENT_ID, PASSWORD, TEST_EVENT, _env, _signup, code, crew, drop, fake_sync,
                                    real_worker, settle, stand_in, video, wait_until, with_events)  # noqa: F401
from tests.test_posts import CANONICAL
from tests.test_posts_api import tiktok  # noqa: F401 (a fixture: TikTok without the network)

EVENT_STEP = {"step": "event", "state": "done",
              "line": "Beach, Please! · Main Stage · Noaptea 4 · crew edit of 2 videos"}
SUMMARY_KEYS = {"id", "kind", "original_name", "festival", "event", "recorded_at", "status", "ok", "error",
                "created_at", "finished_at", "duration_s", "sync", "caption", "poster_url", "before_url", "after_url",
                "download_url", "posts", "started_by_me", "error_code"}
IN_PROGRESS = {"detail": "your crew's edit is already being made: follow it", "code": "crew_run_in_progress"}


# --- fixtures and helpers -------------------------------------------------------------------------------------------

def keep_metadata(monkeypatch, metadata: Path) -> None:
    """festivals.metadata_for on the stand-in's metadata, writing it to `out` when given, as the real one does."""
    def metadata_for(event, out=None):
        if out is None:
            return Path(metadata)
        shutil.copyfile(metadata, out)
        return Path(out)
    monkeypatch.setattr(festivals, "metadata_for", metadata_for)


@pytest.fixture
def env(tmp_path, monkeypatch, stand_in):
    """The API started as in production, the test event ready. Jobs are recorded, not run: the editing queue's (solo
    clips and crew edits, api.queue) in env.queued, the video SYNCs in env.syncs."""
    syncs = _env(tmp_path, monkeypatch, stand_in, record_jobs=True)
    keep_metadata(monkeypatch, stand_in["metadata"])
    queued = []
    monkeypatch.setattr(api, "queue", queued.append)
    with TestClient(api.app) as client:
        yield SimpleNamespace(client=client, queued=queued, syncs=syncs, tmp=tmp_path, metadata=stand_in["metadata"])


@pytest.fixture
def fan(env):
    """fan("ana") signs a new fan up in a browser of their own; `.user` is their User."""
    return _signup


def staff(name: str) -> TestClient:
    """A staff account (python -m glow.users add-staff) signed in in a browser of its own."""
    browser = TestClient(api.app)
    browser.user = users.create_user(f"{name}@beachplease.ro", PASSWORD, role="staff", display_name=name.title())
    assert browser.post("/api/auth/login", json={"email": f"{name}@beachplease.ro", "password": PASSWORD}).status_code \
        == 200
    return browser


def place(env, monkeypatch, group_id: str, drops: list[tuple[TestClient, float]], seconds: float = 6.0) -> list[str]:
    """Each (member, master start) drops a video of `seconds`, which a stand-in SYNC places there. Their ids. A stand-in
    SYNC keeps no beat grid, so BE-11's can_combine asks for 4 s of overlap."""
    ids = []
    for k, (browser, start) in enumerate(drops):
        r = drop(browser, group_id, video(env.tmp, 440 + 110 * k, seconds), name=f"phone_{k}.mp4")
        assert r.status_code == 201, r.text
        monkeypatch.setattr(SYNC, "run", fake_sync("ok", start))
        group_clips.sync_clip(r.json()["id"])
        ids.append(r.json()["id"])
    return ids


def ready_crew(env, monkeypatch, *members: TestClient) -> str:
    """A crew of the members that can combine: the first and the last member's videos overlap for 5.5 s (master
    10.0-16.0 and 10.5-16.5)."""
    group_id = crew(*members)
    place(env, monkeypatch, group_id, [(members[0], 10.0), (members[-1], 10.5)])
    return group_id


def start(browser: TestClient, group_id: str):
    return browser.post(f"/api/groups/{group_id}/runs")


def crew_rows() -> list[dict]:
    return db.connect().execute("SELECT * FROM clips WHERE kind = 'crew' ORDER BY created_at, rowid").fetchall()


def run_folders() -> list[str]:
    """Everything under runs/web/ (staging folders included) but the crews' video folders (runs/web/groups/)."""
    return sorted(p.name for p in api.RUNS_DIR.iterdir() if p.name != "groups") if api.RUNS_DIR.exists() else []


def links(run_id: str) -> list[str]:
    folder = api.RUNS_DIR / run_id / "upload"
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def fake_run_crew(calls: list | None = None, error: Exception | None = None, soundtrack: int = 1, during=None,
                  unused: tuple[int, ...] = ()):
    """Stands in for orchestrator.run_crew: two steps (and `during()` between them), then what the real one leaves in
    the run folder (the soundtrack's sync.json and sent.json in its clips/ folder, edit.edl.json with every video as a
    source and a segment of each but the `unused` ones, crew.json, hook.json, glow.json, final.mp4: a copy of the first
    video) and its report, or the error."""
    def run_crew(clips_, run_dir, on_step=lambda e: None, metadata_path=None, render=True, log=print):
        paths = [Path(c) for c in clips_]
        if calls is not None:
            calls.append({"clips": paths, "run_dir": Path(run_dir), "metadata_path": Path(metadata_path)})
        on_step({"step": "sync", "state": "started"})
        if during:
            during()
        if error:
            raise error
        folder = CREW.clip_dir(run_dir, soundtrack, paths[soundtrack])
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "sync.json").write_text(json.dumps({"status": "ok", "artist": "Yeat", "song": "FE!N",
                                                      "section": "chorus", "confidence": 0.9}))
        (folder / "sent.json").write_text(json.dumps({"agent": "SENT", "peaks": []}))
        key = lambda p: f"fan:{p.name}"                                         # noqa: E731
        used = [k for k in range(len(paths)) if k not in unused or k == soundtrack]
        (run_dir / "edit.edl.json").write_text(json.dumps({
            "sources": {key(p): {"path": show_path(p), "kind": "fan", "master_offset_s": 10.0} for p in paths},
            "audio": {"source": key(paths[soundtrack]), "loudness_lufs": -15},
            "segments": [{"source": key(paths[k]), "in_s": 0.0, "out_s": 1.0} for k in used if k != soundtrack],
            "metrics": {"duration_s": 16.6}}))
        (run_dir / "crew.json").write_text(json.dumps({"clips": [
            {"clip": show_path(p), "used": k in used, "why_not": None if k in used else "not needed"}
            for k, p in enumerate(paths)]}))
        (run_dir / "hook.json").write_text(json.dumps({"hook": {"start_s": 0.0}, "moment": {"t": 0.5},
                                                       "caption": {"text": "POV: drop-ul la Yeat"}}))
        (run_dir / "glow.json").write_text(json.dumps({"ok": True, "lines": ["CREW: 2 angles"], "seconds": {}}))
        shutil.copyfile(paths[0], run_dir / "final.mp4")
        on_step({"step": "crew", "state": "done", "line": "CREW: 2 angles"})
        return {"ok": True, "problems": [], "checks": [{"name": "loudness", "ok": True}], "seconds": {"total": 0.1},
                "clip": show_path(paths[soundtrack]), "clips": [show_path(p) for p in paths]}
    return run_crew


def make(monkeypatch, run_id: str, **fake) -> dict:
    """Run the crew edit's job (with the stand-in CREW); the clip afterwards."""
    monkeypatch.setattr(orchestrator, "run_crew", fake_run_crew(**fake))
    crew_runs.process(run_id)
    return clips.get(run_id)


def made(env, monkeypatch, *members: TestClient) -> tuple[str, str]:
    """A crew of the members and its finished edit, started by the first member: (group_id, run_id)."""
    group_id = ready_crew(env, monkeypatch, *members)
    r = start(members[0], group_id)
    assert r.status_code == 201, r.text
    assert make(monkeypatch, r.json()["id"])["status"] == "finished"
    return group_id, r.json()["id"]


def failed(env, monkeypatch, *members: TestClient) -> tuple[str, str]:
    """Like made(), but CREW's stand-in crashes: the edit failed."""
    group_id = ready_crew(env, monkeypatch, *members)
    run_id = start(members[0], group_id).json()["id"]
    assert make(monkeypatch, run_id, error=RuntimeError("the render broke"))["status"] == "failed"
    return group_id, run_id


def video_ids(group_id: str) -> list[str]:
    return [v["id"] for v in group_clips.crew_clips(group_id)]


# --- the migration --------------------------------------------------------------------------------------------------

def test_the_migration_applies_on_an_empty_database(temp_database):
    assert "009_crew_runs.sql" in db.migrate()
    conn = db.connect()
    assert {"group_id", "error_code"} <= {c["name"] for c in conn.execute("PRAGMA table_info(clips)")}
    (fk,) = [f for f in conn.execute("PRAGMA foreign_key_list(clips)") if f["from"] == "group_id"]
    assert (fk["table"], fk["to"], fk["on_delete"]) == ("groups", "id", "SET NULL")


def test_the_migration_applies_on_top_of_every_other_migration(temp_database, tmp_path):
    folder = tmp_path / "migrations"
    folder.mkdir()
    # up to 015: 016_choir_runs.sql (BE-24) rebuilds clips with 009's columns, so it always runs after 009
    others = [f.name for n, f in db.migration_files() if f.name != "009_crew_runs.sql" and n <= 15]
    assert {"002_clips.sql", "007_groups.sql", "008_group_clips.sql", "010_staff.sql"} <= set(others)
    for name in others:
        shutil.copy(db.MIGRATIONS / name, folder / name)
    assert db.migrate(folder) == others
    conn = db.connect()
    conn.execute("INSERT INTO users (id, email, password_hash, created_at, password_changed_at)"
                 " VALUES ('u_1', 'a@example.com', 'x', 't', 't')")
    conn.execute("INSERT INTO groups VALUES ('g_1', 'Gașca', 'beachplease', 'u_1', 'K7Q29MZD', 't')")
    conn.execute("INSERT INTO clips (id, user_id, original_name, run_dir, festival, context, created_at)"
                 " VALUES ('solo_1', 'u_1', 'a.mp4', 'r', 'beachplease', '{}', 't')")
    shutil.copy(db.MIGRATIONS / "009_crew_runs.sql", folder / "009_crew_runs.sql")
    assert db.migrate(folder) == ["009_crew_runs.sql"]
    assert conn.execute("SELECT group_id, error_code FROM clips WHERE id = 'solo_1'").fetchone() == \
        {"group_id": None, "error_code": None}
    conn.execute("INSERT INTO clips (id, user_id, kind, group_id, original_name, run_dir, festival, context,"
                 " created_at) VALUES ('crew_1', 'u_1', 'crew', 'g_1', 'a.mp4', 'r', 'beachplease', '{}', 't')")
    with pytest.raises(Exception, match="FOREIGN KEY"):
        conn.execute("UPDATE clips SET group_id = 'g_nope' WHERE id = 'crew_1'")
    conn.execute("DELETE FROM groups WHERE id = 'g_1'")            # the last member left: its edits stay, crew-less
    assert [(r["id"], r["group_id"]) for r in conn.execute("SELECT id, group_id FROM clips ORDER BY id")] == \
        [("crew_1", None), ("solo_1", None)]


# --- starting a crew edit -------------------------------------------------------------------------------------------

def test_starting_needs_a_session_401(env, fan):
    group_id = crew(fan("ana"))
    assert code(env.client.post(f"/api/groups/{group_id}/runs")) == (401, "not_signed_in")


def test_a_crew_i_am_not_in_is_404_like_an_unknown_one_and_nothing_is_stored(env, fan, monkeypatch):
    ana, bogdan, cezar = fan("ana"), fan("bogdan"), fan("cezar")
    group_id = ready_crew(env, monkeypatch, ana, bogdan)
    for gid in (group_id, "g_nope00"):
        assert code(start(cezar, gid)) == (404, "not_found")
    assert crew_rows() == [] and run_folders() == [] and env.queued == []


def test_starting_needs_the_current_terms_403(env, fan, monkeypatch):
    """Like an upload: a fan who has not accepted the current terms cannot start an edit of their crew."""
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = ready_crew(env, monkeypatch, ana, bogdan)
    db.connect().execute("DELETE FROM terms_acceptances WHERE user_id = ?", (bogdan.user["id"],))
    assert code(start(bogdan, group_id)) == (403, "terms_not_accepted")
    assert crew_rows() == [] and run_folders() == [] and env.queued == []


@pytest.mark.parametrize("starts,why_not_code", [
    ([], "need_two_videos"),
    ([10.0], "need_two_videos"),
    ([10.0, 13.0], "overlap_too_short"),         # 3 s: no beat grid, so CREW's window needs 4 s (BE-11's can_combine)
])
def test_a_crew_that_cannot_combine_is_409_with_why_not_and_its_code(env, fan, monkeypatch, starts, why_not_code):
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = crew(ana, bogdan)
    place(env, monkeypatch, group_id, [((ana, bogdan)[k % 2], s) for k, s in enumerate(starts)])
    r = start(bogdan, group_id)
    why = group_clips.WHY_NOT[why_not_code]
    assert r.status_code == 409
    assert r.json() == {"why_not": why, "why_not_code": why_not_code, "detail": why, "code": "cannot_combine"}
    timeline = bogdan.get(f"/api/groups/{group_id}/timeline").json()
    assert (timeline["why_not"], timeline["why_not_code"]) == (why, why_not_code)
    assert crew_rows() == [] and run_folders() == [] and env.queued == []


def test_a_crew_edit_is_a_queued_crew_clip_of_the_member_who_started_it(env, fan, monkeypatch):
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = crew(ana, bogdan)
    first, second = place(env, monkeypatch, group_id, [(ana, 10.0), (bogdan, 10.5)])
    r = start(bogdan, group_id)
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]
    assert r.json() == {"id": run_id} and run_id.startswith(f"crew_{group_id}_")
    assert env.queued == [run_id]                     # the editing queue, with the solo clips
    (row,) = crew_rows()
    assert {k: row[k] for k in ("id", "user_id", "kind", "group_id", "original_name", "festival", "event_id",
                                "status", "ok", "started_at", "error_code")} == \
        {"id": run_id, "user_id": bogdan.user["id"], "kind": "crew", "group_id": group_id,
         "original_name": f"01_{first}.mp4", "festival": "beachplease", "event_id": EVENT_ID, "status": "queued",
         "ok": None, "started_at": None, "error_code": None}
    assert row["created_at"].endswith("Z")
    assert json.loads(row["events"]) == [EVENT_STEP]
    context = json.loads(row["context"])
    assert context["event"] == TEST_EVENT.public() and context["festival"] == "beachplease"
    assert [(v["id"], v["user_id"], v["file"], v["original_name"]) for v in context["crew"]["videos"]] == \
        [(first, ana.user["id"], f"01_{first}.mp4", "phone_0.mp4"),
         (second, bogdan.user["id"], f"02_{second}.mp4", "phone_1.mp4")]
    for video_id, name in ((first, f"01_{first}.mp4"), (second, f"02_{second}.mp4")):
        linked = Path(row["run_dir"]) / "upload" / name
        dropped = next(api.RUNS_DIR.glob(f"groups/{group_id}/{video_id}/*.mp4"))
        assert linked.read_bytes() == dropped.read_bytes() and linked.stat().st_ino == dropped.stat().st_ino
    kept = Path(row["run_dir"]) / festivals.CLIP_METADATA      # the event's metadata, kept as for a solo upload
    assert kept.read_bytes() == Path(env.metadata).read_bytes()
    assert run_folders() == [run_id]                            # no staging folder left


def test_a_simulated_event_is_labelled_in_the_event_step(env, fan, monkeypatch):
    """CLAUDE.md §4.5: the development seed's events say so, like a solo clip's event step."""
    with_events(monkeypatch, [replace(TEST_EVENT, simulated=True)], env.metadata)
    keep_metadata(monkeypatch, env.metadata)
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = ready_crew(env, monkeypatch, ana, bogdan)
    start(ana, group_id)
    assert json.loads(crew_rows()[0]["events"])[0]["line"] == \
        "Beach, Please! · Main Stage · Noaptea 4 (simulat) · crew edit of 2 videos"


def test_a_second_start_while_one_is_queued_or_processing_is_409_with_its_id(env, fan, monkeypatch):
    """US-10 AC5: the app follows the running edit. AC6: once it is done, a new version starts and the old one stays."""
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = ready_crew(env, monkeypatch, ana, bogdan)
    first = start(ana, group_id).json()["id"]
    for state in ("queued", "processing"):
        db.connect().execute("UPDATE clips SET status = ? WHERE id = ?", (state, first))
        r = start(bogdan, group_id)
        assert (r.status_code, r.json()) == (409, {"id": first, **IN_PROGRESS})
    assert [row["id"] for row in crew_rows()] == [first] and env.queued == [first]
    for state in ("failed", "finished"):
        db.connect().execute("UPDATE clips SET status = ? WHERE kind = 'crew'", (state,))
        assert start(bogdan, group_id).status_code == 201
    assert len(crew_rows()) == 3 and len(env.queued) == 3 and len(run_folders()) == 3


def test_two_members_pressing_at_once_get_one_edit(env, fan, monkeypatch):
    """Both get past the early checks at the same moment (a barrier holds them once each has its id), link their
    videos, and reading the crew's videos takes a while: without the write lock both would find no edit in progress
    when they check again. With BEGIN IMMEDIATE the second waits for the first's row, then gets crew_run_in_progress
    with its id, and its staging folder is removed."""
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = ready_crew(env, monkeypatch, ana, bogdan)
    barrier = threading.Barrier(2, timeout=10)
    real_id, real_videos = crew_runs.new_run_id, group_clips.crew_clips

    def id_then_wait(gid):
        run_id = real_id(gid)
        barrier.wait()
        return run_id

    def videos_slowly(gid):
        found = real_videos(gid)
        time.sleep(0.3)
        return found

    monkeypatch.setattr(crew_runs, "new_run_id", id_then_wait)
    monkeypatch.setattr(group_clips, "crew_clips", videos_slowly)
    answers = []
    threads = [threading.Thread(target=lambda b=b: answers.append(start(b, group_id))) for b in (ana, bogdan)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert sorted(r.status_code for r in answers) == [201, 409]
    winner = next(r.json()["id"] for r in answers if r.status_code == 201)
    assert [r.json() for r in answers if r.status_code == 409] == [{"id": winner, **IN_PROGRESS}]
    assert [row["id"] for row in crew_rows()] == [winner] and env.queued == [winner] and run_folders() == [winner]


def test_the_videos_are_linked_outside_the_write_lock(env, fan, monkeypatch):
    """Where a hard link is not possible (another file system), each video is copied: never while the edit holds
    the database's write lock, so another writer (the worker saving an event, a login) is not kept waiting."""
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = ready_crew(env, monkeypatch, ana, bogdan)
    real_copy, under_lock, writes = shutil.copyfile, [], []

    def no_link(src, dst):
        raise OSError(errno.EXDEV, "Invalid cross-device link")

    def write_elsewhere():
        try:
            db.connect().execute("UPDATE users SET display_name = 'Ana' WHERE id = ?", (ana.user["id"],))
            writes.append("ok")
        except Exception as error:
            writes.append(repr(error))
        finally:
            db.close()

    def copy(src, dst, *args, **kwargs):
        if str(dst).endswith(".mp4"):
            under_lock.append(db.connect().in_transaction)
            writer = threading.Thread(target=write_elsewhere)
            writer.start()
            writer.join(15)
        return real_copy(src, dst, *args, **kwargs)

    monkeypatch.setattr(crew_runs.os, "link", no_link)
    monkeypatch.setattr(crew_runs.shutil, "copyfile", copy)
    r = start(ana, group_id)
    assert r.status_code == 201, r.text
    assert under_lock == [False, False] and writes == ["ok", "ok"]
    run_dir = api.RUNS_DIR / r.json()["id"]
    for name, video_id in zip(links(r.json()["id"]), video_ids(group_id)):
        dropped = next(api.RUNS_DIR.glob(f"groups/{group_id}/{video_id}/*.mp4"))
        copied = run_dir / "upload" / name
        assert copied.read_bytes() == dropped.read_bytes() and copied.stat().st_ino != dropped.stat().st_ino


def test_a_video_removed_while_the_edit_starts_is_not_in_it(env, fan, monkeypatch):
    """The videos are checked again under the write lock: one removed meanwhile makes start() link the crew's videos
    again (here the crew can no longer combine: 409, and nothing is left behind)."""
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = ready_crew(env, monkeypatch, ana, bogdan)
    first = video_ids(group_id)[0]
    real_link = crew_runs._link

    def link_then_remove(videos, folder):
        files = real_link(videos, folder)
        if group_clips.crew_clips(group_id)[0]["id"] == first:
            assert ana.delete(f"/api/groups/{group_id}/clips/{first}").status_code == 204
        return files

    monkeypatch.setattr(crew_runs, "_link", link_then_remove)
    r = start(bogdan, group_id)
    assert (r.status_code, r.json()["why_not_code"]) == (409, "need_two_videos")
    assert crew_rows() == [] and run_folders() == [] and env.queued == []


def test_a_255_byte_file_name_is_kept_but_the_link_is_named_after_the_video(env, fan, monkeypatch):
    """NN_<video id>.<ext>: a legal 255-byte name plus a prefix would be too long for the file system, and HOOK picks
    a caption by the clip's name."""
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = crew(ana, bogdan)
    long_name = "a" * 251 + ".mp4"
    ids = []
    for k, (browser, at, name) in enumerate(((ana, 10.0, long_name), (bogdan, 10.5, "b.mp4"))):
        r = drop(browser, group_id, video(env.tmp, 440 + 110 * k, 6.0), name=name)
        assert r.status_code == 201, r.text
        monkeypatch.setattr(SYNC, "run", fake_sync("ok", at))
        group_clips.sync_clip(r.json()["id"])
        ids.append(r.json()["id"])
    r = start(ana, group_id)
    assert r.status_code == 201, r.text
    assert links(r.json()["id"]) == [f"01_{ids[0]}.mp4", f"02_{ids[1]}.mp4"]
    assert [v["original_name"] for v in clips.get(r.json()["id"])["context"]["crew"]["videos"]] == [long_name, "b.mp4"]


def test_the_edit_takes_the_event_can_combine_found_and_one_copy_of_a_video():
    """group_clips.combine_event (BE-11): the event whose videos CREW will not refuse, the longest shared stretch
    first; a member's second copy of the same video is not another angle."""
    def v(i, user, event, start, end):
        return {"id": f"gc_{i}", "user_id": user, "event_id": event, "status": "placed", "master_start_s": start,
                "master_end_s": end, "sync": {}}
    videos = [v(1, "u_a", "n3", 0, 10), v(2, "u_b", "n3", 4, 16), v(3, "u_a", "n4", 0, 10), v(4, "u_b", "n4", 1, 12),
              v(5, "u_a", "n4", 0, 10), {**v(6, "u_c", "n4", 0, 10), "status": "failed"}]
    assert crew_runs.choose_videos(videos) == ("n4", [videos[2], videos[3]])   # 9 s against 6 s; gc_5 is gc_3 again


# --- the job --------------------------------------------------------------------------------------------------------

def test_the_job_makes_the_edit_like_a_solo_clip(env, fan, monkeypatch):
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = ready_crew(env, monkeypatch, ana, bogdan)
    first, second = video_ids(group_id)
    run_id = start(ana, group_id).json()["id"]
    calls = []
    clip = make(monkeypatch, run_id, calls=calls)
    run_dir = api.RUNS_DIR / run_id
    assert calls == [{"clips": [run_dir / "upload" / f"01_{first}.mp4", run_dir / "upload" / f"02_{second}.mp4"],
                      "run_dir": run_dir, "metadata_path": run_dir / festivals.CLIP_METADATA}]
    assert clip["events"] == [EVENT_STEP, {"step": "sync", "state": "started"},
                              {"step": "crew", "state": "done", "line": "CREW: 2 angles"},
                              {"state": "finished", "ok": True, "problems": [], "failed_checks": [],
                               "seconds": {"total": 0.1}}]
    assert (clip["status"], clip["ok"], clip["duration_s"], clip["hook_caption"], clip["error_code"]) == \
        ("finished", True, 16.6, "POV: drop-ul la Yeat", None)
    assert clip["sync"] == {"status": "ok", "artist": "Yeat", "song": "FE!N", "section": "chorus"}  # the soundtrack's
    assert clip["original_name"] == f"02_{second}.mp4"                # the soundtrack: the "before" of the edit
    assert json.loads((run_dir / "sync.json").read_text())["song"] == "FE!N" and (run_dir / "sent.json").exists()
    write_frame(run_dir / "upload" / f"02_{second}.mp4", 0.5, env.tmp / "expected.jpg", api.POSTER_WIDTH)
    assert (run_dir / "poster.jpg").read_bytes() == (env.tmp / "expected.jpg").read_bytes()   # HOOK's moment, 0.5 s


def test_crews_refusal_fails_the_edit_with_its_reason_and_error_code(env, fan, monkeypatch, caplog):
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = ready_crew(env, monkeypatch, ana, bogdan)
    run_id = start(ana, group_id).json()["id"]
    reason = "the clips overlap for only 2.6 s on the beat; a crew edit needs at least 3 s"
    clip = make(monkeypatch, run_id, error=CREW.CrewError(reason, []))
    assert (clip["status"], clip["error"], clip["error_code"]) == ("failed", reason, "cannot_combine")
    assert clip["events"][-1] == {"state": "failed", "error": reason}
    assert f"crew edit {run_id}: CREW cannot make it: {reason}" in caplog.text
    (edit,) = ana.get(f"/api/groups/{group_id}/timeline").json()["edits"]
    assert (edit["error"], edit["error_code"]) == (reason, "cannot_combine")   # the app offers to add videos


def test_another_crash_fails_the_edit_with_its_error_and_no_code(env, fan, monkeypatch, caplog):
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = ready_crew(env, monkeypatch, ana, bogdan)
    run_id = start(ana, group_id).json()["id"]
    clip = make(monkeypatch, run_id, error=RuntimeError("the render broke"))
    assert (clip["error"], clip["error_code"]) == ("RuntimeError: the render broke", None)
    assert f"crew edit {run_id} failed" in caplog.text


@pytest.mark.parametrize("breaks", ["write_poster", "finish"])
def test_a_crash_after_crew_still_fails_the_edit_so_the_crew_is_not_blocked(env, fan, monkeypatch, breaks):
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = ready_crew(env, monkeypatch, ana, bogdan)
    run_id = start(ana, group_id).json()["id"]

    def broken(*args):
        raise RuntimeError("database is locked")

    module = api if breaks == "write_poster" else clips
    working = getattr(module, breaks)
    monkeypatch.setattr(module, breaks, broken)
    clip = make(monkeypatch, run_id)
    assert (clip["status"], clip["error"]) == ("failed", "RuntimeError: database is locked")
    monkeypatch.setattr(module, breaks, working)
    assert start(bogdan, group_id).status_code == 201       # not blocked by an edit left "processing"


def test_the_event_metadata_kept_at_the_start_is_what_the_job_uses(env, fan, monkeypatch):
    """Staff may replace the event's reference later, or the event may go from the catalogue: a retry or a restart
    edits with the reference the videos were placed on. Without the kept file the edit fails with a clear error."""
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = ready_crew(env, monkeypatch, ana, bogdan)
    first = start(ana, group_id).json()["id"]
    (api.RUNS_DIR / first / festivals.CLIP_METADATA).unlink()
    assert make(monkeypatch, first)["error"] == \
        f"LookupError: the metadata of event '{EVENT_ID}' was not kept with the edit"
    second = start(bogdan, group_id).json()["id"]
    with_events(monkeypatch, [], Path("unused"))                # the event is gone from the catalogue
    calls = []
    assert make(monkeypatch, second, calls=calls)["status"] == "finished"
    assert calls[0]["metadata_path"] == api.RUNS_DIR / second / festivals.CLIP_METADATA


def test_the_editing_queues_job_sends_a_crew_edit_to_crew_and_a_solo_clip_to_the_solo_chain(env, fan, monkeypatch):
    """glow.api.process is what the editing worker runs for every queued clip (a retry and a restart too)."""
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = ready_crew(env, monkeypatch, ana, bogdan)
    run_id = start(ana, group_id).json()["id"]
    solo_runs, crew_runs_ = [], []
    monkeypatch.setattr(orchestrator, "run", lambda clip, **kw: solo_runs.append(Path(clip)) or 1 / 0)
    monkeypatch.setattr(orchestrator, "run_crew", fake_run_crew(crew_runs_))
    api.process(run_id)
    assert solo_runs == [] and len(crew_runs_) == 1
    assert clips.get(run_id)["status"] == "finished"
    db.connect().execute("INSERT INTO clips (id, user_id, original_name, run_dir, festival, context, created_at)"
                         " VALUES ('solo_1', ?, 'a.mp4', ?, 'beachplease', '{\"candidates\": 1}', 't')",
                         (ana.user["id"], str(env.tmp / "solo_1")))
    api.process("solo_1")
    assert solo_runs == [env.tmp / "solo_1" / "upload" / "a.mp4"] and len(crew_runs_) == 1


# --- who reads a crew edit ------------------------------------------------------------------------------------------

def reads(browser: TestClient, run_id: str) -> dict[str, int]:
    """The status code of every way to read the edit."""
    urls = [f"/api/runs/{run_id}/events", f"/api/runs/{run_id}/files/final.mp4", f"/api/runs/{run_id}/files/glow.json",
            f"/api/clips/{run_id}", f"/api/clips/{run_id}/download", f"/api/clips/{run_id}/original",
            f"/api/clips/{run_id}/poster.jpg"]
    return {url: browser.get(url).status_code for url in urls}


def test_every_current_member_reads_the_edit(env, fan, monkeypatch):
    ana, bogdan, cezar = fan("ana"), fan("bogdan"), fan("cezar")
    group_id, run_id = made(env, monkeypatch, ana, bogdan, cezar)
    final = (api.RUNS_DIR / run_id / "final.mp4").read_bytes()
    soundtrack = api.RUNS_DIR / run_id / "upload" / clips.get(run_id)["original_name"]
    for member in (ana, bogdan, cezar):                     # the starter and the others alike
        assert set(reads(member, run_id).values()) == {200}
        assert sse_events(member.get(f"/api/runs/{run_id}/events").text) == clips.get(run_id)["events"]
        r = member.get(f"/api/clips/{run_id}/download")
        assert r.content == final
        assert r.headers["content-disposition"].startswith('attachment; filename="GLOW_BeachPlease_')
        assert member.get(f"/api/runs/{run_id}/files/final.mp4").content == final
        assert member.get(f"/api/clips/{run_id}/original").content == soundtrack.read_bytes()
        detail = member.get(f"/api/clips/{run_id}").json()            # a crew ClipSummary, never a StaffClip
        assert SUMMARY_KEYS <= set(detail) and "fan_label" not in detail
        assert detail["started_by_me"] is (member is ana)


def test_a_non_member_and_a_member_who_left_get_404(env, fan, monkeypatch):
    ana, bogdan, cezar, dana = fan("ana"), fan("bogdan"), fan("cezar"), fan("dana")
    group_id, run_id = made(env, monkeypatch, ana, bogdan, cezar)
    assert set(reads(dana, run_id).values()) == {404}                                  # never in the crew
    assert bogdan.delete(f"/api/groups/{group_id}/members/me").status_code == 204
    assert set(reads(bogdan, run_id).values()) == {404}                                # left
    assert ana.delete(f"/api/groups/{group_id}/members/me").status_code == 204
    assert set(reads(ana, run_id).values()) == {404}                                   # the starter left too
    assert set(reads(cezar, run_id).values()) == {200}                                 # still in it
    assert code(bogdan.get(f"/api/runs/{run_id}/events")) == (404, "not_found")
    assert code(bogdan.get(f"/api/clips/{run_id}/download")) == (404, "not_found")


def test_a_solo_clip_stays_its_owners_only(env, fan, monkeypatch):
    ana, bogdan = fan("ana"), fan("bogdan")
    crew(ana, bogdan)
    db.connect().execute("INSERT INTO clips (id, user_id, original_name, run_dir, festival, context, created_at)"
                         " VALUES ('solo_1', ?, 'a.mp4', ?, 'beachplease', '{\"event\": null}', 't')",
                         (ana.user["id"], str(env.tmp / "solo_1")))
    assert crew_runs.readable("solo_1", ana.user)["id"] == "solo_1"
    assert crew_runs.readable("solo_1", bogdan.user) is None and crew_runs.readable("nope", ana.user) is None
    assert code(bogdan.get("/api/runs/solo_1/events")) == (404, "not_found")
    assert code(bogdan.get("/api/clips/solo_1")) == (404, "not_found")


def test_the_finished_edit_goes_to_a_staff_member_who_reads_it_while_the_starter_consents(env, fan, monkeypatch):
    """BE-15: every finished, checked edit is assigned when it finishes; the staff member reads it (a StaffClip),
    downloads it and sees its poster, never retries it. Consent is the starter's (team decision)."""
    ioana, mihai = staff("ioana"), staff("mihai")
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id, run_id = made(env, monkeypatch, ana, bogdan)
    assigned = clips.get(run_id)["assigned_to"]
    reviewer, other = (ioana, mihai) if assigned == ioana.user["id"] else (mihai, ioana)
    assert assigned == reviewer.user["id"]
    assert [c["id"] for c in reviewer.get("/api/staff/clips").json()["clips"]] == [run_id]
    final = (api.RUNS_DIR / run_id / "final.mp4").read_bytes()
    for url in (f"/api/clips/{run_id}", f"/api/clips/{run_id}/poster.jpg", f"/api/runs/{run_id}/files/final.mp4"):
        assert reviewer.get(url).status_code == 200, url
    assert reviewer.get(f"/api/clips/{run_id}/download").content == final
    detail = reviewer.get(f"/api/clips/{run_id}").json()
    assert "fan_label" in detail and "original_name" not in detail              # the StaffClip
    assert set(reads(other, run_id).values()) == {404}                           # not theirs
    assert code(reviewer.post(f"/api/runs/{run_id}/retry")) == (404, "not_found")
    db.connect().execute("DELETE FROM terms_acceptances WHERE user_id = ?", (ana.user["id"],))  # consent gone
    assert set(reads(reviewer, run_id).values()) == {404}
    assert set(reads(bogdan, run_id).values()) == {200}


# --- retry ----------------------------------------------------------------------------------------------------------

def test_any_current_member_retries_a_failed_crew_edit(env, fan, monkeypatch):
    """US-10 AC7: whoever sees the failure on the crew page may press "Încearcă din nou"."""
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id, run_id = failed(env, monkeypatch, ana, bogdan)
    db.connect().execute("UPDATE clips SET error_code = 'cannot_combine' WHERE id = ?", (run_id,))
    r = bogdan.post(f"/api/runs/{run_id}/retry")                  # not the starter
    assert (r.status_code, r.json()) == (202, {"id": run_id})
    assert env.queued == [run_id, run_id]           # the editing queue, whose job runs CREW for it
    clip = clips.get(run_id)
    assert (clip["status"], clip["events"], clip["error"], clip["error_code"]) == ("queued", [EVENT_STEP], None, None)
    assert code(ana.post(f"/api/runs/{run_id}/retry")) == (409, "not_failed")


def test_a_retry_while_another_edit_of_the_crew_is_in_progress_is_409_with_its_id(env, fan, monkeypatch):
    """The one-edit-at-a-time rule of POST /runs holds for a retry too: checked under the same write lock."""
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id, old = failed(env, monkeypatch, ana, bogdan)
    new = start(bogdan, group_id).json()["id"]
    r = ana.post(f"/api/runs/{old}/retry")
    assert (r.status_code, r.json()) == (409, {"id": new, **IN_PROGRESS})
    assert clips.get(old)["status"] == "failed" and env.queued == [old, new]
    assert [e["status"] for e in ana.get(f"/api/groups/{group_id}/timeline").json()["edits"]] == ["queued", "failed"]


def test_a_non_member_and_a_member_who_left_cannot_retry(env, fan, monkeypatch):
    ana, bogdan, dana = fan("ana"), fan("bogdan"), fan("dana")
    group_id, run_id = failed(env, monkeypatch, ana, bogdan)
    assert code(dana.post(f"/api/runs/{run_id}/retry")) == (404, "not_found")
    assert ana.delete(f"/api/groups/{group_id}/members/me").status_code == 204
    assert code(ana.post(f"/api/runs/{run_id}/retry")) == (404, "not_found")        # the starter, who left
    assert clips.get(run_id)["status"] == "failed" and env.queued == [run_id]


def test_a_retry_with_fewer_than_two_videos_left_fails_at_once_as_cannot_combine(env, fan, monkeypatch):
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id, run_id = failed(env, monkeypatch, ana, bogdan)
    assert bogdan.delete(f"/api/groups/{group_id}/clips/{video_ids(group_id)[1]}").status_code == 204
    assert ana.post(f"/api/runs/{run_id}/retry").status_code == 202
    calls = []
    clip = make(monkeypatch, run_id, calls=calls)
    assert calls == [] and clip["error_code"] == "cannot_combine"
    assert clip["error"] == "CREW needs at least 2 videos; 1 of this edit's 2 are still in the crew: start a new edit"


# --- raw videos of members who removed theirs or left; the last member leaving --------------------------------------

def test_an_ended_edit_loses_the_raw_video_of_a_member_who_leaves_or_removes_it(env, fan, monkeypatch):
    """The rendered edit stays for the members still there; the raw videos go with their members, and the "before"
    falls back to a video still there, then answers 404."""
    ana, bogdan, cezar = fan("ana"), fan("bogdan"), fan("cezar")
    group_id, run_id = made(env, monkeypatch, ana, bogdan, cezar)
    first, second = video_ids(group_id)              # ana's and cezar's; cezar's is the soundtrack
    final = (api.RUNS_DIR / run_id / "final.mp4").read_bytes()
    assert links(run_id) == [f"01_{first}.mp4", f"02_{second}.mp4"]
    assert cezar.delete(f"/api/groups/{group_id}/members/me").status_code == 204     # leaves (a helper thread)
    wait_until(lambda: links(run_id) == [f"01_{first}.mp4"])
    upload = api.RUNS_DIR / run_id / "upload"
    assert ana.get(f"/api/clips/{run_id}/original").content == (upload / f"01_{first}.mp4").read_bytes()
    assert ana.delete(f"/api/groups/{group_id}/clips/{first}").status_code == 204    # removes it (at once)
    assert links(run_id) == []
    assert code(bogdan.get(f"/api/clips/{run_id}/original")) == (404, "not_found")
    (edit,) = bogdan.get(f"/api/groups/{group_id}/timeline").json()["edits"]
    assert edit["before_url"] is None
    assert bogdan.get(f"/api/clips/{run_id}/download").content == final            # the edit itself stays


def tidied() -> bool:
    """No tidy thread of crew_runs.after_removal (a removal inside a transaction) is still running."""
    return not any(t.name.startswith("tidy-crew-edits-") and t.is_alive() for t in threading.enumerate())


def three(env, monkeypatch, ana, bogdan, cezar) -> tuple[str, list[str], str]:
    """A crew of the three, a video of each placed (10.0, 10.25, 10.5), and an edit ana started: (crew, videos, edit)."""
    group_id = crew(ana, bogdan, cezar)
    ids = place(env, monkeypatch, group_id, [(ana, 10.0), (bogdan, 10.25), (cezar, 10.5)])
    return group_id, ids, start(ana, group_id).json()["id"]


def test_a_queued_edit_leaves_a_leavers_video_out_when_it_starts(env, fan, monkeypatch):
    ana, bogdan, cezar = fan("ana"), fan("bogdan"), fan("cezar")
    group_id, ids, run_id = three(env, monkeypatch, ana, bogdan, cezar)
    assert cezar.delete(f"/api/groups/{group_id}/members/me").status_code == 204
    wait_until(tidied)
    assert links(run_id) == [f"0{k + 1}_{i}.mp4" for k, i in enumerate(ids)]      # queued: not tidied
    calls = []
    clip = make(monkeypatch, run_id, calls=calls)
    assert [p.name for p in calls[0]["clips"]] == [f"01_{ids[0]}.mp4", f"02_{ids[1]}.mp4"]   # not CREW's
    assert links(run_id) == [f"01_{ids[0]}.mp4", f"02_{ids[1]}.mp4"]
    assert clip["status"] == "finished" and crew_runs.owners(clip) == [ana.user["id"], bogdan.user["id"]]


def test_an_edit_being_made_keeps_a_leavers_video_until_it_ends(env, fan, monkeypatch):
    ana, bogdan, cezar = fan("ana"), fan("bogdan"), fan("cezar")
    group_id, ids, run_id = three(env, monkeypatch, ana, bogdan, cezar)

    def cezar_leaves():
        assert cezar.delete(f"/api/groups/{group_id}/members/me").status_code == 204
        wait_until(tidied)
        assert len(links(run_id)) == 3              # being made: kept

    calls = []
    clip = make(monkeypatch, run_id, calls=calls, during=cezar_leaves)
    assert len(calls[0]["clips"]) == 3 and cezar.user["id"] in crew_runs.owners(clip)     # his angle is in it
    assert links(run_id) == [f"01_{ids[0]}.mp4", f"02_{ids[1]}.mp4"]                       # his raw video went after


def test_a_tidy_that_failed_is_made_up_for_when_the_edit_is_tried_again(env, fan, monkeypatch, caplog):
    """The after-commit tidy fails (the database stayed locked): a retry still leaves the leaver's video out, and he
    gets no perk of it."""
    ana, bogdan, cezar = fan("ana"), fan("bogdan"), fan("cezar")
    group_id, ids, run_id = three(env, monkeypatch, ana, bogdan, cezar)
    assert make(monkeypatch, run_id, error=RuntimeError("the render broke"))["status"] == "failed"
    real_tidy = crew_runs.tidy

    def locked(*args):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(crew_runs, "tidy", locked)
    assert cezar.delete(f"/api/groups/{group_id}/members/me").status_code == 204
    wait_until(tidied)
    assert len(links(run_id)) == 3 and "links to removed videos were not tidied" in caplog.text
    monkeypatch.setattr(crew_runs, "tidy", real_tidy)
    assert ana.post(f"/api/runs/{run_id}/retry").status_code == 202
    calls = []
    clip = make(monkeypatch, run_id, calls=calls)
    assert [p.name for p in calls[0]["clips"]] == [f"01_{ids[0]}.mp4", f"02_{ids[1]}.mp4"]
    assert links(run_id) == [f"01_{ids[0]}.mp4", f"02_{ids[1]}.mp4"]
    assert clip["context"]["crew"]["used"] == [ana.user["id"], bogdan.user["id"]]
    assert perk_holders("bp-crew") == {ana.user["id"], bogdan.user["id"]}


def test_the_startup_sweep_does_what_a_tidy_could_not(env, fan, monkeypatch):
    """Tidies that failed (an ended edit still linking a leaver's video; an edit whose crew was deleted, upload/ and
    all) and a staging folder a stopped start left: the next startup cleans them; an edit in progress is not touched."""
    ana, bogdan, cezar, dana, eva = fan("ana"), fan("bogdan"), fan("cezar"), fan("dana"), fan("eva")
    group_id, ended = made(env, monkeypatch, ana, bogdan, cezar)                 # ana's and cezar's videos
    gone_crew, orphan = made(env, monkeypatch, dana, eva)
    other = ready_crew(env, monkeypatch, bogdan, eva)
    queued = start(bogdan, other).json()["id"]
    real_tidy = crew_runs.tidy
    monkeypatch.setattr(crew_runs, "tidy", lambda *args: 1 / 0)
    assert cezar.delete(f"/api/groups/{group_id}/members/me").status_code == 204
    for member in (dana, eva):
        assert member.delete(f"/api/groups/{gone_crew}/members/me").status_code == 204
    assert bogdan.delete(f"/api/groups/{other}/clips/{video_ids(other)[0]}").status_code == 204
    wait_until(tidied)
    assert (len(links(ended)), len(links(orphan)), len(links(queued))) == (2, 2, 2)
    staging = api.RUNS_DIR / f".{crew_runs.new_run_id(group_id)}.staging"
    (staging / "upload").mkdir(parents=True)
    monkeypatch.setattr(crew_runs, "tidy", real_tidy)
    with TestClient(api.app):                        # the next startup
        pass
    assert links(ended) == [f"01_{video_ids(group_id)[0]}.mp4"]
    assert links(orphan) == [] and (api.RUNS_DIR / orphan / "final.mp4").exists()
    assert len(links(queued)) == 2 and not staging.exists()


def test_the_last_member_leaving_keeps_the_edits_posts_and_stats_but_not_the_raw_videos(env, fan, monkeypatch,
                                                                                          tiktok):
    """CLAUDE.md §12 keeps edits, posts and stats: the crew goes, its edits stay with group_id NULL, their render, post
    and stats; their raw videos go. Nobody reads them any more (the members who left, the staff member) and no list
    shows them; a share-out does not give them out again."""
    reviewer = staff("ioana")
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id, finished = made(env, monkeypatch, ana, bogdan)
    assert clips.get(finished)["assigned_to"] == reviewer.user["id"]
    post = bogdan.post(f"/api/clips/{finished}/posts", json={"url": CANONICAL}).json()
    db.connect().execute("INSERT INTO post_stats VALUES (?, '2026-07-11T10:00:00Z', 1200, 300, 12, 40, 'simulated')",
                         (post["id"],))                  # a snapshot of its numbers (BE-07)
    stats_before = db.connect().execute("SELECT count(*) AS n FROM post_stats").fetchone()["n"]
    for member in (ana, bogdan):
        assert member.delete(f"/api/groups/{group_id}/members/me").status_code == 204
    wait_until(tidied)
    row = clips.get(finished)
    assert (row["group_id"], row["status"], row["ok"], row["assigned_to"]) == (None, "finished", True, None)
    assert links(finished) == [] and (api.RUNS_DIR / finished / "final.mp4").exists()
    assert [r["id"] for r in db.connect().execute("SELECT id FROM clip_posts")] == [post["id"]]
    assert db.connect().execute("SELECT count(*) AS n FROM post_stats").fetchone()["n"] == stats_before >= 1
    for browser in (ana, bogdan, reviewer):
        assert set(reads(browser, finished).values()) == {404}
    assert reviewer.get("/api/staff/clips").json() == {"clips": [], "next": None, "open_count": 0}
    assign.assign_finished(finished)                # the next share-out
    assert clips.get(finished)["assigned_to"] is None
    assert [c["id"] for c in ana.get("/api/clips").json()["clips"]] == []


def test_the_worker_reaching_an_edit_whose_crew_was_deleted_fails_it_without_crew(env, fan, monkeypatch, caplog):
    """The editing worker's own job (api.run_job), not crew_runs.process: no crash in the solo chain."""
    caplog.set_level(logging.INFO)
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = ready_crew(env, monkeypatch, ana, bogdan)
    queued = start(bogdan, group_id).json()["id"]
    for member in (ana, bogdan):
        assert member.delete(f"/api/groups/{group_id}/members/me").status_code == 204
    wait_until(tidied)
    assert len(links(queued)) == 2                  # queued: kept until the job
    calls = []
    monkeypatch.setattr(orchestrator, "run_crew", fake_run_crew(calls))
    api.run_job(queued)
    clip = clips.get(queued)
    assert calls == [] and links(queued) == []
    assert (clip["status"], clip["error"], clip["group_id"]) == \
        ("failed", "the crew was deleted before its edit was made", None)
    assert "its crew was deleted while it waited" in caplog.text
    db.connect().execute("DELETE FROM clips WHERE id = ?", (queued,))
    api.run_job(queued)                              # a clip whose row is gone: skipped
    assert f"clip {queued} is gone: its job is skipped" in caplog.text


def test_an_edit_being_made_when_its_crew_is_deleted_is_kept_without_its_raw_videos(env, fan, monkeypatch):
    reviewer = staff("ioana")
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = ready_crew(env, monkeypatch, ana, bogdan)
    run_id = start(ana, group_id).json()["id"]

    def everyone_leaves():
        for member in (ana, bogdan):
            assert member.delete(f"/api/groups/{group_id}/members/me").status_code == 204
        wait_until(tidied)
        assert len(links(run_id)) == 2              # being made: kept until it ends

    clip = make(monkeypatch, run_id, during=everyone_leaves)
    assert (clip["status"], clip["ok"], clip["group_id"], clip["assigned_to"]) == ("finished", True, None, None)
    assert links(run_id) == [] and (api.RUNS_DIR / run_id / "final.mp4").exists()
    assert set(reads(ana, run_id).values()) == {404} and reviewer.get("/api/staff/clips").json()["clips"] == []


# --- the timeline and my clips --------------------------------------------------------------------------------------

def test_the_timeline_lists_the_crews_edits_newest_first_and_my_clips_none(env, fan, monkeypatch):
    """A8: crew edits are on the crew page, for every member alike; "Clipurile mele" lists solo clips only."""
    ana, bogdan, cezar = fan("ana"), fan("bogdan"), fan("cezar")
    group_id, first = made(env, monkeypatch, ana, bogdan)
    other_crew = ready_crew(env, monkeypatch, cezar)
    assert start(cezar, other_crew).status_code == 201
    second = start(bogdan, group_id).json()["id"]
    body = ana.get(f"/api/groups/{group_id}/timeline").json()
    assert [e["id"] for e in body["edits"]] == [second, first]
    edits = {e["id"]: e for e in body["edits"]}
    assert set(edits[first]) == SUMMARY_KEYS
    assert (edits[first]["kind"], edits[first]["status"], edits[first]["download_url"]) == \
        ("crew", "finished", f"/api/clips/{first}/download")
    assert (edits[second]["kind"], edits[second]["status"], edits[second]["after_url"]) == ("crew", "queued", None)
    assert (edits[first]["started_by_me"], edits[second]["started_by_me"]) == (True, False)
    theirs = {e["id"]: e for e in bogdan.get(f"/api/groups/{group_id}/timeline").json()["edits"]}
    assert (theirs[first]["started_by_me"], theirs[second]["started_by_me"]) == (False, True)
    assert {k: v for k, v in theirs[first].items() if k != "started_by_me"} == \
        {k: v for k, v in edits[first].items() if k != "started_by_me"}
    db.connect().execute("INSERT INTO clips (id, user_id, original_name, run_dir, festival, context, created_at)"
                         " VALUES ('solo_1', ?, 'a.mp4', ?, 'beachplease', '{\"event\": null}', 't')",
                         (ana.user["id"], str(env.tmp / "solo_1")))
    for member, solo in ((ana, ["solo_1"]), (bogdan, []), (cezar, [])):
        assert [c["id"] for c in member.get("/api/clips").json()["clips"]] == solo
    assert ana.delete(f"/api/groups/{group_id}/members/me").status_code == 204       # no dead card either
    assert [c["id"] for c in ana.get("/api/clips").json()["clips"]] == ["solo_1"]


def test_crew_edits_and_solo_clips_have_separate_limits(env, fan, monkeypatch):
    """The 3 clips in progress of a fan are solo uploads; a crew has its own rule, one edit at a time."""
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = ready_crew(env, monkeypatch, ana, bogdan)
    other = ready_crew(env, monkeypatch, ana, bogdan)
    assert start(ana, group_id).status_code == 201
    for k in range(3):
        clips.check_room(ana.user["id"])            # the crew edit does not take a solo place
        db.connect().execute("INSERT INTO clips (id, user_id, original_name, run_dir, festival, context, created_at)"
                             " VALUES (?, ?, 'a.mp4', 'r', 'beachplease', '{}', 't')", (f"solo_{k}", ana.user["id"]))
    with pytest.raises(Exception, match="3 clips being edited"):
        clips.check_room(ana.user["id"])
    assert start(ana, other).status_code == 201     # 3 solo clips in progress: a crew edit still starts


# --- the TikTok post of a crew edit ---------------------------------------------------------------------------------

def test_any_current_member_links_the_crew_edits_post_and_first_post_counts_for_them(env, fan, monkeypatch, tiktok):
    """Who posted the edit links it, so its views are followed and first_post counts for them; a member who left and
    the staff member it is assigned to cannot (staff never act for a fan)."""
    reviewer = staff("ioana")
    ana, bogdan, cezar = fan("ana"), fan("bogdan"), fan("cezar")
    group_id, run_id = made(env, monkeypatch, ana, bogdan, cezar)
    assert clips.get(run_id)["assigned_to"] == reviewer.user["id"]
    assert code(reviewer.post(f"/api/clips/{run_id}/posts", json={"url": CANONICAL})) == (404, "not_found")
    assert cezar.delete(f"/api/groups/{group_id}/members/me").status_code == 204
    assert code(cezar.post(f"/api/clips/{run_id}/posts", json={"url": CANONICAL})) == (404, "not_found")
    r = bogdan.post(f"/api/clips/{run_id}/posts", json={"url": CANONICAL})        # not the starter
    assert r.status_code == 201, r.text
    (post,) = db.connect().execute("SELECT clip_id, user_id, checked FROM clip_posts").fetchall()
    assert post == {"clip_id": run_id, "user_id": bogdan.user["id"], "checked": 1}
    have = {row["user_id"]: row["perk_id"] for row in db.connect().execute(
        "SELECT user_id, perk_id FROM user_perks WHERE perk_id = 'bp-badge'")}
    assert have == {bogdan.user["id"]: "bp-badge"}
    (edit,) = ana.get(f"/api/groups/{group_id}/timeline").json()["edits"]
    assert [p["id"] for p in edit["posts"]] == [r.json()["id"]]


def test_only_the_member_who_linked_the_post_unlinks_it(env, fan, monkeypatch, tiktok):
    """Another member gets 404 and the post and its stats stay; the member who linked it may, even after leaving."""
    ana, bogdan, cezar = fan("ana"), fan("bogdan"), fan("cezar")
    group_id, run_id = made(env, monkeypatch, ana, bogdan, cezar)
    post = bogdan.post(f"/api/clips/{run_id}/posts", json={"url": CANONICAL}).json()
    assert code(ana.delete(f"/api/clips/{run_id}/posts/{post['id']}")) == (404, "not_found")
    assert [r["id"] for r in db.connect().execute("SELECT id FROM clip_posts")] == [post["id"]]
    assert bogdan.delete(f"/api/groups/{group_id}/members/me").status_code == 204
    assert bogdan.delete(f"/api/clips/{run_id}/posts/{post['id']}").status_code == 204
    assert db.connect().execute("SELECT count(*) AS n FROM clip_posts").fetchone()["n"] == 0


# --- perks ----------------------------------------------------------------------------------------------------------

def perk_holders(perk_id: str) -> set[str]:
    return {row["user_id"] for row in db.connect().execute("SELECT user_id FROM user_perks WHERE perk_id = ?",
                                                           (perk_id,))}


def test_a_finished_crew_edit_unlocks_crew_edit_for_each_member_whose_video_is_in_it_and_no_night(env, fan,
                                                                                                    monkeypatch):
    """bp-crew for bogdan and cezar, whose videos it is made from; not for ana, who started it without a video of
    hers, and no festival night for anyone (a night is the fan's own solo edit)."""
    ana, bogdan, cezar = fan("ana"), fan("bogdan"), fan("cezar")
    group_id = crew(ana, bogdan, cezar)
    place(env, monkeypatch, group_id, [(bogdan, 10.0), (cezar, 10.5)])
    run_id = start(ana, group_id).json()["id"]
    assert make(monkeypatch, run_id)["ok"] is True
    assert perk_holders("bp-crew") == {bogdan.user["id"], cezar.user["id"]}
    conn = db.connect()
    for member, crew_edits in ((ana, ()), (bogdan, (run_id,)), (cezar, (run_id,))):
        facts = perks.read_facts(conn, member.user["id"], "beachplease")
        assert (facts.crew_edits, facts.edits) == (crew_edits, ())


def test_a_staff_pick_of_a_crew_edit_counts_for_each_member_whose_video_is_in_it(env, fan, monkeypatch):
    reviewer = staff("ioana")
    ana, bogdan, cezar = fan("ana"), fan("bogdan"), fan("cezar")
    group_id = crew(ana, bogdan, cezar)
    place(env, monkeypatch, group_id, [(bogdan, 10.0), (cezar, 10.5)])
    run_id = start(ana, group_id).json()["id"]
    make(monkeypatch, run_id)
    assert perk_holders("bp-picked") == set()
    r = reviewer.patch(f"/api/staff/clips/{run_id}", json={"review_status": "approved"})
    assert r.status_code == 200, r.text
    assert perk_holders("bp-picked") == {bogdan.user["id"], cezar.user["id"]}


def test_a_member_whose_video_was_removed_before_a_retry_gets_neither_crew_edit_nor_staff_pick(env, fan,
                                                                                               monkeypatch):
    """The edit failed; cezar removed his video and stayed in the crew; ana tried again: it is made of ana's and
    bogdan's videos, so the perks of it are theirs only."""
    reviewer = staff("ioana")
    ana, bogdan, cezar = fan("ana"), fan("bogdan"), fan("cezar")
    group_id, ids, run_id = three(env, monkeypatch, ana, bogdan, cezar)
    assert make(monkeypatch, run_id, error=RuntimeError("the render broke"))["status"] == "failed"
    assert cezar.delete(f"/api/groups/{group_id}/clips/{ids[2]}").status_code == 204
    assert ana.post(f"/api/runs/{run_id}/retry").status_code == 202
    calls = []
    clip = make(monkeypatch, run_id, calls=calls)
    assert [p.name for p in calls[0]["clips"]] == [f"01_{ids[0]}.mp4", f"02_{ids[1]}.mp4"]
    theirs = {ana.user["id"], bogdan.user["id"]}
    assert clip["context"]["crew"]["used"] == [ana.user["id"], bogdan.user["id"]]
    assert perk_holders("bp-crew") == theirs
    assert reviewer.patch(f"/api/staff/clips/{run_id}", json={"review_status": "approved"}).status_code == 200
    assert perk_holders("bp-picked") == theirs
    facts = perks.read_facts(db.connect(), cezar.user["id"], "beachplease")
    assert (facts.crew_edits, facts.picks) == ((), ())


def test_an_angle_crew_leaves_out_counts_for_nobody_and_the_soundtrack_counts(env, fan, monkeypatch):
    """CREW does not need cezar's angle (crew.json: used false; no segment of it in the final EDL): no perk for him.
    Bogdan's video is the soundtrack, with no picture of it in the edit: his sound is in it, so it counts."""
    reviewer = staff("ioana")
    ana, bogdan, cezar = fan("ana"), fan("bogdan"), fan("cezar")
    group_id, ids, run_id = three(env, monkeypatch, ana, bogdan, cezar)
    clip = make(monkeypatch, run_id, unused=(1, 2))
    rows = json.loads((api.RUNS_DIR / run_id / "crew.json").read_text())["clips"]
    assert [r["used"] for r in rows] == [True, True, False]
    assert clip["ok"] is True and clip["context"]["crew"]["used"] == [ana.user["id"], bogdan.user["id"]]
    assert perk_holders("bp-crew") == {ana.user["id"], bogdan.user["id"]}
    assert reviewer.patch(f"/api/staff/clips/{run_id}", json={"review_status": "approved"}).status_code == 200
    assert perk_holders("bp-picked") == {ana.user["id"], bogdan.user["id"]}


# --- the restart ----------------------------------------------------------------------------------------------------

def test_a_restart_queues_crew_edits_again_with_the_solo_clips(tmp_path, monkeypatch, stand_in, db):
    """On the editing queue, oldest first; its job sends each to its own chain (the dispatch test above)."""
    db.execute("INSERT INTO users (id, email, password_hash, created_at, password_changed_at)"
               " VALUES ('u_1', 'a@example.com', 'x', 't', 't')")
    db.execute("INSERT INTO groups VALUES ('g_1', 'Gașca', 'beachplease', 'u_1', 'K7Q29MZD', 't')")
    events = json.dumps([EVENT_STEP, {"step": "sync", "state": "started"}])
    rows = [("solo_q", "solo", None, "queued"), ("crew_p", "crew", "g_1", "processing"),
            ("crew_f", "crew", "g_1", "failed"), ("solo_p", "solo", None, "processing"),
            ("crew_q", "crew", "g_1", "queued"), ("crew_d", "crew", "g_1", "finished")]
    for k, (clip_id, kind, group_id, status) in enumerate(rows):
        db.execute("INSERT INTO clips (id, user_id, kind, group_id, original_name, run_dir, festival, context, status,"
                   " events, created_at) VALUES (?, 'u_1', ?, ?, 'a.mp4', 'r', 'beachplease', '{}', ?, ?, ?)",
                   (clip_id, kind, group_id, status, events, f"2026-07-10T00:00:0{k}Z"))
    _env(tmp_path, monkeypatch, stand_in, record_jobs=True)
    queued = []
    monkeypatch.setattr(api, "queue", queued.append)
    with TestClient(api.app):
        pass
    assert queued == ["solo_q", "crew_p", "solo_p", "crew_q"]
    after = {r["id"]: (r["status"], json.loads(r["events"])) for r in db.execute("SELECT * FROM clips")}
    for clip_id in ("crew_p", "crew_q", "solo_q", "solo_p"):
        assert after[clip_id] == ("queued", [EVENT_STEP])
    assert after["crew_f"][0] == "failed" and after["crew_d"][0] == "finished"


# --- on the shared worker -------------------------------------------------------------------------------------------

@pytest.fixture
def live(tmp_path, monkeypatch, stand_in):
    """The API with real Workers of this test's own, stopped afterwards: the crew videos' SYNC worker
    (group_clips_api.worker) and the editing worker (api.worker, glow/worker.py), whose job is api.run_job."""
    _env(tmp_path, monkeypatch, stand_in, record_jobs=False)
    keep_metadata(monkeypatch, stand_in["metadata"])
    editing = Worker(run=api.run_job, with_priority=lambda jobs: set())
    monkeypatch.setattr(api, "worker", editing)
    try:
        with real_worker(monkeypatch), TestClient(api.app) as client:
            yield SimpleNamespace(client=client, tmp=tmp_path, worker=editing)
    finally:
        editing.stop(timeout_s=600)


def sync_by_name(offsets: dict[str, float]):
    """A stand-in SYNC that places each video at the master second given for its file name."""
    def run(clip, metadata_path=None, run_dir=None, plot=True):
        return fake_sync("ok", offsets[Path(clip).name])(clip, metadata_path, run_dir, plot)
    return run


def test_a_crew_edit_streams_on_the_shared_worker(live, monkeypatch):
    """Videos placed on their worker, the edit queued on the editing worker; a friend follows the stream to the end and
    every member downloads the same file; the members' perks are evaluated by the job."""
    ana, bogdan = _signup("ana"), _signup("bogdan")
    group_id = crew(ana, bogdan)
    monkeypatch.setattr(SYNC, "run", sync_by_name({"a.mp4": 10.0, "b.mp4": 10.5}))
    monkeypatch.setattr(orchestrator, "run_crew", fake_run_crew())
    for browser, tone, name in ((ana, 440, "a.mp4"), (bogdan, 550, "b.mp4")):
        assert drop(browser, group_id, video(live.tmp, tone, 6.0), name=name).status_code == 201
    assert settle(ana, group_id)["can_combine"] is True
    run_id = start(ana, group_id).json()["id"]
    events = sse_events(bogdan.get(f"/api/runs/{run_id}/events").text)
    assert [e.get("step", e.get("state")) for e in events] == ["event", "sync", "crew", "finished"]
    assert events[-1]["ok"] is True
    downloads = {b.get(f"/api/clips/{run_id}/download").content for b in (ana, bogdan)}
    assert downloads == {(api.RUNS_DIR / run_id / "final.mp4").read_bytes()}
    assert live.worker.wait_idle(30)
    assert perk_holders("bp-crew") == {ana.user["id"], bogdan.user["id"]}


@pytest.mark.slow
def test_end_to_end_a_crew_edit_of_the_stand_in_phones(live, stand_in):
    """BE-13's done-when on the stand-in phones: 2 members drop fan_a and fan_b, the real SYNC places them, the crew
    edit is started and streamed to the end; the real CREW chain renders it and every glow.verify check passes; every
    member downloads it, a non-member and a member who left get 404."""
    ana, bogdan, cezar, dana = _signup("ana"), _signup("bogdan"), _signup("cezar"), _signup("dana")
    group_id = crew(ana, bogdan, cezar)
    for browser, name in ((ana, "fan_a"), (bogdan, "fan_b")):
        r = drop(browser, group_id, stand_in["phones"][name].read_bytes(), name=f"{name}.mp4")
        assert r.status_code == 201, r.text
    assert settle(ana, group_id)["can_combine"] is True
    run_id = start(bogdan, group_id).json()["id"]
    events = sse_events(cezar.get(f"/api/runs/{run_id}/events").text)
    assert [e["step"] for e in events if e.get("state") == "done"] == \
        ["event", "constant_fps", "sync", "sent", "crew", "hook", "render", "verify"]
    assert events[-1]["state"] == "finished" and events[-1]["ok"] is True, events[-1]
    report = json.loads((api.RUNS_DIR / run_id / "glow.json").read_text())
    assert report["ok"] and all(check["ok"] for check in report["checks"])
    final = (api.RUNS_DIR / run_id / "final.mp4").read_bytes()
    for member in (ana, bogdan, cezar):
        assert member.get(f"/api/clips/{run_id}/download").content == final
    assert set(reads(dana, run_id).values()) == {404}
    assert ana.delete(f"/api/groups/{group_id}/members/me").status_code == 204
    assert set(reads(ana, run_id).values()) == {404}
    (edit,) = bogdan.get(f"/api/groups/{group_id}/timeline").json()["edits"]
    assert (edit["id"], edit["kind"], edit["ok"], edit["sync"]["status"]) == (run_id, "crew", True, "ok")
