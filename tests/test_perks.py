"""Perks of glow/perks.py (BE-09, phase 1): the shipped catalogue, its validation, the five unlock rules, DEMO unlocks,
progress, festival codes and the priority lane's fairness rule. Pure unit tests: no database, no HTTP route."""
import json
import random
import string

import pytest

from glow import festivals, perk_codes, perks
from glow.perks import Edit, Facts, Post, Rule

BP = "beachplease"


def entry(**fields) -> dict:
    """A valid catalogue entry (a digital badge on the first post), with `fields` changed; None removes a field."""
    base = {"id": "bp-test", "festival": BP, "kind": "digital", "effect": "badge", "rule": {"type": "first_post"},
            "title": "Insignă de test", "description": "Doar pentru teste."}
    return {k: v for k, v in {**base, **fields}.items() if v is not None}


def perk(rule: dict, kind: str = "festival", placeholder: bool = False, perk_id: str = "bp-test",
         festival: str = BP) -> perks.Perk:
    """One checked perk with this rule (a festival perk unless said otherwise)."""
    effect = {"digital": "badge", "festival": None}[kind]
    return perks.parse([entry(id=perk_id, festival=festival, kind=kind, effect=effect, rule=rule,
                              placeholder=placeholder)])[0]


FIRST_POST = perk({"type": "first_post"})
STAFF_PICK = perk({"type": "staff_pick"})
CREW_EDIT = perk({"type": "crew_edit"})
THREE_NIGHTS = perk({"type": "nights", "nights": 3})
TEN_K_VIEWS = perk({"type": "views_at_least", "views": 10_000})

GLOW_POST = Post(id=11, clip_id="c_ana1", checked=True)
VERIFIED_10K = Post(id=12, clip_id="c_ana2", verified=True, views=10_000, stats_source="tiktok")    # not checked
SIMULATED_10K = Post(id=13, clip_id="c_ana3", checked=True, views=12_000, stats_source="simulated")
WITHOUT_GLOW_1M = Post(id=14, clip_id=None, checked=True, verified=True, views=1_000_000, stats_source="tiktok")
UNCHECKED_1M = Post(id=15, clip_id="c_ana5", views=1_000_000, stats_source="simulated")  # neither checked nor verified


# --- the shipped catalogue ------------------------------------------------------------------------------------------

def test_the_shipped_catalogue_loads():
    catalogue = perks.load()
    assert catalogue == perks.catalogue()
    assert len(catalogue) == len({p.id for p in catalogue}) == 64
    assert {p.rule.type for p in catalogue} == set(perks.RULES)          # every rule type is used
    assert {p.effect for p in catalogue if p.kind == "digital"} == set(perks.EFFECTS)


def test_every_festival_has_the_same_eight_perks():
    for festival in festivals.FESTIVALS:
        own = perks.for_festival(festival.id)
        assert [(p.kind, p.effect, p.rule) for p in own] == [(p.kind, p.effect, p.rule) for p in perks.for_festival(BP)]
        assert len(own) == 8
        assert f"Creator {festival.name} 2027" in [p.title for p in own]


def test_the_tickets_example_entries_are_in_the_catalogue():
    by_id = perks.by_id()
    assert by_id["bp-badge"].title == "Creator Beach, Please! 2027"
    assert by_id["bp-charge"].title == "Încărcare gratuită a telefonului"
    expected = {"bp-badge": ("digital", "badge", {"type": "first_post"}),
                "bp-priority": ("digital", "priority_lane", {"type": "first_post"}),
                "bp-picked": ("digital", "staff_pick_credit", {"type": "staff_pick"}),
                "bp-charge": ("festival", None, {"type": "first_post"}),
                "bp-merch": ("festival", None, {"type": "nights", "nights": 3}),
                "bp-earlybird": ("festival", None, {"type": "views_at_least", "views": 50000})}
    for perk_id, (kind, effect, rule) in expected.items():
        assert (by_id[perk_id].kind, by_id[perk_id].effect, by_id[perk_id].rule.as_dict()) == (kind, effect, rule)


def test_every_festival_perk_is_a_placeholder_and_every_digital_perk_is_real():
    for p in perks.catalogue():
        assert p.placeholder == (p.kind == "festival"), p.id


