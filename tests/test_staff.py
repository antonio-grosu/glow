"""BE-15: GLOW clips assigned evenly to staff (glow/assign.py), the staff review queue (glow/staff_api.py), staff access
to the clips assigned to them, the activate/deactivate command and migration 010."""
import hashlib
import json
import re
import shutil
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from glow import api, assign, auth, clips, db, orchestrator, perks, terms, users
from glow.api import app
from tests.test_api import fake_orchestrator

PASSWORD = "scena mare 2026!"
CONTEXT = {"festival": "beachplease", "recorded_at": None, "recorded_at_source": None, "candidates": 1,
           "event": {"id": "beachplease-2026-n4-main", "name": "Beach, Please! 2026 (test mini-event)",
                     "stage": "Main Stage", "night": "Noaptea 4"}}
FAN_EMAIL, FAN_NAME = "ana.popescu@gmail.com", "Ana Popescu"


@pytest.fixture
def setup(db, tmp_path):
    """A migrated database and a fan who accepted the current terms (which have the usage clause)."""
    fan = users.create_user(FAN_EMAIL, PASSWORD, display_name=FAN_NAME, terms_version=terms.current().version)
    return {"fan": fan, "runs": tmp_path / "runs"}


def make_staff(n: int, names=("Ioana", "Mihai", "Radu", "Elena")) -> list[dict]:
    """n staff accounts made one second apart (the rule's last tie-break is the oldest account)."""
    made = []
    for i in range(n):
        member = users.create_user(f"staff{i}@beachplease.ro", PASSWORD, role="staff", display_name=names[i])
        db.connect().execute("UPDATE users SET created_at = ? WHERE id = ?", (f"2026-01-01T00:00:0{i}Z", member["id"]))
        made.append(member)
    return made


_count = 0
START = datetime(2026, 7, 10, tzinfo=timezone.utc)


def add_clip(owner: dict, runs: Path, *, status="finished", ok=True, kind="solo", festival="beachplease",
             files: dict | None = None) -> str:
    """A clip row as a finished run leaves it (no agents), with its run folder and upload; returns its id."""
    global _count
    _count += 1
    clip_id = f"clip_{_count:04d}"
    run_dir = runs / clip_id
    (run_dir / "upload").mkdir(parents=True)
    (run_dir / "upload" / "clip.mp4").write_bytes(b"the original")
    for name, content in (files or {}).items():
        (run_dir / name).write_bytes(content)
    created = START + timedelta(seconds=_count)        # uploaded in this order, each edit finished 1 minute later
    db.connect().execute(
        "INSERT INTO clips (id, user_id, kind, original_name, run_dir, festival, event_id, context, status, ok, events,"
        " created_at, finished_at) VALUES (?, ?, ?, 'clip.mp4', ?, ?, 'beachplease-2026-n4-main', ?, ?, ?, ?, ?, ?)",
        (clip_id, owner["id"], kind, str(run_dir), festival, json.dumps({**CONTEXT, "festival": festival}), status,
         int(ok) if status == "finished" else None,
         json.dumps([{"state": "finished", "ok": ok}] if status == "finished" else []), auth.iso(created),
         auth.iso(created + timedelta(minutes=1)) if status == "finished" else None))
    return clip_id


def shares() -> dict:
    """{staff id: open (new) clips} from the database."""
    return {row["assigned_to"]: row["n"] for row in db.connect().execute(
        "SELECT assigned_to, count(*) AS n FROM clips WHERE review_status = 'new' AND assigned_to IS NOT NULL"
        " GROUP BY assigned_to")}


def assigned_to(clip_id: str) -> str | None:
    return db.connect().execute("SELECT assigned_to FROM clips WHERE id = ?", (clip_id,)).fetchone()["assigned_to"]


FILES = {"final.mp4": b"the edit", "poster.jpg": b"\xff\xd8\xff",
         "glow.json": b'{"lines": ["SYNC: ok"], "seconds": {}}',
         "sync.json": b'{"status": "ok"}', "sent.json": b'{"peaks": []}', "hook.json": b'{"caption": {"text": "POV"}}',
         "edit.edl.json": b'{"metrics": {"duration_s": 1.0}}'}
HANDLE, TIKTOK_NAME, TITLE = "ana.popescu07", "Ana P Official", "drop-ul la Yeat cu gasca mea"


def six_urls(clip_id: str) -> list[str]:
    """Every file, detail and events URL of a clip."""
    return [f"/api/clips/{clip_id}", f"/api/clips/{clip_id}/download", f"/api/clips/{clip_id}/original",
            f"/api/clips/{clip_id}/poster.jpg", f"/api/runs/{clip_id}/files/final.mp4", f"/api/runs/{clip_id}/events"]


def link_post(clip_id: str, owner: dict, video_id: str, snapshots=()) -> str:
    """A TikTok post linked to the clip as BE-06 stores it (TikTok's author name, title and @handle included), with
    these (fetched_at, views, shares, source) stats snapshots."""
    post_id = f"p_{video_id[-6:]}"
    db.connect().execute(
        "INSERT INTO clip_posts (id, clip_id, user_id, festival, platform, url, video_id, author_name, author_url,"
        " title, checked, linked_at) VALUES (?, ?, ?, (SELECT festival FROM clips WHERE id = ?), 'tiktok', ?, ?, ?, ?,"
        " ?, 1, '2026-07-10T02:00:00Z')",
        (post_id, clip_id, owner["id"], clip_id, f"https://www.tiktok.com/@{HANDLE}/video/{video_id}", video_id,
         TIKTOK_NAME, f"https://www.tiktok.com/@{HANDLE}", TITLE))
    for fetched_at, views, shares, source in snapshots:
        db.connect().execute("INSERT INTO post_stats (post_id, fetched_at, views, likes, comments, shares, source)"
                             " VALUES (?, ?, ?, 0, 0, ?, ?)", (post_id, fetched_at, views, shares, source))
    return post_id


