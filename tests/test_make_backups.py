"""scripts/make_backups.py (BE-28): the manifest, the refusal of a backup that fails a check, the swap that puts the
older backup back when any part fails, --check, the labelled copy, the footage guard, the git commit and the
git-ignore of everything it writes.

Most tests replace the orchestrator (and the ffmpeg-made labelled copy) with fakes that write a run folder shaped like
a real one, so they need no footage and take milliseconds. test_labelled_copy_* makes a real labelled copy of a
1-second test pattern, and test_replay_has_what_the_studio_reads runs fan_01 for real (needs footage)."""
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from glow import orchestrator as O
from scripts import make_backups as MB
from tests.conftest import ROOT, needs_footage

SIMULATED = "SIMULATED: synthetic concert rendered by web/tools/footage; placeholder until we film our mini-event."
EVENT = "Beach, Please! 2026 (test mini-event)"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
CHECKS = [{"name": "resolution", "ok": True, "detail": "1080x1920 (expected 1080x1920)"},
          {"name": "sound in place", "ok": True, "detail": "12 segments, largest offset 0.0 ms (max 1.0 ms)"},
          {"name": "loudness", "ok": True, "detail": "-15.2 LUFS (target -15.0 +-1.0)"}]
DEFAULT_CALLS = [("solo", ["fan_01.mp4"], None, "metadata.json"),
                 ("choir", [f"fan_0{i}.mp4" for i in range(1, 7)], {"section": "chorus"}, "metadata.json"),
                 ("crew", ["fan_01.mp4", "fan_02.mp4"], None, "metadata.json")]


def write_footage(root: Path, note: str = SIMULATED) -> None:
    """A footage/ folder with tiny stand-in files and a metadata.json like scripts/use_synthetic_footage.py's."""
    for name in [f"fans/fan_0{i}.mp4" for i in range(1, 7)] + ["official/stage_cam.mp4", "official/drone.mp4"]:
        (root / "footage" / name).parent.mkdir(parents=True, exist_ok=True)
        (root / "footage" / name).write_bytes(f"stand-in {name}".encode())
    metadata = {"event": EVENT, "reference_audio": "footage/official/stage_cam.mp4"}
    if note:
        metadata["_note"] = note
    (root / "footage" / "metadata.json").write_text(json.dumps(metadata))


def fake_run(kind: str, calls: list, fail: dict):
    """A stand-in for orchestrator.run / run_crew / run_choir: writes the files a real run writes, sends its events,
    returns its report. fail[kind]: "check" (a glow.verify check fails), "edl" (invalid EDL), an exception, or a
    function called at the end of the run (to change the world while the step runs)."""
    def run(clips, part=None, *, run_dir, on_step, log, metadata_path):
        clips = [clips] if kind == "solo" else list(clips)
        calls.append((kind, [Path(c).name for c in clips], part, Path(metadata_path).name))
        if isinstance(fail.get(kind), Exception):
            raise fail[kind]
        run_dir = Path(run_dir)
        run_dir.mkdir(parents=True)
        for step in ("sync", "sent", "pow" if kind == "solo" else kind, "hook", "render", "verify"):
            on_step({"step": step, "state": "started"})
            on_step({"step": step, "state": "done", "line": f"{step.upper()}: fake"})
        log("HOOK: fake")
        (run_dir / "final.mp4").write_bytes(f"rendered {kind}".encode())
        sources = {f"fan:{Path(c).name}": {"path": f"footage/fans/{Path(c).name}", "kind": "fan"} for c in clips}
        if kind == "solo":
            sources["official:drone.mp4"] = {"path": "footage/official/drone.mp4", "kind": "official"}
        (run_dir / "edit.edl.json").write_text(json.dumps({"output": {"width": 1080, "height": 1920}, "sources": sources,
                                                           "metrics": {"duration_s": 16.6}}))
        for name in ("hook.json", "glow.json", "verify.json"):
            (run_dir / name).write_text(json.dumps({"agent": name}))
        if kind == "solo":
            for name in ("sync.json", "sent.json", "pow.json"):
                (run_dir / name).write_text(json.dumps({"agent": name}))
        else:
            keys = [f"fan:{Path(c).name}" for c in clips]
            (run_dir / f"{kind}.json").write_text(json.dumps({"clips": [{"key": k} for k in keys], "soundtrack": keys[1]}))
            for i, c in enumerate(clips):
                phone = run_dir / "clips" / f"{i + 1:02d}_{Path(c).stem}"
                phone.mkdir(parents=True)
                for name in MB.PHONE_FILES:
                    (phone / name).write_text(json.dumps({"agent": name, "phone": Path(c).stem}))
        checks = [dict(c) for c in CHECKS]
        if fail.get(kind) == "check":
            checks[1] = {"name": "sound in place", "ok": False, "detail": "largest offset 3.2 ms (max 1.0 ms)"}
        problems = ["fan footage is 40% of the clip (at least 60%)"] if fail.get(kind) == "edl" else []
        report = {"lines": ["HOOK: fake"], "seconds": {"total": 1.0}, "problems": problems,
                  "ok": not problems and all(c["ok"] for c in checks)}
        if not problems:
            report["checks"] = checks
        if kind == "choir":
            report["part"] = {"section": "chorus", "from_s": 14.0, "to_s": 19.6}
        if callable(fail.get(kind)):
            fail[kind]()
        return report
    return run


