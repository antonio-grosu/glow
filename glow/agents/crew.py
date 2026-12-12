"""CREW agent: one clip that cuts between friends' angles of the same moment, over one friend's own sound.

Inputs: 2+ fan clips, each with SYNC (where it sits in the concert), SENT (the fan's emotion) and LOOK (is its picture
usable; glow/look.py), plus the music map (beats, drops; glow/music.py) heard from the reference.
Output: the cuts as an EDL (CLAUDE.md section 6) + runs/<id>/crew.json + crew.png. HOOK then puts the strongest moment
first; orchestrator.run_crew validates, renders and checks the clip. Explainable rules, like POW:

1. Who is in: only clips SYNC placed for sure (status ok). crew.json says why any clip was left out.
2. The soundtrack (assumption A9): the clip that covers the longest stretch of the overlap (where 2+ clips record).
   On a tie, the one with the strongest SENT moment there (emotion first), then the first given. Its sound plays under
   the whole clip, re-mixed by SENT's plan; nothing is added (CLAUDE.md 4.3, 6).
3. The window: the longest stretch where the soundtrack is recording and at least one friend too, from a beat to a
   beat, at most max_duration_s minus room for HOOK (if longer, the part with the most emotion, as POW values it).
4. Holds: at the soundtrack fan's own moments (SENT peaks: a scream, singing) the picture stays on their own view, from
   the beat at the moment's start to the beat after its end, at most 6 s (style guide: hold 3-6 s on a genuine moment),
   wherever that picture is usable. Cheering is left to the montage: it is the people around the phone, and SENT's
   weakest label.
5. Montage everywhere else: shots of whole beats, 2-4 beats (a bar of 4 first), each a different angle from the one
   before, the angle shown least recently first. An angle is only used where LOOK finds its picture usable for the
   whole shot: no unusable frame is ever shown. If no split keeps every rule (e.g. one usable angle left), the rules
   are relaxed one at a time and crew.json notes which. A beat where no angle is usable is cut out (the sound jumps).
6. No official cameras in v1 (Q9): every source is a fan.

    python -m glow.agents.crew footage/fans/fan_01.mp4 footage/fans/fan_02.mp4 [--run runs/x] [--no-render]
"""
from __future__ import annotations

import argparse
import json
import math
import time
from datetime import datetime
from pathlib import Path

import numpy as np

from glow import edl as E
from glow.agents import hook as HOOK
from glow.agents import pow as POW
from glow.media import probe, show_path

ROOT = Path(__file__).resolve().parent.parent.parent
FPS = POW.FPS
LOUDNESS_LUFS = POW.LOUDNESS_LUFS
MIN_WINDOW_S = 3.0                    # the overlap the crew page asks for before "Faceți clipul crew-ului" (BE-11)
HOOK_ROOM_S = HOOK.HOOK_RANGE_S[1]    # HOOK adds up to 2 s in front: the whole clip stays <= max_duration_s
SHOT_BEATS = (4, 3, 2)                # montage shot lengths in beats, preferred first (a bar)
HOLD_TYPES = ("scream", "singing")    # the soundtrack fan's own voice
HOLD_MAX_S = 6.0                      # style guide section 4: hold 3-6 s on a genuine emotional moment
EDGE = 1e-3                           # frames: SYNC's sub-millisecond offsets do not move a clip's first/last frame
VERB = {"scream": "scream", "singing": "sing"}
# Relaxed one at a time when a montage run has no split that keeps every rule (rule 5)
LEVELS = [
    ({"lengths": SHOT_BEATS, "same": False, "edges": True}, None),
    ({"lengths": SHOT_BEATS, "same": False, "edges": False}, "the soundtrack fan's view also right next to their held moment"),
    ({"lengths": (*SHOT_BEATS, 1), "same": False, "edges": False}, "a 1-beat shot"),
    ({"lengths": (*SHOT_BEATS, 1), "same": True, "edges": False}, "the same angle twice in a row (one longer shot)"),
]


