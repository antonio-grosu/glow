"""ECHO, data side: features of one edit (and storing them per clip), the SIMULATED dataset, and the staff panel's
medians per kind of edit."""
from __future__ import annotations

import copy
import csv
import json

import pytest

from glow import clips, users
from glow import edl as E
from glow.agents import echo
from glow.agents import hook as HOOK
from scripts import make_echo_mock as MOCK
from tests.conftest import ROOT, needs_footage

OLD_HEADER = ["clip_id", "cut_len_s", "official_ratio", "hook_type", "views", "completion_rate", "shares", "simulated"]


def hook_json(kind: str = "scream_drop") -> dict:
    """What HOOK.run writes to hook.json when a moment opens the clip (keys as in hook.plan / hook.run)."""
    template = HOOK.TEMPLATES[kind][0][0]
    return {
        "agent": "HOOK", "clip": "footage/fans/fan_01.mp4", "skipped": [],
        "moment": {"type": "scream", "t": 19.62, "end": 20.4, "strength": 3.1, "kind": kind},
        "hook": {"in_s": 19.4, "out_s": 21.0, "seconds": 1.6, "beats": 4},
        "caption": {"text": template.format(artist="Yeat", festival="Beach, Please!", song="FE!N", place="Costinești"),
                    "template": template, "facts": {"artist": "Yeat"}, "lines": 1, "start_s": 0, "end_s": 1.9},
        "time_to_peak_s": {"before": 9.6, "after": 0.06},
    }


# ------------------------------------------------------------------ 1. features of one edit
def test_features_of_the_demo_edit(demo_edl):
    """demo/fan_01.edl.json, counted by hand: 11 segments, 17.4 s; fan 19.4-21.0 then 7.2-9.0 is a cut, 15.1-18.6
    then 18.6-19.4 is not (the picture runs on), so 9 cuts and 10 shots; official 0.8 + 0.8 + 0.9 + 0.8 = 3.3 s."""
    f = echo.edit_features(demo_edl, hook_json())
    assert f == {
        "hook_type": "scream_drop", "caption_template": HOOK.TEMPLATES["scream_drop"][0][0],
        "duration_s": 17.4, "duration_bucket": "15–30 s",
        "avg_shot_s": 1.74, "cut_len_bucket": "1–2 s",
        "official_ratio": 0.19, "official_bucket": "1–20%",
        "slow_motion": False, "cuts": 9,
    }
    m = E.compute_metrics(E.parse(demo_edl))                                   # the same numbers as the EDL's metrics
    assert (f["duration_s"], f["cuts"], f["official_ratio"]) == (m["duration_s"], m["cuts"], round(1 - m["fan_pov_ratio"], 3))


def test_features_without_a_hook(demo_edl):
    no_moment = {"agent": "HOOK", "hook": None, "note": "no moment can open the clip"}
    for hook in (None, no_moment):
        f = echo.edit_features(demo_edl, hook)
        assert f["hook_type"] == "none" and f["caption_template"] is None


@pytest.mark.parametrize("kind", ["scream_drop", "scream", "singing_chorus", "singing", "cheering"])
def test_every_kind_of_hook_moment_is_a_hook_type(demo_edl, kind):
    f = echo.edit_features(demo_edl, hook_json(kind))
    assert f["hook_type"] == kind and f["caption_template"] in [t for t, _ in HOOK.TEMPLATES[kind]]


def test_slow_motion_is_not_a_cut(demo_edl):
    """POW splits a shot where it goes into slow motion: same file, next frame. That is slow motion, not a cut."""
    edl = copy.deepcopy(demo_edl)
    seg = edl["segments"][3]                                                   # fan 9.8-12.2
    slow = {**copy.deepcopy(seg), "in_s": 11.0, "speed": 0.5}
    seg["out_s"] = 11.0
    edl["segments"].insert(4, slow)
    f = echo.edit_features(edl, hook_json())
    assert f["slow_motion"] is True and f["cuts"] == 9
    assert f["duration_s"] == pytest.approx(17.4 + 1.2)                        # 1.2 s played at half speed


