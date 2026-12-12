"""Crews through real requests (glow/groups.py, glow/groups_api.py, BE-10): create, list, open, the invite preview, join
(with two fans racing for the last place), leave, and the rules for names and invite codes. On a temporary database;
every fan is a separate browser with its own session cookie."""
import threading
import time

import pytest
from fastapi.testclient import TestClient

from glow import api, auth, db, groups, terms
from glow.errors import ApiError

PASSWORD = "Costinesti-2026 drop"
GROUP_KEYS = {"id", "name", "festival", "owner_id", "invite_code", "invite_url", "members", "member_limit",
              "created_at"}
MEMBER_KEYS = {"user_id", "display_name", "is_owner", "joined_at"}


@pytest.fixture
def client():
    """The API, started as in production (the startup applies the migrations)."""
    with TestClient(api.app) as c:
        yield c


@pytest.fixture
def fan(client):
    """fan("ana") signs a new fan up in a browser of their own and returns it; `.user` is their User."""
    def make(name: str, display_name: str | None = None) -> TestClient:
        browser = TestClient(api.app)
        body = {"email": f"{name}@example.com", "password": PASSWORD, "terms_version": terms.current().version}
        if display_name is not None:
            body["display_name"] = display_name
        r = browser.post("/api/auth/signup", json=body)
        assert r.status_code == 201, r.text
        browser.user = r.json()["user"]
        return browser
    return make


def create(browser, name="Gașca de la gard", festival="beachplease"):
    return browser.post("/api/groups", json={"name": name, "festival": festival})


def join(browser, code):
    return browser.post("/api/groups/join", json={"invite_code": code})


def leave(browser, group_id):
    return browser.delete(f"/api/groups/{group_id}/members/me")


def rows(table: str) -> list[dict]:
    return db.connect().execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()


def crew_of(fan, size: int, owner_name="owner") -> tuple[dict, list]:
    """A crew of `size` members: (its Group, the browsers of its members, owner first)."""
    owner = fan(owner_name)
    group = create(owner).json()
    members = [owner]
    for i in range(size - 1):
        member = fan(f"member{i}")
        assert join(member, group["invite_code"]).status_code == 200
        members.append(member)
    return group, members


# --- create ---------------------------------------------------------------------------------------------------------

def test_create_201_makes_the_creator_owner_and_first_member(fan):
    ana = fan("ana", display_name="Ana")
    r = create(ana)
    assert r.status_code == 201
    group = r.json()
    assert set(group) == GROUP_KEYS
    assert group["id"].startswith("g_") and group["name"] == "Gașca de la gard" and group["festival"] == "beachplease"
    assert group["owner_id"] == ana.user["id"] and group["member_limit"] == 8
    assert group["created_at"].endswith("Z")
    [me] = group["members"]
    assert set(me) == MEMBER_KEYS
    assert me == {"user_id": ana.user["id"], "display_name": "Ana", "is_owner": True, "joined_at": group["created_at"]}

    code = group["invite_code"]                                  # "K7Q2-9MZD"
    assert len(code) == 9 and code[4] == "-" and set(code.replace("-", "")) <= set(groups.CODE_ALPHABET)
    assert group["invite_url"] == "/#/join/" + code.replace("-", "")
    assert rows("groups")[0]["invite_code"] == code.replace("-", "")        # stored without the dash
    assert rows("group_members") == [{"group_id": group["id"], "user_id": ana.user["id"],
                                      "joined_at": group["created_at"]}]


@pytest.mark.parametrize("name", ["", "   ", "x" * 41, None, 42, ["Gașca"], "‮​", "‍‍"])
def test_create_bad_name_400(fan, name):
    r = create(fan("ana"), name=name)
    assert r.status_code == 400 and r.json()["code"] == "bad_name"
    assert rows("groups") == []


@pytest.mark.parametrize("festival", ["untold", "", None, 7, ["beachplease"], "BEACHPLEASE"])
def test_create_unknown_festival_400(fan, festival):
    r = create(fan("ana"), festival=festival)
    assert r.status_code == 400 and r.json()["code"] == "unknown_festival"
    assert rows("groups") == []


