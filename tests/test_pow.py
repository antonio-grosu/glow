"""POW and its two measurements, against the true answers of the test footage (footage/ground_truth.json: music, look)
and hard cases made with ffmpeg (tests/look_cases.py).

  music  beats on the true grid, drops where they are (glow/music.py)
  look   the blocked view found, nothing on clean phones, dark / blocked / shaky cases found, flashes ignored
  POW    every rule of the edit on all 6 phones, SYNC unsure, the window's length, a render that passes glow.verify
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from glow import edl as E
from glow.agents import pow as POW
from glow.look import frame_shifts, look
from glow.media import decode_frames, probe
from glow.music import music_map
from glow.render import sound_runs
from tests import look_cases as C
from tests.conftest import HAVE_FOOTAGE, ROOT, needs_footage

TRUTH = ROOT / "footage" / "ground_truth.json"
REF = ROOT / "footage" / "official" / "stage_cam.mp4"
FANS = [f"fan_0{i}" for i in range(1, 7)]
FPS = POW.FPS


def truth() -> dict:
    return json.loads(TRUTH.read_text())


def clip(name: str) -> Path:
    return ROOT / "footage" / "fans" / f"{name}.mp4"


def grid_error_ms(times, period: float, first: float = 0.0) -> np.ndarray:
    t = np.asarray(times) - first
    return (t - np.round(t / period) * period) * 1000


def iou(a: tuple[float, float], b: tuple[float, float]) -> float:
    inter = max(0.0, min(a[1], b[1]) - max(a[0], b[0]))
    return inter / (max(a[1], b[1]) - min(a[0], b[0]))


# ------------------------------------------------------------------ music
@needs_footage
@pytest.mark.parametrize("fan", FANS)
def test_beats_heard_from_the_reference(fan):
    f, m = truth()["fans"][fan], truth()["music"]
    period = 60 / m["bpm"]
    r = music_map(REF, f["master_offset_s"], f["master_end_s"])
    assert r["steady"]
    assert abs(np.median(np.diff(r["beats"])) - period) <= 0.005           # not half or double tempo
    err = np.abs(grid_error_ms(r["beats"], period, m["first_beat_s"]))
    assert np.mean(err <= 20) >= 0.95, err                                  # measured: all within 6.4 ms


@needs_footage
@pytest.mark.parametrize("fan", FANS)
def test_beats_heard_from_the_phone_alone(fan):
    """When SYNC is not sure, POW cuts on the beats of the fan's own recording."""
    f, m = truth()["fans"][fan], truth()["music"]
    period = 60 / m["bpm"]
    dur = probe(str(clip(fan)))["duration"]
    r = music_map(clip(fan), 0.0, dur, offset_s=f["master_offset_s"], with_drops=False)
    assert abs(np.median(np.diff(r["beats"])) - period) <= 0.005
    err = np.abs(grid_error_ms(r["beats"], period, m["first_beat_s"]))
    assert np.mean(err <= 30) >= 0.95, err                                  # measured: all within 8 ms


@needs_footage
@pytest.mark.parametrize("fan", FANS)
def test_drops_found_and_none_invented(fan):
    f, m = truth()["fans"][fan], truth()["music"]
    r = music_map(REF, f["master_offset_s"], f["master_end_s"])
    period = 60 / m["bpm"]
    reachable = [d for d in m["drops_s"] if r["beats"][0] + 4 * period <= d <= r["beats"][-1] - 4 * period]
    found = [d["t"] for d in r["drops"]]
    assert len(found) == len(reachable) >= 1, (found, reachable)
    assert all(min(abs(x - d) for x in found) <= period for d in reachable)


# ------------------------------------------------------------------ look
@needs_footage
def test_the_blocked_view_of_fan_01_is_found():
    t = truth()["look"]["fan_01"]
    u = look(clip("fan_01"))["unusable"]
    assert len(u) == 1 and u[0]["reason"] == "blocked", u
    assert iou((u[0]["start"], u[0]["end"]), tuple(t["blocked_visible"][0])) >= 0.7
    a, b = t["blocked"][0]                                                  # and inside the generator's own interval
    assert a - 0.1 <= u[0]["start"] and u[0]["end"] <= b + 0.1


