"""SENT's hard cases (cheap phone, noise as loud as the music) with the YAMNet and hybrid classifiers instead of the
rules. Skipped when the model is not downloaded (docs/sent-yamnet.md step 4.3)."""
import json

import pytest

from glow.agents import sent as S
from glow.agents.sent_yamnet import MODEL
from tests import sync_cases as C
from tests.conftest import ROOT, needs_footage

pytestmark = [needs_footage,
              pytest.mark.skipif(not MODEL.exists(), reason="no YAMNet model: docs/sent-yamnet.md step 4.3")]
TRUTH = json.loads((ROOT / "footage" / "ground_truth.json").read_text())
YAMNET_MISSES_SCREAMS_IN_NOISE = pytest.mark.xfail(
    strict=True, reason="measured: YAMNet alone finds 0 screams when noise is as loud as the recording")


def true_events(fan, typ):
    return [e for e in TRUTH["sent"][fan]["events"] if e["type"] == typ]


@pytest.mark.parametrize("classifier", ["yamnet", "hybrid"])
@pytest.mark.parametrize("fan", ["fan_01", "fan_03"])
def test_cheap_phone(fan, classifier):
    path, _ = C.cheap_phone(fan)
    res, _, _ = S.analyse(path, C.REF, TRUTH["fans"][fan]["master_offset_s"], classifier=classifier)
    got = [e for e in res["events"] if e["type"] == "scream"]
    want = true_events(fan, "scream")
    assert len(got) == len(want)
    assert all(abs(g["start"] - w["start"]) <= 0.1 for g, w in zip(got, want, strict=True))


@pytest.mark.parametrize("classifier", ["yamnet", "hybrid"])
@pytest.mark.parametrize("fan", ["fan_01", "fan_03"])
@pytest.mark.parametrize("snr", [0, -5])
def test_very_noisy_recording_invents_nothing(fan, snr, classifier, request):
    if classifier == "yamnet" and snr == 0:
        request.applymarker(YAMNET_MISSES_SCREAMS_IN_NOISE)
    path, _ = C.noisy(fan, snr)
    res, _, _ = S.analyse(path, C.REF, TRUTH["fans"][fan]["master_offset_s"], classifier=classifier)
    assert res["noisy"]
    want = true_events(fan, "scream")
    for e in res["events"]:
        assert e["type"] in ("scream", "singing")
        if e["type"] == "scream":
            assert any(e["start"] < w["end"] and e["end"] > w["start"] for w in want)
    if snr == 0:
        assert sum(e["type"] == "scream" for e in res["events"]) == len(want)
    assert all(m["near_gain_db"] > 0 for m in res["mix_plan"])
