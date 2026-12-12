"""HOOK: the strongest moment opens the clip, on the beat, with a caption that only says what was measured."""
from __future__ import annotations

import copy
import json
import time
from pathlib import Path

import numpy as np
import pytest

from glow import edl as E
from glow import fonts
from glow.agents import hook as HOOK
from glow.music import music_map
from glow.overlays import logo_png, text_png
from tests.conftest import FANS, ROOT, needs_footage

META = json.loads((ROOT / "footage" / "metadata.json").read_text())
REF = ROOT / "footage" / "official" / "stage_cam.mp4"
FPS = HOOK.FPS


def clip(name: str) -> Path:
    return ROOT / "footage" / "fans" / f"{name}.mp4"


def truth() -> dict:
    return json.loads((ROOT / "footage" / "ground_truth.json").read_text())


@pytest.fixture(scope="session")
def hook_runs(pow_runs):
    """HOOK on top of POW for every test phone: {fan: (sync, sent, pow result, hook result)}."""
    return {fan: (sync, sent, pow_res, HOOK.plan(clip(fan), sync, sent, pow_res, META))
            for fan, (sync, sent, pow_res) in pow_runs.items()}


def _hook_segments(edl: dict) -> list[dict]:
    return [s for s in edl["segments"] if s["reason"].startswith("HOOK:")]


# ------------------------------------------------------------------ the moment and the hook
@needs_footage
@pytest.mark.parametrize("fan", FANS)
def test_the_strongest_moment_opens_every_clip(hook_runs, fan):
    _, sent, _, res = hook_runs[fan]
    assert res["moment"]["t"] == pytest.approx(sent["peaks"][0]["t"], abs=1e-3)
    assert res["time_to_peak_s"]["after"] <= 0.5
    assert res["time_to_peak_s"]["before"] >= 5.0                         # where POW's edit had it


@needs_footage
@pytest.mark.parametrize("fan", FANS)
def test_the_hook_is_whole_beats_of_the_fans_own_view(hook_runs, fan):
    sync, _, _, res = hook_runs[fan]
    edl = res["_edl"]
    hook = _hook_segments(edl)
    assert hook and edl["segments"][: len(hook)] == hook                    # the hook comes first
    assert all(s["source"].startswith("fan:") and s["speed"] == 1.0 and s["layout"] == "fill" for s in hook)
    for x, y in zip(hook, hook[1:], strict=False):
        assert x["out_s"] == y["in_s"]                                      # one continuous piece of the fan's clip
    a, b = hook[0]["in_s"], hook[-1]["out_s"]
    assert HOOK.HOOK_RANGE_S[0] <= b - a <= HOOK.HOOK_RANGE_S[1]
    beats = np.array(music_map(REF, sync["ref_offset_s"], sync["ref_offset_s"] + 30)["beats"]) - sync["ref_offset_s"]
    off = truth()["fans"][fan]["master_offset_s"]
    for edge in (a, b):
        assert np.min(np.abs(beats - edge)) <= 1 / FPS, (edge, "detected beat")
        master = edge + off
        assert abs(master - round(master / 0.4) * 0.4) <= 1 / FPS + 0.01, (edge, "true beat grid")


@needs_footage
@pytest.mark.parametrize("fan", FANS)
def test_the_rest_is_pows_edit_unchanged(hook_runs, fan):
    _, _, pow_res, res = hook_runs[fan]
    edl, pow_edl = res["_edl"], pow_res["_edl"]
    n = len(_hook_segments(edl))
    assert edl["segments"][n:] == pow_edl["segments"]
    before, after = E.compute_metrics(E.parse(pow_edl)), E.compute_metrics(E.parse(edl))
    assert after["duration_s"] == pytest.approx(before["duration_s"] + res["hook"]["seconds"], abs=1 / FPS)
    assert after["fan_pov_ratio"] >= E.MIN_FAN_POV
    assert E.validate(edl) == []


@needs_footage
def test_an_unusable_picture_at_the_top_moment_picks_the_next(hook_runs):
    """fan_01 with its picture marked unusable around the top scream: the hook takes the scream at drop 1."""
    sync, sent, pow_res, _ = hook_runs["fan_01"]
    broken = copy.deepcopy(pow_res)
    top = sent["peaks"][0]
    broken["look"]["unusable"] = [{"start": top["t"] - 0.2, "end": top["end"] + 0.3, "reason": "blocked"}]
    res = HOOK.plan(clip("fan_01"), sync, sent, broken, META)
    assert res["skipped"][0]["why"] == "the fan's picture is unusable there"
    assert res["moment"]["t"] == pytest.approx(sent["peaks"][1]["t"], abs=1e-3)
    assert res["moment"]["kind"] == "scream_drop" and E.validate(res["_edl"]) == []