@needs_footage
@pytest.mark.parametrize("fan", FANS[1:])
def test_nothing_unusable_on_the_clean_phones(fan):
    assert look(clip(fan))["unusable"] == []


@needs_footage
def test_phones_shake_more_than_official_cameras_most_at_the_drops():
    fans = {f: look(clip(f)) for f in ("fan_01", "fan_04", "fan_06")}
    officials = [look(ROOT / "footage" / "official" / f"{c}.mp4") for c in ("stage_cam", "drone", "behind")]
    assert min(r["shake_median_pct"] for r in fans.values()) >= 5 * max(r["shake_median_pct"] for r in officials)
    shake = np.array(fans["fan_01"]["per_frame"]["shake_pct"])
    t = np.arange(len(shake)) / FPS + truth()["fans"]["fan_01"]["master_offset_s"]
    drops = (t >= 10.0) & (t < 12.0)
    chorus = (t >= 15.5) & (t < 19.0)
    assert np.median(shake[drops]) >= 5 * np.median(shake[chorus])          # the crowd jumps at the drop
    assert shake.max() < 7.0                                                # ...and that is emotion, not unusable


@needs_footage
@pytest.mark.parametrize("case", ["dark", "blocked", "shaky"])
def test_hard_cases_are_found(case):
    path, expected, *_ = getattr(C, case)()
    u = look(path)["unusable"]
    assert len(u) == 1, u
    a, b, why = expected[0]
    assert u[0]["reason"] == why
    assert iou((u[0]["start"], u[0]["end"]), (a, b)) >= 0.7


@needs_footage
def test_camera_flashes_are_not_unusable():
    path, expected = C.flashes()
    assert look(path)["unusable"] == expected == []


@needs_footage
def test_added_shake_is_measured_at_its_true_size():
    """The shaky case moves the picture by a known sine: LOOK's camera path must show the same amplitude."""
    path, _, known = C.shaky()
    info = probe(str(path))["video"]
    frames = decode_frames(path, "scale=180:320:flags=area", 180, 320).astype(np.float32)
    x = np.cumsum(frame_shifts(frames)[:, 0]) / 180 * 100                  # % of the width
    t = np.arange(len(x)) / info["fps"]
    sel = (t > known["from"] + 0.3) & (t < known["to"] - 0.3)
    w = 2 * np.pi * known["hz_x"] * t[sel]
    basis = np.stack([np.sin(w), np.cos(w), np.ones_like(w), t[sel]], axis=1)
    (a, b, _, _), *_ = np.linalg.lstsq(basis, x[sel], rcond=None)
    amplitude = float(np.hypot(a, b))
    assert abs(amplitude - known["x_pct"]) <= 0.2 * known["x_pct"], (amplitude, known["x_pct"])


# ------------------------------------------------------------------ POW: the window (no footage needed)
def _sent(seconds: float, emotion: tuple[float, float] = (0.0, 1e9), speech: tuple[float, float] = (0, 0)) -> dict:
    bins = [{"t": i * 0.5, "energy": 0.8, "scream": 0.0, "cheering": 0.0,
             "singing": 0.9 if emotion[0] <= i * 0.5 < emotion[1] else 0.0,
             "speech": 1.0 if speech[0] <= i * 0.5 < speech[1] else 0.0} for i in range(int(seconds * 2))]
    return {"step": 0.5, "bins": bins}


def _window(seconds: float, sent: dict) -> tuple[float, float]:
    n = int(seconds * FPS)
    a, b, _ = POW.choose_window(POW.value_per_frame(sent, n), list(range(0, n + 1, 12)), [], 12)
    return a / FPS, b / FPS


