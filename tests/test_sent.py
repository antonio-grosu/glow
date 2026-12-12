"""SENT against the ground truth of the synthetic concert (footage/ground_truth.json, key "sent").
It must find every real scream at the right moment, never invent one, and its mix plan must really lift the fan's
voice (measured on the clean voice and music the generator gives us)."""
import copy
import json

import numpy as np
import pytest
from scipy.io import wavfile

from glow import edl as E
from glow.agents import sent as S
from glow.media import decode_audio
from glow.render import render
from glow.verify import verify
from tests import sync_cases as C
from tests.conftest import ROOT, needs_footage

pytestmark = needs_footage
TRUTH = json.loads((ROOT / "footage" / "ground_truth.json").read_text())
FANS = list(TRUTH.get("sent", {}))
HAVE_TRUTH_AUDIO = all((ROOT / t["voice"]).exists() for t in TRUTH.get("sent", {}).values())
needs_truth_audio = pytest.mark.skipif(
    not HAVE_TRUTH_AUDIO, reason="no clean voice/music: run `docker compose run --rm glow python scripts/sent_ground_truth.py`")


@pytest.fixture(scope="module")
def report():
    return S.evaluate()


def true_events(fan, typ):
    return [e for e in TRUTH["sent"][fan]["events"] if e["type"] == typ]


@pytest.mark.parametrize("fan", FANS)
def test_every_scream_found_at_the_right_moment(report, fan):
    s = report[fan]["screams"]
    assert s["found"] == s["true"] == len(true_events(fan, "scream"))
    assert all(abs(e) <= 100 for e in s["onset_err_ms"]), s
    assert s["false"] == 0


@pytest.mark.parametrize("fan", FANS)
def test_singing_the_chorus(report, fan):
    assert report[fan]["singing"] >= 0.7


def test_nearby_talking(report):
    assert report["fan_01"]["speech"] >= 0.5


@pytest.mark.parametrize("fan", FANS)
def test_strongest_moment_is_the_second_drop_scream(report, fan):
    top = report[fan]["top_peak"]
    last_scream = max(true_events(fan, "scream"), key=lambda e: e["start"])
    assert top["type"] == "scream" and abs(top["t"] - last_scream["start"]) <= 0.1


@needs_truth_audio
@pytest.mark.parametrize("fan", FANS)
def test_separation_isolates_the_fan(report, fan):
    sdr = report[fan]["separation_sdr_db"]
    assert sdr["near"] - sdr["raw_phone"] >= 6.0, sdr


def test_nothing_invented_in_the_build_up():
    """fan_01, 6-9 s into the clip: only music (after the talking, before the first scream)."""
    res, _, _ = S.analyse(C.fan("fan_01"), C.REF, TRUTH["fans"]["fan_01"]["master_offset_s"])
    assert not [e for e in res["events"] if e["type"] in ("scream", "singing", "speech") and e["start"] < 8.9 and e["end"] > 6.0]


@pytest.mark.parametrize("fan", ["fan_01", "fan_03"])
def test_cheap_phone(fan):
    path, _ = C.cheap_phone(fan)
    res, _, _ = S.analyse(path, C.REF, TRUTH["fans"][fan]["master_offset_s"])
    got = [e for e in res["events"] if e["type"] == "scream"]
    want = true_events(fan, "scream")
    assert len(got) == len(want)
    assert all(abs(g["start"] - w["start"]) <= 0.1 for g, w in zip(got, want, strict=True))


@pytest.mark.parametrize("fan", ["fan_01", "fan_03"])
@pytest.mark.parametrize("snr", [0, -5])
def test_very_noisy_recording_invents_nothing(fan, snr):
    """Pink noise as loud as (or louder than) the whole recording: flagged as noisy, no talking or cheering labels
    (so the noise is never ducked as "talking"), no false scream. At 0 dB the screams are still found."""
    path, _ = C.noisy(fan, snr)
    res, _, _ = S.analyse(path, C.REF, TRUTH["fans"][fan]["master_offset_s"])
    assert res["noisy"]
    want = true_events(fan, "scream")
    for e in res["events"]:
        assert e["type"] in ("scream", "singing")
        if e["type"] == "scream":
            assert any(e["start"] < w["end"] and e["end"] > w["start"] for w in want)
    if snr == 0:
        assert sum(e["type"] == "scream" for e in res["events"]) == len(want)
    assert all(m["near_gain_db"] > 0 for m in res["mix_plan"])