def test_a_bad_name_is_reported_before_an_unknown_festival(fan):
    assert create(fan("ana"), name="", festival="untold").json()["code"] == "bad_name"


@pytest.mark.parametrize("festival", ["beachplease", "galaxia", "kpopdays"])
def test_every_festival_of_the_catalogue_can_have_crews(fan, festival):
    assert create(fan("ana"), festival=festival).json()["festival"] == festival


def test_the_body_must_be_json(fan):
    r = fan("ana").post("/api/groups", content="name=x&festival=beachplease",
                        headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert r.status_code == 400 and r.json()["code"] == "invalid_request"


def test_a_taken_invite_code_is_drawn_again(fan, monkeypatch):
    codes = iter(["AAAA2222", "AAAA2222", "AAAA2222", "BBBB3333"])
    monkeypatch.setattr(groups, "new_invite_code", lambda: next(codes))
    assert create(fan("ana")).json()["invite_code"] == "AAAA-2222"
    assert create(fan("bogdan")).json()["invite_code"] == "BBBB-3333"
    assert len(rows("groups")) == 2 and len(rows("group_members")) == 2


# --- names and codes (no database) ----------------------------------------------------------------------------------

@pytest.mark.parametrize("raw, stored", [
    ("  Gașca   de la\ngard ", "Gașca de la gard"),                 # trimmed, whitespace collapsed
    ("Gașca", "Gașca"),                                         # already one character
    ("Gașca", "Gașca"),                                        # s + comma below becomes one character (NFC)
    ("🔥 Drop squad 🔥", "🔥 Drop squad 🔥"),                         # emoji allowed
    ("👨‍👩‍👧 la mare", "👨‍👩‍👧 la mare"),                               # the joiners inside an emoji are kept
    ("abc‮def", "abcdef"),                                      # a right-to-left override is dropped
    ("tab\tand\x00null", "tab andnull"),                             # control characters: tab is a space, NUL dropped
    ("x" * 40, "x" * 40),
])
def test_clean_name(raw, stored):
    assert groups.clean_name(raw) == stored


def test_a_name_counts_code_points():
    assert groups.clean_name("👍" * 40) == "👍" * 40
    with pytest.raises(ApiError, match="1 to 40"):
        groups.clean_name("👍" * 41)


@pytest.mark.parametrize("typed", ["K7Q29MZD", "k7q2-9mzd", " K7Q2 9MZD ", "k7Q2-9mZd\n"])
def test_codes_are_read_in_any_case_with_or_without_the_dash(typed):
    assert groups.normalize_code(typed) == "K7Q29MZD"


@pytest.mark.parametrize("typed", ["", "K7Q29MZ", "K7Q29MZDX", "K0Q29MZD", "KOQ29MZD", "K1Q29MZD", "KIQ29MZD",
                                   "KLQ29MZD", "K7Q2_9MZD", None, 12345678])
def test_codes_that_cannot_be_invite_codes(typed):
    assert groups.normalize_code(typed) is None


def test_new_codes_use_only_the_alphabet_without_look_alikes():
    codes = [groups.new_invite_code() for _ in range(500)]
    assert all(len(c) == 8 and groups.normalize_code(c) == c for c in codes)
    assert not set("".join(codes)) & set("0O1IL")
    assert len(set(codes)) == 500
    assert groups.show_code("K7Q29MZD") == "K7Q2-9MZD"


# --- sign-in --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("method, path", [
    ("post", "/api/groups"), ("get", "/api/groups"), ("get", "/api/groups/g_abc123"),
    ("get", "/api/groups/invite/K7Q29MZD"), ("post", "/api/groups/join"), ("delete", "/api/groups/g_abc123/members/me"),
])
def test_every_endpoint_needs_a_session_401(client, method, path):
    kwargs = {"json": {}} if method == "post" else {}
    r = getattr(client, method)(path, **kwargs)
    assert r.status_code == 401 and r.json()["code"] == "not_signed_in"


# --- list and open --------------------------------------------------------------------------------------------------

