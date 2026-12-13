"""DIRECTOR agent: a moment library and vertical highlights cut only from the festival's official cameras.

Input: footage/metadata.json (the official cameras with their role, the reference camera, the set list).
Output: runs/<id>/director.json (the moment library + the highlights), director.png, and per highlight an EDL in the
official_highlight mode (CLAUDE.md section 6), its render and glow.verify's report. Official cameras only (never
security/CCTV), no face recognition, and the sound is the reference camera's own recording: nothing added.

1. Moments, by explainable rules, each with a score and its reasons (seconds on the master timeline):
   drop        the music map (glow/music.py) of the reference camera's sound, set by set: a loud section starts.
               The moment is the drop and the 2 bars after it.
   pyro        sudden warm light in a camera: red minus blue brightness (fire is orange; strobes and LED walls are
               white or green and do not count) at least PYRO_WARM above its median over 8 s, reaching twice that
               within 0.4 s of its start (a slow change of light becomes the median, a flash does not)
   crowd_peak  the sound's energy: the reference camera's sound (1 s windows) at least CROWD_DB above its median
               for at least 1 s: the crowd roaring with the music
   chorus      the set list (sets[].chorus_s), where the reference camera heard sound
   Nothing is read from the metadata's drop or pyro times. Moments that overlap are merged into one: its kind is the
   strongest one in it (drop, pyro, crowd_peak, chorus), its score the sum of WEIGHT x strength (0..1) of its parts.
2. Highlights, the top_n moments by score: 10-20 s, every cut on a beat. A bar of build-up on the stage camera
   (role close), then the moment; the stage camera by default. At every drop, 2 beats of a scale camera (drone =
   wide, behind the artist = crowd; letterboxed, the festival's POV format), 2 of the stage, 2 of the other scale
   camera, back to the stage (style guide 4, demo/official_drop.edl.json). The camera that saw the moment's pyro
   opens its drop. The stage holds at most 12 beats (style guide: hold 3-6 s), then 2 beats of a scale camera.
3. Each highlight is rendered and checked by glow.verify (render=True).

    python -m glow.agents.director [--metadata footage/metadata.json] [--top 3] [--run runs/x] [--no-render]
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime
from pathlib import Path

import numpy as np
from scipy.ndimage import median_filter, uniform_filter1d

from glow import edl as E
from glow import refcache
from glow.look import _runs
from glow.media import decode_frames, probe, show_path
from glow.music import LEVEL_SR, music_map

ROOT = E.ROOT
FPS = 30
MIN_S, MAX_S, TOL = 10.0, 20.0, 0.05      # a highlight's length (a beat-to-beat span within TOL counts)
LEAD_IN_BEATS = 4          # a bar of build-up before the moment
DROP_BEATS = 8             # a drop moment: the hit and the 2 bars after it
SCALE_BEATS = 2            # a scale shot: 2 beats (style guide: <= 2 beats), then back to the stage
END_BEATS = 2              # the highlight ends on the stage camera, for at least this
MAX_HOLD_BEATS = 12        # the stage camera holds at most this (4.8 s at 150 BPM)
PYRO_WARM = 4.0            # warm light (red - blue, 0-255) over its 8 s median. Measured on the synthetic cameras:
                           # 8-22 in the pyro (behind the artist), <= 3 anywhere else on all 3 cameras
PYRO_BASE_S, PYRO_RISE_S, PYRO_MIN_S, PYRO_GAP_S = 8.0, 0.4, 0.4, 0.5
CROWD_DB = 3.0             # 1 s energy over the recording's median
CROWD_MIN_S, CROWD_GAP_S, BIN_S = 1.0, 0.5, 0.25
SILENT_DB = -60.0          # below this a recording is silent: nothing was heard
WEIGHT = {"drop": 1.0, "pyro": 0.8, "crowd_peak": 0.6, "chorus": 0.5}     # also the order of strength
SCALE_ROLES = ("wide", "crowd")
LAYOUT = {"close": "fill", "wide": "letterbox", "crowd": "letterbox"}
WORDS = {"close": "the stage camera", "wide": "the drone's wide shot", "crowd": "the crowd from behind the artist"}
WARM = "colorchannelmixer=rr=1:rg=0:rb=-1:gr=1:gg=0:gb=-1:br=1:bg=0:bb=-1"   # every channel = red - blue


def _spans(mask: np.ndarray, rate: float, gap_s: float, min_s: float) -> list[tuple[int, int]]:
    """[a, b) index ranges where mask is True, gaps shorter than gap_s joined, ranges shorter than min_s dropped."""
    out: list[tuple[int, int]] = []
    for a, b in _runs(mask):
        if out and a - out[-1][1] < gap_s * rate:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return [(a, b) for a, b in out if b - a >= min_s * rate]


def _found(kind: str, a: float, b: float, cam: str, strength: float, reason: str) -> dict:
    return {"kind": kind, "master_s": round(float(a), 3), "end_s": round(float(b), 3), "camera": cam,
            "strength": round(float(min(1.0, max(0.0, strength))), 3), "reason": reason}


# ------------------------------------------------------------------ 1. moments
def listen(ref: dict, sets: list[dict]) -> tuple[list[float], list[dict], float | None]:
    """Beats (master time) and drops of the reference camera's sound, set by set. Returns (beats, drops, bpm)."""
    path, off = E.resolve(ref["file"]), ref["master_offset_s"]
    dur = probe(str(path))["duration"]
    beats, drops, bpm = [], [], None
    for s in sets or [{"master_start_s": off, "master_end_s": off + dur}]:
        a, b = max(0.0, s["master_start_s"] - off), min(dur, s["master_end_s"] - off)
        m = music_map(path, a, b, offset_s=off, cached=True) if b - a >= 4 else {"bpm": None}
        if not m["bpm"]:
            continue
        bpm, p = m["bpm"], 60.0 / m["bpm"]
        inside = [t for t in m["beats"] if a + off <= t <= b + off]
        if m["steady"] and inside:          # the same grid on to the set's end, where the tracker hears no beats (outro)
            inside += [round(float(t), 4) for t in np.arange(inside[-1] + p, b + off, p)]
        beats += inside
        drops += [_found("drop", d["t"], d["t"] + DROP_BEATS * p, ref["name"], d["rise_db"] / 10,
                         f"drop at {d['t']:.2f} s: the bass of the next 4 beats is +{d['rise_db']} dB over the 4 "
                         f"before (music map of {ref['name']}'s sound, {bpm:.0f} BPM)") for d in m["drops"]]
    return sorted(beats), drops, bpm


