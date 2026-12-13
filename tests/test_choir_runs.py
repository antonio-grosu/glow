"""CHOIR runs (BE-24, glow/choir_runs.py, glow/choir_api.py) through real requests: migration 016 (the clips table
rebuilt: every row, column, index and reference kept, 'choir' allowed), staff only (401, 403), coverage (phones and
usable, every rule, the part: a section or a range, 400 for a bad one), start (404, 409 not_enough_phones with why_not
and why_not_code, 409 choir_run_in_progress, also for two staff members pressing at once; the row, the linked videos,
the queue), the job on the editing worker (orchestrator.run_choir, a stand-in here; CHOIR's refusal; a clip removed or
consent taken back while it waited), who reads it (any staff member; fans 404), the event's CHOIR list and its credits,
retry, the restart, and every place a CHOIR row must not show up (my clips, the solo limit, the staff share-out and
review queue, perks, the priority lane, ECHO's features, TikTok posts).

The fan clips are rows made here with what a finished solo run leaves (sync.json, pow.json's LOOK, the upload). The
slow test (pytest -m slow, about 2 minutes, needs footage/) runs the real chain on the 6 synthetic phones.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from glow import (api, assign, auth, choir_runs, clips, db, events, orchestrator, perks, refcache, staff_api, terms,
                  users)
from glow.agents import choir as CHOIR
from glow.agents import echo
from glow.media import show_path
from tests.conftest import ROOT, needs_footage

PASSWORD = "Costinesti-2026 drop"
EVENT_ID = "ev_choir"
SECTIONS = {"bpm": 150, "drop_s": 10.0, "chorus_s": [14.0, 19.6], "break_s": [19.6, 20.4], "drop2_s": 20.4,
            "outro_s": 24.0}
EVENT = {"festival": "beachplease", "stage": "Main Stage", "night": "Noaptea 4",
         "starts_at": "2026-07-09T20:00:00+03:00", "ends_at": "2026-07-10T04:00:00+03:00",
         "sets": [{"artist": "Yeat", "song": "Talk", "ref_start_s": 0.0, "ref_end_s": 26.0}]}
CHORUS = {"section": "chorus", "song": "Talk", "artist": "Yeat", "from_s": 14.0, "to_s": 19.6}
# the 6 synthetic phones' places on the concert (footage/ground_truth.json)
PHONES = [(1.0, 24.0), (3.0, 20.0), (12.0, 10.4), (12.0, 10.4), (12.0, 10.4), (12.0, 10.4)]
IN_PROGRESS = "choir_run_in_progress"


# --- fixtures and helpers -------------------------------------------------------------------------------------------

@pytest.fixture(scope="session")
def videos(tmp_path_factory):
    """video(seconds): a small video with picture and sound of that length, made once per length."""
    folder, made = tmp_path_factory.mktemp("choir_videos"), {}

    def video(seconds: float) -> Path:
        if seconds not in made:
            path = folder / f"v_{seconds}.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=d={seconds}:s=64x64:r=10",
                            "-f", "lavfi", "-i", f"sine=f=440:d={seconds}:r=48000", "-c:v", "libx264", "-pix_fmt",
                            "yuv420p", "-c:a", "aac", "-shortest", str(path)], check=True)
            made[seconds] = path
        return made[seconds]
    return video


def make_event(tmp_path: Path, event_id: str = EVENT_ID, night: str = "Noaptea 4", starts: str = EVENT["starts_at"],
               ends: str = EVENT["ends_at"]) -> str:
    """The test event with the song's sections, and a ready audio reference (a file in this test's folder); returns
    the reference as SYNC names it in sync.json."""
    events.create_event({**EVENT, "night": night, "starts_at": starts, "ends_at": ends}, None, event_id=event_id,
                        extra={"simulated": True}, set_extras=[SECTIONS])
    ref = tmp_path / f"ref_{event_id}.wav"
    ref.write_bytes(b"RIFF")
    db.connect().execute("INSERT INTO event_references (id, event_id, path, kind, status, created_at)"
                         " VALUES (?, ?, ?, 'audio', 'ready', ?)", (f"ref_{event_id}", event_id, str(ref),
                                                                    auth.iso(auth.utc_now())))
    return show_path(ref)


@pytest.fixture
def env(tmp_path, monkeypatch, videos):
    """The API started as in production with the test event; the editing queue's jobs are recorded in env.queued, not
    run. env.fan(name, consents=True) makes a fan (terms with the usage clause accepted, or none); env.solo(...) one
    of their finished clips; env.staff(name) a staff member signed in in a browser of their own."""
    monkeypatch.setenv("GLOW_ENV", "production")
    monkeypatch.setattr(events, "METADATA_DIR", tmp_path / "events")
    monkeypatch.setattr(events, "REFS_DIR", tmp_path / "references")
    monkeypatch.setattr(refcache, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(api, "RUNS_DIR", tmp_path / "web")
    queued: list[str] = []
    monkeypatch.setattr(api, "queue", queued.append)
    with TestClient(api.app) as client:
        reference = make_event(tmp_path)
        ns = SimpleNamespace(client=client, queued=queued, tmp=tmp_path, reference=reference, videos=videos)
        ns.fan = lambda name, consents=True: fan(name, consents)
        ns.solo = lambda user, offset, seconds=10.4, **kw: solo(ns, user, offset, seconds, **kw)
        ns.staff = staff
        yield ns


def fan(name: str, consents: bool = True) -> dict:
    user = users.create_user(f"{name}@example.com", PASSWORD)
    if consents:
        terms.accept(user["id"], terms.current().version)      # the current terms have the usage clause
    return user


def staff(name: str) -> TestClient:
    browser = TestClient(api.app)
    browser.user = users.create_user(f"{name}@beachplease.ro", PASSWORD, role="staff", display_name=name.title())
    assert browser.post("/api/auth/login", json={"email": f"{name}@beachplease.ro", "password": PASSWORD}).status_code \
        == 200
    return browser


def signed_in(user: dict) -> TestClient:
    browser = TestClient(api.app)
    assert browser.post("/api/auth/login", json={"email": user["email"], "password": PASSWORD}).status_code == 200
    browser.user = user
    return browser


def solo(env, user: dict, offset: float | None, seconds: float = 10.4, *, status: str = "finished", sync: str = "ok",
         unusable: tuple = (), reference: str | None = None, name: str = "IMG_0001.mp4", event_id: str = EVENT_ID,
         look: bool = True) -> str:
    """A solo clip of the fan, as a finished run leaves it: the upload (`seconds` long), sync.json (SYNC's status and
    offset on `reference`, by default the event's) and pow.json's LOOK (unusable: (start, end), clip seconds)."""
    clip_id = f"{Path(name).stem}_{uuid4().hex[:8]}"
    run_dir = api.RUNS_DIR / clip_id
    (run_dir / "upload").mkdir(parents=True)
    shutil.copyfile(env.videos(seconds), run_dir / "upload" / name)
    (run_dir / "sync.json").write_text(json.dumps({"agent": "SYNC", "status": sync, "master_offset_s": offset,
                                                   "reference": reference or env.reference}))
    if look:
        (run_dir / "pow.json").write_text(json.dumps({"look": {"unusable": [
            {"start": a, "end": b, "reason": "blocked"} for a, b in unusable]}}))
    context = {"festival": "beachplease", "event": {"id": event_id}, "candidates": 1, "recorded_at": None,
               "recorded_at_source": None}
    db.connect().execute(
        "INSERT INTO clips (id, user_id, original_name, run_dir, festival, event_id, context, status, ok, created_at)"
        " VALUES (?, ?, ?, ?, 'beachplease', ?, ?, ?, ?, ?)",
        (clip_id, user["id"], name, str(run_dir), event_id, json.dumps(context), status,
         1 if status == "finished" else None, auth.iso(auth.utc_now())))
    return clip_id


def six_phones(env, consenting: int = 5) -> list[dict]:
    """The 6 synthetic phones' places, one fan each; the first `consenting` fans accepted the usage clause."""
    fans = [env.fan(f"fan{i}", consents=i < consenting) for i in range(6)]
    for user, (offset, seconds) in zip(fans, PHONES, strict=True):
        env.solo(user, offset, seconds)
    return fans


def coverage(browser: TestClient, event_id: str = EVENT_ID, **params):
    return browser.get(f"/api/staff/events/{event_id}/choir/coverage", params=params or {"section": "chorus"})


def start(browser: TestClient, part: dict | None = None, event_id: str = EVENT_ID):
    return browser.post(f"/api/staff/events/{event_id}/choir", json={"part": part or {"section": "chorus"}})


def code(r) -> tuple[int, str]:
    return r.status_code, r.json().get("code")


def choir_rows() -> list[dict]:
    return db.connect().execute("SELECT * FROM clips WHERE kind = 'choir' ORDER BY created_at, rowid").fetchall()


def run_folders() -> list[str]:
    return sorted(p.name for p in api.RUNS_DIR.iterdir() if p.name.startswith((".choir", "choir"))) \
        if api.RUNS_DIR.exists() else []


def fake_run_choir(calls: list | None = None, error: Exception | None = None, soundtrack: int = 0,
                   seconds: dict | None = None):
    """Stands in for orchestrator.run_choir: two steps, then what the real one leaves in the run folder (the
    soundtrack's sync.json and sent.json in its clips/ folder, choir.json with every phone's credit, edit.edl.json,
    hook.json, glow.json, final.mp4: a copy of the first phone) and its report, or the error. seconds: {phone index:
    seconds on screen}, by default 2.0 each."""
    def run_choir(clips_, part, run_dir, on_step=lambda e: None, metadata_path=None, render=True, log=print):
        paths, run_dir = [Path(c) for c in clips_], Path(run_dir)
        if calls is not None:
            calls.append({"clips": paths, "part": part, "metadata_path": Path(metadata_path)})
        on_step({"step": "sync", "state": "started"})
        on_step({"step": "sync", "state": "done", "line": f"SYNC: {len(paths)} phones"})
        if error:
            raise error
        for i, p in enumerate(paths):
            d = CHOIR.clip_dir(run_dir, i, p)
            d.mkdir(parents=True)
            (d / "sync.json").write_text(json.dumps({"status": "ok", "artist": "Yeat", "song": "Talk",
                                                     "section": "chorus"}))
            (d / "sent.json").write_text("{}")
        on_screen = seconds or {i: 2.0 for i in range(len(paths))}
        rows = [{"clip": show_path(p), "key": f"fan:{p.name}", "used": bool(on_screen.get(i)) or i == soundtrack,
                 "seconds_on_screen": on_screen.get(i, 0.0), "soundtrack": i == soundtrack, "why_not": None}
                for i, p in enumerate(paths)]
        (run_dir / "choir.json").write_text(json.dumps({"agent": "CHOIR", "part": {**CHORUS, "asked": part},
                                                        "clips": rows}))
        (run_dir / "edit.edl.json").write_text(json.dumps({"metrics": {"duration_s": 7.2}}))
        (run_dir / "hook.json").write_text(json.dumps({"hook": {"in_s": 0.4}, "moment": {"t": 0.5},
                                                       "caption": {"text": "POV: refrenul la Yeat"}}))
        shutil.copyfile(paths[0], run_dir / "final.mp4")
        report = {"clip": show_path(paths[soundtrack]), "clips": [show_path(p) for p in paths], "ok": True,
                  "problems": [], "checks": [{"name": "loudness", "ok": True}], "seconds": {"total": 1.0}}
        (run_dir / "glow.json").write_text(json.dumps({**report, "lines": ["CHOIR: 5 phones"]}))
        return report
    return run_choir


def started(env, browser: TestClient | None = None) -> str:
    """Six phones, a staff member, and a CHOIR run of the chorus started; its id."""
    six_phones(env)
    r = start(browser or env.staff("ioana"))
    assert r.status_code == 201, r.text
    return r.json()["id"]


# --- migration 016 --------------------------------------------------------------------------------------------------

def _schema(conn) -> dict:
    """What must survive the rebuild: every row of clips (rowid included), its columns, its references, the
    definitions of its indexes and of every other table and index."""
    return {
        "rows": conn.execute("SELECT rowid, * FROM clips ORDER BY rowid").fetchall(),
        "columns": conn.execute("SELECT * FROM pragma_table_xinfo('clips')").fetchall(),
        "references": sorted(tuple(sorted((k, v) for k, v in r.items() if k not in ("id", "seq")))
                             for r in conn.execute("SELECT * FROM pragma_foreign_key_list('clips')").fetchall()),
        "indexes": conn.execute("SELECT name, sql FROM sqlite_master WHERE type = 'index' AND tbl_name = 'clips'"
                                " ORDER BY name").fetchall(),
        "others": conn.execute("SELECT type, name, sql FROM sqlite_master WHERE tbl_name NOT IN ('clips',"
                               " 'schema_migrations') ORDER BY type, name").fetchall(),
    }


def _migrations(tmp_path: Path, upto: int) -> Path:
    folder = tmp_path / f"migrations_{upto}"
    folder.mkdir()
    for number, file in db.migration_files():
        if number <= upto:
            shutil.copyfile(file, folder / file.name)
    return folder


def _fill(conn) -> None:
    """A row in every table that touches clips, every column of clips set on one of them."""
    now = "2026-07-10T00:41:00Z"
    for uid, role in (("u_fan", "fan"), ("u_staff", "staff"), ("u_rev", "staff")):
        conn.execute("INSERT INTO users (id, email, password_hash, role, created_at, password_changed_at)"
                     " VALUES (?, ?, 'x', ?, ?, ?)", (uid, f"{uid}@example.com", role, now, now))
    conn.execute("INSERT INTO groups (id, name, festival, owner_id, invite_code, created_at)"
                 " VALUES ('g_1', 'Gașca', 'beachplease', 'u_fan', 'K7Q29MZD', ?)", (now,))
    full = ("c_full", "u_fan", "crew", "fan.mp4", "/runs/web/c_full", "beachplease", "ev_1", now, "fan",
            '{"festival": "beachplease"}', "finished", 1, "err", "[]", '["loudness"]', '[{"step": "event"}]', 17.4,
            '{"status": "ok"}', "POV: drop", '{"cuts": 9}', now, now, now, "g_1", "cannot_combine", "u_staff", now,
            "approved", "nice", "u_rev", now)
    conn.execute(f"INSERT INTO clips VALUES ({', '.join('?' * len(full))})", full)
    conn.execute("INSERT INTO clips (id, user_id, original_name, run_dir, festival, context, created_at)"
                 " VALUES ('c_min', 'u_fan', 'b.mp4', '/runs/web/c_min', 'beachplease', '{}', ?)", (now,))
    conn.execute("DELETE FROM clips WHERE id = 'c_min'")          # a gap in the rowids, which must stay
    conn.execute("INSERT INTO clips (id, user_id, original_name, run_dir, festival, context, created_at)"
                 " VALUES ('c_solo', 'u_fan', 'c.mp4', '/runs/web/c_solo', 'beachplease', '{}', ?)", (now,))
    conn.execute("INSERT INTO clip_posts (id, clip_id, user_id, origin, festival, url, video_id, author_name, title,"
                 " linked_at) VALUES ('p_1', 'c_full', 'u_fan', 'glow', 'beachplease',"
                 " 'https://www.tiktok.com/@ana/video/1', '1', 'ana', '', ?)", (now,))
    conn.execute("INSERT INTO post_stats (post_id, fetched_at, views, likes, comments, shares, source)"
                 " VALUES ('p_1', ?, 10, 1, 0, 0, 'simulated')", (now,))
    conn.execute("INSERT INTO user_perks (user_id, perk_id, source_clip_id, source_post_id, unlocked_at)"
                 " VALUES ('u_fan', 'bp-badge', 'c_solo', NULL, ?)", (now,))


def test_migration_016_keeps_every_row_column_index_and_reference(temp_database, tmp_path):
    db.migrate(_migrations(tmp_path, 15))
    conn = db.connect()
    _fill(conn)
    before = _schema(conn)
    assert db.migrate(_migrations(tmp_path, 16)) == ["016_choir_runs.sql"]
    after = _schema(conn)

    assert after["rows"] == before["rows"] and len(after["rows"]) == 2          # every value, every rowid
    assert after["columns"] == before["columns"]                    # names, order, types, NOT NULL, defaults
    assert after["references"] == before["references"]
    assert after["others"] == before["others"]                                  # no other table or index changed
    new = {"clips_event_id_kind": "CREATE INDEX clips_event_id_kind ON clips (event_id, kind, created_at DESC)"}
    old = {i["name"]: i["sql"] for i in before["indexes"]}
    assert {i["name"]: i["sql"] for i in after["indexes"]} == {**old, **new}
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

    # the CHECKs: 'choir' is a kind now; the others are as strict as before
    conn.execute("INSERT INTO clips (id, user_id, kind, original_name, run_dir, festival, context, created_at)"
                 " VALUES ('c_choir', 'u_staff', 'choir', 'x.mp4', '/x', 'beachplease', '{}', 'now')")
    for column, value in (("kind", "mosaic"), ("status", "done"), ("recorded_at_source", "guess"),
                          ("review_status", "maybe")):
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            conn.execute(f"INSERT INTO clips (id, user_id, original_name, run_dir, festival, context, created_at,"
                         f" {column}) VALUES ('c_bad', 'u_fan', 'x', '/x', 'beachplease', '{{}}', 'now', ?)", (value,))
    assert conn.execute("SELECT kind, status, events, review_status FROM clips WHERE id = 'c_choir'").fetchone() == \
        {"kind": "choir", "status": "queued", "events": "[]", "review_status": "new"}

    # the references to clips still work: refused when broken, and their ON DELETE still fires
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        conn.execute("INSERT INTO clip_posts (id, clip_id, user_id, origin, festival, url, video_id, author_name,"
                     " title, linked_at) VALUES ('p_2', 'c_gone', 'u_fan', 'glow', 'beachplease', 'u', '2', 'a', '',"
                     " 'now')")
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        conn.execute("UPDATE clips SET group_id = 'g_none' WHERE id = 'c_solo'")
    conn.execute("DELETE FROM clips WHERE id = 'c_full'")       # CASCADE: its post and the post's stats
    assert conn.execute("SELECT count(*) AS n FROM clip_posts").fetchone()["n"] == 0
    assert conn.execute("SELECT count(*) AS n FROM post_stats").fetchone()["n"] == 0
    conn.execute("DELETE FROM clips WHERE id = 'c_solo'")       # SET NULL: the perk stays, without its clip
    assert conn.execute("SELECT source_clip_id FROM user_perks").fetchone() == {"source_clip_id": None}
    conn.execute("DELETE FROM groups WHERE id = 'g_1'")         # clips.group_id ON DELETE SET NULL still holds
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_migration_016_applies_on_an_empty_database(temp_database):
    assert "016_choir_runs.sql" in db.migrate()
    assert db.pending() == []


# --- staff only -----------------------------------------------------------------------------------------------------

def routes(event_id: str = EVENT_ID) -> list[tuple[str, str, dict]]:
    return [("get", f"/api/staff/events/{event_id}/choir/coverage?section=chorus", {}),
            ("post", f"/api/staff/events/{event_id}/choir", {"json": {"part": {"section": "chorus"}}}),
            ("get", f"/api/staff/events/{event_id}/choir", {})]


def test_every_route_needs_a_staff_session(env):
    six_phones(env)
    fan_browser = signed_in(env.fan("someone"))
    for method, path, kw in routes():
        assert code(getattr(env.client, method)(path, **kw)) == (401, "not_signed_in")
        assert code(getattr(fan_browser, method)(path, **kw)) == (403, "forbidden")
    assert choir_rows() == [] and env.queued == []


def test_an_unknown_event_is_404_on_every_route(env):
    browser = env.staff("ioana")
    for method, path, kw in routes("ev_nope"):
        r = getattr(browser, method)(path, **kw)
        assert code(r) == (404, "not_found") and "ev_nope" in r.json()["detail"]


# --- coverage -------------------------------------------------------------------------------------------------------

def test_coverage_counts_the_phones_and_the_usable_ones(env):
    six_phones(env, consenting=5)                                 # the 6th fan never accepted the usage clause
    r = coverage(env.staff("ioana"))
    assert r.status_code == 200, r.text
    assert r.json() == {"part": CHORUS, "phones": 6, "usable": 5, "why_not": None, "why_not_code": None}


def test_coverage_of_a_range_and_its_part(env):
    six_phones(env)
    r = coverage(env.staff("ioana"), from_s=2.0, to_s=12.5)       # fan_01 and fan_02 only
    assert r.json() == {"part": {"section": None, "song": None, "artist": None, "from_s": 2.0, "to_s": 12.5},
                        "phones": 1, "usable": 1, "why_not": "Only one phone filmed 2.00-12.50 s of the concert",
                        "why_not_code": "one_phone"}
    assert coverage(env.staff("mara"), from_s=3.0, to_s=12.5).json()["usable"] == 2


def test_every_rule_of_a_usable_phone(env):
    """A phone covers the part if its own SYNC placed it on the event's current reference over the whole part; it is
    usable if SYNC is sure, its fan consents, its video is there and its picture is usable for a stretch that holds a
    whole beat."""
    ok = env.fan("ok")
    env.solo(ok, 12.0)                                            # usable
    env.solo(ok, 12.0)                                            # the same video again: counted once
    env.solo(env.fan("unsure"), 12.0, sync="unsure")              # covers, SYNC not sure
    env.solo(env.fan("other"), 12.0, reference="footage/official/old_ref.mp4")   # an older reference: not a phone
    env.solo(env.fan("late"), 14.5)                               # starts after the chorus
    env.solo(env.fan("short"), 12.0, seconds=6.0)                 # ends before it
    env.solo(env.fan("editing"), None, status="processing")      # still being edited
    env.solo(env.fan("failed"), 12.0, status="failed")
    env.solo(env.fan("unplaced"), None)                           # SYNC found nothing
    env.solo(env.fan("elsewhere"), 12.0, event_id="ev_other")     # another event
    env.solo(env.fan("blocked"), 12.0, unusable=[(2.0, 6.9)])     # 14.0-18.9 hidden: 0.7 s left, no whole beat
    env.solo(env.fan("dark"), 12.0, unusable=[(2.0, 4.0), (5.0, 7.6)])   # 1 s usable stretches only
    env.solo(env.fan("unlooked"), 12.0, look=False)               # LOOK never ran
    gone = env.solo(env.fan("gone"), 12.0)
    shutil.rmtree(api.RUNS_DIR / gone / "upload")
    env.solo(env.fan("nope", consents=False), 12.0)
    env.solo(env.fan("glimpse"), 12.0, unusable=[(2.0, 4.5), (6.0, 7.6)])   # 16.5-18.0 usable: 1.5 s holds a beat
    s = choir_runs.survey(EVENT_ID, {"section": "chorus"})
    assert [p["why_not"] for p in s.phones] == [None, "sync_unsure", "picture_unusable", "picture_unusable",
                                                "picture_unusable", "no_usage_clause", None]
    assert (len(s.phones), len(s.usable), s.why_not_code(), s.why_not()) == (7, 2, None, None)
    assert s.left_out() == [
        "1 clip(s) of this event still being edited",
        "1 clip(s) placed on an older reference recording of the event",
        "1 clip(s) of this event whose video is no longer on the server",
        "5 phone(s) that filmed the part: SYNC is not sure where it sits in the concert (1); the picture is unusable "
        "during the part (LOOK) (3); the fan has not accepted the terms' usage clause (1)"]


def test_a_fan_who_takes_the_clause_back_is_left_out(env):
    fans = six_phones(env, consenting=6)
    browser = env.staff("ioana")
    assert coverage(browser).json()["usable"] == 6
    db.connect().execute("DELETE FROM terms_acceptances WHERE user_id = ?", (fans[0]["id"],))
    assert coverage(browser).json()["usable"] == 5


@pytest.mark.parametrize("params, detail", [
    ({"section": "bridge"}, "the event's set list has no section 'bridge' (it knows: break, build-up, chorus, drop, "
                            "drop 2, outro)"),
    ({"section": "chorus", "song": "Another"}, "the event's set list has no section 'chorus' of the song 'Another'"),
    ({"from_s": 5.0, "to_s": 5.0}, "part must start at 0 s or later and end after it starts (from 5 s to 5 s)"),
    ({"from_s": -1.0, "to_s": 5.0}, "part must start at 0 s or later"),
    ({"from_s": 5.0}, "part needs a section (e.g. chorus) or from_s and to_s"),
    ({"to_s": "nan", "from_s": 1.0}, "part.to_s must be a number"),
    ({"from_s": "soon", "to_s": 5.0}, "query.from_s"),
])
def test_a_bad_part_is_400_invalid_request(env, params, detail):
    r = env.staff("ioana").get(f"/api/staff/events/{EVENT_ID}/choir/coverage", params=params)
    assert code(r) == (400, "invalid_request") and r.json()["detail"].startswith(detail), r.json()


def test_a_bad_part_in_the_body_is_400_and_stores_nothing(env):
    six_phones(env)
    browser = env.staff("ioana")
    for body in ({}, {"part": "chorus"}, {"part": {"section": ""}}, {"part": {"from_s": True, "to_s": 3}},
                 {"part": {"section": "solo"}}):
        assert code(browser.post(f"/api/staff/events/{EVENT_ID}/choir", json=body)) == (400, "invalid_request")
    assert code(browser.post(f"/api/staff/events/{EVENT_ID}/choir", content=b"part=chorus")) == \
        (400, "invalid_request")
    assert choir_rows() == [] and run_folders() == [] and env.queued == []


def test_without_section_times_a_range_is_needed(env):
    events.create_event({**EVENT, "night": "Noaptea 5", "starts_at": "2026-07-10T20:00:00+03:00",
                         "ends_at": "2026-07-11T04:00:00+03:00"}, None, event_id="ev_plain")
    r = env.staff("ioana").get("/api/staff/events/ev_plain/choir/coverage", params={"section": "chorus"})
    assert code(r) == (400, "invalid_request")
    assert r.json()["detail"] == "the event's set list has no section 'chorus' (it has no section times: give from_s " \
                                 "and to_s)"


# --- not enough phones ----------------------------------------------------------------------------------------------

def test_not_enough_phones_is_409_with_why_not_and_stores_nothing(env):
    browser = env.staff("ioana")
    r = start(browser)
    assert code(r) == (409, "not_enough_phones")
    assert r.json() == {"detail": "No phone filmed the chorus of Talk", "code": "not_enough_phones",
                        "why_not": "No phone filmed the chorus of Talk", "why_not_code": "no_phones"}
    env.solo(env.fan("ana"), 12.0)
    r = start(browser)
    assert (r.json()["why_not"], r.json()["why_not_code"]) == ("Only one phone filmed the chorus of Talk", "one_phone")
    env.solo(env.fan("bob", consents=False), 12.0)
    env.solo(env.fan("cip"), 12.0, sync="unsure")
    r = start(browser)
    assert (r.json()["why_not"], r.json()["why_not_code"]) == (
        "Only one of the 3 phones that filmed the chorus of Talk can be used: the fan has not accepted the terms' "
        "usage clause (1); SYNC is not sure where it sits in the concert (1)", "too_few_usable")
    assert coverage(browser).json()["why_not"] == r.json()["why_not"]
    assert choir_rows() == [] and run_folders() == [] and env.queued == []


def test_a_part_only_one_phone_filmed(env):
    six_phones(env)
    r = start(env.staff("ioana"), {"from_s": 1.5, "to_s": 2.5})
    assert code(r) == (409, "not_enough_phones")
    assert r.json()["why_not"] == "Only one phone filmed 1.50-2.50 s of the concert"


# --- starting a run -------------------------------------------------------------------------------------------------

def test_start_saves_a_queued_choir_run_of_the_usable_phones(env):
    fans = six_phones(env, consenting=5)
    browser = env.staff("ioana")
    r = start(browser)
    assert r.status_code == 201 and r.json().keys() == {"id"}
    run_id = r.json()["id"]
    assert run_id.startswith(f"choir_{EVENT_ID}_") and env.queued == [run_id]
    [row] = choir_rows()
    assert (row["id"], row["user_id"], row["kind"], row["event_id"], row["festival"], row["status"], row["group_id"]) \
        == (run_id, browser.user["id"], "choir", EVENT_ID, "beachplease", "queued", None)
    context = json.loads(row["context"])
    assert context["event"] == {"id": EVENT_ID, "name": "Beach, Please! 2026", "stage": "Main Stage",
                                "night": "Noaptea 4", "simulated": True}
    choir = context["choir"]
    assert (choir["asked"], choir["part"], choir["left_out"]) == (
        {"section": "chorus", "song": "Talk"}, CHORUS,
        ["1 phone(s) that filmed the part: the fan has not accepted the terms' usage clause (1)"])
    assert [v["user_id"] for v in choir["videos"]] == [f["id"] for f in fans[:5]]
    assert json.loads(row["events"]) == [{"step": "event", "state": "done", "line":
        "Beach, Please! · Main Stage · Noaptea 4 (simulat) · CHOIR of the chorus of Talk from 5 phones (left out: "
        "1 phone(s) that filmed the part: the fan has not accepted the terms' usage clause (1))"}]
    # the videos: hard links named NN_<8 hex>, never the fan's file name or clip id
    upload = api.RUNS_DIR / run_id / "upload"
    names = sorted(p.name for p in upload.iterdir())
    assert names == [v["file"] for v in choir["videos"]] and len(names) == 5
    for v in choir["videos"]:
        assert len(v["file"]) == len("01_0123abcd.mp4") and "IMG" not in v["file"]
        source = api.RUNS_DIR / v["clip_id"] / "upload" / "IMG_0001.mp4"
        assert (upload / v["file"]).stat().st_ino == source.stat().st_ino
    assert row["original_name"] == names[0]
    meta = json.loads((api.RUNS_DIR / run_id / "event.metadata.json").read_text())
    assert meta["sets"][0]["chorus_s"] == [14.0, 19.6] and Path(meta["reference_audio"]).name == f"ref_{EVENT_ID}.wav"
    assert run_folders() == [run_id]


def test_a_run_in_progress_is_409_with_its_id(env):
    run_id = started(env)
    for browser in (env.staff("mara"), env.staff("dan")):
        r = start(browser, {"from_s": 14.0, "to_s": 18.0})          # another part of the same event too
        assert code(r) == (409, IN_PROGRESS) and r.json()["id"] == run_id
    assert [row["id"] for row in choir_rows()] == [run_id] and env.queued == [run_id]
    db.connect().execute("UPDATE clips SET status = 'processing' WHERE id = ?", (run_id,))
    assert start(env.staff("eli")).json()["id"] == run_id
    make_event(env.tmp, "ev_two", "Noaptea 5", "2026-07-10T20:00:00+03:00", "2026-07-11T04:00:00+03:00")
    assert code(start(env.staff("flo"), event_id="ev_two")) == (409, "not_enough_phones")   # per event


def test_not_enough_phones_comes_before_the_run_in_progress(env):
    run_id = started(env)
    mara = env.staff("mara")
    assert code(start(mara, {"from_s": 1.5, "to_s": 2.5})) == (409, "not_enough_phones")
    assert code(start(mara)) == (409, IN_PROGRESS)
    assert choir_rows()[0]["id"] == run_id


def test_two_staff_pressing_at_once_get_one_run(env, monkeypatch):
    six_phones(env)
    a, b = env.staff("ioana"), env.staff("mara")
    both_linked = threading.Barrier(2, timeout=10)
    link = choir_runs._link

    def link_together(*args):
        files = link(*args)
        both_linked.wait()                      # both passed the early checks: the write lock decides
        return files
    monkeypatch.setattr(choir_runs, "_link", link_together)
    answers = []
    threads = [threading.Thread(target=lambda c=c: answers.append(start(c))) for c in (a, b)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert sorted(r.status_code for r in answers) == [201, 409]
    won = next(r for r in answers if r.status_code == 201).json()["id"]
    assert next(r for r in answers if r.status_code == 409).json() == {
        "detail": "a CHOIR clip of this event is already being made: follow it", "code": IN_PROGRESS, "id": won}
    assert [row["id"] for row in choir_rows()] == [won] and run_folders() == [won]


def test_a_clip_that_changes_while_starting_is_surveyed_again(env, monkeypatch):
    fans = six_phones(env, consenting=6)
    link, calls = choir_runs._link, []

    def link_then_withdraw(phones, folder, run_id):
        files = link(phones, folder, run_id)
        if not calls:
            db.connect().execute("DELETE FROM terms_acceptances WHERE user_id = ?", (fans[2]["id"],))
        calls.append(len(phones))
        return files
    monkeypatch.setattr(choir_runs, "_link", link_then_withdraw)
    r = start(env.staff("ioana"))
    assert r.status_code == 201 and calls == [6, 5]
    videos = clips.get(r.json()["id"])["context"]["choir"]["videos"]
    assert fans[2]["id"] not in {v["user_id"] for v in videos}
    assert run_folders() == [r.json()["id"]]                       # the first try's staging folder is gone


# --- the job --------------------------------------------------------------------------------------------------------

def test_the_worker_job_runs_choir_and_finishes(env, monkeypatch):
    run_id = started(env)
    calls = []
    monkeypatch.setattr(orchestrator, "run_choir", fake_run_choir(calls, soundtrack=2))
    evaluated = []
    monkeypatch.setattr(perks, "evaluate", lambda *a, **k: evaluated.append(a) or [])
    monkeypatch.setattr(echo, "features_from_run", lambda run_dir: pytest.fail("ECHO features of a CHOIR run"))
    api.run_job(run_id)                         # the worker's job: process() sends it here, then perks.after_run
    clip = clips.get(run_id)
    files = sorted((api.RUNS_DIR / run_id / "upload").iterdir())
    assert [c["clips"] for c in calls] == [files] and calls[0]["part"] == {"section": "chorus", "song": "Talk"}
    assert calls[0]["metadata_path"] == api.RUNS_DIR / run_id / "event.metadata.json"
    assert (clip["status"], clip["ok"], clip["error_code"], clip["duration_s"], clip["hook_caption"]) == \
        ("finished", True, None, 7.2, "POV: refrenul la Yeat")
    assert clip["original_name"] == files[2].name                  # the soundtrack phone is the "before"
    assert clip["sync"] == {"status": "ok", "artist": "Yeat", "song": "Talk", "section": "chorus"}
    assert clip["edit_features"] is None and clip["assigned_to"] is None and evaluated == []
    assert [e["state"] for e in clip["events"]] == ["done", "started", "done", "finished"]
    assert (api.RUNS_DIR / run_id / "poster.jpg").exists()


def test_choirs_refusal_fails_the_run_with_its_reason(env, monkeypatch):
    run_id = started(env)
    error = CHOIR.ChoirError("no beat heard in the part (14.00-19.60 s): CHOIR cuts on the beat", [])
    monkeypatch.setattr(orchestrator, "run_choir", fake_run_choir(error=error))
    api.process(run_id)
    clip = clips.get(run_id)
    assert (clip["status"], clip["error"], clip["error_code"]) == ("failed", str(error), "choir_not_possible")
    assert clip["events"][-1] == {"state": "failed", "error": str(error)}
    monkeypatch.setattr(orchestrator, "run_choir", fake_run_choir(error=RuntimeError("disk full")))
    db.connect().execute(f"UPDATE clips SET {clips.QUEUED_AGAIN} WHERE id = ?", (run_id,))
    api.process(run_id)
    assert (clips.get(run_id)["error"], clips.get(run_id)["error_code"]) == ("RuntimeError: disk full", None)


def test_a_clip_removed_or_consent_taken_back_while_waiting_is_left_out(env, monkeypatch):
    fans = six_phones(env, consenting=6)
    run_id = start(env.staff("ioana")).json()["id"]
    videos = clips.get(run_id)["context"]["choir"]["videos"]
    db.connect().execute("DELETE FROM terms_acceptances WHERE user_id = ?", (fans[0]["id"],))   # took it back
    db.connect().execute("DELETE FROM clips WHERE id = ?", (videos[1]["clip_id"],))           # removed
    calls = []
    monkeypatch.setattr(orchestrator, "run_choir", fake_run_choir(calls))
    api.process(run_id)
    assert [p.name for p in calls[0]["clips"]] == [v["file"] for v in videos[2:]]
    assert sorted(p.name for p in (api.RUNS_DIR / run_id / "upload").iterdir()) == [v["file"] for v in videos[2:]]
    clip = clips.get(run_id)
    assert clip["context"]["choir"]["left_out"][-1] == ("2 phone(s) whose clip was removed, or whose fan took the "
                                                        "usage clause back, before the run started")
    assert {user for user, _ in choir_runs.credited(clip)} == {f["id"] for f in fans[2:]}
    assert [c["fan_label"] for c in choir_runs.credits(clip)] == ["Fan 1", "Fan 2", "Fan 3", "Fan 4"]


def test_fewer_than_2_phones_left_when_the_job_starts_fails_it(env, monkeypatch):
    fans = six_phones(env, consenting=2)
    run_id = start(env.staff("ioana")).json()["id"]
    db.connect().execute("DELETE FROM terms_acceptances WHERE user_id = ?", (fans[1]["id"],))
    monkeypatch.setattr(orchestrator, "run_choir", lambda *a, **k: pytest.fail("CHOIR with 1 phone"))
    api.process(run_id)
    clip = clips.get(run_id)
    assert (clip["status"], clip["error_code"]) == ("failed", "choir_not_possible")
    assert clip["error"] == "CHOIR needs at least 2 phones; 1 of this run's 2 can still be used: start a new run"


# --- who reads it, the list and the credits -------------------------------------------------------------------------

def test_every_staff_member_reads_a_choir_run_and_fans_get_404(env, monkeypatch):
    fans = six_phones(env)
    ioana = env.staff("ioana")
    run_id = start(ioana).json()["id"]
    monkeypatch.setattr(orchestrator, "run_choir", fake_run_choir())
    api.process(run_id)
    for browser in (ioana, env.staff("mara")):
        events_ = browser.get(f"/api/runs/{run_id}/events")
        assert events_.status_code == 200 and '"state": "finished"' in events_.text
        assert browser.get(f"/api/runs/{run_id}/files/final.mp4").status_code == 200
        assert browser.get(f"/api/runs/{run_id}/files/glow.json").json()["lines"] == ["CHOIR: 5 phones"]
        download = browser.get(f"/api/clips/{run_id}/download")
        assert download.status_code == 200 and "GLOW_BeachPlease_" in download.headers["content-disposition"]
        assert browser.get(f"/api/clips/{run_id}/original").status_code == 200
        assert browser.get(f"/api/clips/{run_id}").json()["kind"] == "choir"
    fan_browser = signed_in(fans[0])
    for path in (f"/api/runs/{run_id}/events", f"/api/runs/{run_id}/files/final.mp4", f"/api/clips/{run_id}",
                 f"/api/clips/{run_id}/download", f"/api/clips/{run_id}/original", f"/api/clips/{run_id}/poster.jpg"):
        assert code(fan_browser.get(path)) == (404, "not_found"), path


def test_the_events_list_has_the_runs_with_part_and_credits(env, monkeypatch):
    fans = six_phones(env, consenting=5)
    with_post = clips.get(next(r["id"] for r in db.connect().execute(
        "SELECT id FROM clips WHERE user_id = ?", (fans[1]["id"],)).fetchall()))
    db.connect().execute(
        "INSERT INTO clip_posts (id, clip_id, user_id, origin, festival, url, video_id, author_name, title, checked,"
        " linked_at) VALUES ('p_1', ?, ?, 'glow', 'beachplease', 'https://www.tiktok.com/@ana.costinesti/video/7311',"
        " '7311', 'Ana', '', 1, ?)", (with_post["id"], fans[1]["id"], auth.iso(auth.utc_now())))
    db.connect().execute(       # an unchecked post: any link a fan pastes; no credit from it
        "INSERT INTO clip_posts (id, clip_id, user_id, origin, festival, url, video_id, author_name, title, checked,"
        " linked_at) SELECT 'p_2', id, user_id, 'glow', 'beachplease', 'https://www.tiktok.com/@famous/video/1', '1',"
        " 'X', '', 0, created_at FROM clips WHERE user_id = ?", (fans[2]["id"],))
    browser = env.staff("ioana")
    run_id = start(browser).json()["id"]
    assert browser.get(f"/api/staff/events/{EVENT_ID}/choir").json()["runs"][0]["credits"] == []   # queued
    monkeypatch.setattr(orchestrator, "run_choir", fake_run_choir(seconds={0: 1.2, 1: 3.4, 2: 2.0, 3: 0.0, 4: 2.0}))
    api.process(run_id)
    r = env.staff("mara").get(f"/api/staff/events/{EVENT_ID}/choir")
    assert r.status_code == 200
    [run] = r.json()["runs"]
    assert (run["id"], run["kind"], run["status"], run["part"], run["error_code"]) == \
        (run_id, "choir", "finished", CHORUS, None)
    assert run["left_out"] == ["1 phone(s) that filmed the part: the fan has not accepted the terms' usage clause (1)"]
    assert run["download_url"] == f"/api/clips/{run_id}/download" and run["posts"] == []
    assert run["credits"] == [         # per run labels; no handle: neither post is on a verified account (BE-08)
        {"fan_label": "Fan 1", "tiktok": None, "seconds_on_screen": 3.4},
        {"fan_label": "Fan 2", "tiktok": None, "seconds_on_screen": 2.0},
        {"fan_label": "Fan 3", "tiktok": None, "seconds_on_screen": 2.0},
        {"fan_label": "Fan 4", "tiktok": None, "seconds_on_screen": 1.2}]          # fan 3: not used
    credited = choir_runs.credited(clips.get(run_id))
    assert [user for user, _ in credited][0::3] == [fans[1]["id"], fans[0]["id"]]
    assert {user for user, _ in credited[1:3]} == {fans[2]["id"], fans[4]["id"]}
    assert "example.com" not in r.text and "IMG_0001" not in r.text and "costinesti" not in r.text


def test_the_list_is_the_events_own_newest_first(env, monkeypatch):
    first = started(env)
    db.connect().execute("UPDATE clips SET status = 'failed', error_code = 'choir_not_possible' WHERE id = ?", (first,))
    second = start(env.staff("mara")).json()["id"]
    runs = env.staff("dan").get(f"/api/staff/events/{EVENT_ID}/choir").json()["runs"]
    assert [(r["id"], r["error_code"]) for r in runs] == [(second, None), (first, "choir_not_possible")]
    make_event(env.tmp, "ev_two", "Noaptea 5", "2026-07-10T20:00:00+03:00", "2026-07-11T04:00:00+03:00")
    assert env.staff("eli").get("/api/staff/events/ev_two/choir").json() == {"runs": []}


def test_handle_comes_from_the_canonical_link():
    assert choir_runs.handle("https://www.tiktok.com/@ana_b.2/video/7311") == "@ana_b.2"
    assert choir_runs.handle("https://www.tiktok.com/v/7311.html") is None


# --- privacy of the credits, a withdrawn fan, the "before" video, left_out ------------------------------------------

def _link_post(clip_id: str, user_id: str, handle: str, *, verified: int = 0, checked: int = 1) -> None:
    db.connect().execute(
        "INSERT INTO clip_posts (id, clip_id, user_id, origin, festival, url, video_id, author_name, title, checked,"
        " verified, linked_at) VALUES (?, ?, ?, 'glow', 'beachplease', ?, ?, 'X', '', ?, ?, ?)",
        (f"p_{handle}", clip_id, user_id, f"https://www.tiktok.com/@{handle}/video/7311", f"7311{len(handle)}",
         checked, verified, auth.iso(auth.utc_now())))


def _solo_of(user: dict) -> str:
    return db.connect().execute("SELECT id FROM clips WHERE user_id = ? AND kind = 'solo'", (user["id"],)).fetchone()["id"]


def test_credit_labels_are_the_runs_own_and_a_handle_needs_a_verified_account(env, monkeypatch):
    """The credits never repeat BE-15's Fan #<hash> of the review queue (which would let staff tie a fan's clips to a
    name), and show a TikTok handle only for an account proven to be the fan's (BE-08): a checked post only proves the
    video exists."""
    fans = six_phones(env, consenting=6)
    _link_post(_solo_of(fans[1]), fans[1]["id"], "ana.real.name")              # checked, not verified
    ioana = env.staff("ioana")
    assert assign.assign_waiting()[0]                                         # the fans' clips reach review queues
    queue_labels = {staff_api.fan_label(f["id"]) for f in fans}
    run_id = start(ioana).json()["id"]
    monkeypatch.setattr(orchestrator, "run_choir", fake_run_choir(seconds={0: 1.0, 1: 3.0, 2: 2.0, 3: 2.0, 4: 0.5,
                                                                           5: 1.5}))
    api.process(run_id)
    credits = ioana.get(f"/api/staff/events/{EVENT_ID}/choir").json()["runs"][0]["credits"]
    assert [(c["fan_label"], c["tiktok"], c["seconds_on_screen"]) for c in credits] == [
        ("Fan 1", None, 3.0), ("Fan 2", None, 2.0), ("Fan 3", None, 2.0), ("Fan 4", None, 1.5), ("Fan 5", None, 1.0),
        ("Fan 6", None, 0.5)]
    assert not queue_labels & {c["fan_label"] for c in credits}
    assert "ana.real.name" not in ioana.get(f"/api/staff/events/{EVENT_ID}/choir").text
    db.connect().execute("UPDATE clip_posts SET verified = 1 WHERE id = 'p_ana.real.name'")   # once BE-08 proves it
    credits = ioana.get(f"/api/staff/events/{EVENT_ID}/choir").json()["runs"][0]["credits"]
    assert credits[0] == {"fan_label": "Fan 1", "tiktok": "@ana.real.name", "seconds_on_screen": 3.0}
    assert [user for user, _ in choir_runs.credited(clips.get(run_id))][0] == fans[1]["id"]


def test_a_fan_who_takes_the_clause_back_after_the_run_is_no_longer_served(env, monkeypatch):
    """After the run, the soundtrack fan takes the usage clause back: no staff member gets their raw video any more
    (as BE-15 hides a withdrawn fan's own clips), and the credits drop them. The rendered clip stays (Q21 is open)."""
    fans = six_phones(env, consenting=6)
    ioana, mara = env.staff("ioana"), env.staff("mara")
    run_id = start(ioana).json()["id"]
    monkeypatch.setattr(orchestrator, "run_choir", fake_run_choir(soundtrack=0))
    api.process(run_id)
    assert clips.get(run_id)["original_name"] == clips.get(run_id)["context"]["choir"]["videos"][0]["file"]
    assert mara.get(f"/api/clips/{run_id}/original").status_code == 200
    db.connect().execute("DELETE FROM terms_acceptances WHERE user_id = ?", (fans[0]["id"],))
    for browser in (ioana, mara):
        assert code(browser.get(f"/api/clips/{run_id}/original")) == (404, "not_found")
        run = browser.get(f"/api/staff/events/{EVENT_ID}/choir").json()["runs"][0]
        assert run["before_url"] is None and browser.get(f"/api/clips/{run_id}").json()["before_url"] is None
        assert [c["fan_label"] for c in run["credits"]] == ["Fan 1", "Fan 2", "Fan 3", "Fan 4", "Fan 5"]
        assert browser.get(f"/api/runs/{run_id}/files/final.mp4").status_code == 200     # the clip itself stays
        assert browser.get(f"/api/clips/{run_id}/download").status_code == 200
    assert fans[0]["id"] not in [user for user, _ in choir_runs.credited(clips.get(run_id))]
    terms.accept(fans[0]["id"], terms.current().version)                     # accepted again: served again
    assert mara.get(f"/api/clips/{run_id}/original").status_code == 200


def test_the_before_video_after_the_first_phone_was_left_out(env, monkeypatch):
    """The first phone is the run's "before" until CHOIR picks the soundtrack. Left out when the job starts, its link
    is gone: the next phone still there becomes the before; with none left there is no before_url and /original is
    404, never a 500."""
    fans = six_phones(env, consenting=6)
    ioana = env.staff("ioana")
    run_id = start(ioana).json()["id"]
    videos = clips.get(run_id)["context"]["choir"]["videos"]
    db.connect().execute("DELETE FROM terms_acceptances WHERE user_id = ?", (fans[0]["id"],))
    monkeypatch.setattr(orchestrator, "run_choir", fake_run_choir(error=RuntimeError("boom")))
    api.process(run_id)
    assert clips.get(run_id)["status"] == "failed"
    r = ioana.get(f"/api/clips/{run_id}/original")
    assert r.status_code == 200
    assert r.content == (api.RUNS_DIR / run_id / "upload" / videos[1]["file"]).read_bytes()
    assert ioana.get(f"/api/staff/events/{EVENT_ID}/choir").json()["runs"][0]["before_url"] == \
        f"/api/clips/{run_id}/original"
    for p in (api.RUNS_DIR / run_id / "upload").iterdir():                   # no phone left at all
        p.unlink()
    assert code(ioana.get(f"/api/clips/{run_id}/original")) == (404, "not_found")
    assert ioana.get(f"/api/staff/events/{EVENT_ID}/choir").json()["runs"][0]["before_url"] is None


def test_left_out_is_told_once_across_retries(env, monkeypatch):
    fans = six_phones(env, consenting=6)
    ioana = env.staff("ioana")
    run_id = start(ioana).json()["id"]
    db.connect().execute("DELETE FROM terms_acceptances WHERE user_id = ?", (fans[0]["id"],))
    monkeypatch.setattr(orchestrator, "run_choir", fake_run_choir(error=RuntimeError("boom")))
    api.process(run_id)
    for _ in range(2):
        assert ioana.post(f"/api/runs/{run_id}/retry").status_code == 202
        api.process(run_id)
    line = "1 phone(s) whose clip was removed, or whose fan took the usage clause back, before the run started"
    assert ioana.get(f"/api/staff/events/{EVENT_ID}/choir").json()["runs"][0]["left_out"] == [line]
    db.connect().execute("DELETE FROM terms_acceptances WHERE user_id = ?", (fans[1]["id"],))   # a new one: told
    assert ioana.post(f"/api/runs/{run_id}/retry").status_code == 202
    api.process(run_id)
    assert clips.get(run_id)["context"]["choir"]["left_out"] == [line, line]


# --- retry and restart ----------------------------------------------------------------------------------------------

def test_any_staff_member_tries_a_failed_run_again(env, monkeypatch):
    fans = six_phones(env)
    run_id = start(env.staff("ioana")).json()["id"]
    monkeypatch.setattr(orchestrator, "run_choir", fake_run_choir(error=RuntimeError("boom")))
    api.process(run_id)
    env.queued.clear()
    assert code(signed_in(fans[0]).post(f"/api/runs/{run_id}/retry")) == (404, "not_found")
    mara = env.staff("mara")
    assert mara.post(f"/api/runs/{run_id}/retry").json() == {"id": run_id} and env.queued == [run_id]
    assert code(mara.post(f"/api/runs/{run_id}/retry")) == (409, "not_failed")
    assert clips.get(run_id)["events"] == clips.get(run_id)["events"][:1]          # only the event step is kept
    db.connect().execute("UPDATE clips SET status = 'failed' WHERE id = ?", (run_id,))
    other = start(env.staff("dan"), {"from_s": 14.0, "to_s": 18.0}).json()["id"]
    r = mara.post(f"/api/runs/{run_id}/retry")
    assert code(r) == (409, IN_PROGRESS) and r.json()["id"] == other


def test_a_restart_queues_a_choir_run_again_and_it_still_runs_choir(env, monkeypatch):
    run_id = started(env)
    db.connect().execute("UPDATE clips SET status = 'processing' WHERE id = ?", (run_id,))
    staging = api.RUNS_DIR / f".choir_{EVENT_ID}_20260710-004100_abcdef.staging"
    (staging / "upload").mkdir(parents=True)
    env.queued.clear()
    with TestClient(api.app):                    # the server starts again
        pass
    assert env.queued == [run_id] and clips.get(run_id)["status"] == "queued" and not staging.exists()
    calls = []
    monkeypatch.setattr(orchestrator, "run_choir", fake_run_choir(calls))
    monkeypatch.setattr(orchestrator, "run", lambda *a, **k: pytest.fail("the solo chain ran a CHOIR run"))
    api.process(run_id)
    assert len(calls) == 1 and clips.get(run_id)["status"] == "finished"


# --- a CHOIR run is never a fan's clip ------------------------------------------------------------------------------

def finished_run(env, monkeypatch, browser: TestClient) -> str:
    six_phones(env)
    run_id = start(browser).json()["id"]
    monkeypatch.setattr(orchestrator, "run_choir", fake_run_choir())
    api.process(run_id)
    assert clips.get(run_id)["ok"] is True
    return run_id


def test_not_in_my_clips_nor_the_solo_limit(env, monkeypatch):
    ioana = env.staff("ioana")
    run_id = finished_run(env, monkeypatch, ioana)
    assert ioana.get("/api/clips").json()["clips"] == []
    for _ in range(3):
        db.connect().execute("INSERT INTO clips (id, user_id, kind, original_name, run_dir, festival, event_id,"
                             " context, created_at) VALUES (?, ?, 'choir', 'x.mp4', '/x', 'beachplease', 'ev_x', '{}',"
                             " 'now')", (uuid4().hex, ioana.user["id"]))
    clips.check_room(ioana.user["id"])           # 4 CHOIR runs in progress or done: no 429
    assert all(run_id not in [c["id"] for c in signed_in(f).get("/api/clips").json()["clips"]]
               for f in [users.find_user(f"fan{i}@example.com") for i in range(6)])


def test_never_shared_out_for_review(env, monkeypatch):
    ioana = env.staff("ioana")
    terms.accept(ioana.user["id"], terms.current().version)        # even if its starter "consents"
    mara = env.staff("mara")
    run_id = finished_run(env, monkeypatch, ioana)
    made, waiting = assign.assign_waiting()                       # the fans' finished clips go out, not the run
    assert len(made) == 5 and run_id not in dict(made) and waiting == 0
    assert assign.assign_finished(run_id) is None and clips.get(run_id)["assigned_to"] is None
    queues = [b.get("/api/staff/clips").json()["clips"] for b in (ioana, mara)]
    assert run_id not in [c["id"] for q in queues for c in q] and sum(map(len, queues)) == 5
    assert code(mara.patch(f"/api/staff/clips/{run_id}", json={"review_status": "approved"})) == (404, "not_found")


def test_no_perks_no_priority_lane_no_echo_features_no_post(env, monkeypatch):
    ioana = env.staff("ioana")
    run_id = finished_run(env, monkeypatch, ioana)
    evaluated = []
    monkeypatch.setattr(perks, "evaluate", lambda *a, **k: evaluated.append(a) or [])
    perks.after_run(run_id)
    assert evaluated == []
    db.connect().execute("UPDATE users SET priority_until = '2099-01-01T00:00:00Z' WHERE id = ?", (ioana.user["id"],))
    assert perks.with_priority([run_id]) == set()
    monkeypatch.setattr(echo, "features_from_run", lambda run_dir: {"cuts": 3})
    assert echo.backfill() == {"filled": 6, "skipped": 0, "unreadable": 0}      # the 6 fans' clips, not the run
    assert clips.get(run_id)["edit_features"] is None
    r = ioana.post(f"/api/clips/{run_id}/posts", json={"url": "https://www.tiktok.com/@beachplease/video/7311"})
    assert code(r) == (404, "not_found")
    assert db.connect().execute("SELECT count(*) AS n FROM clip_posts").fetchone()["n"] == 0


# --- the real chain -------------------------------------------------------------------------------------------------

@needs_footage
@pytest.mark.slow
def test_the_real_choir_of_the_synthetic_chorus(env, monkeypatch):
    """The 6 synthetic phones, each a finished clip of its own fan (their SYNC and LOOK for real), on the test event
    whose reference is the stage camera; the 6th fan never accepted the usage clause. A staff member starts the CHOIR
    run of the chorus; the job runs SYNC, SENT, CHOIR, HOOK, render and checks for real."""
    from glow.agents import sync as SYNC
    from glow.look import look

    db.connect().execute("UPDATE event_references SET path = 'footage/official/stage_cam.mp4', kind = 'video'"
                         " WHERE event_id = ?", (EVENT_ID,))
    env.reference = "footage/official/stage_cam.mp4"
    fans = [env.fan(f"fan{i}", consents=i < 5) for i in range(6)]
    for i, user in enumerate(fans):
        clip = ROOT / "footage" / "fans" / f"fan_0{i + 1}.mp4"
        sync = SYNC.run(clip, metadata_path=ROOT / "footage" / "metadata.json", run_dir=env.tmp / f"s{i}", plot=False)
        clip_id = env.solo(user, sync["master_offset_s"], PHONES[i][1], sync=sync["status"])
        shutil.copyfile(clip, api.RUNS_DIR / clip_id / "upload" / "IMG_0001.mp4")
        (api.RUNS_DIR / clip_id / "pow.json").write_text(json.dumps({"look": {"unusable": look(clip)["unusable"]}}))
    browser = env.staff("ioana")
    assert coverage(browser).json() == {"part": CHORUS, "phones": 6, "usable": 5, "why_not": None, "why_not_code": None}
    run_id = start(browser).json()["id"]
    api.process(run_id)
    clip = clips.get(run_id)
    assert (clip["status"], clip["ok"], clip["failed_checks"]) == ("finished", True, []), clip["error"]
    credits = browser.get(f"/api/staff/events/{EVENT_ID}/choir").json()["runs"][0]["credits"]
    assert {user for user, _ in choir_runs.credited(clips.get(run_id))} <= {f["id"] for f in fans[:5]}
    assert len(credits) >= 2 and sum(c["seconds_on_screen"] for c in credits) > 5