def test_the_shipped_texts_are_romanian_and_fit():
    texts = " ".join(f"{p.title} {p.description}" for p in perks.catalogue())
    assert set("ăîșțâ") <= set(texts.lower())                            # Romanian, with its diacritics
    assert "ş" not in texts and "ţ" not in texts                          # ș/ț with a comma, not a cedilla
    for p in perks.catalogue():
        assert len(p.title) <= perks.MAX_TITLE_CHARS and len(p.description) <= perks.MAX_DESCRIPTION_CHARS


def test_rules_and_their_parameters_round_trip():
    raw = json.loads(perks.CATALOGUE.read_text(encoding="utf-8"))
    assert [p.rule.as_dict() for p in perks.catalogue()] == [e["rule"] for e in raw]


def test_a_festival_without_a_catalogue_has_no_perks():
    assert perks.for_festival("nibiru") == []          # NIBIRU is a family: its festivals have their own ids


# --- a broken catalogue stops with the perk's id --------------------------------------------------------------------

@pytest.mark.parametrize("changes, problem", [
    ({"festival": "nibiru"}, "unknown festival 'nibiru'"),
    ({"festival": None}, "unknown festival None"),
    ({"festival": ["beachplease"]}, "unknown festival"),
    ({"kind": "physical"}, "unknown kind 'physical'"),
    ({"kind": None}, "unknown kind None"),
    ({"effect": None}, "a digital perk needs an effect"),
    ({"effect": "free_beer"}, "a digital perk needs an effect"),
    ({"kind": "festival", "effect": "badge"}, "a festival perk has no effect"),
    ({"title": None}, "title needs 1 to 60 characters"),
    ({"title": "   "}, "title needs 1 to 60 characters"),
    ({"title": "x" * 61}, "title needs 1 to 60 characters"),
    ({"description": 42}, "description needs 1 to 240 characters"),
    ({"description": "x" * 241}, "description needs 1 to 240 characters"),
    ({"rule": None}, "the rule needs a type"),
    ({"rule": "first_post"}, "the rule needs a type"),
    ({"rule": {}}, "the rule needs a type"),
    ({"rule": {"type": "likes_at_least", "likes": 5}}, "the rule needs a type"),
    ({"rule": {"type": ["nights"]}}, "the rule needs a type"),
    ({"rule": {"type": "nights"}}, "the nights rule needs 'nights', a whole number of at least 1, not None"),
    ({"rule": {"type": "nights", "nights": 0}}, "a whole number of at least 1, not 0"),
    ({"rule": {"type": "nights", "nights": "3"}}, "a whole number of at least 1, not '3'"),
    ({"rule": {"type": "nights", "nights": 2.5}}, "a whole number of at least 1, not 2.5"),
    ({"rule": {"type": "nights", "nights": True}}, "a whole number of at least 1, not True"),
    ({"rule": {"type": "views_at_least"}}, "the views_at_least rule needs 'views'"),
    ({"rule": {"type": "views_at_least", "views": -5}}, "a whole number of at least 1, not -5"),
    ({"rule": {"type": "views_at_least", "nights": 3}}, "the views_at_least rule takes only 'views', not 'nights'"),
    ({"rule": {"type": "first_post", "views": 10}}, "the first_post rule takes no parameter, not 'views'"),
    ({"effect": "staff_pick_credit"}, "it needs the staff_pick rule, not first_post"),
    ({"placeholder": "yes"}, "placeholder is true or false, not 'yes'"),
    ({"placeholder": 1}, "placeholder is true or false, not 1"),
    ({"placehodler": True}, "unknown field 'placehodler'"),
    ({"title": "Bere gratis la bar"}, "minors use GLOW"),
    ({"description": "Un shot din partea casei."}, "minors use GLOW"),
    ({"description": "Acces în zona 18+ din fața scenei."}, "minors use GLOW"),
    ({"description": "100 de lei cash la final."}, "minors use GLOW"),
    ({"title": "Țigări electronice"}, "minors use GLOW"),
    ({"description": "Pariuri pe headliner."}, "minors use GLOW"),
])
def test_each_broken_entry_names_the_perk_and_the_problem(changes, problem):
    with pytest.raises(perks.CatalogueError) as caught:
        perks.parse([entry(), entry(id="bp-broken", **changes)])
    message = str(caught.value)
    assert message.startswith("data/perks.json: perk 'bp-broken': "), message
    assert problem in message, message