def sound_energy(ref: dict) -> np.ndarray:
    """dBFS of the reference camera's sound per 0.25 s, each over the 1 s around it (read through the cache)."""
    y = refcache.get(E.resolve(ref["file"]), "music")["bass"].astype(np.float64)     # the sound at 4 kHz
    hop = int(BIN_S * LEVEL_SR)
    n = len(y) // hop
    power = (y[: n * hop].reshape(n, hop) ** 2).mean(axis=1)
    return 10 * np.log10(uniform_filter1d(power, int(1 / BIN_S), mode="nearest") + 1e-12)


def crowd_and_chorus(ref: dict, energy: np.ndarray, sets: list[dict]) -> list[dict]:
    """Crowd peaks from the sound's energy; choruses from the set list, where the sound was heard."""
    off, found = ref["master_offset_s"], []
    heard = energy[energy > SILENT_DB]
    if len(heard):
        median = float(np.median(heard))
        for a, b in _spans((energy >= median + CROWD_DB) & (energy > SILENT_DB), 1 / BIN_S, CROWD_GAP_S, CROWD_MIN_S):
            top = float(energy[a:b].max() - median)
            found.append(_found("crowd_peak", off + a * BIN_S, off + b * BIN_S, ref["name"], top / (2 * CROWD_DB),
                                f"crowd peak {off + a * BIN_S:.2f}-{off + b * BIN_S:.2f} s: the sound is up to "
                                f"+{top:.1f} dB over its median ({median:.1f} dBFS)"))
    for s in sets:
        spans = s.get("chorus_s") or []
        for a, b in [spans] if spans and not isinstance(spans[0], list) else spans:
            part = energy[max(0, int((a - off) / BIN_S)):max(0, int((b - off) / BIN_S))]
            if len(part) and np.median(part) > SILENT_DB:
                found.append(_found("chorus", a, b, ref["name"], 1.0,
                                    f"chorus {a:.1f}-{b:.1f} s of {s.get('artist', '?')} - {s.get('song', '?')} "
                                    f"(set list), heard at {np.median(part):.1f} dBFS"))
    return found