def test_my_crews_are_mine_only_the_last_joined_first(fan):
    ana, bogdan = fan("ana"), fan("bogdan")
    assert ana.get("/api/groups").json() == {"groups": []}
    first = create(ana, name="Prima").json()
    bogdans = create(bogdan, name="A lui Bogdan").json()
    assert [g["name"] for g in ana.get("/api/groups").json()["groups"]] == ["Prima"]
    assert join(ana, bogdans["invite_code"]).status_code == 200
    mine = ana.get("/api/groups").json()["groups"]
    assert [g["id"] for g in mine] == [bogdans["id"], first["id"]]
    assert all(set(g) == GROUP_KEYS for g in mine)


def test_open_my_crew_200_and_someone_elses_404_like_an_unknown_one(fan):
    ana, bogdan = fan("ana"), fan("bogdan")
    group = create(ana).json()
    assert ana.get(f"/api/groups/{group['id']}").json() == group
    other, unknown = bogdan.get(f"/api/groups/{group['id']}"), bogdan.get("/api/groups/g_nope00")
    assert other.status_code == unknown.status_code == 404
    assert other.json()["code"] == unknown.json()["code"] == "not_found"


# --- invite preview and join ----------------------------------------------------------------------------------------

def test_preview_then_join(fan):
    ana, bogdan = fan("ana", display_name="Ana"), fan("bogdan")
    group = create(ana).json()
    code = group["invite_code"]
    r = bogdan.get(f"/api/groups/invite/{code.lower()}")
    assert r.status_code == 200
    assert r.json() == {"name": "Gașca de la gard", "festival": "beachplease", "member_count": 1, "is_member": False}

    r = join(bogdan, code.replace("-", "").lower())
    assert r.status_code == 200
    joined = r.json()
    assert set(joined) == GROUP_KEYS and joined["id"] == group["id"] and joined["owner_id"] == ana.user["id"]
    assert [(m["user_id"], m["is_owner"]) for m in joined["members"]] == [(ana.user["id"], True),
                                                                          (bogdan.user["id"], False)]
    assert bogdan.get(f"/api/groups/invite/{code}").json()["is_member"] is True
    assert bogdan.get(f"/api/groups/invite/{code}").json()["member_count"] == 2
    assert [g["id"] for g in bogdan.get("/api/groups").json()["groups"]] == [group["id"]]
    assert bogdan.get(f"/api/groups/{group['id']}").json() == ana.get(f"/api/groups/{group['id']}").json()


def test_members_see_display_names_or_fan_number_never_an_email(fan):
    ana, bogdan = fan("ana", display_name="Ana"), fan("bogdan")
    group = create(ana).json()
    r = join(bogdan, group["invite_code"])
    names = {m["user_id"]: m["display_name"] for m in r.json()["members"]}
    assert names == {ana.user["id"]: "Ana", bogdan.user["id"]: f"Fan #{bogdan.user['id'][-4:]}"}
    for text in (r.text, ana.get(f"/api/groups/{group['id']}").text, ana.get("/api/groups").text,
                 bogdan.get(f"/api/groups/invite/{group['invite_code']}").text):
        assert "@" not in text and "example.com" not in text


@pytest.mark.parametrize("code", ["ZZZZ-ZZZZ", "K0Q2-9MZD", "short", "", "x" * 300])
def test_unknown_or_malformed_code_404_bad_invite(fan, code):
    ana = fan("ana")
    create(ana)
    r = join(ana, code)
    assert r.status_code == 404 and r.json()["code"] == "bad_invite"
    if code:
        r = ana.get(f"/api/groups/invite/{code}")
        assert r.status_code == 404 and r.json()["code"] == "bad_invite"


def test_join_without_a_code_404_bad_invite(fan):
    r = fan("ana").post("/api/groups/join", json={"invite_code": None})
    assert r.status_code == 404 and r.json()["code"] == "bad_invite"


def test_joining_again_409_already_member_with_the_group_id(fan):
    ana = fan("ana")
    group = create(ana).json()
    r = join(ana, group["invite_code"])
    assert r.status_code == 409
    assert r.json()["code"] == "already_member" and r.json()["group_id"] == group["id"]
    assert len(rows("group_members")) == 1


