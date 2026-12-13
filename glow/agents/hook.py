"""HOOK agent: the fan's strongest moment first, with a caption that names the feeling.

On Reels / TikTok people decide in the first 1-2 seconds whether to stay. POW's edit tells the story in order, so the
strongest moment comes 7-12 s in. HOOK puts 1-2 s of it at the very start (a flash-forward), then POW's edit plays
unchanged and the moment comes again in its place (with POW's slow motion): style/beachplease_style.md section 4.

1. The moment: SENT's peaks in order of strength; the first one inside POW's window whose picture is usable for the
   whole hook (LOOK) and that starts at a beat.
2. The hook: from the beat at (or just before) the moment's start, whole beats, 1-2 s (a bar of 4 beats when it fits).
   The fan's own view; the sound near the phone raised or lowered as SENT planned, exactly where it planned it.
3. The caption: Romanian, "POV: ...", from templates per kind of moment (scream at a drop, scream, singing in the
   chorus, singing, cheering) filled only with facts the agents measured or the festival gave us: the kind of moment
   (SENT), at a drop (POW's music map), in the chorus / artist / song (SYNC), festival / place (metadata).
   The template is picked by a hash of the clip's name: the same clip always gets the same caption, different clips
   get different ones (thousands of identical captions would look like spam). It must fit: <= 90 characters, at most
   3 lines, every character drawable by the caption font. It stays on screen long enough to read (15 characters/s),
   at least as long as the hook, at most 3 s. Milestone 6 lets the LLM write better ones from the same facts.

    python -m glow.agents.hook footage/fans/fan_01.mp4
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import time
from datetime import datetime
from pathlib import Path

from glow import edl as E
from glow import fonts, style_params
from glow.agents import pow as POW
from glow.media import show_path

ROOT = Path(__file__).resolve().parent.parent.parent
FPS = POW.FPS
HOOK_RANGE_S = (1.0, 2.0)
HOOK_PREFERRED_BEATS = 4          # one bar
HOOK_TARGET_S = 1.6
READ_CHARS_PER_S = 15.0
CAPTION_MAX_S = 3.0
CAPTION_MAX_LINES = 3

# (template, facts it needs). Only things that were measured or given: no "the whole crowd", no "best night ever".
TEMPLATES: dict[str, list[tuple[str, tuple[str, ...]]]] = {
    "scream_drop": [
        ("POV: vine drop-ul la {artist} și tu țipi", ("artist",)),
        ("POV: {artist} dă drop-ul și tu țipi cât te țin plămânii", ("artist",)),
        ("POV: ai țipat când a venit drop-ul la {artist}", ("artist",)),
        ("POV: ești la {festival} și vine drop-ul la {artist}", ("artist", "festival")),
        ("POV: vine drop-ul și tu țipi", ()),
        ("POV: drop-ul te-a făcut să țipi", ()),
    ],
    "scream": [
        ("POV: țipi la {artist} cât te țin plămânii", ("artist",)),
        ("POV: {artist} pe scenă și tu țipi", ("artist",)),
        ("POV: ești la {festival} și țipi la {artist}", ("artist", "festival")),
        ("POV: țipi cât te țin plămânii", ()),
    ],
    "singing_chorus": [
        ("POV: cânți refrenul de la „{song}” cu {artist}", ("song", "artist")),
        ("POV: tu și {artist}, refrenul de la „{song}”", ("song", "artist")),
        ("POV: cânți refrenul cu {artist} la {festival}", ("artist", "festival")),
        ("POV: cânți refrenul cât te țin plămânii", ()),
    ],
    "singing": [
        ("POV: cânți „{song}” cu {artist}", ("song", "artist")),
        ("POV: cânți cu {artist} la {festival}", ("artist", "festival")),
        ("POV: cânți cât te țin plămânii", ()),
    ],
    "cheering": [
        ("POV: lumea din jurul tău înnebunește la {artist}", ("artist",)),
        ("POV: {place}, {artist}, și lumea din jurul tău urlă", ("place", "artist")),
        ("POV: lumea din jurul tău înnebunește", ()),
    ],
}
WORDS = {"scream_drop": "scream at the drop", "scream": "scream", "singing_chorus": "singing the chorus",
         "singing": "singing", "cheering": "cheering around the phone"}


def _f(t: float) -> int:
    return int(round(t * FPS))


# ------------------------------------------------------------------ 1-2. the moment and the hook
def hook_span(start_frame: int, beats: list[int], beat_len: int, lo: int, hi: int) -> tuple[int, int] | None:
    """[start, end) frames of the hook: from the beat at/before start_frame, whole beats, 1-2 s, inside [lo, hi]."""
    before = [b for b in beats if lo <= b <= start_frame + 1]
    if not before:
        return None
    a = before[-1]
    counts = [n for n in range(1, 9) if HOOK_RANGE_S[0] - 1e-9 <= n * beat_len / FPS <= HOOK_RANGE_S[1] + 1e-9]
    counts.sort(key=lambda n: (n != HOOK_PREFERRED_BEATS, abs(n * beat_len / FPS - HOOK_TARGET_S)))
    for n in counts:
        ends = [b for b in beats if abs(b - (a + n * beat_len)) <= 1]
        if ends and ends[0] <= hi:
            return a, ends[0]
    return None


def choose_moment(sent: dict, pow_res: dict) -> tuple[dict | None, tuple[int, int] | None, list[dict]]:
    """The strongest SENT peak that can open the clip; returns (peak, (start, end) frames, skipped peaks + reasons)."""
    beats = [_f(t) for t in pow_res.get("beats_in_window", [])]
    gaps = sorted(b - a for a, b in zip(beats, beats[1:], strict=False))
    beat_len = gaps[len(gaps) // 2] if gaps else FPS // 2
    lo, hi = _f(pow_res["window"]["start"]), _f(pow_res["window"]["end"])
    bad = [(_f(u["start"]), _f(u["end"])) for u in pow_res.get("look", {}).get("unusable", [])]
    skipped = []
    for p in sent.get("peaks", []):
        if not (lo <= _f(p["t"]) + 1 and _f(p["t"]) < hi):
            skipped.append({**_brief(p), "why": "outside POW's window"})
            continue
        span = hook_span(_f(p["t"]), beats, beat_len, lo, hi)
        if span is None:
            skipped.append({**_brief(p), "why": "no 1-2 s on the beat fits there"})
            continue
        if any(span[0] < ub and ua < span[1] for ua, ub in bad):
            skipped.append({**_brief(p), "why": "the fan's picture is unusable there"})
            continue
        return p, span, skipped
    return None, None, skipped


def by_preferred_kind(sent: dict, sync: dict, pow_res: dict, order: list[str] | None) -> dict:
    """SENT with its peaks reordered by ECHO's hook_order (glow/style_params.py): the kinds in `order` first, in that
    order, the strongest first within a kind; other kinds after, as SENT ranked them. None (version 0): SENT unchanged,
    so the strongest moment that fits opens the clip, as today. Kinds are the caption's (kind_of), from the same facts."""
    if not order:
        return sent
    beats = pow_res.get("beats_in_window", [])
    beat_s = (beats[1] - beats[0]) if len(beats) > 1 else 0.4
    drops = [d["t"] for d in pow_res.get("music", {}).get("drops", [])]
    rank = {k: i for i, k in enumerate(order)}
    peaks = sorted(sent.get("peaks", []), key=lambda p: rank.get(kind_of(p, sync, drops, beat_s), len(order)))
    return {**sent, "peaks": peaks}


