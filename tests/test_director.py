"""DIRECTOR (BE-26): the moment library and the highlights.

Most tests run without footage, on STAND-IN cameras: stage_cam and drone from tests/official_cases.py (the synthetic
concert's official sound under test patterns) and a stand-in "behind" camera built here: a dark picture with an orange
box during footage/metadata.json's pyro windows, the same sound. The last test runs on the synthetic footage.
The truth comes from footage/metadata.json and footage/ground_truth.json; DIRECTOR itself never reads them for it.
"""
import json
import subprocess
import sys

import pytest

from glow import edl as E
from glow.agents import director
from tests import official_cases
from tests.conftest import ROOT, needs_footage

META = json.loads((ROOT / "footage" / "metadata.json").read_text())
SET = META["sets"][0]
DROPS = [SET["drop_s"], SET["drop2_s"]]
PYRO = SET["pyro_s"]
BEAT = 60 / SET["bpm"]
# the loud sections of the synthetic song (web/tools/footage/audio.py: drop -> chorus, drop2 -> outro): crowd peaks
# belong inside them
LOUD = [(SET["drop_s"], SET["chorus_s"][0]), (SET["drop2_s"], SET["outro_s"])]
# the generator's flames and light stay on screen up to 1.2 s after the last burst may start (scene.ts)
PYRO_TAIL_S = 1.2


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)


@pytest.fixture(scope="module")
def stand_in(tmp_path_factory):
    """footage/metadata.json with every camera replaced by its stand-in. Returns the metadata file's path."""
    cams = official_cases.build()
    folder = tmp_path_factory.mktemp("director_cams")
    behind = folder / "behind.mp4"
    flashes = "+".join(f"between(t,{a},{b})" for a, b in PYRO)
    _ffmpeg("-f", "lavfi", "-i", "color=c=0x202830:s=320x180:r=30:d=26", "-i", str(official_cases.CACHE / "official.wav"),
            "-vf", f"drawbox=x=0:y=90:w=320:h=90:color=0xff7020:t=fill:enable='{flashes}'",
            "-map", "0:v", "-map", "1:a", *official_cases.VIDEO, "-shortest", str(behind))
    files = {"stage_cam": cams["stage_cam"], "drone": cams["drone"], "behind": behind}
    meta = json.loads(json.dumps(META))
    for c in meta["cameras"]:
        c["file"] = str(files[c["name"]])
    meta["reference_audio"] = str(files["stage_cam"])
    path = folder / "metadata.json"
    path.write_text(json.dumps(meta))
    return path


@pytest.fixture(scope="module")
def library(stand_in, tmp_path_factory):
    """DIRECTOR on the stand-in cameras, EDLs only."""
    return director.run(stand_in, tmp_path_factory.mktemp("director_run"), render=False)


def _overlaps(d: dict, spans: list) -> bool:
    return any(d["master_s"] < b and a < d["end_s"] for a, b in spans)


def assert_library_matches_the_truth(res: dict, pyro_end_tail_s: float) -> None:
    """Both drops and both pyro moments within 0.2 s, the chorus from the set list, nothing invented."""
    found = res["found"]
    drops = [d["master_s"] for d in found if d["kind"] == "drop"]
    assert len(drops) == 2 and all(abs(a - b) <= 0.2 for a, b in zip(drops, DROPS, strict=True)), drops
    pyro = sorted((d["master_s"], d["end_s"]) for d in found if d["kind"] == "pyro")
    assert len(pyro) == 2, pyro
    for (a, b), (ta, tb) in zip(pyro, PYRO, strict=True):
        assert abs(a - ta) <= 0.2 and tb - 0.2 <= b <= tb + pyro_end_tail_s + 0.2, (a, b, ta, tb)
    assert [(d["master_s"], d["end_s"]) for d in found if d["kind"] == "chorus"] == [tuple(SET["chorus_s"])]
    for d in found:                         # none invented: every detection sits where the truth has that thing
        truth = {"drop": [(t, t + 8 * BEAT) for t in DROPS], "pyro": [(a, b + PYRO_TAIL_S) for a, b in PYRO],
                 "crowd_peak": LOUD, "chorus": [tuple(SET["chorus_s"])]}[d["kind"]]
        assert _overlaps(d, truth), d
    moments = res["moments"]
    assert [m["kind"] for m in moments] == ["drop", "chorus", "drop"]
    assert all(abs(m["master_s"] - t) <= 0.2 for m, t in zip(moments[::2], DROPS, strict=True))
    assert all("pyro" in m["kinds"] and m["camera"] == "behind" for m in moments[::2])
    assert all(m["score"] > 0 and m["reasons"] for m in moments)


