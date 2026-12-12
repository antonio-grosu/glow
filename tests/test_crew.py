"""CREW: one multi-angle clip from friends' clips, over one friend's own sound.

  plan   every rule on made-up agent results shaped like the synthetic phones (no footage needed): who is in, the
         soundtrack (A9), the window, holds at the soundtrack fan's moments, 2-4 beat shots that take turns, never an
         unusable frame, the EDL contract, HOOK on top
  chain  fan_01 + fan_02 and fan_01 ... fan_04 through orchestrator.run_crew: valid, every glow.verify check passes,
         cuts on the beat grid, fan_01's blocked view never shown (needs footage)
"""
from __future__ import annotations

import json
import random
from pathlib import Path

import numpy as np
import pytest

from glow import edl as E
from glow.agents import crew as CREW
from glow.agents import hook as HOOK
from glow.agents.sent import plan_mix, rank_peaks
from glow.render import sound_runs
from tests.conftest import ROOT, needs_footage

FPS = CREW.FPS
BEAT = 0.4                                         # the synthetic concert: 150 BPM, a beat every 0.4 s from 0
META = {"event": "Beach, Please! 2026 (test mini-event)", "festival": "Beach, Please!", "place": "Costinești"}
# master offset, duration, SENT events (type, start, end, score; clip time), LOOK unusable (start, end, reason; clip time)
# shaped like footage/ground_truth.json
PHONES = {
    "fan_01": (1.0, 24.0, [("speech", 3.0, 6.0, 0.6), ("cheering", 9.0, 11.5, 0.9), ("scream", 9.05, 10.15, 0.86),
                           ("singing", 13.0, 18.6, 0.7), ("cheering", 19.4, 21.9, 0.9), ("scream", 19.45, 20.85, 0.96)],
               [(14.33, 15.0, "blocked")]),
    "fan_02": (3.0, 20.0, [("cheering", 7.0, 9.5, 0.9), ("scream", 7.05, 8.15, 0.76), ("singing", 11.0, 16.6, 0.62),
                           ("cheering", 17.4, 19.9, 0.9), ("scream", 17.45, 18.85, 0.86)], []),
    "fan_03": (12.0, 10.4, [("singing", 2.0, 7.6, 0.42), ("cheering", 8.4, 10.4, 0.9), ("scream", 8.45, 9.85, 0.62)], []),
    "fan_04": (12.0, 10.4, [("singing", 2.0, 7.6, 0.5), ("scream", 8.45, 9.85, 0.7)], []),
}


def music(until: float = 26.0) -> dict:
    return {"bpm": 150.0, "beats": [round(i * BEAT, 4) for i in range(int(until / BEAT) + 1)],
            "drops": [{"t": 10.0, "rise_db": 9.7}, {"t": 20.4, "rise_db": 5.7}]}


def phone(name: str, offset: float, dur: float, events: list, unusable: list, status: str = "ok") -> tuple:
    """(clip info, SYNC, SENT, LOOK) for one made-up phone."""
    ev = [{"type": t, "start": a, "end": b, "score": s} for t, a, b, s in events]
    bins = [{"t": i * 0.5, "energy": 0.5, "speech": 0.0, "cheering": 0.0,
             **{k: max([s for t, a, b, s in events if t == k and a <= i * 0.5 < b], default=0.0) for k in ("scream", "singing")}}
            for i in range(int(dur * 2))]
    clip = {"path": f"footage/fans/{name}.mp4", "duration_s": dur}
    sync = {"status": status, "master_offset_s": offset if status != "not_found" else None, "ref_offset_s": offset,
            "clip": clip["path"], "reference": "footage/official/stage_cam.mp4", "artist": "Yeat", "song": "Talk",
            "sections": [{"name": "chorus", "from_s": 14.0, "to_s": 19.6}]}
    sent = {"clip": clip["path"], "step": 0.5, "bins": bins, "events": ev, "peaks": rank_peaks(ev), "mix_plan": plan_mix(ev),
            "speed_plan": [], "near_stem": f"runs/test/{name}/near.wav"}
    look = {"duration": dur, "unusable": [{"start": a, "end": b, "reason": r} for a, b, r in unusable]}
    return clip, sync, sent, look


