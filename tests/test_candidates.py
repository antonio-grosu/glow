"""BE-03 rule 3 in the worker (card 574507): an upload with no time and several candidate events goes to the first
one whose reference SYNC places it in, newest first (glow/festivals.py place_by_sync, glow/api.py choose_event).

The references are STAND-INs (tests/choir_cases.py), not the test footage: the synthetic concert's sound is the older
night's reference; the newest night's is that sound played backwards, which SYNC finds nowhere. SYNC is real in the
first two tests; the agents after it are a stand-in (orchestrator.run is faked), so only the event the clip goes to is
checked here.
"""
import json
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from scipy.io import wavfile

from glow import api, clips, events, festivals, orchestrator
from glow import db as database
from glow.agents import sync as SYNC
from tests import choir_cases
from tests.conftest import sign_up_fan

N3 = "Beach, Please! · Main Stage · Noaptea 3"
N4 = "Beach, Please! · Main Stage · Noaptea 4"
NIGHT_3 = ("2026-07-08T17:00:00Z", "2026-07-09T01:00:00Z")
NIGHT_4 = ("2026-07-09T17:00:00Z", "2026-07-10T01:00:00Z")


@pytest.fixture(scope="module")
def stand_in() -> dict:
    built = choir_cases.build()
    return {"real": built["metadata"].parent / "reference.wav", **{p.stem: p for p in built["phones"]}}


@pytest.fixture
def refs(stand_in, tmp_path) -> dict:
    """The real reference, the same sound backwards and noise: the last two place no phone."""
    sr, x = wavfile.read(stand_in["real"])
    out = {"real": stand_in["real"], "backwards": tmp_path / "backwards.wav", "noise": tmp_path / "noise.wav"}
    wavfile.write(out["backwards"], sr, x[::-1].copy())
    wavfile.write(out["noise"], sr, (np.random.default_rng(7).normal(0, 0.1, len(x)) * 32767).astype(np.int16))
    return out


def add_event(night: str, when: tuple[str, str], reference: Path | None, stage: str = "Main Stage") -> str:
    """A Beach, Please! event, with a ready audio reference when one is given; its id."""
    event = events.create_event({"festival": "beachplease", "stage": stage, "night": night, "starts_at": when[0],
                                 "ends_at": when[1]}, None)
    if reference:
        database.connect().execute("INSERT INTO event_references (id, event_id, path, kind, status, created_at) "
                             "VALUES (?, ?, ?, 'audio', 'ready', ?)", (f"ref_{event['id']}", event["id"], str(reference),
                                                                       when[0]))
    return event["id"]


@pytest.fixture
def client(db, tmp_path, monkeypatch):
    """The API with its uploads in this test's folder, no development seed and a signed-in fan; queued clips are
    recorded in client.queued and orchestrator.run's calls in client.calls (it emits one step, then finishes)."""
    monkeypatch.setattr(api, "RUNS_DIR", tmp_path / "web")
    monkeypatch.setattr(events, "METADATA_DIR", tmp_path / "events")
    monkeypatch.setattr(events, "seed_development", lambda *a, **k: None)
    queued, calls = [], []
    monkeypatch.setattr(api, "queue", queued.append)

    def run(clip, **kwargs):
        calls.append(kwargs)
        kwargs["on_step"]({"step": "sync", "state": "started"})
        return {"ok": True, "problems": [], "checks": [], "seconds": {"total": 0.1}}
    monkeypatch.setattr(orchestrator, "run", run)
    with TestClient(api.app) as c:
        sign_up_fan(c)
        c.queued, c.calls = queued, calls
        yield c


def upload(client, video: Path, **params) -> dict:
    r = client.post("/api/runs", params={"name": video.name, "festival": "beachplease", **params},
                    content=video.read_bytes())
    assert r.status_code == 201, r.text
    return r.json()


def event_lines(clip_id: str) -> list[str]:
    return [e["line"] for e in clips.get(clip_id)["events"] if e.get("step") == "event"]


