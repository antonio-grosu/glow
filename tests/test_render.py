"""The renderer, checked by glow.verify against the source files; and the checks themselves, proven to catch errors."""
import copy
import json

import pytest

from glow import edl as E
from glow.media import decode_frames
from glow.render import InvalidEDL, render
from glow.verify import verify
from tests import fan_render_plan
from tests.conftest import needs_footage


def failed(report: dict) -> list[str]:
    return [f"{c['name']}: {c['detail']}" for c in report["checks"] if not c["ok"]]


@needs_footage
def test_demo_render_passes_every_check(demo_render):
    edl, video, report = demo_render
    assert report["metrics"]["duration_s"] == 17.4
    result = verify(edl, video)
    assert failed(result) == []
    assert (video.parent / "contact_sheet.jpg").exists()
    assert (video.parent / "render.json").exists()


@needs_footage
def test_layouts_slow_motion_and_gain(tmp_path):
    """fill + letterbox + slow motion + a -6 dB segment (e.g. nearby chatter turned down) in one small edit."""
    fan = {"path": "footage/fans/fan_01.mp4", "kind": "fan", "master_offset_s": 1.0}
    drone = {"path": "footage/official/drone.mp4", "kind": "official", "master_offset_s": 0.0}
    edl = {
        "version": 1,
        "sources": {"fan:fan_01.mp4": fan, "official:drone.mp4": drone},
        "audio": {"source": "fan:fan_01.mp4"},
        "segments": [
            {"source": "fan:fan_01.mp4", "in_s": 2.0, "out_s": 3.5, "reason": "fan, full screen"},
            {"source": "official:drone.mp4", "in_s": 4.0, "out_s": 5.0, "layout": "letterbox", "reason": "drone, POV letterbox"},
            {"source": "fan:fan_01.mp4", "in_s": 10.0, "out_s": 11.0, "speed": 0.5, "reason": "slow motion at the drop",
             "audio": {"gain_db": -6}},
        ],
        "overlays": [{"type": "text", "text": "Test: lower caption, ăâîșț", "start_s": 0, "end_s": 1.5, "position": "lower"}],
    }
    assert E.validate(edl) == []
    out = tmp_path / "final.mp4"
    report = render(edl, out)
    assert report["metrics"] == {"duration_s": 4.5, "fan_pov_ratio": 0.778, "fan_s": 3.5, "official_s": 1.0, "cuts": 2}
    result = verify(edl, out)
    assert failed(result) == []
    # the -6 dB segment really is 6 dB quieter than the others, relative to the source
    levels = {r["segment"]: r["level_db"] for r in result["sound"]}
    assert abs((levels[1] - levels[3]) - 6.0) <= 1.0
    # letterbox: black bands above and below the 16:9 drone picture, picture in the middle
    frame = decode_frames(out, "scale=108:192", 108, 192, start=2.0, dur=1 / 30)[0]
    assert frame[:30].mean() < 3 and frame[-30:].mean() < 3 and frame[80:110].mean() > 10
    # and the check catches a renderer that ignored that -6 dB: the same clip against an EDL that asks for 0 dB there
    # must fail, and an EDL asking for -6 dB on another segment too
    for i, gain in ((2, 0.0), (0, -6.0)):
        wrong = json.loads(json.dumps(edl))
        wrong["segments"][i].setdefault("audio", {})["gain_db"] = gain
        assert any(f.startswith("segment gains") for f in failed(verify(wrong, out))), (i, gain)


def test_render_refuses_an_invalid_edl(demo_edl, tmp_path):
    demo_edl["audio"]["source"] = "official:drone.mp4"
    with pytest.raises(InvalidEDL) as e:
        render(demo_edl, tmp_path / "x.mp4")
    assert any("soundtrack must be the fan" in p for p in e.value.problems)
    assert not (tmp_path / "x.mp4").exists()


# ---------------------------------------------------------------- the checks must catch real mistakes
@needs_footage
def test_verify_catches_a_cut_one_frame_off(demo_render):
    edl, video, _ = demo_render
    wrong = copy.deepcopy(edl)
    s = wrong["segments"][3]  # pretend the EDL asked for one frame later than what was rendered
    s["in_s"] = round(s["in_s"] + 1 / 30, 4)
    s["out_s"] = round(s["out_s"] + 1 / 30, 4)
    result = verify(wrong, video)
    # the picture is one frame early, and so is the fan sound under it (33 ms): both must be flagged
    assert sorted(c["name"] for c in result["checks"] if not c["ok"]) == ["picture in place", "sound in place"]
    rows = [r for r in result["picture"] if r["segment"] == 4]
    assert rows and all(r["best_offset"] == -1 and not r["ok"] for r in rows)
    assert all(r["ok"] for r in result["picture"] if r["segment"] != 4)
    lag = next(r["lag_ms"] for r in result["sound"] if r["segment"] == 4)
    assert abs(abs(lag) - 1000 / 30) < 1


