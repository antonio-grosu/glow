"""POW agent (point of view): what the viewer sees at every moment of the clip, and where the clip starts and ends.

Inputs: SYNC (where the clip sits in the concert), SENT (the fan's emotion), the music map (beats, drops; glow/music.py),
LOOK (is the fan's picture usable; glow/look.py) and the official cameras with their role (footage/metadata.json).
Output: the cuts as an EDL (CLAUDE.md section 6) + runs/<id>/pow.json + pow.png. Explainable rules, run by this code,
from style/beachplease_style.md section 4 and CLAUDE.md section 4:

1. The window: one continuous part of the clip, from a beat to a beat, so the fan's sound plays without a jump.
   Every half second gets a value: the fan's emotion (scream 1.0, singing 0.8, cheering 0.6, as SENT's peaks)
   + 0.3 x the music's energy - nearby talking - a fixed cost per second. The window with the highest total wins, so
   its length comes from the content (dull or talky stretches at the edges cost more than they bring), up to 3 minutes
   (glow.edl.PLATFORM_MAX_S). It keeps SENT's strongest peak whole, with one bar of build-up before it, and never cuts
   a peak in two.
2. The fan's own picture is the default. Official cameras appear only (CLAUDE.md 4.2):
   (a) where the fan's picture is unusable (LOOK: blocked, dark, too shaky): the stage camera (role "close"), same
       moment, stretched to whole beats;
   (b) at a drop: the fan's view for the first 2 beats (the drop hit, the start of the scream), then 2 beats of the
       sea of lights from the drone (role "wide"; the next drop gets the camera behind the artist, role "crowd"),
       then back to the fan. Wide shots are letterboxed (the festival's POV format) so the whole crowd stays in view.
   The sound is the fan's recording all the time; nothing official is added to it.
3. Slow motion: SENT's suggestion (0.5x on the first second of the strongest scream) if the picture there is usable.
   Only the picture slows down; the next shot starts 2 s later so the sound runs on without a jump.
4. Fan footage >= 60% (validator); no official filler. If SYNC is not sure where the clip sits, no official camera
   at all, and unusable stretches are cut out instead (on the beat).

    python -m glow.agents.pow footage/fans/fan_01.mp4
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime
from pathlib import Path

import numpy as np

from glow import edl as E
from glow import style_params
from glow.look import look as look_at
from glow.media import probe, show_path
from glow.music import music_map

ROOT = Path(__file__).resolve().parent.parent.parent
FPS = 30
OUTPUT = {"width": 1080, "height": 1920, "fps": FPS, "max_duration_s": E.PLATFORM_MAX_S}
LOUDNESS_LUFS = -15.0

VALUE = {"scream": 1.0, "singing": 0.8, "cheering": 0.6}     # the same weights as SENT's peaks
ENERGY_VALUE = 0.3
SPEECH_COST = 1.0
TIME_COST = 0.35          # per second of clip: a stretch must bring more than this to be kept (calibrated in CLAUDE.md 5)
MIN_WINDOW_S = 5.0
LEAD_IN_BEATS = 4         # one bar of build-up before the strongest peak
PEAK_TOLERANCE_S = 0.1    # a window edge this close to a peak's edge does not count as cutting it

DROP_HOLD_BEATS = 2       # the fan's own view of the drop hit
SCALE_SHOT_BEATS = 2      # then the wide view (style guide: <= 2 beats), then back to the fan
SCALE_SHIFT_MAX_BEATS = 8  # a scale shot pushed back by a slow motion may start at most a bar later
MIN_FAN_BETWEEN_BEATS = 2  # no fan sliver shorter than this between two official shots
TAIL_BEATS = 4             # after the last scale shot, a bar back on the fan before the clip ends
MIN_SHOT_FRAMES = round(E.MIN_SEGMENT_S * FPS)
# ECHO's target length (glow/style_params.py, BE-27; version 0 has none): every second a window is away from it costs
# this much. More than a second of the strongest moment brings (1.0 + 0.3 energy - TIME_COST = 0.95), so a window
# never grows past the target for its content, only where a rule needs it (the top moment whole, peaks not cut).
# Towards the target it grows only through music or emotion, never through talking (choose_window).
TARGET_COST = 1.0
SCALE_ROLES = ("wide", "crowd")
LAYOUT = {"close": "fill", "wide": "letterbox", "crowd": "letterbox"}
ROLE_WORDS = {"close": "stage close-up", "wide": "drone, the sea of lights", "crowd": "behind the artist, the crowd"}


def _f(t: float) -> int:
    """Seconds -> frame of the output grid (clip time)."""
    return int(round(t * FPS))


# ------------------------------------------------------------------ 1. the window
def value_per_frame(sent: dict, n: int) -> np.ndarray:
    """What every frame of the clip is worth to the edit (see the module docstring), from SENT's half-second bins."""
    step = sent.get("step", 0.5)
    bins = sent.get("bins", [])
    v = np.full(n, -TIME_COST / FPS)
    for b in bins:
        a, z = _f(b["t"]), min(n, _f(b["t"] + step))
        worth = max(VALUE[k] * b.get(k, 0.0) for k in VALUE) + ENERGY_VALUE * b.get("energy", 0.0) - SPEECH_COST * b.get("speech", 0.0)
        v[a:z] = (worth - TIME_COST) / FPS
    return v


