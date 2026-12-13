"""scripts/timings.py (BE-29) on fake reports: orchestrator.run / run_crew / run_choir are replaced by stand-ins that
return the report's "seconds" and advance a fake clock, so every test is fast and needs no footage.

  table + JSON   one row per clip, cold / warm medians, steps that add up to the wall time, the slowest step
  cold cache     a new empty folder inside --out, warm reads it back; runs/cache/ref is never seen or changed
  load           a run is flagged busy when the load average is high, and the table says so
  verdict        PASS within 120 s, FAIL over it with the slowest step named; an agent that gives up is an ERROR row
"""
import json
import os
from pathlib import Path

import pytest

from glow import orchestrator, refcache
from scripts import timings as T

SINGLE = {"constant_fps": 0.1, "sync": 2.5, "sent": 1.5, "pow": 3.0, "hook": 0.05, "render": 6.0, "verify": 4.0}
OTHER_S = 0.25                       # what the fake run spends outside its steps (EDL writing and validation)


@pytest.fixture
def chain(tmp_path, monkeypatch):
    """Fake clips, metadata and orchestrator. chain["seconds"][stem] sets a clip's step seconds (cold); warm runs take
    half of sync and pow (read from the cache). chain["calls"] records every call with the cache folder it saw."""
    clips = tmp_path / "clips"
    clips.mkdir()
    for name in ("fan_a.mp4", "fan_b.mp4", "notes.txt", ".hidden.mp4"):
        (clips / name).write_bytes(b"")
    meta = tmp_path / "metadata.json"
    meta.write_text(json.dumps({"_note": "SIMULATED: synthetic concert"}))
    shared = tmp_path / "shared_ref_cache"                  # stands in for runs/cache/ref
    (shared / "abc" / "fingerprint-v1").mkdir(parents=True)
    sentinel = shared / "abc" / "fingerprint-v1" / "all.npz"
    sentinel.write_bytes(b"cached")
    monkeypatch.setattr(refcache, "CACHE_DIR", shared)
    monkeypatch.setattr(refcache, "_HASHES", {})

    now = [1000.0]
    monkeypatch.setattr(T, "clock", lambda: now[0])
    monkeypatch.setattr(os, "getloadavg", lambda: (1.0, 1.0, 1.0))
    monkeypatch.setattr(T, "length_s", lambda p: None if p is None else 9.5 if Path(p).name == "final.mp4" else 12.0)
    state = {"seconds": {}, "calls": [], "clips": clips, "meta": meta, "shared": shared, "sentinel": sentinel,
             "sentinel_mtime": sentinel.stat().st_mtime_ns, "now": now, "out": tmp_path / "out"}

    def report(name, run_dir, flow, extra=None):
        cache = refcache.CACHE_DIR
        cold = not any(cache.iterdir())
        state["calls"].append({"flow": flow, "name": name, "cache_dir": cache, "cold": cold,
                               "hashes_empty": not refcache._HASHES})
        (cache / f"{name}.npz").write_bytes(b"x")             # what the chain would store
        refcache._HASHES[("ref",)] = "sha"                     # what it would remember in memory
        seconds = dict(state["seconds"].get(name, SINGLE))
        if not cold:
            seconds = {k: round(v / 2, 2) if k in ("sync", "pow") else v for k, v in seconds.items()}
        now[0] += sum(seconds.values()) + OTHER_S
        run_dir = Path(run_dir)
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "final.mp4").write_bytes(b"")
        return {"seconds": {**seconds, "total": round(sum(seconds.values()), 2)}, "ok": True, "problems": [],
                "video": str(run_dir / "final.mp4"), "cache": {"hits": 0 if cold else 3, "misses": 3 if cold else 0},
                **(extra or {})}

    def run(clip, run_dir=None, log=print, metadata_path=None, **_):
        assert Path(metadata_path) == meta
        return report(Path(clip).stem, run_dir, "single")

    def run_crew(clips_, run_dir=None, log=print, metadata_path=None, **_):
        return report("crew", run_dir, "crew", {"clips": [str(c) for c in clips_]})

    def run_choir(clips_, part, run_dir=None, log=print, metadata_path=None, **_):
        assert part == {"section": "chorus"}
        return report("choir", run_dir, "choir", {"clips": [str(c) for c in clips_]})

    monkeypatch.setattr(orchestrator, "run", run)
    monkeypatch.setattr(orchestrator, "run_crew", run_crew)
    monkeypatch.setattr(orchestrator, "run_choir", run_choir)
    state["main"] = lambda *args: T.main([str(clips), "--metadata", str(meta), "--out", str(state["out"]),
                                          "--label", "test laptop", *args])
    return state


