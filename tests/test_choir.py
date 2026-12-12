"""CHOIR: one beat montage from many phones at the same part of the concert, over one phone's continuous sound.

Three layers: the rules on synthetic inputs (no media), a stand-in end to end on short clips built from the synthetic
concert sound over test-pattern pictures (tests/choir_cases.py), and the 6 test phones (needs footage).
"""
from __future__ import annotations

import json
import math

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


def phone(name: str, start: float, end: float, *, status: str = "ok", singing=(CHORUS,), speech=(), unusable=(),
          noisy: bool = False, floor: float = -10.0, near: bool = False) -> tuple:
    """One phone as the agents would describe it: (clip, SYNC, SENT, LOOK); all times given in master seconds."""
    ev = [{"type": "singing", "start": a - start, "end": b - start, "score": 0.8} for a, b in singing]
    ev += [{"type": "speech", "start": a - start, "end": b - start, "score": 0.8} for a, b in speech]
    sent = {"clip": f"footage/fans/{name}.mp4", "events": ev, "noisy": noisy, "near_floor_db": floor, "mix_plan": [],
            "peaks": [{"type": "singing", "t": a - start, "end": b - start, "strength": 0.6} for a, b in singing]}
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


def test_a_part_with_no_beat_heard_is_a_clear_error():
    err = failure(six(), music={"bpm": None, "beats": [], "drops": []})
    assert "no beat heard" in str(err)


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
    assert "0.1 s of talking" in res["soundtrack_why"]


def test_soundtrack_ties_go_to_a_clean_recording_then_the_lowest_floor_then_the_first_given():
    assert plan(six(fan_01={"noisy": True}, fan_02={"noisy": True}))["soundtrack"] == "fan:fan_03.mp4"
    res = plan(six(fan_05={"floor": -14.0}))
    assert res["soundtrack"] == "fan:fan_05.mp4" and "cleanest" in res["soundtrack_why"]
    assert plan(six())["soundtrack"] == "fan:fan_01.mp4"                      # all equal: the first given


# ------------------------------------------------------------------ 4. the montage
def test_one_shot_per_beat_on_the_grid():
    res = plan(six())
    spans = master_spans(res)
    assert len(spans) == res["part"]["beats"] == 14
    for _, a, b in spans:
        assert abs(a / BEAT - round(a / BEAT)) * BEAT <= 1 / FPS and b - a == pytest.approx(BEAT, abs=1e-6)
    assert all(x[2] == pytest.approx(y[1], abs=1e-6) for x, y in zip(spans, spans[1:], strict=False))


def test_never_the_same_phone_twice_in_a_row_and_the_first_beat_avoids_the_soundtrack():
    res = plan(six())
    keys = [s["source"] for s in res["shots"]]
    assert all(a != b for a, b in zip(keys, keys[1:], strict=False))
    assert keys[0] != res["soundtrack"]                                         # HOOK opens with the soundtrack's view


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
    res = plan(six())
    shown: dict[str, int] = {}
    for s in res["shots"]:
        others = [shown.get(f"fan:{f}.mp4", 0) for f in FANS if f"fan:{f}.mp4" != s["source"]]
        assert shown.get(s["source"], 0) <= min(others) + 1                     # never two turns ahead of anyone
        shown[s["source"]] = shown.get(s["source"], 0) + 1