# --- the assignment rule -------------------------------------------------------------------------------------------

def test_30_finished_clips_and_3_staff_give_10_each(setup):
    staff = make_staff(3)
    for _ in range(30):
        assign.assign_finished(add_clip(setup["fan"], setup["runs"]))
    assert shares() == {member["id"]: 10 for member in staff}
    rows = db.connect().execute("SELECT assigned_at, review_status FROM clips").fetchall()
    assert all(row["assigned_at"] and row["review_status"] == "new" for row in rows)


def test_a_tie_goes_to_whoever_got_a_clip_longest_ago_never_first(setup):
    a, b, c = make_staff(3)
    conn = db.connect()
    conn.execute("UPDATE users SET last_assigned_seq = 2 WHERE id = ?", (a["id"],))
    conn.execute("UPDATE users SET last_assigned_seq = 1 WHERE id = ?", (b["id"],))
    assert assign.assign_finished(add_clip(setup["fan"], setup["runs"])) == c["id"]     # never assigned: first
    conn.execute("UPDATE clips SET review_status = 'approved', reviewed_by = assigned_to")  # all at 0 open again
    assert assign.assign_finished(add_clip(setup["fan"], setup["runs"])) == b["id"]     # then the longest ago
    assert assign.assign_finished(add_clip(setup["fan"], setup["runs"])) == a["id"]     # (b and c have 1 open now)


def test_the_fewest_open_clips_wins_over_the_tie_rule(setup):
    a, b = make_staff(2)
    first = [add_clip(setup["fan"], setup["runs"]) for _ in range(4)]
    for clip_id in first:
        assign.assign_finished(clip_id)
    db.connect().execute("UPDATE clips SET review_status = 'rejected', reviewed_by = assigned_to WHERE assigned_to = ?",
                         (a["id"],))                                     # a reviewed both of theirs: 0 open, b 2
    got = [assign.assign_finished(add_clip(setup["fan"], setup["runs"])) for _ in range(3)]
    assert got == [a["id"], a["id"], b["id"]]                           # 0 < 2, 1 < 2, then the tie: b waited longer
    assert shares() == {a["id"]: 2, b["id"]: 3}


def test_a_new_staff_member_gets_new_clips_until_they_catch_up(setup):
    a, b = make_staff(2)
    for _ in range(6):
        assign.assign_finished(add_clip(setup["fan"], setup["runs"]))
    c = users.create_user("nou@beachplease.ro", PASSWORD, role="staff")
    got = [assign.assign_finished(add_clip(setup["fan"], setup["runs"])) for _ in range(3)]
    assert got == [c["id"]] * 3
    assert shares() == {a["id"]: 3, b["id"]: 3, c["id"]: 3}


def test_failed_and_not_ok_clips_are_never_assigned(setup):
    make_staff(2)
    not_ok = add_clip(setup["fan"], setup["runs"], ok=False)
    failed = add_clip(setup["fan"], setup["runs"], status="failed")
    queued = add_clip(setup["fan"], setup["runs"], status="queued")
    for clip_id in (not_ok, failed, queued):
        assert assign.assign_finished(clip_id) is None
    assign.activate(users.create_user("nou@beachplease.ro", PASSWORD, role="staff")["id"])   # nor does a share-out
    assert [assigned_to(clip_id) for clip_id in (not_ok, failed, queued)] == [None, None, None]


def test_without_the_usage_clause_a_clip_is_not_assigned_until_it_is_accepted(setup):
    [member] = make_staff(1)
    fan = users.create_user("bogdan@yahoo.com", PASSWORD)               # accepted no terms
    clip_id = add_clip(fan, setup["runs"])
    assert assign.assign_finished(clip_id) is None and assigned_to(clip_id) is None
    terms.accept(fan["id"], terms.current().version)
    other = add_clip(setup["fan"], setup["runs"])
    assign.assign_finished(other)                                       # the next share-out takes it too
    assert assigned_to(clip_id) == assigned_to(other) == member["id"]


def test_a_newer_version_without_the_usage_clause_takes_consent_back(setup, tmp_path, monkeypatch):
    folder = tmp_path / "terms"
    folder.mkdir()
    shutil.copy(terms.TERMS_DIR / "2026-12-12.md", folder)
    text = (folder / "2026-12-12.md").read_text().replace("usage_clause: true", "usage_clause: false")
    (folder / "2027-01-01.md").write_text(text)
    monkeypatch.setattr(terms, "TERMS_DIR", folder)
    terms.clear_cache()
    try:
        make_staff(1)
        terms.accept(setup["fan"]["id"], "2027-01-01")
        assert assign.assign_finished(add_clip(setup["fan"], setup["runs"])) is None
    finally:
        terms.clear_cache()


def test_a_crew_edit_is_one_row_assigned_like_any_clip_and_counts_once(setup):
    """A crew edit (kind 'crew', BE-13) is one clips row whatever the crew's size: it weighs one open clip. If it ever
    counted more, b would not get two clips in a row below."""
    a, b = make_staff(2)
    crew = add_clip(setup["fan"], setup["runs"], kind="crew")
    db.connect().execute("INSERT INTO groups VALUES ('g_1', 'Gașca', 'beachplease', ?, 'K7Q29MZD', 't')",
                         (setup["fan"]["id"],))      # BE-13: a crew edit has its crew (none: the crew was deleted)
    db.connect().execute("UPDATE clips SET group_id = 'g_1' WHERE id = ?", (crew,))
    assert assign.assign_finished(crew) == a["id"]
    got = [assign.assign_finished(add_clip(setup["fan"], setup["runs"])) for _ in range(3)]
    assert got == [b["id"], a["id"], b["id"]]                           # 1-0, then 1-1 (a served longer ago), 2-1
    assert shares() == {a["id"]: 2, b["id"]: 2}
    assert [row["open"] for row in assign.workload()] == [2, 2]


