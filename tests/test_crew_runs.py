"""Crew edits (BE-13, glow/crew_runs.py) through real requests: POST /api/groups/{id}/runs and its errors (404,
409 cannot_combine, 409 crew_run_in_progress, also for two members pressing at once), the edit as a `clips` row,
who reads it (every current member; a member who left and a non-member get 404), retry (the starter only, on the crew
path), the timeline's `edits`, the restart, and the migration.

Most tests place the videos with a stand-in SYNC and record the editing queue's jobs instead of running them; the
crew edit's job (glow.api.process, which sends a crew edit to crew_runs.process) runs with a stand-in for
orchestrator.run_crew. test_a_crew_edit_streams_on_the_shared_worker runs it on the real
worker; the slow test (pytest -m slow, about 4 minutes) runs the real SYNC and CREW chain, render and checks included,
on the stand-in phones of tests/group_clips_cases.py.
"""
from __future__ import annotations

import json
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from glow import api, clips, crew_runs, db, group_clips, orchestrator
from glow.agents import crew as CREW
from glow.agents import sync as SYNC
from glow.media import show_path
from tests.test_api import sse_events
from tests.test_group_clips import (EVENT_ID, TEST_EVENT, _env, _signup, code, crew, drop, fake_sync, settle,
                                    stand_in, video, wait_until, with_events)  # noqa: F401 (stand_in: a fixture)

EVENT_STEP = {"step": "event", "state": "done",
              "line": "Beach, Please! · Main Stage · Noaptea 4 · crew edit of 2 videos"}
SUMMARY_KEYS = {"id", "kind", "original_name", "festival", "event", "recorded_at", "status", "ok", "error",
                "created_at", "finished_at", "duration_s", "sync", "caption", "poster_url", "before_url", "after_url",
                "download_url", "posts"}


# --- fixtures and helpers -------------------------------------------------------------------------------------------

@pytest.fixture
def env(tmp_path, monkeypatch, stand_in):
    """The API started as in production, the test event ready. Jobs are recorded, not run: the editing queue's (solo
    clips and crew edits, api.queue) in env.queued, the video SYNCs in env.syncs."""
    syncs = _env(tmp_path, monkeypatch, stand_in, record_jobs=True)
    queued = []
    monkeypatch.setattr(api, "queue", queued.append)
    with TestClient(api.app) as client:
        yield SimpleNamespace(client=client, queued=queued, syncs=syncs, tmp=tmp_path)


@pytest.fixture
def fan(env):
    """fan("ana") signs a new fan up in a browser of their own; `.user` is their User."""
    return _signup


def place(env, monkeypatch, group_id: str, drops: list[tuple[TestClient, float]], seconds: float = 4.0) -> list[str]:
    """Each (member, master start) drops a video of `seconds`, which a stand-in SYNC places there. Their ids."""
    ids = []
    for k, (browser, start) in enumerate(drops):
        r = drop(browser, group_id, video(env.tmp, 440 + 110 * k, seconds), name=f"phone_{k}.mp4")
        assert r.status_code == 201, r.text
        monkeypatch.setattr(SYNC, "run", fake_sync("ok", start))
        group_clips.sync_clip(r.json()["id"])
        ids.append(r.json()["id"])
    return ids


def ready_crew(env, monkeypatch, *members: TestClient) -> str:
    """A crew of the members that can combine: the first and the last member's videos overlap for 3.5 s (master
    10.0-14.0 and 10.5-14.5)."""
    group_id = crew(*members)
    place(env, monkeypatch, group_id, [(members[0], 10.0), (members[-1], 10.5)])
    return group_id


def start(browser: TestClient, group_id: str):
    return browser.post(f"/api/groups/{group_id}/runs")


def crew_rows() -> list[dict]:
    return db.connect().execute("SELECT * FROM clips WHERE kind = 'crew' ORDER BY created_at, rowid").fetchall()


def run_folders() -> list[str]:
    """The run folders under runs/web/, the crews' video folders (runs/web/groups/) left out."""
    return sorted(p.name for p in api.RUNS_DIR.iterdir() if p.name != "groups") if api.RUNS_DIR.exists() else []


