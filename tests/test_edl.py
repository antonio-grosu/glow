"""The EDL validator: the good demo EDL passes, and every kind of broken EDL is rejected with the right message."""
import json

import pytest

from glow import edl as E
from tests.conftest import needs_footage


def problems(edl: dict, check_files: bool = True) -> list[str]:
    return E.validate(edl, check_files=check_files)


def one(edl: dict, expected: str, check_files: bool = True) -> None:
    found = problems(edl, check_files)
    assert any(expected in p for p in found), f"expected a problem containing {expected!r}, got {found}"


def test_demo_edl_is_valid_without_files(demo_edl):
    assert problems(demo_edl, check_files=False) == []


@needs_footage
def test_demo_edl_is_valid_with_files(demo_edl):
    assert problems(demo_edl) == []


def test_metrics_of_demo(demo_edl):
    m = E.compute_metrics(E.parse(demo_edl))
    # 11 segments but 9 cuts: segments 8 and 9 are the same fan shot running on (15.1-18.6, 18.6-19.4)
    assert m == {"duration_s": 17.4, "fan_pov_ratio": 0.81, "fan_s": 14.1, "official_s": 3.3, "cuts": 9}


def test_json_schema_for_the_llm():
    schema = E.EDL.model_json_schema()
    text = json.dumps(schema)
    for word in ("segments", "master_offset_s", "letterbox", "gain_db", "overlays"):
        assert word in text


# ---------------------------------------------------------------- broken EDLs (no files needed)
def test_undeclared_source(demo_edl):
    demo_edl["segments"][1]["source"] = "official:high_cam.mp4"
    one(demo_edl, "segment 2: source 'official:high_cam.mp4' is not declared", check_files=False)


def test_out_before_in(demo_edl):
    demo_edl["segments"][0]["out_s"] = demo_edl["segments"][0]["in_s"] - 1
    one(demo_edl, "segment 1: out_s", check_files=False)


def test_too_short(demo_edl):
    s = demo_edl["segments"][2]
    s["out_s"] = s["in_s"] + 0.2
    one(demo_edl, "segment 3: lasts 0.20 s in the clip; the minimum is 0.3 s", check_files=False)


def test_speed_out_of_range(demo_edl):
    demo_edl["segments"][0]["speed"] = 5
    one(demo_edl, "segment 1: speed 5.0 is outside", check_files=False)


def test_empty_reason(demo_edl):
    demo_edl["segments"][4]["reason"] = "  "
    one(demo_edl, "segment 5: reason is empty", check_files=False)


def test_gain_out_of_range(demo_edl):
    demo_edl["segments"][0]["audio"]["gain_db"] = 10
    one(demo_edl, "segment 1: audio.gain_db 10.0 is outside", check_files=False)


def test_too_long(demo_edl):
    demo_edl["output"]["max_duration_s"] = 10
    one(demo_edl, "longer than max_duration_s", check_files=False)


def test_clips_may_last_up_to_three_minutes(demo_edl):
    """Shorts / Reels: up to 3 minutes (the length comes from the fan's moments; this is only the ceiling)."""
    assert E.Output().max_duration_s == E.PLATFORM_MAX_S == 180
    demo_edl["output"]["max_duration_s"] = 180
    assert problems(demo_edl, check_files=False) == []
    demo_edl["output"]["max_duration_s"] = 181
    one(demo_edl, "max_duration_s must be between 0 and 180", check_files=False)


def test_cuts_count_only_picture_changes(demo_edl):
    """A shot split where only the sound's gain changes (same file, next frame) is not a cut."""
    before = E.compute_metrics(E.parse(demo_edl))["cuts"]
    seg = demo_edl["segments"][1]                     # fan 7.2-9.0
    first, second = dict(seg), dict(seg)
    first["out_s"], second["in_s"] = 8.0, 8.0
    demo_edl["segments"][1:2] = [first, second]
    assert E.compute_metrics(E.parse(demo_edl))["cuts"] == before


def test_fan_pov_below_60_percent(demo_edl):
    # turn three long fan segments into drone shots of the same concert moments
    for i, master_in in ((3, 10.8), (7, 16.1), (10, 21.2)):
        s = demo_edl["segments"][i]
        length = s["out_s"] - s["in_s"]
        s.update(source="official:drone.mp4", in_s=master_in, out_s=round(master_in + length, 2))
    one(demo_edl, "it must be at least 60%", check_files=False)