def talking_frames(sent: dict, n: int) -> np.ndarray:
    """Per frame: is it inside one of SENT's talking events (bins whose top label is speech, >= 0.5)? The same talking
    SENT's mix plan turns down and POW's reasons call "talking nearby"."""
    talky = np.zeros(n, dtype=bool)
    for e in sent.get("events", []):
        if e["type"] == "speech":
            talky[max(0, _f(e["start"])):min(n, _f(e["end"]))] = True
    return talky


def choose_window(value: np.ndarray, beats: list[int], peaks: list[dict], beat_len: int,
                  target_s: float | None = None, talky: np.ndarray | None = None) -> tuple[int, int, str]:
    """Best [start, end) in frames: highest total value, edges on beats, constraints in the module docstring.
    target_s (ECHO's target_duration_s, None in version 0): each second away from it costs TARGET_COST. talky
    (talking_frames): the target may move today's window only over music or emotion, so a window that takes in talking
    today's window leaves out is not considered (emotion first: the target must not bring nearby talking back)."""
    n = len(value)
    total = np.concatenate([[0.0], np.cumsum(value)])
    adds_talk = None
    if target_s is not None:
        a0, b0, _ = choose_window(value, beats, peaks, beat_len)      # today's window
        talk = np.concatenate([[0], np.cumsum(talky if talky is not None else np.zeros(n, dtype=bool))])

        def adds_talk(a: int, b: int) -> bool:
            before = talk[min(b, a0)] - talk[a] if a < a0 else 0
            after = talk[b] - talk[max(a, b0)] if b > b0 else 0
            return before + after > 0
    top = peaks[0] if peaks else None
    spans = [(_f(p["t"]), _f(p["end"])) for p in peaks]
    tol = _f(PEAK_TOLERANCE_S)

    def cuts_a_peak(x: int) -> bool:
        return any(a + tol < x < b - tol for a, b in spans)

    starts = sorted(a for a, _ in spans)

    def lead_in_ok(x: int, first: int) -> bool:
        """One bar of build-up before the first moment in the window (unless the clip starts later)."""
        later = [a for a in starts if a >= x - tol]
        return x == first or not later or later[0] - x >= LEAD_IN_BEATS * beat_len - tol

    for edges in (sorted(set(beats)), sorted(set(beats) | {0, n})):
        edges = [e for e in edges if 0 <= e <= n]
        best = None
        for i, a in enumerate(edges):
            if cuts_a_peak(a) or not lead_in_ok(a, edges[0]):
                continue
            if top and a > max(edges[0], _f(top["t"]) - LEAD_IN_BEATS * beat_len):
                break
            for b in edges[i + 1:]:
                length = (b - a) / FPS
                if length > E.PLATFORM_MAX_S + 1e-9:
                    break
                if length < min(MIN_WINDOW_S, n / FPS) - 1e-9 or cuts_a_peak(b):
                    continue
                if top and b < _f(top["end"]) - tol:
                    continue
                if adds_talk is not None and adds_talk(a, b):
                    continue
                score = total[b] - total[a]
                if target_s is not None:
                    score -= TARGET_COST * abs(length - target_s)
                if best is None or score > best[0]:
                    best = (score, a, b)
        if best:
            _, a, b = best
            why = "the fan's strongest moments, with a bar of build-up before them; dull or talky edges left out"
            if target_s is not None:      # the target may bring dull edges back in, never talking
                why = (f"the fan's strongest moments, with a bar of build-up before them; aimed at {target_s:g} s "
                       "(ECHO's setting) over music or emotion, talking left out")
            return a, b, why
    return 0, n, "the whole clip (no beat-aligned window fits)"


