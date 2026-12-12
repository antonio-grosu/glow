"""BE-03: an upload names its festival and, optionally, when it was filmed; GLOW finds the event (night and stage) that
has a ready reference recording, or refuses the upload before storing it (glow/festivals.py, glow/api.py).

The resolver's rules are tested on made-up events. The API tests give the SIMULATED test event (the development seed
of glow/events.py) a ready reference in the database, a small stand-in file, so they run without the test footage.
"""
import json
import logging
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from glow import api, clips, events, festivals, media, orchestrator
from glow.agents import pow as POW
from glow.errors import ApiError
from glow.festivals import Event
from tests.conftest import ROOT, needs_footage, sign_up_fan

BP = festivals.get("beachplease")
NOW = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
FAN_01_TIME = "2026-07-10T00:41:00+03:00"     # the web app's example clip: fan_01, "10 iul · 00:41"
EVENT_LINE = "Beach, Please! · Main Stage · Noaptea 4 (simulat)"    # the seed event is SIMULATED (CLAUDE.md §4.5)
SEED = events.SEED_EVENT["id"]


def t(text: str) -> datetime:
    return datetime.fromisoformat(text)


def event(id: str, starts_at: str, ends_at: str, reference: str = "ready", covers=None, stage: str = "Main Stage"):
    return Event(id=id, festival="beachplease", name=f"test {id}", stage=stage, night=id, starts_at=t(starts_at),
                 ends_at=t(ends_at), reference=reference, covers=covers and (t(covers[0]), t(covers[1])))


N4 = event("n4", "2026-07-09T20:00:00+03:00", "2026-07-10T04:00:00+03:00")
N3 = event("n3", "2026-07-08T20:00:00+03:00", "2026-07-09T04:00:00+03:00")


def refused(code: str, fn, *args, **kwargs) -> str:
    """Run fn, expect an ApiError with this code; return its detail."""
    with pytest.raises(ApiError) as e:
        fn(*args, **kwargs)
    assert e.value.code == code
    return e.value.detail


# --------------------------------------------------------------- the resolver on made-up events
def test_fan_time_picks_the_event_within_an_hour_of_it():
    for at in ("2026-07-09T19:00:00+03:00", FAN_01_TIME, "2026-07-10T05:00:00+03:00"):   # both edges are inside
        r = festivals.pick(BP, [N3, N4], t(at))
        assert (r.event, r.recorded_at, r.recorded_at_source) == (N4, t(at), "fan")
    for at in ("2026-07-09T18:59:59+03:00", "2026-07-10T05:00:01+03:00"):
        assert "has no event at" in refused("no_reference", festivals.pick, BP, [N4], t(at))


def test_fan_time_matching_no_event_is_409():
    detail = refused("no_reference", festivals.pick, BP, [N3, N4], t("2026-08-01T22:00:00+03:00"))
    assert detail == "Beach, Please! has no event at 2026-08-01T19:00:00Z"
    refused("no_reference", festivals.pick, BP, [], t(FAN_01_TIME))


@pytest.mark.parametrize("reference", ["none", "processing"])
def test_fan_time_in_an_event_without_a_ready_reference_is_409(reference):
    n4 = event("n4", "2026-07-09T20:00:00+03:00", "2026-07-10T04:00:00+03:00", reference=reference)
    detail = refused("no_reference", festivals.pick, BP, [N3, n4], t(FAN_01_TIME))
    assert "not ready yet" in detail


def test_the_reference_must_cover_the_fans_time_give_or_take_the_slack():
    n4 = event("n4", "2026-07-09T20:00:00+03:00", "2026-07-10T04:00:00+03:00",
               covers=("2026-07-09T21:00:00+03:00", "2026-07-09T23:00:00+03:00"))
    assert festivals.COVERS_SLACK == timedelta(minutes=10)
    for at in ("2026-07-09T20:50:00+03:00", "2026-07-09T22:00:00+03:00", "2026-07-09T23:10:00+03:00"):
        assert festivals.pick(BP, [n4], t(at)).event == n4
    for at in ("2026-07-09T20:49:59+03:00", "2026-07-09T23:10:01+03:00"):   # inside the event, not in the recording
        refused("no_reference", festivals.pick, BP, [n4], t(at))
    assert festivals.pick(BP, [N4], t("2026-07-10T04:30:00+03:00")).event == N4     # span unknown: assumed covered


