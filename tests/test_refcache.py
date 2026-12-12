"""The reference cache (glow/refcache.py): every part of a reference is analysed once, and nothing changes because of it.

Without footage: a synthetic 110 s concert (150 BPM, drops at 16, 60 and 92 s; the one at 60 s sits on a chunk edge)
written as wav and as AAC, the same concert as an mp4 whose sound starts after its picture, and two fake kinds
("clock", "slow") that make hits, misses and locks easy to count.
With footage (needs_footage): fan_01 ... fan_06 with an empty cache, then a warm one.
"""
from __future__ import annotations

import dataclasses
import json
import multiprocessing
import os
import subprocess
import threading
import time
import uuid
from pathlib import Path

import numpy as np
import pytest
from scipy.signal import butter, correlate, sosfilt

from glow import refcache
from glow.agents import sent as SENT
from glow.agents import sync as SYNC
from glow.media import audio_delay, decode_audio, probe
from glow.music import music_map
from tests.conftest import ROOT, needs_footage

SR, BPM = 48000, 150
PERIOD = 60 / BPM
DROPS_S = (16.0, 60.0, 92.0)
CONCERT_S = 110.0


# ------------------------------------------------------------------ fixtures
@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch) -> Path:
    """Every test gets its own empty cache folder."""
    root = tmp_path / "refcache"
    monkeypatch.setattr(refcache, "CACHE_DIR", root)
    return root


def concert(seconds: float = CONCERT_S) -> np.ndarray:
    """A kick on every beat and a hi-hat between; a held bass note, loud for 8 bars from each drop, quiet elsewhere."""
    rng = np.random.default_rng(5)
    n = int(seconds * SR)
    t = np.arange(n) / SR
    k = np.arange(int(0.25 * SR)) / SR
    kick = np.sin(2 * np.pi * (45 * k + 110 / 30 * (1 - np.exp(-30 * k)))) * np.exp(-14 * k) * 0.5
    hat = sosfilt(butter(2, 7000, btype="high", fs=SR, output="sos"), rng.standard_normal(int(0.04 * SR)))
    hat *= np.exp(-np.arange(len(hat)) / SR * 120) * 0.2
    loud = np.zeros(n)
    for d in DROPS_S:
        loud[int(d * SR):int((d + 32 * PERIOD) * SR)] = 1.0
    loud = np.convolve(loud, np.ones(960) / 960, mode="same")             # 20 ms ramps
    y = 0.004 * rng.standard_normal(n) + np.sin(2 * np.pi * 55 * t) * (0.03 + 0.3 * loud)
    for beat in np.arange(0, seconds - 0.4, PERIOD):
        i, j = int(round(beat * SR)), int(round((beat + PERIOD / 2) * SR))
        y[i:i + len(kick)] += kick[: n - i]
        y[j:j + len(hat)] += hat[: max(0, n - j)]
    return (y / np.abs(y).max() * 0.8).astype(np.float32)


def write(path: Path, y: np.ndarray, *codec: str) -> Path:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-", *codec, str(path)],
                   input=y.tobytes(), check=True)
    return path


@pytest.fixture(scope="module")
def refs(tmp_path_factory) -> dict[str, Path]:
    """The synthetic concert as wav (decodes are exact) and as AAC (like a camera's or a phone's file)."""
    d = tmp_path_factory.mktemp("refs")
    y = concert()
    return {"wav": write(d / "concert.wav", y, "-c:a", "pcm_s16le"),
            "aac": write(d / "concert.m4a", y, "-c:a", "aac", "-b:a", "160k")}


@pytest.fixture
def ref(tmp_path) -> Path:
    """A reference file for the fake kinds: a second of silence (its hash is the key)."""
    return write(tmp_path / "reference.wav", np.zeros(SR, np.float32), "-c:a", "pcm_s16le")


# fake kinds: "clock" gives 10 values per second, each value its own time; "slow" is the same, but takes 0.5 s
# and leaves one file per computation in CALLS_DIR (counted across threads and processes)
CALLS_DIR: Path | None = None


def clock(path: Path, start_s: float, end_s: float) -> dict[str, np.ndarray]:
    return {"t": np.arange(round(start_s * 10), round(end_s * 10)) / 10}