# ------------------------------------------------------------------ 2. the shots
def _overlaps(a: int, b: int, shots: list[dict]) -> bool:
    return any(a < s["b"] and s["a"] < b for s in shots)


def _beat_at_or_before(beats: list[int], x: int, lo: int) -> int:
    c = [b for b in beats if lo <= b <= x]
    return c[-1] if c else lo


def _beat_at_or_after(beats: list[int], x: int, hi: int) -> int:
    c = [b for b in beats if x <= b <= hi]
    return c[0] if c else hi


def plan_shots(window: tuple[int, int], beats: list[int], beat_len: int, unusable: list[dict], drops: list[dict],
               speed_plan: list[dict], cameras: dict[str, dict], official_ok: bool,
               shot_beats: int = SCALE_SHOT_BEATS) -> tuple[list[dict], list[str]]:
    """Non-fan shots inside the window, in frames: replacements, slow motion, scale shots. Returns (shots, notes).
    shot_beats: how long a scale shot at a drop lasts (ECHO's setting; version 0: SCALE_SHOT_BEATS)."""
    A, B = window
    shots: list[dict] = []
    notes: list[str] = []
    bad = [(_f(u["start"]), _f(u["end"]), u["reason"]) for u in unusable]

    # (a) the fan's picture is unusable: the stage camera, same moment, on whole beats
    if official_ok and "close" in cameras:
        for ua, ub, why in bad:
            a, b = _beat_at_or_before(beats, ua, A), _beat_at_or_after(beats, ub, B)
            a, b = max(a, A), min(b, B)
            if b <= a:
                continue
            for s in [s for s in shots if s["a"] < b and a < s["b"]]:       # merge with a neighbour
                a, b = min(a, s["a"]), max(b, s["b"])
                shots.remove(s)
            shots.append({"a": a, "b": b, "kind": "official", "role": "close",
                          "reason": f"fan's view {why} -> {ROLE_WORDS['close']}, same moment"})

    # slow motion on the strongest scream (only the picture slows down)
    for sp in speed_plan[:1]:
        pic = _f(sp["end"] - sp["start"])
        out_len = int(round(pic / sp["speed"]))
        a = _beat_at_or_before(beats, _f(sp["start"]) + 1, A)
        b = a + out_len
        if a < A or b > B or _overlaps(a, b, shots) or any(a < ub and ua < a + pic for ua, ub, _ in bad):
            notes.append("slow motion skipped: the scream is outside the window or its picture is not usable")
            continue
        shots.append({"a": a, "b": b, "kind": "slow", "picture": pic, "speed": sp["speed"],
                      "reason": f"slow motion ({sp['speed']}x) on the fan's strongest scream; the sound stays real time"})

    # (b) the drops: 2 beats of the fan, then 2 beats of the wide view
    roles = [r for r in SCALE_ROLES if r in cameras]
    if official_ok and roles:
        k = 0
        for d in drops:
            if d["frame"] < A or d["frame"] >= B:
                continue
            i = min(range(len(beats)), key=lambda j: abs(beats[j] - d["frame"]))
            start_i = i + DROP_HOLD_BEATS
            placed = False
            while start_i + shot_beats < len(beats) and start_i - i <= DROP_HOLD_BEATS + SCALE_SHIFT_MAX_BEATS:
                a, b = beats[start_i], beats[start_i + shot_beats]
                if b > B:
                    break
                if not _overlaps(a, b, shots):
                    role = roles[k % len(roles)]
                    shots.append({"a": a, "b": b, "kind": "official", "role": role, "drop": d["t_master"], "rise": d["rise_db"],
                                  "reason": f"scale at the drop ({d['t_master']:.1f} s on the concert): {ROLE_WORDS[role]}, "
                                            "then back to the fan"})
                    k += 1
                    placed = True
                    break
                start_i += 1
            if not placed:
                notes.append(f"no room for a scale shot at the drop {d['t_master']:.1f} s")

    shots.sort(key=lambda s: s["a"])
    shots = _tidy(shots, A, B, beat_len, notes)
    return shots, notes