def test_the_ninth_fan_gets_409_group_full(fan):
    group, members = crew_of(fan, 8)
    r = join(fan("ninth"), group["invite_code"])
    assert r.status_code == 409 and r.json()["code"] == "group_full"
    assert len(rows("group_members")) == 8
    assert members[3].get(f"/api/groups/invite/{group['invite_code']}").json()["member_count"] == 8


def test_a_member_of_a_full_crew_gets_already_member_not_group_full(fan):
    group, members = crew_of(fan, 8)
    assert join(members[-1], group["invite_code"]).json()["code"] == "already_member"


def test_two_joins_racing_for_the_last_place_only_one_gets_in(fan, monkeypatch):
    """7 members, 2 fans join at the same moment. Both pass the code check before either opens its transaction (a
    barrier holds them there), and counting the members takes a while (a pause after the count): without the lock both
    would count 7 and both get in. With BEGIN IMMEDIATE the second waits for the first, counts 8 and gets group_full."""
    group, _ = crew_of(fan, 7)
    racers = [fan("racer_a"), fan("racer_b")]
    barrier = threading.Barrier(2, timeout=10)
    real_normalize, real_count = groups.normalize_code, groups._member_count

    def normalize_then_wait(raw):
        code = real_normalize(raw)
        barrier.wait()
        return code

    def count_slowly(group_id):
        n = real_count(group_id)
        time.sleep(0.3)
        return n

    monkeypatch.setattr(groups, "normalize_code", normalize_then_wait)
    monkeypatch.setattr(groups, "_member_count", count_slowly)
    answers = []
    threads = [threading.Thread(target=lambda b=b: answers.append(join(b, group["invite_code"]))) for b in racers]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    assert sorted(r.status_code for r in answers) == [200, 409]
    assert [r.json()["code"] for r in answers if r.status_code == 409] == ["group_full"]
    assert len(rows("group_members")) == 8


# --- leave ----------------------------------------------------------------------------------------------------------

def test_a_member_leaves_204_and_the_crew_stays(fan):
    group, (owner, bogdan) = crew_of(fan, 2)
    r = leave(bogdan, group["id"])
    assert r.status_code == 204 and r.content == b""
    assert bogdan.get("/api/groups").json() == {"groups": []}
    assert bogdan.get(f"/api/groups/{group['id']}").status_code == 404
    after = owner.get(f"/api/groups/{group['id']}").json()
    assert after["owner_id"] == owner.user["id"] and len(after["members"]) == 1
    assert join(bogdan, group["invite_code"]).status_code == 200            # the invite still works


def test_leaving_a_crew_i_am_not_in_404(fan):
    group, _ = crew_of(fan, 1)
    stranger = fan("stranger")
    for gid in (group["id"], "g_nope00"):
        r = leave(stranger, gid)
        assert r.status_code == 404 and r.json()["code"] == "not_found"
    assert len(rows("group_members")) == 1


def test_the_owner_leaves_and_the_longest_standing_member_becomes_owner(fan, monkeypatch):
    """Everyone joins in the same second (a frozen clock): the member who joined first still comes first."""
    frozen = auth.utc_now()
    monkeypatch.setattr(auth, "utc_now", lambda: frozen)
    group, (owner, first, second) = crew_of(fan, 3)
    assert len({m["joined_at"] for m in group["members"]} | {r["joined_at"] for r in rows("group_members")}) == 1
    assert leave(owner, group["id"]).status_code == 204
    after = first.get(f"/api/groups/{group['id']}").json()
    assert after["owner_id"] == first.user["id"]
    assert [(m["user_id"], m["is_owner"]) for m in after["members"]] == [(first.user["id"], True),
                                                                         (second.user["id"], False)]


def test_ownership_follows_joined_at_not_the_order_of_the_rows(fan):
    """A member who joined earlier comes first even if their row was written later."""
    group, (owner, late, early) = crew_of(fan, 3)
    db.connect().execute("UPDATE group_members SET joined_at = '2000-01-01T00:00:00Z' WHERE user_id = ?",
                         (early.user["id"],))
    leave(owner, group["id"])
    assert early.get(f"/api/groups/{group['id']}").json()["owner_id"] == early.user["id"]