def test_table_and_json_from_fake_reports(chain, capsys):
    result = chain["main"]("--flows", "single", "--no-warmup")

    assert [r["name"] for r in result["rows"]] == ["fan_a", "fan_b"]      # notes.txt and .hidden.mp4 left out
    assert result["footage"] == "synthetic (simulated)" and result["machine"]["label"] == "test laptop"
    for key in ("cpu", "cores", "ram_gb", "os", "docker", "commit", "code_sha256"):
        assert key in result["machine"]
    row = result["rows"][0]
    cold, warm = row["runs"]
    assert (cold["cache"], warm["cache"]) == ("cold", "warm")
    assert cold["seconds"] == SINGLE and "total" not in cold["seconds"]
    assert cold["steps_total_s"] == pytest.approx(sum(SINGLE.values()), abs=0.01)
    assert cold["wall_s"] == pytest.approx(cold["steps_total_s"] + OTHER_S, abs=0.01)
    assert cold["other_s"] == pytest.approx(OTHER_S, abs=0.01)
    assert warm["seconds"]["sync"] == 1.25 and warm["wall_s"] < cold["wall_s"]
    assert (row["clip_s"], cold["edit_s"]) == (12.0, 9.5)
    s = row["summary"]
    assert s["cold"]["wall_s"] == cold["wall_s"] and s["warm"]["wall_s"] == warm["wall_s"]
    assert (s["slowest_step"], s["slowest_s"], s["verdict"]) == ("render", 6.0, "PASS")
    assert result["slowest_step"] == "render" and result["over_target"] == []

    saved = json.loads((chain["out"] / "timings.json").read_text())
    assert saved["rows"][1]["summary"]["verdict"] == "PASS"
    md = (chain["out"] / "timings.md").read_text()
    assert md in capsys.readouterr().out
    head = next(line for line in md.splitlines() if line.startswith("| clip"))
    for col in ("length", "edit", "cold total", "warm total", "constant_fps", "sync", "sent", "pow", "hook", "render",
                "verify", "other", "slowest step", "≤ 120 s", "load"):
        assert f" {col} |" in head
    fan_a = next(line for line in md.splitlines() if line.startswith("| fan_a"))
    assert "| 2.5 / 1.2 |" in fan_a and "render (6.0 s)" in fan_a and "| PASS |" in fan_a
    assert "test laptop" in md and "synthetic (simulated)" in md and "Over 2 minutes: none." in md


def test_cold_cache_is_a_temp_folder_and_runs_cache_ref_is_never_touched(chain):
    files_before = sorted(p for p in chain["shared"].rglob("*"))
    refcache._HASHES[("ref",)] = "sha"
    chain["main"]("--flows", "single", "--no-warmup", "--runs", "2")

    calls = chain["calls"]
    assert [(c["name"], c["cold"]) for c in calls] == [("fan_a", True), ("fan_a", False)] * 2 + \
        [("fan_b", True), ("fan_b", False)] * 2
    for cold, warm in zip(calls[::2], calls[1::2], strict=True):
        assert cold["cache_dir"] == warm["cache_dir"]                       # warm reads what cold stored
        assert cold["cache_dir"].is_relative_to(chain["out"])
        assert cold["hashes_empty"] and not warm["hashes_empty"]            # as a freshly started server
    assert len({c["cache_dir"] for c in calls}) == 4                        # a new empty folder per cold run
    assert all(c["cache_dir"] != chain["shared"] for c in calls)
    assert refcache.CACHE_DIR == chain["shared"]                            # put back afterwards
    assert sorted(p for p in chain["shared"].rglob("*")) == files_before
    assert chain["sentinel"].stat().st_mtime_ns == chain["sentinel_mtime"]
    assert not (chain["out"] / "_cache").exists()                           # the temporary caches are removed


