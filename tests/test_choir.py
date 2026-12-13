"""CHOIR: one beat montage from many phones at the same part of the concert, over one phone's continuous sound.

Three layers: the rules on synthetic inputs (no media), a stand-in end to end on short clips built from the synthetic
concert sound over test-pattern pictures (tests/choir_cases.py), and the 6 test phones (needs footage).
"""
from __future__ import annotations

import json
import math
import random
import re
import sys

import pytest

from glow import edl as E
from glow.agents import choir as CHOIR
from glow.agents import hook as HOOK
from glow.render import sound_runs
from tests.conftest import FANS, ROOT, needs_footage

FPS = CHOIR.FPS
BEAT = 0.4                                     # 150 BPM, as the synthetic concert
CHORUS = (14.0, 19.6)
META = {"event": "Beach, Please! 2026 (test)", "festival": "Beach, Please!", "place": "Costinești",
        "sets": [{"artist": "Yeat", "song": "Talk", "master_start_s": 0.0, "master_end_s": 26.0, "bpm": 150,
                  "drop_s": 10.0, "chorus_s": list(CHORUS), "break_s": [19.6, 20.4], "drop2_s": 20.4, "outro_s": 24.0}]}
MUSIC = {"bpm": 150, "beats": [round(k * BEAT, 4) for k in range(66)], "drops": [{"t": 10.0}, {"t": 20.4}]}


def phone(name: str, start: float, end: float, *, status: str = "ok", singing=(CHORUS,), speech=(), scream=(),
          unusable=(), noisy: bool = False, floor: float = -10.0, near: bool = False) -> tuple:
    """One phone as the agents would describe it: (clip, SYNC, SENT, LOOK); all times given in master seconds."""
    ev = [{"type": "singing", "start": a - start, "end": b - start, "score": 0.8} for a, b in singing]
    ev += [{"type": "speech", "start": a - start, "end": b - start, "score": 0.8} for a, b in speech]
    ev += [{"type": "scream", "start": a - start, "end": b - start, "score": 0.9} for a, b in scream]
    peaks = [{"type": "scream", "t": a - start, "end": b - start, "strength": 1.0} for a, b in scream]   # strongest
    peaks += [{"type": "singing", "t": a - start, "end": b - start, "strength": 0.6} for a, b in singing]
    sent = {"clip": f"footage/fans/{name}.mp4", "events": ev, "noisy": noisy, "near_floor_db": floor, "mix_plan": [],
            "peaks": peaks}
    if near:
        sent["near_stem"] = f"runs/test/{name}/near.wav"
        sent["mix_plan"] = [{"start": a - start, "end": b - start, "near_gain_db": 3.0, "reason": "singing"} for a, b in singing]
    sync = {"clip": f"footage/fans/{name}.mp4", "status": status,
            "master_offset_s": None if status == "not_found" else start, "sections": []}
    look = {"duration": end - start,
            "unusable": [{"start": a - start, "end": b - start, "reason": "blocked"} for a, b in unusable]}
    return {"path": ROOT / "footage" / "fans" / f"{name}.mp4", "duration_s": end - start}, sync, sent, look


def six(**over) -> list[tuple]:
    """Like the 6 test phones: fan_01 1-25 s with a blocked view in the chorus, fan_02 3-23 s, the others 12-22.4 s."""
    spans = {"fan_01": (1.0, 25.0), "fan_02": (3.0, 23.0), **{f: (12.0, 22.4) for f in FANS[2:]}}
    extra = {"fan_01": {"unusable": [(15.4, 15.933)], "speech": [(4.0, 7.0)]}}
    return [phone(f, *spans[f], **{**extra.get(f, {}), **over.get(f, {})}) for f in FANS]


def plan(phones: list[tuple], part=None, music=MUSIC, **kw) -> dict:
    clips, syncs, sents, looks = (list(x) for x in zip(*phones, strict=True))
    return CHOIR.plan(clips, syncs, sents, looks, music, part or {"section": "chorus"}, META, **kw)


def row(res: dict, name: str) -> dict:
    return next(r for r in res["clips"] if r["key"] == f"fan:{name}.mp4")


def hook_on(res: dict, phones: list[tuple]) -> dict:
    """HOOK on a CHOIR plan, as orchestrator.run_choir runs it: the soundtrack phone, SYNC sure of the chorus of Talk."""
    i = next(i for i, r in enumerate(res["clips"]) if r["key"] == res["soundtrack"])
    clip, sync, _, _ = phones[i]
    sync = {**sync, "artist": "Yeat", "song": "Talk", "sections": [{"name": "chorus", "from_s": 14.0, "to_s": 19.6}]}
    return HOOK.plan(clip["path"], sync, res["hook_sent"], res["hook_input"], META)