def test_an_edit_with_only_the_fan(demo_edl):
    edl = copy.deepcopy(demo_edl)
    edl["segments"] = [s for s in edl["segments"] if s["source"].startswith("fan:")]
    f = echo.edit_features(edl, hook_json())
    assert (f["official_ratio"], f["official_bucket"]) == (0.0, "0%")


@pytest.mark.parametrize("fn, value, bucket", [
    (echo.duration_bucket, 15.0, "≤15 s"), (echo.duration_bucket, 15.001, "15–30 s"), (echo.duration_bucket, 30.0, "15–30 s"),
    (echo.duration_bucket, 60.0, "30–60 s"), (echo.duration_bucket, 60.1, "> 60 s"),
    (echo.cut_len_bucket, 0.99, "< 1 s"), (echo.cut_len_bucket, 1.0, "1–2 s"), (echo.cut_len_bucket, 2.0, "1–2 s"),
    (echo.cut_len_bucket, 2.01, "2–4 s"), (echo.cut_len_bucket, 4.0, "2–4 s"), (echo.cut_len_bucket, 4.01, "> 4 s"),
    (echo.official_bucket, 0.0, "0%"), (echo.official_bucket, 0.001, "1–20%"), (echo.official_bucket, 0.2, "1–20%"),
    (echo.official_bucket, 0.201, "21–40%"), (echo.official_bucket, 0.4, "21–40%"),
])
def test_bucket_edges(fn, value, bucket):
    assert fn(value) == bucket


def test_more_than_40_percent_official_is_not_a_finished_edit():
    with pytest.raises(ValueError, match="at most 40%"):
        echo.official_bucket(0.41)


def finished_run(folder, edl: dict, report: dict | None = None):
    """A run folder as the orchestrator leaves it: edit.edl.json, hook.json, and glow.json if it rendered."""
    folder.mkdir(exist_ok=True)
    (folder / "edit.edl.json").write_text(json.dumps(edl))
    (folder / "hook.json").write_text(json.dumps(hook_json(), ensure_ascii=False))
    if report is not None:
        (folder / "glow.json").write_text(json.dumps(report))
    return folder


def test_features_from_a_run_folder_and_echo_json(tmp_path, demo_edl):
    run_dir = finished_run(tmp_path / "run", demo_edl, {"ok": True})
    res = echo.run(run_dir)
    assert res["edit_features"] == echo.edit_features(demo_edl, hook_json())
    assert json.loads((run_dir / "echo.json").read_text())["edit_features"] == res["edit_features"]
    assert echo.features_from_run(finished_run(tmp_path / "not_rendered", demo_edl)) == res["edit_features"]


@pytest.mark.parametrize("missing", ["edit.edl.json", "hook.json"])
def test_a_run_that_stopped_before_its_edit_has_no_features(tmp_path, demo_edl, missing):
    run_dir = finished_run(tmp_path / "run", demo_edl)
    (run_dir / missing).unlink()
    assert echo.features_from_run(run_dir) is None
    assert echo.run(run_dir)["edit_features"] is None


def test_an_invalid_or_failed_edit_has_no_features(tmp_path, demo_edl):
    """The orchestrator writes edit.edl.json before it validates, so a run that broke the 60% rule still has one."""
    bad = copy.deepcopy(demo_edl)
    bad["segments"] = [s for s in bad["segments"] if s["source"].startswith("official:")] + bad["segments"][:1]
    bad["overlays"] = []
    assert E.validate(bad, check_files=False) == ["fan footage is 33% of the clip; it must be at least 60% (CLAUDE.md 4.2)"]
    assert echo.features_from_run(finished_run(tmp_path / "invalid", bad)) is None
    assert echo.features_from_run(finished_run(tmp_path / "failed", demo_edl, {"ok": False, "problems": []})) is None