def _brief(p: dict) -> dict:
    return {"type": p["type"], "t": round(float(p["t"]), 3), "end": round(float(p["end"]), 3)}


# ------------------------------------------------------------------ 3. the caption
def kind_of(peak: dict, sync: dict, drops_clip: list[float], beat_s: float) -> str:
    """Template category: scream at a drop / scream / singing in the chorus / singing / cheering."""
    if peak["type"] == "scream":
        return "scream_drop" if any(-beat_s <= peak["t"] - d <= beat_s for d in drops_clip) else "scream"
    if peak["type"] == "singing":
        master = peak["t"] + (sync.get("master_offset_s") or 0.0)
        chorus = any(s["name"] == "chorus" and s["from_s"] - 0.5 <= master < s["to_s"] for s in sync.get("sections") or [])
        return "singing_chorus" if chorus and sync.get("status") == "ok" else "singing"
    return "cheering"


def facts_for(sync: dict, metadata: dict) -> dict[str, str]:
    """What a caption may say: the artist and song only when SYNC is sure where the clip sits."""
    facts = {}
    if sync.get("status") == "ok":
        facts.update({k: sync[k] for k in ("artist", "song") if sync.get(k)})
    facts.update({k: metadata[k] for k in ("festival", "place") if metadata.get(k)})
    return facts