def test_two_stages_at_the_fans_time_are_both_candidates():
    small = event("n4-small", "2026-07-09T21:00:00+03:00", "2026-07-10T02:00:00+03:00", stage="Small Stage")
    r = festivals.pick(BP, [N4, small], t(FAN_01_TIME))
    assert (r.event, len(r.candidates), r.recorded_at_source) == (None, 2, "fan")


def test_no_time_the_ready_events_are_candidates_newest_first_at_most_8():
    days = [event(f"d{i}", f"2026-07-{i + 1:02d}T20:00:00+03:00", f"2026-07-{i + 2:02d}T04:00:00+03:00")
            for i in range(10)]
    waiting = event("new", "2026-07-20T20:00:00+03:00", "2026-07-21T04:00:00+03:00", reference="processing")
    r = festivals.pick(BP, [*days, waiting])
    assert [e.id for e in r.candidates] == ["d9", "d8", "d7", "d6", "d5", "d4", "d3", "d2"]
    assert r.event is None
    assert r.public() == {"festival": "beachplease", "event": None, "candidates": 8, "recorded_at": None,
                          "recorded_at_source": None}


def test_no_time_and_one_ready_event_is_that_event():
    r = festivals.pick(BP, [N4, event("n5", "2026-07-10T20:00:00+03:00", "2026-07-11T04:00:00+03:00", "none")])
    assert (r.event, r.recorded_at, r.recorded_at_source) == (N4, None, None)


def test_no_time_and_no_ready_reference_is_409():
    detail = refused("no_reference", festivals.pick, BP, [event("n4", N4.starts_at.isoformat(),
                                                                 N4.ends_at.isoformat(), "processing")])
    assert detail == "Beach, Please! has no event with an official recording yet: try again later"
    refused("no_reference", festivals.pick, BP, [])


def test_a_file_time_inside_a_ready_event_names_it():
    r = festivals.pick(BP, [N3, N4], file_time=t("2026-07-08T23:30:00+03:00"), now=NOW)
    assert (r.event, r.recorded_at, r.recorded_at_source) == (N3, t("2026-07-08T20:30:00Z"), "file")
    assert r.public()["recorded_at"] == "2026-07-08T20:30:00Z"


@pytest.mark.parametrize("file_time", [
    "2019-06-01T12:00:00Z",                 # before 2020 (a phone that lost its clock)
    "2026-12-13T12:00:00Z",                 # in the future
    "2026-08-01T22:00:00+03:00",            # outside every event
])
def test_a_file_time_that_does_not_help_is_ignored(file_time):
    n5 = event("n5", "2026-07-11T20:00:00+03:00", "2026-07-12T04:00:00+03:00", reference="none")
    r = festivals.pick(BP, [N3, N4, n5], file_time=t(file_time), now=NOW)
    assert ([e.id for e in r.candidates], r.recorded_at, r.recorded_at_source) == (["n4", "n3"], None, None)


def test_a_file_time_inside_an_event_without_a_ready_reference_is_409():
    """Review of BE-03, finding 1: the clip is from n5, whose recording is not ready; it is not sent to n4 as certain."""
    n5 = event("n5", "2026-07-11T20:00:00+03:00", "2026-07-12T04:00:00+03:00", reference="none")
    detail = refused("no_reference", festivals.pick, BP, [N3, N4, n5], file_time=t("2026-07-11T23:00:00+03:00"), now=NOW)
    assert "not ready yet" in detail