def fake_run_crew(calls: list | None = None, error: Exception | None = None, soundtrack: int = 1):
    """Stands in for orchestrator.run_crew: two steps, then what the real one leaves in the run folder (the
    soundtrack's sync.json and sent.json in its clips/ folder, edit.edl.json, hook.json, glow.json, final.mp4: a copy of
    the first video) and its report, or the error."""
    def run_crew(clips_, run_dir, on_step=lambda e: None, metadata_path=None, render=True, log=print):
        paths = [Path(c) for c in clips_]
        if calls is not None:
            calls.append({"clips": paths, "run_dir": Path(run_dir), "metadata_path": Path(metadata_path)})
        on_step({"step": "sync", "state": "started"})
        if error:
            raise error
        folder = CREW.clip_dir(run_dir, soundtrack, paths[soundtrack])
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "sync.json").write_text(json.dumps({"status": "ok", "artist": "Yeat", "song": "FE!N",
                                                      "section": "chorus", "confidence": 0.9}))
        (folder / "sent.json").write_text(json.dumps({"agent": "SENT", "peaks": []}))
        (run_dir / "edit.edl.json").write_text(json.dumps({"metrics": {"duration_s": 16.6}}))
        (run_dir / "hook.json").write_text(json.dumps({"hook": {"start_s": 0.0}, "moment": {"t": 0.5},
                                                       "caption": {"text": "POV: drop-ul la Yeat"}}))
        (run_dir / "glow.json").write_text(json.dumps({"ok": True, "lines": ["CREW: 2 angles"], "seconds": {}}))
        shutil.copyfile(paths[0], run_dir / "final.mp4")
        on_step({"step": "crew", "state": "done", "line": "CREW: 2 angles"})
        return {"ok": True, "problems": [], "checks": [{"name": "loudness", "ok": True}], "seconds": {"total": 0.1},
                "clip": show_path(paths[soundtrack]), "clips": [show_path(p) for p in paths]}
    return run_crew


def made(env, monkeypatch, *members: TestClient) -> tuple[str, str]:
    """A crew of the members and its finished edit, started by the first member: (group_id, run_id)."""
    group_id = ready_crew(env, monkeypatch, *members)
    r = start(members[0], group_id)
    assert r.status_code == 201, r.text
    monkeypatch.setattr(orchestrator, "run_crew", fake_run_crew())
    crew_runs.process(r.json()["id"])
    return group_id, r.json()["id"]


# --- the migration --------------------------------------------------------------------------------------------------

def test_the_migration_applies_on_an_empty_database(temp_database):
    assert "009_crew_runs.sql" in db.migrate()
    conn = db.connect()
    assert [c["name"] for c in conn.execute("PRAGMA table_info(clips)")][-1] == "group_id"
    (fk,) = [f for f in conn.execute("PRAGMA foreign_key_list(clips)") if f["from"] == "group_id"]
    assert (fk["table"], fk["to"], fk["on_delete"]) == ("groups", "id", "SET NULL")


def test_the_migration_applies_on_top_of_every_other_migration(temp_database, tmp_path):
    folder = tmp_path / "migrations"
    folder.mkdir()
    others = [f.name for _, f in db.migration_files() if f.name != "009_crew_runs.sql"]
    assert {"002_clips.sql", "007_groups.sql", "008_group_clips.sql", "015_password_resets.sql"} <= set(others)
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
    assert conn.execute("SELECT group_id FROM clips WHERE id = 'solo_1'").fetchone() == {"group_id": None}
    conn.execute("INSERT INTO clips (id, user_id, kind, group_id, original_name, run_dir, festival, context,"
                 " created_at) VALUES ('crew_1', 'u_1', 'crew', 'g_1', 'a.mp4', 'r', 'beachplease', '{}', 't')")
    with pytest.raises(Exception, match="FOREIGN KEY"):
        conn.execute("UPDATE clips SET group_id = 'g_nope' WHERE id = 'crew_1'")
    conn.execute("DELETE FROM groups WHERE id = 'g_1'")            # the last member left: the edit stays, crew-less
    assert conn.execute("SELECT id, group_id FROM clips WHERE kind = 'crew'").fetchall() == \
        [{"id": "crew_1", "group_id": None}]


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