def crew(names: list[str], until: float = 26.0, max_duration_s: float = E.PLATFORM_MAX_S, **change) -> dict:
    """CREW.plan on the made-up phones; change={name: {phone() argument: new value}}."""
    rows = []
    for n in names:
        args = dict(zip(("offset", "dur", "events", "unusable"), PHONES[n], strict=True))
        rows.append(phone(n, **{**args, **change.get(n, {})}))
    clips, syncs, sents, looks = (list(x) for x in zip(*rows, strict=True))
    res = CREW.plan(clips, syncs, sents, looks, music(until), META, max_duration_s)
    res["_in"] = {"syncs": syncs, "sents": sents, "looks": looks}
    return res


def segments(res: dict) -> list[dict]:
    """Per segment: source, picture interval in its own file, sound interval (soundtrack clip time)."""
    edl = E.parse(res["edl"])
    out = []
    for s in edl.segments:
        a = E.fan_audio_start(edl, s)
        out.append({"source": s.source, "in": s.in_s, "out": s.out_s, "a": a, "b": a + E.segment_frames(s, FPS) / FPS,
                    "seg": s})
    return out


def on_grid(master: float) -> bool:
    return abs(master - round(master / BEAT) * BEAT) <= 1e-3


def offset_of(res: dict, key: str) -> float:
    return res["edl"]["sources"][key]["master_offset_s"]


CREWS = [["fan_01", "fan_02"], ["fan_01", "fan_02", "fan_03", "fan_04"]]


# ------------------------------------------------------------------ 1-2. who is in, the soundtrack
def test_only_clips_sync_placed_for_sure_are_used():
    res = crew(["fan_01", "fan_02", "fan_03"], fan_02={"status": "unsure"})
    row = next(r for r in res["clips"] if r["clip"].endswith("fan_02.mp4"))
    assert not row["used"] and "SYNC is not sure" in row["why_not"]
    assert "fan:fan_02.mp4" not in res["edl"]["sources"]
    assert {s["source"] for s in segments(res)} == {"fan:fan_01.mp4", "fan:fan_03.mp4"}


@pytest.mark.parametrize("change, says", [
    ({"fan_02": {"status": "not_found"}}, "at least 2 clips that SYNC placed"),
    ({"fan_02": {"offset": 30.0}}, "none of them overlap"),
    ({"fan_02": {"offset": 23.0, "dur": 10.0}}, "overlap for only"),                # 2 s of overlap is not enough
], ids=["one placed", "no overlap", "under 3 s"])
def test_no_crew_edit_says_why_for_every_clip(change, says):
    with pytest.raises(CREW.CrewError) as err:
        crew(["fan_01", "fan_02"], **change)
    assert says in str(err.value)
    assert all(not r["used"] and r["why_not"] for r in err.value.clips)          # every clip says why it is out


def test_the_soundtrack_covers_the_longest_stretch_of_the_overlap():
    # with a friend, in one stretch: fan_02 records 3-22.4 s (19.4 s), fan_03 6-22.4 s, fan_04 12-22.4 s, fan_01 3-8 s
    res = crew(["fan_01", "fan_03", "fan_02", "fan_04"], fan_01={"offset": 1.0, "dur": 7.0, "events": [], "unusable": []},
               fan_03={"offset": 6.0, "dur": 16.4, "events": [], "unusable": []})
    assert res["soundtrack"] == "fan:fan_02.mp4" and res["edl"]["audio"]["source"] == "fan:fan_02.mp4"
    assert "A9" in res["soundtrack_why"] and "19.4 s" in res["soundtrack_why"]


