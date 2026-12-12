"""CHOIR agent: one clip that cuts between many fans' phones at the same part of the concert, over one phone's sound.

For the festival's and the artist's accounts: the chorus of a song, seen from all over the crowd. Inputs: many fan
clips, each with SYNC (where it sits in the concert), SENT (the fan's emotion) and LOOK (is its picture usable;
glow/look.py), plus the beats heard from the reference (glow/music.py). Output: the cuts as an EDL (CLAUDE.md section 6)
+ runs/<id>/choir.json + choir.png. HOOK then puts the strongest moment first; orchestrator.run_choir validates,
renders and checks the clip. Explainable rules, like POW and CREW:

1. The part: a section of a song from the event's metadata ({"section": "chorus"}; if several songs have one, the
   song the most phones record whole, then the earliest) or {"from_s", "to_s"} on the master timeline. The montage
   starts and ends on the beat nearest each edge (choir.json: part.from_s/to_s is the part, part.master_start_s/
   master_end_s where the clip's beats start and end). Longer than a Short with HOOK in front: cut on the beat.
2. Who is in: phones SYNC placed for sure (status ok) that record the whole part (from_s-to_s: a phone that starts
   exactly at the chorus is in, even if the beat is heard a few ms earlier; it just does not show a beat it misses).
   choir.json says why every phone that is not used was left out.
3. The soundtrack: a recording SENT could clean first (not "noisy": the sound near the phone louder than the concert;
   SENT labels no talking there, so its 0 s of talking would say nothing), then the least talking near the phone during
   the part (SENT), then the cleanest one (lowest near-sound floor), then the order the clips were given; the reason
   names what decided against the runner-up. Its sound plays under the whole clip in one piece, re-mixed by SENT's plan
   for that phone; nothing is added. As in CREW, the plan is applied per shot: each beat gets the gain of the plan
   interval that covers most of it (glow.edl.apply_mix_plan), so a lift or a duck can start up to half a beat off
   SENT's edge.
4. The montage: one shot per beat, never the same phone twice in a row. A phone can show a beat only if it records the
   whole beat and LOOK finds its picture usable there (LOOK's edges rounded outward to whole frames): no unusable
   frame is ever shown. At every beat, of the phones that can show it, the first in this order:
     a. a phone not shown yet (so every usable phone appears; the card asks for singing first: a team decision);
     b. a phone whose fan sings during at least half the beat (SENT): the clip is about the crowd singing;
     c. the phone shown for the fewest beats so far;
     d. the phone shown longest ago; then the order the clips were given.
   The first beat avoids the soundtrack phone if HOOK will open the clip with its view. If only the phone of the
   previous beat can show a beat, its shot runs on (one longer shot, not a cut to itself). If no phone can show some
   beat, the montage keeps the longest run of beats that can all be shown, so the sound stays in one piece.
5. No official cameras (CLAUDE.md 4.2): every source is a fan's phone.
HOOK opens with the soundtrack fan's strongest moment in the part: it gets only SENT's peaks that start in the part, or
that started before it and go on for at least a whole hook inside it (strength scaled by the share inside), so the
caption never claims a moment that is not on screen. Credits (US-20 AC7): every phone's row says if it is used (its
picture or its sound), its shots and seconds on screen, counted on the final clip after HOOK (orchestrator.run_choir).
The phone rows, the EDL (glow.agents.crew.build_edl) and the run folders are CREW's: the same cut between fans.
No CHOIR clip (ChoirError, with why_not on every phone) when the part is not in the metadata, fewer than 2 phones are
placed, no beat is heard in the part, the longest clip leaves no room for a beat after HOOK, fewer than 2 placed phones
record it whole, or fewer than 2 of them have a usable picture there.

    python -m glow.agents.choir footage/fans/*.mp4 --section chorus [--run runs/x] [--no-render]
    python -m glow.agents.choir footage/fans/*.mp4 --from 14.0 --to 19.6
"""
from __future__ import annotations

import argparse
import json
import math
import time
from datetime import datetime
from pathlib import Path

from glow import edl as E
from glow.agents import crew as CREW
from glow.agents import hook as HOOK
from glow.agents import pow as POW
from glow.agents import sync as SYNC
from glow.media import probe, show_path

ROOT = Path(__file__).resolve().parent.parent.parent
FPS = POW.FPS
HOOK_ROOM_S = HOOK.HOOK_RANGE_S[1] + 1 / FPS   # HOOK adds up to 2 s in front, and its last beat may sit a frame later
MIN_PHONES = 2
SING_SHARE = 0.5                               # "the fan sings during the beat": SENT's singing covers half of it
EDGE_S = 1e-3                                  # seconds: SYNC's sub-millisecond offsets (the validator's tolerance)
EDGE_F = 1e-3                                  # frames: the same, when rounding a phone's first/last frame