@pytest.mark.parametrize("source", ["fan", "file"])
def test_another_event_then_without_a_ready_reference_makes_none_certain(source):
    """Review of BE-03, decision 4: the clip may be from the Beach Stage, whose recording is not ready."""
    beach = event("n4-beach", "2026-07-09T21:00:00+03:00", "2026-07-10T02:00:00+03:00", reference="processing",
                  stage="Beach Stage")
    when = {"recorded_at": t(FAN_01_TIME)} if source == "fan" else {"file_time": t(FAN_01_TIME), "now": NOW}
    r = festivals.pick(BP, [N4, beach], **when)
    assert ([e.id for e in r.candidates], r.event, r.recorded_at_source) == (["n4"], None, source)
    assert (r.public()["event"], r.public()["candidates"]) == (None, 1)
    assert r.step()["line"] == ("Beach, Please! · Main Stage · n4 "
                                "(not certain: another event at this time has no official recording yet)")


def test_a_ready_reference_that_does_not_cover_the_time_says_so():
    """Review of BE-03, finding 10: waiting would not help, so the answer does not say "not ready yet"."""
    n4 = event("n4", "2026-07-09T20:00:00+03:00", "2026-07-10T04:00:00+03:00",
               covers=("2026-07-09T21:00:00+03:00", "2026-07-09T23:00:00+03:00"))
    detail = refused("no_reference", festivals.pick, BP, [n4], t("2026-07-10T01:00:00+03:00"))
    assert detail == ("the official recording of Beach, Please! does not cover 2026-07-09T22:00:00Z: "
                      "GLOW cannot place clips from outside it")


def test_a_file_time_outside_a_ready_recording_is_a_hint_not_a_refusal(caplog):
    """Review of PR #37, finding 5 (team decision): the file's own time inside an event whose ready recording does not
    reach it (a phone clock off by more than COVERS_SLACK, a re-encoded file) is ignored, as on main: the clip is
    already uploaded. The fan's own time keeps the refusal, and so does a file time inside an event not ready yet."""
    n4 = event("n4", "2026-07-09T20:00:00+03:00", "2026-07-10T04:00:00+03:00",
               covers=("2026-07-09T21:00:00+03:00", "2026-07-09T23:00:00+03:00"))
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        r = festivals.pick(BP, [N3, n4], file_time=t("2026-07-10T01:00:00+03:00"), now=NOW)
    assert ([e.id for e in r.candidates], r.recorded_at, r.recorded_at_source) == (["n4", "n3"], None, None)
    assert "the file's time 2026-07-10T01:00:00+03:00 is ignored: outside the official recording of Beach, Please!" \
        in caplog.text
    assert "does not cover" in refused("no_reference", festivals.pick, BP, [N3, n4], t("2026-07-10T01:00:00+03:00"))
    beach = event("beach", "2026-07-09T21:00:00+03:00", "2026-07-10T02:00:00+03:00", reference="processing",
                  stage="Beach Stage")
    assert "not ready yet" in refused("no_reference", festivals.pick, BP, [N3, n4, beach],
                                      file_time=t("2026-07-10T01:00:00+03:00"), now=NOW)


@pytest.mark.parametrize("far", ["0001-01-01T00:00:00+14:00", "9999-12-31T23:59:59-14:00"])
def test_a_far_out_file_time_is_ignored_without_crashing(far):
    """Review of BE-03, finding 5: logging such a time must not raise OverflowError."""
    r = festivals.pick(BP, [N4], file_time=t(far), now=NOW)
    assert (r.event, r.recorded_at, r.recorded_at_source) == (N4, None, None)


def test_an_ignored_file_time_is_logged_where_uvicorn_shows_it(caplog):
    """Review of BE-03, finding 3: uvicorn shows only its own loggers, so the line goes through "uvicorn.error"."""
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        festivals.pick(BP, [N4], file_time=t("2025-03-01T12:00:00Z"), now=NOW)
    [line] = [r for r in caplog.records if "is ignored" in r.getMessage()]
    assert line.name == "uvicorn.error.glow.festivals"
    assert line.getMessage() == "the file's time 2025-03-01T12:00:00+00:00 is ignored: no Beach, Please! event then"


def test_the_fans_time_wins_over_the_files():
    r = festivals.pick(BP, [N3, N4], t(FAN_01_TIME), file_time=t("2026-07-08T23:30:00+03:00"), now=NOW)
    assert (r.event, r.recorded_at_source) == (N4, "fan")