def master_spans(res: dict) -> list[tuple[str, float, float]]:
    """(source, master start, master end) of every segment of the EDL."""
    edl = res["edl"]
    return [(s["source"], edl["sources"][s["source"]]["master_offset_s"] + s["in_s"],
             edl["sources"][s["source"]]["master_offset_s"] + s["out_s"]) for s in edl["segments"]]


def cuts(edl: dict) -> list[tuple[str, float]]:
    """(source, master second) where the picture changes: not where a shot is only split (e.g. HOOK's at a gain change)."""
    parsed = E.parse(edl)
    return [(s.source, parsed.sources[s.source].master_offset_s + s.in_s) for i, s in enumerate(parsed.segments)
            if i == 0 or not E.picture_runs_on(parsed.segments[i - 1], s)]


def failure(phones: list[tuple], **kw) -> CHOIR.ChoirError:
    with pytest.raises(CHOIR.ChoirError) as err:
        plan(phones, **kw)
    rows = err.value.clips
    assert len(rows) == len(phones)
    assert all(isinstance(r["why_not"], str) and r["why_not"] for r in rows), rows      # never why_not: null
    return err.value


# ------------------------------------------------------------------ 1. the part
def test_the_part_from_a_section_of_the_metadata():
    p = CHOIR.find_part({"section": "chorus"}, META)
    assert (p["from_s"], p["to_s"], p["artist"], p["song"]) == (14.0, 19.6, "Yeat", "Talk")


def test_the_part_from_times_gives_the_same_clip():
    by_section, by_time = plan(six()), plan(six(), {"from_s": 14.0, "to_s": 19.6})
    assert by_section["shots"] == by_time["shots"]
    assert by_time["part"]["section"] is None and by_time["part"]["master_start_s"] == 14.0


def test_the_edges_move_to_the_nearest_beat():
    music = {**MUSIC, "beats": [round(k * BEAT + 0.013, 4) for k in range(66)]}
    res = plan(six(), {"from_s": 13.9, "to_s": 19.75}, music=music)
    assert res["part"]["master_start_s"] == pytest.approx(14.013, abs=1 / FPS)
    assert res["part"]["master_end_s"] == pytest.approx(19.613, abs=1 / FPS)
    assert res["part"]["beats"] == 14


def test_with_several_songs_the_one_the_phones_record():
    meta = {**META, "sets": [*META["sets"], {**META["sets"][0], "song": "Other", "master_start_s": 26.0, "master_end_s": 52.0,
                                              "drop_s": 36.0, "chorus_s": [40.0, 45.6], "break_s": [45.6, 46.4],
                                              "drop2_s": 46.4, "outro_s": 50.0}]}
    assert CHOIR.find_part({"section": "chorus"}, meta, [(12.0, 22.4), (3.0, 23.0)])["song"] == "Talk"
    assert CHOIR.find_part({"section": "chorus"}, meta, [(30.0, 50.0)])["song"] == "Other"
    assert CHOIR.find_part({"section": "chorus", "song": "Other"}, meta, [(12.0, 22.4)])["from_s"] == 40.0


def test_a_section_not_in_the_metadata_is_a_clear_error():
    err = failure(six(), part={"section": "bridge"})
    assert "no section 'bridge'" in str(err) and "chorus" in str(err)
    assert all("the part was not found" in r["why_not"] for r in err.clips)
    assert plan(six(), {"section": "chorus", "song": "Talk"})["part"]["song"] == "Talk"
    assert "of the song 'Nope'" in str(failure(six(), part={"section": "chorus", "song": "Nope"}))


def test_a_part_with_no_beat_heard_is_a_clear_error():
    err = failure(six(), music={"bpm": None, "beats": [], "drops": []})
    assert "no beat heard" in str(err)


def test_a_maximum_too_short_for_hook_and_one_beat_is_a_choir_error():
    for max_s in (2.0, 2.4):                                                    # review 6: was an IndexError at 2.0 s
        assert "less than one beat" in str(failure(six(), max_duration_s=max_s))


def test_a_part_longer_than_a_short_is_cut_on_the_beat():
    res = plan(six(), {"from_s": 12.0, "to_s": 22.4}, max_duration_s=6.0)
    assert res["part"]["seconds"] == pytest.approx(3.6) and res["part"]["master_start_s"] == 12.0
    assert res["part"]["seconds"] <= 6.0 - CHOIR.HOOK_ROOM_S
    assert any("cut on the beat" in n for n in res["notes"])


