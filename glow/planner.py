"""GLOW's planning step (CLAUDE.md §5, milestone 6): Claude plans the edit from what the agents measured, inside the
rules, and GLOW keeps the rule-based plan whenever anything goes wrong. The demo can never break because of the LLM.

1. facts(): a compact summary of SYNC, SENT, POW (or CREW / CHOIR) and HOOK. Numbers and labels only, never audio,
   video or faces; rounded and with sorted keys, so the same run always sends the same facts.
2. plan(): sends Claude the fixed part first (the tool, CLAUDE.md §4 and §6, the style guide: cached), then the facts
   and HOOK's rule-based EDL. Claude answers by calling one tool, submit_edl: the clip's segments and overlays, plus
   2-4 reasons in Romanian for the fan ("De ce așa").
3. check(): the answer is checked like any EDL (glow.edl.validate()), plus the rules POW and HOOK keep (official
   cameras only over an unusable picture or for 2 beats at a drop, slow motion only where SENT suggests it, no
   boost over nearby talking, each moment of the sound at most twice, one caption on screen long enough to read, no
   fan picture where LOOK found it unusable) and the fan-facing text (caption and reasons: HOOK's limits, no name,
   number or claim the facts do not give). The problems go back to Claude: 3 tries in total.
4. The rule-based EDL is used instead when there is no API key (no call is made), Claude refuses or runs out of
   tokens, there is no answer within timeout_s (GLOW_PLAN_TIMEOUT_S, default 30 s), the API fails, the 3rd answer is
   still not valid, or anything in this step fails. why_rules says which. The orchestrator also falls back when
   Claude's edit does not render or fails glow.verify (keep_rules(), "verify_failed").

Claude cannot change the sources (files, cameras, offsets), the soundtrack, the output format or the logo: they are
copied from the rule-based plan, and GLOW writes each segment's layout and reason itself. So it can only rearrange
footage that exists and change gains within the rules (CLAUDE.md §4.3). Sources are sent as neutral aliases (fan:1,
official:drone), never file names or paths. Everything sent and received is in runs/<run_id>/planner.json, never the
key or any header. After a Claude plan, hook.json describes the final opening and caption (HOOK's own result is kept
in hook.rules.json), so the clip list, ECHO and the poster describe the edit that is rendered.
"""
from __future__ import annotations

import copy
import functools
import hashlib
import json
import math
import os
import re
import threading
import time
import unicodedata
from pathlib import Path

from glow import edl as E
from glow import fonts
from glow.agents import hook as HOOK
from glow.agents import pow as POW
from glow.media import FFmpegError, probe

ROOT = Path(__file__).resolve().parent.parent
MODEL = "claude-opus-5-5"
EFFORT = "medium"            # Claude Opus 5.5's default, set explicitly; measure "high" before raising it
MAX_TOKENS = 16000           # a non-streaming request stays well under the SDK's HTTP time limits
MAX_TRIES = 3                # the first answer and at most 2 fixes
TIMEOUT_S = 30.0             # the whole step, every try included (US-21; 30 s since the real-API runs); GLOW_PLAN_TIMEOUT_S overrides it
FALLBACK_BETA = "server-side-fallback-2026-07-01"   # a refused request is retried server-side on the recommended model
TOOL = "submit_edl"
STRICT = True                # the tool's input is checked against its schema by the API, and again here
FRAME = ("version", "purpose", "output", "sources", "audio")   # copied from the rule-based plan, never taken from Claude
REASONS = (2, 4)
REASON_MAX_CHARS = 140
GLOW_FILLS = ("layout", "reason")   # GLOW writes these in every segment: the layout by camera role, a reason from the checks
TOL_S = 0.05                 # rounding the checks forgive (the rule plans round to the frame and to 6 decimals)
FALLBACK_REASONS = ["GLOW a montat clipul după regulile festivalului.", "Nu am adăugat niciun sunet."]
# USD per million tokens for claude-opus-5-5 (claude-api reference, 2026-11): input, output, 5-minute cache write, cache
# read. An estimate (cost_is_estimate): a server-side fallback attempt bills at its own model's rates.
PRICES = {"input_tokens": 4.0, "output_tokens": 20.0, "cache_creation_input_tokens": 5.0, "cache_read_input_tokens": 0.20}
WHY = {"no_key": "no API key", "refusal": "Claude refused", "max_tokens": "Claude ran out of tokens",
       "timeout": "no answer in time", "api_error": "API error", "invalid": f"still not valid after {MAX_TRIES} tries",
       "error": "planner error", "verify_failed": "Claude's edit failed glow.verify"}
KIND_RO = {"scream_drop": "țipătul tău de la drop", "scream": "țipătul tău", "singing_chorus": "refrenul cântat de tine",
           "singing": "momentul în care cânți", "cheering": "lumea care urlă în jurul tău"}
ROLE_RO = {"close": "camera de pe scenă", "wide": "drona", "crowd": "camera din spatele artistului"}
FLOW = {"POW": "one fan clip", "CREW": "friends' clips of the same moment (CREW)",
        "CHOIR": "many phones at the same part of a song (CHOIR)"}


class _Deadline(Exception):
    """The step's time is up."""