def test_assigning_again_changes_nothing(setup):
    make_staff(2)
    clip_id = add_clip(setup["fan"], setup["runs"])
    first = assign.assign_finished(clip_id)
    assert assign.assign_finished(clip_id) is None and assigned_to(clip_id) == first


def test_concurrent_finishes_stay_even(setup, monkeypatch):
    """30 runs finish at once, each in its own thread and connection; picking is slowed down so that, without the
    write lock, several would pick the same person."""
    staff = make_staff(3)
    ids = [add_clip(setup["fan"], setup["runs"], status="processing") for _ in range(30)]
    next_staff = assign._next_staff

    def slow_next_staff(conn, owner_id):
        found = next_staff(conn, owner_id)
        locked.append(holds_write_lock(conn))
        time.sleep(0.005)
        return found

    monkeypatch.setattr(assign, "_next_staff", slow_next_staff)
    start = threading.Barrier(len(ids))
    errors, locked = [], []

    def finish(clip_id):
        try:
            start.wait()
            db.connect().execute("UPDATE clips SET status = 'finished', ok = 1 WHERE id = ?", (clip_id,))
            assign.assign_finished(clip_id)
        except Exception as error:   # noqa: BLE001 (reported by the test)
            errors.append(error)
        finally:
            db.close()

    threads = [threading.Thread(target=finish, args=(clip_id,)) for clip_id in ids]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert len(locked) == 30 and all(locked)                 # every pick was made holding the write lock
    assert shares() == {member["id"]: 10 for member in staff}
    assert db.connect().execute("SELECT count(*) AS n FROM clips WHERE assigned_to IS NULL").fetchone()["n"] == 0


def holds_write_lock(conn) -> bool:
    """True if `conn` is in a transaction and no other connection can start writing now."""
    other = sqlite3.connect(db.path(), timeout=0)
    try:
        other.execute("BEGIN IMMEDIATE")
        other.execute("ROLLBACK")
        return False
    except sqlite3.OperationalError:            # database is locked
        return conn.in_transaction
    finally:
        other.close()


# --- activation and deactivation -----------------------------------------------------------------------------------

def test_deactivation_shares_open_clips_between_the_others_reviewed_ones_stay(setup):
    a, b, c = make_staff(3)
    for _ in range(30):
        assign.assign_finished(add_clip(setup["fan"], setup["runs"]))
    reviewed = [row["id"] for row in db.connect().execute(
        "SELECT id FROM clips WHERE assigned_to = ? ORDER BY id LIMIT 4", (a["id"],))]
    for clip_id in reviewed:
        assert assign.review(clip_id, a["id"], "approved", None)
    result = assign.deactivate(a["id"])
    assert result == {"released": 6, "assigned": {b["id"]: 3, c["id"]: 3}, "waiting": 0}
    assert shares() == {b["id"]: 13, c["id"]: 13}
    assert [assigned_to(clip_id) for clip_id in reviewed] == [a["id"]] * 4
    assert assign.assign_finished(add_clip(setup["fan"], setup["runs"])) in (b["id"], c["id"])
    assert [row["active"] for row in assign.workload()] == [False, True, True]


def test_nobody_active_clips_wait_and_activation_assigns_them(setup):
    a, b = make_staff(2)
    assign.deactivate(a["id"])
    assign.deactivate(b["id"])
    waiting = [add_clip(setup["fan"], setup["runs"]) for _ in range(4)]
    for clip_id in waiting:
        assert assign.assign_finished(clip_id) is None
    assert shares() == {}
    assert assign.activate(b["id"]) == {"released": 0, "assigned": {b["id"]: 4}, "waiting": 0}
    assert shares() == {b["id"]: 4}
    assign.activate(a["id"])
    assert [assign.assign_finished(add_clip(setup["fan"], setup["runs"])) for _ in range(4)] == [a["id"]] * 4


def test_deactivating_the_last_active_member_leaves_their_clips_waiting(setup):
    [a] = make_staff(1)
    for _ in range(3):
        assign.assign_finished(add_clip(setup["fan"], setup["runs"]))
    assert assign.deactivate(a["id"]) == {"released": 3, "assigned": {}, "waiting": 3}
    assert shares() == {}


def test_only_staff_can_be_activated(setup):
    with pytest.raises(LookupError):
        assign.deactivate(setup["fan"]["id"])


def test_the_command_deactivates_and_activates_with_masked_emails(setup, capsys):
    a, b = make_staff(2)
    for _ in range(4):
        assign.assign_finished(add_clip(setup["fan"], setup["runs"]))
    users.main(["deactivate", "--email", "Staff0@BeachPlease.ro"])
    out = capsys.readouterr().out
    assert f"staff account {a['id']} (s•••@beachplease.ro) deactivated" in out
    assert "2 open clip(s) released" in out and f"clips assigned: {b['id']} +2; 0 waiting" in out
    assert "staff0@" not in out.lower()
    users.main(["activate", "--email", "staff0@beachplease.ro"])
    assert "activated" in capsys.readouterr().out
    assert db.connect().execute("SELECT active FROM users WHERE id = ?", (a["id"],)).fetchone()["active"] == 1
    for email, message in (("nobody@x.ro", "there is no account with n•••@x.ro"),
                           (FAN_EMAIL, "a•••@gmail.com is not a staff account"),
                           ("not an email", "this is not an email address")):
        with pytest.raises(SystemExit, match=message):
            users.main(["deactivate", "--email", email])


# --- the API -------------------------------------------------------------------------------------------------------

@pytest.fixture
def client(setup):
    with TestClient(app) as browser:
        yield browser


def sign_in(client, email: str) -> None:
    r = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text


def test_staff_endpoints_need_a_staff_session(client, setup):
    calls = [("GET", "/api/staff/clips", None), ("GET", "/api/staff/workload", None),
             ("PATCH", "/api/staff/clips/x", {"review_status": "approved"})]
    for method, url, body in calls:
        r = client.request(method, url, json=body)
        assert (r.status_code, r.json()["code"]) == (401, "not_signed_in")
    sign_in(client, FAN_EMAIL)
    for method, url, body in calls:
        r = client.request(method, url, json=body)
        assert (r.status_code, r.json()["code"]) == (403, "forbidden")