class ChoirError(ValueError):
    """No CHOIR clip is possible; .clips is every phone's row, each with its why_not; .part what was asked/found."""

    def __init__(self, message: str, clips: list[dict], part: dict | None = None):
        super().__init__(message)
        self.clips = clips
        self.part = part


def _f(t: float) -> int:
    return int(round(t * FPS))


def _name(path: str | Path) -> str:
    return Path(path).stem


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


# ------------------------------------------------------------------ 1. the part
def _set_sections(s: dict) -> list[tuple[str, float, float]]:
    """A set's sections (master seconds), as SYNC names them; none if the set does not describe its song."""
    try:
        return SYNC._sections(s)
    except (KeyError, IndexError, TypeError):
        return []


def find_part(part: dict, metadata: dict, spans: list[tuple[float, float]] = ()) -> dict:
    """Rule 1: the part on the master timeline, {"from_s", "to_s", "section", "artist", "song"}. spans: (start, end)
    of the placed phones, to choose among songs that all have the section. Raises ValueError with a plain reason."""
    if part.get("section"):
        name = str(part["section"]).strip().lower()
        song = str(part.get("song") or "").strip().lower()
        found = [{"from_s": float(a), "to_s": float(b), "section": sec, "artist": s.get("artist"), "song": s.get("song")}
                 for s in metadata.get("sets", []) if not song or song == str(s.get("song", "")).lower()
                 for sec, a, b in _set_sections(s) if sec == name and b > a]
        if not found:
            known = sorted({sec for s in metadata.get("sets", []) for sec, _, _ in _set_sections(s)})
            where = f" of the song {part['song']!r}" if song else ""
            raise ValueError(f"no section {part['section']!r}{where} in the event's metadata"
                             + (f" (it has: {', '.join(known)})" if known else ""))

        def whole(p: dict) -> int:
            return sum(a <= p["from_s"] + EDGE_S and p["to_s"] - EDGE_S <= b for a, b in spans)

        return max(found, key=lambda p: (whole(p), -p["from_s"]))
    try:
        a, b = float(part["from_s"]), float(part["to_s"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("the part needs a section (e.g. chorus) or from_s and to_s on the master timeline") from None
    if not b > a:
        raise ValueError(f"the part must end after it starts (from {a} s to {b} s)")
    return {"from_s": a, "to_s": b, "section": None, "artist": None, "song": None}


def on_the_beat(frm: float, to: float, beats: list[float], max_s: float) -> tuple[list[float], list[str]]:
    """The beats (master seconds) from the one nearest the part's start to the one nearest its end; if that lasts
    longer than max_s, cut on the beat. Returns (beats, notes): no beats = no beat heard in the part; 1 beat = max_s
    is shorter than one beat."""
    beats = sorted(float(t) for t in beats)                # music_map gives numpy floats
    gaps = sorted(y - x for x, y in zip(beats, beats[1:], strict=False))
    tol = gaps[len(gaps) // 2] / 2 if gaps else 0.0
    inside = [t for t in beats if frm - tol <= t <= to + tol]
    if len(inside) < 2:
        return [], []
    keep = inside[:1] + [t for t in inside[1:] if t - inside[0] <= max_s + 1e-9]
    notes = []
    if 2 <= len(keep) < len(inside):
        notes.append(f"the part lasts {inside[-1] - inside[0]:.1f} s: cut on the beat to {keep[-1] - keep[0]:.1f} s "
                     "(with HOOK in front, the longest Short)")
    return keep, notes


# ------------------------------------------------------------------ 2-3. who is in, the soundtrack
def phones(clips: list[dict], syncs: list[dict], sents: list[dict | None],
           looks: list[dict | None]) -> tuple[list[dict], list[dict]]:
    """Rule 2: CREW's rows (one per clip; why_not for those SYNC did not place for sure) and placed phones, plus
    CHOIR's columns. usable_s is counted inside the part, later (plan)."""
    rows, placed = CREW.candidates(clips, syncs, [s or {} for s in sents], looks)
    for r in rows:
        r.update(usable_s=None, covers_part=None, singing_s=None, soundtrack=False, shots=0, seconds_on_screen=0.0)
    return rows, placed


def _event_s(p: dict, kind: str, a: float, b: float) -> float:
    """Seconds of SENT events of this kind inside [a, b] master seconds."""
    return sum(_overlap(e["start"] + p["offset"], e["end"] + p["offset"], a, b)
               for e in p["sent"].get("events", []) if e["type"] == kind)


def _usable_s(p: dict, a: float, b: float) -> float:
    """Seconds of [a, b] (master) the phone records with a usable picture (LOOK)."""
    lo, hi = max(a, p["offset"]), min(b, p["offset"] + p["dur"])
    bad, x = 0.0, lo
    for u in sorted(p["unusable"], key=lambda u: u["start"]):
        s, e = max(x, u["start"] + p["offset"]), min(hi, u["end"] + p["offset"])
        if e > s:
            bad += e - s
            x = e
    return max(0.0, hi - lo - bad)


def choose_soundtrack(cands: list[dict], a: float, b: float) -> tuple[dict, str]:
    """Rule 3 during [a, b] (master seconds): not noisy, the least talking near the phone (SENT), the cleanest, the
    first given. A noisy recording never wins over a clean one: SENT labels no talking on it, so its 0 s says nothing.
    Returns (phone, why): why names the key that decided against the runner-up."""
    def floor(p: dict) -> float:
        f = p["sent"].get("near_floor_db")
        return float(f) if f is not None else math.inf

    def rank(p: dict) -> tuple:
        return bool(p["sent"].get("noisy")), round(_event_s(p, "speech", a, b), 2), floor(p), p["i"]

    def db(x: float) -> str:
        return f"{x:+.1f} dB" if math.isfinite(x) else "unknown"

    pick, *rest = sorted(cands, key=rank)
    k = rank(pick)
    why = f"{k[1]:.1f} s of talking near the phone during the part (SENT)"
    if k[0]:
        why += "; every recording is noisy (the sound near the phone louder than the concert)"
    if not rest:
        return pick, why
    runner, r = rest[0], rank(rest[0])
    if r[0] != k[0]:
        why += (f"; {runner['name']} is noisy (the sound near the phone louder than the concert, so SENT labels no "
                "talking there): a recording SENT could clean comes first")
    elif r[1] != k[1]:
        why += f", the least (next: {runner['name']}, {r[1]:.1f} s)"
    elif r[2] != k[2]:
        why += f"; tie with {runner['name']}, won by the cleanest recording (near-sound floor {db(k[2])} vs {db(r[2])})"
    else:
        why += f"; tie with {runner['name']}, won by the order the clips were given"
    return pick, why


# ------------------------------------------------------------------ 4. the montage
def _longest_run(flags: list[bool]) -> tuple[int, int] | None:
    best, j = None, 0
    while j < len(flags):
        if not flags[j]:
            j += 1
            continue
        e = j
        while e < len(flags) and flags[e]:
            e += 1
        if best is None or e - j > best[1] - best[0]:
            best = (j, e)
        j = e
    return best


def montage(j0: int, j1: int, ok: dict[str, list[bool]], sings: dict[str, list[bool]], order: list[str],
            first_prev: str | None) -> list[dict]:
    """Rule 4 on beats [j0, j1): [{"j", "e", "key", "turn", "sings"}] (beats j..e-1 on that phone)."""
    shown = {k: 0 for k in order}
    last = {k: -1 for k in order}
    shots: list[dict] = []
    prev = first_prev
    for j in range(j0, j1):
        can = [k for k in order if ok[k][j]]
        choice = [k for k in can if k != prev]
        if not choice and shots:                     # only the previous phone can show this beat: its shot runs on
            shots[-1]["e"] = j + 1
            shown[prev] += 1
            last[prev] = j
            continue
        choice = choice or can
        key = min(choice, key=lambda k: (shown[k] > 0, not sings[k][j], shown[k], last[k], order.index(k)))
        shots.append({"j": j, "e": j + 1, "key": key, "turn": shown[key] + 1, "sings": sings[key][j],
                      "fewest": shown[key] == min(shown[k] for k in choice)})
        shown[key] += 1
        last[key] = j
        prev = key
    return shots


def _reason(s: dict, m: int, j0: int, by_key: dict, wb: list[int]) -> str:
    """Why this shot: which beat, why this phone, which phones could not show it (LOOK)."""
    c = by_key[s["key"]]
    n = s["e"] - s["j"]
    beats = f"beat {s['j'] - j0 + 1}" if n == 1 else f"beats {s['j'] - j0 + 1}-{s['e'] - j0}"
    if s["turn"] == 1:
        why = "its first turn (every usable phone appears)"
    elif s["sings"]:
        why = "its fan sings here (SENT)" + (", shown least so far" if s["fewest"] else "")
    else:
        why = "shown least so far (no fan who sings here can be shown)"
    text = f"CHOIR {beats} of {m}: {c['name']}'s view, {why}"
    if n > 1:
        text += "; it runs on: no other phone can show the next beat(s)"
    a, b = wb[s["j"]], wb[s["e"]]
    hidden = []
    for o in by_key.values():
        bad = [r for ua, ub, r in o["bad"] if ua < b and a < ub]
        if o is not c and bad and o["a"] <= a and b <= o["b"]:
            hidden.append(f"{o['name']} {bad[0]}")
    if hidden:
        text += f"; not shown, picture unusable (LOOK): {', '.join(hidden)}"
    return text


# ------------------------------------------------------------------ HOOK, credits
def hook_peaks(peaks: list[dict], a_s: float, b_s: float) -> list[dict]:
    """SENT's peaks HOOK may open the clip with, the part being [a_s, b_s) of the soundtrack clip: a peak that starts in
    the part (to a frame, as HOOK reads it) as it is; one that started before it only if at least a whole hook
    (HOOK_RANGE_S[1]) of it is inside, cut to the part, its strength scaled by the share inside. Strongest first, as
    SENT ranks them."""
    out = []
    for p in peaks:
        t, end = float(p["t"]), float(p["end"])
        inside = min(end, b_s) - max(t, a_s)
        if a_s - 1 / FPS <= t < b_s:
            out.append({**p, "end": round(min(end, b_s), 3)})
        elif t < a_s and inside >= HOOK.HOOK_RANGE_S[1] - 1e-6:
            out.append({**p, "t": round(a_s, 3), "end": round(min(end, b_s), 3),
                        "strength": round(float(p.get("strength", 0.0)) * inside / (end - t), 3)})
    return sorted(out, key=lambda p: -float(p.get("strength", 0.0)))


def credit(rows: list[dict], edl: dict, soundtrack: str) -> int:
    """US-20 AC7 on an EDL (the montage, or the final clip after HOOK): every phone's shots (where its picture starts)
    and seconds on screen. used: its picture or its sound is in the clip (the soundtrack's sound always is). Returns
    the number of phones used."""
    parsed = E.parse(edl)
    shots: dict[str, int] = {}
    frames: dict[str, int] = {}
    for i, seg in enumerate(parsed.segments):
        frames[seg.source] = frames.get(seg.source, 0) + E.segment_frames(seg, parsed.output.fps)
        if i == 0 or not E.picture_runs_on(parsed.segments[i - 1], seg):
            shots[seg.source] = shots.get(seg.source, 0) + 1
    for r in rows:
        r.update(shots=shots.get(r["key"], 0), seconds_on_screen=round(frames.get(r["key"], 0) / parsed.output.fps, 3),
                 soundtrack=r["key"] == soundtrack)
        if r["shots"] or r["soundtrack"]:
            r.update(used=True, why_not=None)
        elif r["used"]:
            r.update(used=False, why_not="not in the final clip")
    return sum(bool(r["used"]) for r in rows)


# ------------------------------------------------------------------ all together
def placed_spans(placed: list[dict]) -> list[tuple[float, float]]:
    """(start, end) on the master timeline of every placed phone: what find_part counts."""
    return [(p["offset"], p["offset"] + p["dur"]) for p in placed]


def plan(clips: list[dict], syncs: list[dict], sents: list[dict | None], looks: list[dict | None], music: dict,
         part: dict, metadata: dict, max_duration_s: float = E.PLATFORM_MAX_S, found: dict | None = None) -> dict:
    """Decide the part, the soundtrack and the shots; returns the CHOIR result with its EDL (nothing read or written).
    clips: [{"path", "duration_s"}]; one SYNC, SENT and LOOK result per clip (LOOK None where SYNC is not ok);
    music: {"beats", "drops": [{"t"}]} in master seconds; found: find_part's answer if the caller already chose the part
    (run() fetches the beats around it). Raises ChoirError (every clip's row says why) if no clip is possible."""
    rows, placed = phones(clips, syncs, sents, looks)
    found = {"asked": dict(part), **(found or {})}

    def fail(message: str, why) -> None:
        for p in placed:
            p["row"]["why_not"] = p["row"]["why_not"] or (why(p) if callable(why) else why)
        raise ChoirError(message, rows, found)

    if "from_s" not in found:
        try:
            found.update(find_part(part, metadata, placed_spans(placed)))
        except ValueError as err:
            fail(f"CHOIR: {err}", f"the part was not found ({err})")
    frm, to = found["from_s"], found["to_s"]
    if len(placed) < MIN_PHONES:
        fail(f"CHOIR needs at least {MIN_PHONES} phones that SYNC placed on the concert; {len(placed)} of {len(clips)} are",
             f"no other phone is placed on the concert: CHOIR needs at least {MIN_PHONES}")
    max_s = max_duration_s - HOOK_ROOM_S - 1 / FPS
    beats, notes = on_the_beat(frm, to, music.get("beats", []), max_s)
    if not beats:
        fail(f"no beat heard in the part ({frm:.2f}-{to:.2f} s): CHOIR cuts on the beat", "no beat heard in the part")
    if len(beats) < 2:
        fail(f"a clip of at most {max_duration_s:.1f} s leaves {max(0.0, max_s):.2f} s after HOOK: less than one beat",
             "the longest clip leaves no room for one beat after HOOK")

    # rule 2 on the part itself: the beat nearest an edge may be heard a few ms outside it
    cands = []
    for p in placed:
        r = p["row"]
        r["covers_part"] = p["offset"] <= frm + EDGE_S and to - EDGE_S <= p["offset"] + p["dur"]
        r["usable_s"] = round(_usable_s(p, frm, to), 2)
        r["singing_s"] = round(_event_s(p, "singing", frm, to), 2)
        if r["covers_part"]:
            cands.append(p)
        else:
            r["why_not"] = (f"it records {p['offset']:.2f}-{p['offset'] + p['dur']:.2f} s of the concert, "
                            f"not the whole part ({frm:.2f}-{to:.2f} s)")
    if len(cands) < MIN_PHONES:
        fail(f"CHOIR needs at least {MIN_PHONES} phones placed on the concert that record the whole part "
             f"({frm:.2f}-{to:.2f} s); {len(cands)} of {len(clips)} do",
             f"no other phone placed on the concert records the whole part: CHOIR needs at least {MIN_PHONES}")
    S, sound_why = choose_soundtrack(cands, frm, to)
    off_s = S["offset"]

    # every phone's frames on the soundtrack's frame grid (the output's time): what it records rounded inward, what is
    # unusable rounded outward (EDGE_F: float noise such as 437.9999999 is frame 438, not 437)
    for c in cands:
        c["a"] = math.ceil((c["offset"] - off_s) * FPS - EDGE_F)
        c["b"] = math.floor((c["offset"] + c["dur"] - off_s) * FPS + EDGE_F)
        c["bad"] = [(math.floor((u["start"] + c["offset"] - off_s) * FPS + EDGE_F),
                     math.ceil((u["end"] + c["offset"] - off_s) * FPS - EDGE_F), u["reason"]) for u in c["unusable"]]
    wb = [x for x in sorted({_f(t - off_s) for t in beats}) if S["a"] <= x <= S["b"]]
    if len(wb) < 2:
        fail("no whole beat of the part inside the soundtrack's recording", "no whole beat of the part to show")
    m = len(wb) - 1

    def can_show(c: dict, a: int, b: int) -> bool:
        return c["a"] <= a and b <= c["b"] and not any(ua < b and a < ub for ua, ub, _ in c["bad"])

    def sings(c: dict, a: int, b: int) -> bool:
        t0, t1 = a / FPS + off_s, b / FPS + off_s
        return _event_s(c, "singing", t0, t1) >= SING_SHARE * (t1 - t0) - 1e-9

    order = [c["key"] for c in cands]
    by_key = {c["key"]: c for c in cands}
    ok = {c["key"]: [can_show(c, wb[j], wb[j + 1]) for j in range(m)] for c in cands}
    sing = {c["key"]: [sings(c, wb[j], wb[j + 1]) for j in range(m)] for c in cands}
    run = _longest_run([any(ok[k][j] for k in order) for j in range(m)])
    if run is None:
        fail("no phone has a usable picture at any beat of the part (LOOK)", "its picture is unusable throughout the part (LOOK)")
    j0, j1 = run
    if (j0, j1) != (0, m):
        notes.append(f"beats {j0 + 1}-{j1} of {m} kept: no phone has a usable picture at the others, and the sound "
                     "stays in one piece")
    A_f, B_f = wb[j0], wb[j1]
    a_s, b_s = A_f / FPS, B_f / FPS

    # what HOOK reads from POW's result, in the soundtrack clip's own seconds (HOOK opens with that phone's view), and
    # the soundtrack fan's moments it may open with: decided first, so beat 1 avoids that phone only if HOOK opens
    hook_input = {"window": {"start": round(a_s, 3), "end": round(b_s, 3)},
                  "beats_in_window": [round(x / FPS, 3) for x in wb[j0:j1 + 1]], "look": {"unusable": S["unusable"]},
                  "music": {"drops": [{"t": round(d["t"] - off_s, 4)} for d in music.get("drops", [])
                                      if A_f <= _f(d["t"] - off_s) < B_f]}}
    hook_sent = {**S["sent"], "peaks": hook_peaks(S["sent"].get("peaks", []), a_s, b_s)}
    opens = HOOK.choose_moment(hook_sent, hook_input)[0] is not None

    shots = montage(j0, j1, ok, sing, order, S["key"] if opens else None)
    used = {s["key"] for s in shots}
    if len(used) < MIN_PHONES:
        fail(f"only {len(used)} phone has a usable picture in the part (LOOK): CHOIR needs at least {MIN_PHONES}",
             lambda c: ("the only phone with a usable picture in the part: CHOIR needs at least 2" if c["key"] in used
                        else "its picture is unusable throughout the part (LOOK)"))
    for s in shots:
        s["reason"] = _reason(s, j1 - j0, j0, by_key, wb)
    for c in cands:
        c["row"]["used"] = c["key"] in used
        if not c["row"]["used"] and c is not S:
            c["row"]["why_not"] = ("its picture is unusable throughout the part (LOOK)" if not any(ok[c["key"]][j0:j1])
                                   else f"not needed: the part has {j1 - j0} beats and the other phones took them")
    edl = CREW.build_edl(shots, wb, cands, S, S["sent"], metadata, max_duration_s)   # all fan, SENT's mix plan
    hook_input["_edl"] = edl
    master = lambda x: round(off_s + x / FPS, 3)         # noqa: E731 - soundtrack frame -> master seconds
    found.update(master_start_s=master(A_f), master_end_s=master(B_f), seconds=round((B_f - A_f) / FPS, 3), beats=j1 - j0)
    return {
        "part": found, "clips": rows, "soundtrack": S["key"], "soundtrack_why": sound_why,
        "shots": [{"source": s["key"], "master_in_s": master(wb[s["j"]]), "master_out_s": master(wb[s["e"]]),
                   "beat": s["j"] - j0 + 1, "beats": s["e"] - s["j"], "reason": s["reason"]} for s in shots],
        "phones_used": credit(rows, edl, S["key"]), "credits_from": "the montage, before HOOK",
        "notes": notes, "edl": edl, "hook_input": hook_input, "hook_sent": hook_sent,
    }


clip_dir = CREW.clip_dir              # runs/<id>/clips/NN_<phone>/: one phone's SYNC and SENT results
sync_summary = CREW.sync_summary


def _metadata(path: Path | None) -> dict:
    p = path or ROOT / "footage" / "metadata.json"
    return json.loads(p.read_text()) if p.exists() else {}


def _music(found: dict | None, syncs: list[dict]) -> dict:
    """Beats and drops in master seconds around the part, heard from the reference SYNC aligned the phones to."""
    from glow.music import music_map

    ok = [s for s in syncs if s.get("status") == "ok" and s.get("ref_offset_s") is not None]
    if not ok or not found:
        return {"bpm": None, "beats": [], "drops": [], "heard_from": None}   # plan() raises ChoirError with the reason
    sy = ok[0]
    ref_master = sy["master_offset_s"] - sy["ref_offset_s"]       # where the reference starts on the master timeline
    return {**music_map(ROOT / sy["reference"], max(0.0, found["from_s"] - ref_master), found["to_s"] - ref_master,
                        offset_s=ref_master, cached=True), "heard_from": sy["reference"]}


def save(res: dict, run_dir: Path) -> None:
    """choir.json: the result without what only the orchestrator reads (keys starting with _), the EDL kept."""
    keep = {k: v for k, v in res.items() if not k.startswith("_") or k == "_edl"}
    (Path(run_dir) / "choir.json").write_text(json.dumps(keep, indent=2, ensure_ascii=False) + "\n")


def run(clips: list[str | Path], syncs: list[dict], sents: list[dict], part: dict, run_dir: str | Path | None = None,
        metadata_path: str | Path | None = None, plot: bool = True, max_duration_s: float = E.PLATFORM_MAX_S) -> dict:
    """Entry point for the GLOW orchestrator, after SYNC and SENT on every phone: LOOK per placed phone, the part, the
    beats around it and the plan. Writes choir.json, choir.png and choir.edl.json in run_dir. Raises ChoirError if no
    clip is possible (choir.json then holds the error and every phone's why_not)."""
    from glow.look import look as look_at

    paths = [Path(c) for c in clips]
    run_dir = Path(run_dir) if run_dir else ROOT / "runs" / f"choir_{datetime.now():%Y%m%d-%H%M%S}"
    run_dir.mkdir(parents=True, exist_ok=True)
    meta = _metadata(Path(metadata_path) if metadata_path else None)

    t0 = time.perf_counter()
    looks = [look_at(p) if s.get("status") == "ok" else None for p, s in zip(paths, syncs, strict=True)]
    t1 = time.perf_counter()
    info = [{"path": p, "duration_s": probe(str(p))["duration"]} for p in paths]
    try:                                                  # the part is chosen once: the beats are fetched around it
        found = find_part(part, meta, placed_spans(phones(info, syncs, sents, looks)[1]))
    except ValueError:
        found = None                                      # plan() raises ChoirError with the reason on every phone
    music = _music(found, syncs)
    t2 = time.perf_counter()
    try:
        p = plan(info, syncs, sents, looks, music, part, meta, max_duration_s, found=found)
    except ChoirError as err:
        save({"agent": "CHOIR", "error": str(err), "part": err.part, "clips": err.clips}, run_dir)
        raise
    edl, hook_input, hook_sent = p.pop("edl"), p.pop("hook_input"), p.pop("hook_sent")
    edl_path = run_dir / "choir.edl.json"
    edl_path.write_text(json.dumps(edl, indent=2, ensure_ascii=False) + "\n")
    res = {"agent": "CHOIR", **p, "music": {"heard_from": music["heard_from"], "bpm": music["bpm"]},
           "metrics": E.compute_metrics(E.parse(edl)), "problems": E.validate(edl), "edl": show_path(edl_path),
           "seconds": {"look": round(t1 - t0, 2), "music": round(t2 - t1, 2), "plan": round(time.perf_counter() - t2, 2),
                       "total": round(time.perf_counter() - t0, 2)}, "_edl": edl}
    save(res, run_dir)
    if plot:
        _plot(res, looks, sents, music, run_dir / "choir.png")
    res.update(_run_dir=str(run_dir), _hook_input=hook_input, _hook_sent=hook_sent,
               _soundtrack=next(i for i, r in enumerate(res["clips"]) if r["key"] == res["soundtrack"]))
    return res


def after_hook(res: dict, edl: dict) -> None:
    """The credits (US-20 AC7) counted again on the final clip, HOOK's opening included; rewrites choir.json."""
    res["phones_used"] = credit(res["clips"], edl, res["soundtrack"])
    res["credits_from"] = "the final clip, HOOK included"
    save(res, Path(res["_run_dir"]))


def part_label(part: dict) -> str:
    """'the chorus of Talk (14.00-19.60 s)' or 'the concert 14.00-19.60 s'."""
    span = f"{part['master_start_s']:.2f}-{part['master_end_s']:.2f} s"
    if part.get("section"):
        return f"the {part['section']}" + (f" of {part['song']}" if part.get("song") else "") + f" ({span})"
    return f"the concert {span}"


def summary(res: dict) -> str:
    """One line for the UI / console."""
    m = res["metrics"]
    out = [r for r in res["clips"] if not r["used"]]
    line = (f"CHOIR: {res['phones_used']} phones, {len(res['shots'])} shots on the beat, {m['duration_s']:.1f} s of "
            f"{part_label(res['part'])}, sound from {_name(res['soundtrack'].split(':', 1)[1])}")
    return line + (f" ({len(out)} phone(s) left out: {out[0]['why_not']})" if out else "")


def sent_summary(sents: list[dict], syncs: list[dict]) -> str:
    """One line for the UI: on how many of the phones SYNC placed the fan sings (CHOIR uses no other phone)."""
    placed = [se for se, sy in zip(sents, syncs, strict=True) if sy.get("status") == "ok"]
    sing = [s for s in placed if any(e["type"] == "singing" for e in (s or {}).get("events", []))]
    return f"SENT: the fan sings on {len(sing)}/{len(placed)} placed phones"


# ------------------------------------------------------------------ debug plot
def _plot(res: dict, looks: list[dict | None], sents: list[dict | None], music: dict, path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    rows, part = res["clips"], res["part"]
    colours = [c for i, c in enumerate(plt.get_cmap("tab10").colors) if i != 3]     # red marks what is unusable
    colour = {r["key"]: colours[i % len(colours)] for i, r in enumerate(rows)}
    fig, ax = plt.subplots(2, 1, figsize=(13, 3 + 0.6 * len(rows)), sharex=True,
                           gridspec_kw={"height_ratios": [max(1, len(rows)), 1.2]})
    a0, b0 = part["master_start_s"], part["master_end_s"]
    for a in ax:
        a.axvspan(a0, b0, color="#19c23c", alpha=0.07)
        for b in music.get("beats", []):
            if a0 - 0.01 <= b <= b0 + 0.01:
                a.axvline(b, color="#bbb", lw=0.4)
    for y, (r, lk, se) in enumerate(zip(rows, looks, sents, strict=True)):
        if not r["used"]:
            ax[0].text(a0, y + 0.3, f"left out: {r['why_not']}", fontsize=7)
        if r["master_offset_s"] is None or lk is None:
            continue
        off = r["master_offset_s"]
        ax[0].barh(y, lk["duration"], left=off, color=colour[r["key"]], alpha=0.35 if r["used"] else 0.12)
        for e in (se or {}).get("events", []):
            if e["type"] == "singing":
                ax[0].plot([off + e["start"], off + e["end"]], [y - 0.32, y - 0.32], lw=3, color="#1f77b4")
        for u in lk["unusable"]:
            ax[0].barh(y, u["end"] - u["start"], left=off + u["start"], color="#d62728", alpha=0.8)
    names = [f"{_name(r['clip'])}{' (sound)' if r['key'] == res['soundtrack'] else ''}" for r in rows]
    ax[0].set(yticks=range(len(rows)), yticklabels=names,
              title=f"1. The phones on the concert (blue: the fan sings, SENT; red: unusable picture, LOOK); "
                    f"green: {part_label(part)}")
    ax[0].set_ylim(len(rows) - 0.1, -0.6)                         # top to bottom, room for the last row's text
    for s in res["shots"]:
        ax[1].barh(0, s["master_out_s"] - s["master_in_s"], left=s["master_in_s"], color=colour[s["source"]], edgecolor="white")
        ax[1].text(s["master_in_s"] + 0.02, 0, _name(s["source"].split(":", 1)[1]).replace("fan_", ""), fontsize=7, va="center")
    m = res["metrics"]
    ax[1].set(yticks=[], xlabel="seconds on the concert (master timeline)", xlim=(a0 - 2.0, b0 + 2.0),
              title=f"2. The picture, one beat per shot (the sound is always {_name(res['soundtrack'].split(':', 1)[1])}'s): "
                    f"{m['duration_s']:.1f} s, {res['phones_used']} phones, {m['cuts']} cuts (grey: beats)")
    fig.suptitle("CHOIR (before HOOK)")
    fig.tight_layout()
    fig.savefig(path, dpi=90)
    plt.close(fig)


def main() -> None:
    p = argparse.ArgumentParser(description="CHOIR: one beat montage from many phones at the same part of the concert "
                                            "(SYNC, SENT, CHOIR, HOOK, render, checks).")
    p.add_argument("clips", nargs="+")
    p.add_argument("--section", help="a section of the song in footage/metadata.json, e.g. chorus")
    p.add_argument("--song", help="which song's section, if several songs have it")
    p.add_argument("--from", dest="from_s", type=float, help="start of the part, master seconds (instead of --section)")
    p.add_argument("--to", dest="to_s", type=float, help="end of the part, master seconds")
    p.add_argument("--metadata", help="event metadata (default footage/metadata.json)")
    p.add_argument("--run", help="run directory (default runs/choir_<time>)")
    p.add_argument("--no-render", action="store_true", help="stop after the EDL")
    args = p.parse_args()
    if args.section:
        part = {"section": args.section, **({"song": args.song} if args.song else {})}
    elif args.from_s is not None and args.to_s is not None:
        part = {"from_s": args.from_s, "to_s": args.to_s}
    else:
        p.error("give --section (e.g. chorus) or --from and --to")
    from glow import orchestrator

    run_dir = Path(args.run) if args.run else ROOT / "runs" / f"choir_{datetime.now():%Y%m%d-%H%M%S}"
    try:
        report = orchestrator.run_choir(args.clips, part, run_dir=run_dir, metadata_path=args.metadata,
                                        render=not args.no_render)
    except ChoirError as err:
        for r in err.clips:
            print(f"  {r['clip']}: {r['why_not']}")
        raise SystemExit(f"CHOIR: {err}") from None
    choir = json.loads((run_dir / "choir.json").read_text())
    for s in choir["shots"]:
        print(f"  {s['source']:20s} {s['master_in_s']:7.2f}-{s['master_out_s']:7.2f}  {s['reason']}")
    left_out = [f"left out {r['clip']}: {r['why_not']}" for r in choir["clips"] if not r["used"]]
    for line in left_out + choir["notes"] + report["problems"]:
        print(f"  {line}")
    for c in report.get("checks", []):
        print(f"{'PASS' if c['ok'] else 'FAIL'}  {c['name']:<18} {c['detail']}")
    print(f"EDL: {report['edl']}" + (f"\nclip: {report['video']}" if "video" in report else ""))
    raise SystemExit(0 if report["ok"] else 1)


if __name__ == "__main__":
    main()