def test_the_length_comes_from_the_content():
    assert _window(150, _sent(150)) == (0.0, 150.0)                         # 2.5 minutes of emotion: all of it
    a, b = _window(150, _sent(150, emotion=(30, 90)))                       # emotion only in the middle minute
    assert 28 <= a <= 30.5 and 89.5 <= b <= 92
    a, b = _window(60, _sent(60, speech=(0, 10)))                           # talking at the start: left out
    assert a >= 10 and b == 60


def test_never_longer_than_a_short():
    a, b = _window(240, _sent(240))
    assert b - a == pytest.approx(E.PLATFORM_MAX_S, abs=1 / FPS)


# ------------------------------------------------------------------ POW on the 6 phones
@pytest.fixture(scope="session")
def pow_runs(tmp_path_factory):
    """SYNC + SENT + POW once per phone."""
    if not HAVE_FOOTAGE:
        pytest.skip("no test footage")
    from glow.agents import sent as SENT
    from glow.agents import sync as SYNC

    out = {}
    for fan in FANS:
        d = tmp_path_factory.mktemp(fan)
        sync = SYNC.run(clip(fan), run_dir=d, plot=False)
        sent = SENT.run(clip(fan), sync=sync, run_dir=d, plot=False)
        out[fan] = (sync, sent, POW.run(clip(fan), sync=sync, sent=sent, run_dir=d, plot=False))
    return out


def _segments(res: dict) -> tuple[E.EDL, list[dict]]:
    """The EDL and, per segment, its sound interval in clip time and its picture."""
    edl = E.parse(res["_edl"])
    rows = []
    for s in edl.segments:
        a = E.fan_audio_start(edl, s)
        rows.append({"a": a, "b": a + E.segment_frames(s, FPS) / FPS, "seg": s, "kind": edl.sources[s.source].kind})
    return edl, rows


@needs_footage
@pytest.mark.parametrize("fan", FANS)
def test_the_edit_is_valid_and_the_fan_is_the_spine(pow_runs, fan):
    _, _, res = pow_runs[fan]
    assert res["problems"] == []
    assert res["metrics"]["fan_pov_ratio"] >= E.MIN_FAN_POV
    assert res["metrics"]["duration_s"] <= E.PLATFORM_MAX_S
    edl, _ = _segments(res)
    assert len(sound_runs(edl)) == 1                                        # the fan's sound runs on without a jump


@needs_footage
@pytest.mark.parametrize("fan", FANS)
def test_every_cut_is_on_the_beat(pow_runs, fan):
    sync, _, res = pow_runs[fan]
    edl, rows = _segments(res)
    beats = np.array(music_map(REF, sync["ref_offset_s"], sync["ref_offset_s"] + 30)["beats"]) - sync["ref_offset_s"]
    off = truth()["fans"][fan]["master_offset_s"]
    cuts = [rows[i]["a"] for i in range(1, len(rows)) if not E.picture_runs_on(edl.segments[i - 1], edl.segments[i])]
    if res["window"]["start"] > 0:
        cuts.append(res["window"]["start"])
    for c in cuts:
        assert np.min(np.abs(beats - c)) <= 1 / FPS, (c, "detected beat")
        assert abs(grid_error_ms([c + off], 0.4)[0]) <= 1000 / FPS + 10, (c, "true beat grid")


@needs_footage
@pytest.mark.parametrize("fan", FANS)
def test_the_window_keeps_the_moments_whole(pow_runs, fan):
    _, sent, res = pow_runs[fan]
    a, b = res["window"]["start"], res["window"]["end"]
    tol = POW.PEAK_TOLERANCE_S
    for p in sent["peaks"]:
        inside, outside = a - tol <= p["t"] and p["end"] <= b + tol, p["end"] <= a + tol or p["t"] >= b - tol
        assert inside or outside, (p, a, b)
    top = sent["peaks"][0]
    assert a - tol <= top["t"] and top["end"] <= b + tol
    first = min((p["t"] for p in sent["peaks"] if p["t"] >= a - tol), default=None)
    assert first is None or first - a >= 4 * 0.4 - tol or a <= 0.4 + tol       # a bar of build-up (or the clip's start)


