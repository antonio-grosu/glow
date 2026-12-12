"""Reference cache: every part of a reference recording is analysed once, whoever's clip needs it.

An event has one long reference recording (CLAUDE.md section 12) and thousands of fan clips of it. Every clip needs the
same things from the part of the reference it covers, so they are stored per kind and per fixed chunk:

    runs/cache/ref/<sha256 of the file>/<kind>-v<version>/<chunk>.npz

  kinds       fingerprint (SYNC, whole file), audio48k (SENT, decoded sound per chunk), music (POW, the sound the music
              map listens to, per chunk). A new kind is one more @kind function; the others are not touched.
  chunks      30 s each. A chunk is computed from MARGIN_S before its start to MARGIN_S after its end and keeps only
              its own 30 s, so the chunks join without seams (a decoder needs a little run-up). Every chunk is on the
              file's time axis, the one ffmpeg -ss uses (chunk 0 too, when the sound starts after the picture).
  key         the file's sha256 (a replaced reference never hits) + the kind's version, chunk length, margin and rates
              in the folder name (changed code or settings never hit), e.g. music-v1-chunk30s-margin1s-onsets12000-bass4000.
  safe        written under a temporary name, then renamed: a half-written entry is never read, a corrupt one is
              computed again. A lock file per entry (flock: threads and processes) makes two clips that need the
              same missing chunk compute it once; the second waits and reads it.

    refcache.get(ref, "audio48k", 12.5, 40.0)["y"]   # samples from 12.5 s to 40.0 s, stitched from chunks 0 and 1
"""
from __future__ import annotations

import fcntl
import hashlib
import math
import os
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from glow.media import audio_delay, decode_audio, probe

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "runs" / "cache" / "ref"
CHUNK_S = 30.0
MARGIN_S = 1.0          # decoders and resamplers need a few ms of run-up; 1 s is plenty


@dataclass(frozen=True)
class Kind:
    compute: Callable[[Path, float, float], dict[str, np.ndarray]]   # (file, start_s, end_s) -> named arrays
    version: int                                                      # bump when what compute returns changes
    rates: dict[str, int] | None                                      # values per second of each array; None = whole file
    margin_s: float


KINDS: dict[str, Kind] = {}


def kind(name: str, version: int, rates: dict[str, int] | None = None, margin_s: float = MARGIN_S):
    """Register a function as a kind of cached analysis. Chunked kinds return arrays that start at start_s."""
    def register(fn):
        KINDS[name] = Kind(fn, version, rates, margin_s)
        return fn
    return register


@kind("audio48k", version=1, rates={"y": 48000})
def audio48k(path: Path, start_s: float, end_s: float) -> dict[str, np.ndarray]:
    """The reference's sound at 48 kHz (SENT removes it from the phone's sound; POW's beat phase)."""
    return {"y": decode_audio(path, 48000, start=start_s, dur=end_s - start_s)}


# ------------------------------------------------------------------ keys
_HASHES: dict[tuple, str] = {}