# ------------------------------------------------------------------ 2-3. who is in, the soundtrack
def test_phones_not_placed_or_not_recording_the_part_are_left_out_with_why():
    ph = six() + [phone("unsure", 12.0, 22.4, status="unsure"), phone("lost", 12.0, 22.4, status="not_found"),
                  phone("late", 16.0, 22.4), phone("early", 2.0, 15.0)]
    rows = {r["clip"].split("/")[-1]: r for r in plan(ph)["clips"]}
    assert "not sure" in rows["unsure.mp4"]["why_not"] and rows["unsure.mp4"]["covers_part"] is None
    assert "did not find" in rows["lost.mp4"]["why_not"]
    for name in ("late.mp4", "early.mp4"):
        assert rows[name]["covers_part"] is False and "not the whole part" in rows[name]["why_not"]
        assert not rows[name]["used"]
    for f in FANS:
        assert rows[f"{f}.mp4"]["used"] and rows[f"{f}.mp4"]["why_not"] is None and rows[f"{f}.mp4"]["covers_part"]


def test_every_row_is_used_or_says_why_not():
    ph = six() + [phone("late", 16.0, 22.4), phone("unsure", 12.0, 22.4, status="unsure")]
    for r in plan(ph)["clips"]:
        assert r["used"] != bool(r["why_not"]), r
        assert set(r) >= {"clip", "master_offset_s", "covers_part", "usable_s", "singing_s", "used", "shots",
                          "seconds_on_screen", "why_not"}


def test_the_soundtrack_is_the_phone_with_the_least_talking():
    res = plan(six(fan_03={"speech": [(15.0, 16.0)]}, fan_04={"speech": [(17.0, 17.5)]},
                   fan_05={"speech": [(14.0, 14.2)]}, fan_06={"speech": [(18.0, 18.3)]},
                   fan_01={"speech": [(14.5, 14.9)]}, fan_02={"speech": [(19.0, 19.1)]}))
    assert res["soundtrack"] == "fan:fan_02.mp4"
    assert res["edl"]["audio"]["source"] == "fan:fan_02.mp4"
    assert "0.1 s of talking" in res["soundtrack_why"] and "the least (next: fan_05, 0.2 s)" in res["soundtrack_why"]


def test_a_noisy_recording_never_wins_the_soundtrack_over_clean_phones():
    # review 1: SENT labels no talking on a noisy recording, so its 0 s must not beat clean phones that talk a little
    res = plan(six(fan_01={"noisy": True, "floor": 6.0}, **{f: {"speech": [(15.0, 15.1)]} for f in FANS[1:]}))
    assert res["soundtrack"] == "fan:fan_02.mp4" and res["edl"]["audio"]["source"] == "fan:fan_02.mp4"
    two = plan([phone("loud", 12.0, 22.4, noisy=True, floor=6.0), phone("chat", 12.0, 22.4, speech=[(15.0, 15.1)])])
    assert two["soundtrack"] == "fan:chat.mp4" and "loud is noisy" in two["soundtrack_why"]
    every = plan([phone("loud", 12.0, 22.4, noisy=True, floor=8.0), phone("louder", 12.0, 22.4, noisy=True, floor=6.0)])
    assert every["soundtrack"] == "fan:louder.mp4" and "every recording is noisy" in every["soundtrack_why"]


def test_soundtrack_ties_go_to_the_lowest_floor_then_the_first_given_and_the_reason_names_what_decided():
    res = plan(six(fan_05={"floor": -14.0}))
    assert res["soundtrack"] == "fan:fan_05.mp4" and "cleanest" in res["soundtrack_why"]
    res = plan(six())
    assert res["soundtrack"] == "fan:fan_01.mp4" and "tie with fan_02, won by the order" in res["soundtrack_why"]
    # review 8: against the runner-up (clean fan_02), the floor decided, not "a recording SENT could clean"
    res = plan([phone("fan_01", 12.0, 22.4, noisy=True), phone("fan_02", 12.0, 22.4, floor=-9.0),
                phone("fan_03", 12.0, 22.4, floor=-14.0)])
    assert res["soundtrack"] == "fan:fan_03.mp4"
    assert "tie with fan_02, won by the cleanest recording (near-sound floor -14.0 dB vs -9.0 dB)" in res["soundtrack_why"]
    assert "noisy" not in res["soundtrack_why"]


def test_a_phone_that_records_the_whole_part_is_in_even_if_the_beat_is_heard_a_little_early():
    # review 2: the beat heard 13 ms early (13.987 s), a phone from exactly the chorus start (14.0 s)
    music = {**MUSIC, "beats": [round(k * BEAT - 0.013, 4) for k in range(1, 66)]}
    res = plan([phone("fan_a", 14.0, 19.7), phone("fan_b", 12.0, 22.4)], music=music)
    assert row(res, "fan_a")["covers_part"] and row(res, "fan_a")["used"] and row(res, "fan_a")["shots"] > 0
    assert (res["part"]["from_s"], res["part"]["to_s"]) == CHORUS
    assert res["part"]["master_start_s"] == pytest.approx(14.0, abs=1 / FPS)   # 13.987 s is the 14.0 s frame
    assert E.validate(res["edl"], check_files=False) == []
    # one set of edges: a phone that misses the part is told the part's own edges
    res = plan([phone("fan_a", 14.0, 19.7), phone("fan_b", 12.0, 22.4), phone("late", 14.05, 22.4)], music=music)
    assert row(res, "late")["why_not"] == "it records 14.05-22.40 s of the concert, not the whole part (14.00-19.60 s)"