def counting_sync(monkeypatch, real: Path | None = None, raises_on: Path | None = None) -> list[Path]:
    """SYNC replaced: ok against the `real` reference, not_found against any other, raising against `raises_on`.
    Returns the list of the references it was run against."""
    seen = []

    def run(clip, metadata_path=None, run_dir=None, plot=True):
        ref = Path(json.loads(Path(metadata_path).read_text())["reference_audio"])
        seen.append(ref)
        if ref == raises_on:
            raise RuntimeError("broken reference")
        ok = ref == real
        return {"status": "ok" if ok else "not_found", "confidence": 0.9 if ok else 0.0}
    monkeypatch.setattr(SYNC, "run", run)
    return seen


def test_no_time_goes_to_the_older_night_whose_reference_syncs_ok(client, stand_in, refs):
    n3 = add_event("Noaptea 3", NIGHT_3, refs["real"])
    n4 = add_event("Noaptea 4", NIGHT_4, refs["backwards"])
    body = upload(client, stand_in["fan_c"])
    assert (body["candidates"], body["event"], body["recorded_at"]) == (2, None, None)
    [clip_id] = client.queued
    api.process(clip_id)

    row = clips.get(clip_id)
    run_dir = Path(row["run_dir"])
    assert event_lines(clip_id) == [f"{N4} (first of 2 possible events)", f"{N3} (found by SYNC among 2 possible events)"]
    assert [e.get("step") for e in row["events"]] == ["event", "event", "sync", None]       # then "finished"
    n3_public = {"id": n3, "name": "Beach, Please! 2026", "stage": "Main Stage", "night": "Noaptea 3", "simulated": False}
    assert (row["event_id"], row["context"]["event"]) == (n3, n3_public)
    assert row["context"] == {**{k: v for k, v in body.items() if k != "id"}, "event": n3_public}
    assert client.get(f"/api/clips/{clip_id}").json()["event"] == n3_public            # the clip detail names it

    [call] = client.calls                                  # the context glow.json keeps, and the chosen event's metadata
    assert call["context"] == row["context"]
    assert Path(call["metadata_path"]) == run_dir / festivals.CLIP_METADATA
    meta = json.loads((run_dir / festivals.CLIP_METADATA).read_text())
    assert meta["reference_audio"] == str(refs["real"])
    assert meta == json.loads((run_dir / "candidates" / n3 / "metadata.json").read_text())

    log = json.loads((run_dir / festivals.CANDIDATES_LOG).read_text())
    assert (log["candidates"], log["chosen"], log["kept"]) == ([n4, n3], n3, n3)
    assert [(t["event"], t["status"]) for t in log["tried"]] == [(n4, "not_found"), (n3, "ok")]
    assert all(0 < t["seconds"] < 30 for t in log["tried"])
    assert json.loads((run_dir / "candidates" / n3 / "sync.json").read_text())["status"] == "ok"

    stream = client.get(f"/api/runs/{clip_id}/events").text
    sse = [json.loads(line[len("data: "):]) for line in stream.splitlines() if line.startswith("data: ")]
    assert [e["line"] for e in sse if e.get("step") == "event"] == event_lines(clip_id)
    assert sse[-1]["state"] == "finished"


def test_no_candidate_syncs_ok_so_the_newest_is_kept_and_the_line_says_so(client, stand_in, refs):
    add_event("Noaptea 3", NIGHT_3, refs["noise"])
    n4 = add_event("Noaptea 4", NIGHT_4, refs["backwards"])
    upload(client, stand_in["fan_c"])
    [clip_id] = client.queued
    api.process(clip_id)

    row = clips.get(clip_id)
    run_dir = Path(row["run_dir"])
    assert event_lines(clip_id) == [f"{N4} (first of 2 possible events)",
                                    f"{N4} (SYNC could not place the clip in any of the 2 possible events: "
                                    "the edit uses your footage only)"]
    assert (row["event_id"], row["context"]["event"], client.calls[0]["context"]["event"]) == (None, None, None)
    assert json.loads((run_dir / festivals.CLIP_METADATA).read_text())["reference_audio"] == str(refs["backwards"])
    log = json.loads((run_dir / festivals.CANDIDATES_LOG).read_text())
    assert (log["chosen"], log["kept"], len(log["tried"])) == (None, n4, 2)
    assert all(t["status"] != "ok" for t in log["tried"])