@pytest.mark.parametrize("spans,why", [
    ([], "Drop at least 2 videos filmed at the same moment"),
    ([10.0], "Drop at least 2 videos filmed at the same moment"),
    ([10.0, 11.5], "Your videos do not overlap for 3 s"),             # 2.5 s
])
def test_a_crew_that_cannot_combine_is_409_with_why_not(env, fan, monkeypatch, spans, why):
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = crew(ana, bogdan)
    place(env, monkeypatch, group_id, [((ana, bogdan)[k % 2], s) for k, s in enumerate(spans)])
    r = start(bogdan, group_id)
    assert r.status_code == 409
    assert r.json() == {"why_not": why, "detail": why, "code": "cannot_combine"}
    assert r.json()["why_not"] == bogdan.get(f"/api/groups/{group_id}/timeline").json()["why_not"]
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
                                "status", "ok", "started_at")} == \
        {"id": run_id, "user_id": bogdan.user["id"], "kind": "crew", "group_id": group_id,
         "original_name": "01_phone_0.mp4", "festival": "beachplease", "event_id": EVENT_ID, "status": "queued",
         "ok": None, "started_at": None}
    assert row["created_at"].endswith("Z")
    assert json.loads(row["events"]) == [EVENT_STEP]
    context = json.loads(row["context"])
    assert context["event"] == TEST_EVENT.public() and context["festival"] == "beachplease"
    assert [(v["id"], v["user_id"], v["file"]) for v in context["crew"]["videos"]] == \
        [(first, ana.user["id"], "01_phone_0.mp4"), (second, bogdan.user["id"], "02_phone_1.mp4")]
    for video_id, name in ((first, "01_phone_0.mp4"), (second, "02_phone_1.mp4")):
        linked = Path(row["run_dir"]) / "upload" / name
        dropped = next(api.RUNS_DIR.glob(f"groups/{group_id}/{video_id}/*.mp4"))
        assert linked.read_bytes() == dropped.read_bytes() and linked.stat().st_ino == dropped.stat().st_ino


def test_a_second_start_while_one_is_queued_or_processing_is_409_with_its_id(env, fan, monkeypatch):
    """US-10 AC5: the app follows the running edit. AC6: once it is done, a new version starts and the old one stays."""
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = ready_crew(env, monkeypatch, ana, bogdan)
    first = start(ana, group_id).json()["id"]
    for state in ("queued", "processing"):
        db.connect().execute("UPDATE clips SET status = ? WHERE id = ?", (state, first))
        r = start(bogdan, group_id)
        assert r.status_code == 409
        assert r.json() == {"id": first, "detail": "your crew's edit is already being made: follow it",
                            "code": "crew_run_in_progress"}
    assert [row["id"] for row in crew_rows()] == [first] and env.queued == [first]
    for state in ("failed", "finished"):
        db.connect().execute("UPDATE clips SET status = ? WHERE kind = 'crew'", (state,))
        assert start(bogdan, group_id).status_code == 201
    assert len(crew_rows()) == 3 and len(env.queued) == 3 and len(run_folders()) == 3


def test_two_members_pressing_at_once_get_one_edit(env, fan, monkeypatch):
    """Both reach start() at the same moment (a barrier holds them before the transaction) and reading the crew's
    videos takes a while: without the write lock both would find no edit in progress. With BEGIN IMMEDIATE the second
    waits for the first's row, then gets crew_run_in_progress with its id; its folder is removed."""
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
    assert [r.json() for r in answers if r.status_code == 409] == \
        [{"id": winner, "detail": "your crew's edit is already being made: follow it", "code": "crew_run_in_progress"}]
    assert [row["id"] for row in crew_rows()] == [winner] and env.queued == [winner] and run_folders() == [winner]


def test_the_edit_takes_the_event_with_the_longest_shared_stretch():
    def v(i, event, start, end, status="placed"):
        return {"id": f"gc_{i}", "event_id": event, "status": status, "master_start_s": start, "master_end_s": end}
    videos = [v(1, "n3", 0, 10), v(2, "n3", 6, 16), v(3, "n4", 0, 10), v(4, "n4", 2, 12), v(5, "n4", 0, 10, "failed"),
              v(6, "n3", 0, 5)]
    assert crew_runs.choose_videos(videos) == ("n4", [videos[2], videos[3]])   # 8 s against 4 s


def test_the_edit_keeps_its_videos_when_a_member_removes_one_or_leaves(env, fan, monkeypatch):
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = crew(ana, bogdan)
    first, second = place(env, monkeypatch, group_id, [(ana, 10.0), (bogdan, 10.5)])
    assert start(ana, group_id).status_code == 201
    run_dir = Path(crew_rows()[0]["run_dir"])
    before = {p.name: p.read_bytes() for p in (run_dir / "upload").iterdir()}
    assert ana.delete(f"/api/groups/{group_id}/clips/{first}").status_code == 204
    assert bogdan.delete(f"/api/groups/{group_id}/members/me").status_code == 204
    wait_until(lambda: not (api.RUNS_DIR / "groups" / group_id / second).exists())
    assert {p.name: p.read_bytes() for p in (run_dir / "upload").iterdir()} == before