def test_a_phone_that_misses_the_first_beat_by_a_frame_just_does_not_show_it():
    music = {**MUSIC, "beats": [round(k * BEAT - 0.04, 4) for k in range(1, 66)]}  # 13.96 s: a frame before fan_a
    res = plan([phone("fan_b", 12.0, 22.4), phone("fan_a", 14.0, 19.7)], music=music)
    assert res["soundtrack"] == "fan:fan_b.mp4" and res["part"]["master_start_s"] < 14.0
    assert res["shots"][0]["source"] == "fan:fan_b.mp4" and row(res, "fan_a")["used"]
    for src, a, _ in master_spans(res):
        assert src != "fan:fan_a.mp4" or a >= 14.0 - 1e-6
    assert E.validate(res["edl"], check_files=False) == []


# ------------------------------------------------------------------ 4. the montage
def test_one_shot_per_beat_on_the_grid():
    res = plan(six())
    spans = master_spans(res)
    assert len(spans) == res["part"]["beats"] == 14
    for _, a, b in spans:
        assert abs(a / BEAT - round(a / BEAT)) * BEAT <= 1 / FPS and b - a == pytest.approx(BEAT, abs=1e-6)
    assert all(x[2] == pytest.approx(y[1], abs=1e-6) for x, y in zip(spans, spans[1:], strict=False))


def test_never_the_same_phone_twice_in_a_row_and_the_first_beat_avoids_the_soundtrack_if_hook_opens_with_it():
    res = plan(six(fan_02={"floor": -14.0}))
    keys = [s["source"] for s in res["shots"]]
    assert all(a != b for a, b in zip(keys, keys[1:], strict=False))
    assert HOOK.choose_moment(res["hook_sent"], res["hook_input"])[0] is not None
    assert keys[0] != res["soundtrack"] == "fan:fan_02.mp4"                     # HOOK opens with the soundtrack's view
    # review 8: HOOK cannot open with fan_01 (its view is blocked in the chorus's first bar) or with a fan who does
    # not sing: beat 1 is then free for the soundtrack phone like any other
    for res in (plan(six()), plan(six(**{f: {"singing": ()} for f in FANS}))):
        assert HOOK.choose_moment(res["hook_sent"], res["hook_input"])[0] is None
        assert res["shots"][0]["source"] == res["soundtrack"] == "fan:fan_01.mp4"


def test_every_usable_phone_appears_and_takes_turns():
    res = plan(six())
    assert res["phones_used"] == 6 and {s["source"] for s in res["shots"]} == {f"fan:{f}.mp4" for f in FANS}
    counts = [r["shots"] for r in res["clips"]]
    assert max(counts) - min(counts) <= 1                                       # 14 beats over 6 phones: 2 or 3 each
    assert sum(r["seconds_on_screen"] for r in res["clips"]) == pytest.approx(res["part"]["seconds"], abs=1e-6)


def test_phones_whose_fan_sings_go_first_after_every_phone_had_a_turn():
    quiet = {"singing": [(14.0, 15.6)]}                                         # stop singing after the first bar
    res = plan(six(fan_04=quiet, fan_05=quiet, fan_06=quiet))
    first = [s["source"] for s in res["shots"][:6]]
    assert len(set(first)) == 6                                                 # first turns: every phone
    later = [s for s in res["shots"][6:] if s["master_in_s"] >= 15.6]
    singers = {"fan:fan_01.mp4", "fan:fan_02.mp4", "fan:fan_03.mp4"}
    assert later and all(s["source"] in singers for s in later)
    assert all("sings" in s["reason"] for s in later)


def test_the_least_shown_phone_first_among_singers():
    quiet = {"singing": [(14.0, 15.6)]}                                         # fan_04-06 stop singing after a bar
    res = plan(six(fan_01={"unusable": []}, fan_04=quiet, fan_05=quiet, fan_06=quiet))
    singers = [f"fan:{f}.mp4" for f in FANS[:3]]
    shown = {f"fan:{f}.mp4": 0 for f in FANS}
    prev, preferred = None, 0
    for s in res["shots"]:
        if all(shown.values()) and s["master_in_s"] >= 15.6:                    # after the first turns, only 01-03 sing
            free = [k for k in singers if k != prev]
            assert s["source"] in free and shown[s["source"]] == min(shown[k] for k in free), s
            preferred += shown[s["source"]] > min(shown.values())               # a singer over a phone shown less
        shown[s["source"]] += s["beats"]
        prev = s["source"]
    assert preferred > 0