def find_pyro(cam: dict) -> tuple[list[dict], np.ndarray, float]:
    """Pyro seen by one camera: sudden warm light (see the module docstring). Returns (found, excess per frame, fps)."""
    path, off = E.resolve(cam["file"]), cam["master_offset_s"]
    fps = probe(str(path))["video"]["fps"]
    warm = decode_frames(path, f"scale=64:36,{WARM}", 64, 36).astype(np.float32).mean(axis=(1, 2))
    warm = uniform_filter1d(warm, 3, mode="nearest")
    excess = warm - median_filter(warm, size=int(PYRO_BASE_S * fps) | 1, mode="nearest")
    found = []
    for a, b in _spans(excess >= PYRO_WARM, fps, PYRO_GAP_S, PYRO_MIN_S):
        if excess[a:a + int(PYRO_RISE_S * fps) + 1].max() < 2 * PYRO_WARM:
            continue                                                       # the light came up slowly: not a flash
        peak = float(excess[a:b].max())
        found.append(_found("pyro", off + a / fps, off + b / fps, cam["name"], peak / (4 * PYRO_WARM),
                            f"pyro seen by {cam['name']} {off + a / fps:.2f}-{off + b / fps:.2f} s: sudden warm "
                            f"(orange) light, up to +{peak:.0f} over its usual level"))
    return found, excess, fps


def merge(found: list[dict], ref_name: str) -> list[dict]:
    """Overlapping detections become one moment: the strongest kind names it, its score adds up the parts."""
    groups: list[list[dict]] = []
    for d in sorted(found, key=lambda d: d["master_s"]):
        if groups and d["master_s"] < max(g["end_s"] for g in groups[-1]):
            groups[-1].append(d)
        else:
            groups.append([d])
    moments = []
    for g in groups:
        main = min(g, key=lambda d: (list(WEIGHT).index(d["kind"]), d["master_s"]))
        pyro = [d for d in g if d["kind"] == "pyro"]
        moments.append({"master_s": main["master_s"], "end_s": max(d["end_s"] for d in g), "kind": main["kind"],
                        "kinds": sorted({d["kind"] for d in g}, key=list(WEIGHT).index),
                        "camera": max(pyro, key=lambda d: d["strength"])["camera"] if pyro else ref_name,
                        "score": round(sum(WEIGHT[d["kind"]] * d["strength"] for d in g), 3),
                        "reasons": [d["reason"] for d in g]})
    return moments


# ------------------------------------------------------------------ 2. highlights
def _covers(cam: dict, a: float, b: float) -> bool:
    """The camera was recording from a to b (master time), with 0.1 s to spare at its end."""
    return cam["master_offset_s"] <= a + 1e-6 and b <= cam["master_offset_s"] + cam["duration_s"] - 0.1