# ------------------------------------------------------------------ the caption
@needs_footage
@pytest.mark.parametrize("fan", FANS)
def test_the_caption_fits_and_says_only_what_was_measured(hook_runs, fan):
    sync, _, _, res = hook_runs[fan]
    c = res["caption"]
    text = c["text"]
    assert text.startswith("POV: ") and "{" not in text
    assert len(text) <= E.MAX_TEXT_CHARS and c["lines"] <= HOOK.CAPTION_MAX_LINES
    assert fonts.missing_glyphs(fonts.bold(), text) == ""
    assert min(HOOK.CAPTION_MAX_S, len(text) / HOOK.READ_CHARS_PER_S) - 1e-6 <= c["end_s"] <= HOOK.CAPTION_MAX_S
    assert c["end_s"] >= min(HOOK.CAPTION_MAX_S, res["hook"]["seconds"]) - 1e-6
    for k, v in c["facts"].items():                                         # every fact used comes from SYNC or metadata
        assert v in text
        assert v == (sync[k] if k in ("artist", "song") else META[k])
    if "artist" in c["facts"] or "song" in c["facts"]:
        assert sync["status"] == "ok"
    overlay = next(o for o in res["_edl"]["overlays"] if o["type"] == "text")
    assert overlay == {"type": "text", "text": text, "start_s": 0, "end_s": c["end_s"], "position": "top"}


def test_the_caption_is_stable_per_clip_and_varies_across_clips():
    facts = {"artist": "Yeat", "song": "Talk", "festival": "Beach, Please!", "place": "Costinești"}
    for kind in HOOK.TEMPLATES:
        assert HOOK.write_caption(kind, facts, "fan_01.mp4") == HOOK.write_caption(kind, facts, "fan_01.mp4")
        texts = {HOOK.write_caption(kind, facts, f"clip_{i:03d}.mp4")["text"] for i in range(50)}
        assert len(texts) >= min(3, len(HOOK.TEMPLATES[kind])), (kind, texts)


def test_every_template_fits_and_draws():
    facts = {"artist": "Yeat", "song": "Talk", "festival": "Beach, Please!", "place": "Costinești"}
    for options in HOOK.TEMPLATES.values():
        for template, need in options:
            text = template.format(**{k: facts[k] for k in need})
            assert len(text) <= E.MAX_TEXT_CHARS and HOOK.caption_lines(text) <= HOOK.CAPTION_MAX_LINES, text
            assert fonts.missing_glyphs(fonts.bold(), text) == "", text


def test_without_the_artist_only_templates_that_need_nothing_else():
    c = HOOK.write_caption("scream_drop", {"festival": "Beach, Please!", "place": "Costinești"}, "x.mp4")
    assert "artist" not in c["facts"] and "{" not in c["text"]


def test_the_caption_does_not_cover_the_logo():
    """The longest caption (3 lines at most), drawn as in the render: its pixels never touch the festival mark or
    the 'EDITED WITH GLOW' line."""
    facts = {"artist": "Yeat", "song": "Talk", "festival": "Beach, Please!", "place": "Costinești"}
    longest = max((t.format(**{k: facts[k] for k in need}) for opts in HOOK.TEMPLATES.values() for t, need in opts), key=len)
    w, h = 1080, 1920
    text = np.array(text_png(E.TextOverlay(type="text", text=longest, start_s=0, end_s=1, position="top"), w, h))[..., 3] > 0
    logo = np.array(logo_png(E.LogoOverlay(type="logo", start_s=0, end_s=1), w, h))[..., 3] > 0
    assert not np.any(text & logo)


def test_what_kind_of_moment():
    sync = {"status": "ok", "master_offset_s": 1.0, "sections": [{"name": "chorus", "from_s": 14.0, "to_s": 19.6}]}
    assert HOOK.kind_of({"type": "scream", "t": 9.06}, sync, [9.0], 0.4) == "scream_drop"
    assert HOOK.kind_of({"type": "scream", "t": 5.0}, sync, [9.0], 0.4) == "scream"
    assert HOOK.kind_of({"type": "singing", "t": 13.5}, sync, [], 0.4) == "singing_chorus"    # master 14.5
    assert HOOK.kind_of({"type": "singing", "t": 13.5}, {**sync, "status": "unsure"}, [], 0.4) == "singing"
    assert HOOK.kind_of({"type": "cheering", "t": 2.0}, sync, [], 0.4) == "cheering"


# ------------------------------------------------------------------ SYNC unsure, speed
@needs_footage
def test_without_sync_the_hook_uses_the_phones_beats_and_names_no_artist(pow_runs, tmp_path):
    from glow.agents import pow as POW
    from glow.agents import sent as SENT

    sync, _, _ = pow_runs["fan_01"]
    unsure = {**sync, "status": "unsure"}
    sent = SENT.run(clip("fan_01"), sync=unsure, run_dir=tmp_path, plot=False)
    pow_res = POW.run(clip("fan_01"), sync=unsure, sent=sent, run_dir=tmp_path, plot=False)
    res = HOOK.plan(clip("fan_01"), unsure, sent, pow_res, META)
    assert res["hook"] and res["time_to_peak_s"]["after"] <= 0.5
    assert not {"artist", "song"} & set(res["caption"]["facts"])
    assert E.validate(res["_edl"]) == []


@needs_footage
def test_hook_is_fast(pow_runs):
    sync, sent, pow_res = pow_runs["fan_01"]
    t0 = time.perf_counter()
    HOOK.plan(clip("fan_01"), sync, sent, pow_res, META)
    assert time.perf_counter() - t0 <= 1.0                                  # measured 0.03 s