def test_without_sync_nothing_is_remixed(tmp_path):
    res = S.run(C.fan("fan_01"), sync={"status": "unsure", "reference": None}, run_dir=tmp_path, plot=False)
    assert res["separation"] is False and res["mix_plan"] == [] and "near_stem" not in res
    assert not (tmp_path / "near.wav").exists()
    assert "SYNC was not sure" in res["note"]


def test_run_writes_what_the_web_app_reads(tmp_path):
    res = S.run(C.fan("fan_01"), run_dir=tmp_path)
    saved = json.loads((tmp_path / "sent.json").read_text())
    for key in ("clip", "duration", "step", "bins", "peaks", "mix_plan"):          # web/src/shared/media.ts SentData
        assert key in saved
    assert set(saved["bins"][0]) >= {"t", "energy", "scream", "singing", "speech", "cheering"}
    assert set(saved["peaks"][0]) >= {"type", "t", "end", "strength"}
    assert (tmp_path / "sent.png").stat().st_size > 10_000
    sr, near = wavfile.read(tmp_path / "near.wav")
    assert sr == 48000 and abs(len(near) / sr - saved["duration"]) < 0.01
    assert S.summary(res).startswith("SENT: 2 screams, sings the chorus, nearby talking lowered")
    assert saved["speed_plan"] and saved["speed_plan"][0]["speed"] == 0.5


# ---------------------------------------------------------------- the mix plan, rendered and measured
def _project(out: np.ndarray, voice: np.ndarray, music: np.ndarray) -> tuple[float, float]:
    """Least squares out = a*music + b*voice: how much of each is in the rendered sound."""
    (a, b), *_ = np.linalg.lstsq(np.stack([music, voice], axis=1), out, rcond=None)
    return float(a), float(b)


def _truth_parts(fan, start_s, dur_s):
    sr = 48000
    _, v = wavfile.read(ROOT / TRUTH["sent"][fan]["voice"])
    _, m = wavfile.read(ROOT / TRUTH["sent"][fan]["music"])
    a, b = int(round(start_s * sr)), int(round(start_s * sr)) + int(round(dur_s * sr))
    return v[a:b], m[a:b]


@pytest.fixture(scope="module")
def sent_fan_01(tmp_path_factory):
    d = tmp_path_factory.mktemp("sent_fan_01")
    return S.run(C.fan("fan_01"), run_dir=d, plot=False)


@needs_truth_audio
def test_mix_plan_lifts_the_scream_in_the_demo_edit(demo_render, sent_fan_01, tmp_path):
    """The demo edit with SENT's plan passes every check, and in the hook (the scream) the fan's voice stands out
    from the music more than in the same edit without the plan. Measured offline, a +4 dB lift of the near sound
    raises the fan's voice by +3.95 dB and the phone's music by ~+1 dB (the near sound also holds the crowd around the
    phone), so the voice gains ~3 dB on the music; loudness normalisation and the limiter move both together."""
    edl0, video0, report0 = demo_render
    edl = E.apply_mix_plan(edl0, sent_fan_01)
    assert edl["segments"][0]["audio"]["near_gain_db"] == 4.0          # the hook segment is the scream
    video = tmp_path / "final.mp4"
    report = render(edl, video)
    result = verify(edl, video)
    assert [c["name"] for c in result["checks"] if not c["ok"]] == []
    # hook segment: output 0.05-1.55 s = fan_01 19.45-20.95 s
    v, m = _truth_parts("fan_01", 19.45, 1.5)
    out1 = decode_audio(video, 48000, start=0.05, dur=1.5)[: len(v)]
    out0 = decode_audio(video0, 48000, start=0.05, dur=1.5)[: len(v)]
    a1, b1 = _project(out1, v, m)
    a0, b0 = _project(out0, v, m)
    voice_vs_music = 20 * np.log10((b1 / a1) / (b0 / a0))
    assert 2.5 <= voice_vs_music <= 4.5, voice_vs_music
    # where the plan says 0 (segment 2, fan 7.2-9.0 s, only music): the same sound, just turned down by the loudness
    # normalisation (the lifted voice elsewhere makes the whole clip louder)
    o1 = decode_audio(video, 48000, start=1.7, dur=1.5)
    o0 = decode_audio(video0, 48000, start=1.7, dur=1.5)
    n = min(len(o1), len(o0))
    o1, o0 = o1[:n], o0[:n]
    c = float(np.dot(o1, o0) / np.dot(o0, o0))
    rest = float(np.sqrt(np.mean((o1 - c * o0) ** 2)) / np.sqrt(np.mean(o1 ** 2)))
    turned_down = report["loudness"]["gain_db"] - report0["loudness"]["gain_db"]
    assert turned_down < 0
    assert abs(20 * np.log10(c) - turned_down) <= 0.5 and rest < 0.1, (20 * np.log10(c), turned_down, rest)