# ------------------------------------------------------------------ 1. the facts
def facts(sync: dict, sent: dict, plan_res: dict, hook: dict, metadata: dict | str | Path | None = None) -> dict:
    """What Claude gets to know about the clip. Times are seconds inside the soundtrack fan file unless the key says
    _master (the concert's timeline). plan_res: POW's result, or CREW's / CHOIR's (their POW-like part is what they
    hand HOOK). metadata: the event's metadata, or its path (None: footage/metadata.json, as the agents read it)."""
    meta = metadata if isinstance(metadata, dict) else _metadata(metadata)
    edl = hook.get("_edl") or {}
    shape = plan_res.get("_hook_input") or plan_res
    music = {**(plan_res.get("music") or {}), **(shape.get("music") or {})}
    ok = sync.get("status") == "ok"
    off = sync.get("master_offset_s") or 0.0
    allowed = HOOK.facts_for(sync, meta)
    known = {s.get(k) for s in meta.get("sets", []) for k in ("artist", "song")} | {sync.get("artist"), sync.get("song")}
    beats = shape.get("beats_in_window") or []
    gaps = sorted(b - a for a, b in zip(beats, beats[1:], strict=False))
    unusable = (shape.get("look") or {}).get("unusable", [])
    sources = _sources(edl, meta)
    for key, src in sources.items():          # where each phone's picture may be shown (CREW / CHOIR: several phones)
        if src["kind"] == "fan":
            src.update({"unusable": unusable} if key == (edl.get("audio") or {}).get("source") else
                       {"shown_by_rules": _spans(edl, key)})
    out = {
        "flow": FLOW.get(plan_res.get("agent"), FLOW["POW"]),
        "event": {k: meta.get(k) for k in ("event", "festival", "place")},
        "soundtrack": (edl.get("audio") or {}).get("source"),
        "sources": sources,
        "sync": {"status": sync.get("status"), "master_offset_s": sync.get("master_offset_s"),
                 "confidence": sync.get("confidence"),
                 **({"artist": sync.get("artist"), "song": sync.get("song"), "section": sync.get("section"),
                     "sections": [{"name": s["name"], "from_s": s["from_s"] - off, "to_s": s["to_s"] - off}
                                  for s in sync.get("sections") or []]} if ok else {})},
        "emotion": {"peaks": [_pick(p, "type", "t", "end", "strength") for p in (sent.get("peaks") or [])[:8]],
                    "events": [_pick(e, "type", "start", "end", "score") for e in (sent.get("events") or [])[:24]],
                    "near_sound_plan": [_pick(m, "start", "end", "near_gain_db", "reason") for m in sent.get("mix_plan") or []],
                    "slow_motion": sent.get("speed_plan") or [], "noisy_recording": sent.get("noisy"),
                    "clip_seconds": sent.get("duration")},
        "music": {"bpm": music.get("bpm"), "drops": [_pick(d, "t", "t_master", "rise_db") for d in music.get("drops") or []],
                  "beats": {"first_s": beats[0], "every_s": gaps[len(gaps) // 2], "last_s": beats[-1], "count": len(beats),
                            "note": "a straight grid: first_s + k * every_s"} if gaps else None},
        "picture": {"unusable": unusable,
                    "shake_median_pct": (plan_res.get("look") or {}).get("shake_median_pct")},
        "window": shape.get("window"), "cut_out": plan_res.get("cut_out"), "official_ok": plan_res.get("official_ok"),
        "rule_shots": plan_res.get("shots") if plan_res.get("agent") == "POW" else None,
        "clips": [_pick(c, "key", "used", "soundtrack", "why_not") for c in plan_res.get("clips") or []] or None,
        "part": plan_res.get("part"),
        "hook": {"moment": hook.get("moment"), "span": hook.get("hook"), "caption": (hook.get("caption") or {}).get("text"),
                 "skipped": hook.get("skipped"), "time_to_peak_s": hook.get("time_to_peak_s")} if hook.get("hook") else None,
        "caption_facts": allowed,
        "names_not_allowed": sorted(n for n in known if n and n not in allowed.values()),
    }
    return _tidy(out)


def _metadata(path: str | Path | None) -> dict:
    p = Path(path) if path else ROOT / "footage" / "metadata.json"
    return json.loads(p.read_text()) if p.exists() else {}


def _sources(edl: dict, meta: dict) -> dict:
    """Every source of the rule-based plan: kind, camera role, place on the concert timeline, length, layout."""
    roles = {c.get("file"): c.get("role") for c in meta.get("cameras", [])}
    out = {}
    for key, src in (edl.get("sources") or {}).items():
        role = "fan" if src["kind"] == "fan" else roles.get(src["path"]) or "official"
        try:
            seconds = probe(str(E.resolve(src["path"])))["duration"]
        except (FFmpegError, OSError, KeyError):
            seconds = None
        out[key] = {"kind": src["kind"], "role": role, "master_offset_s": src["master_offset_s"], "seconds": seconds,
                    "sync_status": src.get("sync_status"), "layout": "fill" if role == "fan" else POW.LAYOUT.get(role)}
    return out


def _spans(edl: dict, key: str) -> list[dict]:
    """Where the rule-based plan shows `key`'s picture, in that file's seconds, merged. For a friend's phone in CREW /
    CHOIR that is all GLOW knows to be usable: their results keep LOOK only for the soundtrack phone."""
    out: list[list[float]] = []
    for a, b in sorted((s["in_s"], s["out_s"]) for s in edl.get("segments", []) if s["source"] == key):
        if out and a <= out[-1][1] + 1e-3:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [{"start": a, "end": b} for a, b in out]


def _pick(d: dict, *keys: str) -> dict:
    return {k: d.get(k) for k in keys}


def _tidy(x):
    """Floats to 3 decimals, keys sorted, empty values (None) left out: stable bytes for the cache and the tests."""
    def clean(v):
        if isinstance(v, float):
            return round(v, 3) + 0.0                              # + 0.0: no -0.0
        if isinstance(v, dict):
            return {k: clean(w) for k, w in sorted(v.items()) if w is not None}
        if isinstance(v, (list, tuple)):
            return [clean(w) for w in v]
        return v
    return clean(x)


# ------------------------------------------------------------------ 2. the fixed part: the tool and the rules
UNSUPPORTED = ("title", "default", "discriminator", "minItems", "maxItems", "minimum", "maximum", "exclusiveMinimum",
               "exclusiveMaximum", "multipleOf", "minLength", "maxLength", "pattern")


def _strict(node):
    """The EDL schema made fit for a strict tool: every object closed and every field required (Claude writes each
    value out), oneOf as anyOf, a $ref on its own, and no keyword strict mode rejects (UNSUPPORTED: titles, defaults,
    discriminators, number, string and array limits). The limits stay checked here, by glow.edl.validate()."""
    if isinstance(node, list):
        return [_strict(x) for x in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        return {"$ref": node["$ref"]}
    out = {("anyOf" if k == "oneOf" else k): _strict(v) for k, v in node.items() if k not in UNSUPPORTED}
    if "properties" in out:
        out["additionalProperties"] = False
        out["required"] = list(out["properties"])
    return out


_SCHEMA = _strict(E.EDL.model_json_schema())    # the same model as `python -m glow.edl schema`
_SEGMENT = {**_SCHEMA["$defs"]["Segment"], "properties": {k: v for k, v in _SCHEMA["$defs"]["Segment"]["properties"].items()
                                                          if k not in GLOW_FILLS}}
_SEGMENT["required"] = list(_SEGMENT["properties"])
TOOL_DEF = {
    "name": TOOL,
    "description": "Submit the edit of this fan clip: its segments in playing order and its caption, in the EDL v1 "
                   "format of the rule-based plan, and 2-4 short reasons in Romanian for the fan. The sources, the "
                   "soundtrack, the output format and the logo stay those of the rule-based plan; GLOW writes each "
                   "segment's layout and reason.",
    "strict": STRICT,
    "input_schema": {
        "type": "object",
        "properties": {
            "segments": {"type": "array", "items": {"$ref": "#/$defs/Segment"}, "description": "the clip, in playing order"},
            "overlays": {"type": "array", "items": {"$ref": "#/$defs/TextOverlay"},
                         "description": "exactly one caption (GLOW adds the festival logo)"},
            "reasons": {"type": "array", "items": {"type": "string"},
                        "description": "2-4 short sentences in Romanian for the fan, one decision each (\"De ce așa\")"},
        },
        "required": ["segments", "overlays", "reasons"],
        "additionalProperties": False,
        "$defs": {"Segment": _SEGMENT, "SegmentAudio": _SCHEMA["$defs"]["SegmentAudio"],
                  "TextOverlay": _SCHEMA["$defs"]["TextOverlay"]},
    },
}

_EXAMPLES = "\n".join(f"- {t}" for kind in HOOK.TEMPLATES.values() for t, _ in kind)
# a scale shot starts from 2 beats before a drop to POW's latest start (its 2-beat hold, pushed back up to a bar or two)
_DROP_BEATS = (2, POW.DROP_HOLD_BEATS + POW.SCALE_SHIFT_MAX_BEATS)
RULES = f"""You are GLOW, the editor of fan clips for two festivals in Costinești, Romania: Beach, Please! and NIBIRU. \
A fan filmed part of a concert on their phone. GLOW's agents measured the clip: SYNC (where it sits in the concert, \
artist, song, section), SENT (the fan's emotion: screams, singing, cheering, talking, and a plan for the sound near \
the phone), POW (beats, drops, where the fan's picture is unusable, which official camera goes where) and HOOK (the \
opening moment and a caption). They made a rule-based edit. You get their facts and that edit, never the video or the \
sound: work only from the facts. Make the clip a fan most wants to post and the festival wants to repost (more posts, \
views and shares), without breaking any rule below.

How to answer: call the {TOOL} tool exactly once. Do not answer in plain text. If the rule-based edit is already \
right, submit it unchanged. Either way the reasons describe the edit itself to the fan, who never sees the rule-based \
plan: never compare it with that plan ("neschimbat", "propus", "automat") and never call it the best ("cel mai bun").

The product principles (all binding):
1. Emotion first. People share feelings, not footage: build the clip around the fan's emotional peaks (SENT's peaks: \
screaming at the drop, singing the chorus, cheering with friends).
2. Authenticity. The fan's own footage is the spine of the clip: at least {E.MIN_FAN_POV:.0%} of its length (60-70% \
or more). Official cameras only (a) where the fan's picture is unusable (dark, blocked, too shaky) or (b) at a big \
moment such as the drop, to show scale for at most 2 beats, then back to the fan.
3. Nothing is faked. Only rearrange footage that exists and raise or lower sounds that were recorded. Never invent a \
moment, a sound, a reaction or a fact.
4. Privacy. No face recognition. Never security or CCTV cameras: only the sources listed in the facts.
5. Honesty. The caption names the artist and the song only when SYNC's status is ok (they are then in caption_facts).

The sources have neutral names: fan:1 is the fan whose sound is the soundtrack, fan:2, fan:3... are the other phones \
(in CREW the fan's friends; in CHOIR other people in the crowd, never called friends), official:stage (role close), official:drone (wide) and official:crowd (behind the artist) are cameras.

The EDL rules (GLOW checks each one and sends you its problems):
- Segments play one after another. Each uses a key of the facts' sources; in_s and out_s are seconds inside that \
source's own file. Times in the facts are seconds inside the soundtrack fan file (t). For any other source, \
in_s = t + (soundtrack's master_offset_s) - (that source's master_offset_s). A segment must end before its file does \
(the source's seconds).
- The soundtrack is always the fan's own recording of the same concert moment as the picture: the renderer plays it \
under every segment by itself. So every moment you use must lie inside the fan's recording, and each moment of it \
plays at most twice (the hook first, then again in its place).
- Fan footage is at least {E.MIN_FAN_POV:.0%} of the clip; the clip lasts at most output.max_duration_s.
- Every segment lasts at least {E.MIN_SEGMENT_S} s in the clip (length = (out_s - in_s) / speed). speed \
{E.SPEED_RANGE[0]}-{E.SPEED_RANGE[1]}: picture only (0.5 = slow motion), the sound stays real time. speed is 1 \
except inside SENT's slow_motion (from at most a beat before its start), at SENT's speed.
- An official camera only (a) over picture.unusable, rounded out to whole beats, or (b) as a scale shot of at most \
{POW.SCALE_SHOT_BEATS} beats starting between {_DROP_BEATS[0]} beats before and {_DROP_BEATS[1]} beats after a drop.
- Another phone (a fan source that is not fan:1) only inside its shown_by_rules: GLOW has not checked its picture \
anywhere else. fan:1's picture never inside its unusable stretches.
- CHOIR is one clip from many phones: show at least as many different phones as the rule-based montage.
- audio.gain_db ({E.GAIN_RANGE_DB[0]:g} to +{E.GAIN_RANGE_DB[1]:g} dB) changes the whole fan recording under a \
segment; audio.near_gain_db ({E.NEAR_GAIN_RANGE_DB[0]:g} to +{E.NEAR_GAIN_RANGE_DB[1]:g} dB) only the sound near the \
phone (the fan's voice up, nearby talking down). Follow SENT's near_sound_plan unless you have a reason; where it \
lowers nearby talking, never a higher near_gain_db than SENT's and no gain_db above 0 (strangers, maybe minors). \
Nothing can raise the concert or add any sound.
- If SYNC's status is not ok, use only the fan's own footage.
- You write source, in_s, out_s, speed and audio. GLOW writes each segment's layout (by the camera's role) and its \
reason, and adds the festival logo. You cannot add sources or change files, offsets, the soundtrack or the output \
format: they stay those of the rule-based plan.

Style (the guide follows in full): the hook first, the strongest usable peak in the first 1-2 s, from a beat, whole \
beats; then the story in concert order; cut on the beats; hold 3-6 s on a real emotional moment; close to wide at a \
drop for at most 2 beats, then back to the fan; leave dull or talky stretches out of the start and the end.

The caption (exactly one text overlay, position top, from 0 s):
- Romanian, sentence case, "POV: ..." or "... moment"; it names the feeling, not the event.
- Only caption_facts (festival, place, and the artist and song only when SYNC is ok) and the kind of moment SENT \
measured. No other names (never names_not_allowed, no capitalised word but those of caption_facts or a sentence's \
first), no numbers the facts do not give, no crowd sizes, superlatives or claims ("tot Costineștiul", "mii de \
oameni", "cel mai tare"; in CHOIR too: never "toată lumea" or "tot publicul", only "alți oameni din public").
- At most {E.MAX_TEXT_CHARS} characters and {HOOK.CAPTION_MAX_LINES} lines on screen (about 25 characters a line), \
only letters, digits and plain punctuation the caption font draws (Romanian letters and „” included, no emoji).
- end_s: on screen long enough to read ({HOOK.READ_CHARS_PER_S:g} characters a second) and at most \
{HOOK.CAPTION_MAX_S:g} s (both within the clip).
HOOK's caption templates, for the tone (not a list to copy):
{_EXAMPLES}

The reasons: {REASONS[0]}-{REASONS[1]} short sentences in Romanian for the fan ("De ce așa"), one decision each, in \
plain words (no EDL, segment or dB), under the caption's rules for names, numbers and claims. For example: "Deschid \
cu țipătul tău de la drop." or "Drona la al doilea drop, ca să se vadă mulțimea.\""""


def _style() -> str:
    p = ROOT / "style" / "beachplease_style.md"
    return "The festival's editing style guide (style/beachplease_style.md):\n\n" + (p.read_text() if p.exists() else "")


SYSTEM = [{"type": "text", "text": RULES},
          {"type": "text", "text": _style(), "cache_control": {"type": "ephemeral"}}]   # tool + rules + guide: cached
PROMPT_SHA = hashlib.sha256(json.dumps([TOOL_DEF, SYSTEM], sort_keys=True).encode()).hexdigest()[:12]


# ------------------------------------------------------------------ 3. the check
def check(answer: dict, rule_edl: dict, facts: dict) -> tuple[dict, list[str], list[str]]:
    """Claude's answer as a full EDL (its frame and logo copied from the rule-based plan, its source aliases mapped
    back, each segment's layout and reason written by GLOW), its reasons, and every problem in plain words: the
    validator's first, then the caption's, the picture's, the edit rules' and the reasons'."""
    answer = answer if isinstance(answer, dict) else {}
    back = {v: k for k, v in aliases(rule_edl, facts).items()}
    sources = facts.get("sources") or {}
    segments = [{**s, "source": back.get(s.get("source"), s.get("source")), "reason": "GLOW plan (Claude)",
                 "layout": (sources.get(back.get(s.get("source"), s.get("source"))) or {}).get("layout") or "fill"}
                if isinstance(s, dict) else s for s in answer.get("segments") or []]
    texts = [o for o in answer.get("overlays") or [] if not (isinstance(o, dict) and o.get("type") == "logo")]
    edl = {**copy.deepcopy({k: rule_edl[k] for k in FRAME if k in rule_edl}), "segments": segments, "overlays": texts}
    reasons = [r.strip() for r in answer.get("reasons") or [] if isinstance(r, str) and r.strip()]
    duration = _duration(edl)
    if duration is not None:                 # the rule plan's logo, stretched to this clip (Claude never writes it)
        edl["overlays"] = [{**o, "end_s": duration} for o in rule_edl.get("overlays", []) if o["type"] == "logo"] + texts
    try:
        problems = E.validate(edl)
    except Exception as e:                                         # e.g. speed 0: the metrics divide by it
        problems = [f"the edit could not be checked ({type(e).__name__}: {e}); every speed must be above 0"]
    checks = [lambda: caption_problems(edl, facts)]
    if duration is not None:
        checks += [lambda: picture_problems(edl, facts), lambda: edit_problems(edl, facts)]
        checks += [lambda: choir_problems(edl, rule_edl, facts)]
    checks += [lambda: [p for k, r in enumerate(reasons, 1) for p in text_problems(f"reason {k}", r, facts, edl)]]
    for more in checks:
        try:
            problems += more()
        except Exception:
            if not problems:              # on an edit the validator passed, a crash here is GLOW's bug: keep the rules
                raise
    if not REASONS[0] <= len(reasons) <= REASONS[1] or any(len(r) > REASON_MAX_CHARS for r in reasons):
        problems.append(f"reasons: give {REASONS[0]} to {REASONS[1]} short reasons in Romanian, each under "
                        f"{REASON_MAX_CHARS} characters")
    if duration is not None:
        for i, seg in enumerate(segments):
            seg["reason"] = _label(i, seg, edl, sources)
    return edl, reasons, problems


def choir_problems(edl: dict, rule_edl: dict, facts: dict) -> list[str]:
    """CHOIR is one clip from many phones (its demo moment): at least as many different phones as the rule montage."""
    if facts.get("flow") != FLOW["CHOIR"]:
        return []

    def phones(e: dict) -> set:
        return {s["source"] for s in e["segments"] if (e["sources"].get(s["source"]) or {}).get("kind") == "fan"}
    need, got = len(phones(rule_edl)), len(phones(edl))
    return [] if got >= need else [f"CHOIR is one clip from many phones: show at least {need} different phones, as the "
                                   f"rule-based montage does (you show {got})"]


def _duration(edl: dict) -> float | None:
    """The clip's length, or None if the segments do not parse (the validator says why)."""
    try:
        return E.compute_metrics(E.parse({**edl, "overlays": []}))["duration_s"]
    except Exception:
        return None


def _label(i: int, seg: dict, edl: dict, sources: dict) -> str:
    """A segment's reason for the edit report, from what the checks made sure of (Claude does not write it)."""
    src = sources.get(seg["source"]) or {}
    if src.get("kind") == "official":
        what = f"{POW.ROLE_WORDS.get(src.get('role'), 'official camera')}, same moment (a drop or an unusable fan picture)"
    elif seg["source"] != edl["audio"]["source"]:
        what = "a friend's angle, where the rule plan showed it"
    elif seg.get("speed", 1.0) != 1.0:
        what = f"slow motion ({seg['speed']}x) where SENT suggested it; the sound stays real time"
    else:
        what = "the opening" if i == 0 else "the fan's own view"
    return f"GLOW plan (Claude): {what}"


def caption_problems(edl: dict, facts: dict) -> list[str]:
    """The caption: exactly one text overlay (none only if HOOK wrote none), at the top from 0 s, on screen long
    enough to read and at most HOOK.CAPTION_MAX_S; HOOK's limits (<= 3 lines, every character drawable; the
    validator counts the characters); and text_problems()."""
    texts = [(j, o) for j, o in enumerate(edl["overlays"], 1) if o.get("type") == "text"]
    need = 1 if (facts.get("hook") or {}).get("caption") else 0
    problems = [] if need <= len(texts) <= 1 else [f"overlays: give {'exactly' if need else 'at most'} one caption "
                                                   f"(you gave {len(texts)}); GLOW adds the festival logo"]
    duration = _duration(edl)
    for j, o in texts:
        text = o["text"]
        lines = HOOK.caption_lines(text, edl["output"]["width"])
        if lines > HOOK.CAPTION_MAX_LINES:
            problems.append(f"overlay {j}: the caption takes {lines} lines on screen; at most {HOOK.CAPTION_MAX_LINES}")
        missing = fonts.missing_glyphs(fonts.bold(), text) + undrawable(text)
        if missing:
            problems.append(f"overlay {j}: the caption font cannot draw {''.join(sorted(set(missing)))!r}; use letters, "
                            "digits and plain punctuation")
        if o.get("position") != "top" or abs(o.get("start_s", 0)) > 1e-6:
            problems.append(f"overlay {j}: the caption is at the top (position top) from 0 s")
        lo, hi = min(len(text) / HOOK.READ_CHARS_PER_S, HOOK.CAPTION_MAX_S), HOOK.CAPTION_MAX_S
        if duration is not None:
            lo, hi = min(lo, duration), min(hi, duration)
        if not lo - TOL_S <= o.get("end_s", 0) <= hi + TOL_S:
            problems.append(f"overlay {j}: end_s {o.get('end_s')}: the caption stays {lo:.2f}-{hi:.2f} s "
                            f"({HOOK.READ_CHARS_PER_S:g} characters a second to read it, at most {HOOK.CAPTION_MAX_S:g} s)")
        problems += text_problems(f"overlay {j}: the caption", text, facts, edl)
    return problems


# crowd sizes, superlatives and "the whole X", on _norm() text ("cel mai puternic" stays: SENT measures the strongest)
CLAIMS = re.compile(r"\b(?:tot|toata|toti|toate)\s+(?:costinestiul|festivalul|publicul|multimea|plaja|lumea|romania|orasul)\b"
                    r"|\bce(?:l|a|i|le)\s+mai\s+(?!puternic)\w+|\b(?:zeci|sute|mii|milio\w*|miliard\w*)\b|\b\w+zeci\b|\bo mie\b")
ALWAYS_OK = {"pov", "glow", "tiktok"}      # capitalised words any caption or reason may use


def text_problems(where: str, text: str, facts: dict, edl: dict | None = None) -> list[str]:
    """Fan-facing text (the caption, each reason): no name the facts do not give (names_not_allowed, with or
    without diacritics, ş or ș; no capitalised word but those of caption_facts or a sentence's first), no number but
    those the facts give or this edit measures, no crowd size or superlative."""
    unsure = (facts.get("sync") or {}).get("status") != "ok"
    why = " (SYNC is not sure where this clip sits in the concert)" if unsure else ""
    named = [n for n in facts.get("names_not_allowed") or [] if _named(n, text)]
    problems = [f"{where} names {n!r}, which is not in caption_facts{why}" for n in named]
    allowed = ALWAYS_OK | {_norm(w) for v in (facts.get("caption_facts") or {}).values() for w in re.findall(r"\w+", str(v))}
    allowed |= {_norm(w) for n in named for w in re.findall(r"\w+", n)}          # already said above
    other = list(dict.fromkeys(w for w in _capitalised(text) if _norm(w) not in allowed))
    if other:
        problems.append(f"{where} names {', '.join(other)}: only the names in caption_facts{why}")
    numbers = sorted(set(re.findall(r"\d+", text)) - _numbers(facts, edl))
    if numbers:
        problems.append(f"{where} says {', '.join(numbers)}, which is not in the facts: GLOW never invents")
    if facts.get("flow") == FLOW["CHOIR"] and re.search(r"\bprieten", _norm(text)):
        problems.append(f"{where} calls the other phones friends: in CHOIR they are other people in the crowd")
    claim = CLAIMS.search(_norm(text))
    if claim:
        problems.append(f"{where} claims {claim.group()!r}: no crowd size, superlative or claim the facts do not give")
    return problems


def _norm(text: str) -> str:
    """Diacritics off (ş with a cedilla and ș with a comma both become s), case folded."""
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)).casefold()