def test_my_queue_is_mine_newest_first_paged_filtered_with_the_open_count(client, setup):
    a, b = make_staff(2)
    for i in range(8):
        assign.assign_finished(add_clip(setup["fan"], setup["runs"], festival="galaxia" if i in (2, 3) else
                                        "beachplease"))                 # a and b get one galaxia clip each
    mine = [row["id"] for row in db.connect().execute(
        "SELECT id FROM clips WHERE assigned_to = ? ORDER BY created_at DESC, id DESC", (a["id"],))]
    assert len(mine) == 4
    sign_in(client, "staff0@beachplease.ro")
    body = client.get("/api/staff/clips").json()
    assert [c["id"] for c in body["clips"]] == mine and body["next"] is None and body["open_count"] == 4

    seen, cursor = [], None
    while True:
        body = client.get("/api/staff/clips", params={"limit": 3, **({"before": cursor} if cursor else {})}).json()
        seen += [c["id"] for c in body["clips"]]
        cursor = body["next"]
        if cursor is None:
            break
    assert seen == mine

    client.patch(f"/api/staff/clips/{mine[0]}", json={"review_status": "rejected"})
    new = client.get("/api/staff/clips", params={"status": "new"}).json()
    assert [c["id"] for c in new["clips"]] == mine[1:] and new["open_count"] == 3
    assert [c["id"] for c in client.get("/api/staff/clips", params={"status": "rejected"}).json()["clips"]] == mine[:1]
    page = client.get("/api/staff/clips", params={"status": "new", "limit": 1, "before": mine[0]}).json()
    assert [c["id"] for c in page["clips"]] == mine[1:2]            # a reviewed clip still works as a cursor
    galaxia = client.get("/api/staff/clips", params={"festival": "galaxia"}).json()
    assert {c["festival"] for c in galaxia["clips"]} == {"galaxia"} and galaxia["open_count"] == 3
    assert client.get("/api/staff/clips", params={"before": "clip_nope"}).json()["clips"] == []

    for params, code in (({"status": "done"}, "bad_status"), ({"festival": "untold"}, "unknown_festival"),
                         ({"limit": 0}, "invalid_request"), ({"limit": 51}, "invalid_request")):
        r = client.get("/api/staff/clips", params=params)
        assert (r.status_code, r.json()["code"]) == (400, code)


def test_a_staff_clip_is_the_clip_summary_with_a_fan_label_and_the_review(client, setup):
    [a] = make_staff(1)
    clip_id = add_clip(setup["fan"], setup["runs"], files={"final.mp4": b"the edit", "poster.jpg": b"\xff\xd8\xff"})
    assign.assign_finished(clip_id)
    sign_in(client, "staff0@beachplease.ro")
    [listed] = client.get("/api/staff/clips").json()["clips"]
    clip = clips.get(clip_id)
    label = "Fan #" + hashlib.sha256(setup["fan"]["id"].encode()).hexdigest()[:8]    # computed here, independently
    assert listed == {
        "id": clip_id, "kind": "solo", "festival": "beachplease",             # no original_name: it can name the fan
        "event": CONTEXT["event"], "recorded_at": None, "status": "finished", "ok": True, "error": None,
        "created_at": clip["created_at"], "finished_at": clip["finished_at"], "duration_s": None, "sync": None,
        "caption": None, "poster_url": f"/api/clips/{clip_id}/poster.jpg",
        "before_url": f"/api/clips/{clip_id}/original", "after_url": f"/api/runs/{clip_id}/files/final.mp4",
        "download_url": f"/api/clips/{clip_id}/download",
        "fan_label": label, "fan_tiktok": None, "review": None, "posts": []}
    assert setup["fan"]["id"] not in label and setup["fan"]["id"][2:] not in label
    other_fan = users.create_user("bogdan@yahoo.com", PASSWORD, terms_version=terms.current().version)
    for owner in (setup["fan"], other_fan):
        assign.assign_finished(add_clip(owner, setup["runs"]))
    labels = [c["fan_label"] for c in client.get("/api/staff/clips").json()["clips"]]
    assert labels[1:] == [label, label] and labels[0] not in (label,)   # same fan, same label; another fan, another

    r = client.patch(f"/api/staff/clips/{clip_id}", json={"review_status": "approved", "note": "  repost la 21:00 "})
    assert r.status_code == 200
    body = r.json()
    row = db.connect().execute("SELECT review_status, review_note, reviewed_by, reviewed_at FROM clips WHERE id = ?",
                               (clip_id,)).fetchone()
    assert row["review_status"] == "approved" and row["review_note"] == "repost la 21:00"
    assert row["reviewed_by"] == a["id"] and row["reviewed_at"].endswith("Z")
    assert body == {**listed, "review": {"status": "approved", "note": "repost la 21:00",
                                         "by": {"display_name": "Ioana"}, "at": row["reviewed_at"]}}
    r = client.patch(f"/api/staff/clips/{clip_id}", json={"review_status": "rejected"})   # a decision can change
    assert r.json()["review"]["status"] == "rejected" and r.json()["review"]["note"] is None


def test_a_review_needs_a_decision_and_a_note_of_at_most_500_characters(client, setup):
    make_staff(1)
    clip_id = add_clip(setup["fan"], setup["runs"])
    assign.assign_finished(clip_id)
    sign_in(client, "staff0@beachplease.ro")
    for body, code in (({}, "bad_review_status"), ({"review_status": "new"}, "bad_review_status"),
                       ({"review_status": "approved", "note": 5}, "bad_note"),
                       ({"review_status": "approved", "note": "ă" * 501}, "note_too_long")):
        r = client.patch(f"/api/staff/clips/{clip_id}", json=body)
        assert (r.status_code, r.json()["code"]) == (400, code)
    r = client.patch(f"/api/staff/clips/{clip_id}", content="approved")
    assert (r.status_code, r.json()["code"]) == (400, "invalid_request")
    assert clips.get(clip_id)["review_status"] == "new"
    r = client.patch(f"/api/staff/clips/{clip_id}", json={"review_status": "approved", "note": "ă" * 500})
    assert r.status_code == 200 and len(r.json()["review"]["note"]) == 500