def test_the_soundtrack_is_the_longest_stretch_in_one_piece_not_a_sum():
    """A records 0-30 s with B (0-6 s) and C (24-30 s): 12 s in total but only 6 s in one piece. D and E share 10 s."""
    rows = [phone(n, off, dur, [], []) for n, off, dur in
            (("A", 0.0, 30.0), ("B", 0.0, 6.0), ("C", 24.0, 6.0), ("D", 40.0, 10.0), ("E", 40.0, 10.0))]
    clips, syncs, sents, looks = (list(x) for x in zip(*rows, strict=True))
    res = CREW.plan(clips, syncs, sents, looks, music(60.0), META)
    assert res["soundtrack"] == "fan:D.mp4"                                     # tie with E, no moments: first given
    assert res["window"]["seconds"] == pytest.approx(10.0)


@pytest.mark.parametrize("names", [["fan_01", "fan_02"], ["fan_02", "fan_01"]])
def test_a_tie_goes_to_the_strongest_moment(names):
    res = crew(names)                                                           # both cover all of 3-23 s
    assert res["soundtrack"] == "fan:fan_01.mp4"                                # its scream is the strongest
    assert "tie with fan_02" in res["soundtrack_why"]
    same = {"events": PHONES["fan_02"][2]}                                      # same moments: the first given wins
    assert crew(names, fan_01=same)["soundtrack"] == f"fan:{names[0]}.mp4"


# ------------------------------------------------------------------ 3. the window
@pytest.mark.parametrize("names", CREWS)
def test_the_window_is_the_longest_stretch_with_a_friend_on_the_beat(names):
    res = crew(names)
    w = res["window"]
    assert (w["master_start_s"], w["master_end_s"]) == pytest.approx((3.2, 22.8), abs=1e-3)   # fan_02 records 3-23
    assert on_grid(w["master_start_s"]) and on_grid(w["master_end_s"])


def test_the_window_takes_the_longest_stretch_of_several():
    # fan_01 records 1-25; friends 2-8 s and 12-22.4 s: the window is the longer stretch
    res = crew(["fan_01", "fan_02", "fan_03"], fan_02={"offset": 2.0, "dur": 6.0, "events": [], "unusable": []})
    assert res["soundtrack"] == "fan:fan_01.mp4"
    assert (res["window"]["master_start_s"], res["window"]["master_end_s"]) == pytest.approx((12.0, 22.4), abs=1e-3)


def test_a_long_window_is_capped_with_room_for_the_hook():
    sing = [("singing", 150.0, 156.0, 0.8), ("scream", 160.0, 161.2, 0.9)]
    res = crew(["fan_01", "fan_02"], until=300.0, fan_01={"offset": 0.0, "dur": 290.0, "events": sing, "unusable": []},
               fan_02={"offset": 0.0, "dur": 290.0, "events": [], "unusable": []})
    w = res["window"]
    assert w["seconds"] <= E.PLATFORM_MAX_S - CREW.HOOK_ROOM_S + 1e-9
    assert w["seconds"] >= E.PLATFORM_MAX_S - CREW.HOOK_ROOM_S - BEAT - 1e-9
    assert on_grid(w["master_start_s"]) and on_grid(w["master_end_s"])
    assert w["master_start_s"] <= 150.0 and 161.2 <= w["master_end_s"]          # the emotional part is in


@pytest.mark.parametrize("period, phase", [(0.4, 0.0), (15.125 / 30, 0.0173), (15.125 / 30, 0.1557)],
                         ids=["150 BPM", "119 BPM a", "119 BPM b"])
def test_the_hooked_clip_still_fits_the_longest_short(period, phase):
    """HOOK's last beat may sit a frame after 2 s (119 BPM: 4 beats = 2.017 s, on frame 61): the cap leaves room."""
    a = phone("fan_01", 0.0, 290.0, [("singing", 5.0, 285.0, 0.9), ("scream", 120.0, 121.3, 0.95)], [])
    b = phone("fan_02", 0.0, 290.0, [], [])
    for x in a[2]["bins"]:
        x["energy"] = 1.0                                                       # a loud, singing crowd all along
    clips, syncs, sents, looks = (list(x) for x in zip(a, b, strict=True))
    beats = {"bpm": 60 / period, "beats": [round(phase + i * period, 4) for i in range(int(299 / period))], "drops": []}
    res = CREW.plan(clips, syncs, sents, looks, beats, META)
    h = HOOK.plan(Path(clips[0]["path"]), syncs[0], sents[0], res["hook_input"], META)
    assert h["hook"]
    assert E.compute_metrics(E.parse(h["_edl"]))["duration_s"] <= E.PLATFORM_MAX_S
    assert E.validate(h["_edl"], check_files=False) == []