@pytest.mark.parametrize("bad_id", [None, "", "BP-Badge", "bp badge", "bp_badge", "-bp", "bp-", "bp--badge", 7,
                                    "b" * 41])
def test_an_entry_without_a_usable_id_is_named_by_its_position(bad_id):
    with pytest.raises(perks.CatalogueError) as caught:
        perks.parse([entry(), entry(id=bad_id)])
    assert "perk #2 needs an id of lower-case letters, digits and dashes" in str(caught.value)


def test_duplicate_ids_stop_the_catalogue():
    with pytest.raises(perks.CatalogueError, match="perk 'bp-test' is listed twice"):
        perks.parse([entry(), entry(kind="festival", effect=None)])


@pytest.mark.parametrize("entries, problem", [
    ({"id": "bp-badge"}, "the catalogue must be a JSON list of perks"),
    (["bp-badge"], "perk #1 must be a JSON object"),
    ([entry(), None], "perk #2 must be a JSON object"),
])
def test_the_catalogue_is_a_list_of_objects(entries, problem):
    with pytest.raises(perks.CatalogueError, match=problem):
        perks.parse(entries)


def test_a_file_that_is_not_json_says_where(tmp_path):
    path = tmp_path / "perks.json"
    path.write_text('[\n  {"id": "bp-badge",}\n]\n', encoding="utf-8")
    with pytest.raises(perks.CatalogueError, match=r"perks.json: not valid JSON \(line 2"):
        perks.load(path)


def test_a_valid_file_loads(tmp_path):
    path = tmp_path / "perks.json"
    path.write_text(json.dumps([entry(), entry(id="galaxia-merch", festival="galaxia", kind="festival", effect=None,
                                               rule={"type": "nights", "nights": 2}, placeholder=True)]))
    loaded = perks.load(path)
    assert [p.id for p in loaded] == ["bp-test", "galaxia-merch"]
    assert loaded[1].rule == Rule("nights", 2) and loaded[1].placeholder and loaded[1].effect is None
    assert loaded[0].placeholder is False


def test_text_is_trimmed():
    assert perks.parse([entry(title="  Insignă  ")])[0].title == "Insignă"


# --- the five rules -------------------------------------------------------------------------------------------------

def test_first_post_unlocks_on_the_first_glow_post_only():
    assert perks.check(FIRST_POST, Facts(BP)) is None
    later = Post(id=99, clip_id="c_ana9", checked=True)
    unlock = perks.check(FIRST_POST, Facts(BP, posts=(GLOW_POST, later)))
    assert (unlock.perk_id, unlock.clip_id, unlock.post_id, unlock.demo) == ("bp-test", "c_ana1", 11, False)


def test_staff_pick_unlocks_on_the_first_approved_clip():
    assert perks.check(STAFF_PICK, Facts(BP, posts=(GLOW_POST,))) is None
    unlock = perks.check(STAFF_PICK, Facts(BP, picks=("c_ana2", "c_ana5")))
    assert (unlock.clip_id, unlock.post_id, unlock.demo) == ("c_ana2", None, False)


def test_crew_edit_unlocks_on_the_first_combined_edit():
    assert perks.check(CREW_EDIT, Facts(BP, edits=(Edit("c_ana1", "n1"),))) is None
    unlock = perks.check(CREW_EDIT, Facts(BP, crew_edits=("c_crew1",)))
    assert (unlock.clip_id, unlock.post_id, unlock.demo) == ("c_crew1", None, False)


def test_nights_counts_different_nights_and_names_the_edit_that_reached_the_last():
    two = (Edit("c1", "n1"), Edit("c2", "n1"), Edit("c3", "n2"), Edit("c4", "n2"), Edit("c5", None))
    assert perks.check(THREE_NIGHTS, Facts(BP, edits=two)) is None             # 2 nights, however many edits
    unlock = perks.check(THREE_NIGHTS, Facts(BP, edits=two + (Edit("c6", "n3"), Edit("c7", "n4"))))
    assert (unlock.clip_id, unlock.demo) == ("c6", False)