def test_an_approval_unlocks_the_festivals_staff_pick_perks_a_rejection_does_not(client, setup):
    """BE-09's staff_pick rule reads the approved clips (perks.read_facts) and runs after an approval."""
    make_staff(1)
    rejected, approved, other = (add_clip(setup["fan"], setup["runs"]) for _ in range(3))
    assign.assign_waiting()
    sign_in(client, "staff0@beachplease.ro")

    def unlocked() -> dict:
        return {row["perk_id"]: row["source_clip_id"] for row in db.connect().execute(
            "SELECT perk_id, source_clip_id FROM user_perks WHERE user_id = ?", (setup["fan"]["id"],))}

    picks = {p.id for p in perks.catalogue() if p.festival == "beachplease" and p.rule.type == "staff_pick"}
    assert picks == {"bp-picked", "bp-fastlane"}
    assert client.patch(f"/api/staff/clips/{rejected}", json={"review_status": "rejected"}).status_code == 200
    assert unlocked() == {}
    assert client.patch(f"/api/staff/clips/{approved}", json={"review_status": "approved"}).status_code == 200
    assert unlocked() == {perk: approved for perk in picks}
    assert client.patch(f"/api/staff/clips/{other}", json={"review_status": "approved"}).status_code == 200
    assert unlocked() == {perk: approved for perk in picks}             # once per fan: the first approval keeps it


def test_another_staff_members_clip_is_not_found(client, setup):
    a, b = make_staff(2)
    clip_id = add_clip(setup["fan"], setup["runs"], files={"final.mp4": b"the edit", "poster.jpg": b"\xff\xd8\xff"})
    assert assign.assign_finished(clip_id) == a["id"]
    sign_in(client, "staff1@beachplease.ro")
    r = client.patch(f"/api/staff/clips/{clip_id}", json={"review_status": "approved"})
    assert (r.status_code, r.json()["code"]) == (404, "not_found")
    for url in (f"/api/clips/{clip_id}", f"/api/clips/{clip_id}/download", f"/api/clips/{clip_id}/original",
                f"/api/clips/{clip_id}/poster.jpg", f"/api/runs/{clip_id}/files/final.mp4",
                f"/api/runs/{clip_id}/events"):
        r = client.get(url)
        assert (r.status_code, r.json()["code"]) == (404, "not_found"), url
    assert client.get("/api/staff/clips").json() == {"clips": [], "next": None, "open_count": 0}
    assert clips.get(clip_id)["review_status"] == "new"


def test_staff_can_read_and_download_the_clips_assigned_to_them(client, setup):
    make_staff(1)
    clip_id = add_clip(setup["fan"], setup["runs"], files={"final.mp4": b"the edit", "poster.jpg": b"\xff\xd8\xff"})
    db.connect().execute("UPDATE clips SET events = json_array(json('{\"state\": \"finished\", \"ok\": true}'))"
                         " WHERE id = ?", (clip_id,))
    unassigned = add_clip(setup["fan"], setup["runs"], files={"final.mp4": b"the edit"})
    assign.assign_finished(clip_id)
    db.connect().execute("UPDATE clips SET assigned_to = NULL WHERE id = ?", (unassigned,))
    sign_in(client, "staff0@beachplease.ro")
    r = client.get(f"/api/clips/{clip_id}/download")
    assert r.status_code == 200 and r.content == b"the edit"
    assert r.headers["content-disposition"].startswith('attachment; filename="GLOW_BeachPlease_')
    assert client.get(f"/api/clips/{clip_id}/original").content == b"the original"
    assert client.get(f"/api/clips/{clip_id}/poster.jpg").status_code == 200
    assert client.get(f"/api/runs/{clip_id}/files/final.mp4").content == b"the edit"
    assert client.get(f"/api/clips/{clip_id}").json()["id"] == clip_id
    assert '"state": "finished"' in client.get(f"/api/runs/{clip_id}/events").text
    assert client.get(f"/api/clips/{unassigned}/download").status_code == 404


def test_the_owner_still_sees_their_assigned_clip(client, setup):
    make_staff(1)
    clip_id = add_clip(setup["fan"], setup["runs"], files={"final.mp4": b"the edit"})
    assign.assign_finished(clip_id)
    sign_in(client, FAN_EMAIL)
    assert [c["id"] for c in client.get("/api/clips").json()["clips"]] == [clip_id]
    assert client.get(f"/api/clips/{clip_id}/download").content == b"the edit"
    assert client.get(f"/api/runs/{clip_id}/files/final.mp4").status_code == 200


def test_a_fan_cannot_read_another_fans_clip_even_when_assigned(client, setup):
    make_staff(1)
    clip_id = add_clip(setup["fan"], setup["runs"], files={"final.mp4": b"the edit"})
    assign.assign_finished(clip_id)
    other = users.create_user("bogdan@yahoo.com", PASSWORD, terms_version=terms.current().version)
    db.connect().execute("UPDATE clips SET assigned_to = ? WHERE id = ?", (other["id"], clip_id))  # a fan, not staff
    sign_in(client, "bogdan@yahoo.com")
    assert client.get(f"/api/clips/{clip_id}").status_code == 404


def test_the_workload_shows_everyones_share(client, setup):
    a, b, c = make_staff(3)
    for _ in range(9):
        assign.assign_finished(add_clip(setup["fan"], setup["runs"]))
    clip_id = db.connect().execute("SELECT id FROM clips WHERE assigned_to = ? LIMIT 1", (b["id"],)).fetchone()["id"]
    assign.review(clip_id, b["id"], "rejected", None)
    assign.deactivate(c["id"])
    sign_in(client, "staff0@beachplease.ro")
    assert client.get("/api/staff/workload").json() == {"staff": [
        {"user_id": a["id"], "display_name": "Ioana", "active": True, "open": 4, "reviewed": 0},
        {"user_id": b["id"], "display_name": "Mihai", "active": True, "open": 4, "reviewed": 1},
        {"user_id": c["id"], "display_name": "Radu", "active": False, "open": 0, "reviewed": 0}]}