def test_runs_are_flagged_busy_under_load(chain, monkeypatch):
    monkeypatch.setattr(os, "getloadavg", lambda: (12.0, 9.0, 6.0))
    result = chain["main"]("--flows", "single", "--no-warmup", "--busy-load", "4")
    assert all(r["busy"] for row in result["rows"] for r in row["runs"])
    assert all(row["summary"]["busy"] for row in result["rows"])
    assert result["load"]["before"] == [12.0, 9.0, 6.0]
    fan_a = next(line for line in (chain["out"] / "timings.md").read_text().splitlines() if line.startswith("| fan_a"))
    assert fan_a.endswith("| 12.0–12.0 busy |")


def test_quiet_runs_are_not_busy(chain):
    result = chain["main"]("--flows", "single", "--no-warmup", "--busy-load", "4")
    assert not any(r["busy"] for row in result["rows"] for r in row["runs"])
    assert "busy |" not in (chain["out"] / "timings.md").read_text()


def test_busy_rule():
    assert T.is_busy([4.5, 1, 1], [1, 1, 1], 4.0)          # others were running before
    assert T.is_busy([1, 1, 1], [8.5, 1, 1], 4.0)          # others started during the run
    assert not T.is_busy([3.9, 9, 9], [7.9, 9, 9], 4.0)    # the run's own load after it is allowed


def test_a_clip_over_two_minutes_fails_and_names_its_slowest_step(chain):
    chain["seconds"]["fan_b"] = {**SINGLE, "sent": 40.0, "render": 85.0}
    result = chain["main"]("--flows", "single", "--no-warmup")
    a, b = (row["summary"] for row in result["rows"])
    assert a["verdict"] == "PASS" and a["max_wall_s"] <= 120
    assert b["verdict"] == "FAIL" and b["max_wall_s"] > 120
    assert (b["slowest_step"], b["slowest_s"]) == ("render", 85.0)
    assert result["over_target"] == ["fan_b"] and result["slowest_step"] == "render"
    md = (chain["out"] / "timings.md").read_text()
    assert "| FAIL |" in next(line for line in md.splitlines() if line.startswith("| fan_b"))
    assert "Over 2 minutes: fan_b (" in md and "slowest step render)" in md


def test_exactly_120_seconds_passes(chain):
    chain["seconds"]["fan_a"] = {"sync": 60.0, "render": 60.0 - OTHER_S}
    result = chain["main"]("--flows", "single", "--no-warmup")
    assert result["rows"][0]["summary"]["max_wall_s"] == 120.0
    assert result["rows"][0]["summary"]["verdict"] == "PASS"


def test_medians_over_runs(chain, monkeypatch):
    renders = iter([6.0, 6.0, 9.0, 9.0, 3.0, 3.0])          # cold, warm of run 1, 2, 3
    real_run = orchestrator.run

    def varying(clip, **kw):
        chain["seconds"]["fan_a"] = {**SINGLE, "render": next(renders)}
        return real_run(clip, **kw)

    monkeypatch.setattr(orchestrator, "run", varying)
    result = T.main([str(chain["clips"] / "fan_a.mp4"), "--metadata", str(chain["meta"]), "--out", str(chain["out"]),
                     "--flows", "single", "--no-warmup", "--runs", "3"])
    row = result["rows"][0]
    assert len(row["runs"]) == 6
    assert row["summary"]["cold"]["seconds"]["render"] == 6.0
    assert row["summary"]["max_wall_s"] == max(r["wall_s"] for r in row["runs"])