def test_nights_with_one_night_unlocks_on_the_first_edit_with_a_night():
    one = perk({"type": "nights", "nights": 1})
    assert perks.check(one, Facts(BP, edits=(Edit("c1", None),))) is None       # a night not known never counts
    assert perks.check(one, Facts(BP, edits=(Edit("c1", None), Edit("c2", "n1")))).clip_id == "c2"


def test_views_at_least_unlocks_on_a_verified_tiktok_count():
    assert perks.check(TEN_K_VIEWS, Facts(BP, posts=(GLOW_POST,))) is None             # no snapshot yet
    under = Post(id=20, clip_id="c_x", verified=True, views=9_999, stats_source="tiktok")
    assert perks.check(TEN_K_VIEWS, Facts(BP, posts=(under,))) is None
    unlock = perks.check(TEN_K_VIEWS, Facts(BP, posts=(GLOW_POST, under, VERIFIED_10K)))
    assert (unlock.clip_id, unlock.post_id, unlock.demo) == ("c_ana2", 12, False)      # exactly N counts


# --- posts made without GLOW never count ----------------------------------------------------------------------------

def test_posts_made_without_glow_unlock_nothing():
    facts = Facts(BP, posts=(WITHOUT_GLOW_1M,))
    assert perks.check(FIRST_POST, facts) is None
    assert perks.check(TEN_K_VIEWS, facts) is None
    assert perks.progress(TEN_K_VIEWS, facts) == {"current": 0, "target": 10_000, "unit": "views"}
    assert perks.newly_unlocked(facts) == []


def test_a_post_made_without_glow_first_does_not_take_the_first_post():
    unlock = perks.check(FIRST_POST, Facts(BP, posts=(WITHOUT_GLOW_1M, GLOW_POST)))
    assert (unlock.clip_id, unlock.post_id) == ("c_ana1", 11)


def test_views_ignore_a_bigger_post_made_without_glow():
    unlock = perks.check(TEN_K_VIEWS, Facts(BP, posts=(WITHOUT_GLOW_1M, SIMULATED_10K)))
    assert (unlock.post_id, unlock.demo) == (13, True)


# --- a post counts only when GLOW confirmed it: checked (BE-06) or verified (BE-08) --------------------------------

@pytest.mark.parametrize("p", [FIRST_POST, STAFF_PICK, CREW_EDIT, THREE_NIGHTS, TEN_K_VIEWS],
                         ids=lambda p: p.rule.type)
def test_an_unchecked_post_unlocks_no_rule(p):
    assert perks.check(p, Facts(BP, posts=(UNCHECKED_1M,))) is None


def test_an_unchecked_post_unlocks_nothing_in_the_catalogue():
    assert perks.newly_unlocked(Facts(BP, posts=(UNCHECKED_1M,))) == []
    assert perks.progress(TEN_K_VIEWS, Facts(BP, posts=(UNCHECKED_1M,)))["current"] == 0


def test_first_post_skips_an_unchecked_post_linked_earlier():
    unlock = perks.check(FIRST_POST, Facts(BP, posts=(UNCHECKED_1M, GLOW_POST)))
    assert (unlock.clip_id, unlock.post_id) == ("c_ana1", 11)


def test_views_skip_an_unchecked_post_even_with_tiktoks_numbers():
    unverified_tiktok = Post(id=16, clip_id="c_ana6", views=1_000_000, stats_source="tiktok")
    assert perks.check(TEN_K_VIEWS, Facts(BP, posts=(unverified_tiktok,))) is None
    unlock = perks.check(TEN_K_VIEWS, Facts(BP, posts=(UNCHECKED_1M, unverified_tiktok, SIMULATED_10K)))
    assert (unlock.post_id, unlock.demo) == (13, True)


def test_an_unchecked_post_does_not_block_the_other_rules():
    facts = Facts(BP, posts=(UNCHECKED_1M,), picks=("c1",), crew_edits=("c2",),
                  edits=(Edit("c3", "n1"), Edit("c4", "n2"), Edit("c5", "n3")))
    for p in (STAFF_PICK, CREW_EDIT, THREE_NIGHTS):
        assert perks.check(p, facts) is not None