def _named(name: str, text: str) -> bool:
    """Is `name` in `text`, diacritics and case aside? A one-word name only when capitalised in the text (another set's
    song "Vara" is not "vara asta")."""
    parts = [_norm(c) for c in text]
    plain, at = "".join(parts), [i for i, p in enumerate(parts) for _ in p]
    words = _norm(name).split()
    pattern = r"(?<!\w)" + r"\s+".join(map(re.escape, words)) + r"(?!\w)"
    return bool(words) and any(len(words) > 1 or text[at[m.start()]].isupper() for m in re.finditer(pattern, plain))


def _capitalised(text: str) -> list[str]:
    """Capitalised words that do not start a sentence (the text's first word, or after . ! ? :)."""
    return [m.group() for m in re.finditer(r"\w+", text)
            if m.group()[0].isupper() and text[:m.start()].rstrip()[-1:] not in ("", ".", "!", "?", ":")]


def _numbers(facts: dict, edl: dict | None) -> set[str]:
    """The numbers fan-facing text may say: those in caption_facts and the event's names, small counts the facts give
    (drops, phones) and this edit's measured shares (rule_reasons() says them)."""
    given = " ".join(str(v) for d in (facts.get("caption_facts"), facts.get("event")) for v in (d or {}).values() if v)
    fans = sum(s.get("kind") == "fan" for s in (facts.get("sources") or {}).values())
    out = set(re.findall(r"\d+", given)) | {str(k) for k in range(1, max(len((facts.get("music") or {}).get("drops") or []), fans, 1) + 1)}
    try:
        out |= {str(round(100 * x)) for x in _shares(edl)}
    except Exception:                                   # no edit, or segments that do not parse: no shares to say
        pass
    return out


