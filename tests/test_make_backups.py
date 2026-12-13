"""scripts/make_backups.py (BE-28): the manifest, the refusal of a backup that fails a check, the footage guard, the
git-ignore of everything it writes. The orchestrator is replaced by fakes that write a run folder shaped like a real
one, so no footage is needed and every test takes milliseconds (the real runs are checked by tests/test_crew.py,
tests/test_choir.py and the script's own run on the footage)."""
from __future__ import annotations

import json
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

from scripts import make_backups as MB
from tests.conftest import ROOT

SIMULATED = "SIMULATED: synthetic concert rendered by web/tools/footage; placeholder until we film our mini-event."
COMMIT = "0123456789abcdef0123456789abcdef01234567"
CHECKS = [{"name": "resolution", "ok": True, "detail": "1080x1920 (expected 1080x1920)"},
          {"name": "sound in place", "ok": True, "detail": "12 segments, largest offset 0.0 ms (max 1.0 ms)"},
          {"name": "loudness", "ok": True, "detail": "-15.2 LUFS (target -15.0 +-1.0)"}]


def write_footage(root: Path, note: str = SIMULATED) -> None:
    """A footage/ folder with tiny stand-in files and a metadata.json like scripts/use_synthetic_footage.py's."""
    for name in [f"fans/fan_0{i}.mp4" for i in range(1, 7)] + ["official/stage_cam.mp4", "official/drone.mp4"]:
        (root / "footage" / name).parent.mkdir(parents=True, exist_ok=True)
        (root / "footage" / name).write_bytes(f"stand-in {name}".encode())
    metadata = {"event": "Beach, Please! 2026 (test mini-event)", "reference_audio": "footage/official/stage_cam.mp4"}
    if note:
        metadata["_note"] = note
    (root / "footage" / "metadata.json").write_text(json.dumps(metadata))


