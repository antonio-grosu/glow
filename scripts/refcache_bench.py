"""Reference-side seconds per clip: without the cache, with an empty cache, with a warm one (glow/refcache.py).

    docker compose run --rm glow python scripts/refcache_bench.py [fan_01 fan_02 ...] [--full]

Reference side = what a clip needs from the reference once SYNC has placed it: SENT's reference window and POW's
music map (beats + drops). SYNC's fingerprint of the whole reference was cached before this change too; it is timed
on its own line.
  before   the old way: decoded and analysed for this clip alone (cached=False)
  empty    an empty cache: this clip computes the chunks it needs and stores them
  warm     the same clip again: everything read from the cache
Best of 3 each. --full then runs the whole chain (python -m glow.run) on the clips twice with one fresh cache and
prints each glow.json's cache line (hits = entries from before the run, misses = computed now, reused = computed in this
run and read again: pass 2 must have no misses) and whether every glow.verify check passed; the renders are kept in
runs/refcache_bench_<time>/ to watch. Every cache lives in a temporary folder, removed at the end: runs/cache/ref is
never touched.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from glow import orchestrator, refcache  # noqa: E402
from glow.agents import sent as SENT  # noqa: E402
from glow.agents import sync as SYNC  # noqa: E402
from glow.media import decode_audio, probe, show_path  # noqa: E402
from glow.music import music_map  # noqa: E402

REPEAT = 3
TEMP: list[Path] = []                    # removed at the end


def temp_dir() -> Path:
    TEMP.append(Path(tempfile.mkdtemp(prefix="refcache_bench_")))
    return TEMP[-1]


def reference_side(clip: Path, sync: dict, cached: bool) -> float:
    """Seconds spent on the reference for this clip: SENT's reference window + POW's music map."""
    ref, off = ROOT / sync["reference"], sync["ref_offset_s"]
    n, dur = len(decode_audio(clip, SENT.SR)), probe(str(clip))["duration"]
    t0 = time.perf_counter()
    SENT.reference_window(ref, off, n, cached=cached)
    music_map(ref, off, off + dur, offset_s=-off, cached=cached)
    return time.perf_counter() - t0


def fresh_cache() -> Path:
    refcache.CACHE_DIR = temp_dir()
    return refcache.CACHE_DIR


def timings(fans: list[str]) -> None:
    print(f"{'clip':<8} {'before':>8} {'empty':>8} {'warm':>8}   seconds on the reference side, best of {REPEAT}")
    for fan in fans:
        clip = ROOT / "footage" / "fans" / f"{fan}.mp4"
        sync = SYNC.run(clip, run_dir=temp_dir(), plot=False)
        if sync["status"] != "ok":
            print(f"{fan:<8} SYNC {sync['status']}: no reference side")
            continue
        before = min(reference_side(clip, sync, cached=False) for _ in range(REPEAT))
        empty = []
        for _ in range(REPEAT):
            fresh_cache()
            empty.append(reference_side(clip, sync, cached=True))
        warm = min(reference_side(clip, sync, cached=True) for _ in range(REPEAT))
        print(f"{fan:<8} {before:8.3f} {min(empty):8.3f} {warm:8.3f}")
    ref = ROOT / sync["reference"]
    fresh_cache()
    t0 = time.perf_counter()
    SYNC.reference_fingerprint(ref)
    t1 = time.perf_counter()
    SYNC.reference_fingerprint(ref)
    print(f"SYNC fingerprint of the whole reference ({show_path(ref)}): {t1 - t0:.3f} s empty, "
          f"{time.perf_counter() - t1:.3f} s warm (cached before this change too)")


def full(fans: list[str]) -> None:
    out = ROOT / "runs" / f"refcache_bench_{datetime.now():%Y%m%d-%H%M%S}"
    fresh_cache()
    edits: dict[str, list[tuple]] = {}
    for n in (1, 2):
        print(f"\npass {n} ({'empty cache' if n == 1 else 'warm cache'})")
        for fan in fans:
            report = orchestrator.run(ROOT / "footage" / "fans" / f"{fan}.mp4", run_dir=out / f"pass{n}" / fan, log=lambda _: None)
            c = report["cache"]
            kinds = ", ".join(f"{k} {v['hits']}h/{v['misses']}m/{v['reused']}r" for k, v in c["by_kind"].items())
            failed = [check["name"] for check in report.get("checks", []) if not check["ok"]]
            print(f"  {fan}: cache hits {c['hits']}, misses {c['misses']}, reused {c['reused']}, "
                  f"saved {c['seconds_saved']:.2f} s ({kinds}); "
                  f"every glow.verify check passed: {report.get('ok')}" + (f", failed: {failed}" if failed else "")
                  + f"; sent {report['seconds'].get('sent')} s, pow {report['seconds'].get('pow')} s")
            edl = json.loads((ROOT / report["edl"]).read_text())
            edl["audio"].pop("near_stem", None)                     # the path of this run's near.wav
            edits.setdefault(fan, []).append((edl, (out / f"pass{n}" / fan / "near.wav").read_bytes()))
    same = [fan for fan, (a, b) in edits.items() if a == b]
    print(f"\nEDL and SENT's near.wav identical with an empty and a warm cache: {len(same)} of {len(edits)}; "
          f"renders in {show_path(out)}")


def main() -> None:
    args = sys.argv[1:]
    fans = [a for a in args if not a.startswith("-")] or [f"fan_0{i}" for i in range(1, 7)]
    missing = [f for f in fans if not (ROOT / "footage" / "fans" / f"{f}.mp4").exists()]
    if missing:
        sys.exit(f"no footage for {', '.join(missing)}: see README.md (scripts/use_synthetic_footage.py)")
    fresh_cache()                        # before anything reads the reference (SYNC's fingerprint included)
    try:
        timings(fans)
        if "--full" in args:
            full(fans)
    finally:
        for d in TEMP:
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    main()