def test_parse_recorded_at():
    assert festivals.parse_recorded_at(None) is None and festivals.parse_recorded_at("") is None
    assert festivals.parse_recorded_at(FAN_01_TIME, now=NOW) == t("2026-07-09T21:41:00Z")
    assert festivals.parse_recorded_at("2026-12-12T12:04:00Z", now=NOW)             # a phone clock a bit ahead
    assert "is not an ISO 8601 time" in refused("bad_recorded_at", festivals.parse_recorded_at, "yesterday")
    assert "%2B" in refused("bad_recorded_at", festivals.parse_recorded_at, "2026-07-10T00:41:00 03:00")  # "+" lost
    assert "add it, e.g. +03:00" in refused("bad_recorded_at", festivals.parse_recorded_at, "2026-07-10T00:41:00")
    assert "in the future" in refused("bad_recorded_at", festivals.parse_recorded_at, "2026-12-12T12:06:00Z", NOW)
    assert "before 2020" in refused("bad_recorded_at", festivals.parse_recorded_at, "2019-12-31T23:59:59Z", NOW)


def test_unknown_festival_lists_the_valid_ids():
    detail = refused("unknown_festival", festivals.get, "nope")
    assert detail == ("unknown festival 'nope': use one of beachplease, galaxia, nebulax, rockdays, stardust, "
                      "zilelemarii, retrograde, kpopdays")


def test_festivals_mirror_the_web_app():
    data_ts = (ROOT / "web" / "src" / "shared" / "data.ts").read_text()
    web = re.findall(r"\{ id: '(\w+)', name: '([^']+)', family: '([^']+)'", data_ts)
    assert [(f.id, f.name, f.family) for f in festivals.FESTIVALS] == web


def test_the_event_step_names_festival_stage_and_night():
    assert festivals.pick(BP, [N4]).step() == {"step": "event", "state": "done",
                                               "line": "Beach, Please! · Main Stage · n4"}
    simulated = event("n4", "2026-07-09T20:00:00+03:00", "2026-07-10T04:00:00+03:00")
    simulated = Event(**{**simulated.__dict__, "simulated": True})
    assert festivals.pick(BP, [simulated]).step()["line"] == "Beach, Please! · Main Stage · n4 (simulat)"  # finding 8
    assert festivals.pick(BP, [N3, N4]).step()["line"] == "Beach, Please! · Main Stage · n4 (first of 2 possible events)"


def test_the_logo_comes_from_the_festivals_family():
    assert festivals.logo("beachplease") == "beachplease"
    assert festivals.logo("galaxia", "Beach, Please! 2026") == "nibiru"     # the id decides, not the name
    assert festivals.logo(None, "NIBIRU 2027 · Galaxia") == "nibiru"        # older metadata: guessed as before
    assert festivals.logo(None, "Beach, Please! 2026") == "beachplease"


@pytest.mark.parametrize("festival_id,logo", [("galaxia", "nibiru"), ("beachplease", "beachplease"), (None, "beachplease")])
def test_pows_edl_shows_the_logo_of_the_metadatas_festival(festival_id, logo):
    metadata = {"event": "Beach, Please! 2026 (test mini-event)", "festival_id": festival_id}
    edl = POW.build_edl(Path("fan_01.mp4"), {"status": "not_found"}, {}, metadata, (0, 90), [], [], [])
    assert [o["festival"] for o in edl["overlays"] if o["type"] == "logo"] == [logo]


# --------------------------------------------------------------- the catalogue: the SIMULATED test event (seed)
@pytest.fixture
def reference(db, tmp_path, monkeypatch) -> Path:
    """Give the SIMULATED test event (the development seed) a ready reference: a 1 s stand-in video."""
    monkeypatch.setattr(events, "METADATA_DIR", tmp_path / "events")    # metadata_for() writes there, not in runs/
    events.seed_development()                     # the event (its own reference too, when the footage is here)
    stand_in = tmp_path / "reference" / "stage_cam.mp4"
    stand_in.parent.mkdir()
    make_clip(stand_in)
    db.execute("DELETE FROM event_references WHERE event_id = ?", (SEED,))
    db.execute("INSERT INTO event_references (id, event_id, path, kind, recording_started_at, status, created_at) "
               "VALUES ('ref_test', ?, ?, 'video', ?, 'ready', ?)", (SEED, str(stand_in), events.SEED_EVENT["starts_at"],
                                                                      events.SEED_EVENT["starts_at"]))
    return stand_in