def test_soundtrack_must_be_the_fan(demo_edl):
    demo_edl["audio"]["source"] = "official:drone.mp4"
    one(demo_edl, "is an official camera: the soundtrack must be the fan's own recording", check_files=False)


def test_fan_was_not_recording(demo_edl):
    # the fan started filming at master 1.0 s: a drone shot at 0.2 s has no fan sound under it
    demo_edl["segments"][2].update(in_s=0.2, out_s=1.0)
    one(demo_edl, "segment 3: the fan was not recording at that moment", check_files=False)


def test_overlay_outside_clip(demo_edl):
    demo_edl["overlays"][1]["end_s"] = 40
    one(demo_edl, "overlay 2: 0.0-40.0 s is outside the clip (0-17.40 s)", check_files=False)


def test_overlay_text_too_long(demo_edl):
    demo_edl["overlays"][0]["text"] = "x" * 120
    one(demo_edl, "overlay 1: text has 120 characters", check_files=False)


def test_horizontal_output(demo_edl):
    demo_edl["output"].update(width=1920, height=1080)
    one(demo_edl, "output: must be vertical", check_files=False)


def test_wrong_type_is_reported_in_plain_words(demo_edl):
    demo_edl["segments"][0]["in_s"] = "abc"
    one(demo_edl, "segment 1: in_s: Input should be a valid number", check_files=False)


def test_unknown_layout(demo_edl):
    demo_edl["segments"][0]["layout"] = "zoom"
    one(demo_edl, "segment 1: layout", check_files=False)


def test_cctv_is_not_a_source_kind(demo_edl):
    demo_edl["sources"]["official:drone.mp4"]["kind"] = "cctv"
    one(demo_edl, "kind", check_files=False)


def test_unknown_field_is_rejected(demo_edl):
    demo_edl["segments"][0]["transition"] = "wipe"
    one(demo_edl, "segment 1: transition: Extra inputs are not permitted", check_files=False)


# ---------------------------------------------------------------- broken EDLs that need the files
@needs_footage
def test_missing_file(demo_edl):
    demo_edl["sources"]["official:drone.mp4"]["path"] = "footage/official/nope.mp4"
    one(demo_edl, "source 'official:drone.mp4': file not found")


@needs_footage
def test_past_end_of_source(demo_edl):
    demo_edl["segments"][10]["out_s"] = 30.0  # fan_01.mp4 is 24 s long
    one(demo_edl, "segment 11: out_s (30.0) is past the end of footage/fans/fan_01.mp4")


@pytest.mark.parametrize("cmd", [["check", "demo/fan_01.edl.json"], ["schema"]])
def test_cli(cmd, capsys, monkeypatch):
    if cmd[0] == "check":
        from tests.conftest import HAVE_FOOTAGE
        if not HAVE_FOOTAGE:
            pytest.skip("no test footage")
    monkeypatch.setattr("sys.argv", ["glow.edl", *cmd])
    E.main()
    out = capsys.readouterr().out
    assert ("OK" in out and "fan_pov_ratio" in out) if cmd[0] == "check" else '"title": "EDL"' in out


# ---------------------------------------------------------------- purpose: fan edit (default) or official highlight
OFFICIAL_EDL = E.ROOT / "demo" / "official_drop.edl.json"


@pytest.fixture
def official_edl() -> dict:
    """A fresh copy of the hand-written official highlight of the first drop (tests may change it)."""
    return json.loads(OFFICIAL_EDL.read_text())


def test_old_edls_without_purpose_are_fan_edits(demo_edl):
    assert "purpose" not in demo_edl
    assert E.parse(demo_edl).purpose == "fan_edit"
    broken = json.loads(json.dumps(demo_edl))
    broken["segments"][0]["speed"] = 5
    explicit = json.loads(json.dumps(broken))
    explicit["purpose"] = "fan_edit"
    assert problems(explicit, check_files=False) == problems(broken, check_files=False) != []


def test_unknown_purpose(demo_edl):
    demo_edl["purpose"] = "festival_ad"
    one(demo_edl, "purpose: Input should be 'fan_edit' or 'official_highlight'", check_files=False)


def test_schema_shows_the_purpose():
    prop = E.EDL.model_json_schema()["properties"]["purpose"]
    assert prop["enum"] == ["fan_edit", "official_highlight"] and prop["default"] == "fan_edit"
    assert "official cameras" in prop["description"]