def test_features_cli_on_a_run_that_is_not_finished(tmp_path, capsys):
    echo.main(["features", str(tmp_path)])
    out = capsys.readouterr()
    assert json.loads(out.out) is None and "not a finished edit" in out.err


@needs_footage
def test_fan_01_features_match_its_edl_and_hook(tmp_path):
    """The real chain on fan_01 (no render): the features agree with that run's edit.edl.json and hook.json."""
    from glow import orchestrator

    report = orchestrator.run(ROOT / "footage" / "fans" / "fan_01.mp4", run_dir=tmp_path, render=False, log=lambda *_: None)
    assert report["ok"], report["problems"]
    edl = json.loads((tmp_path / "edit.edl.json").read_text())
    hook = json.loads((tmp_path / "hook.json").read_text())
    f = echo.features_from_run(tmp_path)
    assert f["hook_type"] == hook["moment"]["kind"] == "scream_drop"            # CLAUDE.md: the scream at the drop
    assert f["caption_template"] == hook["caption"]["template"]
    assert f["duration_s"] == edl["metrics"]["duration_s"]
    assert f["cuts"] == edl["metrics"]["cuts"]
    assert f["official_ratio"] == round(1 - edl["metrics"]["fan_pov_ratio"], 3)
    assert f["avg_shot_s"] == round(edl["metrics"]["duration_s"] / (edl["metrics"]["cuts"] + 1), 3)
    assert f["slow_motion"] == any(s["speed"] < 1 for s in edl["segments"])
    # what CLAUDE.md (POW, HOOK) knows of fan_01's edit, not computed by the code under test: a 16.6 s window plus
    # the 1-2 s hook, 86% fan, slow motion on the scream, a caption written for a scream at the drop
    assert f["slow_motion"] is True
    assert f["duration_bucket"] == "15–30 s"
    assert f["official_bucket"] == "1–20%"
    assert f["caption_template"] in [template for template, _ in HOOK.TEMPLATES["scream_drop"]]


# ------------------------------------------------------------------ stored per clip: clips.finish and the backfill
OK_REPORT = {"ok": True, "problems": [], "checks": [{"name": "loudness", "ok": True}], "seconds": {"total": 0.1}}
CONTEXT = {"festival": "beachplease", "event": None, "recorded_at": None, "recorded_at_source": None, "candidates": 1}
EVENT_STEP = {"step": "event", "state": "done", "line": "Beach, Please! · Main Stage · Noaptea 4"}


@pytest.fixture
def fan(db) -> str:
    """A fan who owns the clips, on this test's migrated database."""
    return users.create_user("ana.popescu@gmail.com", "Costinesti-2026 drop")["id"]


def with_metrics(edl: dict) -> dict:
    """edit.edl.json as the orchestrator writes it: with compute_metrics in it."""
    return {**edl, "metrics": E.compute_metrics(E.parse(edl))}


def finished_clip(clip_id: str, user_id: str, run_dir, report: dict = OK_REPORT) -> dict:
    """A clip uploaded, then finished by the API with this report (clips.finish, as glow/api.py process() does)."""
    run_dir.mkdir(exist_ok=True)
    clips.create(clip_id, user_id, "clip.mp4", run_dir, CONTEXT, EVENT_STEP)
    clips.finish(clip_id, run_dir, report)
    return clips.get(clip_id)


def stored_features(db, clip_id: str):
    """edit_features as the database holds it: JSON text, or None for NULL."""
    raw = db.execute("SELECT edit_features FROM clips WHERE id = ?", (clip_id,)).fetchone()["edit_features"]
    return None if raw is None else json.loads(raw)