def test_a_verified_post_counts_without_the_page_check():
    assert not VERIFIED_10K.checked
    assert perks.check(FIRST_POST, Facts(BP, posts=(VERIFIED_10K,))).post_id == 12
    assert perks.check(TEN_K_VIEWS, Facts(BP, posts=(VERIFIED_10K,))).demo is False


def test_a_checked_post_made_without_glow_still_never_counts():
    assert WITHOUT_GLOW_1M.checked and WITHOUT_GLOW_1M.verified and not WITHOUT_GLOW_1M.counts


def test_only_the_perks_festival_counts():
    galaxia = Facts("galaxia", posts=(VERIFIED_10K,), picks=("c1",), crew_edits=("c2",),
                    edits=(Edit("c1", "n1"), Edit("c2", "n2"), Edit("c3", "n3")))
    for p in (FIRST_POST, STAFF_PICK, CREW_EDIT, THREE_NIGHTS, TEN_K_VIEWS):
        assert perks.check(p, galaxia) is None
    assert perks.progress(THREE_NIGHTS, galaxia)["current"] == 0
    assert perks.progress(TEN_K_VIEWS, galaxia)["current"] == 0
    assert {u.perk_id for u in perks.newly_unlocked(galaxia)} == {
        "galaxia-badge", "galaxia-priority", "galaxia-picked", "galaxia-crew", "galaxia-charge", "galaxia-fastlane",
        "galaxia-merch"}                                                       # not the 50k early-bird, and no bp-*


# --- DEMO unlocks ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("post", [
    SIMULATED_10K,                                                                         # simulated stats
    Post(id=30, clip_id="c_v", verified=True, views=10_000, stats_source="simulated"),     # verified, simulated stats
    Post(id=31, clip_id="c_v", checked=True, views=10_000, stats_source="tiktok"),         # TikTok's, not verified
    Post(id=32, clip_id="c_v", verified=True, views=10_000, stats_source=None),            # source not known
])
def test_views_glow_cannot_trust_unlock_as_demo(post):
    unlock = perks.check(TEN_K_VIEWS, Facts(BP, posts=(post,)))
    assert unlock.demo is True and unlock.post_id == post.id


def test_a_trusted_post_wins_over_an_earlier_simulated_one():
    unlock = perks.check(TEN_K_VIEWS, Facts(BP, posts=(SIMULATED_10K, VERIFIED_10K)))
    assert (unlock.post_id, unlock.demo) == (12, False)


@pytest.mark.parametrize("rule", [{"type": "first_post"}, {"type": "staff_pick"}, {"type": "crew_edit"},
                                  {"type": "nights", "nights": 1}, {"type": "views_at_least", "views": 10}])
@pytest.mark.parametrize("kind", ["festival", "digital"])
def test_a_placeholder_perk_is_always_demo(rule, kind):
    facts = Facts(BP, posts=(VERIFIED_10K,), picks=("c1",), crew_edits=("c2",), edits=(Edit("c3", "n1"),))
    assert perks.check(perk(rule, kind=kind, placeholder=True), facts).demo is True
    assert perks.check(perk(rule, kind=kind, placeholder=False), facts).demo is False


def test_linking_a_first_post_unlocks_the_badge_the_lane_and_a_demo_charge():
    unlocks = perks.newly_unlocked(Facts(BP, posts=(GLOW_POST,)))
    assert [(u.perk_id, u.clip_id, u.post_id, u.demo) for u in unlocks] == [
        ("bp-badge", "c_ana1", 11, False), ("bp-priority", "c_ana1", 11, False), ("bp-charge", "c_ana1", 11, True)]


def test_a_simulated_views_threshold_unlocks_the_early_bird_as_demo():
    viral = Post(id=40, clip_id="c_ana4", checked=True, views=60_000, stats_source="simulated")
    earlybird = [u for u in perks.newly_unlocked(Facts(BP, posts=(viral,))) if u.perk_id == "bp-earlybird"]
    assert [(u.post_id, u.demo) for u in earlybird] == [(40, True)]


