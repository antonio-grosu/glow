"""BE-31: the smoke test's accounts (smoke+<time>@smoke.glow.test, and smoke+<time>@example.com from before) are test
accounts. Their clips never go to staff, never unlock perks, never become ECHO data and never count in the staff
comparison; a real fan's clips next to them still do."""
import pytest

from glow import assign, clips, db, origin_insights_api, perks, terms, users
from glow.agents import echo
from tests.test_echo import finished_clip, finished_run, stored_features, with_metrics
from tests.test_staff import PASSWORD, add_clip, link_post, make_staff

SMOKE = "smoke+20261213031500123@smoke.glow.test"
LEGACY_SMOKE = "smoke+2026121222000045@example.com"


@pytest.fixture
def people(db, tmp_path):
    """A real fan, a smoke test account (as the smoke test signs up: current terms, with the usage clause), an old
    smoke account, and one active staff member."""
    version = terms.current().version
    return {"fan": users.create_user("ana.popescu@gmail.com", PASSWORD, terms_version=version),
            "smoke": users.create_user(SMOKE, PASSWORD, terms_version=version),
            "legacy": users.create_user(LEGACY_SMOKE, PASSWORD, terms_version=version),
            "staff": make_staff(1)[0], "runs": tmp_path / "runs"}


@pytest.mark.parametrize("email, test", [
    (SMOKE, True), (LEGACY_SMOKE, True), ("SMOKE+1@Smoke.Glow.Test", True), ("x@smoke.glow.test", True),
    ("ana.popescu@gmail.com", False), ("ana@example.com", False), ("smoke@example.com", False),
    ("smoke+1@gmail.com", False), ("a@notsmoke.glow.test", False), ("a@smoke.glow.test.ro", False),
    ("a@glow.test", False), ("smoke+1@example.com.ro", False),
])
def test_which_emails_are_test_accounts_in_python_and_in_sql(db, email, test):
    assert users.is_test_email(email) is test
    user = users.create_user(email, PASSWORD)            # sign-up accepts the smoke test's address (auth rules)
    assert users.is_test_account(user["id"]) is test     # the SQL gives the same answer
    assert users.is_test_account("no_such_user") is False


def test_a_test_accounts_clip_is_never_assigned_but_a_real_fans_is(people):
    smoke_clip = add_clip(people["smoke"], people["runs"])
    assert assign.assign_finished(smoke_clip) is None
    legacy_clip = add_clip(people["legacy"], people["runs"])
    assert assign.assign_finished(legacy_clip) is None
    fan_clip = add_clip(people["fan"], people["runs"])
    assert assign.assign_finished(fan_clip) == people["staff"]["id"]
    rows = {r["id"]: r["assigned_to"] for r in db.connect().execute("SELECT id, assigned_to FROM clips")}
    assert rows == {smoke_clip: None, legacy_clip: None, fan_clip: people["staff"]["id"]}
    # nobody waits for them either: a new staff member gets nothing
    assert assign.assign_waiting() == ([], 0)


def test_a_test_clip_assigned_before_the_rule_leaves_the_staff_queue(people):
    """An old smoke clip already in a staff queue on the server (before BE-31): hidden at once, released at the next
    share-out, and never readable by staff."""
    staff_id = people["staff"]["id"]
    old = add_clip(people["legacy"], people["runs"])
    db.connect().execute("UPDATE clips SET assigned_to = ?, assigned_at = '2026-12-12T22:00:00Z' WHERE id = ?",
                         (staff_id, old))
    assert clips.assigned_page(staff_id, 10) == ([], None)
    assert assign.open_count(staff_id) == 0
    assert assign.workload()[0]["open"] == 0
    assert clips.get_readable(old, people["staff"]) is None
    assert clips.get_readable(old, people["legacy"])["id"] == old      # its own fan still sees it
    assert assign.review(old, staff_id, "approved", None) is False
    assign.assign_waiting()
    assert db.connect().execute("SELECT assigned_to FROM clips WHERE id = ?", (old,)).fetchone()["assigned_to"] is None


def test_a_test_account_never_unlocks_perks(people):
    for who in ("smoke", "fan"):
        clip_id = add_clip(people[who], people["runs"])
        link_post(clip_id, people[who], f"74{len(who):04d}0000000000{who[0]}")   # a checked, linked post
    assert perks.evaluate(people["smoke"]["id"], "link") == []
    assert {u.perk_id for u in perks.evaluate(people["fan"]["id"], "link")} >= {"bp-badge", "bp-priority"}
    stored = db.connect().execute("SELECT user_id FROM user_perks").fetchall()
    assert {row["user_id"] for row in stored} == {people["fan"]["id"]}
    assert perks.badges(people["smoke"]["id"]) == []
    assert db.connect().execute("SELECT priority_until FROM users WHERE id = ?",
                                (people["smoke"]["id"],)).fetchone()["priority_until"] is None


def test_a_test_accounts_edit_is_never_echo_data(people, tmp_path, demo_edl):
    conn = db.connect()
    for clip_id, who in (("smoke_c", "smoke"), ("fan_c", "fan")):
        finished_clip(clip_id, people[who]["id"], finished_run(tmp_path / clip_id, with_metrics(demo_edl), {"ok": True}))
    assert stored_features(conn, "smoke_c") is None          # clips.finish leaves it NULL
    assert stored_features(conn, "fan_c") is not None
    conn.execute("UPDATE clips SET edit_features = NULL WHERE id = 'fan_c'")
    assert echo.backfill() == {"filled": 1, "skipped": 0, "unreadable": 0}   # only the real fan's clip
    assert stored_features(conn, "smoke_c") is None
    assert stored_features(conn, "fan_c") is not None


def test_a_test_accounts_post_never_counts_in_the_staff_comparison(people):
    for who, views in (("smoke", 999_999), ("fan", 1200)):
        clip_id = add_clip(people[who], people["runs"])
        post_id = link_post(clip_id, people[who], f"75{len(who):04d}0000000000{who[0]}",
                            [("2026-07-10T03:00:00Z", views, 7, "simulated")])
        db.connect().execute("UPDATE clip_posts SET origin = 'glow' WHERE id = ?", (post_id,))
    numbers = origin_insights_api.latest_numbers("simulated")
    assert [row["views"] for row in numbers] == [1200]