def test_never_a_frame_look_marks_unusable():
    blocked = (15.4, 15.933)                                                    # fan_01's blocked view, master seconds
    res = plan(six())
    hidden = [s for s in res["shots"] if "fan_01 blocked" in s["reason"]]
    assert hidden and all(s["source"] != "fan:fan_01.mp4" for s in hidden)
    assert row(res, "fan_01")["usable_s"] == pytest.approx(5.6 - (blocked[1] - blocked[0]), abs=0.01)


def test_never_a_frame_look_marks_unusable_with_phones_at_sub_frame_offsets():
    """Phones a fraction of a frame apart, LOOK's edges on their own frames (to the ms, as LOOK writes them): the frames
    the renderer shows (the one nearest in_s, then the next ones) never include a frame LOOK marks unusable."""
    rng = random.Random(22)
    checked = 0
    for _ in range(60):
        phones = []
        for k in range(rng.randint(2, 6)):
            start = round(12.0 + rng.uniform(-0.5, 0.5), 4)
            ph = phone(f"p{k}", start, start + 10.4)
            for _ in range(rng.randint(0, 2)):
                f0 = rng.randint(math.floor((14.0 - start) * FPS), math.ceil((19.6 - start) * FPS))
                ph[3]["unusable"].append({"start": round(f0 / FPS, 3), "end": round((f0 + rng.randint(1, 20)) / FPS, 3),
                                          "reason": "blocked"})
            phones.append(ph)
        try:
            res = plan(phones)
        except CHOIR.ChoirError:
            continue
        bad = {f"fan:p{k}.mp4": ph[3]["unusable"] for k, ph in enumerate(phones)}
        for seg in E.parse(res["edl"]).segments:
            first = round(seg.in_s * FPS)
            for f in range(first, first + E.segment_frames(seg, FPS)):
                assert not any(u["start"] <= round(f / FPS, 3) < u["end"] for u in bad[seg.source]), (seg, f)
        checked += 1
    assert checked >= 40


def test_only_one_phone_can_show_a_beat_its_shot_runs_on():
    # beats 15.6-16.4: every phone but fan_03 is blocked; fan_03 shows both beats as one shot, never a cut to itself
    res = plan(six(**{f: {"unusable": [(15.6, 16.4)]} for f in FANS if f != "fan_03"}))
    edl = E.parse(res["edl"])
    run_on = [s for s in res["shots"] if s["beats"] > 1]
    assert [s["source"] for s in run_on] == ["fan:fan_03.mp4"] and run_on[0]["master_in_s"] <= 15.6 + 1e-6
    assert all(not E.picture_runs_on(a, b) for a, b in zip(edl.segments, edl.segments[1:], strict=False))


def test_beats_no_phone_can_show_are_left_out_and_the_sound_stays_in_one_piece():
    res = plan(six(**{f: {"unusable": [(18.4, 18.8)]} for f in FANS}))
    assert res["part"]["master_end_s"] <= 18.4 + 1 / FPS or res["part"]["master_start_s"] >= 18.8 - 1 / FPS
    assert any("kept" in n for n in res["notes"])
    assert len(sound_runs(E.parse(res["edl"]))) == 1


# ------------------------------------------------------------------ the EDL
def test_the_edl_is_valid_all_fan_one_continuous_soundtrack():
    res = plan(six())
    edl = res["edl"]
    assert E.validate(edl, check_files=False) == []
    assert all(s["kind"] == "fan" and s["sync_status"] == "ok" for s in edl["sources"].values())
    assert edl["audio"]["source"] == res["soundtrack"]
    assert all(s["reason"].startswith("CHOIR ") for s in edl["segments"])
    assert len(sound_runs(E.parse(edl))) == 1                                   # the soundtrack runs on at every cut
    assert E.compute_metrics(E.parse(edl))["fan_pov_ratio"] == 1.0
    assert [o["type"] for o in edl["overlays"]] == ["logo"]


def test_the_soundtracks_mix_plan_is_applied():
    res = plan(six(fan_02={"near": True}, fan_01={"speech": [(19.2, 19.6)]}))   # fan_02: the least talking (tie -> 1st)
    edl = res["edl"]
    assert res["soundtrack"] == "fan:fan_02.mp4" and edl["audio"]["near_stem"] == "runs/test/fan_02/near.wav"
    assert all(s["audio"]["near_gain_db"] == 3.0 for s in edl["segments"])     # fan_02 sings the whole chorus: +3 dB


def test_hook_on_the_choir_edit_opens_with_the_soundtrack_and_stays_within_the_maximum():
    phones = six(fan_02={"near": True}, fan_01={"speech": [(12.4, 12.8)]})          # fan_02: the soundtrack
    res = plan(phones, {"from_s": 12.0, "to_s": 22.4}, max_duration_s=6.0)        # cut to 3.6 s; HOOK adds <= 2.03 s
    hooked = hook_on(res, phones)
    assert hooked["hook"] is not None
    edl = hooked["_edl"]
    assert edl["segments"][0]["source"] == res["soundtrack"] and edl["segments"][0]["reason"].startswith("HOOK:")
    assert E.validate(edl, check_files=False) == []
    assert E.compute_metrics(E.parse(edl))["duration_s"] <= 6.0