@needs_footage
def test_fan_01_leaves_out_the_talking(pow_runs):
    _, _, res = pow_runs["fan_01"]
    talk = next(e for e in truth()["sent"]["fan_01"]["events"] if e["type"] == "speech")
    assert res["window"]["start"] >= talk["end"]


@needs_footage
def test_fan_01_blocked_view_is_covered_by_the_stage_camera(pow_runs):
    _, _, res = pow_runs["fan_01"]
    vis = truth()["look"]["fan_01"]["blocked_visible"][0]
    _, rows = _segments(res)
    for r in rows:
        if r["kind"] == "fan":
            pic = (r["seg"].in_s, r["seg"].out_s)
            assert pic[1] <= vis[0] + 1 / FPS or pic[0] >= vis[1] - 1 / FPS, ("blocked picture shown", pic)
    cover = [r for r in rows if r["kind"] == "official" and r["a"] < vis[1] and vis[0] < r["b"]]
    assert cover and all("stage_cam" in r["seg"].source for r in cover)
    assert cover[0]["a"] <= vis[0] and cover[-1]["b"] >= vis[1]


def _shots(res: dict) -> list[dict]:
    """Segments merged where the picture runs on (a shot split only for the sound's gain is one shot)."""
    edl, rows = _segments(res)
    shots: list[dict] = []
    for i, r in enumerate(rows):
        if shots and E.picture_runs_on(edl.segments[i - 1], r["seg"]) and r["seg"].speed == shots[-1]["seg"].speed:
            shots[-1]["b"] = r["b"]
        else:
            shots.append(dict(r))
    return shots


@needs_footage
@pytest.mark.parametrize("fan", FANS)
def test_official_cameras_only_to_cover_or_at_a_drop(pow_runs, fan):
    _, sent, res = pow_runs[fan]
    rows = _shots(res)
    top = sent["peaks"][0]
    for r in rows:
        if r["a"] < top["t"] + 0.7 and top["t"] < r["b"]:                    # the start of the top moment: the fan's
            assert r["kind"] == "fan", r
        if r["kind"] != "official":
            continue
        if "scale at the drop" in r["seg"].reason:
            assert round((r["b"] - r["a"]) * FPS) == POW.SCALE_SHOT_BEATS * 12  # exactly 2 beats
            assert r["seg"].layout == "letterbox"
        else:
            assert "stage_cam" in r["seg"].source and r["seg"].layout == "fill"
            assert any(u["start"] < r["b"] and r["a"] < u["end"] for u in res["look"]["unusable"])


@needs_footage
def test_drop_scale_shots_on_fan_01(pow_runs):
    _, _, res = pow_runs["fan_01"]
    scale = [s for s in res["shots"] if s["kind"] == "official" and s["role"] in POW.SCALE_ROLES]
    assert [s["role"] for s in scale] == ["wide", "crowd"]                  # one per drop, alternating cameras


@needs_footage
def test_sync_unsure_means_no_official_camera(pow_runs, tmp_path):
    """The whole chain with SYNC unsure: SENT without separation, POW on the phone's own beats, fan footage only."""
    from glow.agents import sent as SENT

    sync, _, _ = pow_runs["fan_01"]
    unsure = {**sync, "status": "unsure"}
    sent = SENT.run(clip("fan_01"), sync=unsure, run_dir=tmp_path, plot=False)
    res = POW.run(clip("fan_01"), sync=unsure, sent=sent, run_dir=tmp_path, plot=False)
    assert res["problems"] == []
    assert res["music"]["heard_from"].endswith("(SYNC not ok)")
    _, rows = _segments(res)
    assert all(r["kind"] == "fan" for r in rows)