def _shares(edl: dict) -> tuple[float, float]:
    """(all fans' footage, the soundtrack fan's own footage) as shares of the clip."""
    e = E.parse(edl)
    frames = [(E.segment_frames(s, e.output.fps), s.source) for s in e.segments]
    own = sum(f for f, src in frames if src == e.audio.source) / (sum(f for f, _ in frames) or 1)
    return E.compute_metrics(e)["fan_pov_ratio"], round(own, 3)


def picture_problems(edl: dict, facts: dict, tolerance_s: float = 0.1) -> list[str]:
    """No shot of the soundtrack fan's picture where LOOK found it unusable (blocked, dark, too shaky): the rules cover
    those with the stage camera or leave them out. A friend's phone (CREW, CHOIR) only where the rule plan showed it
    (its shown_by_rules): GLOW has no LOOK result for the rest of that file."""
    bad = (facts.get("picture") or {}).get("unusable") or []
    sources = facts.get("sources") or {}
    problems = []
    for i, s in enumerate(edl["segments"], 1):
        if s["source"] == edl["audio"]["source"]:
            for u in bad:
                if min(s["out_s"], u["end"]) - max(s["in_s"], u["start"]) > tolerance_s:
                    problems.append(f"segment {i} shows the fan's picture at {u['start']}-{u['end']} s, where it is "
                                    f"unusable ({u.get('reason', 'unusable')}): use another source there or leave it out")
        elif "shown_by_rules" in (sources.get(s["source"]) or {}):
            ok = sources[s["source"]]["shown_by_rules"]
            seen = sum(max(0.0, min(s["out_s"], o["end"]) - max(s["in_s"], o["start"])) for o in ok)
            if s["out_s"] - s["in_s"] - seen > tolerance_s:
                problems.append(f"segment {i} shows a friend's phone at {s['in_s']}-{s['out_s']} s of its file: only "
                                f"inside its shown_by_rules ({', '.join(f'{o['start']}-{o['end']}' for o in ok)} s)")
    return problems