# ------------------------------------------------------------------ 4-5. the shots
@pytest.mark.parametrize("names", CREWS)
def test_shots_are_whole_beats_and_take_turns(names):
    res = crew(names)
    assert res["notes"] == []                                                   # no rule had to be relaxed
    assert res["angles_used"] == len(names)
    shots = res["shots"]
    for x, y in zip(shots, shots[1:], strict=False):
        assert x["source"] != y["source"]                                       # every cut changes the angle
        assert x["master_out_s"] == y["master_in_s"]                            # no gap, no cut out
    for s in shots:
        assert on_grid(s["master_in_s"]) and on_grid(s["master_out_s"]), s
        n = round((s["master_out_s"] - s["master_in_s"]) / BEAT)
        assert n == s["beats"][1] - s["beats"][0]
        if "held while" in s["reason"]:
            assert 2 <= n and n * BEAT <= CREW.HOLD_MAX_S + 1e-9
        else:
            assert 2 <= n <= 4, s


@pytest.mark.parametrize("names", CREWS)
def test_the_soundtrack_fans_moments_stay_on_their_own_usable_view(names):
    res = crew(names)
    S = res["soundtrack"]
    off = offset_of(res, S)
    blocked = [(a, b) for a, b, _ in PHONES[S[4:-4]][3]]
    for e in res["_in"]["sents"][[r["key"] for r in res["clips"]].index(S)]["events"]:
        if e["type"] not in CREW.HOLD_TYPES:
            continue
        for s in segments(res):
            t0, t1 = max(s["a"], e["start"]), min(s["b"], e["end"])
            if t1 - t0 < 0.05 or not (res["window"]["master_start_s"] <= t0 + off < res["window"]["master_end_s"]):
                continue
            if any(a - BEAT < t1 and t0 < b + BEAT for a, b in blocked):        # the fan's view is blocked: a friend's
                assert s["source"] != S or not any(a < s["out"] and s["in"] < b for a, b in blocked)
            else:
                assert s["source"] == S, (e, s["source"], s["a"], s["b"])
    reasons = [s["reason"] for s in res["shots"] if s["source"] != S]
    assert any("own view is blocked here (LOOK)" in r for r in reasons)


def test_a_moment_right_after_a_held_6_s_is_held_too():
    """Singing through the build-up (13.0-19.0 s), then the scream at the drop (19.0-20.1 s): the singing hold stops at
    6 s, and the scream is a new moment, on the soundtrack fan's own view."""
    res = crew(["fan_01", "fan_02"], fan_01={"events": [("singing", 13.0, 19.0, 0.8), ("scream", 19.0, 20.1, 0.96)],
                                             "unusable": []}, fan_02={"events": [], "unusable": []})
    during = {s["source"] for s in segments(res) if s["a"] < 20.1 - 0.05 and 19.0 + 0.05 < s["b"]}
    assert during == {"fan:fan_01.mp4"}
    holds = [s for s in res["shots"] if "held while" in s["reason"]]
    assert any("scream" in s["reason"] for s in holds)
    assert all(s["master_out_s"] - s["master_in_s"] <= CREW.HOLD_MAX_S + 1e-9 for s in holds)


def test_a_1_beat_moment_is_held_when_the_beats_around_it_are_blocked():
    res = crew(["fan_01", "fan_02"], fan_01={"events": [("scream", 11.8, 12.15, 0.95)],
                                             "unusable": [(11.45, 11.75, "blocked"), (12.25, 12.55, "blocked")]},
               fan_02={"events": [], "unusable": []})
    during = {s["source"] for s in segments(res) if s["a"] < 12.15 and 11.8 < s["b"]}
    assert during == {"fan:fan_01.mp4"}
    _assert_nothing_unusable_shown(res)
    assert E.validate(res["edl"], check_files=False) == []