def test_staff_see_the_linked_posts_numbers_and_not_who_posted(client, setup, monkeypatch):
    """StaffClip.posts: the link by video id, the latest snapshot's views and shares, their source. The same on the
    queue and on the staff member's GET /api/clips/{id}; the owner still gets the whole Post."""
    monkeypatch.setenv("GLOW_STATS_SIMULATED", "1")
    make_staff(1)
    clip_id, second = (add_clip(setup["fan"], setup["runs"], files=FILES) for _ in range(2))
    assign.assign_finished(clip_id)
    link_post(clip_id, setup["fan"], "7312345678901234567",
              [("2026-07-10T03:00:00Z", 100, 2, "simulated"), ("2026-07-10T04:00:00Z", 2500, 40, "simulated")])
    link_post(second, setup["fan"], "7312345678901234568")              # no snapshot yet
    sign_in(client, "staff0@beachplease.ro")
    queue = {c["id"]: c for c in client.get("/api/staff/clips").json()["clips"]}
    assert queue[clip_id]["posts"] == [{"url": "https://m.tiktok.com/v/7312345678901234567.html",
                                        "latest": {"views": 2500, "shares": 40}, "source": "simulated"}]
    assert queue[second]["posts"] == [{"url": "https://m.tiktok.com/v/7312345678901234568.html", "latest": None,
                                       "source": "simulated"}]          # the provider that will make the first one
    detail = client.get(f"/api/clips/{clip_id}").json()
    assert {k: v for k, v in detail.items() if k not in ("lines", "problems", "failed_checks", "seconds")} == \
        queue[clip_id]
    sign_in(client, FAN_EMAIL)
    [post] = client.get(f"/api/clips/{clip_id}").json()["posts"]
    assert post["author_name"] == TIKTOK_NAME and post["title"] == TITLE and HANDLE in post["url"]


def test_no_staff_answer_names_the_fan(client, setup):
    """Every answer a staff member can reach for a clip assigned to them: the queue (both filters), the review, the
    workload, the clip's detail, its events, every result file of its run, and the download's headers."""
    make_staff(1)
    clip_id = add_clip(setup["fan"], setup["runs"], files=FILES)
    assign.assign_finished(clip_id)
    link_post(clip_id, setup["fan"], "7312345678901234567", [("2026-07-10T04:00:00Z", 2500, 40, "simulated")])
    sign_in(client, "staff0@beachplease.ro")
    answers = {"queue": client.get("/api/staff/clips").text,
               "review": client.patch(f"/api/staff/clips/{clip_id}", json={"review_status": "approved"}).text,
               "queue approved": client.get("/api/staff/clips", params={"status": "approved"}).text,
               "workload": client.get("/api/staff/workload").text,
               "detail": client.get(f"/api/clips/{clip_id}").text,
               "events": client.get(f"/api/runs/{clip_id}/events").text,
               "download headers": str(dict(client.get(f"/api/clips/{clip_id}/download").headers))}
    for name in sorted(api.RESULT_FILES - {"final.mp4"}):
        r = client.get(f"/api/runs/{clip_id}/files/{name}")
        assert r.status_code == 200, name
        answers[name] = r.text
    assert '"posts":[{"url":"https://m.tiktok.com/v/7312345678901234567.html"' in answers["detail"]
    secrets = (FAN_EMAIL, "ana.popescu", FAN_NAME, setup["fan"]["id"], TIKTOK_NAME, HANDLE, TITLE)
    for where, text in answers.items():
        for secret in secrets:
            assert secret not in text, (where, secret)


# --- consent taken back (BE-20: a newer terms version without the usage clause) ------------------------------------

@pytest.fixture
def clause_versions(setup, tmp_path, monkeypatch):
    """Terms 2026-12-12 (with the usage clause, accepted by the setup's fan), 2027-01-01 (without it) and 2027-02-01
    (with it again)."""
    folder = tmp_path / "terms"
    folder.mkdir()
    shutil.copy(terms.TERMS_DIR / "2026-12-12.md", folder)
    text = (folder / "2026-12-12.md").read_text()
    (folder / "2027-01-01.md").write_text(text.replace("usage_clause: true", "usage_clause: false"))
    (folder / "2027-02-01.md").write_text(text)
    monkeypatch.setattr(terms, "TERMS_DIR", folder)
    terms.clear_cache()
    yield folder
    terms.clear_cache()


def test_a_fan_who_takes_consent_back_leaves_every_staff_answer(client, setup, clause_versions):
    a, b = make_staff(2)
    hers = [add_clip(setup["fan"], setup["runs"], files=FILES) for _ in range(4)]
    for clip_id in hers:
        assign.assign_finished(clip_id)                                 # a, b, a, b
    reviewed, new = [clip_id for clip_id in hers if assigned_to(clip_id) == a["id"]]
    assert assign.review(reviewed, a["id"], "approved", None)
    terms.accept(setup["fan"]["id"], "2027-01-01")                      # she takes the usage clause back

    sign_in(client, "staff0@beachplease.ro")
    assert client.get("/api/staff/clips").json() == {"clips": [], "next": None, "open_count": 0}
    assert client.get("/api/staff/clips", params={"status": "approved"}).json()["clips"] == []
    assert [(row["open"], row["reviewed"]) for row in client.get("/api/staff/workload").json()["staff"]] == \
        [(0, 0), (0, 0)]
    for clip_id in (reviewed, new):
        for url in six_urls(clip_id):
            assert client.get(url).status_code == 404, url
        r = client.patch(f"/api/staff/clips/{clip_id}", json={"review_status": "approved"})
        assert (r.status_code, r.json()["code"]) == (404, "not_found")
    assert clips.get(new)["review_status"] == "new"                     # never approved
    assert clips.get(reviewed)["review_status"] == "approved"           # the decision stays recorded

    his = add_clip(users.create_user("bogdan@yahoo.com", PASSWORD, terms_version="2026-12-12"), setup["runs"])
    assign.assign_finished(his)                                         # the next share-out releases her new clips
    assert [assigned_to(clip_id) for clip_id in hers] == [a["id"] if clip_id == reviewed else None for clip_id in hers]
    assert assigned_to(his) is not None
    assign.activate(a["id"])
    assert sum(assigned_to(clip_id) is not None for clip_id in hers) == 1   # nor are they shared out again

    sign_in(client, FAN_EMAIL)
    assert len(client.get("/api/clips").json()["clips"]) == 4           # she still has all of hers

    terms.accept(setup["fan"]["id"], "2027-02-01")                      # the clause again: they come back
    assign.assign_waiting()
    assert all(assigned_to(clip_id) for clip_id in hers)