def reference_status(status: str) -> None:
    from glow import db
    db.connect().execute("UPDATE event_references SET status = ? WHERE id = 'ref_test'", (status,))


def test_the_simulated_event_comes_from_the_metadata(reference):
    [e] = festivals.events_for("beachplease")
    meta = json.loads(events.SEED_METADATA.read_text())
    assert (e.id, e.name, e.stage, e.night, e.reference) == (SEED, meta["event"], meta["sets"][0]["stage"], "Noaptea 4",
                                                             "ready")
    assert (e.simulated, e.reference_id, e.covers) == (True, "ref_test", None)
    assert e.around(t(FAN_01_TIME))
    assert json.loads(festivals.metadata_for(e).read_text())["reference_audio"] == str(reference)
    assert all(festivals.events_for(f.id) == [] for f in festivals.FESTIVALS[1:])


@pytest.mark.parametrize("status,state", [("processing", "processing"), ("uploading", "processing"), ("failed", "none")])
def test_the_simulated_events_reference_is_ready_only_when_processed(reference, status, state):
    reference_status(status)
    assert [(e.reference, e.reference_id) for e in festivals.events_for("beachplease")] == [(state, None)]


# --------------------------------------------------------------- POST /api/runs and GET /api/festivals
@pytest.fixture
def client(tmp_path, monkeypatch):
    """The API with its uploads in this test's folder and a signed-in fan; the ids of queued clips are recorded in
    client.queued, not processed."""
    monkeypatch.setattr(api, "RUNS_DIR", tmp_path / "web")
    queued = []
    monkeypatch.setattr(api, "queue", queued.append)
    with TestClient(api.app) as c:
        sign_up_fan(c)
        c.queued = queued
        yield c


def make_clip(path: Path, creation_time: str | None = None) -> bytes:
    """A 1 s video with picture and sound, optionally carrying its own recording time."""
    tag = ["-metadata", f"creation_time={creation_time}"] if creation_time else []
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=duration=1:size=64x64:rate=10",
                    "-f", "lavfi", "-i", "sine=duration=1", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    "-shortest", *tag, str(path)], check=True)
    return path.read_bytes()


@pytest.fixture
def clip(tmp_path) -> bytes:
    return make_clip(tmp_path / "clip.mp4")


def upload(client, body: bytes, **params):
    return client.post("/api/runs", params={"name": "clip.mp4", **params}, content=body)


def nothing_stored():
    return not api.RUNS_DIR.exists() or not any(api.RUNS_DIR.iterdir())


def test_unknown_festival_is_400_before_anything_is_stored(client, reference, clip):
    r = upload(client, clip, festival="nope")
    assert r.status_code == 400
    assert r.json()["code"] == "unknown_festival"
    assert all(f.id in r.json()["detail"] for f in festivals.FESTIVALS)
    assert nothing_stored()


@pytest.mark.parametrize("recorded_at,why", [
    ("yesterday", "is not an ISO 8601 time"),
    ("2026-07-10T00:41:00", "has no time zone"),
    ((datetime.now(timezone.utc) + timedelta(days=1)).isoformat(), "in the future"),
    ("2019-07-10T00:41:00+03:00", "before 2020"),
])
def test_bad_recorded_at_is_400_before_anything_is_stored(client, reference, clip, recorded_at, why):
    r = upload(client, clip, festival="beachplease", recorded_at=recorded_at)
    assert (r.status_code, r.json()["code"]) == (400, "bad_recorded_at")
    assert why in r.json()["detail"]
    assert nothing_stored()


