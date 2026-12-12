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