def fake_labelled(src: Path, dst: Path, lines: list[str], size: tuple[int, int], work: Path) -> Path:
    """Stand-in for the ffmpeg-made labelled copy: the source's bytes with the badge's text after them."""
    tmp = MB.staging(dst, "tmp")
    tmp.write_bytes(src.read_bytes() + b" + badge: " + " / ".join(lines).encode())
    return tmp


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A stand-in repo folder for the script (ROOT), with the synthetic footage stand-ins and fake runs."""
    write_footage(tmp_path)
    (tmp_path / "demo").mkdir()
    monkeypatch.setattr(MB, "ROOT", tmp_path)
    monkeypatch.setenv("GLOW_GIT_COMMIT", COMMIT)
    monkeypatch.setattr(MB, "stage_labelled", fake_labelled)
    calls: list = []
    fail: dict = {}
    for kind, name in (("solo", "run"), ("crew", "run_crew"), ("choir", "run_choir")):
        monkeypatch.setattr(O, name, fake_run(kind, calls, fail))
    return {"root": tmp_path, "demo": tmp_path / "demo", "calls": calls, "fail": fail}


def manifest(repo) -> dict:
    return json.loads((repo["demo"] / "backups.json").read_text())


def older_solo(demo: Path) -> dict:
    """An older solo backup in demo/ (video, labelled copy, replay) and its manifest entry, as a run left them."""
    (demo / "backup_render.mp4").write_bytes(b"older solo backup")
    (demo / "backup_render.labelled.mp4").write_bytes(b"older labelled solo backup")
    (demo / "replay" / "solo").mkdir(parents=True)
    (demo / "replay" / "solo" / "hook.json").write_text("older hook")
    older = {"step": "solo", "file": "demo/backup_render.mp4", "sha256": MB.sha256(demo / "backup_render.mp4"),
             "made_at": "2026-12-12T20:00:00Z"}
    (demo / "backups.json").write_text(json.dumps({"backups": {"solo": older}}))
    return older


def assert_older_solo_kept(repo, older: dict) -> None:
    demo = repo["demo"]
    assert (demo / "backup_render.mp4").read_bytes() == b"older solo backup"
    assert (demo / "backup_render.labelled.mp4").read_bytes() == b"older labelled solo backup"
    assert (demo / "replay" / "solo" / "hook.json").read_text() == "older hook"
    assert sorted(p.name for p in (demo / "replay" / "solo").iterdir()) == ["hook.json"]
    assert manifest(repo)["backups"]["solo"] == older


# ------------------------------------------------------------------------------------------------ the normal run
def test_writes_the_three_backups_their_labelled_copies_replay_and_the_manifest(repo):
    assert MB.main([]) == 0
    demo, root = repo["demo"], repo["root"]
    assert repo["calls"] == DEFAULT_CALLS          # the same phones as tests/test_crew.py and tests/test_choir.py
    m = manifest(repo)
    assert m["label"] == "înregistrare de rezervă" and "never" in m["_note"] and "--check" in m["_note"]
    assert list(m["backups"]) == ["solo", "choir", "crew"]
    numbers = {"solo": "1-3", "choir": "4", "crew": "4b"}                   # CLAUDE.md §10's numbers, CREW is 4b
    for step, video in (("solo", "backup_render"), ("crew", "backup_crew"), ("choir", "backup_choir")):
        e = m["backups"][step]
        assert (demo / f"{video}.mp4").read_bytes() == f"rendered {step}".encode()     # the checked render, unchanged
        assert e["file"] == f"demo/{video}.mp4" and e["step"] == step and e["label"] == "înregistrare de rezervă"
        assert e["demo_step"] == numbers[step]
        assert e["bytes"] == (demo / f"{video}.mp4").stat().st_size and e["sha256"] == MB.sha256(demo / f"{video}.mp4")
        lab = e["labelled"]
        assert lab["file"] == f"demo/{video}.labelled.mp4" and lab["badge"] == "ÎNREGISTRARE DE REZERVĂ · filmări simulate"
        assert (demo / f"{video}.labelled.mp4").read_bytes() == \
            f"rendered {step} + badge: ÎNREGISTRARE DE REZERVĂ / filmări simulate".encode()
        assert lab["sha256"] == MB.sha256(demo / f"{video}.labelled.mp4")
        assert e["simulated"] is True and e["footage"]["simulated"] is True and e["footage"]["kind"] == "synthetic"
        assert e["footage"]["note"] == SIMULATED and e["footage"]["event"] == EVENT
        assert e["made_at"].endswith("Z") and datetime.fromisoformat(e["made_at"]).utcoffset().total_seconds() == 0
        assert (e["git_commit"], e["git_dirty"], e["plan"]) == (COMMIT, None, "rules")   # a bare sha says no more
        assert e["verify"] == {"ok": True, "checks": CHECKS}
        assert e["duration_s"] == 16.6
        for f in [*e["footage"]["clips"], e["footage"]["reference"], e["footage"]["metadata"], *e["footage"]["official"]]:
            assert f["bytes"] == (root / f["path"]).stat().st_size and f["sha256"] == MB.sha256(root / f["path"])
        assert e["footage"]["reference"]["path"] == "footage/official/stage_cam.mp4"
        # the studio's replay: a live run's file names; its events start with the event and end with "finished"
        replay = root / e["replay"]["dir"]
        assert e["replay"]["dir"] == f"demo/replay/{step}" and e["replay"]["sha256"] == MB.tree_sha256(replay)
        assert {"sync.json", "sent.json", "hook.json", "edit.edl.json", "glow.json", "events.json"} <= set(e["replay"]["files"])
        assert sorted(str(p.relative_to(replay)) for p in replay.rglob("*") if p.is_file()) == e["replay"]["files"]
        events = json.loads((replay / "events.json").read_text())
        assert events[0] == {"at_s": 0.0, "step": "event", "state": "done", "line": f"{EVENT} (simulat)"}
        assert events[-1] == {"at_s": events[-1]["at_s"], "state": "finished", "ok": True, "problems": [],
                              "failed_checks": [], "seconds": {"total": 1.0}}
        assert [ev["at_s"] for ev in events] == sorted(ev["at_s"] for ev in events)
        # real timings, never rescaled: how long the run took and what it ran on (load before and after it)
        assert e["total_s"] == events[-1]["at_s"] and e["seconds"] == {"total": 1.0}
        assert {"cpu", "cores", "ram_gb", "os", "docker"} <= set(e["machine"])
        assert e["machine"]["cores"] == os.cpu_count()
        assert [len(e["machine"][k]) for k in ("load_before", "load_after")] == [3, 3]
        assert {"at_s": events[8]["at_s"], "step": "hook", "state": "done", "line": "HOOK: fake"} == events[8]
    assert [f["path"] for f in m["backups"]["solo"]["footage"]["official"]] == ["footage/official/drone.mp4"]
    assert m["backups"]["choir"]["footage"]["part"] == {"section": "chorus", "from_s": 14.0, "to_s": 19.6}
    # CREW / CHOIR: every phone's SYNC and SENT, and the soundtrack phone's at the top (crew.json: the second clip)
    crew = demo / "replay" / "crew"
    assert json.loads((crew / "sync.json").read_text()) == {"agent": "sync.json", "phone": "fan_02"}
    assert (crew / "clips" / "01_fan_01" / "sent.json").exists() and (crew / "crew.json").exists()
    assert len(list((demo / "replay" / "choir" / "clips").iterdir())) == 6
    assert not list(demo.glob(".*")) and not list((demo / "replay").glob(".*"))    # no staging or .old left behind
    assert MB.main(["--check"]) == 0


def test_real_footage_gets_a_badge_without_simulated(repo):
    write_footage(repo["root"], note="")
    assert MB.main(["--footage", "real", "--only", "solo"]) == 0
    e = manifest(repo)["backups"]["solo"]
    assert e["simulated"] is False and e["labelled"]["badge"] == "ÎNREGISTRARE DE REZERVĂ"
    assert json.loads((repo["demo"] / "replay" / "solo" / "events.json").read_text())[0]["line"] == EVENT


# ------------------------------------------------------------------------------------------------ refusals
def test_a_failing_check_writes_nothing_for_that_step_and_keeps_the_older_backup(repo, capsys):
    demo = repo["demo"]
    (demo / "backup_crew.mp4").write_bytes(b"older crew backup")
    (demo / "replay" / "crew").mkdir(parents=True)
    (demo / "replay" / "crew" / "hook.json").write_text("older")
    older = {"step": "crew", "file": "demo/backup_crew.mp4", "made_at": "2026-12-12T20:00:00Z"}
    (demo / "backups.json").write_text(json.dumps({"backups": {"crew": older}}))
    repo["fail"]["crew"] = "check"

    assert MB.main([]) == 1
    out = capsys.readouterr().out
    assert "FAIL  sound in place" in out and "REFUSED  crew: failed check: sound in place" in out
    assert "NOT WRITTEN: crew" in out
    assert (demo / "backup_crew.mp4").read_bytes() == b"older crew backup"
    assert (demo / "replay" / "crew" / "hook.json").read_text() == "older"
    m = manifest(repo)
    assert m["backups"]["crew"] == older
    assert set(m["backups"]) == {"solo", "crew", "choir"}                         # the other two were written
    assert (demo / "backup_render.mp4").exists() and (demo / "backup_choir.mp4").exists()


@pytest.mark.parametrize("failure, said", [
    ("edl", "the EDL is not valid: fan footage is 40%"),
    (RuntimeError("CREW needs at least 2 clips that SYNC placed"), "FAIL  crew: RuntimeError: CREW needs at least 2"),
])
def test_an_invalid_edl_or_an_agent_error_fails_only_its_step(repo, capsys, failure, said):
    repo["fail"]["crew"] = failure
    assert MB.main([]) == 1
    assert said in capsys.readouterr().out
    assert not (repo["demo"] / "backup_crew.mp4").exists() and not (repo["demo"] / "replay" / "crew").exists()
    assert set(manifest(repo)["backups"]) == {"solo", "choir"}


def test_a_failed_copy_leaves_demo_unchanged(repo, monkeypatch, capsys):
    def broken(step, run_dir):
        raise OSError("no clips folder")

    (repo["demo"] / "backup_crew.mp4").write_bytes(b"older crew backup")
    monkeypatch.setattr(MB, "soundtrack_dir", broken)

    assert MB.main(["--only", "solo", "crew"]) == 1                                # crew's replay packing breaks
    assert "REFUSED  crew: copying it into demo/ failed (OSError: no clips folder)" in capsys.readouterr().out
    assert (repo["demo"] / "backup_crew.mp4").read_bytes() == b"older crew backup"
    assert not (repo["demo"] / "replay" / "crew").exists() and "crew" not in manifest(repo)["backups"]
    assert not list(repo["demo"].glob(".*")) and not list((repo["demo"] / "replay").glob(".*"))
    assert (repo["demo"] / "backup_render.mp4").read_bytes() == b"rendered solo"


# ------------------------------------------------------------------------------------------------ swapping in
@pytest.mark.skipif(os.geteuid() == 0, reason="root can delete inside a read-only folder")
def test_a_leftover_old_folder_that_cannot_be_removed_changes_nothing(repo, capsys):
    """Review PR #70, P2: a .solo.old left by an earlier run cannot be removed. Before the fix the video was replaced,
    the replay swap then failed, and the script still said the older backup was kept."""
    older = older_solo(repo["demo"])
    stuck = repo["demo"] / "replay" / ".solo.old"
    stuck.mkdir()
    (stuck / "stuck.json").write_text("x")
    os.chmod(stuck, stat.S_IRUSR | stat.S_IXUSR)                                     # 0500: its file cannot be deleted
    try:
        assert MB.main(["--only", "solo"]) == 1
    finally:
        os.chmod(stuck, stat.S_IRWXU)
    assert_older_solo_kept(repo, older)
    out = capsys.readouterr().out
    assert "REFUSED  solo: copying it into demo/ failed" in out and "replay/.solo.old from an earlier run" in out
    assert "any older one is kept" in out


def test_an_unreadable_manifest_stops_before_anything_runs(repo, capsys):
    """Review PR #70, P1: a backups.json that does not parse. Before the fix the new video and replay were swapped in,
    then the script crashed with the old manifest in place and the other steps never ran."""
    older = older_solo(repo["demo"])
    text = json.dumps({"backups": {"solo": older}})[:-5]                             # truncated JSON
    (repo["demo"] / "backups.json").write_text(text)

    assert MB.main(["--only", "solo", "crew"]) == 2
    assert "demo/backups.json cannot be read" in capsys.readouterr().err
    assert repo["calls"] == []
    assert (repo["demo"] / "backup_render.mp4").read_bytes() == b"older solo backup"
    assert (repo["demo"] / "backups.json").read_text() == text


def test_a_manifest_broken_during_the_run_refuses_that_step(repo, capsys):
    older = older_solo(repo["demo"])
    repo["fail"]["solo"] = lambda: (repo["demo"] / "backups.json").write_text("{not json")

    assert MB.main(["--only", "solo"]) == 1
    assert "REFUSED  solo: copying it into demo/ failed (Refused: demo/backups.json cannot be read" in capsys.readouterr().out
    (repo["demo"] / "backups.json").write_text(json.dumps({"backups": {"solo": older}}))
    assert_older_solo_kept(repo, older)


def test_a_failure_after_the_first_swap_puts_the_older_backup_back(repo, monkeypatch, capsys):
    """The manifest write fails after the videos and the replay were swapped in: all of them go back."""
    older = older_solo(repo["demo"])

    def full_disk(path, manifest):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(MB, "write_manifest", full_disk)
    assert MB.main(["--only", "solo"]) == 1
    assert "No space left on device). No backup written for solo; any older one is kept." in capsys.readouterr().out
    assert_older_solo_kept(repo, older)
    assert not list(repo["demo"].glob(".*")) and not list((repo["demo"] / "replay").glob(".*"))


def test_a_failed_undo_is_reported_as_mixed(repo, monkeypatch, capsys):
    older_solo(repo["demo"])
    real_remove = MB._remove

    def full_disk(path, manifest):
        raise OSError(28, "No space left on device")

    def cannot_remove_new_replay(path):
        if path.name == "solo":
            raise PermissionError(13, "Permission denied")
        real_remove(path)

    monkeypatch.setattr(MB, "write_manifest", full_disk)
    monkeypatch.setattr(MB, "_remove", cannot_remove_new_replay)
    assert MB.main(["--only", "solo"]) == 1
    out = capsys.readouterr().out
    assert "FAILED  solo: copying it into demo/ failed and was not fully undone" in out
    assert "demo/ may now hold parts of two solo backups" in out and "any older one is kept" not in out
    assert (repo["demo"] / "backup_render.mp4").read_bytes() == b"older solo backup"    # what could go back, did


def test_only_makes_the_steps_asked_for(repo):
    assert MB.main(["--only", "choir"]) == 0
    assert [c[0] for c in repo["calls"]] == ["choir"]
    assert set(manifest(repo)["backups"]) == {"choir"}


# ------------------------------------------------------------------------------------------------ --check
def test_check_finds_a_backup_replaced_by_an_older_backup_command(repo, capsys):
    """Review PR #70, finding 1: a copy of another edit over backup_render.mp4 (as the older `--backup` flags did,
    now refused: the next test) without touching the manifest."""
    assert MB.main([]) == 0
    capsys.readouterr()
    assert MB.main(["--check"]) == 0
    out = capsys.readouterr().out
    assert "OK       solo  (step 1-3)  demo/backup_render.mp4 + labelled copy" in out and "simulated" in out
    assert " in 0 s, simulated, " in out                                         # the fake runs take no time
    assert "OK       choir (step 4)    demo/backup_choir.mp4 + labelled copy" in out
    assert out.strip().endswith("BACKUPS OK (3 warning(s))")                       # a bare sha: clean tree unknown

    (repo["demo"] / "backup_render.mp4").write_bytes(b"another edit")
    (repo["demo"] / "backup_choir.labelled.mp4").unlink()
    (repo["demo"] / "replay" / "crew" / "planner.json").write_text("{}")
    assert MB.main(["--check"]) == 1
    out = capsys.readouterr().out
    assert "PROBLEM  backup_render.mp4 was replaced after make_backups ran: run make_backups again" in out
    assert "PROBLEM  backup_choir.labelled.mp4 is missing: run make_backups again" in out
    assert "PROBLEM  demo/replay/crew/ was changed after make_backups ran: run make_backups again" in out
    assert out.strip().endswith("BACKUPS NOT OK: 3 problem(s)")


def test_the_older_backup_flags_refuse_and_point_to_make_backups(monkeypatch, capsys):
    """Review PR #70, finding 2: `glow.run --backup` and `sent_demo_edl.py --backup` copied a clip over
    backup_render.mp4 and left demo/backups.json and demo/replay/solo/ describing another run. Now they run nothing,
    exit 2 and name the command that makes the solo backup with its manifest."""
    from glow import run as RUN
    from scripts import sent_demo_edl as SENT_DEMO

    def must_not_run(*args, **kwargs):
        raise AssertionError("--backup ran the chain")

    monkeypatch.setattr(O, "run", must_not_run)
    monkeypatch.setattr(SENT_DEMO, "build", must_not_run)
    for main, argv in ((RUN.main, ["glow.run", "footage/fans/fan_01.mp4", "--backup"]),
                       (SENT_DEMO.main, ["sent_demo_edl.py", "--backup"])):
        monkeypatch.setattr("sys.argv", argv)
        with pytest.raises(SystemExit) as stop:
            main()
        assert stop.value.code == 2
        err = capsys.readouterr().err
        assert err.startswith("--backup is refused: it would replace demo/backup_render.mp4 without demo/backups.json")
        assert "glow python scripts/make_backups.py --only solo" in err


def test_check_warns_about_uncommitted_code_and_another_checkout(repo, monkeypatch, capsys):
    monkeypatch.setenv("GLOW_GIT_COMMIT", "93426be-dirty")
    assert MB.main(["--only", "solo"]) == 0
    assert "WARNING: the code has uncommitted changes: the manifest records 93426be-dirty" in capsys.readouterr().out
    e = manifest(repo)["backups"]["solo"]
    assert (e["git_commit"], e["git_dirty"]) == ("93426be", True)
    monkeypatch.setenv("GLOW_GIT_COMMIT", "a1b2c3d")
    assert MB.main(["--check"]) == 0                                                 # warnings only
    out = capsys.readouterr().out
    assert "WARNING  solo: made from uncommitted code (93426be-dirty): commit, then run make_backups again" in out
    assert "WARNING  solo: made from 93426be-dirty, but this checkout is at a1b2c3d" in out


@pytest.mark.parametrize("text, said", [(None, "there is no demo/backups.json: run make_backups"),
                                        ("{oops", "demo/backups.json cannot be read"),
                                        ('{"backups": {}}', "demo/backups.json lists no backup")])
def test_check_without_a_usable_manifest_fails(repo, capsys, text, said):
    if text is not None:
        (repo["demo"] / "backups.json").write_text(text)
    assert MB.main(["--check"]) == 1
    assert f"PROBLEM  {said}" in capsys.readouterr().out


# ------------------------------------------------------------------------------------------------ footage
def test_real_footage_is_refused_when_footage_holds_the_synthetic_concert(repo, capsys):
    assert MB.main(["--footage", "real"]) == 2
    err = capsys.readouterr().err.strip()
    assert err.startswith("make_backups: there is no real footage here: footage/metadata.json says the footage")
    assert err.count("\n") == 0                                                  # one plain sentence
    assert repo["calls"] == [] and list(repo["demo"].iterdir()) == []


def test_synthetic_is_refused_on_real_footage(repo, capsys):
    write_footage(repo["root"], note="")                                          # real footage: no SIMULATED note
    assert MB.main(["--footage", "synthetic"]) == 2
    assert "run with --footage real" in capsys.readouterr().err


def test_missing_clips_are_named_and_other_clips_can_be_given(repo, capsys):
    (repo["root"] / "footage" / "fans" / "fan_02.mp4").unlink()
    assert MB.main([]) == 2
    assert "missing footage/fans/fan_02.mp4" in capsys.readouterr().err and repo["calls"] == []
    assert MB.main(["--crew", "footage/fans/fan_01.mp4", "footage/fans/fan_03.mp4",
                    "--choir", "footage/fans/fan_03.mp4", "footage/fans/fan_04.mp4", "--section", "break"]) == 0
    assert repo["calls"][1:] == [("choir", ["fan_03.mp4", "fan_04.mp4"], {"section": "break"}, "metadata.json"),
                                 ("crew", ["fan_01.mp4", "fan_03.mp4"], None, "metadata.json")]


def test_crew_and_choir_need_two_clips(repo):
    with pytest.raises(SystemExit) as out:
        MB.main(["--crew", "footage/fans/fan_01.mp4"])
    assert out.value.code == 2 and repo["calls"] == []


# ------------------------------------------------------------------------------------------------ git
def test_the_backups_are_git_ignored_and_the_hand_written_edl_is_not():
    """Everything make_backups writes is ignored; demo/fan_01.edl.json and demo/.gitkeep stay tracked. The first half
    reads .gitignore itself. The second half asks `git check-ignore` and runs only where git is installed: NOT in the
    Docker image, where the suite normally runs (run it on the host, or `git check-ignore -v --no-index <paths>`)."""
    lines = [line.strip() for line in (ROOT / ".gitignore").read_text().splitlines()]
    for pattern in ("demo/*.mp4", "demo/backups.json", "demo/replay/", "demo/.*.tmp", "demo/.*.old"):
        assert pattern in lines
    assert not any(line.startswith("!") or line in ("demo/", "demo/*", "demo/*.json") for line in lines)
    if shutil.which("git") and subprocess.run(["git", "-C", str(ROOT), "rev-parse"], capture_output=True).returncode == 0:
        ignored = ["demo/backup_render.mp4", "demo/backup_render.labelled.mp4", "demo/backup_crew.mp4",
                   "demo/backup_choir.mp4", "demo/backups.json", "demo/replay/solo/events.json",
                   "demo/replay/.solo.old/hook.json", "demo/.backups.json.tmp", "demo/.backup_crew.mp4.tmp",
                   "demo/.backup_crew.mp4.old", "demo/backup_echo.png"]
        out = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "--no-index", *ignored], capture_output=True, text=True)
        assert out.stdout.split() == ignored
        kept = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "--no-index", "demo/fan_01.edl.json", "demo/.gitkeep"],
                              capture_output=True, text=True)
        assert kept.returncode == 1 and kept.stdout == ""


@pytest.mark.parametrize("value, state", [("93426be-dirty", ("93426be", True)), ("93426be", ("93426be", False)),
                                          ("v1.0-3-g93426be-dirty", ("v1.0-3-g93426be", True)),
                                          (COMMIT, (COMMIT, None))])                  # rev-parse: tree unknown
def test_git_state_from_the_environment(monkeypatch, value, state):
    monkeypatch.setenv("GLOW_GIT_COMMIT", value)
    assert MB.git_state() == state


def test_git_commit_is_read_without_git(tmp_path, monkeypatch):
    """No git in the container: HEAD is read from .git/ (whether the tree is clean then cannot be told: None)."""
    monkeypatch.delenv("GLOW_GIT_COMMIT", raising=False)
    monkeypatch.setattr(MB, "_git", lambda root, *args: None)
    sha = "fedcba9876543210fedcba9876543210fedcba98"
    clone = tmp_path / "clone"
    (clone / ".git" / "refs" / "heads").mkdir(parents=True)
    (clone / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    (clone / ".git" / "refs" / "heads" / "main").write_text(sha + "\n")
    assert MB.git_state(clone) == (sha, None)
    (clone / ".git" / "refs" / "heads" / "main").unlink()                         # after git gc: packed-refs
    (clone / ".git" / "packed-refs").write_text(f"# pack-refs with: peeled\n{sha} refs/heads/main\n")
    assert MB.git_state(clone) == (sha, None)
    # a worktree: .git is a file; HEAD in its own git folder, refs in the common one
    common, wt = tmp_path / "main.git", tmp_path / "wt"
    (common / "worktrees" / "wt").mkdir(parents=True)
    (common / "refs" / "heads").mkdir(parents=True)
    (common / "refs" / "heads" / "pica").write_text(sha)
    (common / "worktrees" / "wt" / "HEAD").write_text("ref: refs/heads/pica")
    (common / "worktrees" / "wt" / "commondir").write_text("../..")
    wt.mkdir()
    (wt / ".git").write_text(f"gitdir: {common / 'worktrees' / 'wt'}\n")
    assert MB.git_state(wt) == (sha, None)
    (common / "worktrees" / "wt" / "HEAD").write_text(sha[::-1])                  # detached HEAD
    assert MB.git_state(wt) == (sha[::-1], None)


@pytest.mark.skipif(not shutil.which("git"), reason="no git here (the Docker image has none)")
def test_git_state_sees_uncommitted_changes(tmp_path, monkeypatch):
    monkeypatch.delenv("GLOW_GIT_COMMIT", raising=False)
    git = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "init", "-q"], check=True)
    (tmp_path / "hook.py").write_text("a = 1\n")
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-qm", "x"], check=True)
    commit, dirty = MB.git_state(tmp_path)
    assert len(commit) == 40 and dirty is False
    (tmp_path / "untracked.txt").write_text("not counted, like git describe --dirty")
    assert MB.git_state(tmp_path) == (commit, False)
    (tmp_path / "hook.py").write_text("a = 2\n")
    assert MB.git_state(tmp_path) == (commit, True)


# ------------------------------------------------------------------------------------------------ real media
@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="no ffmpeg (run the tests in Docker)")
def test_labelled_copy_has_the_badge_the_same_frames_and_the_same_sound(tmp_path):
    from glow import media

    src = tmp_path / "final.mp4"
    media.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=540x960:rate=30:duration=1",
               "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=1", "-c:v", "libx264",
               "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src)])
    lines = ["ÎNREGISTRARE DE REZERVĂ", "filmări simulate"]
    out = MB.stage_labelled(src, tmp_path / "backup_render.labelled.mp4", lines, (540, 960), tmp_path / "work")
    assert out.name == ".backup_render.labelled.mp4.tmp" and (tmp_path / "work" / "backup_label.png").exists()
    assert MB._frames(out) == MB._frames(src) == 30 and MB._audio_md5(out) == MB._audio_md5(src)
    rgb = subprocess.run(["ffmpeg", "-v", "error", "-ss", "0.5", "-i", str(out), "-frames:v", "1", "-f", "rawvideo",
                          "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    frame = np.frombuffer(rgb, np.uint8).reshape(960, 540, 3).astype(int)
    r, g, b = frame[40:44, 30:34].reshape(-1, 3).mean(axis=0)                     # inside the badge's red box
    assert r > 170 and g < 70 and b < 90


def test_the_badge_draws_every_romanian_letter_top_left():
    from glow import fonts
    from glow.overlays import badge_png

    lines = ["ÎNREGISTRARE DE REZERVĂ", "filmări simulate"]
    assert fonts.missing_glyphs(fonts.bold(), lines[0]) == "" and fonts.missing_glyphs(fonts.semibold(), lines[1]) == ""
    left, top, right, bottom = badge_png(lines, 1080, 1920).getbbox()
    assert (left, top) == (40, 48) and right < 900 and bottom < 375                # clear of the logo and the caption


@needs_footage
def test_replay_has_what_the_studio_reads(tmp_path):
    """A real run's JSON, packed for the replay, has every field web/src/shared/backend.ts reads (toSyncInfo,
    toSentData, toHookInfo, toUiEdl), so a renamed field in an agent breaks this test, not the stage."""
    run_dir = tmp_path / "run"
    O.run(ROOT / "footage" / "fans" / "fan_01.mp4", run_dir=run_dir, render=False, log=lambda *a: None)
    replay = MB.stage_replay("solo", run_dir, [{"at_s": 0.0, "state": "finished"}], tmp_path / "replay" / "solo")
    sync = json.loads((replay / "sync.json").read_text())
    assert {"status", "confidence", "artist", "song", "section", "set_time"} <= set(sync) and sync["status"] == "ok"
    sent = json.loads((replay / "sent.json").read_text())
    assert {"duration", "step", "bins", "peaks", "mix_plan"} <= set(sent)
    assert {"t", "energy", "scream", "singing", "speech", "cheering"} <= set(sent["bins"][0])
    assert all({"type", "t", "end", "strength"} <= set(p) for p in sent["peaks"]) and sent["peaks"]
    assert all({"start", "end", "near_gain_db", "reason"} <= set(m) for m in sent["mix_plan"])
    hook = json.loads((replay / "hook.json").read_text())
    assert hook["hook"] and {"t", "kind", "strength"} <= set(hook["moment"]) and hook["caption"]["text"]
    edl = json.loads((replay / "edit.edl.json").read_text())
    assert {"output", "sources", "segments", "overlays", "metrics"} <= set(edl)
    assert {"width", "height", "fps"} <= set(edl["output"]) and {"fan_pov_ratio", "duration_s", "cuts"} <= set(edl["metrics"])
    assert all("master_offset_s" in s for s in edl["sources"].values())
    assert all({"source", "in_s", "out_s", "speed", "reason", "audio"} <= set(s) for s in edl["segments"])
    assert all(s["source"] in edl["sources"] for s in edl["segments"])