def edit_problems(edl: dict, facts: dict) -> list[str]:
    """The rules POW and HOOK keep, on the soundtrack's timeline: official cameras only over an unusable picture
    (rounded out to whole beats) or as a scale shot of at most 2 beats at a drop; speed 1 except in SENT's slow motion,
    at its speed; no boost where SENT lowers nearby talking; each moment of the sound at most twice (the hook, then
    in its place)."""
    e = E.parse(edl)
    music, emotion = facts.get("music") or {}, facts.get("emotion") or {}
    beat = (music.get("beats") or {}).get("every_s") or 0.5
    drops = [d["t"] for d in music.get("drops") or [] if d.get("t") is not None]
    bad = [(u["start"], u["end"]) for u in (facts.get("picture") or {}).get("unusable") or []]
    talk = [m for m in emotion.get("near_sound_plan") or [] if m.get("near_gain_db", 0) < 0] if edl["audio"].get("near_stem") else []
    problems, spans, shots = [], [], []
    for i, s in enumerate(e.segments, 1):
        a = E.fan_audio_start(e, s)
        b = a + E.segment_frames(s, e.output.fps) / e.output.fps          # the sound runs in real time
        spans.append((a, b))
        if s.speed != 1 and not any(sp["start"] - beat - TOL_S <= a and a + s.out_s - s.in_s <= sp["end"] + TOL_S
                                    and abs(s.speed - sp["speed"]) < 0.01 for sp in emotion.get("slow_motion") or []):
            problems.append(f"segment {i}: speed {s.speed}: only inside SENT's slow_motion and at its speed; elsewhere 1")
        for m in talk:
            if min(b, m["end"]) - max(a, m["start"]) > E.MIN_SEGMENT_S and (s.audio.near_gain_db > m["near_gain_db"] + 0.01
                                                                            or s.audio.gain_db > 0):
                problems.append(f"segment {i}: SENT heard people talking near the phone at {m['start']}-{m['end']} s: "
                                f"near_gain_db at most {m['near_gain_db']} and gain_db at most 0 there")
        if e.sources[s.source].kind == "official":
            if shots and shots[-1][0] == i - 1 and E.picture_runs_on(e.segments[i - 2], s):
                shots[-1] = (i, shots[-1][1], shots[-1][2], b)            # the same shot, split where a gain changes
            else:
                shots.append((i, i, a, b))
    zones = []                                # unusable stretches rounded out to whole beats, merged as POW merges
    for u0, u1 in sorted(bad):
        z0, z1 = u0 - beat - E.MIN_SEGMENT_S, u1 + beat + E.MIN_SEGMENT_S
        if zones and z0 - zones[-1][1] < POW.MIN_FAN_BETWEEN_BEATS * beat:
            zones[-1][1] = max(zones[-1][1], z1)
        else:
            zones.append([z0, z1])
    for _, first, a, b in shots:
        cover = any(z0 - TOL_S <= a and b <= z1 + TOL_S for z0, z1 in zones) and any(min(b, u1) > max(a, u0) for u0, u1 in bad)
        scale = b - a <= POW.SCALE_SHOT_BEATS * beat + TOL_S and any(
            d - _DROP_BEATS[0] * beat - TOL_S <= a <= d + _DROP_BEATS[1] * beat + TOL_S for d in drops)
        if not (cover or scale):
            problems.append(f"segment {first}: an official camera at {a:.2f}-{b:.2f} s of the fan's sound: only over "
                            f"picture.unusable (whole beats) or for at most {POW.SCALE_SHOT_BEATS} beats at a drop "
                            f"({', '.join(f'{d:.2f}' for d in drops) or 'none in this clip'}), then back to the fan")
    return problems + _repeats(spans)