def _tidy(shots: list[dict], A: int, B: int, beat_len: int, notes: list[str]) -> list[dict]:
    """No fan sliver shorter than 2 beats between two official shots; no shot shorter than the validator's minimum."""
    changed = True
    while changed:
        changed = False
        for x, y in zip(shots, shots[1:], strict=False):
            gap = y["a"] - x["b"]
            if 0 < gap < MIN_FAN_BETWEEN_BEATS * beat_len:
                scale = [s for s in (x, y) if s.get("drop") is not None]
                if scale:
                    shots.remove(scale[0])
                    notes.append(f"scale shot at the drop {scale[0]['drop']:.1f} s dropped: too close to another shot")
                elif x["kind"] == y["kind"] == "official" and x["role"] == y["role"]:
                    x["b"] = y["b"]
                    shots.remove(y)
                else:
                    continue
                changed = True
                break
    for s in shots:                       # an official shot that almost touches a window edge takes the sliver too
        if s["kind"] == "official":
            if 0 < s["a"] - A < MIN_SHOT_FRAMES:
                s["a"] = A
            if 0 < B - s["b"] < MIN_SHOT_FRAMES:
                s["b"] = B
    return shots


def fan_pieces(A: int, B: int, shots: list[dict], cut_out: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """The fan's own view everywhere in [A, B) that is not a shot and not cut out."""
    taken = sorted([(s["a"], s["b"]) for s in shots] + cut_out)
    pieces, x = [], A
    for a, b in taken:
        if a > x:
            pieces.append((x, min(a, B)))
        x = max(x, b)
    if x < B:
        pieces.append((x, B))
    return [(a, b) for a, b in pieces if b > a]


def _fan_reason(a: int, b: int, sent: dict, drops: list[dict]) -> str:
    kinds = []
    for e in sent.get("events", []):
        o = min(b, _f(e["end"])) - max(a, _f(e["start"]))
        if o >= 0.3 * FPS and e["type"] not in kinds:
            kinds.append(e["type"])
    words = {"scream": "the fan screams", "singing": "the fan sings", "cheering": "cheering around the phone",
             "speech": "talking nearby (turned down)"}
    what = ", ".join(words[k] for k in kinds if k in words)
    if any(abs(d["frame"] - a) <= 1 for d in drops):
        what = "the drop hit" + (f", {what}" if what else "")
    elif any(a < d["frame"] < b for d in drops):
        what = "build-up into the drop" + (f", {what}" if what else "")
    return "fan's own view" + (f": {what}" if what else "")


# ------------------------------------------------------------------ 3. the EDL
def build_edl(clip: Path, sync: dict, sent: dict, metadata: dict, window: tuple[int, int], shots: list[dict],
              cut_out: list[tuple[int, int]], drops: list[dict]) -> dict:
    fan_key = f"fan:{clip.name}"
    fan_src = {"path": show_path(clip), "kind": "fan", "master_offset_s": sync.get("master_offset_s") or 0.0,
               "sync_status": sync.get("status")}
    cams = {c["role"]: c for c in metadata.get("cameras", []) if c.get("role")}
    sources = {fan_key: fan_src}
    items = [{"a": a, "b": b, "kind": "fan"} for a, b in fan_pieces(*window, shots, cut_out)] + shots
    segments = []
    for s in sorted(items, key=lambda s: s["a"]):
        if s["kind"] == "fan":
            seg = {"source": fan_key, "in_s": round(s["a"] / FPS, 6), "out_s": round(s["b"] / FPS, 6), "speed": 1.0,
                   "layout": "fill", "reason": _fan_reason(s["a"], s["b"], sent, drops)}
        elif s["kind"] == "slow":
            seg = {"source": fan_key, "in_s": round(s["a"] / FPS, 6), "out_s": round((s["a"] + s["picture"]) / FPS, 6),
                   "speed": s["speed"], "layout": "fill", "reason": s["reason"]}
        else:
            cam = cams[s["role"]]
            key = f"official:{Path(cam['file']).name}"
            sources[key] = {"path": cam["file"], "kind": "official", "master_offset_s": cam["master_offset_s"]}
            t_in = fan_src["master_offset_s"] + s["a"] / FPS - cam["master_offset_s"]
            seg = {"source": key, "in_s": round(t_in, 6), "out_s": round(t_in + (s["b"] - s["a"]) / FPS, 6), "speed": 1.0,
                   "layout": LAYOUT[s["role"]], "reason": s["reason"]}
        segments.extend(split_at_mix_changes(seg, s, sent))
    edl = {"version": 1, "output": dict(OUTPUT), "sources": sources,
           "audio": {"source": fan_key, "loudness_lufs": LOUDNESS_LUFS}, "segments": segments, "overlays": []}
    duration = E.compute_metrics(E.parse(edl))["duration_s"]
    from glow.festivals import logo     # the festival's family (Beach, Please! or NIBIRU), not a guess from the name
    festival = logo(metadata.get("festival_id"), metadata.get("event", ""))
    edl["overlays"] = [{"type": "logo", "festival": festival, "start_s": 0, "end_s": duration}]
    if sent.get("near_stem") and sent.get("mix_plan"):
        edl = E.apply_mix_plan(edl, sent)
    return edl


def _end_on_the_fan(A: int, B: int, n: int, beats: list[int], beat_len: int, shots: list[dict],
                    notes: list[str]) -> tuple[int, int, list[dict]]:
    """After the last scale shot the clip comes back to the fan for a bar: extend the window if the clip goes on,
    else leave that scale shot out."""
    scale = [s for s in shots if s.get("drop") is not None]
    if not scale:
        return A, B, shots
    last = max(scale, key=lambda s: s["b"])
    if any(s["a"] >= last["b"] for s in shots) or B - last["b"] >= TAIL_BEATS * beat_len:
        return A, B, shots
    # the next beat a bar later, or the clip's own end (the beats stop where the music fades out)
    after = [b for b in beats if b >= last["b"] + TAIL_BEATS * beat_len - 1] + [n]
    if after[0] - last["b"] >= TAIL_BEATS * beat_len - 1:
        notes.append(f"window extended to {after[0] / FPS:.2f} s so the clip ends on the fan after the scale shot")
        return A, after[0], shots
    notes.append(f"scale shot at the drop {last['drop']:.1f} s left out: the clip ends too soon after it")
    return A, B, [s for s in shots if s is not last]


def split_at_mix_changes(seg: dict, item: dict, sent: dict) -> list[dict]:
    """Split a shot (picture unchanged) where SENT's mix plan starts or stops raising/lowering the sound near the
    phone, so the gain changes exactly at the scream / the singing, not at the nearest cut. Not inside slow motion
    (its picture would split between frames); not closer than the validator's minimum segment to an edge."""
    if item["kind"] == "slow" or not sent.get("near_stem"):
        return [seg]
    a, b = item["a"], item["b"]
    points = sorted({_f(t) for m in sent.get("mix_plan", []) for t in (m["start"], m["end"])})
    keep: list[int] = []
    for x in points:
        if a + MIN_SHOT_FRAMES <= x <= b - MIN_SHOT_FRAMES and (not keep or x - keep[-1] >= MIN_SHOT_FRAMES):
            keep.append(x)
    if not keep:
        return [seg]
    out, edges = [], [a, *keep, b]
    for x, y in zip(edges, edges[1:], strict=False):
        part = dict(seg)
        part["in_s"] = round(seg["in_s"] + (x - a) / FPS, 6)
        part["out_s"] = round(seg["in_s"] + (y - a) / FPS, 6)
        out.append(part)
    return out


def _keep_fan_share(edl_shots: list[dict], window: tuple[int, int], cut_out: list[tuple[int, int]], notes: list[str],
                    min_fan: float = E.MIN_FAN_POV) -> list[dict]:
    """Drop scale shots (weakest drop first) until the fan's own view is >= 60% of the clip, or >= min_fan (ECHO's
    official_share_at_drop: 1 - min_fan; never below 60%). The stage camera over an unusable picture always stays."""
    def fan_share(shots):
        total = sum(b - a for a, b in fan_pieces(*window, shots, cut_out)) + sum(
            s["b"] - s["a"] for s in shots)
        fan = total - sum(s["b"] - s["a"] for s in shots if s["kind"] == "official")
        return fan / total if total else 1.0

    shots = list(edl_shots)
    while fan_share(shots) < min_fan:
        scale = [s for s in shots if s.get("drop") is not None]
        if not scale:
            if fan_share(shots) < E.MIN_FAN_POV:
                notes.append("the fan's picture is unusable for most of the window: fan share below 60%")
            break
        weakest = min(scale, key=lambda s: s["rise"])
        shots.remove(weakest)
        limit = ("to keep the fan >= 60%" if min_fan <= E.MIN_FAN_POV
                 else f"to keep official footage <= {1 - min_fan:.0%} (ECHO's setting)")
        notes.append(f"scale shot at the drop {weakest['drop']:.1f} s dropped {limit}")
    return shots


def fan_limit(params: dict) -> float:
    """The least share of the clip the fan's own view keeps: 60%, or more when ECHO's official_share_at_drop is lower
    than 40% (version 0: exactly glow.edl.MIN_FAN_POV)."""
    return max(E.MIN_FAN_POV, 1 - params["official_share_at_drop"])


def _end_on_the_fan_within_share(A: int, B: int, n: int, beats: list[int], beat_len: int, shots: list[dict],
                                 cut_out: list[tuple[int, int]], notes: list[str],
                                 min_fan: float) -> tuple[int, int, list[dict]]:
    """_end_on_the_fan, then _keep_fan_share. If the share drops a scale shot, the ending is decided again without it,
    so no window extension or note stays for a shot that is gone (a low official share, BE-27, makes that routine).
    Nothing dropped: exactly _end_on_the_fan then _keep_fan_share, as before."""
    while True:
        mark = len(notes)
        A1, B1, ended = _end_on_the_fan(A, B, n, beats, beat_len, shots, notes)
        ending = len(notes)
        kept = _keep_fan_share(ended, (A1, B1), cut_out, notes, min_fan=min_fan)
        dropped = [s for s in ended if not any(s is k for k in kept)]
        if not dropped:
            return A1, B1, kept
        del notes[mark:ending]                       # the old ending's note; the drops' notes stay
        shots = [s for s in shots if not any(s is d for d in dropped)]


# ------------------------------------------------------------------ all together
def plan(clip: str | Path, sync: dict, sent: dict, music: dict, look: dict, metadata: dict,
         params: dict | None = None) -> dict:
    """Decide the window and the shots; returns the POW result including the EDL (nothing written).
    params: ECHO's edit settings (glow/style_params.py; None = version 0, today's rules)."""
    clip = Path(clip)
    params = style_params.check(params)
    n = _f(probe(str(clip))["duration"])
    official_ok = sync.get("status") == "ok"
    beats = sorted({_f(t) for t in music["beats"] if 0 <= _f(t) <= n})
    beat_len = _f(60.0 / music["bpm"]) if music.get("bpm") else FPS // 2
    drops = [{"frame": _f(d["t"]), "t": d["t"], "t_master": round(d["t"] + (sync.get("master_offset_s") or 0.0), 3),
              "rise_db": d["rise_db"]} for d in music.get("drops", [])]
    cameras = {c["role"]: c for c in metadata.get("cameras", []) if c.get("role")}

    value = value_per_frame(sent, n)
    target = params["target_duration_s"]
    A, B, why = choose_window(value, beats, sent.get("peaks", []), beat_len, target_s=target,
                              talky=talking_frames(sent, n) if target is not None else None)
    for sp in sent.get("speed_plan", [])[:1]:       # a slow motion on the top scream lasts longer: make room if the clip has it
        s0 = _beat_at_or_before(beats, _f(sp["start"]) + 1, A)
        end = s0 + int(round(_f(sp["end"] - sp["start"]) / sp["speed"]))
        if A <= s0 < B < end <= n:
            B = end
            why += "; extended for the slow motion on the top scream"
    cut_out: list[tuple[int, int]] = []
    if not official_ok:
        for u in look["unusable"]:
            a = _beat_at_or_before(beats, _f(u["start"]), A)
            b = _beat_at_or_after(beats, _f(u["end"]), B)
            if b > A and a < B:
                cut_out.append((max(a, A), min(b, B)))
    shots, notes = plan_shots((A, B), beats, beat_len, look["unusable"], drops, sent.get("speed_plan", []), cameras, official_ok,
                              shot_beats=params["shot_beats"])
    A, B, shots = _end_on_the_fan_within_share(A, B, n, beats, beat_len, shots, cut_out, notes, fan_limit(params))
    if not official_ok:
        notes.append(f"SYNC is {sync.get('status')}: no official camera; unusable stretches are cut out instead")
    pieces = fan_pieces(A, B, shots, cut_out)
    short = [p for p in pieces if p[1] - p[0] < MIN_SHOT_FRAMES]
    for p in short:                                          # a sliver of fan between cut-out parts: cut it too
        cut_out.append(p)
    edl = build_edl(clip, sync, sent, metadata, (A, B), shots, cut_out, drops)
    return {
        "window": {"start": round(A / FPS, 3), "end": round(B / FPS, 3), "seconds": round((B - A) / FPS, 3), "why": why},
        "cut_out": [{"start": round(a / FPS, 3), "end": round(b / FPS, 3)} for a, b in sorted(cut_out)],
        "shots": [{"from": round(s["a"] / FPS, 3), "to": round(s["b"] / FPS, 3), "kind": s["kind"], "role": s.get("role"),
                   "reason": s["reason"]} for s in shots],
        "notes": notes, "edl": edl,
        "beats_in_window": [round(b / FPS, 3) for b in beats if A <= b <= B],
        "drops": [d for d in drops if A <= d["frame"] < B],
        "official_ok": official_ok,
    }


def _metadata(path: Path | None) -> dict:
    p = path or ROOT / "footage" / "metadata.json"
    return json.loads(p.read_text()) if p.exists() else {}


def run(clip_path: str | Path, sync: dict | None = None, sent: dict | None = None, run_dir: str | Path | None = None,
        metadata_path: str | Path | None = None, plot: bool = True, params: dict | None = None) -> dict:
    """Entry point for the GLOW orchestrator: SYNC and SENT first if not given, then music + LOOK + the plan.
    Writes pow.json, pow.png and pow.edl.json in run_dir. params: ECHO's edit settings (None = version 0)."""
    from glow.agents import sent as SENT
    from glow.agents import sync as SYNC

    clip = Path(clip_path)
    run_dir = Path(run_dir) if run_dir else ROOT / "runs" / f"pow_{clip.stem}_{datetime.now():%Y%m%d-%H%M%S}"
    run_dir.mkdir(parents=True, exist_ok=True)
    if sync is None:
        sync = SYNC.run(clip, run_dir=run_dir, plot=False)
    if sent is None:
        sent = SENT.run(clip, sync=sync, run_dir=run_dir, plot=False)
    meta = _metadata(Path(metadata_path) if metadata_path else None)

    t0 = time.perf_counter()
    duration = probe(str(clip))["duration"]
    if sync.get("status") == "ok":
        ref = ROOT / sync["reference"]
        off = sync["ref_offset_s"]               # clip t=0 inside the reference: reference time - off = clip time
        music = {**music_map(ref, off, off + duration, offset_s=-off, cached=True), "heard_from": sync["reference"]}
    else:
        music = {**music_map(clip, 0.0, duration, with_drops=False), "heard_from": show_path(clip) + " (SYNC not ok)"}
    t1 = time.perf_counter()
    look = look_at(clip)
    t2 = time.perf_counter()
    p = plan(clip, sync, sent, music, look, meta, params)
    edl = p.pop("edl")
    edl_path = run_dir / "pow.edl.json"
    edl_path.write_text(json.dumps(edl, indent=2, ensure_ascii=False) + "\n")
    problems = E.validate(edl)
    drops = p.pop("drops")
    res = {
        "agent": "POW", "clip": show_path(clip), "sync": {k: sync.get(k) for k in ("status", "master_offset_s")},
        **p,
        "music": {"heard_from": music["heard_from"], "bpm": music["bpm"], "steady": music["steady"],
                  "drops": drops},
        "look": {"unusable": look["unusable"], "shake_median_pct": look["shake_median_pct"],
                 "shake_p95_pct": look["shake_p95_pct"]},
        "metrics": E.compute_metrics(E.parse(edl)), "problems": problems, "edl": show_path(edl_path),
        "style_params": style_params.check(params),
        "seconds": {"music": round(t1 - t0, 2), "look": round(t2 - t1, 2), "plan": round(time.perf_counter() - t2, 2),
                    "total": round(time.perf_counter() - t0, 2)},
    }
    (run_dir / "pow.json").write_text(json.dumps(res, indent=2, ensure_ascii=False) + "\n")
    if plot:
        _plot(res, music, look, sent, edl, meta, run_dir / "pow.png")
    res["_run_dir"] = str(run_dir)
    res["_edl"] = edl
    return res


def summary(res: dict) -> str:
    """One line for the UI / console."""
    m = res["metrics"]
    parts = []
    roles = [s["role"] for s in res["shots"] if s["kind"] == "official"]
    if "close" in roles:
        parts.append("stage cam over the fan's unusable view")
    scale = [r for r in roles if r in SCALE_ROLES]
    if scale:
        parts.append(f"{len(scale)} scale shot{'s' if len(scale) > 1 else ''} at the drops")
    if any(s["kind"] == "slow" for s in res["shots"]):
        parts.append("slow motion on the scream")
    if res["cut_out"]:
        parts.append(f"{len(res['cut_out'])} unusable part(s) cut out")
    return (f"POW: {m['duration_s']:.1f} s, {m['fan_pov_ratio']:.0%} fan, {m['cuts']} cuts"
            + (f" ({', '.join(parts)})" if parts else ""))


# ------------------------------------------------------------------ debug plot
def _plot(res: dict, music: dict, look: dict, sent: dict, edl: dict, meta: dict, path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    dur = look["duration"]
    fig, ax = plt.subplots(4, 1, figsize=(13, 10), sharex=True)
    w = res["window"]
    for a in ax:
        a.axvspan(w["start"], w["end"], color="#19c23c", alpha=0.06)
    for b in music["beats"]:
        if 0 <= b <= dur:
            ax[0].axvline(b, color="#999", lw=0.5)
    for d in music.get("drops", []):
        ax[0].axvline(d["t"], color="#d62728", lw=2)
    ax[0].set(title=f"1. Music heard from {music['heard_from']}: {music['bpm']} BPM (grey: beats, red: drops); "
                    f"green: the window {w['start']:.2f}-{w['end']:.2f} s", yticks=[])
    t = np.arange(len(look["per_frame"]["shake_pct"])) / look["fps"]
    ax[1].plot(t, look["per_frame"]["shake_pct"], lw=0.8, label="shake (% of width)")
    ax[1].plot(t, np.array(look["per_frame"]["hidden"]) * 10, lw=0.8, label="hidden x10")
    ax[1].axhline(7.0, color="#888", ls="--", lw=0.6)
    for u in look["unusable"]:
        ax[1].axvspan(u["start"], u["end"], color="#d62728", alpha=0.25)
        ax[1].text(u["start"], ax[1].get_ylim()[1] * 0.85, u["reason"], fontsize=8)
    ax[1].set(title="2. LOOK: the fan's picture (red: unusable)")
    ax[1].legend(loc="upper left", bbox_to_anchor=(1.01, 1.0), fontsize=8)
    colours = {"scream": "#d62728", "singing": "#1f77b4", "speech": "#7f7f7f", "cheering": "#ff7f0e"}
    for e in sent.get("events", []):
        y = list(colours).index(e["type"])
        ax[2].plot([e["start"], e["end"]], [y, y], lw=6, color=colours[e["type"]], solid_capstyle="butt")
    ax[2].set(title="3. SENT: the fan's moments", yticks=range(len(colours)), yticklabels=list(colours), ylim=(-0.7, 3.7))
    cam_colour = {"fan": "#19c23c", "close": "#9467bd", "wide": "#17becf", "crowd": "#e377c2", "slow": "#bcbd22"}
    fan_off = edl["sources"][edl["audio"]["source"]]["master_offset_s"]
    for seg in edl["segments"]:
        src = edl["sources"][seg["source"]]
        a = (src["master_offset_s"] + seg["in_s"]) - fan_off
        length = (seg["out_s"] - seg["in_s"]) / seg["speed"]
        if src["kind"] == "fan":
            key = "slow" if seg["speed"] != 1 else "fan"
        else:
            key = next((c.get("role") for c in meta.get("cameras", []) if c["file"] == src["path"]), "official")
        ax[3].barh(0, length, left=a, color=cam_colour.get(key, "#555"), edgecolor="white")
        ax[3].text(a + 0.05, 0, key, fontsize=7, va="center")
    m = res["metrics"]
    ax[3].set(title=f"4. The picture (sound always the fan's): {m['duration_s']:.1f} s, {m['fan_pov_ratio']:.0%} fan, {m['cuts']} cuts",
              xlabel="seconds in the fan clip (where the sound comes from)", yticks=[], xlim=(0, dur))
    fig.suptitle(f"POW {Path(res['clip']).name}")
    fig.tight_layout()
    fig.savefig(path, dpi=90)
    plt.close(fig)


def main() -> None:
    p = argparse.ArgumentParser(description="POW: decide the window and the shots for one fan clip (runs SYNC and SENT first).")
    p.add_argument("clip")
    p.add_argument("--run", help="run directory (default runs/pow_<clip>_<time>)")
    args = p.parse_args()
    res = run(args.clip, run_dir=args.run)
    print(summary(res))
    edl = res["_edl"]
    for i, s in enumerate(edl["segments"], 1):
        print(f"  {i:2d} {s['source']:24s} {s['in_s']:7.3f}-{s['out_s']:7.3f} {s['layout']:9s} x{s['speed']:<4} {s['reason']}")
    for note in res["notes"]:
        print(f"  note: {note}")
    if res["problems"]:
        print("EDL problems:\n  - " + "\n  - ".join(res["problems"]))
    print(f"wrote {show_path(Path(res['_run_dir']) / 'pow.json')}, pow.png, pow.edl.json")


if __name__ == "__main__":
    main()