def test_merged_shots_keep_the_hold_cap_and_say_what_they_are():
    # fan_02 is dark next to fan_01's singing: the rules are relaxed and fan_01's shots run on
    res = crew(["fan_01", "fan_02"], fan_02={"unusable": [(8.0, 15.0, "dark")]})
    assert any("relaxed" in n for n in res["notes"])
    for s in res["shots"]:
        n = s["beats"][1] - s["beats"][0]
        assert f"{n} beats" in s["reason"] and s["reason"].count("beats") == 1, s["reason"]
        assert len(s["reason"]) < 300 and s["reason"].count("held while") <= 1
        if "held while" in s["reason"]:
            assert s["master_out_s"] - s["master_in_s"] <= CREW.HOLD_MAX_S + 1e-9, s


@pytest.mark.parametrize("names", CREWS)
def test_no_unusable_frame_is_ever_shown(names):
    res = crew(names)
    _assert_nothing_unusable_shown(res)


def _assert_nothing_unusable_shown(res: dict) -> None:
    bad = {r["key"]: l["unusable"] for r, l in zip(res["clips"], res["_in"]["looks"], strict=True)}
    for s in segments(res):
        for u in bad[s["source"]]:
            assert s["out"] <= u["start"] + 1e-6 or s["in"] >= u["end"] - 1e-6, (s["source"], s["in"], s["out"], u)


@pytest.mark.parametrize("seed", range(12))
def test_random_unusable_pictures_are_never_shown_and_the_edl_stays_valid(seed):
    rnd = random.Random(seed)
    change = {}
    for n in ("fan_01", "fan_02", "fan_03"):
        offset, dur, events, _ = PHONES[n]
        spans = sorted(rnd.uniform(0, dur - 1) for _ in range(rnd.randint(0, 4)))
        change[n] = {"unusable": [(a, min(dur, a + rnd.uniform(0.2, 3.0)), rnd.choice(["blocked", "dark", "shaky"])) for a in spans]}
    res = crew(["fan_01", "fan_02", "fan_03"], **change)
    _assert_nothing_unusable_shown(res)
    assert E.validate(res["edl"], check_files=False) == []
    for s in res["shots"]:
        assert on_grid(s["master_in_s"]) and on_grid(s["master_out_s"])


def test_only_one_usable_angle_relaxes_the_rules_and_says_so():
    # fan_02's picture is unusable from 5 to 15 s of its clip (master 8-18): only fan_01 can be shown there
    res = crew(["fan_01", "fan_02"], fan_02={"unusable": [(5.0, 15.0, "dark")]})
    assert any("relaxed" in n for n in res["notes"])
    _assert_nothing_unusable_shown(res)
    assert E.validate(res["edl"], check_files=False) == []


@pytest.mark.parametrize("change, says", [
    ({"fan_01": {"unusable": [(0.0, 24.0, "dark")]}, "fan_02": {"unusable": [(0.0, 20.0, "dark")]}}, "no angle has a usable"),
    ({"fan_01": {"unusable": [(0.0, 10.0, "dark"), (10.45, 24.0, "dark")]}, "fan_02": {"unusable": [(0.0, 20.0, "dark")]}},
     "no angle has a usable"),
    ({"fan_01": {"unusable": [(0.0, 10.2, "dark"), (11.0, 24.0, "dark")]},
      "fan_02": {"unusable": [(0.0, 9.0, "dark"), (9.8, 20.0, "dark")]}}, "only 1.6 s"),
    ({"fan_02": {"unusable": [(0.0, 20.0, "shaky")]}}, "make a solo edit (POW)"),
], ids=["nothing usable", "less than a beat", "under 3 s usable", "one usable angle"])
def test_too_little_usable_picture_is_a_crew_error(change, says):
    with pytest.raises(CREW.CrewError) as err:
        crew(["fan_01", "fan_02"], **change)
    assert says in str(err.value)
    assert all(not r["used"] and r["why_not"] for r in err.value.clips)