def slow(path: Path, start_s: float, end_s: float) -> dict[str, np.ndarray]:
    (CALLS_DIR / uuid.uuid4().hex).touch()
    time.sleep(0.5)
    return clock(path, start_s, end_s)


def fake_kind(fn) -> refcache.Kind:
    return refcache.Kind(fn, version=1, rates={"t": 10}, margin_s=refcache.MARGIN_S)


@pytest.fixture(autouse=True)
def fake_kinds(monkeypatch):
    """Registered for each test only: the real kinds are untouched afterwards."""
    for name, fn in (("clock", clock), ("slow", slow)):
        monkeypatch.setitem(refcache.KINDS, name, fake_kind(fn))


def chunk_files(cache: Path, kind: str, version: int = 1) -> list[str]:
    return sorted(p.name for p in cache.glob(f"*/{kind}-v{version}-*/*.npz"))


# ------------------------------------------------------------------ the cache itself
def test_miss_then_hit(ref, cache):
    with refcache.counting() as first:
        a = refcache.get(ref, "clock", 12.3, 20.0)["t"]
    with refcache.counting() as second:
        b = refcache.get(ref, "clock", 12.3, 20.0)["t"]
    assert np.array_equal(a, np.arange(123, 200) / 10) and np.array_equal(a, b)
    assert (first["misses"], first["hits"]) == (1, 0)
    assert (second["misses"], second["hits"]) == (0, 1)
    assert second["by_kind"] == {"clock": {"hits": 1, "misses": 0, "reused": 0}}
    assert chunk_files(cache, "clock") == ["00000.npz"]
    assert [p.parent.name for p in cache.glob("*/*/00000.npz")] == ["clock-v1-chunk30s-margin1s-t10"]


def test_a_hit_is_an_entry_from_before_the_run_not_one_this_run_computed(ref):
    """Within one clip, SENT stores a chunk and POW reads it again: that is "reused", not a hit. A hit means another
    clip (or an earlier run) had done the work."""
    with refcache.counting() as cold:
        refcache.get(ref, "clock", 0, 10)
        refcache.get(ref, "clock", 5, 15)
    with refcache.counting() as warm:
        refcache.get(ref, "clock", 0, 10)
        refcache.get(ref, "clock", 5, 15)
    assert (cold["misses"], cold["reused"], cold["hits"]) == (1, 1, 0)
    assert (warm["misses"], warm["reused"], warm["hits"]) == (0, 0, 2)


def test_seconds_saved_is_the_stored_compute_time(ref, tmp_path):
    _calls(tmp_path)
    refcache.get(ref, "slow", 0, 5)                             # takes 0.5 s
    with refcache.counting() as warm:
        refcache.get(ref, "slow", 0, 5)
    assert warm["hits"] == 1 and warm["seconds_saved"] >= 0.5


def test_a_partial_overlap_computes_only_the_missing_chunks(ref, cache):
    with refcache.counting() as a:
        refcache.get(ref, "clock", 10.0, 40.0)                  # chunks 0 and 1
    with refcache.counting() as b:
        t = refcache.get(ref, "clock", 35.0, 70.0)["t"]         # chunk 1 again, chunks 2 new
    assert (a["misses"], a["hits"]) == (2, 0)
    assert (b["misses"], b["hits"]) == (1, 1)
    assert np.array_equal(t, np.arange(350, 700) / 10)          # stitched without a gap or a repeat
    assert chunk_files(cache, "clock") == ["00000.npz", "00001.npz", "00002.npz"]


def test_windows_on_and_across_chunk_edges(ref):
    """As many values as ffmpeg would give: from round(start * rate), round((end - start) * rate) of them."""
    for s, e in ((0.0, 30.0), (30.0, 60.0), (29.9, 30.1), (0.05, 95.55), (59.95, 60.0), (5.0, 5.0)):
        first = round(s * 10)
        want = np.arange(first, first + round((e - s) * 10)) / 10
        assert np.array_equal(refcache.get(ref, "clock", s, e)["t"], want), (s, e)