def test_the_last_member_leaving_deletes_the_crew(fan):
    group, (owner, bogdan) = crew_of(fan, 2)
    assert leave(owner, group["id"]).status_code == 204
    assert leave(bogdan, group["id"]).status_code == 204
    assert rows("groups") == [] and rows("group_members") == []
    assert join(fan("carmen"), group["invite_code"]).json()["code"] == "bad_invite"


def test_leaving_calls_the_clip_hook_for_be11(fan, monkeypatch):
    """The member's clips leave with them; the last member takes every clip of the crew with it."""
    calls = []
    monkeypatch.setattr(groups, "remove_clips", lambda group_id, user_id=None: calls.append((group_id, user_id)))
    group, (owner, bogdan) = crew_of(fan, 2)
    leave(bogdan, group["id"])
    leave(owner, group["id"])
    assert calls == [(group["id"], bogdan.user["id"]), (group["id"], None)]


def test_a_failing_clip_hook_leaves_everything_as_it_was(fan, monkeypatch):
    def broken(group_id, user_id=None):
        raise OSError("disk full")
    group, (owner, bogdan) = crew_of(fan, 2)
    before = rows("groups"), rows("group_members")
    monkeypatch.setattr(groups, "remove_clips", broken)
    with pytest.raises(OSError):
        groups.leave(group["id"], owner.user["id"])
    assert (rows("groups"), rows("group_members")) == before


# --- database -------------------------------------------------------------------------------------------------------

def test_migration_tables_and_constraints(db):
    columns = {t: [c["name"] for c in db.execute(f"PRAGMA table_info({t})")] for t in ("groups", "group_members")}
    assert columns == {"groups": ["id", "name", "festival", "owner_id", "invite_code", "created_at"],
                       "group_members": ["group_id", "user_id", "joined_at"]}
    now = "2026-12-12T20:00:00Z"
    db.execute("INSERT INTO users (id, email, password_hash, created_at, password_changed_at)"
               " VALUES ('u_aaaaaa', 'a@b.ro', 'x', ?, ?)", (now, now))
    db.execute("INSERT INTO groups VALUES ('g_1', 'n', 'beachplease', 'u_aaaaaa', 'AAAA2222', ?)", (now,))
    db.execute("INSERT INTO group_members VALUES ('g_1', 'u_aaaaaa', ?)", (now,))
    with pytest.raises(Exception, match="UNIQUE"):
        db.execute("INSERT INTO groups VALUES ('g_2', 'n', 'beachplease', 'u_aaaaaa', 'AAAA2222', ?)", (now,))
    with pytest.raises(Exception, match="UNIQUE"):
        db.execute("INSERT INTO group_members VALUES ('g_1', 'u_aaaaaa', ?)", (now,))
    with pytest.raises(Exception, match="FOREIGN KEY"):
        db.execute("INSERT INTO group_members VALUES ('g_1', 'u_nobody', ?)", (now,))
    db.execute("DELETE FROM groups WHERE id = 'g_1'")
    assert db.execute("SELECT * FROM group_members").fetchall() == []


def test_the_logs_name_crews_and_fans_by_id_only(fan, caplog):
    caplog.set_level("INFO")
    ana, bogdan = fan("ana", display_name="Ana Popescu"), fan("bogdan")
    group = create(ana, name="Numele secret al crew-ului").json()
    join(bogdan, group["invite_code"])
    leave(ana, group["id"])
    lines = [r.getMessage() for r in caplog.records if r.name == groups.logger.name]
    gid, ana_id, bogdan_id = group["id"], ana.user["id"], bogdan.user["id"]
    assert lines == [f"crew {gid} created by {ana_id} (beachplease)", f"crew {gid} joined by {bogdan_id} (2/8)",
                     f"crew {gid} left by {ana_id}; owner now {bogdan_id}"]
    for private in ("@", "example.com", "Ana Popescu", "Numele secret", group["invite_code"].replace("-", "")):
        assert not any(private in line for line in lines)