class CrewError(ValueError):
    """No crew edit is possible (e.g. fewer than 2 clips placed on the concert); .clips says what happened to each."""

    def __init__(self, message: str, clips: list[dict]):
        super().__init__(message)
        self.clips = clips


def _f(t: float) -> int:
    return int(round(t * FPS))


def _name(path: str | Path) -> str:
    return Path(path).stem


# ------------------------------------------------------------------ 1-2. who is in, the soundtrack
def covered_by_two(spans: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Stretches of the master timeline where at least 2 of the spans record (touching spans do not overlap)."""
    events = sorted([(a, 1) for a, _ in spans] + [(b, -1) for _, b in spans])
    out, count, start = [], 0, 0.0
    for t, d in events:
        if count < 2 <= count + d:
            start = t
        elif count >= 2 > count + d and t > start:
            out.append((start, t))
        count += d
    return out


def _seconds_inside(span: tuple[float, float], stretches: list[tuple[float, float]]) -> float:
    return sum(max(0.0, min(b, span[1]) - max(a, span[0])) for a, b in stretches)


def choose_soundtrack(cands: list[dict], overlap: list[tuple[float, float]]) -> tuple[dict, str]:
    """A9: the clip covering the longest stretch of the overlap; tie -> strongest SENT moment in it -> first given."""
    def top_moment(c: dict) -> float:
        return max((p["strength"] for p in c["sent"].get("peaks", [])
                    if _seconds_inside((c["offset"] + p["t"], c["offset"] + p["end"]), overlap) > 0), default=0.0)

    cover = {c["i"]: _seconds_inside(c["span"], overlap) for c in cands}
    best = max(cover.values())
    tied = [c for c in cands if cover[c["i"]] >= best - 1 / FPS]
    pick = max(tied, key=lambda c: (top_moment(c), -c["i"]))
    total = sum(b - a for a, b in overlap)
    why = f"its recording covers {cover[pick['i']]:.1f} s of the {total:.1f} s where 2+ friends record (A9)"
    if len(tied) > 1:
        why += f"; tie with {', '.join(c['name'] for c in tied if c is not pick)}, won by the strongest moment ({top_moment(pick):.2f})"
    return pick, why


# ------------------------------------------------------------------ 3. the window
def _longest_run(mask: np.ndarray) -> tuple[int, int] | None:
    edges = np.flatnonzero(np.diff(np.concatenate([[0], mask.astype(np.int8), [0]])))
    runs = list(zip(edges[::2].tolist(), edges[1::2].tolist(), strict=True))
    return max(runs, key=lambda r: (r[1] - r[0], -r[0])) if runs else None


def choose_window(others: np.ndarray, beats: list[int], sent: dict, max_frames: int) -> tuple[int, int, str] | None:
    """[A, B) in soundtrack frames: the longest stretch with a friend recording too, beat to beat, capped."""
    run = _longest_run(others >= 1)
    if run is None:
        return None
    inside = [b for b in beats if run[0] <= b <= run[1]]
    if len(inside) < 2:
        return None
    A, B = inside[0], inside[-1]
    why = "the longest stretch where the soundtrack and at least one friend record, beat to beat"
    if B - A <= max_frames:
        return A, B, why
    total = np.concatenate([[0.0], np.cumsum(POW.value_per_frame(sent, len(others)))])
    spans = [(a, max((x for x in inside[i + 1:] if x - a <= max_frames), default=a)) for i, a in enumerate(inside[:-1])]
    longest = max(b - a for a, b in spans)
    full = [(a, b) for a, b in spans if b - a >= longest - (inside[1] - inside[0]) // 2]   # as long as the cap allows
    A, B = max(full, key=lambda s: (total[s[1]] - total[s[0]], -s[0]))
    return A, B, why + f"; cut to {max_frames / FPS:.0f} s (with HOOK in front, the longest Short), the most emotional part"


# ------------------------------------------------------------------ 4-5. holds and montage
def hold_runs(ok_s: list[bool], peaks: list[dict], wb: list[int]) -> list[list]:
    """[j0, j1, peak]: runs of beat intervals held on the soundtrack fan's own view (rule 4). A run stops after 6 s;
    a 1-beat run takes a usable beat next to it, or is dropped (a shot is at least 2 beats)."""
    tol = _f(POW.PEAK_TOLERANCE_S)
    m = len(wb) - 1
    why: list[dict | None] = [None] * m
    for p in sorted((p for p in peaks if p["type"] in HOLD_TYPES), key=lambda p: p["strength"]):   # strongest wins
        ps, pe = _f(p["t"]), _f(p["end"])
        for j in range(m):
            if ok_s[j] and wb[j] < pe - tol and ps + tol < wb[j + 1]:
                why[j] = p
    runs: list[list] = []
    j = 0
    while j < m:
        if why[j] is None:
            j += 1
            continue
        k = j
        while k < m and why[k] is not None and wb[k + 1] - wb[j] <= HOLD_MAX_S * FPS + 1:
            k += 1
        runs.append([j, k, max((why[x] for x in range(j, k)), key=lambda p: p["strength"])])
        j = k
        while j < m and why[j] is not None:      # held 6 s already: the rest of the moment goes to the montage
            j += 1
    taken = {x for r in runs for x in range(r[0], r[1])}
    for r in runs:
        if r[1] - r[0] == 1:
            if r[1] < m and ok_s[r[1]] and r[1] not in taken:
                r[1] += 1
            elif r[0] > 0 and ok_s[r[0] - 1] and r[0] - 1 not in taken:
                r[0] -= 1
            taken |= set(range(r[0], r[1]))
    return [r for r in runs if r[1] - r[0] >= 2]


def split_run(j0: int, j1: int, ok: dict[str, list[bool]], order: list[str], prev: str | None, avoid_last: str | None,
              shown: dict[str, float], lengths: tuple[int, ...], same: bool) -> list[tuple[int, int, str]] | None:
    """Shots (j, j_end, angle) for beat intervals [j0, j1): the preferred length and the least recently shown angle
    first, backing up only where that leads to a dead end (rule 5). None if no split keeps the rules."""
    dead: set[tuple[int, str | None]] = set()

    def go(j: int, prev: str | None, shown: dict[str, float]) -> list | None:
        if j == j1:
            return []
        if (j, prev) in dead:
            return None
        for n in lengths:
            e = j + n
            if e > j1:
                continue
            for k in sorted(order, key=lambda k: (shown.get(k, -1.0), order.index(k))):
                if (k == prev and not same) or (e == j1 and k == avoid_last) or not all(ok[k][j:e]):
                    continue
                rest = go(e, k, {**shown, k: j})
                if rest is not None:
                    return [(j, e, k), *rest]
        dead.add((j, prev))
        return None

    return go(j0, prev, shown)


def _context(a: int, b: int, sent: dict, drops: list[int], soundtrack: str, voice: bool = True) -> str:
    """What happens during [a, b) frames, for the reason: the drop, the soundtrack fan's voice."""
    words = []
    if any(abs(d - a) <= 1 for d in drops):
        words.append("the drop hit")
    elif any(a < d < b for d in drops):
        words.append("into the drop")
    for e in sent.get("events", []) if voice else []:
        if e["type"] in VERB and min(b, _f(e["end"])) - max(a, _f(e["start"])) >= 0.3 * FPS:
            words.append(f"{soundtrack} {VERB[e['type']]}s")
    return ", ".join(dict.fromkeys(words))


# ------------------------------------------------------------------ all together
def plan(clips: list[dict], syncs: list[dict], sents: list[dict], looks: list[dict | None], music: dict, metadata: dict,
         max_duration_s: float = E.PLATFORM_MAX_S) -> dict:
    """Decide the soundtrack, the window and the shots; returns the CREW result with its EDL (nothing read or written).
    clips: [{"path", "duration_s"}]; one SYNC, SENT and LOOK result per clip (LOOK None where SYNC is not ok);
    music: {"bpm", "beats", "drops": [{"t"}]} in master seconds."""
    rows, cands, keys = [], [], set()
    for i, (c, sy, se, lk) in enumerate(zip(clips, syncs, sents, looks, strict=True)):
        key = f"fan:{Path(c['path']).name}"
        key = key if key not in keys else f"fan:{i + 1:02d}_{Path(c['path']).name}"
        keys.add(key)
        row = {"clip": show_path(c["path"]), "key": key, "master_offset_s": sy.get("master_offset_s"), "usable_s": None,
               "used": False, "why_not": None}
        rows.append(row)
        if sy.get("status") != "ok" or sy.get("master_offset_s") is None:
            row["why_not"] = f"SYNC is {sy.get('status')}: not sure where it sits in the concert"
            continue
        dur = min(c["duration_s"], lk["duration"]) if lk else c["duration_s"]
        bad = (lk or {}).get("unusable", [])
        row["usable_s"] = round(max(0.0, dur - sum(min(u["end"], dur) - u["start"] for u in bad)), 2)
        off = float(sy["master_offset_s"])
        cands.append({"i": i, "key": key, "name": _name(c["path"]), "path": c["path"], "offset": off, "dur": dur,
                      "span": (off, off + dur), "sent": se, "unusable": bad, "row": row})
    overlap = covered_by_two([c["span"] for c in cands])
    if not overlap:
        raise CrewError("CREW needs at least 2 clips filmed at the same moment of the concert "
                        f"({len(cands)} of {len(clips)} placed by SYNC, none overlapping)", rows)
    for c in cands:
        if _seconds_inside(c["span"], overlap) == 0:
            c["row"]["why_not"] = "it does not overlap any other clip"
    S, sound_why = choose_soundtrack(cands, overlap)
    off_s, sent = S["offset"], S["sent"]
    n = int(math.floor(S["dur"] * FPS + EDGE))

    # every clip's frames and unusable stretches on the soundtrack's frame grid (the output's time)
    for c in cands:
        c["a"] = max(0, math.ceil((c["offset"] - off_s) * FPS - EDGE))
        c["b"] = min(n, math.floor((c["offset"] + c["dur"] - off_s) * FPS + EDGE))
        c["bad"] = [(math.floor((u["start"] + c["offset"] - off_s) * FPS), math.ceil((u["end"] + c["offset"] - off_s) * FPS),
                     u["reason"]) for u in c["unusable"]]
    others = np.zeros(n, int)
    for c in cands:
        if c is not S and c["b"] > c["a"]:
            others[c["a"]:c["b"]] += 1
    beats = sorted({_f(t - off_s) for t in music.get("beats", []) if 0 <= _f(t - off_s) <= n})
    notes = []
    if len(beats) < 8:
        beats = list(range(0, n + 1, FPS // 2))
        notes.append("no steady beat heard: cuts every 0.5 s")
    win = choose_window(others, beats, sent, _f(max_duration_s - HOOK_ROOM_S))
    if win is None or (win[1] - win[0]) < MIN_WINDOW_S * FPS - 1:
        raise CrewError(f"the clips overlap for less than {MIN_WINDOW_S:.0f} s on the beat: no crew edit", rows)
    A, B, win_why = win
    wb = [b for b in beats if A <= b <= B]
    m = len(wb) - 1

    def usable(c: dict, a: int, b: int) -> bool:
        return c["a"] <= a and b <= c["b"] and not any(ua < b and a < ub for ua, ub, _ in c["bad"])

    ok = {c["key"]: [usable(c, wb[j], wb[j + 1]) for j in range(m)] for c in cands}
    live = [any(ok[k][j] for k in ok) for j in range(m)]       # a beat no angle can show is cut out
    holds = hold_runs(ok[S["key"]], sent.get("peaks", []), wb)
    held = {j: (j0, j1, p) for j0, j1, p in holds for j in range(j0, j1)}
    order = [c["key"] for c in cands if any(ok[c["key"]])]
    shown: dict[str, float] = {S["key"]: 0.0}                  # the hook shows the soundtrack's view: friends first
    shots: list[dict] = []
    j = 0
    while j < m:                                               # in time order: holds, cut-out beats, montage runs
        if j in held:
            j0, j1, p = held[j]
            shots.append({"j": j0, "e": j1, "key": S["key"], "hold": p})
            shown[S["key"]] = j0
            j = j1
            continue
        if not live[j]:
            j += 1
            continue
        e = j
        while e < m and e not in held and live[e]:
            e += 1
        after_hold, before_hold = j - 1 in held, e in held
        for level, note in LEVELS:
            got = split_run(j, e, ok, order, S["key"] if after_hold and level["edges"] else None,
                            S["key"] if before_hold and level["edges"] else None, shown, level["lengths"], level["same"])
            if got is not None:
                break
        if note:
            notes.append(f"beats {j}-{e}: no split kept every rule; relaxed to allow {note}")
        for a, b, k in got:
            shots.append({"j": a, "e": b, "key": k, "relaxed": note})
            shown[k] = a
        j = e

    by_key = {c["key"]: c for c in cands}
    drops = [_f(d["t"] - off_s) for d in music.get("drops", [])]
    for s in shots:
        a, b, c = wb[s["j"]], wb[s["e"]], by_key[s["key"]]
        ctx = _context(a, b, sent, drops, S["name"], voice=not s.get("hold"))
        if s.get("hold"):
            p = s["hold"]
            s["reason"] = (f"{S['name']}'s own view, held while they {VERB[p['type']]} ({p['t']:.1f}-{p['end']:.1f} s): "
                           "their sound is the soundtrack, their emotion the spine")
        else:
            s["reason"] = f"{c['name']}'s angle, {s['e'] - s['j']} beats: the friends' angles take turns on the beat"
            blocked = [why for ua, ub, why in by_key[S["key"]]["bad"] if ua < b and a < ub]
            if blocked and s["key"] != S["key"]:
                s["reason"] += f"; {S['name']}'s own view is {blocked[0]} here (LOOK)"
            if s.get("relaxed"):
                s["reason"] += f" (relaxed: {s['relaxed']})"
        if ctx:
            s["reason"] += f"; {ctx}"
    merged: list[dict] = []
    for s in shots:                       # the same angle again right after itself is one longer shot
        if merged and merged[-1]["key"] == s["key"] and merged[-1]["e"] == s["j"]:
            merged[-1].update(e=s["e"], reason=merged[-1]["reason"] + " + " + s["reason"])
        else:
            merged.append(dict(s))
    shots = merged
    cut_out = [(wb[j], wb[j + 1]) for j in range(m) if not live[j]]
    if cut_out:
        notes.append(f"{len(cut_out)} beat(s) cut out: no angle has a usable picture there")

    edl = build_edl(shots, wb, cands, S, sent, metadata, max_duration_s)
    used = {s["key"] for s in shots}
    for c in cands:
        c["row"]["used"] = c["key"] in used or c is S
        if c["row"]["used"] or c["row"]["why_not"]:
            continue
        if not (c["a"] < B and A < c["b"]):
            c["row"]["why_not"] = "it records outside the window"
        elif not any(ok[c["key"]]):
            c["row"]["why_not"] = "its picture is unusable throughout the window (LOOK)"
        else:
            c["row"]["why_not"] = "not needed: the other angles fill the window"
    master = lambda x: round(off_s + x / FPS, 3)                  # noqa: E731 - soundtrack frame -> master seconds
    return {
        "clips": rows, "soundtrack": S["key"], "soundtrack_why": sound_why,
        "window": {"master_start_s": master(A), "master_end_s": master(B), "seconds": round((B - A) / FPS, 3), "why": win_why},
        "shots": [{"source": s["key"], "master_in_s": master(wb[s["j"]]), "master_out_s": master(wb[s["e"]]),
                   "beats": [s["j"], s["e"]], "reason": s["reason"]} for s in shots],
        "cut_out": [{"master_start_s": master(a), "master_end_s": master(b)} for a, b in cut_out],
        "angles_used": len(used), "notes": notes, "edl": edl,
        # what HOOK reads from POW's result, in the soundtrack clip's own seconds
        "hook_input": {"_edl": edl, "window": {"start": round(A / FPS, 3), "end": round(B / FPS, 3)},
                       "beats_in_window": [round(b / FPS, 3) for b in wb], "look": {"unusable": S["unusable"]},
                       "music": {"drops": [{"t": round(d["t"] - off_s, 4)} for d in music.get("drops", [])
                                           if A <= _f(d["t"] - off_s) < B]}},
    }


def build_edl(shots: list[dict], wb: list[int], cands: list[dict], S: dict, sent: dict, metadata: dict,
              max_duration_s: float) -> dict:
    """EDL v1: every source a fan, the soundtrack's own sound under every shot (same concert moment), SENT's mix plan."""
    by_key = {c["key"]: c for c in cands}
    sources, segments = {}, []
    for c in [S, *[by_key[k] for k in dict.fromkeys(s["key"] for s in shots) if k != S["key"]]]:
        sources[c["key"]] = {"path": show_path(c["path"]), "kind": "fan", "master_offset_s": c["offset"], "sync_status": "ok"}
    for s in shots:
        a, b, c = wb[s["j"]], wb[s["e"]], by_key[s["key"]]
        t_in = max(0.0, round(a / FPS + S["offset"] - c["offset"], 6))
        seg = {"source": c["key"], "in_s": t_in, "out_s": round(t_in + (b - a) / FPS, 6), "speed": 1.0, "layout": "fill",
               "reason": s["reason"]}
        segments.extend(POW.split_at_mix_changes(seg, {"kind": "fan", "a": a, "b": b}, sent))
    edl = {"version": 1, "output": {**POW.OUTPUT, "max_duration_s": max_duration_s}, "sources": sources,
           "audio": {"source": S["key"], "loudness_lufs": LOUDNESS_LUFS}, "segments": segments, "overlays": []}
    duration = E.compute_metrics(E.parse(edl))["duration_s"]
    festival = "nibiru" if "nibiru" in metadata.get("event", "").lower() else "beachplease"
    edl["overlays"] = [{"type": "logo", "festival": festival, "start_s": 0, "end_s": duration}]
    if sent.get("near_stem") and sent.get("mix_plan"):
        edl = E.apply_mix_plan(edl, sent)
    return edl


def clip_dir(run_dir: Path, i: int, clip: str | Path) -> Path:
    """Where one clip's SYNC and SENT results go (numbered: two friends' phones may name files alike)."""
    return Path(run_dir) / "clips" / f"{i + 1:02d}_{_name(clip)}"


def _metadata(path: Path | None) -> dict:
    p = path or ROOT / "footage" / "metadata.json"
    return json.loads(p.read_text()) if p.exists() else {}


def _music(paths: list[Path], syncs: list[dict]) -> dict:
    """Beats and drops in master seconds, heard from the reference around every placed clip."""
    from glow.music import music_map

    placed = [(p, s) for p, s in zip(paths, syncs, strict=True) if s.get("status") == "ok"]
    if not placed:
        return {"bpm": None, "beats": [], "drops": [], "heard_from": None}
    ref = placed[0][1]["reference"]
    ref_master = placed[0][1]["master_offset_s"] - placed[0][1]["ref_offset_s"]     # where the reference starts
    lo = min(s["ref_offset_s"] for _, s in placed)
    hi = max(s["ref_offset_s"] + probe(str(p))["duration"] for p, s in placed)
    return {**music_map(ROOT / ref, max(0.0, lo), hi, offset_s=ref_master), "heard_from": ref}


def run(clips: list[str | Path], syncs: list[dict] | None = None, sents: list[dict] | None = None,
        run_dir: str | Path | None = None, metadata_path: str | Path | None = None, plot: bool = True) -> dict:
    """Entry point for the GLOW orchestrator: SYNC and SENT per clip if not given, then LOOK per placed clip, the music
    map and the plan. Writes crew.json, crew.png and crew.edl.json in run_dir. Raises CrewError if no edit is possible."""
    from glow.agents import sent as SENT
    from glow.agents import sync as SYNC
    from glow.look import look as look_at

    paths = [Path(c) for c in clips]
    run_dir = Path(run_dir) if run_dir else ROOT / "runs" / f"crew_{paths[0].stem}_{datetime.now():%Y%m%d-%H%M%S}"
    run_dir.mkdir(parents=True, exist_ok=True)
    if syncs is None:
        syncs = [SYNC.run(p, metadata_path=metadata_path, run_dir=clip_dir(run_dir, i, p), plot=False) for i, p in enumerate(paths)]
    if sents is None:
        sents = [SENT.run(p, sync=s, run_dir=clip_dir(run_dir, i, p), plot=False) for i, (p, s) in enumerate(zip(paths, syncs, strict=True))]
    meta = _metadata(Path(metadata_path) if metadata_path else None)

    t0 = time.perf_counter()
    looks = [look_at(p) if s.get("status") == "ok" else None for p, s in zip(paths, syncs, strict=True)]
    t1 = time.perf_counter()
    music = _music(paths, syncs)
    t2 = time.perf_counter()
    info = [{"path": p, "duration_s": probe(str(p))["duration"]} for p in paths]
    try:
        p = plan(info, syncs, sents, looks, music, meta)
    except CrewError as err:
        (run_dir / "crew.json").write_text(json.dumps({"agent": "CREW", "error": str(err), "clips": err.clips},
                                                      indent=2, ensure_ascii=False) + "\n")
        raise
    edl, hook_input = p.pop("edl"), p.pop("hook_input")
    edl_path = run_dir / "crew.edl.json"
    edl_path.write_text(json.dumps(edl, indent=2, ensure_ascii=False) + "\n")
    res = {"agent": "CREW", **p, "music": {"heard_from": music["heard_from"], "bpm": music["bpm"], "drops": music["drops"]},
           "metrics": E.compute_metrics(E.parse(edl)), "problems": E.validate(edl), "edl": show_path(edl_path),
           "seconds": {"look": round(t1 - t0, 2), "music": round(t2 - t1, 2), "plan": round(time.perf_counter() - t2, 2),
                       "total": round(time.perf_counter() - t0, 2)}, "_edl": edl}
    (run_dir / "crew.json").write_text(json.dumps({k: v for k, v in res.items() if k != "_edl"}, indent=2, ensure_ascii=False) + "\n")
    if plot:
        _plot(res, looks, music, run_dir / "crew.png")
    res.update(_run_dir=str(run_dir), _hook_input=hook_input,
               _soundtrack=next(i for i, r in enumerate(res["clips"]) if r["key"] == res["soundtrack"]))
    return res


def summary(res: dict) -> str:
    """One line for the UI / console."""
    m = res["metrics"]
    out = [r for r in res["clips"] if not r["used"]]
    line = (f"CREW: {res['angles_used']} angles, {m['duration_s']:.1f} s, {m['cuts']} cuts on the beat, "
            f"sound from {_name(res['soundtrack'].split(':', 1)[1])}")
    return line + (f" ({len(out)} clip(s) left out: {out[0]['why_not']})" if out else "")


def sync_summary(syncs: list[dict]) -> str:
    placed = sum(s.get("status") == "ok" for s in syncs)
    return f"SYNC: {placed}/{len(syncs)} clips placed: " + ", ".join(
        f"{_name(s['clip'])} {s.get('master_offset_s') if s.get('master_offset_s') is not None else '?'} s ({s['status']})" for s in syncs)


def sent_summary(sents: list[dict]) -> str:
    def top(s: dict) -> str:
        p = s["peaks"][0] if s.get("peaks") else None
        return f"{p['type']} at {p['t']:.1f} s" if p else "no strong reaction"
    return "SENT: " + ", ".join(f"{_name(s['clip'])} {len(s.get('peaks', []))} moments (top: {top(s)})" for s in sents)


# ------------------------------------------------------------------ debug plot
def _plot(res: dict, looks: list[dict | None], music: dict, path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    rows = res["clips"]
    colours = plt.get_cmap("tab10").colors
    colour = {r["key"]: colours[i % 10] for i, r in enumerate(rows)}
    fig, ax = plt.subplots(2, 1, figsize=(13, 3 + 0.6 * len(rows)), sharex=True,
                           gridspec_kw={"height_ratios": [max(1, len(rows)), 1.2]})
    w = res["window"]
    for a in ax:
        a.axvspan(w["master_start_s"], w["master_end_s"], color="#19c23c", alpha=0.07)
        for d in music.get("drops", []):
            a.axvline(d["t"], color="#d62728", lw=1.5)
    for y, (r, lk) in enumerate(zip(rows, looks, strict=True)):
        if r["master_offset_s"] is None or lk is None:
            continue
        off = r["master_offset_s"]
        ax[0].barh(y, lk["duration"], left=off, color=colour[r["key"]], alpha=0.35 if r["used"] else 0.12)
        for u in lk["unusable"]:
            ax[0].barh(y, u["end"] - u["start"], left=off + u["start"], color="#d62728", alpha=0.8)
    ax[0].set(yticks=range(len(rows)), yticklabels=[f"{_name(r['clip'])}{' (sound)' if r['key'] == res['soundtrack'] else ''}"
                                                       for r in rows],
              title="1. The clips on the concert (red: unusable picture, LOOK); green: the window; red lines: drops")
    ax[0].invert_yaxis()
    for b in music.get("beats", []):
        if w["master_start_s"] <= b <= w["master_end_s"]:
            ax[1].axvline(b, color="#bbb", lw=0.4)
    for s in res["shots"]:
        ax[1].barh(0, s["master_out_s"] - s["master_in_s"], left=s["master_in_s"], color=colour[s["source"]], edgecolor="white")
        ax[1].text(s["master_in_s"] + 0.04, 0, _name(s["source"].split(":", 1)[1]), fontsize=7, va="center")
    m = res["metrics"]
    ax[1].set(yticks=[], xlabel="seconds on the concert (master timeline)",
              title=f"2. The picture (the sound is always {_name(res['soundtrack'].split(':', 1)[1])}'s): "
                    f"{m['duration_s']:.1f} s, {res['angles_used']} angles, {m['cuts']} cuts (grey: beats)")
    fig.suptitle("CREW")
    fig.tight_layout()
    fig.savefig(path, dpi=90)
    plt.close(fig)


def main() -> None:
    p = argparse.ArgumentParser(description="CREW: one multi-angle clip from friends' clips of the same moment "
                                            "(SYNC, SENT, CREW, HOOK, render, checks).")
    p.add_argument("clips", nargs="+")
    p.add_argument("--run", help="run directory (default runs/crew_<first clip>_<time>)")
    p.add_argument("--no-render", action="store_true", help="stop after the EDL")
    args = p.parse_args()
    if len(args.clips) < 2:
        p.error("give at least 2 clips")
    from glow import orchestrator

    run_dir = Path(args.run) if args.run else ROOT / "runs" / f"crew_{_name(args.clips[0])}_{datetime.now():%Y%m%d-%H%M%S}"
    try:
        report = orchestrator.run_crew(args.clips, run_dir=run_dir, render=not args.no_render)
    except CrewError as err:
        raise SystemExit(f"CREW: {err}") from None
    crew = json.loads((run_dir / "crew.json").read_text())
    for s in crew["shots"]:
        print(f"  {s['source']:20s} {s['master_in_s']:7.2f}-{s['master_out_s']:7.2f}  {s['reason']}")
    for r in crew["clips"]:
        if not r["used"]:
            print(f"  left out {r['clip']}: {r['why_not']}")
    for note in crew["notes"]:
        print(f"  note: {note}")
    if report["problems"]:
        raise SystemExit("the EDL is not valid:\n  - " + "\n  - ".join(report["problems"]))
    for c in report.get("checks", []):
        print(f"{'PASS' if c['ok'] else 'FAIL'}  {c['name']:<18} {c['detail']}")
    print(f"EDL: {report['edl']}" + (f"\nclip: {report['video']}" if "video" in report else ""))
    if "checks" in report:
        print("ALL CHECKS PASSED" if report["ok"] else "SOME CHECKS FAILED")
    raise SystemExit(0 if report["ok"] else 1)


if __name__ == "__main__":
    main()