def test_the_music_is_heard_around_the_soundtrack_only(monkeypatch):
    """A clip placed much later in the night does not widen the music map (finding 10)."""
    import glow.music

    calls = []
    monkeypatch.setattr(glow.music, "music_map", lambda path, a, b, offset_s: calls.append((a, b, offset_s)) or music())
    rows = [phone(n, *PHONES[n]) for n in ("fan_01", "fan_02")] + [phone("late", 3000.0, 20.0, [], [])]
    clips, syncs, sents, looks = (list(x) for x in zip(*rows, strict=True))
    _, cands = CREW.candidates(clips, syncs, sents, looks)
    S, _ = CREW.choose_soundtrack(cands)
    CREW._music(S, syncs)
    assert calls == [(1.0, 25.0, 0.0)]                                          # fan_01's own span, in reference time


def test_a_beat_no_angle_can_show_is_cut_out():
    res = crew(["fan_01", "fan_02"], fan_01={"unusable": [(9.0, 9.5, "dark")]},
               fan_02={"unusable": [(7.0, 7.5, "dark")]})                         # both: master 10.0-10.5
    cut = res["cut_out"]
    assert min(c["master_start_s"] for c in cut) == pytest.approx(10.0) and max(c["master_end_s"] for c in cut) >= 10.5
    assert sum(c["master_end_s"] - c["master_start_s"] for c in cut) == pytest.approx(0.8)     # just those 2 beats
    _assert_nothing_unusable_shown(res)
    assert len(sound_runs(E.parse(res["edl"]))) == 2                            # the sound jumps once, over the cut
    assert E.validate(res["edl"], check_files=False) == []


# ------------------------------------------------------------------ 6. the EDL and crew.json
@pytest.mark.parametrize("names", CREWS)
def test_the_edl_contract(names):
    res = crew(names)
    edl = res["edl"]
    assert E.validate(edl, check_files=False) == []
    assert all(s["kind"] == "fan" and s["sync_status"] == "ok" for s in edl["sources"].values())   # no official camera
    S = res["soundtrack"]
    assert edl["audio"]["source"] == S
    assert edl["audio"]["near_stem"] == res["_in"]["sents"][[r["key"] for r in res["clips"]].index(S)]["near_stem"]
    assert all(s["reason"].strip() for s in edl["segments"])
    m = E.compute_metrics(E.parse(edl))
    assert m["fan_pov_ratio"] == 1.0 and m["duration_s"] == pytest.approx(res["window"]["seconds"], abs=1e-6)
    assert len(sound_runs(E.parse(edl))) == 1                                   # the soundtrack runs on, no jump
    # SENT's mix plan on the sound near the soundtrack's phone: talking down, singing and screams up
    sent = res["_in"]["sents"][[r["key"] for r in res["clips"]].index(S)]
    assert E.apply_mix_plan(edl, sent) == edl
    gain = {t: next(s["seg"].audio.near_gain_db for s in segments(res) if s["a"] <= t < s["b"]) for t in (4.5, 16.0, 20.0)}
    assert gain == {4.5: -8.0, 16.0: 3.0, 20.0: 4.0}


def test_crew_json_shape():
    res = crew(CREWS[1])
    assert set(res["clips"][0]) >= {"clip", "master_offset_s", "usable_s", "used", "why_not"}
    assert all(r["used"] and r["why_not"] is None for r in res["clips"])
    assert set(res["window"]) >= {"master_start_s", "master_end_s"}
    assert set(res["shots"][0]) == {"source", "master_in_s", "master_out_s", "beats", "reason"}
    assert res["angles_used"] == 4
    json.dumps({k: v for k, v in res.items() if k != "_in"})                     # all of it is plain JSON