def file_hash(path: str | Path) -> str:
    """sha256 of the file's bytes, computed once per version of the file (same path, inode, size, mtime and ctime:
    a rewrite that puts the old mtime back still changes the ctime)."""
    p = Path(path).resolve()
    st = p.stat()
    key = (str(p), st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    if key not in _HASHES:
        h = hashlib.sha256()
        with open(p, "rb") as f:
            while block := f.read(1 << 20):
                h.update(block)
        _HASHES[key] = h.hexdigest()
    return _HASHES[key]


# ------------------------------------------------------------------ stats per run
_STATS: ContextVar[tuple[dict, set] | None] = ContextVar("refcache_stats", default=None)


@contextmanager
def counting():
    """Count what everything inside (one clip) got from the cache: {hits, misses, reused, seconds_saved, by_kind}.
    hits: entries that were there before (another clip, an earlier run); misses: computed now; reused: computed in
    this run and read again (SENT stores a chunk, POW reads it). So "another clip's work was reused" is hits > 0, and
    "nothing was computed" is misses == 0."""
    stats = {"hits": 0, "misses": 0, "reused": 0, "seconds_saved": 0.0, "by_kind": {}}
    token = _STATS.set((stats, set()))
    try:
        yield stats
    finally:
        _STATS.reset(token)


def _count(kind_name: str, file: Path, hit: bool, seconds: float) -> None:
    ctx = _STATS.get()
    if ctx is None:
        return
    stats, computed_now = ctx
    if not hit:
        computed_now.add(file)
    outcome = "misses" if not hit else "reused" if file in computed_now else "hits"
    one = stats["by_kind"].setdefault(kind_name, {"hits": 0, "misses": 0, "reused": 0})
    one[outcome] += 1
    stats[outcome] += 1
    if outcome == "hits":
        stats["seconds_saved"] = round(stats["seconds_saved"] + seconds, 3)


# ------------------------------------------------------------------ entries on disk
def _load(file: Path) -> dict[str, np.ndarray] | None:
    """The arrays of an entry, or None if it is missing or broken (truncated, bad checksum, not an npz)."""
    try:
        with np.load(file) as f:
            return {k: f[k] for k in f.files}      # reads every array: a bad checksum or a cut-off file fails here
    except Exception:  # noqa: BLE001  missing or corrupt: computed again, never used
        return None


def _save(file: Path, arrays: dict[str, np.ndarray]) -> None:
    """Write under a temporary name, then rename: readers see the old state or the whole entry, never half of it."""
    tmp = file.with_name(f".{file.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with open(tmp, "wb") as f:
            np.savez(f, **arrays)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, file)
    finally:
        tmp.unlink(missing_ok=True)                 # only left if writing failed


@contextmanager
def _locked(file: Path):
    """An exclusive lock per entry, held while it is computed (works across threads and processes)."""
    file.parent.mkdir(parents=True, exist_ok=True)
    with open(file.with_name(file.name + ".lock"), "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def _entry(file: Path, kind_name: str, compute: Callable[[], dict[str, np.ndarray]]) -> dict[str, np.ndarray]:
    """One entry: read it, or compute and store it (once, whoever asks at the same moment)."""
    found = _load(file)
    if found is None:
        with _locked(file):
            found = _load(file)                     # someone else may have computed it while we waited
            if found is None:
                t0 = time.perf_counter()
                arrays = compute()
                seconds = time.perf_counter() - t0
                _save(file, {**arrays, "_seconds": np.float64(seconds)})
                _count(kind_name, file, hit=False, seconds=seconds)
                return arrays
    seconds = float(found.pop("_seconds", 0.0))
    _count(kind_name, file, hit=True, seconds=seconds)
    return found


def _chunk(k: Kind, path: Path, i: int) -> dict[str, np.ndarray]:
    """Chunk i of a reference: computed with a margin on both sides, only its own CHUNK_S kept (less at the end)."""
    c0, c1 = i * CHUNK_S, (i + 1) * CHUNK_S
    a = max(0.0, c0 - k.margin_s)
    out = k.compute(path, a, c1 + k.margin_s)
    # from 0, ffmpeg starts at the first audio sample; from anywhere else, at that time of the file. When the sound
    # starts after the picture, put the gap in front: chunk 0 then has the same time axis as the others and as -ss.
    delay = audio_delay(path) if a == 0 else 0.0
    own = {}
    for name, rate in k.rates.items():
        y = out[name]
        if round(delay * rate):
            y = np.concatenate([np.zeros(round(delay * rate), y.dtype), y])
        lo = round(c0 * rate) - round(a * rate)
        own[name] = y[lo:lo + round(c1 * rate) - round(c0 * rate)]
    return own


def _folder(kind_name: str, k: Kind) -> str:
    """Everything that decides what an entry holds is in its folder's name, so changing any of it never reads old
    entries: the version, and for chunked kinds the chunk length, the margin and each array's rate."""
    if k.rates is None:
        return f"{kind_name}-v{k.version}"
    rates = "-".join(f"{name}{rate}" for name, rate in k.rates.items())
    return f"{kind_name}-v{k.version}-chunk{CHUNK_S:g}s-margin{k.margin_s:g}s-{rates}"


# ------------------------------------------------------------------ the API
def get(ref: str | Path, kind_name: str, start_s: float = 0.0, end_s: float | None = None,
        root: Path | None = None) -> dict[str, np.ndarray]:
    """The analysis `kind_name` of the reference between start_s and end_s (seconds in the file), from the cache.
    Only the chunks not stored yet are computed. A whole-file kind ignores start_s and end_s.
    Chunked kinds give as many values as ffmpeg would: from round(start_s * rate), round((end_s - start_s) * rate)
    of them, fewer where the file ends."""
    if kind_name not in KINDS:
        raise KeyError(f"unknown cache kind {kind_name!r} (known: {', '.join(KINDS)}); import the module that defines it")
    k = KINDS[kind_name]
    path = Path(ref)
    folder = (root or CACHE_DIR) / file_hash(path) / _folder(kind_name, k)
    if k.rates is None:
        return _entry(folder / "all.npz", kind_name, lambda: k.compute(path, 0.0, math.inf))

    start_s = max(0.0, start_s)
    end_s = probe(str(path))["duration"] if end_s is None else end_s
    first = int(start_s // CHUNK_S)
    last = max(first, math.ceil(end_s / CHUNK_S) - 1)
    parts = [_entry(folder / f"{i:05d}.npz", kind_name, lambda i=i: _chunk(k, path, i)) for i in range(first, last + 1)]
    out = {}
    for name, rate in k.rates.items():
        y = np.concatenate([p[name] for p in parts])
        lo = round(start_s * rate) - round(first * CHUNK_S * rate)
        out[name] = y[lo:lo + max(0, round((end_s - start_s) * rate))]
    return out


def doctor_check() -> tuple[str, str, str, str]:
    """(name, status, detail, fix) for `python -m glow.doctor`: how much the reference cache holds."""
    files = list(CACHE_DIR.rglob("*.npz")) if CACHE_DIR.exists() else []
    size = sum(p.stat().st_size for p in files)
    refs = len({p.relative_to(CACHE_DIR).parts[0] for p in files})
    return ("reference cache", "OK", f"{size / 1e6:.1f} MB, {len(files)} entries of {refs} reference(s) in runs/cache/ref "
            "(kept indefinitely; delete the folder to free the space)", "")
