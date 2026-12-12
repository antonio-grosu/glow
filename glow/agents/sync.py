"""SYNC agent: finds where a fan clip sits on the concert's master timeline, by its sound.

    python -m glow.agents.sync footage/fans/fan_03.mp4 [--ref footage/official/stage_cam.mp4] [--run runs/<id>]

The reference is the sound of an official camera (there is no mixing-desk recording). Nothing here is specific to
"official": it aligns any two recordings of the same moment, so CREW / CHOIR can align phone to phone too.

How, coarse to fine:
  1. rhythm fingerprint  where the drums hit (onset strength), 100 values per second, for the clip and the reference
  2. coarse search       slide the clip's fingerprint over the whole reference (normalised correlation via FFT):
                         the best place, how far it stands out from the rest (peak_z) and how close the
                         runner-up elsewhere comes (ambiguity; a repeated chorus makes two places fit)
  3. fine alignment      GCC-PHAT on the 48 kHz sound within +-150 ms of that place. It compares *when* every frequency
                         arrives, not how loud it is, so a phone mic that cuts the bass does not shift the result.
                         (Plain correlation was ~12 ms off on the short chorus clips; GCC-PHAT ~0.001 ms.)
  4. agreement           three parts of the clip are aligned separately and must agree within 2 ms
Status: ok | unsure (two places fit almost as well, or the parts disagree) | not_found (nothing stands out).
If it is not ok, the EDL must not cut to official cameras for this clip (glow.edl enforces it): a fan-only edit is
better than a drone shot of another moment. Writes runs/<run_id>/sync.json and sync.png (debug plot).
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np
from numpy.fft import irfft, rfft, rfftfreq
from scipy.ndimage import uniform_filter1d
from scipy.signal import fftconvolve

from glow import refcache
from glow.media import decode_audio, probe, show_path

ROOT = Path(__file__).resolve().parent.parent.parent

# fingerprint
ENV_SR, HOP, N_FFT, N_MELS = 12000, 120, 1024, 64       # 12000 / 120 = 100 fingerprint values per second
ENV_RATE = ENV_SR / HOP
CHUNK_S = 60                                            # the reference is read 60 s at a time (a 1 h set fits in memory)
FINGERPRINT_VERSION = 1                                 # bump when the fingerprint changes (invalidates the cache)
# fine alignment
FINE_SR = 48000
SEARCH_S = 0.15
BAND_HZ = (100.0, 8000.0)
# decision (calibrated on the cases in tests/test_sync.py; measured values in CLAUDE.md section 5)
TOP_K = 8                   # places kept from the coarse search
MIN_SEPARATION_S = 0.25     # ...at least this far apart: less than one beat, so a place one or two beats away from the
                            # rhythm's favourite (music repeats every bar) is still checked against the full sound
Z_MIN = 5.0                 # coarse: below this the rhythm fits nowhere better than chance -> not_found
COHERENCE_MIN = 0.10        # fine: below this the sound matches nowhere -> not_found
COHERENCE_GOOD = 0.30       # a clean match (confidence 1 on this criterion)
AMBIGUITY_MAX = 0.6         # coherence of the runner-up place / best above this -> two places fit -> unsure
SPREAD_MAX_MS = 2.0         # the clip's parts must agree within this


# ------------------------------------------------------------------ 1. rhythm fingerprint
def _mel_stream(path: str | Path) -> np.ndarray:
    """Mel power spectrogram (N_MELS x frames) of a whole file, decoded and processed in CHUNK_S pieces."""
    import librosa

    cmd = ["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(ENV_SR), "-f", "f32le", "-"]
    chunk = CHUNK_S * ENV_SR
    buf, out = np.zeros(0, np.float32), []
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as p:
        while True:
            data = p.stdout.read(chunk * 4)
            buf = np.concatenate([buf, np.frombuffer(data, np.float32)])
            frames = (len(buf) - N_FFT) // HOP + 1 if len(buf) >= N_FFT else 0
            if frames > 0:
                seg = buf[:(frames - 1) * HOP + N_FFT]
                out.append(librosa.feature.melspectrogram(y=seg, sr=ENV_SR, n_fft=N_FFT, hop_length=HOP, n_mels=N_MELS,
                                                          fmin=60, fmax=5500, center=False, power=2.0))
                buf = buf[frames * HOP:]
            if len(data) < chunk * 4:
                break
    return np.concatenate(out, axis=1) if out else np.zeros((N_MELS, 0), np.float32)


def fingerprint(path: str | Path) -> np.ndarray:
    """Onset strength at 100 values/s: how much new energy appears in each frame (drum hits, attacks)."""
    db = 10 * np.log10(_mel_stream(path) + 1e-10)        # absolute dB, identical across chunks
    flux = np.maximum(0.0, np.diff(db, axis=1)).mean(axis=0)
    env = np.concatenate([[0.0], flux])
    env = env - uniform_filter1d(env, size=int(0.5 * ENV_RATE))  # keep the hits, drop the slow loudness trend
    return env.astype(np.float32)


@refcache.kind("fingerprint", version=FINGERPRINT_VERSION)
def _whole_fingerprint(path: Path, start_s: float, end_s: float) -> dict[str, np.ndarray]:
    """Cache kind "fingerprint": the whole recording at once (the coarse search slides over all of it)."""
    return {"env": fingerprint(path)}


def reference_fingerprint(path: str | Path, cache_dir: Path | None = None) -> np.ndarray:
    """Fingerprint of a reference, cached (glow/refcache.py): one concert recording serves thousands of fan clips."""
    return refcache.get(path, "fingerprint", root=cache_dir)["env"]


# ------------------------------------------------------------------ 2. coarse search
def normalised_correlation(clip_env: np.ndarray, ref_env: np.ndarray) -> np.ndarray:
    """Pearson correlation of the clip fingerprint with every same-length window of the reference fingerprint."""
    m = len(clip_env)
    c = clip_env - clip_env.mean()
    c = c / (np.linalg.norm(c) + 1e-12)
    num = fftconvolve(ref_env, c[::-1], mode="valid")
    cs = np.cumsum(np.concatenate([[0.0], ref_env]))
    cs2 = np.cumsum(np.concatenate([[0.0], ref_env.astype(np.float64) ** 2]))
    s, s2 = cs[m:] - cs[:-m], cs2[m:] - cs2[:-m]
    return num / np.sqrt(np.maximum(s2 - s * s / m, 1e-12))


def candidates(r: np.ndarray, k: int = TOP_K) -> list[int]:
    """The k best places, at least MIN_SEPARATION_S apart. Music repeats every bar, so the rhythm alone often
    finds several places that fit almost equally well; the fine step decides between them."""
    sep = MIN_SEPARATION_S * ENV_RATE
    picked: list[int] = []
    for i in np.argsort(r)[::-1]:
        if all(abs(int(i) - j) > sep for j in picked):
            picked.append(int(i))
            if len(picked) == k:
                break
    return picked


def peak_z(r: np.ndarray) -> float:
    """How far the best place stands out from all the others (robust z-score)."""
    med = float(np.median(r))
    mad = float(np.median(np.abs(r - med))) * 1.4826
    return (float(r.max()) - med) / (mad + 1e-9)


# ------------------------------------------------------------------ 3. fine alignment
def gcc_phat(sig: np.ndarray, ref: np.ndarray, sr: int = FINE_SR) -> tuple[float, float, np.ndarray]:
    """Where `sig` starts inside `ref` (samples, sub-sample precise), its coherence 0..1, and the curve.
    PHAT keeps only the phase of the cross-spectrum, so every frequency band counts the same. Coherence is the peak
    height relative to a perfect match (all in-band phases lined up): high only at the true place."""
    n = len(sig) + len(ref)
    nfft = 1 << (n - 1).bit_length()
    x = rfft(ref, nfft) * np.conj(rfft(sig, nfft))
    x = x / (np.abs(x) + 1e-12)
    f = rfftfreq(nfft, 1 / sr)
    band = (f >= BAND_HZ[0]) & (f <= BAND_HZ[1])
    x[~band] = 0
    cc = irfft(x, nfft)[: len(ref) - len(sig) + 1]
    k = int(np.argmax(cc))
    frac = 0.0
    if 0 < k < len(cc) - 1:
        a, b, c = cc[k - 1], cc[k], cc[k + 1]
        den = a - 2 * b + c
        frac = float(0.5 * (a - c) / den) if den != 0 else 0.0
    coherence = float(cc[k]) / (2 * band.sum() / nfft)
    return float(k + frac), coherence, cc


def _windows(n: int, sr: int) -> list[tuple[int, int]]:
    """Split the clip into 3 parts (2 if shorter than 6 s, 1 if shorter than 4 s)."""
    dur = n / sr
    k = 3 if dur >= 6 else 2 if dur >= 4 else 1
    edges = np.linspace(0, n, k + 1).astype(int)
    return [(int(edges[i]), int(edges[i + 1])) for i in range(k)]


def _fine(clip: np.ndarray, a: int, b: int, coarse_s: float, ref_path, ref_dur: float):
    """GCC-PHAT of clip[a:b] around coarse_s: (clip start in the reference, coherence, lag, curve) or None."""
    start = coarse_s + a / FINE_SR - SEARCH_S
    lead = min(0.0, start)                       # cannot read before the reference starts
    start = max(0.0, start)
    if start + (b - a) / FINE_SR > ref_dur:
        return None
    ref = decode_audio(ref_path, FINE_SR, start=start, dur=(b - a) / FINE_SR + 2 * SEARCH_S + lead)
    if len(ref) < b - a + 1:
        return None
    lag, coh, cc = gcc_phat(clip[a:b], ref)
    return start + lag / FINE_SR - a / FINE_SR, coh, lag, cc


# ------------------------------------------------------------------ all together
def align(clip_path: str | Path, ref_path: str | Path, cache_dir: Path | None = None, debug: dict | None = None) -> dict:
    """Where clip_path starts inside ref_path (seconds of the reference), with status and confidence."""
    t0 = time.perf_counter()
    res: dict = {"status": "not_found", "ref_offset_s": None, "confidence": 0.0}

    def done(reason: str | None = None) -> dict:
        if reason:
            res["reason"] = reason
        res["seconds"] = round(time.perf_counter() - t0, 3)
        return res

    ref_dur = probe(str(ref_path))["duration"]
    clip_env = fingerprint(clip_path)
    ref_env = reference_fingerprint(ref_path, cache_dir)
    if len(clip_env) < 2 * ENV_RATE:
        return done("the clip is shorter than 2 s")
    if len(ref_env) <= len(clip_env):
        return done("the clip is not shorter than the reference")

    # coarse: a few places where the rhythm fits
    r = normalised_correlation(clip_env, ref_env)
    z = peak_z(r)
    cands = candidates(r)
    res.update(peak_z=round(z, 2), candidates_s=[round(c / ENV_RATE, 2) for c in cands])
    if debug is not None:
        debug.update(r=r, cands=cands, clip_env=clip_env, ref_env=ref_env, gcc=[])
    if z < Z_MIN:
        return done(f"the rhythm fits nowhere in the reference better than by chance (peak_z {z:.1f} < {Z_MIN})")

    # decide between them with GCC-PHAT on the full sound (middle of the clip, up to 8 s)
    clip = decode_audio(clip_path, FINE_SR)
    n = len(clip)
    probe_len = min(n, 8 * FINE_SR)
    pa = (n - probe_len) // 2
    scored = []
    for c in cands:
        fit = _fine(clip, pa, pa + probe_len, c / ENV_RATE, ref_path, ref_dur)
        if fit:
            scored.append((fit[1], fit[0], c))
    if not scored:
        return done("the clip runs past the end of the reference")
    scored.sort(reverse=True)
    coherence, _, best = scored[0]
    runner = scored[1] if len(scored) > 1 else None
    ambiguity = max(0.0, runner[0]) / coherence if runner and coherence > 0 else 0.0
    res.update(coherence=round(coherence, 3), ambiguity=round(ambiguity, 3),
               runner_up_offset_s=round(runner[1], 3) if runner else None,
               candidate_coherence=[{"offset_s": round(o, 3), "coherence": round(h, 3)} for h, o, _ in scored])
    if debug is not None:
        debug["scored"] = scored
    if coherence < COHERENCE_MIN:
        return done(f"no place in the reference matches the sound (coherence {coherence:.2f} < {COHERENCE_MIN})")

    # the clip's parts, aligned separately around the chosen place, must agree
    offsets, cohs = [], []
    for a, b in _windows(n, FINE_SR):
        fit = _fine(clip, a, b, best / ENV_RATE, ref_path, ref_dur)
        if not fit:
            continue
        offsets.append(fit[0])
        cohs.append(fit[1])
        if debug is not None:
            lag, cc = fit[2], fit[3]
            k, span = int(round(lag)), int(0.02 * FINE_SR)
            lo, hi = max(0, k - span), min(len(cc), k + span)
            debug["gcc"].append(((np.arange(lo, hi) - lag) / FINE_SR * 1000, cc[lo:hi] / (np.abs(cc).max() + 1e-12)))
    if not offsets:
        return done("the clip runs past the end of the reference")
    spread_ms = (max(offsets) - min(offsets)) * 1000

    reasons = []
    if ambiguity > AMBIGUITY_MAX:
        reasons.append(f"another place ({runner[1]:.2f} s) matches almost as well (ambiguity {ambiguity:.2f} > {AMBIGUITY_MAX})")
    if spread_ms > SPREAD_MAX_MS:
        reasons.append(f"the parts of the clip disagree by {spread_ms:.1f} ms (max {SPREAD_MAX_MS} ms)")
    # confidence: every criterion maps to 0..1 with 0.5 at its threshold; the weakest one decides
    parts = [
        0.5 + 0.5 * float(np.clip((coherence - COHERENCE_MIN) / (COHERENCE_GOOD - COHERENCE_MIN), 0, 1)),
        float(np.clip(1 - 0.5 * ambiguity / AMBIGUITY_MAX, 0, 1)),
        float(np.clip(1 - 0.5 * spread_ms / SPREAD_MAX_MS, 0, 1)),
    ]
    res.update(status="unsure" if reasons else "ok", ref_offset_s=round(float(np.median(offsets)), 6),
               confidence=round(min(parts), 2), windows_s=[round(o, 6) for o in offsets],
               window_coherence=[round(c, 3) for c in cohs], spread_ms=round(spread_ms, 3))
    return done("; ".join(reasons) if reasons else None)


# ------------------------------------------------------------------ song / section from the metadata
SECTION_ORDER = ["build-up", "drop", "chorus", "break", "drop 2", "outro"]


def _sections(s: dict) -> list[tuple[str, float, float]]:
    return [("build-up", s["master_start_s"], s["drop_s"]), ("drop", s["drop_s"], s["chorus_s"][0]),
            ("chorus", s["chorus_s"][0], s["chorus_s"][1]), ("break", s["break_s"][0], s["break_s"][1]),
            ("drop 2", s["drop2_s"], s["outro_s"]), ("outro", s["outro_s"], s["master_end_s"])]


def locate(master_start: float, duration: float, metadata: dict) -> dict:
    """Which set / song the clip is in, which sections it covers, and where in the set it starts."""
    end = master_start + duration
    for s in metadata.get("sets", []):
        if s["master_start_s"] - 0.5 <= master_start <= s["master_end_s"]:
            covered = [(n, max(a, master_start), min(b, end)) for n, a, b in _sections(s) if min(b, end) > max(a, master_start)]
            main = max(covered, key=lambda c: c[2] - c[1])[0] if covered else None
            t = master_start - s["master_start_s"]
            return {"artist": s["artist"], "song": s["song"], "stage": s.get("stage"), "section": main,
                    "sections": [{"name": n, "from_s": round(a, 3), "to_s": round(b, 3)} for n, a, b in covered],
                    "set_time": f"{int(t // 60):02d}:{t % 60:06.3f}"}
    return {"artist": None, "song": None, "section": None, "sections": [], "set_time": None}


# ------------------------------------------------------------------ outputs
def _plot(debug: dict, res: dict, path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(3, 1, figsize=(13, 9))
    r = debug["r"]
    t = np.arange(len(r)) / ENV_RATE
    ax[0].plot(t, r, lw=0.8, color="#555")
    for i, (coh, off, c) in enumerate(debug.get("scored", [])):
        ax[0].axvline(c / ENV_RATE, color="#19c23c" if i == 0 else "#f0932b", lw=1.5 if i == 0 else 0.8, ls="-" if i == 0 else "--",
                      label=f"{'chosen' if i == 0 else 'candidate'} {off:.3f} s, sound coherence {coh:.2f}")
    ax[0].set(title=f"1. Rhythm fingerprint slid over the reference (peak_z {res.get('peak_z')}); candidates decided by GCC-PHAT (ambiguity {res.get('ambiguity')})",
              xlabel="clip start inside the reference (s)", ylabel="correlation")
    ax[0].legend(loc="upper left", bbox_to_anchor=(1.01, 1.0), fontsize=8)
    for i, (lag_ms, cc) in enumerate(debug["gcc"]):
        ax[1].plot(lag_ms, cc, lw=1, label=f"part {i + 1}: {res['windows_s'][i]:.6f} s")
    ax[1].axvline(0, color="#19c23c", lw=1)
    ax[1].set(title=f"2. GCC-PHAT fine alignment per part (spread {res.get('spread_ms')} ms)", xlabel="ms around the chosen sample", ylabel="normalised")
    ax[1].legend(loc="upper left", bbox_to_anchor=(1.01, 1.0), fontsize=8)
    clip_env, ref_env = debug["clip_env"], debug["ref_env"]
    off = int(round((res.get("ref_offset_s") or res.get("coarse_offset_s") or 0) * ENV_RATE))
    n = min(len(clip_env), int(8 * ENV_RATE), len(ref_env) - off)
    tt = np.arange(n) / ENV_RATE
    z = lambda x: (x - x.mean()) / (x.std() + 1e-9)  # noqa: E731
    ax[2].plot(tt, z(ref_env[off:off + n]) + 3, lw=0.8, color="#1f77b4", label="reference")
    ax[2].plot(tt, z(clip_env[:n]), lw=0.8, color="#d62728", label="fan clip")
    ax[2].set(title="3. Fingerprints after alignment (first 8 s): the hits line up", xlabel="seconds into the clip", yticks=[])
    ax[2].legend(loc="upper left", bbox_to_anchor=(1.01, 1.0), fontsize=8)
    fig.suptitle(f"SYNC {Path(res['clip']).name}: {res['status']}, master offset {res.get('master_offset_s')} s, confidence {res['confidence']}")
    fig.tight_layout()
    fig.savefig(path, dpi=90)
    plt.close(fig)


def _metadata(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def run(clip_path: str | Path, ref_path: str | Path | None = None, metadata_path: str | Path | None = None,
        run_dir: str | Path | None = None, plot: bool = True) -> dict:
    """Entry point for the GLOW orchestrator: align one fan clip, write sync.json (+ sync.png), return the result."""
    meta = _metadata(Path(metadata_path) if metadata_path else ROOT / "footage" / "metadata.json")
    ref_rel = str(ref_path) if ref_path else meta.get("reference_audio")
    ref = (Path(ref_rel) if Path(ref_rel).is_absolute() else ROOT / ref_rel) if ref_rel else None
    ref_master = next((c["master_offset_s"] for c in meta.get("cameras", [])
                       if ref and (ROOT / c["file"]).resolve() == ref.resolve()), 0.0)

    debug: dict = {}
    if ref and ref.is_file():
        found = align(clip_path, ref, debug=debug)
    else:   # a server without the footage (GLOW_DEMO_NO_REFERENCE): the fan's own footage only, no official cameras
        found = {"status": "not_found", "ref_offset_s": None, "confidence": 0.0, "seconds": 0.0,
                 "reason": "no reference recording on this server" if ref else "no reference recording is set"}
    res = {"agent": "SYNC", "clip": show_path(clip_path), "reference": show_path(ref) if ref else None, **found}
    res["master_offset_s"] = round(ref_master + res["ref_offset_s"], 6) if res["ref_offset_s"] is not None else None
    if res["master_offset_s"] is not None:
        res.update(locate(res["master_offset_s"], probe(str(clip_path))["duration"], meta))
    res["usable_for_official_cameras"] = res["status"] == "ok"

    run_dir = Path(run_dir) if run_dir else ROOT / "runs" / f"sync_{Path(clip_path).stem}_{datetime.now():%Y%m%d-%H%M%S}"
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "sync.json").write_text(json.dumps(res, indent=2, ensure_ascii=False) + "\n")
    if plot and debug.get("gcc"):
        _plot(debug, res, run_dir / "sync.png")
    res["_run_dir"] = str(run_dir)
    return res


def edl_source(res: dict, clip_path: str | Path) -> dict:
    """The EDL `sources` entry for this clip. sync_status lets the validator refuse official cutaways when unsure."""
    return {"path": show_path(clip_path), "kind": "fan", "master_offset_s": res["master_offset_s"] or 0.0, "sync_status": res["status"]}


def summary(res: dict) -> str:
    """One line for the UI / console, like 'SYNC: Talk, chorus, 00:12.000 (ok, 0.97)'."""
    if res["status"] == "not_found":
        return f"SYNC: not found in the concert ({res.get('reason', '')})"
    what = ", ".join(x for x in (res.get("song"), res.get("section")) if x) or "outside the known sets"
    return f"SYNC: {what}, {res.get('set_time') or res['master_offset_s']} ({res['status']}, {res['confidence']})"


def main() -> None:
    args = sys.argv[1:]
    if not args or args[0].startswith("-"):
        sys.exit("usage: python -m glow.agents.sync <clip.mp4> [--ref <file>] [--run runs/<id>]")
    opt = {k: args[args.index(k) + 1] for k in ("--ref", "--run") if k in args}
    if not Path(args[0]).is_file():
        sys.exit(f"clip not found: {args[0]}")
    res = run(args[0], opt.get("--ref"), run_dir=opt.get("--run"))
    print(summary(res))
    print(f"master offset {res['master_offset_s']} s, peak_z {res.get('peak_z')}, ambiguity {res.get('ambiguity')}, "
          f"spread {res.get('spread_ms')} ms, {res['seconds']} s")
    print(f"details: {show_path(Path(res['_run_dir']) / 'sync.json')}" + (f", plot: {show_path(Path(res['_run_dir']) / 'sync.png')}"
                                                                          if (Path(res['_run_dir']) / 'sync.png').exists() else ""))


if __name__ == "__main__":
    main()