@pytest.mark.parametrize("params", [
    {"festival": "galaxia"},                                                   # no event, so no reference
    {"festival": "beachplease", "recorded_at": "2026-08-01T22:00:00+03:00"},   # outside every event
])
def test_no_reference_is_409_before_anything_is_stored(client, reference, clip, params):
    r = upload(client, clip, **params)
    assert (r.status_code, r.json()["code"]) == (409, "no_reference")
    assert nothing_stored()
    assert client.queued == []


def test_no_ready_reference_is_409_before_anything_is_stored(client, reference, clip):
    reference_status("processing")                                           # the reference is not ready (yet)
    r = upload(client, clip, festival="beachplease")
    assert r.json() == {"detail": "Beach, Please! has no event with an official recording yet: try again later",
                        "code": "no_reference"}
    assert r.status_code == 409
    assert nothing_stored()


def test_upload_with_the_fans_time(client, reference, clip):
    r = upload(client, clip, festival="beachplease", recorded_at=FAN_01_TIME)
    assert r.status_code == 201
    body = r.json()
    assert body == {"id": body["id"], "festival": "beachplease",
                    "event": {"id": "beachplease-2026-n4-main", "name": "Beach, Please! 2026 (test mini-event)",
                              "stage": "Main Stage", "night": "Noaptea 4", "simulated": True},
                    "candidates": 1, "recorded_at": "2026-07-09T21:41:00Z", "recorded_at_source": "fan"}
    [clip_id] = client.queued
    row = clips.get(clip_id)
    assert clip_id == body["id"] and (Path(row["run_dir"]) / "upload" / "clip.mp4").read_bytes() == clip
    assert row["context"] == {k: v for k, v in body.items() if k != "id"}
    assert row["events"] == [{"step": "event", "state": "done", "line": EVENT_LINE}]


def test_upload_without_a_time_uses_the_files_own(client, reference, tmp_path):
    body = make_clip(tmp_path / "tagged.mp4", creation_time="2026-07-09T21:41:00Z")
    r = upload(client, body, festival="beachplease")
    assert r.status_code == 201
    assert (r.json()["recorded_at"], r.json()["recorded_at_source"]) == ("2026-07-09T21:41:00Z", "file")
    assert r.json()["event"]["id"] == "beachplease-2026-n4-main"


def test_a_file_time_outside_the_event_is_ignored(client, reference, tmp_path):
    body = make_clip(tmp_path / "tagged.mp4", creation_time="2025-03-01T12:00:00Z")
    r = upload(client, body, festival="beachplease")
    assert r.status_code == 201
    body = r.json()
    assert (body["event"]["id"], body["candidates"], body["recorded_at"], body["recorded_at_source"]) == \
        ("beachplease-2026-n4-main", 1, None, None)                    # the only candidate, chosen without a time


def test_a_file_time_outside_the_recording_still_gets_the_clip_in(client, reference, tmp_path):
    """Review of PR #37, finding 5: a 26 s reference, a phone clock 1 h 40 min behind: 201 (it was 409 after the
    whole upload), the event chosen as without a time."""
    from glow import db
    db.connect().execute("UPDATE event_references SET duration_s = 26, recording_started_at = '2026-07-09T21:40:59Z' "
                         "WHERE id = 'ref_test'")
    body = make_clip(tmp_path / "tagged.mp4", creation_time="2026-07-09T20:00:00Z")    # inside the night, not the span
    r = upload(client, body, festival="beachplease")
    assert r.status_code == 201, r.json()
    assert (r.json()["event"]["id"], r.json()["recorded_at"], r.json()["recorded_at_source"]) == (SEED, None, None)