def _repeats(spans: list[tuple[float, float]]) -> list[str]:
    """Stretches of the fan's sound that play more than twice."""
    points = sorted({x for s in spans for x in s})
    over = [(x, y, n) for x, y in zip(points, points[1:], strict=False) if y - x > TOL_S
            for n in [sum(a < (x + y) / 2 < b for a, b in spans)] if n > 2]
    return [f"the fan's sound at {x:.2f}-{y:.2f} s plays {n} times: each moment at most twice (the hook, then in its "
            "place)" for x, y, n in over[:3]]


def undrawable(text: str) -> str:
    """Characters the caption font has no glyph for: they would show as empty boxes. glow.fonts.missing_glyphs compares
    with U+E000, which InterDisplay does draw, so with that font it finds none; this compares with U+10FFFF, a
    noncharacter that no font maps."""
    return "".join(ch for ch in text if _glyph(ch) == _glyph("\U0010FFFF"))


@functools.cache
def _glyph(ch: str) -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    im = Image.new("L", (80, 80))
    ImageDraw.Draw(im).text((10, 5), ch, font=ImageFont.truetype(str(fonts.bold()), 48), fill=255)
    return im.tobytes()


# ------------------------------------------------------------------ 4. the call and the fallback
def plan(rule_edl: dict, facts, run_dir: str | Path, timeout_s: float | None = None, client=None,
         effort: str = EFFORT) -> dict:
    """Ask Claude for the edit. Returns {"edl", "used": "llm" | "rules", "tries", "problems", "reasons", "tokens",
    "cost_usd", "cost_is_estimate", "seconds", "why_rules"} and writes planner.json in run_dir. facts: facts()'s
    dict, or a function returning it (called inside the guard: a bug there keeps the rules too). timeout_s: None for
    GLOW_PLAN_TIMEOUT_S, else TIMEOUT_S. client: an anthropic.Anthropic (tests pass a fake one); None uses GLOW's own
    (_client()), or makes no call at all when ANTHROPIC_API_KEY is not set. Never raises: on any error the rule-based
    EDL is used (why_rules "error")."""
    t0 = time.perf_counter()
    res = {"edl": rule_edl, "used": "rules", "tries": 0, "problems": [], "reasons": list(FALLBACK_REASONS),
           "tokens": dict.fromkeys(PRICES, 0), "cost_usd": 0.0, "cost_is_estimate": True, "seconds": 0.0,
           "why_rules": None, "_rules_reasons": list(FALLBACK_REASONS)}
    log: dict = {"model": MODEL, "effort": effort, "prompt_sha": PROMPT_SHA, "replies": []}
    try:
        facts = facts() if callable(facts) else facts
        log.update(facts=facts, rule_plan=_plan_part(rule_edl))
        res["reasons"] = res["_rules_reasons"] = rule_reasons(rule_edl, facts)
        log["timeout_s"] = timeout_s = _timeout(timeout_s)
        if client is None and not os.environ.get("ANTHROPIC_API_KEY"):
            res["why_rules"] = "no_key"                                # no call is made
        else:
            client = client or _client()            # the import and the client are ready before the clock starts
            _ask(client, rule_edl, facts, time.perf_counter() + timeout_s, effort, res, log)
    except Exception as e:                                             # a planner bug must not stop the clip
        res.update(edl=rule_edl, used="rules", reasons=res["_rules_reasons"], why_rules="error")
        log["error"] = f"{type(e).__name__}: {e}"
    res["seconds"] = round(time.perf_counter() - t0, 2)
    res["cost_usd"] = round(sum(res["tokens"][k] * PRICES[k] for k in PRICES) / 1e6, 4)
    if res["used"] == "llm":
        _try(res, lambda: _write_hook(res["edl"], facts, Path(run_dir)))
    final = {"final_plan": _plan_part(res["edl"])} if res["used"] == "llm" else {}
    _try(res, lambda: _write_log(run_dir, {**report(res), **log, **final}))
    return res


def keep_rules(res: dict, rule_edl: dict, run_dir: str | Path, failed: list[str]) -> dict:
    """Claude's edit did not render or failed glow.verify: the orchestrator renders the rule-based plan instead.
    Puts HOOK's own hook.json back, records why in res and planner.json ("verify_failed", the failed checks) and
    returns the rule-based EDL. Never raises."""
    res.update(edl=rule_edl, used="rules", why_rules="verify_failed", verify_failed=failed,
               reasons=res.get("_rules_reasons") or list(FALLBACK_REASONS))
    d = Path(run_dir)
    _try(res, lambda: (d / "hook.rules.json").exists() and os.replace(d / "hook.rules.json", d / "hook.json"))
    _try(res, lambda: _write_log(d, {**json.loads((d / "planner.json").read_text()), **report(res)}))
    return rule_edl


def _try(res: dict, fn) -> None:
    """Run a bookkeeping step (planner.json, hook.json) that must never fail the clip; its error goes in res."""
    try:
        fn()
    except Exception as e:
        res["log_error"] = f"{type(e).__name__}: {e}"


def _write_log(run_dir: str | Path, log: dict) -> None:
    Path(run_dir).mkdir(parents=True, exist_ok=True)
    (Path(run_dir) / "planner.json").write_text(json.dumps(log, indent=2, ensure_ascii=False) + "\n")