@needs_footage
def test_sync_unsure_cuts_the_blocked_view_out_on_the_beat(pow_runs):
    """No official camera to cover it: the blocked stretch is cut out, from a beat to a beat."""
    sync, sent, _ = pow_runs["fan_01"]
    unsure = {**sync, "status": "unsure"}
    sent = {k: v for k, v in sent.items() if k not in ("near_stem", "mix_plan")}  # SENT's moments, without its mix
    dur = probe(str(clip("fan_01")))["duration"]
    music = music_map(clip("fan_01"), 0.0, dur, with_drops=False)
    meta = json.loads((ROOT / "footage" / "metadata.json").read_text())
    res = POW.plan(clip("fan_01"), unsure, sent, music, look(clip("fan_01")), meta)
    edl = E.parse(res["edl"])
    assert E.validate(res["edl"]) == []
    assert all(edl.sources[s.source].kind == "fan" for s in edl.segments)
    vis = truth()["look"]["fan_01"]["blocked_visible"][0]
    assert len(res["cut_out"]) == 1
    cut = res["cut_out"][0]
    assert cut["start"] <= vis[0] and cut["end"] >= vis[1]
    for s in edl.segments:
        assert s.out_s <= cut["start"] + 1e-6 or s.in_s >= cut["end"] - 1e-6
    off = truth()["fans"]["fan_01"]["master_offset_s"]
    for edge in (cut["start"], cut["end"]):
        assert abs(grid_error_ms([edge + off], 0.4)[0]) <= 1000 / FPS + 10
    assert len(sound_runs(edl)) == 2                                        # the sound jumps once, over the cut


@needs_footage
def test_pow_is_fast(pow_runs):
    _, _, res = pow_runs["fan_01"]
    assert res["seconds"]["total"] <= 10.0                                  # measured 3.4 s on a 16-core laptop


# ------------------------------------------------------------------ end to end
def _end_to_end(fan: str, tmp_path: Path) -> dict:
    from glow import orchestrator

    report = orchestrator.run(clip(fan), run_dir=tmp_path, log=lambda *_: None)
    assert report["problems"] == []
    failed = [c for c in report["checks"] if not c["ok"]]
    assert report["ok"], failed
    return report


@needs_footage
def test_fan_01_end_to_end_passes_every_check(tmp_path):
    report = _end_to_end("fan_01", tmp_path)
    assert report["seconds"]["total"] <= 120                                 # CLAUDE.md target: under 2 minutes


@pytest.mark.slow
@needs_footage
@pytest.mark.parametrize("fan", FANS[1:])
def test_every_phone_end_to_end(fan, tmp_path):
    _end_to_end(fan, tmp_path)


@pytest.mark.slow
@needs_footage
def test_a_two_minute_clip_renders_and_checks(tmp_path):
    """Clips can last minutes: a valid 2-minute EDL (fan_01 played 6 times, with official cutaways) renders and passes
    every check."""
    from glow.render import render
    from glow.verify import verify

    meta = json.loads((ROOT / "footage" / "metadata.json").read_text())
    drone = next(c for c in meta["cameras"] if c["role"] == "wide")
    fan_key, drone_key = "fan:fan_01.mp4", "official:drone.mp4"
    off = truth()["fans"]["fan_01"]["master_offset_s"]
    segments = []
    for _ in range(6):
        segments += [
            {"source": fan_key, "in_s": 2.0, "out_s": 10.0, "reason": "fan"},
            {"source": drone_key, "in_s": 10.0 + off, "out_s": 10.8 + off, "layout": "letterbox", "reason": "drone"},
            {"source": fan_key, "in_s": 10.8, "out_s": 22.0, "reason": "fan"},
        ]
    edl = {"output": {"width": 1080, "height": 1920, "fps": 30, "max_duration_s": 180},
           "sources": {fan_key: {"path": "footage/fans/fan_01.mp4", "kind": "fan", "master_offset_s": off},
                       drone_key: {"path": drone["file"], "kind": "official", "master_offset_s": drone["master_offset_s"]}},
           "audio": {"source": fan_key}, "segments": segments}
    assert E.validate(edl) == []
    assert E.compute_metrics(E.parse(edl))["duration_s"] == 120.0
    report = render(edl, tmp_path / "final.mp4")
    result = verify(edl, tmp_path / "final.mp4")
    assert result["ok"], [c for c in result["checks"] if not c["ok"]]
    print(f"2-minute clip rendered in {report['seconds']} s")