# --- the job --------------------------------------------------------------------------------------------------------

def test_the_job_makes_the_edit_like_a_solo_clip(env, fan, monkeypatch, stand_in):
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = ready_crew(env, monkeypatch, ana, bogdan)
    run_id = start(ana, group_id).json()["id"]
    calls = []
    monkeypatch.setattr(orchestrator, "run_crew", fake_run_crew(calls))
    crew_runs.process(run_id)
    run_dir = api.RUNS_DIR / run_id
    assert calls == [{"clips": [run_dir / "upload" / "01_phone_0.mp4", run_dir / "upload" / "02_phone_1.mp4"],
                      "run_dir": run_dir, "metadata_path": Path(stand_in["metadata"])}]
    clip = clips.get(run_id)
    assert clip["events"] == [EVENT_STEP, {"step": "sync", "state": "started"},
                              {"step": "crew", "state": "done", "line": "CREW: 2 angles"},
                              {"state": "finished", "ok": True, "problems": [], "failed_checks": [],
                               "seconds": {"total": 0.1}}]
    assert (clip["status"], clip["ok"], clip["duration_s"], clip["hook_caption"]) == \
        ("finished", True, 16.6, "POV: drop-ul la Yeat")
    assert clip["sync"] == {"status": "ok", "artist": "Yeat", "song": "FE!N", "section": "chorus"}  # the soundtrack's
    assert clip["original_name"] == "02_phone_1.mp4"                  # the soundtrack: the "before" of the edit
    assert json.loads((run_dir / "sync.json").read_text())["song"] == "FE!N" and (run_dir / "sent.json").exists()
    assert (run_dir / "poster.jpg").read_bytes()[:2] == b"\xff\xd8"


def test_a_crew_error_fails_the_edit_with_its_reason(env, fan, monkeypatch, caplog):
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = ready_crew(env, monkeypatch, ana, bogdan)
    run_id = start(ana, group_id).json()["id"]
    reason = "the clips overlap for only 2.6 s on the beat; a crew edit needs at least 3 s"
    monkeypatch.setattr(orchestrator, "run_crew", fake_run_crew(error=CREW.CrewError(reason, [])))
    crew_runs.process(run_id)
    clip = clips.get(run_id)
    assert (clip["status"], clip["error"]) == ("failed", reason)                 # CREW's reason, as the app shows it
    assert clip["events"][-1] == {"state": "failed", "error": reason}
    assert f"crew edit {run_id}: CREW cannot make it: {reason}" in caplog.text


def test_another_crash_fails_the_edit_with_its_error(env, fan, monkeypatch, caplog):
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = ready_crew(env, monkeypatch, ana, bogdan)
    run_id = start(ana, group_id).json()["id"]
    monkeypatch.setattr(orchestrator, "run_crew", fake_run_crew(error=RuntimeError("the render broke")))
    crew_runs.process(run_id)
    assert clips.get(run_id)["error"] == "RuntimeError: the render broke"
    assert f"crew edit {run_id} failed" in caplog.text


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


def test_an_event_gone_from_the_catalogue_fails_the_edit(env, fan, monkeypatch):
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = ready_crew(env, monkeypatch, ana, bogdan)
    run_id = start(ana, group_id).json()["id"]
    with_events(monkeypatch, [], Path("unused"))
    monkeypatch.setattr(orchestrator, "run_crew", fake_run_crew())
    crew_runs.process(run_id)
    assert clips.get(run_id)["error"] == \
        f"LookupError: the event '{EVENT_ID}' is not in beachplease's catalogue any more"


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
    for member in (ana, bogdan, cezar):                     # the starter and the others alike
        assert set(reads(member, run_id).values()) == {200}
        assert sse_events(member.get(f"/api/runs/{run_id}/events").text) == clips.get(run_id)["events"]
        r = member.get(f"/api/clips/{run_id}/download")
        assert r.content == final
        assert r.headers["content-disposition"].startswith('attachment; filename="GLOW_BeachPlease_')
        assert member.get(f"/api/runs/{run_id}/files/final.mp4").content == final
        assert member.get(f"/api/clips/{run_id}/original").content == \
            (api.RUNS_DIR / run_id / "upload" / "02_phone_1.mp4").read_bytes()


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