def test_a_file_time_inside_an_event_not_ready_is_409_and_the_upload_is_deleted(client, reference, tmp_path):
    """Review of BE-03, finding 1, through the API: night 3 is ready, so the upload is stored; its file says night 4,
    whose recording is not ready, so it is refused after all, deleted and never queued."""
    from glow import db
    n3 = events.create_event({"festival": "beachplease", "stage": "Main Stage", "night": "Noaptea 3",
                              "starts_at": "2026-07-08T17:00:00Z", "ends_at": "2026-07-09T01:00:00Z"}, None)
    db.connect().execute("INSERT INTO event_references (id, event_id, path, kind, status, created_at) "
                         "VALUES ('ref_n3', ?, ?, 'video', 'ready', '2026-07-08T17:00:00Z')", (n3["id"], str(reference)))
    reference_status("processing")
    body = make_clip(tmp_path / "tagged.mp4", creation_time="2026-07-09T21:41:00Z")
    r = upload(client, body, festival="beachplease")
    assert (r.status_code, r.json()["code"]) == (409, "no_reference")
    assert "not ready yet" in r.json()["detail"]
    assert nothing_stored() and client.queued == []


def test_upload_without_any_time(client, reference, clip):
    r = upload(client, clip, festival="beachplease")
    assert r.status_code == 201
    assert (r.json()["candidates"], r.json()["recorded_at"], r.json()["recorded_at_source"]) == (1, None, None)


def test_a_missing_festival_is_beachplease_with_a_warning(client, reference, clip, caplog):
    with caplog.at_level(logging.WARNING, logger="glow.api"):
        r = upload(client, clip)
    assert r.status_code == 201
    assert r.json()["festival"] == "beachplease"
    assert "upload without a festival" in caplog.text


def test_body_errors_still_come_after_the_event_is_found(client, reference):
    r = upload(client, b"this is not a video", festival="beachplease")
    assert (r.status_code, r.json()["code"]) == (400, "unreadable_video")
    assert nothing_stored()


def test_get_festivals(client, reference):
    r = client.get("/api/festivals")
    assert r.status_code == 200
    fests = r.json()["festivals"]
    assert [(f["id"], f["name"], f["family"]) for f in fests] == [(f.id, f.name, f.family) for f in festivals.FESTIVALS]
    assert fests[0]["events"] == [{"id": "beachplease-2026-n4-main", "name": "Beach, Please! 2026 (test mini-event)",
                                   "stage": "Main Stage", "night": "Noaptea 4", "starts_at": "2026-07-09T17:00:00Z",
                                   "ends_at": "2026-07-10T01:00:00Z", "reference": "ready", "simulated": True}]
    assert all(f["events"] == [] for f in fests[1:])

    reference_status("processing")
    assert client.get("/api/festivals").json()["festivals"][0]["events"][0]["reference"] == "processing"
    reference_status("failed")
    assert client.get("/api/festivals").json()["festivals"][0]["events"][0]["reference"] == "none"


# --------------------------------------------------------------- the run: the event step first, the context kept
def fake_orchestrator(calls: list):
    def run(clip, **kwargs):
        calls.append(kwargs)
        kwargs["on_step"]({"step": "sync", "state": "started"})
        return {"ok": True, "problems": [], "checks": [], "seconds": {"total": 0.1}}
    return run


def test_process_reports_the_event_first_and_passes_the_context(client, reference, clip, monkeypatch):
    calls = []
    monkeypatch.setattr(orchestrator, "run", fake_orchestrator(calls))
    body = upload(client, clip, festival="beachplease", recorded_at=FAN_01_TIME).json()
    [clip_id] = client.queued
    api.process(clip_id)
    events = clips.get(clip_id)["events"]
    assert events[0] == {"step": "event", "state": "done", "line": EVENT_LINE}
    assert events[1] == {"step": "sync", "state": "started"}
    assert calls[0]["context"] == {k: v for k, v in body.items() if k != "id"}
    # review of BE-03, finding 11: the agents get the event's metadata, kept with the clip when it was uploaded
    metadata = Path(calls[0]["metadata_path"])
    assert metadata == Path(clips.get(clip_id)["run_dir"]) / festivals.CLIP_METADATA
    meta = json.loads(metadata.read_text())
    assert (meta["reference_audio"], meta["festival_id"], meta["event"]) == (str(reference), "beachplease",
                                                                            "Beach, Please! 2026 (test mini-event)")