@needs_truth_audio
def test_nearby_talking_lowered(sent_fan_01, tmp_path):
    """A small edit over the talking (fan_01 3.0-6.0 s): -8 dB on the near sound lowers the voices by ~8 dB."""
    base = {"version": 1, "sources": {"fan:fan_01.mp4": {"path": "footage/fans/fan_01.mp4", "kind": "fan", "master_offset_s": 1.0}},
            "audio": {"source": "fan:fan_01.mp4", "near_stem": sent_fan_01["near_stem"]},
            "segments": [{"source": "fan:fan_01.mp4", "in_s": 3.0, "out_s": 6.0, "reason": "talking", "audio": {"near_gain_db": 0.0}}]}
    low = copy.deepcopy(base)
    low["segments"][0]["audio"]["near_gain_db"] = -8.0
    outs = {}
    for name, edl in (("flat", base), ("low", low)):
        assert E.validate(edl) == []
        render(edl, tmp_path / name / "final.mp4")
        result = verify(edl, tmp_path / name / "final.mp4")
        assert [c["name"] for c in result["checks"] if not c["ok"]] == []
        outs[name] = decode_audio(tmp_path / name / "final.mp4", 48000, start=0.1, dur=2.8)
    v, m = _truth_parts("fan_01", 3.1, 2.8)
    (a1, b1), (a0, b0) = _project(outs["low"][: len(v)], v, m), _project(outs["flat"][: len(v)], v, m)
    assert abs(20 * np.log10((b1 / a1) / (b0 / a0)) + 8.0) <= 1.5


def test_verify_catches_a_renderer_that_ignores_the_plan(demo_render, sent_fan_01, tmp_path):
    """Render with SENT's plan, then check it against the same EDL with the plan removed: 'near gains' must fail."""
    edl0, _, _ = demo_render
    edl = E.apply_mix_plan(edl0, sent_fan_01)
    render(edl, tmp_path / "final.mp4")
    flat = copy.deepcopy(edl)
    for s in flat["segments"]:
        s["audio"]["near_gain_db"] = 0.0
    result = verify(flat, tmp_path / "final.mp4")
    assert "near gains" in [c["name"] for c in result["checks"] if not c["ok"]]


def test_edl_needs_the_near_stem_for_near_gains(demo_edl):
    demo_edl["segments"][0]["audio"]["near_gain_db"] = 4.0
    assert any("audio.near_stem is missing" in p for p in E.validate(demo_edl, check_files=False))
    demo_edl["segments"][0]["audio"]["near_gain_db"] = 12.0
    demo_edl["audio"]["near_stem"] = "runs/x/near.wav"
    assert any("near_gain_db 12.0 is outside" in p for p in E.validate(demo_edl, check_files=False))


def test_a_new_classifier_plugs_in(monkeypatch):
    """What a teammate adding a model does: register a function (bins, sound) -> scores; analyse() and --eval use it.
    This fake one hears a scream wherever the near sound is very loud."""
    def loud_is_scream(bins, sound):
        x, sr, step = sound["near"], sound["sr"], sound["step"]
        out = []
        for b in bins:
            seg = x[int(b["t"] * sr): int((b["t"] + step) * sr)]
            rms = float(np.sqrt(np.mean(seg ** 2))) if len(seg) else 0.0
            out.append({"scream": 1.0 if rms > 0.1 else 0.0, "singing": 0.0, "speech": 0.0, "cheering": 0.0})
        return out

    monkeypatch.setitem(S.CLASSIFIERS, "loud", loud_is_scream)
    res, _, _ = S.analyse(C.fan("fan_01"), C.REF, TRUTH["fans"]["fan_01"]["master_offset_s"], classifier="loud")
    assert res["method"] == "loud"
    assert [e["type"] for e in res["events"]] == ["scream", "scream"]
    monkeypatch.setitem(S.CLASSIFIERS, "broken", lambda bins, sound: [{"scream": 1.0}])
    with pytest.raises(ValueError, match="must return one dict per bin"):
        S.analyse(C.fan("fan_01"), C.REF, 1.0, classifier="broken")