def test_moments_on_the_stand_in_cameras(library):
    assert_library_matches_the_truth(library, pyro_end_tail_s=0.0)      # the stand-in's flashes stop exactly
    first, chorus, second = library["moments"]
    assert first["score"] > second["score"] > chorus["score"]           # the stronger drop, then the other, then the chorus
    assert [library["moments"][h["moment"]]["master_s"] for h in library["highlights"]] == \
        [first["master_s"], second["master_s"], chorus["master_s"]]


def test_highlight_edls_are_valid_on_the_beat_with_a_letterbox_at_each_drop(library):
    assert len(library["highlights"]) == 3
    for h in library["highlights"]:
        edl = E.load(E.resolve(h["edl"]))
        assert E.validate(edl) == [], h["edl"]
        assert edl["purpose"] == "official_highlight"
        assert edl["sources"][edl["audio"]["source"]]["path"].endswith("stage_cam.mp4")   # the reference camera's sound
        m = E.compute_metrics(E.parse(edl))
        assert 10.0 - 0.05 <= m["duration_s"] <= 20.0 and m["fan_pov_ratio"] == 0.0
        segs = edl["segments"]
        assert segs[0]["source"].endswith("stage_cam.mp4") and segs[-1]["source"].endswith("stage_cam.mp4")
        for s in segs:                                     # every cut on a beat of the 150 BPM grid (within a frame)
            for t in (s["in_s"], s["out_s"]):
                assert abs(t / BEAT - round(t / BEAT)) * BEAT <= 0.04, (t, s)
        for d in DROPS:
            if segs[0]["in_s"] < d < segs[-1]["out_s"]:
                at = next(s for s in segs if abs(s["in_s"] - d) <= 0.04)
                assert at["layout"] == "letterbox" and not at["source"].endswith("stage_cam.mp4"), at
        first = segs[0]                                    # a bar of build-up (or more, near the recording's end)
        assert first["layout"] == "fill" and first["out_s"] - first["in_s"] >= 4 * BEAT - 0.04


def test_a_silent_recording_gives_no_moments(tmp_path):
    video = tmp_path / "silent.mp4"
    _ffmpeg("-f", "lavfi", "-i", "color=c=black:s=320x180:r=30:d=26", "-f", "lavfi", "-i",
            "anullsrc=r=48000:cl=mono", "-t", "26", *official_cases.VIDEO, str(video))
    meta = {"festival": "Beach, Please!", "festival_id": "beachplease", "sets": [SET], "reference_audio": str(video),
            "cameras": [{"name": "stage_cam", "file": str(video), "kind": "official", "role": "close",
                         "master_offset_s": 0.0}]}
    (tmp_path / "metadata.json").write_text(json.dumps(meta))
    res = director.run(tmp_path / "metadata.json", tmp_path / "run", render=False)
    assert res["found"] == [] and res["moments"] == [] and res["highlights"] == []    # not even the set list's chorus
    assert (tmp_path / "run" / "director.json").exists() and (tmp_path / "run" / "director.png").exists()


def test_cli(stand_in, tmp_path):
    p = subprocess.run([sys.executable, "-m", "glow.agents.director", "--metadata", str(stand_in), "--top", "1",
                        "--run", str(tmp_path / "run"), "--no-render"], cwd=ROOT, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    res = json.loads((tmp_path / "run" / "director.json").read_text())
    assert res["agent"] == "DIRECTOR" and len(res["moments"]) == 3 and len(res["highlights"]) == 1
    assert res["highlights"][0]["video"] is None and "wrote" in p.stdout
    assert (tmp_path / "run" / "director.png").exists() and (tmp_path / "run" / "highlight_1" / "highlight.edl.json").exists()


@needs_footage
def test_synthetic_cameras_and_a_rendered_highlight_that_passes_every_check(tmp_path):
    res = director.run(ROOT / "footage" / "metadata.json", tmp_path, top_n=1)
    assert_library_matches_the_truth(res, pyro_end_tail_s=PYRO_TAIL_S)
    (h,) = res["highlights"]
    assert h["problems"] == [] and h["verify_ok"] and h["failed"] == [], h
    assert 10.0 - 0.05 <= h["seconds"] <= 20.0