def test_crew_and_choir_rows(chain):
    for name in ("fan_c.mp4", "fan_d.mp4"):
        (chain["clips"] / name).write_bytes(b"")
    result = chain["main"]("--no-warmup", "--crew-size", "3")
    rows = {r["name"]: r for r in result["rows"]}
    assert list(rows) == ["fan_a", "fan_b", "fan_c", "fan_d", "crew", "choir"]
    assert [Path(c).name for c in rows["crew"]["clips"]] == ["fan_a.mp4", "fan_b.mp4", "fan_c.mp4"]
    assert len(rows["choir"]["clips"]) == 4 and rows["choir"]["clip_s"] == 48.0
    assert rows["crew"]["flow"] == "crew" and rows["crew"]["summary"]["verdict"] == "PASS"
    md = (chain["out"] / "timings.md").read_text()
    assert "| CREW (3 clips, total length) |" in md and "| CHOIR (4 clips, total length) |" in md


def test_an_agent_that_gives_up_is_an_error_row(chain, monkeypatch):
    from glow.agents.crew import CrewError

    def no_crew(clips_, **_):
        raise CrewError("fewer than 2 clips placed on the concert", [])

    monkeypatch.setattr(orchestrator, "run_crew", no_crew)
    result = chain["main"]("--no-warmup", "--flows", "single,crew")
    crew = result["rows"][-1]["summary"]
    assert crew["verdict"] == "ERROR" and crew["errors"] == ["CrewError: fewer than 2 clips placed on the concert"]
    assert [r["summary"]["verdict"] for r in result["rows"][:2]] == ["PASS", "PASS"]
    assert "ERROR: CrewError: fewer than 2 clips" in (chain["out"] / "timings.md").read_text()


def test_steps_missing_from_the_report_are_named(chain, monkeypatch):
    real_run = orchestrator.run

    def invalid_edit(clip, **kw):                     # the EDL had problems: no render, no verify
        chain["seconds"][Path(clip).stem] = {k: v for k, v in SINGLE.items() if k not in ("render", "verify")}
        report = real_run(clip, **kw)
        report.update(ok=False, problems=["fan footage is 40% of the clip (minimum 60%)"], video=None)
        return report

    monkeypatch.setattr(orchestrator, "run", invalid_edit)
    result = chain["main"]("--flows", "single", "--no-warmup")
    s = result["rows"][0]["summary"]
    assert s["missing_steps"] == ["render", "verify"] and not s["ok"]
    md = (chain["out"] / "timings.md").read_text()
    assert "Steps missing from the report" in md and "fan_a single: render, verify" in md
    assert "(a check failed)" in md


def test_warmup_is_timed_but_not_in_the_table(chain):
    result = chain["main"]("--flows", "single")
    assert result["warmup"]["wall_s"] > 0 and result["warmup"]["run_dir"].endswith("_warmup")
    assert [c["name"] for c in chain["calls"]][:1] == ["fan_a"] and len(chain["calls"]) == 5
    assert [r["name"] for r in result["rows"]] == ["fan_a", "fan_b"]
    assert "warm-up, not in the table" in (chain["out"] / "timings.md").read_text()


def test_footage_label(tmp_path):
    meta = tmp_path / "metadata.json"
    meta.write_text(json.dumps({"_note": "SIMULATED: synthetic concert rendered by web/tools/footage"}))
    assert T.footage_label(meta)[0] == "synthetic (simulated)"
    meta.write_text(json.dumps({"event": "Beach, Please! 2027"}))
    assert T.footage_label(meta) == ("real", None)
    assert T.footage_label(tmp_path / "missing.json") == ("real", None)


def test_find_clips_takes_files_and_folders(tmp_path):
    for name in ("b.MOV", "a.mp4", "readme.md", ".x.mp4"):
        (tmp_path / name).write_bytes(b"")
    assert [p.name for p in T.find_clips([str(tmp_path)])] == ["a.mp4", "b.MOV"]
    assert [p.name for p in T.find_clips([str(tmp_path / "b.MOV"), str(tmp_path / "a.mp4")])] == ["b.MOV", "a.mp4"]
    with pytest.raises(SystemExit):
        T.find_clips([str(tmp_path / "nothing")])


def test_commit_from_the_environment(monkeypatch):
    monkeypatch.setenv("GLOW_GIT_COMMIT", "d068cfda12ec-dirty")
    assert T.commit() == "d068cfda12ec-dirty"