def _write_hook(edl: dict, facts: dict, run_dir: Path) -> None:
    """After a Claude plan, hook.json describes the final edit's opening and caption, as HOOK's own did, for its
    readers (the clip list's caption, ECHO's edit features, the poster frame, the studio when it reloads a run);
    HOOK's own result is kept in hook.rules.json. The opening's kind comes from the strongest SENT peak heard in the
    first segment (HOOK.kind_of); with no peak there, hook and moment are None and the note says so."""
    path = run_dir / "hook.json"
    if not path.exists():
        return
    rules = json.loads(path.read_text())
    e = E.parse(edl)
    a = E.fan_audio_start(e, e.segments[0])
    b = a + E.segment_frames(e.segments[0], e.output.fps) / e.output.fps
    peak = next((p for p in (facts.get("emotion") or {}).get("peaks") or [] if p["t"] < b and p["end"] > a), None)
    text = next((o for o in edl["overlays"] if o["type"] == "text"), None)
    out = {**rules, "planned_by": "GLOW plan (Claude)", "rules": "hook.rules.json", "note": None,
           "caption": {"text": text["text"], "start_s": text["start_s"], "end_s": text["end_s"], "template": None,
                       "written_by": "Claude"} if text else None}
    if peak:
        music, sync = facts.get("music") or {}, facts.get("sync") or {}
        kind = HOOK.kind_of(peak, {"status": sync.get("status"), "master_offset_s": 0.0, "sections": sync.get("sections")},
                            [d["t"] for d in music.get("drops") or []], (music.get("beats") or {}).get("every_s") or 0.4)
        out.update(moment={**peak, "kind": kind}, hook={"in_s": round(a, 3), "out_s": round(b, 3), "seconds": round(b - a, 3)},
                   time_to_peak_s={**(rules.get("time_to_peak_s") or {}), "after": round(max(0.0, peak["t"] - a), 3)})
    else:
        out.update(moment=None, hook=None, note="the opening of GLOW's plan (Claude) holds no SENT peak")
    (run_dir / "hook.rules.json").write_text(path.read_text())
    path.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n")


_CLIENT = None
_CLIENT_LOCK = threading.Lock()


def _client():
    """GLOW's one Anthropic client, built on first use and kept (one connection pool, no new TLS handshake per clip),
    rebuilt only if the key changes. max_retries=0: the planner's own loop and deadline do the retrying."""
    global _CLIENT
    with _CLIENT_LOCK:
        if _CLIENT is None or _CLIENT.api_key != os.environ.get("ANTHROPIC_API_KEY"):
            import anthropic                                           # here, not at the top: the import takes ~2.6 s

            _CLIENT = anthropic.Anthropic(max_retries=0)
        return _CLIENT


def _timeout(seconds: float | None) -> float:
    """The step's time limit: `seconds` if given, else GLOW_PLAN_TIMEOUT_S if it is a positive number, else 30 s."""
    if seconds is not None:
        return float(seconds)
    try:
        value = float(os.environ.get("GLOW_PLAN_TIMEOUT_S") or TIMEOUT_S)
    except ValueError:
        return TIMEOUT_S
    return value if 0 < value and math.isfinite(value) else TIMEOUT_S


def _ask(client, rule_edl: dict, facts: dict, deadline: float, effort: str, res: dict, log: dict) -> None:
    """The conversation with Claude, at most MAX_TRIES answers before `deadline` (time.perf_counter()); fills res
    (the EDL, used, tries, problems, reasons, tokens, why_rules) and log (every reply, the error). Sources are sent
    as aliases, and the problems sent back name no file or path."""
    import anthropic

    names = aliases(rule_edl, facts)
    log["aliases"] = names
    messages = [{"role": "user", "content": _first_message(rule_edl, facts, names)}]
    try:
        for attempt in range(1, MAX_TRIES + 1):
            left = deadline - time.perf_counter()
            if left <= 0:
                raise _Deadline
            res["tries"] = attempt
            reply = _call(client, messages, left, effort)
            entry = {"try": attempt, "stop_reason": reply.stop_reason, "model": getattr(reply, "model", None),
                     "content": [_brief(b) for b in reply.content], "usage": _count(res["tokens"], reply.usage)}
            log["replies"].append(entry)
            if reply.stop_reason in ("refusal", "max_tokens"):         # checked before the content is read
                details = getattr(reply, "stop_details", None)
                entry["stop_details"] = {k: getattr(details, k, None) for k in ("category", "explanation")} if details else None
                res["why_rules"] = reply.stop_reason
                return
            call = next((b for b in reply.content if b.type == "tool_use" and b.name == TOOL), None)
            messages.append({"role": "assistant", "content": _echo(reply.content)})
            if call is None:
                problems = [f"no {TOOL} call: answer only by calling the {TOOL} tool"]
                messages.append({"role": "user", "content": problems[0]})
            else:
                edl, reasons, problems = check(call.input, rule_edl, facts)
                if not problems:
                    res.update(edl=edl, used="llm", reasons=reasons)
                    return
                messages.append({"role": "user", "content": [{
                    "type": "tool_result", "tool_use_id": call.id, "is_error": True,
                    "content": _scrub("GLOW's checks refused this edit:\n- " + "\n- ".join(problems)
                                      + f"\nFix every problem and call {TOOL} again with the whole edit.", rule_edl, names,
                                      any_path=True)}]})
            entry["problems"] = problems
            res["problems"] += [f"try {attempt}: {p}" for p in problems]
        res["why_rules"] = "invalid"                                   # the last try was not valid either
    except (_Deadline, anthropic.APITimeoutError) as e:
        res["why_rules"] = "timeout"
        if isinstance(e, _Deadline) and e.args:
            log["abandoned"] = True        # a request was still running at the deadline: its tokens are never counted
    except anthropic.APIStatusError as e:                              # 4xx / 5xx, rate limits included
        res["why_rules"], log["error"] = "api_error", f"{type(e).__name__} {e.status_code}: {e.message}"
    except anthropic.AnthropicError as e:                              # connection errors, no credentials
        res["why_rules"], log["error"] = "api_error", f"{type(e).__name__}: {e}"


def _call(client, messages: list, seconds: float, effort: str):
    """One request, answered within `seconds` whatever happens. max_retries=0: an SDK retry would go on after the
    step gave up, billed and never counted; the planner's loop retries instead. The wait itself is bounded here too."""
    create = client.with_options(timeout=seconds, max_retries=0).beta.messages.create
    request = {"model": MODEL, "max_tokens": MAX_TOKENS, "thinking": {"type": "adaptive"},
               "output_config": {"effort": effort}, "betas": [FALLBACK_BETA], "fallbacks": "default",
               "system": SYSTEM, "tools": [TOOL_DEF], "tool_choice": {"type": "auto", "disable_parallel_tool_use": True},
               "messages": list(messages)}
    box: dict = {}

    def ask():
        try:
            box["reply"] = create(**request)
        except Exception as e:                                         # raised again below, in the caller's thread
            box["error"] = e

    worker = threading.Thread(target=ask, daemon=True)                 # daemon: an abandoned request never holds the exit
    worker.start()
    worker.join(seconds)
    if worker.is_alive():
        raise _Deadline("abandoned")
    if "error" in box:
        raise box["error"]
    return box["reply"]


def _first_message(rule_edl: dict, facts: dict, names: dict[str, str]) -> str:
    return _scrub("Facts GLOW's agents measured for this clip (JSON):\n" + _json(_alias(facts, names))
                  + "\n\nThe rule-based plan GLOW made from them, in the shape of your answer; it passes every check "
                  "(JSON):\n" + _json(_alias(_plan_part(rule_edl, answer=True), names))
                  + f"\n\nMake the best edit you can inside the rules and submit it with {TOOL}.", rule_edl, names)