def test_never_a_frame_look_marks_unusable():
    blocked = (15.4, 15.933)                                                    # fan_01's blocked view, master seconds
    res = plan(six())
    for src, a, b in master_spans(res):
        if src == "fan:fan_01.mp4":
            assert b <= math.floor(blocked[0] * FPS) / FPS + 1e-6 or a >= math.ceil(blocked[1] * FPS) / FPS - 1e-6
    hidden = [s for s in res["shots"] if "fan_01 blocked" in s["reason"]]
    assert hidden and all(s["source"] != "fan:fan_01.mp4" for s in hidden)
    row = next(r for r in res["clips"] if r["key"] == "fan:fan_01.mp4")
    assert row["usable_s"] == pytest.approx(5.6 - (blocked[1] - blocked[0]), abs=0.01)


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
    i = next(i for i, r in enumerate(res["clips"]) if r["key"] == res["soundtrack"])
    clip, sync, _, _ = phones[i]
    sync = {**sync, "artist": "Yeat", "song": "Talk", "sections": [{"name": "chorus", "from_s": 14.0, "to_s": 19.6}]}
    hooked = HOOK.plan(clip["path"], sync, res["hook_sent"], res["hook_input"], META)
    assert hooked["hook"] is not None
    edl = hooked["_edl"]
    assert edl["segments"][0]["source"] == res["soundtrack"] and edl["segments"][0]["reason"].startswith("HOOK:")
    assert E.validate(edl, check_files=False) == []
    assert E.compute_metrics(E.parse(edl))["duration_s"] <= 6.0


# ------------------------------------------------------------------ no CHOIR clip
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


# ------------------------------------------------------------------ stand-in end to end (no footage needed)
@pytest.fixture(scope="module")
def standin(tmp_path_factory):
    """STAND-IN, not the test footage: short clips cut from the synthetic concert sound over test-pattern pictures
    (tests/choir_cases.py), run through orchestrator.run_choir with render."""
    from glow import orchestrator
    from tests import choir_cases

    case = choir_cases.build()
    run_dir = tmp_path_factory.mktemp("choir_standin")
    report = orchestrator.run_choir(case["phones"], {"section": "chorus"}, run_dir=run_dir,
                                    metadata_path=case["metadata"], log=lambda line: None)
    return case, run_dir, report, json.loads((run_dir / "choir.json").read_text())


def test_standin_end_to_end_every_check_passes(standin):
    _, _, report, _ = standin
    assert report["problems"] == []
    assert report["ok"], [c for c in report["checks"] if not c["ok"]]


def test_standin_phones_left_out_say_why(standin):
    case, _, _, choir = standin
    rows = {r["clip"].split("/")[-1]: r for r in choir["clips"]}
    assert "SYNC" in rows["unrelated.mp4"]["why_not"]
    assert "not the whole part" in rows["late.mp4"]["why_not"]
    assert {k for k, r in rows.items() if r["used"]} == {f"{p}.mp4" for p in case["usable"]}
    assert choir["phones_used"] == len(case["usable"])


def test_standin_blocked_view_never_shown_and_cuts_on_the_true_beat(standin):
    case, run_dir, _, choir = standin
    edl = json.loads((run_dir / "edit.edl.json").read_text())
    a, b = case["blocked_clip_s"]
    for s in edl["segments"]:
        if s["source"] == case["blocked_key"]:
            assert s["out_s"] <= a + 1e-6 or s["in_s"] >= b - 1e-6, s
    for src, t in cuts(edl):
        assert abs(t - round(t / BEAT) * BEAT) <= 1 / FPS, (src, t, "the true beat grid")
    assert choir["_edl"]["segments"] and (run_dir / "choir.png").exists()


def test_standin_soundtrack_is_one_recording(standin):
    _, run_dir, _, _ = standin
    edl = E.parse(json.loads((run_dir / "edit.edl.json").read_text()))
    montage = [s for s in edl.segments if s.reason.startswith("CHOIR")]
    runs = sound_runs(edl)
    assert len(runs) == 1 + any(s.reason.startswith("HOOK:") for s in edl.segments)    # the hook, then one piece
    assert runs[-1]["segments"][-1][0] == len(edl.segments) - 1 and len(runs[-1]["segments"]) >= len(montage)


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
    runs = sound_runs(parsed)
    assert len(runs) == 1 + any(s.reason.startswith("HOOK:") for s in parsed.segments)
    assert all(edl["sources"][k]["kind"] == "fan" for k in edl["sources"])