def test_the_consent_check_in_sql_agrees_with_terms(setup, clause_versions):
    text = (clause_versions / "2027-01-01.md").read_text()
    (clause_versions / "2027-03-01.md").write_text(text)                # without the clause; removed below
    terms.clear_cache()
    fans = {name: users.create_user(f"{name}@x.ro", PASSWORD) for name in ("none", "yes", "withdrew", "back", "gone")}
    for name, versions in (("yes", ["2026-12-12"]), ("withdrew", ["2026-12-12", "2027-01-01"]),
                           ("back", ["2027-01-01", "2027-02-01"]), ("gone", ["2026-12-12", "2027-03-01"])):
        for version in versions:
            terms.accept(fans[name]["id"], version)
    (clause_versions / "2027-03-01.md").unlink()                        # a version taken back no longer counts
    terms.clear_cache()
    expected = {"none": False, "yes": True, "withdrew": False, "back": True, "gone": True}
    for name, fan in fans.items():
        in_sql = db.connect().execute(f"SELECT {assign.consent(':user')} AS ok",
                                      {"user": fan["id"], **assign.consent_params()}).fetchone()["ok"]
        assert (bool(in_sql), terms.has_usage_clause(fan["id"])) == (expected[name], expected[name]), name


# --- staff accounts: their own clips, retry, deactivation, `active`, the command ------------------------------------

def test_a_staff_members_own_clip_never_goes_to_them(setup):
    a, b = make_staff(2)
    terms.accept(a["id"], terms.current().version)                      # staff can accept the terms and upload
    own = add_clip(a, setup["runs"])
    assert assign.assign_finished(own) == b["id"]
    assign.deactivate(b["id"])                                          # only a is active: their own clip waits
    assert assigned_to(own) is None
    fan_clip = add_clip(setup["fan"], setup["runs"])
    assert assign.assign_finished(fan_clip) == a["id"]                  # and the share-out goes on past it
    assert assigned_to(own) is None


def test_only_the_owner_can_retry_a_run(client, setup):
    make_staff(1)
    clip_id = add_clip(setup["fan"], setup["runs"], files=FILES)
    assign.assign_finished(clip_id)
    sign_in(client, "staff0@beachplease.ro")
    assert client.get(f"/api/runs/{clip_id}/events").status_code == 200    # staff may read it
    r = client.post(f"/api/runs/{clip_id}/retry")
    assert (r.status_code, r.json()["code"]) == (404, "not_found")
    sign_in(client, FAN_EMAIL)
    assert client.post(f"/api/runs/{clip_id}/retry").json()["code"] == "not_failed"


def test_after_deactivation_the_released_clips_are_gone_and_the_reviewed_ones_stay(client, setup):
    a, b = make_staff(2)
    ids = [add_clip(setup["fan"], setup["runs"], files=FILES) for _ in range(4)]
    for clip_id in ids:
        assign.assign_finished(clip_id)
    reviewed, released = ids[0], ids[2]                                 # a's two clips
    assert assign.review(reviewed, a["id"], "approved", None)
    assign.deactivate(a["id"])
    assert (assigned_to(reviewed), assigned_to(released)) == (a["id"], b["id"])
    sign_in(client, "staff0@beachplease.ro")
    for url in six_urls(released):
        assert client.get(url).status_code == 404, url
    assert client.patch(f"/api/staff/clips/{released}", json={"review_status": "approved"}).status_code == 404
    for url in six_urls(reviewed):
        assert client.get(url).status_code == 200, url
    assert client.patch(f"/api/staff/clips/{reviewed}", json={"review_status": "rejected"}).status_code == 200
    body = client.get("/api/staff/clips").json()
    assert ([c["id"] for c in body["clips"]], body["open_count"]) == ([reviewed], 0)


def test_a_staff_user_says_whether_they_are_active_a_fan_has_no_such_field(client, setup):
    [a] = make_staff(1)
    r = client.post("/api/auth/login", json={"email": "staff0@beachplease.ro", "password": PASSWORD})
    assert r.json()["user"]["active"] is True
    assign.deactivate(a["id"])
    assert client.get("/api/me").json()["user"]["active"] is False
    sign_in(client, FAN_EMAIL)
    assert "active" not in client.get("/api/me").json()["user"]


def test_adding_a_staff_account_shares_out_the_waiting_clips_and_list_shows_active(setup, capsys):
    waiting = [add_clip(setup["fan"], setup["runs"]) for _ in range(2)]
    for clip_id in waiting:
        assert assign.assign_finished(clip_id) is None                  # nobody to give them to
    users.main(["add-staff", "--email", "nou@beachplease.ro", "--name", "Nou", "--random-password"])
    member = users.find_user("nou@beachplease.ro")
    assert f"clips assigned: {member['id']} +2; 0 waiting" in capsys.readouterr().out
    assert [assigned_to(clip_id) for clip_id in waiting] == [member["id"]] * 2
    users.main(["deactivate", "--email", "nou@beachplease.ro"])
    capsys.readouterr()
    users.main(["list"])
    out = capsys.readouterr().out
    assert re.search(rf"{member['id']}\s+staff\s+no\s", out) and re.search(rf"{setup['fan']['id']}\s+fan\s+-\s", out)