@needs_footage
def test_verify_catches_sound_50ms_off(demo_render):
    edl, video, _ = demo_render
    wrong = copy.deepcopy(edl)
    wrong["sources"]["fan:fan_01.mp4"]["master_offset_s"] += 0.05  # a SYNC error of 50 ms
    result = verify(wrong, video)
    sound = next(c for c in result["checks"] if c["name"] == "sound in place")
    assert not sound["ok"]
    lags = {r["segment"]: r["lag_ms"] for r in result["sound"]}
    official = [i + 1 for i, s in enumerate(edl["segments"]) if s["source"].startswith("official")]
    assert all(abs(abs(lags[i]) - 50) < 1 for i in official)


# ---------------------------------------------------------------- official highlights (BE-25)
def test_official_highlight_renders_and_passes_every_check(tmp_path):
    """Stand-in cameras (tests/official_cases.py): the stage camera's own sound under a drone and a behind-the-artist
    shot, both letterboxed; every glow.verify check passes against that camera's recording. The drone and behind
    cameras have their own sound (not the concert) and other master offsets than the stage camera, so a renderer that
    took a segment's own camera's sound, or ignored the offsets, would fail here."""
    from tests import official_cases

    edl = official_cases.highlight(official_cases.build())
    assert E.validate(edl) == []
    out = tmp_path / "final.mp4"
    report = render(edl, out)
    assert report["purpose"] == "official_highlight"
    assert report["metrics"] == {"duration_s": 4.0, "fan_pov_ratio": 0.0, "fan_s": 0.0, "official_s": 4.0, "cuts": 3}
    result = verify(edl, out)
    assert failed(result) == [] and result["purpose"] == "official_highlight"
    assert len(result["sound"]) == 4 and all(abs(r["lag_ms"]) <= 1.0 for r in result["sound"])
    # the drone shot at 1.6-2.4 s is letterboxed: black above (left of the logo) and below, picture in the middle
    frame = decode_frames(out, "scale=108:192", 108, 192, start=2.0, dur=1 / 30)[0]
    assert frame[:30, :50].mean() < 3 and frame[-30:].mean() < 3 and frame[80:110].mean() > 10

    # and verify really checks against the camera's sound: an EDL that puts that camera 50 ms later on the concert
    # timeline must fail, on the two shots from the other cameras (their sound comes from another moment)
    wrong = copy.deepcopy(edl)
    wrong["sources"]["official:stage_cam.mp4"]["master_offset_s"] += 0.05
    result = verify(wrong, out)
    assert [c["name"] for c in result["checks"] if not c["ok"]] == ["sound in place"]
    lags = {r["segment"]: r["lag_ms"] for r in result["sound"]}
    assert all(abs(abs(lags[i]) - 50) < 1 for i in (2, 4)) and all(abs(lags[i]) <= 1 for i in (1, 3))


def test_render_refuses_a_fan_source_in_an_official_highlight(tmp_path):
    from tests import official_cases

    edl = official_cases.highlight(official_cases.build())
    edl["sources"]["fan:fan_01.mp4"] = {"path": "footage/fans/fan_01.mp4", "kind": "fan", "master_offset_s": 1.0}
    with pytest.raises(InvalidEDL) as e:
        render(edl, tmp_path / "x.mp4")
    assert any("an official highlight is made only from the festival's official cameras" in p for p in e.value.problems)
    assert not (tmp_path / "x.mp4").exists()


@needs_footage
def test_official_drop_demo_passes_every_check(tmp_path):
    edl = E.load(E.ROOT / "demo" / "official_drop.edl.json")
    out = tmp_path / "final.mp4"
    report = render(edl, out)
    assert report["metrics"]["duration_s"] == 8.0 and report["metrics"]["fan_pov_ratio"] == 0.0
    assert failed(verify(edl, out)) == []


# ---------------------------------------------------------------- fan edits unchanged (272567)
def test_fan_edits_render_exactly_as_before_the_official_highlight_fixes(monkeypatch):
    """Every ffmpeg command (loudness passes and the render) and the render plan of two fan edits (the demo EDL, with
    and without SENT's near sound) are those captured before the official-highlight fixes (tests/fan_render_plan.py):
    a change meant for official highlights (e.g. reading a long camera's sound from near the moment) must never
    reach a fan edit (the demo)."""
    golden = json.loads(fan_render_plan.GOLDEN.read_text())
    assert json.loads(json.dumps(fan_render_plan.capture(monkeypatch), ensure_ascii=False)) == golden