def test_a_staff_approval_unlocks_the_staff_pick_perks():
    unlocks = perks.newly_unlocked(Facts(BP, picks=("c_ana2",)))
    assert [(u.perk_id, u.clip_id, u.demo) for u in unlocks] == [("bp-picked", "c_ana2", False),
                                                                 ("bp-fastlane", "c_ana2", True)]


# --- never twice, never taken back ----------------------------------------------------------------------------------

def test_a_perk_the_fan_has_never_unlocks_again():
    facts = Facts(BP, posts=(GLOW_POST,))
    first = perks.newly_unlocked(facts)
    have = [u.perk_id for u in first]
    assert perks.newly_unlocked(facts, already=have) == []
    later = Facts(BP, posts=(GLOW_POST,), picks=("c_ana1",))
    assert [u.perk_id for u in perks.newly_unlocked(later, already=have)] == ["bp-picked", "bp-fastlane"]


def test_nothing_is_taken_back_when_the_facts_go_away():
    """A staff pick later rejected, or a post unlinked: the facts no longer meet the rule, and nothing says "lock"."""
    assert perks.newly_unlocked(Facts(BP), already=["bp-picked", "bp-badge"]) == []


def test_newly_unlocked_takes_any_catalogue_in_its_order():
    catalogue = [TEN_K_VIEWS, perk({"type": "first_post"}, perk_id="bp-first"), perk({"type": "staff_pick"},
                                                                                       perk_id="bp-pick")]
    unlocks = perks.newly_unlocked(Facts(BP, posts=(VERIFIED_10K,)), catalogue)
    assert [u.perk_id for u in unlocks] == ["bp-test", "bp-first"]


# --- progress of locked perks ---------------------------------------------------------------------------------------

def test_progress_counts_nights():
    edits = (Edit("c1", "n1"), Edit("c2", "n1"), Edit("c3", "n2"))
    assert perks.progress(THREE_NIGHTS, Facts(BP, edits=edits)) == {"current": 2, "target": 3, "unit": "nights"}
    assert perks.progress(THREE_NIGHTS, Facts(BP)) == {"current": 0, "target": 3, "unit": "nights"}


def test_progress_counts_the_best_glow_posts_views():
    posts = (Post(1, "c1", checked=True, views=4_200, stats_source="simulated"),
             Post(2, "c2", verified=True, views=800, stats_source="tiktok"), Post(3, "c3", checked=True),
             WITHOUT_GLOW_1M, UNCHECKED_1M)
    assert perks.progress(TEN_K_VIEWS, Facts(BP, posts=posts)) == {"current": 4_200, "target": 10_000,
                                                                   "unit": "views"}
    assert perks.progress(TEN_K_VIEWS, Facts(BP, posts=(Post(3, "c3", checked=True),))) == {
        "current": 0, "target": 10_000, "unit": "views"}


def test_progress_never_passes_its_target():
    assert perks.progress(TEN_K_VIEWS, Facts(BP, posts=(VERIFIED_10K,)))["current"] == 10_000
    assert perks.progress(THREE_NIGHTS, Facts(BP, edits=tuple(Edit(f"c{i}", f"n{i}") for i in range(5))))[
        "current"] == 3


@pytest.mark.parametrize("p", [FIRST_POST, STAFF_PICK, CREW_EDIT])
def test_one_step_rules_have_no_progress(p):
    assert perks.progress(p, Facts(BP, posts=(GLOW_POST,), picks=("c1",))) is None


def test_progress_of_the_shipped_perks():
    facts = Facts(BP, posts=(Post(1, "c1", checked=True, views=4_200, stats_source="simulated"),),
                  edits=(Edit("c1", "n1"), Edit("c2", "n2")))
    by_id = perks.by_id()
    assert perks.progress(by_id["bp-merch"], facts) == {"current": 2, "target": 3, "unit": "nights"}
    assert perks.progress(by_id["bp-earlybird"], facts) == {"current": 4_200, "target": 50_000, "unit": "views"}


def test_a_post_with_negative_or_fractional_views_is_refused():
    for views in (-1, 2.5, True, "100"):
        with pytest.raises(ValueError, match="views must be a whole number"):
            Post(1, "c1", views=views)