def test_a_version_bump_is_never_served_old_entries(ref, cache, monkeypatch):
    refcache.get(ref, "clock", 0, 10)
    monkeypatch.setitem(refcache.KINDS, "clock", dataclasses.replace(refcache.KINDS["clock"], version=2))
    with refcache.counting() as v2:
        refcache.get(ref, "clock", 0, 10)
    assert (v2["misses"], v2["hits"]) == (1, 0)
    assert chunk_files(cache, "clock", 1) == chunk_files(cache, "clock", 2) == ["00000.npz"]


def test_a_new_chunk_length_or_rate_is_never_served_old_entries(refs, monkeypatch):
    """Changing CHUNK_S, or a rate (e.g. music.ENV_SR) without a version bump, must not read entries cut differently."""
    refcache.get(refs["wav"], "audio48k", 0, 60)
    monkeypatch.setattr(refcache, "CHUNK_S", 20.0)
    with refcache.counting() as shorter:
        y = refcache.get(refs["wav"], "audio48k", 25.0, 35.0)["y"]
    assert shorter["hits"] == 0 and np.array_equal(y, decode_audio(refs["wav"], 48000, start=25.0, dur=10.0))
    monkeypatch.setattr(refcache, "CHUNK_S", 30.0)
    monkeypatch.setitem(refcache.KINDS, "clock", dataclasses.replace(refcache.KINDS["clock"], rates={"t": 20}))
    refcache.get(refs["wav"], "clock", 0, 5)
    with refcache.counting() as faster:
        t = refcache.get(refs["wav"], "clock", 0, 5)["t"]
    monkeypatch.setitem(refcache.KINDS, "clock", dataclasses.replace(refcache.KINDS["clock"], rates={"t": 10}))
    with refcache.counting() as back:
        refcache.get(refs["wav"], "clock", 0, 5)
    assert faster["hits"] == 1 and len(t) == 100 and back["misses"] == 1


@pytest.mark.parametrize("how", ["renamed over", "written in place"])
def test_a_replaced_reference_never_hits(ref, tmp_path, how):
    a = write(tmp_path / "a.wav", concert(4.0), "-c:a", "pcm_s16le")
    b = write(tmp_path / "b.wav", -concert(4.0), "-c:a", "pcm_s16le")   # same length, other sound
    target = tmp_path / "event_reference.wav"
    target.write_bytes(a.read_bytes())
    old = refcache.get(target, "audio48k", 0.5, 3.0)["y"]
    if how == "renamed over":
        os.replace(b, target)
    else:
        time.sleep(0.05)                                        # file times tick every few ms
        target.write_bytes(b.read_bytes())
    with refcache.counting() as after:
        new = refcache.get(target, "audio48k", 0.5, 3.0)["y"]
    assert (after["misses"], after["hits"]) == (1, 0)
    assert np.array_equal(new, decode_audio(target, 48000, start=0.5, dur=2.5)) and not np.allclose(new, old)