def caption_lines(text: str, width: int = 1080) -> int:
    """How many lines the caption takes on screen (the same wrapping and font as glow/overlays.py)."""
    from PIL import ImageFont

    from glow.overlays import _wrap

    k = width / 1080
    font = ImageFont.truetype(str(fonts.bold()), round(69 * k))
    return len(_wrap(text, font, width - 2 * round(90 * k)))


def write_caption(kind: str, facts: dict[str, str], clip_name: str) -> dict:
    """Pick and fill a template (see the module docstring). Returns {'text', 'template', 'facts', 'lines'}."""
    options = [(t, need) for t, need in TEMPLATES[kind] if all(n in facts for n in need)]
    start = int(hashlib.sha1(f"{clip_name}|{kind}".encode()).hexdigest(), 16) % len(options)
    font = fonts.bold()
    for i in range(len(options)):
        template, need = options[(start + i) % len(options)]
        text = template.format(**facts)
        lines = caption_lines(text)
        if len(text) <= E.MAX_TEXT_CHARS and lines <= CAPTION_MAX_LINES and not fonts.missing_glyphs(font, text):
            return {"text": text, "template": template, "facts": {n: facts[n] for n in need}, "lines": lines}
    raise ValueError(f"no caption template fits for {kind!r}")


# ------------------------------------------------------------------ the new EDL
def time_of(edl: dict, t: float) -> float | None:
    """Where (seconds into the clip) the fan's sound at clip time t plays first, or None."""
    e = E.parse(edl)
    for s, start in zip(e.segments, E.segment_starts(e), strict=True):
        a = E.fan_audio_start(e, s)
        if a - 1e-6 <= t < a + E.segment_frames(s, FPS) / FPS:
            return round(start / FPS + (t - a), 3)
    return None


def apply_hook(pow_edl: dict, span: tuple[int, int], sent: dict, caption: dict, reason: str) -> dict:
    """POW's EDL with the hook in front and the caption on top; POW's own segments unchanged."""
    edl = copy.deepcopy(pow_edl)
    fan_key = edl["audio"]["source"]
    a, b = span
    seg = {"source": fan_key, "in_s": round(a / FPS, 6), "out_s": round(b / FPS, 6), "speed": 1.0, "layout": "fill",
           "reason": reason}
    hook = POW.split_at_mix_changes(seg, {"kind": "fan", "a": a, "b": b}, sent)
    if sent.get("near_stem") and sent.get("mix_plan"):
        hook = E.apply_mix_plan({**edl, "segments": hook, "overlays": []}, sent)["segments"]
    edl["segments"] = hook + edl["segments"]
    duration = E.compute_metrics(E.parse(edl))["duration_s"]
    for o in edl["overlays"]:
        if o["type"] == "logo":
            o["end_s"] = duration
    shown = min(duration, CAPTION_MAX_S, max((b - a) / FPS, len(caption["text"]) / READ_CHARS_PER_S))
    edl["overlays"].append({"type": "text", "text": caption["text"], "start_s": 0, "end_s": round(shown, 3), "position": "top"})
    return edl


# ------------------------------------------------------------------ all together
def plan(clip: str | Path, sync: dict, sent: dict, pow_res: dict, metadata: dict, params: dict | None = None) -> dict:
    """Choose the moment, cut the hook, write the caption. Returns the HOOK result including the EDL.
    params: ECHO's edit settings (glow/style_params.py; None = version 0); HOOK reads hook_order."""
    clip = Path(clip)
    pow_edl = pow_res["_edl"]
    order = style_params.check(params)["hook_order"]
    peak, span, skipped = choose_moment(by_preferred_kind(sent, sync, pow_res, order), pow_res)
    res: dict = {"agent": "HOOK", "clip": show_path(clip), "skipped": skipped}
    if peak is None:
        res.update({"hook": None, "note": "no moment can open the clip: POW's edit is kept as it is", "_edl": pow_edl})
        return res
    beats = pow_res.get("beats_in_window", [])
    beat_s = (beats[1] - beats[0]) if len(beats) > 1 else 0.4
    drops = [d["t"] for d in pow_res.get("music", {}).get("drops", [])]
    kind = kind_of(peak, sync, drops, beat_s)
    caption = write_caption(kind, facts_for(sync, metadata), clip.name)
    reason = f"HOOK: the strongest moment first ({WORDS[kind]}), then the story from the start"
    if order:
        reason = (f"HOOK: {WORDS[kind]} first (ECHO's order: {', '.join(WORDS[k] for k in order)}), "
                  "then the story from the start")
    edl = apply_hook(pow_edl, span, sent, caption, reason)
    text = next(o for o in edl["overlays"] if o["type"] == "text")
    first_heard_s = max(float(peak["t"]), round(span[0] / FPS, 6))
    res.update({
        "moment": {**_brief(peak), "strength": peak.get("strength"), "kind": kind},
        "hook": {"in_s": round(span[0] / FPS, 3), "out_s": round(span[1] / FPS, 3), "seconds": round((span[1] - span[0]) / FPS, 3),
                 "beats": round((span[1] - span[0]) / (beat_s * FPS))},
        "caption": {**caption, "start_s": text["start_s"], "end_s": text["end_s"]},
        "time_to_peak_s": {"before": time_of(pow_edl, first_heard_s), "after": time_of(edl, first_heard_s)},
        "_edl": edl,
    })
    return res