def fake_run(kind: str, calls: list, fail: dict):
    """A stand-in for orchestrator.run / run_crew / run_choir: writes the files a real run writes, sends its events,
    returns its report. fail[kind]: "check" (a glow.verify check fails), "edl" (invalid EDL) or an exception."""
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
        (run_dir / "edit.edl.json").write_text(json.dumps({"sources": sources, "metrics": {"duration_s": 16.6}}))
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
        return report
    return run


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A stand-in repo folder for the script (ROOT), with the synthetic footage stand-ins and fake runs."""
    write_footage(tmp_path)
    (tmp_path / "demo").mkdir()
    monkeypatch.setattr(MB, "ROOT", tmp_path)
    monkeypatch.setenv("GLOW_GIT_COMMIT", COMMIT)
    calls: list = []
    fail: dict = {}
    for kind, name in (("solo", "run"), ("crew", "run_crew"), ("choir", "run_choir")):
        monkeypatch.setattr(MB.orchestrator, name, fake_run(kind, calls, fail))
    return {"root": tmp_path, "demo": tmp_path / "demo", "calls": calls, "fail": fail}


def manifest(repo) -> dict:
    return json.loads((repo["demo"] / "backups.json").read_text())


def test_writes_the_three_backups_their_replay_and_the_manifest(repo):
    assert MB.main([]) == 0
    demo, root = repo["demo"], repo["root"]
    # the same phones as tests/test_crew.py and tests/test_choir.py, the chorus for CHOIR
    assert repo["calls"] == [("solo", ["fan_01.mp4"], None, "metadata.json"),
                             ("crew", ["fan_01.mp4", "fan_02.mp4"], None, "metadata.json"),
                             ("choir", [f"fan_0{i}.mp4" for i in range(1, 7)], {"section": "chorus"}, "metadata.json")]
    m = manifest(repo)
    assert m["label"] == "înregistrare de rezervă" and "never as live" in m["_note"]
    assert list(m["backups"]) == ["solo", "crew", "choir"]
    for step, video in (("solo", "backup_render.mp4"), ("crew", "backup_crew.mp4"), ("choir", "backup_choir.mp4")):
        e = m["backups"][step]
        assert (demo / video).read_bytes() == f"rendered {step}".encode()        # the run's own render, unchanged
        assert e["file"] == f"demo/{video}" and e["step"] == step and e["label"] == "înregistrare de rezervă"
        assert e["bytes"] == (demo / video).stat().st_size and e["sha256"] == MB.sha256(demo / video)
        assert e["simulated"] is True and e["footage"]["simulated"] is True and e["footage"]["kind"] == "synthetic"
        assert e["footage"]["note"] == SIMULATED
        assert e["made_at"].endswith("Z") and datetime.fromisoformat(e["made_at"]).utcoffset().total_seconds() == 0
        assert e["git_commit"] == COMMIT and e["plan"] == "rules"
        assert e["verify"] == {"ok": True, "checks": CHECKS}
        assert e["duration_s"] == 16.6
        for f in [*e["footage"]["clips"], e["footage"]["reference"], e["footage"]["metadata"], *e["footage"]["official"]]:
            assert f["bytes"] == (root / f["path"]).stat().st_size and f["sha256"] == MB.sha256(root / f["path"])
        assert e["footage"]["reference"]["path"] == "footage/official/stage_cam.mp4"
        # the studio's replay: a live run's file names, and its events ending with the API's "finished"
        replay = root / e["replay"]["dir"]
        assert e["replay"]["dir"] == f"demo/replay/{step}"
        assert {"sync.json", "sent.json", "hook.json", "edit.edl.json", "glow.json", "events.json"} <= set(e["replay"]["files"])
        assert sorted(str(p.relative_to(replay)) for p in replay.rglob("*") if p.is_file()) == e["replay"]["files"]
        events = json.loads((replay / "events.json").read_text())
        assert events[-1] == {"at_s": events[-1]["at_s"], "state": "finished", "ok": True, "problems": [],
                              "failed_checks": [], "seconds": {"total": 1.0}}
        assert [ev["at_s"] for ev in events] == sorted(ev["at_s"] for ev in events)
        assert {"at_s": events[7]["at_s"], "step": "hook", "state": "done", "line": "HOOK: fake"} == events[7]
    assert [f["path"] for f in m["backups"]["solo"]["footage"]["official"]] == ["footage/official/drone.mp4"]
    assert m["backups"]["choir"]["footage"]["part"] == {"section": "chorus", "from_s": 14.0, "to_s": 19.6}
    # CREW / CHOIR: every phone's SYNC and SENT, and the soundtrack phone's at the top (crew.json: the second clip)
    crew = demo / "replay" / "crew"
    assert json.loads((crew / "sync.json").read_text()) == {"agent": "sync.json", "phone": "fan_02"}
    assert (crew / "clips" / "01_fan_01" / "sent.json").exists() and (crew / "crew.json").exists()
    assert len(list((demo / "replay" / "choir" / "clips").iterdir())) == 6
    assert not list(demo.glob(".*")) and not list((demo / "replay").glob(".*"))    # no staging left behind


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


def test_only_makes_the_steps_asked_for(repo):
    assert MB.main(["--only", "choir"]) == 0
    assert [c[0] for c in repo["calls"]] == ["choir"]
    assert set(manifest(repo)["backups"]) == {"choir"}


def test_real_footage_is_refused_when_footage_holds_the_synthetic_concert(repo, capsys):
    assert MB.main(["--footage", "real"]) == 2
    err = capsys.readouterr().err.strip()
    assert err.startswith("make_backups: there is no real footage here: footage/metadata.json says the footage")
    assert err.count("\n") == 0                                                  # one plain sentence
    assert repo["calls"] == [] and list(repo["demo"].iterdir()) == []


def test_real_footage_is_used_and_labelled_not_simulated(repo, capsys):
    write_footage(repo["root"], note="")                                          # real footage: no SIMULATED note
    assert MB.main(["--footage", "synthetic"]) == 2
    assert "run with --footage real" in capsys.readouterr().err
    assert MB.main(["--footage", "real", "--only", "solo"]) == 0
    e = manifest(repo)["backups"]["solo"]
    assert e["simulated"] is False and e["footage"]["kind"] == "real" and e["footage"]["note"] is None


def test_missing_clips_are_named_and_other_clips_can_be_given(repo, capsys):
    (repo["root"] / "footage" / "fans" / "fan_02.mp4").unlink()
    assert MB.main([]) == 2
    assert "missing footage/fans/fan_02.mp4" in capsys.readouterr().err and repo["calls"] == []
    assert MB.main(["--crew", "footage/fans/fan_01.mp4", "footage/fans/fan_03.mp4",
                    "--choir", "footage/fans/fan_03.mp4", "footage/fans/fan_04.mp4", "--section", "break"]) == 0
    assert repo["calls"][1:] == [("crew", ["fan_01.mp4", "fan_03.mp4"], None, "metadata.json"),
                                 ("choir", ["fan_03.mp4", "fan_04.mp4"], {"section": "break"}, "metadata.json")]


def test_crew_and_choir_need_two_clips(repo):
    with pytest.raises(SystemExit) as out:
        MB.main(["--crew", "footage/fans/fan_01.mp4"])
    assert out.value.code == 2 and repo["calls"] == []


def test_the_backups_are_git_ignored_and_the_hand_written_edl_is_not():
    """Everything make_backups writes is ignored; demo/fan_01.edl.json and demo/.gitkeep stay tracked. Read from
    .gitignore itself (the container has no git); with git on the machine, git check-ignore says the same."""
    lines = [line.strip() for line in (ROOT / ".gitignore").read_text().splitlines()]
    for pattern in ("demo/*.mp4", "demo/backups.json", "demo/replay/", "demo/.*.tmp"):
        assert pattern in lines
    assert not any(line.startswith("!") or line in ("demo/", "demo/*", "demo/*.json") for line in lines)
    if shutil.which("git") and subprocess.run(["git", "-C", str(ROOT), "rev-parse"], capture_output=True).returncode == 0:
        ignored = ["demo/backup_render.mp4", "demo/backup_crew.mp4", "demo/backup_choir.mp4", "demo/backups.json",
                   "demo/replay/solo/events.json", "demo/.backups.json.tmp", "demo/.backup_crew.mp4.tmp",
                   "demo/backup_echo.png"]
        out = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "--no-index", *ignored], capture_output=True, text=True)
        assert out.stdout.split() == ignored
        kept = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "--no-index", "demo/fan_01.edl.json", "demo/.gitkeep"],
                              capture_output=True, text=True)
        assert kept.returncode == 1 and kept.stdout == ""


def test_git_commit_is_read_without_git(tmp_path, monkeypatch):
    monkeypatch.delenv("GLOW_GIT_COMMIT", raising=False)
    sha = "fedcba9876543210fedcba9876543210fedcba98"
    clone = tmp_path / "clone"
    (clone / ".git" / "refs" / "heads").mkdir(parents=True)
    (clone / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    (clone / ".git" / "refs" / "heads" / "main").write_text(sha + "\n")
    assert MB.git_commit(clone) == sha
    (clone / ".git" / "refs" / "heads" / "main").unlink()                         # after git gc: packed-refs
    (clone / ".git" / "packed-refs").write_text(f"# pack-refs with: peeled\n{sha} refs/heads/main\n")
    assert MB.git_commit(clone) == sha
    # a worktree: .git is a file; HEAD in its own git folder, refs in the common one
    common, wt = tmp_path / "main.git", tmp_path / "wt"
    (common / "worktrees" / "wt").mkdir(parents=True)
    (common / "refs" / "heads").mkdir(parents=True)
    (common / "refs" / "heads" / "pica").write_text(sha)
    (common / "worktrees" / "wt" / "HEAD").write_text("ref: refs/heads/pica")
    (common / "worktrees" / "wt" / "commondir").write_text("../..")
    wt.mkdir()
    (wt / ".git").write_text(f"gitdir: {common / 'worktrees' / 'wt'}\n")
    assert MB.git_commit(wt) == sha
    (common / "worktrees" / "wt" / "HEAD").write_text(sha[::-1])                  # detached HEAD
    assert MB.git_commit(wt) == sha[::-1]
    monkeypatch.setenv("GLOW_GIT_COMMIT", "abc123")
    assert MB.git_commit(wt) == "abc123"