def test_finish_stores_the_features_of_an_ok_edit(db, fan, tmp_path, demo_edl):
    run_dir = finished_run(tmp_path / "c1", with_metrics(demo_edl), {"ok": True})
    clip = finished_clip("c1", fan, run_dir)
    expected = echo.edit_features(demo_edl, hook_json())
    assert (clip["status"], clip["ok"], clip["duration_s"]) == ("finished", True, 17.4)
    assert clip["edit_features"] == stored_features(db, "c1") == expected
    assert expected["hook_type"] == "scream_drop" and expected["official_bucket"] == "1–20%"


def test_a_failed_or_invalid_run_stores_null(db, fan, tmp_path, demo_edl, caplog):
    good = with_metrics(demo_edl)
    failed = {**OK_REPORT, "ok": False, "checks": [{"name": "loudness", "ok": False}]}
    finished_clip("not_ok", fan, finished_run(tmp_path / "not_ok", good), failed)              # the report says failed
    finished_clip("glow_not_ok", fan, finished_run(tmp_path / "glow_not_ok", good, {"ok": False}))
    bad = copy.deepcopy(demo_edl)                                                              # 33% fan
    bad["segments"] = [s for s in bad["segments"] if s["source"].startswith("official:")] + bad["segments"][:1]
    bad["overlays"] = []
    finished_clip("invalid", fan, finished_run(tmp_path / "invalid", with_metrics(bad)))
    broken = finished_run(tmp_path / "broken", good)                                          # features raise
    (broken / "hook.json").write_text(json.dumps({"hook": {"in_s": 1.0}}))                     # no "moment"
    finished_clip("broken", fan, broken)
    for clip_id in ("not_ok", "glow_not_ok", "invalid", "broken"):
        assert clips.get(clip_id)["status"] == "finished"                                    # the finish still happened
        assert stored_features(db, clip_id) is None, clip_id
    assert "edit features of" in caplog.text and "KeyError" in caplog.text                 # the error is logged


def test_backfill_fills_only_finished_ok_clips_without_features_and_is_idempotent(db, fan, tmp_path, demo_edl, capsys):
    good = with_metrics(demo_edl)
    # clips that finished before features were stored: their folders get the edit after the finish
    finished_clip("old_ok", fan, tmp_path / "old_ok")
    finished_run(tmp_path / "old_ok", good, {"ok": True})
    finished_clip("old_not_ok", fan, tmp_path / "old_not_ok", {**OK_REPORT, "ok": False})
    finished_run(tmp_path / "old_not_ok", good, {"ok": True})
    clips.create("failed", fan, "clip.mp4", finished_run(tmp_path / "failed", good), CONTEXT, EVENT_STEP)
    clips.fail("failed", "RuntimeError: boom")
    finished_clip("has_features", fan, tmp_path / "has_features")
    finished_run(tmp_path / "has_features", good)
    db.execute("UPDATE clips SET edit_features = '{\"kept\": true}' WHERE id = 'has_features'")
    finished_clip("old_invalid", fan, tmp_path / "old_invalid")                               # not a finished edit
    (tmp_path / "old_invalid" / "edit.edl.json").write_text(json.dumps(good))
    finished_clip("gone", fan, tmp_path / "gone")
    (tmp_path / "gone").rmdir()                                                              # its run folder is gone
    finished_clip("corrupt", fan, tmp_path / "corrupt")
    finished_run(tmp_path / "corrupt", good)
    (tmp_path / "corrupt" / "edit.edl.json").write_text("{not json")
    assert all(stored_features(db, c) is None for c in ("old_ok", "old_not_ok", "failed", "old_invalid", "gone", "corrupt"))

    assert echo.backfill() == {"filled": 1, "skipped": 1, "unreadable": 2}
    assert stored_features(db, "old_ok") == echo.edit_features(demo_edl, hook_json())
    assert stored_features(db, "has_features") == {"kept": True}
    assert all(stored_features(db, c) is None for c in ("old_not_ok", "failed", "old_invalid", "gone", "corrupt"))
    assert "clip gone: FileNotFoundError" in capsys.readouterr().err

    echo.main(["backfill"])                                                                   # again: nothing new
    assert capsys.readouterr().out == "backfill: 0 filled, 1 skipped (not a finished edit), 2 unreadable\n"
    assert stored_features(db, "old_ok") == echo.edit_features(demo_edl, hook_json())