def test_official_highlight_is_valid_without_files(official_edl):
    assert problems(official_edl, check_files=False) == []
    m = E.compute_metrics(E.parse(official_edl))
    # no fan footage at all, and the 60% rule does not apply
    assert m == {"duration_s": 8.0, "fan_pov_ratio": 0.0, "fan_s": 0.0, "official_s": 8.0, "cuts": 6}


@needs_footage
def test_official_highlight_is_valid_with_files(official_edl):
    assert problems(official_edl) == []


def test_fan_source_refused_in_an_official_highlight(official_edl, demo_edl):
    official_edl["sources"]["fan:fan_01.mp4"] = demo_edl["sources"]["fan:fan_01.mp4"]
    official_edl["segments"][2].update(source="fan:fan_01.mp4", in_s=9.8, out_s=10.6)   # master 10.8-11.6
    one(official_edl, "source 'fan:fan_01.mp4' is a fan clip: an official highlight is made only from the "
                      "festival's official cameras", check_files=False)


def test_official_highlight_sound_is_an_official_camera(official_edl, demo_edl):
    official_edl["sources"]["fan:fan_01.mp4"] = demo_edl["sources"]["fan:fan_01.mp4"]
    official_edl["audio"]["source"] = "fan:fan_01.mp4"
    one(official_edl, "audio.source 'fan:fan_01.mp4' is a fan clip: the sound of an official highlight must be the "
                      "recording of one of the official cameras", check_files=False)


def test_official_highlight_has_no_near_sound(official_edl):
    official_edl["audio"]["near_stem"] = "runs/x/near.wav"
    one(official_edl, "audio.near_stem must be empty in an official highlight", check_files=False)
    del official_edl["audio"]["near_stem"]
    official_edl["segments"][3]["audio"]["near_gain_db"] = 4
    one(official_edl, "segment 4: audio.near_gain_db must be 0 in an official highlight", check_files=False)


def test_official_highlight_gain_is_allowed(official_edl):
    official_edl["segments"][0]["audio"]["gain_db"] = -3
    assert problems(official_edl, check_files=False) == []


def test_the_sound_camera_must_cover_every_moment(official_edl):
    # the stage camera (the sound) started recording at master 10.5 s: the drone shot of the drop at master 10.0 s
    # would have no sound under it
    official_edl["sources"]["official:stage_cam.mp4"]["master_offset_s"] = 10.5
    found = problems(official_edl, check_files=False)
    assert [p.split(":")[0] for p in found] == ["segment 2"], found
    assert "camera 'official:stage_cam.mp4' was not recording at that moment of the concert (its sound is needed at " \
           "-0.50-0.30 s" in found[0]


def test_the_sound_camera_must_have_been_recording_until_the_end():
    """The end side, with files: the stand-in stage camera (the sound, tests/official_cases.py) started recording
    14.5 s earlier on the concert clock, so its recording ends 14.5 s earlier too: the drone shot still has its sound
    (24.5-25.3 s of the file), the behind-the-artist shot does not (26.1-26.9 s, past the end)."""
    from tests import official_cases

    edl = official_cases.highlight(official_cases.build())
    assert problems(edl) == []
    edl["sources"]["official:stage_cam.mp4"]["master_offset_s"] -= 14.5
    found = problems(edl)
    assert [p.split(":")[0] for p in found] == ["segment 4"], found
    assert "camera 'official:stage_cam.mp4' was not recording at that moment of the concert (its sound is needed at " \
           "26.10-26.90 s, its recording is 0-26.0" in found[0], found
    assert problems(edl, check_files=False) == []        # only the file's length can tell


def test_an_official_only_fan_edit_is_still_refused(official_edl):
    del official_edl["purpose"]
    found = problems(official_edl, check_files=False)
    assert any("is an official camera: the soundtrack must be the fan's own recording" in p for p in found), found
    assert any("fan footage is 0% of the clip; it must be at least 60%" in p for p in found), found


@needs_footage
def test_cli_check_of_an_official_highlight(capsys, monkeypatch):
    monkeypatch.setattr("sys.argv", ["glow.edl", "check", "demo/official_drop.edl.json"])
    E.main()
    out = capsys.readouterr().out
    assert "OK  demo/official_drop.edl.json  (official highlight)" in out and '"fan_pov_ratio": 0.0' in out