def test_the_sse_stream_names_the_event_first(client, reference, clip, monkeypatch):
    monkeypatch.setattr(orchestrator, "run", fake_orchestrator([]))
    run_id = upload(client, clip, festival="beachplease", recorded_at=FAN_01_TIME).json()["id"]
    api.process(client.queued[0])
    stream = client.get(f"/api/runs/{run_id}/events").text
    events = [json.loads(line[len("data: "):]) for line in stream.splitlines() if line.startswith("data: ")]
    assert events[0] == {"step": "event", "state": "done", "line": EVENT_LINE}
    assert events[-1]["state"] == "finished"


def test_the_orchestrator_keeps_the_context_in_its_report(tmp_path, monkeypatch, demo_edl):
    """The agents are stand-ins here: only where the context goes is checked (the real chain: the footage test)."""
    class Agent:
        def __init__(self, out):
            self.run = lambda *a, **k: out
            self.summary = lambda out: None
    monkeypatch.setattr(orchestrator, "with_constant_frame_rate", lambda clip, d: clip)
    for name, out in (("SYNC", {}), ("SENT", {}), ("POW", {}), ("HOOK", {"_edl": demo_edl})):
        monkeypatch.setattr(orchestrator, name, Agent(out))
    context = {"festival": "beachplease", "event": None, "candidates": 1, "recorded_at": None,
               "recorded_at_source": None}
    report = orchestrator.run(tmp_path / "clip.mp4", run_dir=tmp_path, render=False, log=lambda *a: None,
                              context=context)
    assert {k: report[k] for k in context} == context


def test_creation_time_reads_only_the_tag(tmp_path):
    assert media.creation_time(tmp_path / "missing.mp4") is None
    make_clip(tmp_path / "plain.mp4")
    assert media.creation_time(tmp_path / "plain.mp4") is None
    make_clip(tmp_path / "tagged.mp4", creation_time="2026-07-09T21:41:00Z")
    assert media.creation_time(tmp_path / "tagged.mp4") == t("2026-07-09T21:41:00Z")


# --------------------------------------------------------------- the real chain on the test footage
@needs_footage
def test_fan_01_through_the_api_gives_todays_edit_and_passes_every_check(client, tmp_path):
    fan_01 = ROOT / "footage" / "fans" / "fan_01.mp4"
    r = client.post("/api/runs", params={"name": "fan_01.mp4", "festival": "beachplease"}, content=fan_01.read_bytes())
    assert r.status_code == 201
    assert r.json()["event"]["id"] == "beachplease-2026-n4-main"
    [clip_id] = client.queued
    api.process(clip_id)
    row = clips.get(clip_id)
    run_dir = Path(row["run_dir"])
    finished = row["events"][-1]
    assert row["events"][0] == {"step": "event", "state": "done", "line": EVENT_LINE}
    assert (finished["state"], finished["ok"], finished["failed_checks"], finished["problems"]) == ("finished", True, [], [])

    today = orchestrator.run(fan_01, run_dir=tmp_path / "today", render=False, log=lambda *a: None)
    ours = json.loads((run_dir / "edit.edl.json").read_text())
    theirs = json.loads((ROOT / today["edl"]).read_text())
    for key in ("output", "segments", "overlays", "metrics"):
        assert ours[key] == theirs[key], key
    assert ours["sources"]["fan:fan_01.mp4"]["master_offset_s"] == theirs["sources"]["fan:fan_01.mp4"]["master_offset_s"]

    glow = json.loads((run_dir / "glow.json").read_text())
    assert {k: glow[k] for k in ("festival", "event", "candidates", "recorded_at", "recorded_at_source")} == row["context"]


@needs_footage
def test_a_matching_time_names_the_event_with_the_real_reference(client):
    fan_01 = ROOT / "footage" / "fans" / "fan_01.mp4"
    r = client.post("/api/runs", params={"name": "fan_01.mp4", "festival": "beachplease", "recorded_at": FAN_01_TIME},
                    content=fan_01.read_bytes())
    assert r.status_code == 201
    assert (r.json()["event"]["night"], r.json()["recorded_at_source"]) == ("Noaptea 4", "fan")
    assert clips.get(client.queued[0])["events"][0]["line"] == EVENT_LINE