# ------------------------------------------------------------------ 2. the simulated dataset
def test_same_seed_same_file(tmp_path):
    a, b = tmp_path / "a.csv", tmp_path / "b.csv"
    MOCK.main(["--rows", "600", "--seed", "7", "--out", str(a)])
    MOCK.main(["--rows", "600", "--seed", "7", "--out", str(b)])
    assert a.read_bytes() == b.read_bytes()
    MOCK.main(["--rows", "600", "--seed", "8", "--out", str(b)])
    assert a.read_bytes() != b.read_bytes()


def test_the_committed_csv_is_the_generators_output(tmp_path):
    out = tmp_path / "echo_mock.csv"
    MOCK.main(["--rows", "600", "--seed", "7", "--out", str(out)])
    assert (ROOT / "data" / "echo_mock.csv").read_bytes() == out.read_bytes()


def test_every_row_is_labelled_simulated_and_has_no_completion_rate():
    with open(ROOT / "data" / "echo_mock.csv", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
    assert reader.fieldnames[: len(OLD_HEADER)] == OLD_HEADER                  # the existing header is kept
    assert {"duration_s", "slow_motion", "festival"} <= set(reader.fieldnames)
    assert len(rows) == 600
    assert all(r["simulated"] == "1" for r in rows)
    assert all(r["completion_rate"] == "" for r in rows)
    assert {r["festival"] for r in rows} == set(echo.FESTIVALS)
    assert all(0 <= float(r["official_ratio"]) <= 0.4 and float(r["cut_len_s"]) <= float(r["duration_s"]) for r in rows)


def test_the_loader_refuses_a_row_not_marked_simulated(tmp_path):
    path = tmp_path / "bad.csv"
    MOCK.write(path, [{**MOCK.make(1, 7)[0], "simulated": 0}])
    with pytest.raises(ValueError, match="not marked simulated"):
        echo.load_simulated(path)


def test_the_simulated_panel_tells_the_invented_story():
    """The generator's invented effects show up: the scream at the drop leads, no strong moment trails."""
    out = echo.insights(echo.load_simulated(), "simulated")
    assert out["n_clips"] == 600 and out["simulated"] is True
    hooks = {g["value"]: g for g in out["dimensions"][0]["groups"]}
    assert hooks["scream_drop"]["vs_overall"] > 1 > hooks["none"]["vs_overall"]
    assert out["headline"] == {"dimension": "hook_type", "value": "scream_drop", "vs_overall": hooks["scream_drop"]["vs_overall"]}


# ------------------------------------------------------------------ 3. insights on a small fixed CSV
# views by hand: scream_drop 100..500 (median 300, n 5); singing 1000, 2000, 3000 (median 2000, n 3: too few);
# none 10, 20 (median 15). All 10: 10 20 100 200 300 | 400 500 1000 2000 3000 -> median (300 + 400) / 2 = 350.
# 15-30 s: views 300 400 500 1000 2000 -> median 500 -> 500 / 350 = 1.43, the headline (singing's 5.71 has n < 5).
FIXED = [
    # clip_id, cut_len_s, official_ratio, hook_type, views, shares, duration_s, slow_motion, festival
    ("t01", 1.5, 0.0, "scream_drop", 100, 10, 10.0, 0, "beachplease"),
    ("t02", 1.5, 0.0, "scream_drop", 200, 20, 10.0, 0, "beachplease"),
    ("t03", 1.5, 0.0, "scream_drop", 300, 30, 20.0, 1, "beachplease"),
    ("t04", 1.5, 0.1, "scream_drop", 400, 40, 20.0, 1, "beachplease"),
    ("t05", 1.5, 0.1, "scream_drop", 500, 50, 20.0, 0, "beachplease"),
    ("t06", 1.5, 0.1, "singing", 1000, 100, 20.0, 0, "beachplease"),
    ("t07", 1.5, 0.3, "singing", 2000, 200, 20.0, 0, "galaxia"),
    ("t08", 1.5, 0.3, "singing", 3000, 300, 10.0, 0, "galaxia"),
    ("t09", 1.5, 0.3, "none", 10, 1, 10.0, 0, "galaxia"),
    ("t10", 1.5, 0.3, "none", 20, 2, 10.0, 0, "galaxia"),
]


@pytest.fixture
def fixed_rows(tmp_path) -> list[dict]:
    path = tmp_path / "fixed.csv"
    MOCK.write(path, [{"clip_id": c, "cut_len_s": cl, "official_ratio": o, "hook_type": h, "views": v, "completion_rate": "",
                       "shares": s, "simulated": 1, "duration_s": d, "slow_motion": sm, "festival": fe}
                      for c, cl, o, h, v, s, d, sm, fe in FIXED])
    return echo.load_simulated(path)


def groups(out: dict, key: str) -> dict:
    return {g["value"]: g for d in out["dimensions"] if d["key"] == key for g in d["groups"]}


def test_medians_counts_and_low_sample(fixed_rows):
    out = echo.insights(fixed_rows, "simulated")
    assert out["n_clips"] == 10 and out["min_n"] == 5
    assert out["overall"] == {"median_views": 350, "median_shares": 35}
    hooks = groups(out, "hook_type")
    assert list(hooks) == ["scream_drop", "singing", "none"]                  # panel order; groups without clips left out
    assert hooks["scream_drop"] == {"value": "scream_drop", "label": "țipătul de la drop", "n": 5, "median_views": 300,
                                    "median_shares": 30, "vs_overall": 0.86, "low_sample": False}
    assert (hooks["singing"]["median_views"], hooks["singing"]["vs_overall"], hooks["singing"]["low_sample"]) == (2000, 5.71, True)
    assert (hooks["none"]["median_views"], hooks["none"]["median_shares"]) == (15, 2)   # shares 1, 2 -> 1.5 -> 2 (half up)
    assert groups(out, "slow_motion")["true"]["n"] == 2 and groups(out, "slow_motion")["false"]["n"] == 8
    assert {k: g["n"] for k, g in groups(out, "official_bucket").items()} == {"0%": 3, "1–20%": 3, "21–40%": 4}


def test_headline_is_the_largest_ratio_with_enough_clips(fixed_rows):
    out = echo.insights(fixed_rows, "simulated")
    assert groups(out, "duration_bucket")["15–30 s"]["median_views"] == 500
    assert out["headline"] == {"dimension": "duration_bucket", "value": "15–30 s", "vs_overall": 1.43}
    assert echo.insights(fixed_rows, "simulated", min_n=11)["headline"] is None   # every group too small


def rows_of(*groups: tuple[str, float, int, int], simulated: bool = True) -> list[dict]:
    """(hook_type, cut_len_s, views, how many clips): everything else the same for every clip."""
    return [echo.insight_row({"hook_type": hook, "duration_bucket": "≤15 s", "cut_len_bucket": echo.cut_len_bucket(cut),
                              "official_bucket": "0%", "slow_motion": False}, views, views // 10, "beachplease",
                             simulated=simulated)
            for hook, cut, views, n in groups for _ in range(n)]


def test_no_headline_when_nothing_beats_the_average():
    """5 screams at 10 views, 4 singing at 1000: overall median 10. The screams are x1.0, singing is too small."""
    out = echo.insights(rows_of(("scream", 1.5, 10, 5), ("singing", 1.5, 1000, 4)), "simulated")
    hooks = groups(out, "hook_type")
    assert (hooks["scream"]["vs_overall"], hooks["singing"]["low_sample"]) == (1.0, True)
    assert out["headline"] is None


def test_a_tie_goes_to_the_first_in_panel_order():
    # across dimensions: the same 5 clips are scream_drop (hook_type) and 1-2 s (cut_len_bucket), both x1.33
    out = echo.insights(rows_of(("scream_drop", 1.5, 200, 5), ("none", 3.0, 100, 5)), "simulated")
    assert groups(out, "hook_type")["scream_drop"]["vs_overall"] == groups(out, "cut_len_bucket")["1–2 s"]["vs_overall"] == 1.33
    assert out["headline"] == {"dimension": "hook_type", "value": "scream_drop", "vs_overall": 1.33}
    # inside one dimension: scream and singing both x30 (overall median 10), scream comes first in the panel
    out = echo.insights(rows_of(("singing", 1.5, 300, 5), ("scream", 1.5, 300, 5), ("none", 1.5, 10, 11)), "simulated")
    assert out["headline"] == {"dimension": "hook_type", "value": "scream", "vs_overall": 30.0}


def test_one_festivals_simulated_headline_needs_20_clips_in_and_out_of_the_group():
    """10 screams at 1000 views among 40 clips: x10, but only 10 clips. Fine for all festivals and for real data; not
    for one festival's slice of the simulated data, where groups that small headline on noise."""
    groups_ = (("scream", 1.5, 1000, 10), ("none", 1.5, 100, 30))
    scream = {"dimension": "hook_type", "value": "scream", "vs_overall": 10.0}
    assert echo.insights(rows_of(*groups_), "simulated")["headline"] == scream
    assert echo.insights(rows_of(*groups_, simulated=False), "real", "beachplease")["headline"] == scream
    sliced = echo.insights(rows_of(*groups_), "simulated", "beachplease")
    assert sliced["headline"] is None
    g = groups(sliced, "hook_type")["scream"]
    assert (g["n"], g["vs_overall"], g["low_sample"]) == (10, 10.0, False)        # still listed, not greyed
    # 25 screams of 40 (13 at 2000, 12 at 500; overall median 500): x4, enough inside, but only 15 clips outside
    big = rows_of(("scream", 1.5, 2000, 13), ("scream", 1.5, 500, 12), ("none", 1.5, 100, 15))
    assert echo.insights(big, "simulated")["headline"] == {"dimension": "hook_type", "value": "scream", "vs_overall": 4.0}
    assert echo.insights(big, "simulated", "beachplease")["headline"] is None
    assert echo.insights(rows_of(("scream", 1.5, 1000, 20), ("none", 1.5, 100, 40)), "simulated", "beachplease")["headline"] == \
        {"dimension": "hook_type", "value": "scream", "vs_overall": 10.0}


@pytest.mark.parametrize("festival, headline", [
    (None, ("hook_type", "scream_drop", 1.33)), ("beachplease", ("hook_type", "scream_drop", 1.48)),
    ("galaxia", ("duration_bucket", "15–30 s", 1.44)), ("nebulax", ("cut_len_bucket", "1–2 s", 1.43)),
    ("stardust", ("cut_len_bucket", "1–2 s", 1.1)), ("retrograde", ("official_bucket", "1–20%", 1.36)),
    ("rockdays", None), ("zilelemarii", None), ("kpopdays", None),
])
def test_simulated_headlines_per_festival(festival, headline):
    """Each agrees with the generator's invented effects; kpopdays no longer headlines 0% official (effect 0.85)."""
    h = echo.insights(echo.load_simulated(), "simulated", festival)["headline"]
    assert (h and (h["dimension"], h["value"], h["vs_overall"])) == headline


def test_dimensions_keys_and_labels_match_the_staff_panel(fixed_rows):
    out = echo.insights(fixed_rows, "simulated")
    assert [(d["key"], d["label"]) for d in out["dimensions"]] == [
        ("hook_type", "Deschiderea"), ("duration_bucket", "Lungimea clipului"), ("cut_len_bucket", "Lungimea medie a cadrului"),
        ("official_bucket", "Imagini oficiale"), ("slow_motion", "Slow motion")]
    assert list(out) == ["source", "simulated", "festival", "n_clips", "min_n", "overall", "dimensions", "headline"]


@pytest.mark.parametrize("a, b, ratio", [(45000, 40000, 1.13), (40128, 30140, 1.33), (300, 350, 0.86), (1, 8, 0.13),
                                         (1005, 1000, 1.01), (1004, 1000, 1.0)])
def test_vs_overall_rounds_half_up(a, b, ratio):
    assert echo._ratio(a, b) == ratio


def test_festival_filter(fixed_rows):
    out = echo.insights(fixed_rows, "simulated", festival="galaxia")
    assert out["festival"] == "galaxia" and out["n_clips"] == 4
    assert out["overall"] == {"median_views": 1010, "median_shares": 101}       # 10 20 2000 3000
    assert list(groups(out, "hook_type")) == ["singing", "none"]
    assert out["headline"] is None                                              # 4 clips: every group under min_n
    empty = echo.insights(fixed_rows, "simulated", festival="kpopdays")
    assert (empty["n_clips"], empty["overall"], empty["dimensions"], empty["headline"]) == (0, None, [], None)
    with pytest.raises(echo.UnknownFestival):
        echo.insights(fixed_rows, "simulated", festival="untold")


def test_real_without_posts():
    assert echo.insights([], "real") == {"source": "real", "simulated": False, "festival": None, "n_clips": 0, "min_n": 5,
                                         "overall": None, "dimensions": [], "headline": None}


def test_simulated_rows_are_refused_as_real(fixed_rows):
    """Simulated stats never count as real (card, US-11), whoever builds the rows."""
    assert all(r["simulated"] is True for r in fixed_rows)
    with pytest.raises(ValueError, match="never count as real"):
        echo.insights(fixed_rows, "real")
    with pytest.raises(ValueError, match="never count as real"):
        echo.insights(fixed_rows[:3] + [{**fixed_rows[3], "simulated": False}], "simulated")
    with pytest.raises(ValueError, match="never count as real"):
        echo.insights([{k: v for k, v in fixed_rows[0].items() if k != "simulated"}], "real")   # unlabelled
    with pytest.raises(ValueError):
        echo.insights(fixed_rows, "tiktok")


def test_real_rows_are_labelled_real():
    features = {"hook_type": "scream", "duration_bucket": "≤15 s", "cut_len_bucket": "1–2 s", "official_bucket": "0%",
                "slow_motion": False}
    rows = [echo.insight_row(features, 1000 * i, 10 * i, "galaxia", simulated=False) for i in range(1, 6)]
    assert all(r["simulated"] is False for r in rows)
    out = echo.insights(rows, "real")
    assert (out["source"], out["simulated"], out["n_clips"], out["overall"]) == \
        ("real", False, 5, {"median_views": 3000, "median_shares": 30})


def _keys_and_strings(x):
    if isinstance(x, dict):
        for k, v in x.items():
            yield k
            yield from _keys_and_strings(v)
    elif isinstance(x, list):
        for v in x:
            yield from _keys_and_strings(v)
    elif isinstance(x, str):
        yield x


def test_no_completion_rate_anywhere(fixed_rows):
    for out in (echo.insights(fixed_rows, "simulated"), echo.insights(echo.load_simulated(), "simulated"),
                echo.insights([], "real")):
        assert not any("completion" in s for s in _keys_and_strings(out))


def test_cli_prints_the_contract_json(capsys):
    echo.main(["insights", "--source", "simulated", "--festival", "beachplease"])
    assert json.loads(capsys.readouterr().out) == echo.insights(echo.load_simulated(), "simulated", "beachplease")
    echo.main(["insights", "--source", "real"])
    assert json.loads(capsys.readouterr().out) == echo.insights([], "real")