def test_one_candidate_runs_no_extra_sync(client, stand_in, refs, monkeypatch):
    add_event("Noaptea 3", NIGHT_3, refs["real"])
    add_event("Noaptea 4", NIGHT_4, None)                    # no reference: not a candidate
    seen = counting_sync(monkeypatch, refs["real"])
    body = upload(client, stand_in["fan_c"])
    assert (body["candidates"], body["event"]["night"]) == (1, "Noaptea 3")
    api.process(client.queued[0])
    assert seen == []
    assert event_lines(client.queued[0]) == [N3]
    assert not (Path(clips.get(client.queued[0])["run_dir"]) / festivals.CANDIDATES_LOG).exists()


def test_a_fans_time_is_unchanged_even_with_two_candidates(client, stand_in, refs, monkeypatch):
    """Two stages at the fan's time are both candidates; rule 3 is for clips with no time at all (the card)."""
    add_event("Noaptea 4", NIGHT_4, refs["backwards"])
    add_event("Noaptea 4", NIGHT_4, refs["real"], stage="Beach Stage")
    seen = counting_sync(monkeypatch, refs["real"])
    body = upload(client, stand_in["fan_c"], recorded_at="2026-07-10T00:41:00+03:00")
    assert (body["candidates"], body["recorded_at_source"]) == (2, "fan")
    [clip_id] = client.queued
    api.process(clip_id)
    assert seen == []
    assert len(event_lines(clip_id)) == 1 and event_lines(clip_id)[0].endswith("(first of 2 possible events)")
    assert clips.get(clip_id)["context"] == {k: v for k, v in body.items() if k != "id"}
    assert client.calls[0]["context"] == clips.get(clip_id)["context"]


def test_a_retried_clip_chooses_again_without_a_second_event_step(client, stand_in, refs, monkeypatch):
    """A clip queued again (retry, restart) keeps its event steps (glow/clips.py QUEUED_AGAIN)."""
    n3 = add_event("Noaptea 3", NIGHT_3, refs["real"])
    add_event("Noaptea 4", NIGHT_4, refs["backwards"])
    seen = counting_sync(monkeypatch, refs["real"])
    upload(client, stand_in["fan_c"])
    [clip_id] = client.queued
    api.process(clip_id)
    clips.fail(clip_id, "RuntimeError: the render broke")
    assert clips.requeue_failed(clip_id)
    api.process(clip_id)
    assert seen == [refs["backwards"], refs["real"]] * 2
    assert event_lines(clip_id) == [f"{N4} (first of 2 possible events)", f"{N3} (found by SYNC among 2 possible events)"]
    assert clips.get(clip_id)["event_id"] == n3


def test_a_candidate_whose_sync_raises_is_logged_and_skipped(client, stand_in, refs, monkeypatch, caplog):
    n3 = add_event("Noaptea 3", NIGHT_3, refs["real"])
    n4 = add_event("Noaptea 4", NIGHT_4, refs["backwards"])
    counting_sync(monkeypatch, refs["real"], raises_on=refs["backwards"])
    upload(client, stand_in["fan_c"])
    api.process(client.queued[0])
    row = clips.get(client.queued[0])
    log = json.loads((Path(row["run_dir"]) / festivals.CANDIDATES_LOG).read_text())
    assert [(t["event"], t["status"]) for t in log["tried"]] == [(n4, "error"), (n3, "ok")]
    assert log["tried"][0]["reason"] == "RuntimeError: broken reference"
    assert row["event_id"] == n3 and row["status"] == "finished"
    assert f"SYNC failed against candidate event {n4}" in caplog.text


def test_references_gone_before_the_worker_keep_the_upload_as_it_was(client, stand_in, refs, monkeypatch):
    add_event("Noaptea 3", NIGHT_3, refs["real"])
    add_event("Noaptea 4", NIGHT_4, refs["backwards"])
    seen = counting_sync(monkeypatch, refs["real"])
    body = upload(client, stand_in["fan_c"])
    database.connect().execute("UPDATE event_references SET status = 'failed'")
    [clip_id] = client.queued
    api.process(clip_id)
    assert seen == []
    assert event_lines(clip_id) == [f"{N4} (first of 2 possible events)"]
    assert clips.get(clip_id)["context"] == {k: v for k, v in body.items() if k != "id"}
    run_dir = Path(clips.get(clip_id)["run_dir"])
    assert json.loads((run_dir / festivals.CLIP_METADATA).read_text())["reference_audio"] == str(refs["backwards"])
    assert json.loads((run_dir / festivals.CANDIDATES_LOG).read_text())["tried"] == []