def plan_highlight(m: dict, beats: list[float], drops: list[float], by_role: dict[str, dict], ref: dict,
                   own_role: str | None) -> list[tuple[float, float, str, str]] | None:
    """The shots of one highlight as (master start, master end, role, reason), on the beat; None if it cannot be
    10-20 s long where the stage camera and the reference camera (the sound) were both recording."""
    b = [t for t in beats if _covers(by_role["close"], t, t) and _covers(ref, t, t)]
    if len(b) < 2:
        return None
    h = int(np.argmin([abs(t - m["master_s"]) for t in b]))
    s = max(0, h - LEAD_IN_BEATS)
    e = next((i for i in range(s + 1, len(b)) if b[i] >= max(m["end_s"], b[s] + MIN_S) - TOL), len(b) - 1)
    while e > h + 1 and b[e] - b[s] > MAX_S + TOL:
        e -= 1
    if b[e] - b[s] < MIN_S - TOL:          # the recording ends soon after the moment: more build-up instead
        s = max([i for i in range(e) if b[e] - b[i] >= MIN_S - TOL], default=s)
    if not MIN_S - TOL <= b[e] - b[s] <= MAX_S + TOL:
        return None
    scale = [r for r in SCALE_ROLES if r in by_role and _covers(by_role[r], b[s], b[e])]
    if own_role in scale:
        scale.insert(0, scale.pop(scale.index(own_role)))
    roles, why, k = ["close"] * (e - s), [""] * (e - s), 0

    def place(i: int, reason: str) -> None:
        nonlocal k
        if scale and 0 <= i and i + SCALE_BEATS + END_BEATS <= len(roles) and \
                all(r == "close" for r in roles[i:i + SCALE_BEATS + END_BEATS]):
            role = scale[k % len(scale)]
            roles[i:i + SCALE_BEATS] = [role] * SCALE_BEATS
            why[i] = f"{reason}: {SCALE_BEATS} beats of {WORDS[role]}, letterboxed"
            k += 1

    for d in [d for d in drops if b[s] < d < b[e]]:
        j = int(np.argmin([abs(t - d) for t in b])) - s
        place(j, f"the drop at {d:.1f} s, to show the scale")
        place(j + 2 * SCALE_BEATS, f"the drop at {d:.1f} s, 2 beats later")
    run = 0
    for i in range(len(roles)):
        run = run + 1 if roles[i] == "close" else 0
        if run > MAX_HOLD_BEATS and roles[i] == "close":
            place(i, f"the stage camera has held for {MAX_HOLD_BEATS} beats")
            run = 0 if roles[i] != "close" else run
    lead = "a bar" if h - s == LEAD_IN_BEATS else f"{h - s} beats"
    shots, i0 = [], 0
    for i in range(1, len(roles) + 1):
        if i == len(roles) or roles[i] != roles[i0] or why[i]:
            into = ", and on into it" if s + i > h else ""
            reason = why[i0] or (f"{lead} of build-up before the {m['kind']} at {m['master_s']:.1f} s{into}: the "
                                 "stage camera" if i0 == 0 else WORDS["close"])
            shots.append((round(b[s + i0] * FPS) / FPS, round(b[s + i] * FPS) / FPS, roles[i0], reason))
            i0 = i
    return shots


def highlight_edl(m: dict, shots: list[tuple], by_role: dict[str, dict], ref: dict, meta: dict) -> dict:
    """The highlight as an EDL in the official_highlight mode: the reference camera's own sound throughout."""
    from glow.festivals import logo

    def key(cam: dict) -> str:
        return f"official:{Path(cam['file']).name}"

    sources = {key(c): {"path": c["file"], "kind": "official", "master_offset_s": c["master_offset_s"]}
               for c in [ref] + [by_role[r] for _, _, r, _ in shots]}
    segments = [{"source": key(by_role[r]), "in_s": round(a - by_role[r]["master_offset_s"], 6),
                 "out_s": round(b - by_role[r]["master_offset_s"], 6), "speed": 1.0, "layout": LAYOUT[r],
                 "reason": why, "audio": {"gain_db": 0}} for a, b, r, why in shots]
    duration = round(shots[-1][1] - shots[0][0], 3)
    overlays = [{"type": "logo", "festival": logo(meta.get("festival_id"), meta.get("event", "")),
                 "start_s": 0, "end_s": duration}]
    st = next((s for s in meta.get("sets", []) if s["master_start_s"] <= m["master_s"] < s["master_end_s"]), None)
    if st and st.get("artist") and st.get("song"):          # only facts: the set list and the festival
        text = f"{st['artist']} – {st['song']} · {meta.get('festival', '')} {meta.get('place', '')}".strip()
        if len(text) <= E.MAX_TEXT_CHARS:
            overlays.insert(0, {"type": "text", "text": text, "start_s": 0, "end_s": 3.0, "position": "top"})
    return {"version": 1, "purpose": E.OFFICIAL_HIGHLIGHT,
            "output": {"width": 1080, "height": 1920, "fps": FPS, "max_duration_s": MAX_S},
            "sources": sources, "audio": {"source": key(ref), "loudness_lufs": -15.0},
            "segments": segments, "overlays": overlays}