def test_hook_opens_only_with_a_moment_that_is_in_the_part():
    # review 3: the soundtrack fan (fan_02) screams 12.0-14.05 s, 50 ms into the chorus, then sings through it
    phones = six(fan_02={"floor": -14.0, "scream": [(12.0, 14.05)]})
    res = plan(phones)
    assert res["soundtrack"] == "fan:fan_02.mp4" and [p["type"] for p in res["hook_sent"]["peaks"]] == ["singing"]
    assert hook_on(res, phones)["moment"]["kind"] == "singing_chorus"           # was "scream": "POV: ... tu țipi"
    # a scream that started before the chorus and goes on 2.5 s into it is on screen for the whole hook: kept,
    # weighed by the share inside (2.5 of its 3 s), still above the singing (0.6)
    phones = six(fan_02={"floor": -14.0, "scream": [(13.5, 16.5)]})
    res = plan(phones)
    top = res["hook_sent"]["peaks"][0]
    assert (top["type"], top["t"]) == ("scream", 11.0) and top["strength"] == pytest.approx(2.5 / 3, abs=1e-3)
    assert hook_on(res, phones)["moment"]["kind"] == "scream"


def test_credits_count_the_final_clip_with_hooks_opening():
    phones = six(fan_02={"floor": -14.0})
    res = plan(phones)
    montage = {r["key"]: dict(r) for r in res["clips"]}
    hooked = hook_on(res, phones)
    assert hooked["hook"] is not None
    final = [dict(r) for r in res["clips"]]
    used = CHOIR.credit(final, hooked["_edl"], res["soundtrack"])
    s = next(r for r in final if r["soundtrack"])
    assert s["key"] == "fan:fan_02.mp4" and s["shots"] == montage[s["key"]]["shots"] + 1      # + HOOK's opening
    assert s["seconds_on_screen"] == pytest.approx(montage[s["key"]]["seconds_on_screen"] + hooked["hook"]["seconds"])
    duration = E.compute_metrics(E.parse(hooked["_edl"]))["duration_s"]
    assert sum(r["seconds_on_screen"] for r in final) == pytest.approx(duration, abs=1e-6)
    assert used == sum(r["used"] for r in final) == 6


def test_the_soundtrack_phone_is_credited_for_its_sound_even_if_never_on_screen():
    # review 4: 3 beats, the soundtrack fan does not sing, so HOOK has no moment and singers take the beats
    res = plan(six(fan_02={"floor": -14.0, "singing": ()}), {"from_s": 14.0, "to_s": 15.2})
    s = row(res, "fan_02")
    assert res["soundtrack"] == "fan:fan_02.mp4" and s["soundtrack"] and s["used"] and s["why_not"] is None
    assert (s["shots"], s["seconds_on_screen"]) == (0, 0.0)
    assert res["phones_used"] == sum(r["used"] for r in res["clips"]) == 4


def test_the_sent_line_counts_only_placed_phones():
    _, syncs, sents, _ = zip(*six(), phone("lost", 12.0, 22.4, status="not_found"), strict=True)
    assert CHOIR.sent_summary(list(sents), list(syncs)) == "SENT: the fan sings on 6/6 placed phones"


# ------------------------------------------------------------------ no CHOIR clip
def test_fewer_than_2_phones_placed_says_so_not_no_beat():
    # review 5: with no phone placed run() hears no beat; the error must still name the true reason
    err = failure([phone(f, 12.0, 22.4, status="unsure") for f in FANS[:3]] + [phone("x", 12.0, 22.4, status="not_found")],
                  music={"bpm": None, "beats": [], "drops": []})
    assert "SYNC placed" in str(err) and "beat" not in str(err)

def test_fewer_than_2_phones_recording_the_part():
    err = failure([phone("fan_03", 12.0, 22.4), phone("late", 16.0, 22.4), phone("x", 12.0, 22.4, status="unsure")])
    assert "at least 2" in str(err)
    assert "no other phone" in err.clips[0]["why_not"]


def test_fewer_than_2_usable_phones():
    err = failure([phone("fan_03", 12.0, 22.4), phone("fan_04", 12.0, 22.4, unusable=[(12.0, 22.4)])])
    assert "only 1 phone" in str(err)
    assert "unusable" in err.clips[1]["why_not"] and "only phone" in err.clips[0]["why_not"]


def test_no_usable_picture_at_any_beat_is_a_choir_error_not_a_pydantic_error():
    err = failure([phone(f, 12.0, 22.4, unusable=[(12.0, 22.4)]) for f in FANS[2:]])
    assert "no phone has a usable picture" in str(err)