def test_an_error_in_the_share_out_leaves_the_run_finished_and_names_the_clip(setup, monkeypatch, caplog):
    [a] = make_staff(1)
    clip_id = add_clip(setup["fan"], setup["runs"], status="queued")
    monkeypatch.setattr(orchestrator, "run", fake_orchestrator())
    monkeypatch.setattr(api, "write_poster", lambda run_dir, upload: None)
    next_staff = assign._next_staff

    def locked(conn, owner_id):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(assign, "_next_staff", locked)
    api.process(clip_id)                                                # does not raise
    assert (clips.get(clip_id)["status"], assigned_to(clip_id)) == ("finished", None)
    assert f"clip {clip_id} finished but is not assigned yet" in caplog.text and "database is locked" in caplog.text
    assert not db.connect().in_transaction
    monkeypatch.setattr(assign, "_next_staff", next_staff)
    assert assign.assign_waiting() == ([(clip_id, a["id"])], 0)          # the next share-out takes it


def test_an_error_in_the_startup_share_out_does_not_stop_glow(setup, monkeypatch, caplog):
    def locked():
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(assign, "assign_waiting", locked)
    with TestClient(app) as browser:
        assert browser.get("/api/festivals").status_code == 200
    assert "startup: the waiting clips are not assigned yet" in caplog.text


def test_ties_inside_one_share_out_follow_who_was_served_longest_ago(setup):
    """6 clips shared out at once (same millisecond): a was served last, b before, c never. The sequence keeps the
    rule's order, C B A C B A, where times alone would give C B A A B C."""
    a, b, c = make_staff(3)
    db.connect().execute("UPDATE users SET last_assigned_seq = 2 WHERE id = ?", (a["id"],))
    db.connect().execute("UPDATE users SET last_assigned_seq = 1 WHERE id = ?", (b["id"],))
    for _ in range(6):
        add_clip(setup["fan"], setup["runs"])
    made, waiting = assign.assign_waiting()
    names = {a["id"]: "A", b["id"]: "B", c["id"]: "C"}
    assert "".join(names[to] for _, to in made) == "CBACBA" and waiting == 0


# --- the end of a run, startup, and the migration ------------------------------------------------------------------

def test_a_finished_run_is_assigned_at_the_end_of_process(setup, monkeypatch):
    [a] = make_staff(1)
    clip_id = add_clip(setup["fan"], setup["runs"], status="queued")
    monkeypatch.setattr(orchestrator, "run", fake_orchestrator())
    monkeypatch.setattr(api, "write_poster", lambda run_dir, upload: None)
    api.process(clip_id)
    assert (clips.get(clip_id)["status"], assigned_to(clip_id)) == ("finished", a["id"])

    failing = add_clip(setup["fan"], setup["runs"], status="queued")
    monkeypatch.setattr(orchestrator, "run", fake_orchestrator(error=RuntimeError("no sound")))
    api.process(failing)
    assert (clips.get(failing)["status"], assigned_to(failing)) == ("failed", None)


def test_startup_assigns_the_clips_missed_by_a_crash(setup):
    [a] = make_staff(1)
    clip_id = add_clip(setup["fan"], setup["runs"])           # finished, then the server died before assigning it
    with TestClient(app):
        pass
    assert assigned_to(clip_id) == a["id"]


def test_the_migration_applies_on_an_empty_database(db):
    columns = {table: {row["name"]: row for row in db.execute(f"SELECT * FROM pragma_table_info('{table}')")}
               for table in ("users", "clips")}
    assert {"active", "last_assigned_at", "last_assigned_seq"} <= columns["users"].keys()
    assert {"assigned_to", "assigned_at", "review_status", "review_note", "reviewed_by", "reviewed_at"} <= \
        columns["clips"].keys()
    assert columns["clips"]["review_status"]["dflt_value"] == "'new'"
    with pytest.raises(Exception, match="CHECK"):
        db.execute("INSERT INTO clips (id, user_id, original_name, run_dir, festival, context, created_at,"
                   " review_status) VALUES ('x', 'u', 'a.mp4', '/r', 'beachplease', '{}', 'now', 'maybe')")


def test_the_migration_applies_on_top_of_the_current_ones_and_startup_assigns_old_clips(tmp_path):
    """A database that has today's migrations (without 010) and a finished clip: 010 then applies, the existing staff
    are active, the clip is `new`, and the API's startup assigns it."""
    before = tmp_path / "before"
    before.mkdir()
    for number, file in db.migration_files():
        if number != 10 and number <= 15:      # 016 (BE-24) rebuilds clips with 010's columns: it runs after 010
            shutil.copy(file, before)
    db.migrate(before)
    assert db.connect().execute("SELECT 1 FROM pragma_table_info('users') WHERE name = 'active'").fetchone() is None
    member = users.create_user("staff@beachplease.ro", PASSWORD, role="staff")
    fan = users.create_user(FAN_EMAIL, PASSWORD, terms_version=terms.current().version)
    clip_id = add_clip(fan, tmp_path / "runs")

    with TestClient(app):          # startup: migrations, then the share-out of waiting clips
        pass
    assert db.pending() == []
    assert "010_staff.sql" in {row["name"] for row in db.connect().execute("SELECT name FROM schema_migrations")}
    assert db.connect().execute("SELECT active FROM users WHERE id = ?", (member["id"],)).fetchone()["active"] == 1
    clip = db.connect().execute("SELECT review_status, assigned_to FROM clips WHERE id = ?", (clip_id,)).fetchone()
    assert clip == {"review_status": "new", "assigned_to": member["id"]}