def _plan_part(edl: dict, answer: bool = False) -> dict:
    """What Claude may change (segments, overlays) and how the plan measures (compute_metrics). answer: in the shape
    of Claude's answer (no layout or reason, no logo), as it is sent."""
    segments = [{"source": s["source"], "in_s": s["in_s"], "out_s": s["out_s"], "speed": s.get("speed", 1.0),
                 "audio": {"gain_db": 0.0, "near_gain_db": 0.0, **(s.get("audio") or {})}} for s in edl["segments"]]
    return {"segments": segments if answer else edl["segments"], "metrics": E.compute_metrics(E.parse(edl)),
            "overlays": [o for o in edl.get("overlays", []) if not answer or o.get("type") == "text"]}


def aliases(rule_edl: dict, facts: dict) -> dict[str, str]:
    """Neutral names for the sources in everything sent to Anthropic (an upload's file name can name the fan, even a
    minor's name and age): fan:1 is the soundtrack, then fan:2, fan:3...; official cameras by role (official:stage,
    official:drone, official:crowd)."""
    sources, out = rule_edl.get("sources") or {}, {}
    sound = (rule_edl.get("audio") or {}).get("source")
    for k in [sound] + [k for k, s in sources.items() if s.get("kind") == "fan" and k != sound]:
        if k in sources:
            out[k] = f"fan:{len(out) + 1}"
    for k in sources:
        if k not in out:
            role = ((facts.get("sources") or {}).get(k) or {}).get("role")
            name = "official:" + {"close": "stage", "wide": "drone", "crowd": "crowd"}.get(role, "camera")
            out[k] = name if name not in out.values() else f"{name}{list(out.values()).count(name) + 1}"
    return out


def _alias(x, names: dict[str, str]):
    """x with every source key (as a dict key or a string value) replaced by its alias."""
    if isinstance(x, dict):
        return {names.get(k, k): _alias(v, names) for k, v in x.items()}
    if isinstance(x, list):
        return [_alias(v, names) for v in x]
    return names.get(x, x) if isinstance(x, str) else x


def _scrub(text: str, rule_edl: dict, names: dict[str, str], any_path: bool = False) -> str:
    """Every source's path, key and file name in `text` replaced by its alias; any_path: any other path too."""
    for key, src in sorted((rule_edl.get("sources") or {}).items(), key=lambda kv: -len(str(kv[1].get("path", "")))):
        path = str(src.get("path", ""))
        for old in (str(E.resolve(path)) if path else "", path, key, Path(path).name if path else ""):
            if old:
                text = text.replace(old, names.get(key, "a source"))
    return re.sub(r"[^\s'\"(]*/[^\s'\",)]+", "a file", text) if any_path else text


def _json(x) -> str:
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _echo(content: list) -> list:
    """The assistant turn sent back unchanged (its thinking blocks included, as Claude Opus 5.5 needs them), except
    after a server-side fallback: the declined model's thinking and tool calls before the last fallback block go."""
    cut = max((i for i, b in enumerate(content) if b.type == "fallback"), default=-1)
    return [b for i, b in enumerate(content) if i > cut or b.type not in ("thinking", "redacted_thinking", "tool_use")]


def _brief(block) -> dict:
    """A reply block for planner.json: text and tool calls in full; thinking (empty by default) as its kind only."""
    kind = getattr(block, "type", None)
    if kind == "text":
        return {"type": kind, "text": block.text}
    if kind == "tool_use":
        return {"type": kind, "name": block.name, "input": block.input}
    if kind == "fallback":
        return {"type": kind, "from": getattr(getattr(block, "from_", None), "model", None),
                "to": getattr(getattr(block, "to", None), "model", None)}
    return {"type": kind}


def _count(total: dict, usage) -> dict:
    """Add one reply's tokens to the total (every attempt's, when the server fell back); returns the reply's."""
    mine = dict.fromkeys(PRICES, 0)
    for part in getattr(usage, "iterations", None) or [usage]:
        for k in PRICES:
            mine[k] += getattr(part, k, 0) or 0
    for k in PRICES:
        total[k] += mine[k]
    return mine


# ------------------------------------------------------------------ the report
def _ro_list(items: list[str]) -> str:
    """'a', 'a și b', 'a, b și c': a Romanian list, "și" once, before the last item."""
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} și {items[-1]}"


def rule_reasons(edl: dict, facts: dict) -> list[str]:
    """2-4 short reasons in Romanian for an edit the rules planned (US-21 AC5), each true of this EDL: the share is
    the soundtrack fan's own footage (or, with friends' phones, all of it and how many phones), and the sound sentence
    follows the EDL's own near gains."""
    e = E.parse(edl)
    kind = ((facts.get("hook") or {}).get("moment") or {}).get("kind")
    sources = facts.get("sources") or {}
    roles = sorted({(sources.get(s.source) or {}).get("role") for s in e.segments} & set(ROLE_RO))
    fans = {s.source for s in e.segments if e.sources[s.source].kind == "fan"}
    gains = [s.audio.near_gain_db for s in e.segments]
    everyone, own = _shares(edl)
    out = [f"Deschid cu {KIND_RO[kind]}, ca să te prindă din prima secundă." if kind in KIND_RO else
           "Momentele tale, în ordinea din concert, tăiate pe beat.",
           f"Clipul e {round(own * 100)}% filmarea ta." if len(fans) <= 1 else
           f"Clipul e făcut din {len(fans)} telefoane din public." if facts.get("flow") == FLOW["CHOIR"] else
           f"Clipul e {round(everyone * 100)}% filmările voastre, de pe {len(fans)} telefoane."]
    if roles:
        out.append(f"{_ro_list([ROLE_RO[r] for r in roles]).capitalize()} doar unde ajută: la drop sau unde nu se vedea.")
    louder = "Vocea ta e mai tare" if len(fans) <= 1 else "Vocile de lângă telefon sunt mai tari"
    if any(g > 0 for g in gains):
        out.append(f"{louder} și discuțiile din jur mai încet; nu am adăugat niciun sunet." if any(g < 0 for g in gains)
                   else f"{louder}; nu am adăugat niciun sunet.")
    elif any(g < 0 for g in gains):
        out.append("Discuțiile din jur sunt mai încet; nu am adăugat niciun sunet.")
    return out[:REASONS[1]]


def report(res: dict) -> dict:
    """What glow.json records about the step (US-21 AC7): everything but the EDL itself and the private keys."""
    return {k: v for k, v in res.items() if k != "edl" and not k.startswith("_")}


def summary(res: dict) -> str:
    """One line for the UI: "GLOW: <Claude's first reason> (plan: Claude, ...)" or "GLOW: plan: reguli (<why>)"."""
    if res["used"] == "llm":
        tries = f"{res['tries']} {'try' if res['tries'] == 1 else 'tries'}"
        return f"GLOW: {res['reasons'][0]} (plan: Claude, {tries}, {res['seconds']:.1f} s)"
    return f"GLOW: plan: reguli ({WHY.get(res['why_rules'], WHY['error'])})"