def test_no_phone_recording_the_part():
    err = failure([phone("a", 0.0, 10.0), phone("b", 20.0, 26.0)])
    assert all("not the whole part" in r["why_not"] for r in err.clips)


# ------------------------------------------------------------------ the CLI
def test_the_cli_asks_for_a_section_of_a_song_or_times_and_prints_every_phones_reason(monkeypatch, tmp_path, capsys):
    from glow import orchestrator

    asked = []

    def no_clip(clips, part, **kw):
        asked.append(part)
        raise CHOIR.ChoirError("CHOIR needs at least 2 phones", [{"clip": "a.mp4", "why_not": "SYNC did not find it"}])

    monkeypatch.setattr(orchestrator, "run_choir", no_clip)
    for args, part in ((["--section", "chorus", "--song", "Talk"], {"section": "chorus", "song": "Talk"}),
                       (["--from", "14", "--to", "19.6"], {"from_s": 14.0, "to_s": 19.6})):
        monkeypatch.setattr(sys, "argv", ["choir", "a.mp4", "b.mp4", *args, "--run", str(tmp_path)])
        with pytest.raises(SystemExit) as out:
            CHOIR.main()
        assert out.value.code == "CHOIR: CHOIR needs at least 2 phones" and asked[-1] == part
    assert "a.mp4: SYNC did not find it" in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["choir", "a.mp4"])
    with pytest.raises(SystemExit) as out:
        CHOIR.main()
    assert out.value.code == 2 and "give --section" in capsys.readouterr().err


# ------------------------------------------------------------------ stand-in end to end (no footage needed)
@pytest.fixture(scope="module")
def standin(tmp_path_factory):
    """STAND-IN, not the test footage: short clips cut from the synthetic concert sound over test-pattern pictures
    (tests/choir_cases.py), run through orchestrator.run_choir with render."""
    from glow import orchestrator
    from tests import choir_cases

    case = choir_cases.build()
    run_dir = tmp_path_factory.mktemp("choir_standin")
    events: list[dict] = []
    report = orchestrator.run_choir(case["phones"], {"section": "chorus"}, run_dir=run_dir, on_step=events.append,
                                    metadata_path=case["metadata"], log=lambda line: None)
    edl = json.loads((run_dir / "edit.edl.json").read_text())
    return {"case": case, "run_dir": run_dir, "report": report, "events": events, "edl": edl,
            "choir": json.loads((run_dir / "choir.json").read_text())}


def test_standin_end_to_end_every_check_passes(standin):
    report = standin["report"]
    assert report["problems"] == []
    assert report["ok"], [c for c in report["checks"] if not c["ok"]]


def test_standin_reports_every_step_the_cache_and_the_uploaded_clips(standin):
    report, steps = standin["report"], ["constant_fps", "sync", "sent", "choir", "hook", "plan", "render", "verify"]
    assert [(e["step"], e["state"]) for e in standin["events"]] == [(s, x) for s in steps for x in ("started", "done")]
    lines = {e["step"]: e["line"] for e in standin["events"] if e["state"] == "done"}
    assert all(lines[s] for s in ("sync", "sent", "choir", "hook"))
    assert report["lines"] == [lines[s] for s in steps if lines[s]]
    assert re.fullmatch(r"SENT: the fan sings on \d/5 placed phones", lines["sent"])     # unrelated is not placed
    assert set(report["cache"]) >= {"hits", "misses", "reused", "seconds_saved", "by_kind"}
    assert report["cache"]["hits"] + report["cache"]["misses"] > 0                     # the reference went through it
    assert report["clips"] == [str(p.relative_to(ROOT)) for p in standin["case"]["phones"]]
    assert report["clip"] in report["clips"] and report["part"]["section"] == "chorus"


def test_standin_phones_left_out_say_why(standin):
    case, choir = standin["case"], standin["choir"]
    rows = {r["clip"].split("/")[-1]: r for r in choir["clips"]}
    assert "SYNC" in rows["unrelated.mp4"]["why_not"]
    assert "not the whole part" in rows["late.mp4"]["why_not"]
    assert {k for k, r in rows.items() if r["used"]} == {f"{p}.mp4" for p in case["usable"]}
    assert choir["phones_used"] == len(case["usable"])


def test_standin_credits_are_counted_on_the_final_clip(standin):
    choir, edl = standin["choir"], standin["edl"]
    assert choir["credits_from"] == "the final clip, HOOK included"
    assert sum(r["seconds_on_screen"] for r in choir["clips"]) == pytest.approx(edl["metrics"]["duration_s"], abs=1e-6)
    sound = next(r for r in choir["clips"] if r["soundtrack"])
    assert sound["key"] == choir["soundtrack"] and sound["shots"] >= 2                 # HOOK's opening + the montage