# ------------------------------------------------------------------ all together
def run(metadata_path: str | Path | None = None, run_dir: str | Path | None = None, top_n: int = 3,
        render: bool = True) -> dict:
    """Moment library + top_n highlights. Writes director.json, director.png and highlight_<n>/ in run_dir."""
    t0 = time.perf_counter()
    meta = json.loads(Path(metadata_path or ROOT / "footage" / "metadata.json").read_text())
    cams = {c["name"]: {**c, "duration_s": probe(str(E.resolve(c["file"])))["duration"]}
            for c in meta.get("cameras", []) if c.get("kind", "official") == "official"}
    if not cams:
        raise ValueError("DIRECTOR needs at least one official camera in the metadata")
    ref = next((c for c in cams.values() if c["file"] == meta.get("reference_audio")), None) or \
        next((c for c in cams.values() if c.get("role") == "close"), next(iter(cams.values())))
    by_role = {"close": ref, **{c["role"]: c for c in cams.values() if c.get("role") in LAYOUT}}
    run_dir = Path(run_dir) if run_dir else ROOT / "runs" / f"director_{datetime.now():%Y%m%d-%H%M%S}"
    run_dir.mkdir(parents=True, exist_ok=True)
    sets = meta.get("sets", [])

    beats, found, bpm = listen(ref, sets)
    energy = sound_energy(ref)
    found += crowd_and_chorus(ref, energy, sets)
    warm = {}
    for cam in cams.values():
        pyro, excess, fps = find_pyro(cam)
        found += pyro
        warm[cam["name"]] = (cam["master_offset_s"] + np.arange(len(excess)) / fps, excess)
    moments = merge(found, ref["name"])
    drops = [d["master_s"] for d in found if d["kind"] == "drop"]
    t1 = time.perf_counter()

    highlights, notes = [], []
    top = sorted(range(len(moments)), key=lambda i: -moments[i]["score"])[:top_n]
    for rank, i in enumerate(top, 1):
        m = moments[i]
        shots = plan_highlight(m, beats, drops, by_role, ref, cams[m["camera"]].get("role"))
        if not shots:
            notes.append(f"no highlight for the {m['kind']} at {m['master_s']:.1f} s: no 10-20 s on the beat fits")
            continue
        edl = highlight_edl(m, shots, by_role, ref, meta)
        out = run_dir / f"highlight_{rank}"
        out.mkdir(exist_ok=True)
        (out / "highlight.edl.json").write_text(json.dumps(edl, indent=2, ensure_ascii=False) + "\n")
        metrics = E.compute_metrics(E.parse(edl))
        h = {"moment": i, "edl": show_path(out / "highlight.edl.json"), "video": None, "seconds": metrics["duration_s"],
             "cuts": metrics["cuts"], "shots": [{"from": a, "to": b, "camera": by_role[r]["name"], "role": r}
                                                for a, b, r, _ in shots],
             "problems": E.validate(edl)}
        if render and not h["problems"]:
            from glow.render import render as render_edl
            from glow.verify import verify

            took = render_edl(edl, out / "final.mp4")["seconds"]
            v = verify(edl, out / "final.mp4")
            h.update(video=show_path(out / "final.mp4"), verify_ok=v["ok"], render_s=took,
                     failed=[c["name"] for c in v["checks"] if not c["ok"]])
        highlights.append(h)

    res = {"agent": "DIRECTOR", "footage": meta.get("_note"), "reference": ref["name"], "bpm": bpm,
           "moments": moments, "highlights": highlights, "found": found, "notes": notes,
           "seconds": {"moments": round(t1 - t0, 2), "total": round(time.perf_counter() - t0, 2)}}
    (run_dir / "director.json").write_text(json.dumps(res, indent=2, ensure_ascii=False) + "\n")
    _plot(res, beats, energy, ref, warm, run_dir / "director.png")
    return {**res, "_run_dir": str(run_dir)}