def _metadata(path: Path | None) -> dict:
    p = path or ROOT / "footage" / "metadata.json"
    return json.loads(p.read_text()) if p.exists() else {}


def run(clip_path: str | Path, sync: dict | None = None, sent: dict | None = None, pow_res: dict | None = None,
        run_dir: str | Path | None = None, metadata_path: str | Path | None = None, params: dict | None = None) -> dict:
    """Entry point for the GLOW orchestrator (runs SYNC, SENT, POW first if not given). Writes hook.json, hook.edl.json.
    params: ECHO's edit settings (None = version 0), also passed to POW when it runs here."""
    from glow.agents import sent as SENT
    from glow.agents import sync as SYNC

    clip = Path(clip_path)
    run_dir = Path(run_dir) if run_dir else ROOT / "runs" / f"hook_{clip.stem}_{datetime.now():%Y%m%d-%H%M%S}"
    run_dir.mkdir(parents=True, exist_ok=True)
    if sync is None:
        sync = SYNC.run(clip, run_dir=run_dir, plot=False)
    if sent is None:
        sent = SENT.run(clip, sync=sync, run_dir=run_dir, plot=False)
    if pow_res is None:
        pow_res = POW.run(clip, sync=sync, sent=sent, run_dir=run_dir, plot=False, params=params)
    t0 = time.perf_counter()
    res = plan(clip, sync, sent, pow_res, _metadata(Path(metadata_path) if metadata_path else None), params)
    edl = res["_edl"]
    edl_path = run_dir / "hook.edl.json"
    edl_path.write_text(json.dumps(edl, indent=2, ensure_ascii=False) + "\n")
    res.update({"metrics": E.compute_metrics(E.parse(edl)), "problems": E.validate(edl), "edl": show_path(edl_path),
                "seconds": round(time.perf_counter() - t0, 2)})
    (run_dir / "hook.json").write_text(json.dumps({k: v for k, v in res.items() if not k.startswith("_")},
                                                  indent=2, ensure_ascii=False) + "\n")
    res["_run_dir"] = str(run_dir)
    return res


def summary(res: dict) -> str:
    if not res.get("hook"):
        return f"HOOK: none ({res.get('note', '')})"
    m, h, c, ttp = res["moment"], res["hook"], res["caption"], res["time_to_peak_s"]
    return (f"HOOK: {WORDS[m['kind']]} first ({h['seconds']:.1f} s): \"{c['text']}\"; "
            f"the moment now at {ttp['after']:.1f} s (was {ttp['before']:.1f} s)")


def main() -> None:
    p = argparse.ArgumentParser(description="HOOK: the strongest moment first, with a caption (runs SYNC, SENT, POW first).")
    p.add_argument("clip")
    p.add_argument("--run", help="run directory (default runs/hook_<clip>_<time>)")
    args = p.parse_args()
    res = run(args.clip, run_dir=args.run)
    print(summary(res))
    for s in res.get("skipped", []):
        print(f"  skipped {s['type']} at {s['t']:.2f} s: {s['why']}")
    if res["problems"]:
        print("EDL problems:\n  - " + "\n  - ".join(res["problems"]))
    print(f"wrote {show_path(Path(res['_run_dir']) / 'hook.json')}, hook.edl.json")


if __name__ == "__main__":
    main()