def test_standin_blocked_view_never_shown_and_cuts_on_the_true_beat(standin):
    case, run_dir, edl = standin["case"], standin["run_dir"], standin["edl"]
    a, b = case["blocked_clip_s"]
    for s in edl["segments"]:
        if s["source"] == case["blocked_key"]:
            assert s["out_s"] <= a + 1e-6 or s["in_s"] >= b - 1e-6, s
    for src, t in cuts(edl):
        assert abs(t - round(t / BEAT) * BEAT) <= 1 / FPS, (src, t, "the true beat grid")
    assert standin["choir"]["_edl"]["segments"] and (run_dir / "choir.png").exists()


def test_standin_soundtrack_is_one_recording(standin):
    edl = E.parse(standin["edl"])
    montage = [s for s in edl.segments if s.reason.startswith("CHOIR")]
    assert edl.segments[0].reason.startswith("HOOK:")                  # the soundtrack fan sings in the chorus
    runs = sound_runs(edl)
    assert len(runs) == 2                                              # HOOK's opening, then the montage in one piece
    assert runs[-1]["segments"][-1][0] == len(edl.segments) - 1 and len(runs[-1]["segments"]) >= len(montage)


def test_standin_no_clip_writes_choir_json_with_every_phones_reason(standin, tmp_path):
    case, clips = standin["case"], sorted((standin["run_dir"] / "clips").iterdir())    # 01_fan_a ... 06_unrelated
    syncs = [json.loads((d / "sync.json").read_text()) for d in clips]
    sents = [json.loads((d / "sent.json").read_text()) for d in clips]
    with pytest.raises(CHOIR.ChoirError):
        CHOIR.run(case["phones"], syncs, sents, {"section": "bridge"}, run_dir=tmp_path, metadata_path=case["metadata"],
                  plot=False)
    out = json.loads((tmp_path / "choir.json").read_text())
    assert out["agent"] == "CHOIR" and "no section 'bridge'" in out["error"]
    assert out["part"]["asked"] == {"section": "bridge"}
    assert len(out["clips"]) == len(case["phones"]) and all(r["why_not"] for r in out["clips"])


# ------------------------------------------------------------------ the 6 test phones (needs footage)
@pytest.fixture(scope="module")
def chorus(tmp_path_factory):
    """orchestrator.run_choir on fan_01 ... fan_06, the chorus of "Talk", rendered and checked once."""
    from glow import orchestrator

    run_dir = tmp_path_factory.mktemp("choir_chorus")
    clips = [ROOT / "footage" / "fans" / f"{f}.mp4" for f in FANS]
    report = orchestrator.run_choir(clips, {"section": "chorus"}, run_dir=run_dir, log=lambda line: None)
    edl = json.loads((run_dir / "edit.edl.json").read_text())
    return report, edl, json.loads((run_dir / "choir.json").read_text())


@needs_footage
def test_footage_the_chorus_validates_and_every_check_passes(chorus):
    report, edl, choir = chorus
    assert report["problems"] == [] and E.validate(edl) == []
    assert report["ok"], [c for c in report["checks"] if not c["ok"]]
    assert choir["part"]["master_start_s"] == pytest.approx(14.0, abs=1 / FPS)
    assert choir["part"]["master_end_s"] == pytest.approx(19.6, abs=1 / FPS)


@needs_footage
def test_footage_cuts_on_the_true_beat_grid(chorus):
    _, edl, _ = chorus
    grid = json.loads((ROOT / "footage" / "ground_truth.json").read_text())["music"]
    period, first = 60.0 / grid["bpm"], grid["first_beat_s"]
    for src, t in cuts(edl):
        assert abs((t - first) - round((t - first) / period) * period) <= 1 / FPS, (src, t)


@needs_footage
def test_footage_all_usable_phones_appear(chorus):
    _, edl, choir = chorus
    assert choir["phones_used"] == 6
    assert {s["source"] for s in edl["segments"] if s["reason"].startswith("CHOIR")} == {f"fan:{f}.mp4" for f in FANS}


@needs_footage
def test_footage_fan_01_blocked_view_is_never_shown(chorus):
    _, edl, _ = chorus
    a, b = json.loads((ROOT / "footage" / "ground_truth.json").read_text())["look"]["fan_01"]["blocked_visible"][0]
    for s in edl["segments"]:
        if s["source"] == "fan:fan_01.mp4":
            assert s["out_s"] <= a + 1e-6 or s["in_s"] >= b - 1e-6, s


@needs_footage
def test_footage_the_soundtrack_is_one_continuous_recording(chorus):
    _, edl, _ = chorus
    parsed = E.parse(edl)
    assert parsed.segments[0].reason.startswith("HOOK:")               # every test fan sings in the chorus
    assert len(sound_runs(parsed)) == 2                                # HOOK's opening, then the montage in one piece
    assert all(edl["sources"][k]["kind"] == "fan" for k in edl["sources"])