def _plot(res: dict, beats: list[float], energy: np.ndarray, ref: dict, warm: dict, path: Path) -> None:
    """director.png: the sound (beats, drops, crowd peaks), the warm light per camera, the moments, the highlights."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    colour = {"drop": "#d62728", "pyro": "#ff7f0e", "crowd_peak": "#1f77b4", "chorus": "#2ca02c",
              "close": "#9467bd", "wide": "#17becf", "crowd": "#e377c2"}
    fig, ax = plt.subplots(3, 1, figsize=(13, 9), sharex=True)
    ax[0].plot(ref["master_offset_s"] + np.arange(len(energy)) * BIN_S, energy, lw=0.9, color="#333")
    for t in beats:
        ax[0].axvline(t, color="#bbb", lw=0.4)
    for d in res["found"]:
        if d["kind"] in ("drop", "crowd_peak"):
            ax[0].axvspan(d["master_s"], d["end_s"] if d["kind"] == "crowd_peak" else d["master_s"] + 0.08,
                          color=colour[d["kind"]], alpha=0.25 if d["kind"] == "crowd_peak" else 0.9)
    lo, hi = (float(energy.min()), float(energy.max())) if len(energy) else (-70.0, 0.0)
    ax[0].set(title=f"1. {ref['name']}'s sound, 1 s energy (dBFS); grey: beats ({res['bpm'] or '-'} BPM), red: drops, "
                    "blue: crowd peaks", ylim=(max(-70.0, lo) - 3, max(hi, -70.0) + 3))
    for name, (t, ex) in warm.items():
        ax[1].plot(t, ex, lw=0.8, label=name)
    for d in res["found"]:
        if d["kind"] == "pyro":
            ax[1].axvspan(d["master_s"], d["end_s"], color=colour["pyro"], alpha=0.2)
    ax[1].axhline(PYRO_WARM, color="#888", ls="--", lw=0.6)
    ax[1].legend(loc="upper left", fontsize=8)
    ax[1].set(title="2. Warm (orange) light over its 8 s median, per camera; orange: pyro")
    rows = [*WEIGHT, *[f"H{n + 1}" for n in range(len(res["highlights"]))]]
    for d in res["found"]:
        ax[2].barh(rows.index(d["kind"]), d["end_s"] - d["master_s"], left=d["master_s"], color=colour[d["kind"]], alpha=0.8)
    for m in res["moments"]:
        ax[2].text(m["master_s"], rows.index(m["kind"]) + 0.35, f"moment: {m['kind']} {m['score']}", fontsize=7)
    for n, h in enumerate(res["highlights"]):
        for s in h["shots"]:
            ax[2].barh(len(WEIGHT) + n, s["to"] - s["from"], left=s["from"], color=colour[s["role"]], edgecolor="white")
    ax[2].set(title="3. What each rule found, each moment's kind and score, the highlights' shots (purple stage, "
                    "cyan drone, pink behind)",
              yticks=range(len(rows)), yticklabels=rows, xlabel="master timeline (s)")
    ax[2].invert_yaxis()
    fig.tight_layout()
    fig.savefig(path, dpi=90)
    plt.close(fig)


def main() -> None:
    p = argparse.ArgumentParser(description="DIRECTOR: moment library + highlights from the official cameras.")
    p.add_argument("--metadata", default=str(ROOT / "footage" / "metadata.json"))
    p.add_argument("--top", type=int, default=3, help="how many highlights (the best moments by score)")
    p.add_argument("--run", help="run directory (default runs/director_<time>)")
    p.add_argument("--no-render", action="store_true", help="write the EDLs only")
    args = p.parse_args()
    res = run(args.metadata, args.run, top_n=args.top, render=not args.no_render)
    for m in res["moments"]:
        print(f"  {m['kind']:10s} {m['master_s']:7.2f}-{m['end_s']:7.2f} s  score {m['score']:.2f}  "
              f"{'+'.join(m['kinds'])} ({m['camera']})")
    for h in res["highlights"]:
        state = "" if h["video"] is None else (" verify ok" if h["verify_ok"] else f" verify FAILED {h['failed']}")
        print(f"  highlight of moment {h['moment']}: {h['seconds']} s, {h['cuts']} cuts, {h['edl']}{state}"
              + (f" problems: {h['problems']}" if h["problems"] else ""))
    for n in res["notes"]:
        print(f"  note: {n}")
    print(f"wrote {show_path(Path(res['_run_dir']) / 'director.json')}, director.png")


if __name__ == "__main__":
    main()
