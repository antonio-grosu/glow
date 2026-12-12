"""SYNC against the ground truth, on easy and hard cases. It must be exact when it says "ok", and say "unsure" or
"not_found" instead of guessing when it cannot know."""
import json

import pytest

from glow import edl as E
from glow.agents import sync as S
from tests import sync_cases as C
from tests.conftest import needs_footage

pytestmark = needs_footage
MAX_ERR_MS = 1.0


def err_ms(res: dict, expected: float) -> float:
    return abs(res["ref_offset_s"] - expected) * 1000


def assert_exact(res: dict, expected: float) -> None:
    assert res["status"] == "ok", res
    assert err_ms(res, expected) <= MAX_ERR_MS, f"{err_ms(res, expected):.3f} ms off: {res}"


@pytest.mark.parametrize("name", ["fan_01", "fan_02", "fan_03", "fan_04", "fan_05", "fan_06"])
def test_every_phone_is_exact(name):
    res = S.align(C.fan(name), C.REF)
    assert_exact(res, C.truth()[name])
    assert res["confidence"] >= 0.9


def test_three_second_clip():
    path, expected = C.short_clip()
    assert_exact(S.align(path, C.REF), expected)


@pytest.mark.parametrize("name", ["fan_01", "fan_03"])
@pytest.mark.parametrize("snr", [0, -5])
def test_loud_crowd_over_the_music(name, snr):
    path, expected = C.noisy(name, snr)
    assert_exact(S.align(path, C.REF), expected)


@pytest.mark.parametrize("name", ["fan_01", "fan_03"])
def test_extreme_noise(name):
    """Noise 10 dB louder than the whole recording. Found only since places one beat away from the rhythm's
    favourite are also checked (MIN_SEPARATION_S < one beat): the rhythm alone picked a neighbouring beat here."""
    path, expected = C.noisy(name, -10)
    assert_exact(S.align(path, C.REF), expected)


@pytest.mark.parametrize("name", ["fan_01", "fan_03"])
def test_cheap_phone_mic(name):
    path, expected = C.cheap_phone(name)
    assert_exact(S.align(path, C.REF), expected)


def test_repeated_chorus_is_unsure():
    res = S.align(C.fan("fan_03"), C.repeated_chorus_reference())
    assert res["status"] == "unsure"
    assert "matches almost as well" in res["reason"]
    assert res["confidence"] < 0.5


def test_longer_clip_is_unique_even_with_a_repeated_chorus():
    assert_exact(S.align(C.fan("fan_01"), C.repeated_chorus_reference()), C.truth()["fan_01"])


@pytest.mark.parametrize("make", [
    lambda: C.reversed_clip("fan_01"), lambda: C.reversed_clip("fan_03"),
    lambda: C.other_performance("fan_01"), lambda: C.other_performance("fan_03"),
    C.unrelated_noise,
], ids=["fan_01 reversed", "fan_03 reversed", "fan_01 other performance", "fan_03 other performance", "unrelated noise"])
def test_not_from_this_concert(make):
    res = S.align(make(), C.REF)
    assert res["status"] == "not_found", res
    assert res["ref_offset_s"] is None


@pytest.mark.slow
def test_one_hour_reference():
    ref = C.long_reference()
    for name in ("fan_01", "fan_03"):
        res = S.align(C.fan(name), ref)
        assert_exact(res, C.LONG_REF_AT_S + C.truth()[name])
    assert res["seconds"] < 10      # second clip: the reference fingerprint comes from the cache


def test_run_writes_the_agent_output(tmp_path):
    res = S.run(C.fan("fan_03"), run_dir=tmp_path)
    saved = json.loads((tmp_path / "sync.json").read_text())
    assert (tmp_path / "sync.png").stat().st_size > 10_000
    for key in ("status", "master_offset_s", "confidence", "peak_z", "coherence", "ambiguity", "windows_s", "spread_ms",
                "artist", "song", "section", "sections", "set_time", "usable_for_official_cameras"):
        assert key in saved
    assert (saved["song"], saved["section"], saved["set_time"]) == ("Talk", "chorus", "00:12.000")
    assert saved["usable_for_official_cameras"] is True
    assert S.summary(res) == "SYNC: Talk, chorus, 00:12.000 (ok, 0.99)"


def test_sections_of_a_long_clip():
    loc = S.locate(1.0, 24.0, json.loads((C.ROOT / "footage" / "metadata.json").read_text()))
    assert [s["name"] for s in loc["sections"]] == ["build-up", "drop", "chorus", "break", "drop 2", "outro"]
    assert loc["section"] == "build-up"   # the part of the song the clip spends most time in (1-10 s)


def test_sync_result_feeds_the_edl(demo_edl, tmp_path):
    res = S.run(C.fan("fan_01"), run_dir=tmp_path, plot=False)
    demo_edl["sources"]["fan:fan_01.mp4"] = S.edl_source(res, C.fan("fan_01"))
    assert E.validate(demo_edl) == []
    assert abs(demo_edl["sources"]["fan:fan_01.mp4"]["master_offset_s"] - 1.0) <= 0.001
    demo_edl["sources"]["fan:fan_01.mp4"]["sync_status"] = "unsure"
    assert any("SYNC is not sure" in p for p in E.validate(demo_edl))


def test_demo_edit_with_sync_instead_of_the_answer_key(demo_render, tmp_path):
    """SYNC's offset in the demo EDL renders a clip that passes every check and sounds exactly like the clip
    rendered with the answer key (footage/ground_truth.json)."""
    import numpy as np

    from glow.media import decode_audio
    from glow.render import render
    from glow.verify import verify
    from scripts.sync_demo_edl import build

    _, truth_video, _ = demo_render
    edl, _ = build(tmp_path)
    assert edl["sources"]["fan:fan_01.mp4"]["sync_status"] == "ok"
    video = tmp_path / "final.mp4"
    render(edl, video)
    result = verify(edl, video)
    assert [c["name"] for c in result["checks"] if not c["ok"]] == []
    a, b = decode_audio(video), decode_audio(truth_video)
    assert len(a) == len(b) and float(np.abs(a - b).max()) == 0.0