# ------------------------------------------------------------------ HOOK on the CREW edit
@pytest.mark.parametrize("names", CREWS)
def test_hook_opens_the_crew_edit_with_the_soundtrack_fans_strongest_moment(names):
    res = crew(names)
    i = [r["key"] for r in res["clips"]].index(res["soundtrack"])
    sync, sent = res["_in"]["syncs"][i], res["_in"]["sents"][i]
    h = HOOK.plan(Path(res["clips"][i]["clip"]), sync, sent, res["hook_input"], META)
    assert h["hook"] and h["moment"]["t"] == pytest.approx(19.45) and h["moment"]["kind"] == "scream_drop"
    edl = h["_edl"]
    hook = [s for s in edl["segments"] if s["reason"].startswith("HOOK:")]
    assert all(s["source"] == res["soundtrack"] for s in hook)                  # the soundtrack fan's own view
    assert edl["segments"][len(hook):] == res["edl"]["segments"]                # then the crew edit, unchanged
    assert E.validate(edl, check_files=False) == []
    assert E.compute_metrics(E.parse(edl))["duration_s"] <= E.PLATFORM_MAX_S


# ------------------------------------------------------------------ the whole chain on the synthetic phones
def truth() -> dict:
    return json.loads((ROOT / "footage" / "ground_truth.json").read_text())


@pytest.fixture(scope="module", params=[2, 4], ids=["fan_01+fan_02", "fan_01..fan_04"])
def crew_run(request, tmp_path_factory):
    """orchestrator.run_crew once per crew (render + verify included)."""
    from glow import orchestrator
    from tests.conftest import HAVE_FOOTAGE

    if not HAVE_FOOTAGE:
        pytest.skip("no test footage")

    names = [f"fan_0{i}" for i in range(1, request.param + 1)]
    run_dir = tmp_path_factory.mktemp("crew")
    steps: list[dict] = []
    report = orchestrator.run_crew([ROOT / "footage" / "fans" / f"{n}.mp4" for n in names], run_dir=run_dir,
                                   on_step=steps.append, log=lambda *_: None)
    return names, report, run_dir, steps


@needs_footage
def test_crew_end_to_end_passes_every_check(crew_run):
    names, report, run_dir, steps = crew_run
    assert report["problems"] == []
    assert report["ok"], [c for c in report["checks"] if not c["ok"]]
    assert [s["step"] for s in steps if s["state"] == "done"] == ["constant_fps", "sync", "sent", "crew", "hook", "plan", "render", "verify"]
    assert any(line.startswith("HOOK: ") and "first" in line for line in report["lines"])
    crew_json = json.loads((run_dir / "crew.json").read_text())
    assert crew_json["angles_used"] >= min(3, len(names)) and all(r["used"] for r in crew_json["clips"])
    assert (run_dir / "crew.png").exists() and (run_dir / "final.mp4").exists()


@needs_footage
def test_crew_cuts_fall_on_the_beat_grid(crew_run):
    _, report, run_dir, _ = crew_run
    edl = E.parse(E.load(run_dir / "edit.edl.json"))
    off = truth()["fans"][Path(edl.sources[edl.audio.source].path).stem]["master_offset_s"]
    starts = [0] + [i for i in range(1, len(edl.segments)) if not E.picture_runs_on(edl.segments[i - 1], edl.segments[i])]
    assert len(starts) >= 6
    for i in starts:
        master = E.fan_audio_start(edl, edl.segments[i]) + off
        err = abs(master - round(master / BEAT) * BEAT)
        assert err <= 1 / FPS, (i, master, err)


@needs_footage
def test_fan_01s_blocked_view_is_never_shown(crew_run):
    _, _, run_dir, _ = crew_run
    vis = truth()["look"]["fan_01"]["blocked_visible"][0]
    edl = E.load(run_dir / "edit.edl.json")
    shown = [s for s in edl["segments"] if s["source"] == "fan:fan_01.mp4"]
    assert shown
    for s in shown:
        assert s["out_s"] <= vis[0] + 1 / FPS or s["in_s"] >= vis[1] - 1 / FPS, ("blocked picture shown", s)


@needs_footage
def test_crew_sources_are_placed_where_the_truth_says(crew_run):
    _, _, run_dir, _ = crew_run
    edl = E.load(run_dir / "edit.edl.json")
    fans = truth()["fans"]
    for src in edl["sources"].values():
        assert src["kind"] == "fan"
        assert abs(src["master_offset_s"] - fans[Path(src["path"]).stem]["master_offset_s"]) <= 0.001
    assert np.isclose(E.compute_metrics(E.parse(edl))["fan_pov_ratio"], 1.0)