def test_the_same_missing_chunk_needed_twice_at_once_is_computed_once_threads(ref, tmp_path):
    _calls(tmp_path)
    results, stats = [None] * 4, [None] * 4

    def clip(i):
        with refcache.counting() as s:
            results[i] = refcache.get(ref, "slow", 3.0, 9.0)["t"]
        stats[i] = s

    threads = [threading.Thread(target=clip, args=(i,)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(list(CALLS_DIR.iterdir())) == 1
    assert all(np.array_equal(r, np.arange(30, 90) / 10) for r in results)
    assert sorted(s["misses"] for s in stats) == [0, 0, 0, 1]


def _get_in_a_process(ref: Path, root: Path, calls: Path, start, out: Path) -> None:
    """A fresh process (spawn): the cache folder, the "slow" kind and its counting folder are set up here; then it
    waits for the other processes, so all of them ask for the chunk at the same moment."""
    global CALLS_DIR
    CALLS_DIR, refcache.CACHE_DIR = calls, root
    refcache.KINDS["slow"] = fake_kind(slow)
    start.wait()
    with refcache.counting() as s:
        refcache.get(ref, "slow", 3.0, 9.0)
    out.write_text(json.dumps(s))


def test_the_same_missing_chunk_needed_twice_at_once_is_computed_once_processes(ref, tmp_path, cache):
    calls = _calls(tmp_path)
    ctx = multiprocessing.get_context("spawn")       # not fork: this process may already run other threads
    start = ctx.Barrier(3, timeout=60)
    procs = [ctx.Process(target=_get_in_a_process, args=(ref, cache, calls, start, tmp_path / f"stats{i}.json"))
             for i in range(3)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(timeout=90)
    assert [p.exitcode for p in procs] == [0, 0, 0]
    assert len(list(CALLS_DIR.iterdir())) == 1
    misses = sorted(json.loads((tmp_path / f"stats{i}.json").read_text())["misses"] for i in range(3))
    assert misses == [0, 0, 1]


@pytest.mark.parametrize("damage", ["garbage", "cut in half", "one byte flipped", "empty"])
def test_a_corrupt_entry_is_computed_again(ref, cache, damage):
    refcache.get(ref, "clock", 0, 10)
    (entry,) = cache.glob("*/clock-v1-*/00000.npz")
    data = entry.read_bytes()
    if damage == "garbage":
        entry.write_bytes(b"not an npz at all")
    elif damage == "cut in half":
        entry.write_bytes(data[: len(data) // 2])
    elif damage == "one byte flipped":
        i = data.index(b"\x93NUMPY") + 200                         # inside the stored array's values
        entry.write_bytes(data[:i] + bytes([data[i] ^ 0xFF]) + data[i + 1:])
    else:
        entry.write_bytes(b"")
    with refcache.counting() as again:
        t = refcache.get(ref, "clock", 0, 10)["t"]
    assert (again["misses"], again["hits"]) == (1, 0)
    assert np.array_equal(t, np.arange(0, 100) / 10)
    with refcache.counting() as then:
        refcache.get(ref, "clock", 0, 10)
    assert then["hits"] == 1                                        # and the repaired entry is used from then on


def test_a_writer_that_dies_mid_write_leaves_no_entry(ref, cache, monkeypatch):
    def dies(f, **arrays):
        f.write(b"PK\x03\x04 half an entry")
        raise OSError("disk full")

    with monkeypatch.context() as m:
        m.setattr(refcache.np, "savez", dies)
        with pytest.raises(OSError):
            refcache.get(ref, "clock", 0, 10)
    assert chunk_files(cache, "clock") == []
    assert not list(cache.rglob("*.tmp"))                           # the half-written file is removed too
    with refcache.counting() as s:
        refcache.get(ref, "clock", 0, 10)
    assert s["misses"] == 1


def test_the_file_hash_is_computed_once_per_version_of_the_file(ref, monkeypatch):
    first = refcache.file_hash(ref)
    with monkeypatch.context() as m:
        m.setattr(refcache.hashlib, "sha256", lambda: pytest.fail("hashed again"))
        assert refcache.file_hash(ref) == first


def test_a_rewrite_that_puts_the_old_mtime_back_is_a_new_file(ref):
    """cp -p, tar or rsync -t can rewrite a file in place with the same size and mtime; its ctime still changes."""
    old = refcache.file_hash(ref)
    st = ref.stat()
    time.sleep(0.05)
    data = bytearray(ref.read_bytes())
    data[-1000:] = bytes(range(256)) * 3 + bytes(232)
    with open(ref, "r+b") as f:
        f.write(data)
    os.utime(ref, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert (ref.stat().st_size, ref.stat().st_mtime_ns) == (st.st_size, st.st_mtime_ns)
    assert refcache.file_hash(ref) != old


def test_an_unknown_kind_says_which_kinds_exist(ref):
    with pytest.raises(KeyError, match="audio48k"):
        refcache.get(ref, "beats_v0", 0, 1)


def test_doctor_reports_the_cache_size(ref):
    refcache.get(ref, "clock", 0, 70)
    name, status, detail, _ = refcache.doctor_check()
    assert (name, status) == ("reference cache", "OK") and "3 entries of 1 reference(s)" in detail


# ------------------------------------------------------------------ the kinds: same results as without the cache
def test_fingerprint_moved_into_the_cache(refs, tmp_path):
    root = tmp_path / "custom"
    with refcache.counting() as cold:
        a = SYNC.reference_fingerprint(refs["aac"], cache_dir=root)
    with refcache.counting() as warm:
        b = SYNC.reference_fingerprint(refs["aac"], cache_dir=root)
    assert np.array_equal(a, SYNC.fingerprint(refs["aac"])) and np.array_equal(a, b)
    assert (cold["misses"], warm["hits"]) == (1, 1)
    assert len(list(root.glob(f"{refcache.file_hash(refs['aac'])}/fingerprint-v{SYNC.FINGERPRINT_VERSION}/all.npz"))) == 1


WINDOWS = [(0.0, 7.5), (2.25, 29.999), (17.123456, 47.5), (55.5, 64.25), (59.0, 61.0), (100.0, 109.9), (104.0, 115.0)]


@pytest.mark.parametrize("start,end", WINDOWS)
def test_audio48k_is_the_same_samples_as_a_direct_decode(refs, start, end):
    y = refcache.get(refs["wav"], "audio48k", start, end)["y"]
    assert np.array_equal(y, decode_audio(refs["wav"], 48000, start=start, dur=end - start))


@pytest.mark.parametrize("offset", [-1.3, 0.0, 17.123456, 28.5, 95.0, 104.2])
def test_sents_reference_window_is_unchanged(refs, offset):
    """Sample for sample on a wav reference, clip starting before the reference and running past its end included."""
    n = int(12.4 * SR)
    cached = SENT.reference_window(refs["wav"], offset, n)
    assert len(cached) == n
    assert np.array_equal(cached, SENT.reference_window(refs["wav"], offset, n, cached=False))


def test_sents_reference_window_on_aac_differs_only_by_where_decoding_starts(refs):
    """AAC: a decode that starts elsewhere re-draws the bands AAC stores as 'noise like this' (ffmpeg's encoder does
    that for noisy bands), so cached and direct decodes differ there, as two direct decodes from different points do
    today. The music itself is the same: the difference stays far below the signal."""
    n = int(12.0 * SR)
    for offset in (17.123456, 55.0):
        a = SENT.reference_window(refs["aac"], offset, n)
        b = SENT.reference_window(refs["aac"], offset, n, cached=False)
        residual_db = 10 * np.log10(np.mean((a - b)[2048:] ** 2) / np.mean(b[2048:] ** 2))
        assert residual_db < -25, residual_db


# windows of fan clips (seconds in the reference); music_map adds 8 s for the beats and 30 s for the drops' context
CLIPS = [(2.0, 14.0), (20.0, 40.0), (52.0, 70.0), (85.0, 108.0)]


def grid_error_ms(times) -> np.ndarray:
    t = np.asarray(times)
    return (t - np.round(t / PERIOD) * PERIOD) * 1000


@pytest.mark.parametrize("start,end", CLIPS)
def test_music_map_through_the_cache_is_unchanged_on_wav(refs, start, end):
    """Tempo, grid, phase and drops are still fitted per window, on the same sound: the same beats and drops."""
    before = music_map(refs["wav"], start, end)
    after = music_map(refs["wav"], start, end, cached=True)
    warm = music_map(refs["wav"], start, end, cached=True)
    for k in ("bpm", "steady", "beats", "drops"):
        assert after[k] == before[k] == warm[k], k
    assert before["steady"] and np.mean(np.abs(grid_error_ms(before["beats"])) <= 20) >= 0.95
    assert before["beats"][0] <= max(0.0, start - 8) + 2 and before["beats"][-1] >= min(CONCERT_S, end + 8) - 2
    reachable = [d for d in DROPS_S if before["beats"][0] + 4 * PERIOD <= d <= before["beats"][-1] - 4 * PERIOD]
    assert len(after["drops"]) == len(reachable) and all(min(abs(x["t"] - d) for x in after["drops"]) <= PERIOD for d in reachable)


@pytest.mark.parametrize("start,end", CLIPS)
def test_music_map_through_the_cache_on_aac_stays_within_the_tolerances(refs, start, end):
    """AAC re-draws its noise bands where decoding starts (see above): the beats may move by a few ms, within the
    tolerance tests/test_pow.py holds the reference to, and the drops are the same."""
    before = music_map(refs["aac"], start, end)
    after = music_map(refs["aac"], start, end, cached=True)
    assert after["steady"] and abs(np.median(np.diff(after["beats"])) - PERIOD) <= 0.005
    assert np.mean(np.abs(grid_error_ms(after["beats"])) <= 20) >= 0.95
    assert len(after["drops"]) == len(before["drops"])
    assert all(abs(a["t"] - b["t"]) <= 0.02 for a, b in zip(after["drops"], before["drops"], strict=True))


def test_music_map_reads_only_what_it_needs(refs):
    """A 12 s clip at 52-64 s: beats over 44-72 s (chunks 1-2), the 1 ms phase from audio48k over the same window,
    the drops' context 30 s around the beats, about 14-101 s (chunks 0-3, two of them already there)."""
    with refcache.counting() as s:
        music_map(refs["wav"], 52.0, 64.0, cached=True)
    assert s["by_kind"] == {"music": {"misses": 4, "reused": 2, "hits": 0},
                            "audio48k": {"misses": 2, "reused": 0, "hits": 0}}, s


# ------------------------------------------------------------------ a reference whose sound starts after its picture
def concert_with_a_melody(seconds: float) -> np.ndarray:
    """The concert plus a random note every 0.2 s, so that no two moments sound alike (SYNC is sure where a clip is)."""
    y = concert(seconds).astype(np.float64)
    rng = np.random.default_rng(7)
    t = np.arange(int(0.2 * SR)) / SR
    for k in range(int(seconds / 0.2) - 1):
        i = int(k * 0.2 * SR)
        y[i:i + len(t)] += 0.15 * np.sin(2 * np.pi * 220 * 2 ** (rng.integers(0, 24) / 12) * t) * np.exp(-8 * t)
    return (y / np.abs(y).max() * 0.8).astype(np.float32)


def mp4(path: Path, wav: Path, seconds: float, *audio_in: str) -> Path:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=size=320x240:rate=30:duration={seconds}",
                    *audio_in, "-i", str(wav), "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "ultrafast",
                    "-c:a", "aac", "-b:a", "160k", str(path)], check=True)
    return path


@pytest.fixture(scope="module")
def late_sound(tmp_path_factory) -> tuple[Path, Path]:
    """A 60 s mp4 reference whose sound starts about 28 ms after its picture (common in camera files and in files cut
    with -c copy), and a phone clip of 12-24 s of the same concert."""
    d = tmp_path_factory.mktemp("late")
    y = concert_with_a_melody(60.0)
    ref = mp4(d / "stage.mp4", write(d / "concert.wav", y, "-c:a", "pcm_s16le"), 60.2, "-itsoffset", "0.05")
    phone = y[12 * SR:24 * SR] * 0.7 + 0.01 * np.random.default_rng(1).standard_normal(12 * SR).astype(np.float32)
    clip = mp4(d / "phone.mp4", write(d / "phone.wav", phone.astype(np.float32), "-c:a", "pcm_s16le"), 12.0)
    return ref, clip


def lag_samples(a: np.ndarray, b: np.ndarray, max_lag: int = 4800) -> int:
    """How many samples later b's sound comes in a (0 = aligned), searched within +-max_lag."""
    cc = correlate(a, b, mode="full", method="fft")
    mid = len(b) - 1
    return int(np.argmax(cc[mid - max_lag:mid + max_lag + 1])) - max_lag


def test_a_reference_whose_sound_starts_after_its_picture(late_sound):
    """From 0, ffmpeg starts at the first audio sample; from anywhere else (-ss), at that time of the file. Chunk 0
    must use the file's time like every other chunk and like the direct decodes, or SENT subtracts the wrong moment
    and POW's beats move by the delay (measured before the fix: +28 ms lag, beats up to 29 ms off)."""
    ref, clip = late_sound
    assert 0.02 <= audio_delay(ref) <= 0.04
    sync = SYNC.align(clip, ref)
    assert sync["status"] == "ok", sync
    off = sync["ref_offset_s"]
    phone = decode_audio(clip, SR)
    n = len(phone)
    direct = SENT.reference_window(ref, off, n, cached=False)
    cached = SENT.reference_window(ref, off, n)
    assert lag_samples(phone, cached) == lag_samples(phone, direct)
    for start in (off, off + 14.0):                             # inside chunk 0, then across the 30 s chunk edge
        direct = SENT.reference_window(ref, start, n, cached=False)
        cached = SENT.reference_window(ref, start, n)
        for part in (slice(0, 3 * SR), slice(n - 3 * SR, n)):
            assert abs(lag_samples(direct[part], cached[part])) <= 1, (start, part)
    before = music_map(ref, off, off + 12.0, offset_s=-off)
    after = music_map(ref, off, off + 12.0, offset_s=-off, cached=True)
    assert len(after["beats"]) == len(before["beats"]) and len(after["drops"]) == len(before["drops"]) >= 1
    assert np.abs(np.array(after["beats"]) - np.array(before["beats"])).max() <= 0.001
    assert all(abs(a["t"] - b["t"]) <= 0.001 for a, b in zip(after["drops"], before["drops"], strict=True))
    # the fingerprint is the whole file from its first audio sample, as before the cache: not shifted
    assert np.array_equal(SYNC.reference_fingerprint(ref), SYNC.fingerprint(ref))


# ------------------------------------------------------------------ the synthetic footage (fan_01 ... fan_06)
FANS = [f"fan_0{i}" for i in range(1, 7)]


def _reference_side(clip: Path, sync: dict, cached: bool) -> dict:
    """What a clip needs from the reference after SYNC: SENT's reference window and POW's music map."""
    ref = ROOT / sync["reference"]
    off, n = sync["ref_offset_s"], len(decode_audio(clip, SR))
    dur = probe(str(clip))["duration"]
    return {"sent_ref": SENT.reference_window(ref, off, n, cached=cached),
            "music": music_map(ref, off, off + dur, offset_s=-off, cached=cached)}


@needs_footage
def test_footage_empty_cache_then_warm(tmp_path):
    truth = json.loads((ROOT / "footage" / "ground_truth.json").read_text())
    clips = {fan: ROOT / "footage" / "fans" / f"{fan}.mp4" for fan in FANS}
    syncs = {fan: SYNC.run(clip, run_dir=tmp_path / fan, plot=False) for fan, clip in clips.items()}
    assert all(s["status"] == "ok" for s in syncs.values())
    passes = []
    for _ in range(2):
        stats, out = {}, {}
        for fan, clip in clips.items():
            with refcache.counting() as stats[fan]:
                out[fan] = _reference_side(clip, syncs[fan], cached=True)
        passes.append((stats, out))
    (cold_stats, cold), (warm_stats, warm) = passes
    first = cold_stats[FANS[0]]
    assert first["misses"] > 0 and first["hits"] == 0                  # nothing was there before the first clip
    assert all(s["misses"] == 0 and s["hits"] > 0 for s in warm_stats.values()), warm_stats
    for fan in FANS:
        assert np.array_equal(cold[fan]["sent_ref"], warm[fan]["sent_ref"])
        assert cold[fan]["music"]["beats"] == warm[fan]["music"]["beats"]
        assert cold[fan]["music"]["drops"] == warm[fan]["music"]["drops"]
        # the same quality as without the cache: beats on the true grid, the same drops (tests/test_pow.py tolerances)
        before = _reference_side(clips[fan], syncs[fan], cached=False)["music"]
        after = cold[fan]["music"]
        master = np.array(after["beats"]) + truth["fans"][fan]["master_offset_s"]
        err = np.abs(master - np.round(master / PERIOD) * PERIOD) * 1000
        assert np.mean(err <= 20) >= 0.95, (fan, err)
        assert len(after["drops"]) == len(before["drops"])
        assert all(abs(a["t"] - b["t"]) <= 0.02 for a, b in zip(after["drops"], before["drops"], strict=True))


def _calls(folder: Path) -> Path:
    """Start counting the "slow" kind's computations in a fresh folder."""
    global CALLS_DIR
    CALLS_DIR = folder / f"calls_{uuid.uuid4().hex}"
    CALLS_DIR.mkdir()
    return CALLS_DIR