# --- festival codes -------------------------------------------------------------------------------------------------

def test_a_code_is_8_characters_without_look_alikes():
    for _ in range(500):
        code = perks.new_code()
        assert len(code) == perk_codes.CODE_LENGTH == 8
        assert set(code) <= perk_codes.CODE_CHARS
        assert perk_codes.normalize_code(code.lower()) == code          # staff can type it back (BE-19)


def test_codes_are_random():
    codes = {perks.new_code() for _ in range(2000)}
    assert len(codes) == 2000
    used = set("".join(codes))
    assert used == set(perk_codes.CODE_ALPHABET)                         # every character turns up
    assert not used & set("0O1IL" + string.ascii_lowercase)


def test_only_festival_perks_get_a_code():
    by_id = perks.by_id()
    assert perks.code_for(by_id["bp-badge"]) is None
    assert perks.code_for(by_id["bp-priority"]) is None
    assert len(perks.code_for(by_id["bp-charge"])) == 8
    assert perks.code_for(by_id["bp-charge"]) != perks.code_for(by_id["bp-charge"])


# --- the priority lane: priority first, at least every second job a normal one -------------------------------------

def start_all(priority: list, normal: list, last_lane=None) -> list:
    """The order the worker starts these jobs in when nothing new arrives."""
    priority, normal, started = list(priority), list(normal), []
    while (picked := perks.next_job(priority, normal, last_lane)) is not None:
        job, last_lane = picked
        (priority if last_lane == perks.PRIORITY else normal).remove(job)
        started.append(job)
    return started


def test_the_priority_fan_starts_before_a_normal_job_queued_earlier():
    assert perks.next_job(["p1"], ["n1"]) == ("p1", perks.PRIORITY)
    assert perks.next_job(["p1"], ["n1"], last_lane=perks.NORMAL) == ("p1", perks.PRIORITY)


def test_never_two_priority_jobs_in_a_row_while_a_normal_one_waits():
    assert perks.next_job(["p2"], ["n1"], last_lane=perks.PRIORITY) == ("n1", perks.NORMAL)
    assert start_all(["p1", "p2", "p3", "p4"], ["n1", "n2"]) == ["p1", "n1", "p2", "n2", "p3", "p4"]
    assert start_all(["p1", "p2"], ["n1", "n2", "n3"]) == ["p1", "n1", "p2", "n2", "n3"]
    assert start_all(["p1", "p2"], ["n1"], last_lane=perks.PRIORITY) == ["n1", "p1", "p2"]


def test_one_queue_alone_runs_in_order():
    assert start_all(["p1", "p2", "p3"], []) == ["p1", "p2", "p3"]
    assert start_all([], ["n1", "n2"]) == ["n1", "n2"]
    assert perks.next_job([], []) is None
    assert perks.next_job([], [], last_lane=perks.PRIORITY) is None


def test_no_normal_job_waits_behind_more_than_one_priority_job_over_a_busy_night():
    """Jobs arrive at random in both lanes (mostly priority) while the worker starts one at a time: whenever a normal
    job waits, the worker never starts two priority jobs in a row, and in the end every job has started."""
    rng = random.Random(482363)
    priority, normal, lanes, last_lane, arrived = [], [], [], None, 0
    for _ in range(5000):
        for _ in range(rng.choice((0, 0, 1, 2))):
            (priority if rng.random() < 0.7 else normal).append(arrived)
            arrived += 1
        normal_waits = bool(normal)
        picked = perks.next_job(priority, normal, last_lane)
        if picked is None:
            continue
        job, lane = picked
        if normal_waits and last_lane == perks.PRIORITY:
            assert lane == perks.NORMAL
        (priority if lane == perks.PRIORITY else normal).remove(job)
        lanes.append(lane)
        last_lane = lane
    rest = start_all(priority, normal, last_lane)                        # nothing new arrives: the queues drain
    assert sorted(rest) == sorted(priority + normal) and len(lanes) + len(rest) == arrived
    assert (perks.PRIORITY, perks.PRIORITY) in zip(lanes, lanes[1:])     # back to back when no normal job waited
    assert lanes.count(perks.NORMAL) > 0