def test_only_the_starter_retries_a_crew_edit(env, fan, monkeypatch):
    ana, bogdan = fan("ana"), fan("bogdan")
    group_id = ready_crew(env, monkeypatch, ana, bogdan)
    run_id = start(ana, group_id).json()["id"]
    monkeypatch.setattr(orchestrator, "run_crew", fake_run_crew(error=RuntimeError("the render broke")))
    crew_runs.process(run_id)
    assert code(bogdan.post(f"/api/runs/{run_id}/retry")) == (404, "not_found")          # a member, not the starter
    assert clips.get(run_id)["status"] == "failed" and env.queued == [run_id]
    r = ana.post(f"/api/runs/{run_id}/retry")
    assert (r.status_code, r.json()) == (202, {"id": run_id})
    assert env.queued == [run_id, run_id]           # the editing queue, whose job runs CREW for it (test above)
    assert (clips.get(run_id)["status"], clips.get(run_id)["events"]) == ("queued", [EVENT_STEP])
    assert code(ana.post(f"/api/runs/{run_id}/retry")) == (409, "not_failed")


# --- the timeline and my clips --------------------------------------------------------------------------------------

def test_the_timeline_lists_the_crews_edits_newest_first(env, fan, monkeypatch):
    ana, bogdan, cezar = fan("ana"), fan("bogdan"), fan("cezar")
    group_id, first = made(env, monkeypatch, ana, bogdan)
    other_crew = ready_crew(env, monkeypatch, cezar)
    assert start(cezar, other_crew).status_code == 201
    second = start(bogdan, group_id).json()["id"]
    body = ana.get(f"/api/groups/{group_id}/timeline").json()
    assert [e["id"] for e in body["edits"]] == [second, first]
    edits = {e["id"]: e for e in body["edits"]}
    mine = {c["id"]: c for c in ana.get("/api/clips").json()["clips"]}
    assert set(edits[first]) == SUMMARY_KEYS and edits[first] == mine[first]              # the same ClipSummary
    assert (edits[first]["kind"], edits[first]["status"], edits[first]["download_url"]) == \
        ("crew", "finished", f"/api/clips/{first}/download")
    assert (edits[second]["kind"], edits[second]["status"], edits[second]["after_url"]) == ("crew", "queued", None)
    assert body["edits"] == bogdan.get(f"/api/groups/{group_id}/timeline").json()["edits"]
    # /api/clips: the starter's own list has their edit, not the friends' (they find those on the crew page)
    assert [c["id"] for c in bogdan.get("/api/clips").json()["clips"]] == [second]
    assert first in mine and second not in mine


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
    """The API with a one-thread worker of this test's own (stopped afterwards): video SYNCs and the editing queue's
    jobs, crew edits included, really run on it."""
    _env(tmp_path, monkeypatch, stand_in, record_jobs=False)
    worker = ThreadPoolExecutor(max_workers=1)
    monkeypatch.setattr(api, "worker", worker)
    with TestClient(api.app) as client:
        yield SimpleNamespace(client=client, tmp=tmp_path)
    worker.shutdown(wait=True)


def sync_by_name(offsets: dict[str, float]):
    """A stand-in SYNC that places each video at the master second given for its file name."""
    def run(clip, metadata_path=None, run_dir=None, plot=True):
        return fake_sync("ok", offsets[Path(clip).name])(clip, metadata_path, run_dir, plot)
    return run


def test_a_crew_edit_streams_on_the_shared_worker(live, monkeypatch):
    """Videos placed on the worker, the edit queued behind them; a friend follows the stream to the end and every
    member downloads the same file."""
    ana, bogdan = _signup("ana"), _signup("bogdan")
    group_id = crew(ana, bogdan)
    monkeypatch.setattr(SYNC, "run", sync_by_name({"a.mp4": 10.0, "b.mp4": 10.5}))
    monkeypatch.setattr(orchestrator, "run_crew", fake_run_crew())
    for browser, tone, name in ((ana, 440, "a.mp4"), (bogdan, 550, "b.mp4")):
        assert drop(browser, group_id, video(live.tmp, tone, 4.0), name=name).status_code == 201
    assert settle(ana, group_id)["can_combine"] is True
    run_id = start(ana, group_id).json()["id"]
    events = sse_events(bogdan.get(f"/api/runs/{run_id}/events").text)
    assert [e.get("step", e.get("state")) for e in events] == ["event", "sync", "crew", "finished"]
    assert events[-1]["ok"] is True
    downloads = {b.get(f"/api/clips/{run_id}/download").content for b in (ana, bogdan)}
    assert downloads == {(api.RUNS_DIR / run_id / "final.mp4").read_bytes()}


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

