"""GLOW's planning step (CLAUDE.md §5, milestone 6): Claude plans the edit from what the agents measured, inside the
rules, and GLOW keeps the rule-based plan whenever anything goes wrong. The demo can never break because of the LLM.

1. facts(): a compact summary of SYNC, SENT, POW (or CREW / CHOIR) and HOOK. Numbers and labels only, never audio,
   video or faces; rounded and with sorted keys, so the same run always sends the same facts.
2. plan(): sends Claude the fixed part first (the tool, CLAUDE.md §4 and §6, the style guide: cached), then the facts
   and HOOK's rule-based EDL. Claude answers by calling one tool, submit_edl: the clip's segments and overlays, plus
   2-4 reasons in Romanian for the fan ("De ce așa").
3. check(): the answer is checked like any EDL (glow.edl.validate()), plus the caption check (HOOK's limits: <= 90
   characters, <= 3 lines, every character drawable; the artist and song only when SYNC is ok; no other names, no
   numbers that are not in the facts) and no fan picture where LOOK found it unusable. The problems go back to
   Claude: 3 tries in total.
4. The rule-based EDL is used instead when there is no API key (no call is made), Claude refuses or runs out of
   tokens, there is no answer within timeout_s, the API fails, or the 3rd answer is still not valid. why_rules says
   which.

Claude cannot change the sources (files, cameras, offsets), the soundtrack or the output format: they are copied from
the rule-based plan. So it can only rearrange footage that exists and change gains within the validator's limits
(CLAUDE.md §4.3). Everything sent and received is in runs/<run_id>/planner.json, never the key or any header.
"""
from __future__ import annotations

import copy
import functools
import hashlib
import json
import os
import re
import threading
import time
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
TIMEOUT_S = 20.0             # the whole step, every try included (US-21: at most 20 s per clip)
FALLBACK_BETA = "server-side-fallback-2026-07-01"   # a refused request is retried server-side on the recommended model
TOOL = "submit_edl"
STRICT = True                # the tool's input is checked against its schema by the API, and again here
FRAME = ("version", "output", "sources", "audio")   # copied from the rule-based plan, never taken from Claude
REASONS = (2, 4)
REASON_MAX_CHARS = 140
# USD per million tokens for claude-opus-5-5 (claude-api reference, 2026-11): input, output, 5-minute cache write, cache read
PRICES = {"input_tokens": 4.0, "output_tokens": 20.0, "cache_creation_input_tokens": 5.0, "cache_read_input_tokens": 0.20}
WHY = {"no_key": "no API key", "refusal": "Claude refused", "max_tokens": "Claude ran out of tokens",
       "timeout": "no answer in time", "api_error": "API error", "invalid": f"still not valid after {MAX_TRIES} tries",
       "error": "planner error"}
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
    out = {
        "flow": FLOW.get(plan_res.get("agent"), FLOW["POW"]),
        "event": {k: meta.get(k) for k in ("event", "festival", "place")},
        "soundtrack": (edl.get("audio") or {}).get("source"),
        "sources": _sources(edl, meta),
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
        "picture": {"unusable": (shape.get("look") or {}).get("unusable", []),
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
def _strict(node):
    """The EDL schema made fit for a strict tool: every object closed and every field required (Claude writes each
    value out), no titles, defaults or discriminators, oneOf as anyOf, a $ref on its own."""
    if isinstance(node, list):
        return [_strict(x) for x in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        return {"$ref": node["$ref"]}
    out = {("anyOf" if k == "oneOf" else k): _strict(v) for k, v in node.items()
           if k not in ("title", "default", "discriminator", "minItems")}
    if "properties" in out:
        out["additionalProperties"] = False
        out["required"] = list(out["properties"])
    return out


_SCHEMA = _strict(E.EDL.model_json_schema())    # the same model as `python -m glow.edl schema`
TOOL_DEF = {
    "name": TOOL,
    "description": "Submit the edit of this fan clip: its segments in playing order and its overlays, in the EDL v1 "
                   "format of the rule-based plan, and 2-4 short reasons in Romanian for the fan. The sources, the "
                   "soundtrack and the output format stay those of the rule-based plan.",
    "strict": STRICT,
    "input_schema": {
        "type": "object",
        "properties": {
            "segments": {**_SCHEMA["properties"]["segments"], "description": "the clip, in playing order"},
            "overlays": {**_SCHEMA["properties"]["overlays"], "description": "the caption and the festival logo"},
            "reasons": {"type": "array", "items": {"type": "string"},
                        "description": "2-4 short sentences in Romanian for the fan, one decision each (\"De ce așa\")"},
        },
        "required": ["segments", "overlays", "reasons"],
        "additionalProperties": False,
        "$defs": {k: _SCHEMA["$defs"][k] for k in ("Segment", "SegmentAudio", "TextOverlay", "LogoOverlay")},
    },
}

_EXAMPLES = "\n".join(f"- {t}" for kind in HOOK.TEMPLATES.values() for t, _ in kind)
RULES = f"""You are GLOW, the editor of fan clips for two festivals in Costinești, Romania: Beach, Please! and NIBIRU. \
A fan filmed part of a concert on their phone. GLOW's agents measured the clip: SYNC (where it sits in the concert, \
artist, song, section), SENT (the fan's emotion: screams, singing, cheering, talking, and a plan for the sound near \
the phone), POW (beats, drops, where the fan's picture is unusable, which official camera goes where) and HOOK (the \
opening moment and a caption). They made a rule-based edit. You get their facts and that edit, never the video or the \
sound: work only from the facts. Make the clip a fan most wants to post and the festival wants to repost (more posts, \
views and shares), without breaking any rule below.

How to answer: call the {TOOL} tool exactly once. Do not answer in plain text. If the rule-based edit is already the \
best, submit it unchanged and say so in the reasons.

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

The EDL rules (glow.edl.validate() checks each one and sends you its problems):
- Segments play one after another. Each uses a key of the facts' sources; in_s and out_s are seconds inside that \
source's own file. Times in the facts are seconds inside the soundtrack fan file (t). For any other source, \
in_s = t + (soundtrack's master_offset_s) - (that source's master_offset_s). A segment must end before its file does \
(the source's seconds).
- The soundtrack is always the fan's own recording of the same concert moment as the picture: the renderer plays it \
under every segment by itself. So every moment you use must lie inside the fan's recording.
- Fan footage is at least {E.MIN_FAN_POV:.0%} of the clip; the clip lasts at most output.max_duration_s.
- Every segment lasts at least {E.MIN_SEGMENT_S} s in the clip (length = (out_s - in_s) / speed). speed \
{E.SPEED_RANGE[0]}-{E.SPEED_RANGE[1]}: picture only (0.5 = slow motion), the sound stays real time. Slow motion only \
where SENT suggests it and the picture is usable.
- audio.gain_db ({E.GAIN_RANGE_DB[0]:g} to +{E.GAIN_RANGE_DB[1]:g} dB) changes the whole fan recording under a \
segment; audio.near_gain_db ({E.NEAR_GAIN_RANGE_DB[0]:g} to +{E.NEAR_GAIN_RANGE_DB[1]:g} dB) only the sound near the \
phone (the fan's voice up, nearby talking down). Follow SENT's near_sound_plan unless you have a reason. Nothing can \
raise the concert or add any sound.
- layout: fill for the fan's phones and the stage camera (role close); letterbox for the drone (wide) and the camera \
behind the artist (crowd).
- Every segment has a reason in plain English for the edit report.
- If SYNC's status is not ok, use only the fan's own footage.
- You cannot add sources or change files, offsets, the soundtrack or the output format: they stay those of the \
rule-based plan.

Style (the guide follows in full): the hook first, the strongest usable peak in the first 1-2 s, from a beat, whole \
beats; then the story in concert order; cut on the beats; hold 3-6 s on a real emotional moment; close to wide at a \
drop for at most 2 beats, then back to the fan; leave dull or talky stretches out of the start and the end; no shot \
where the fan's picture is unusable (picture.unusable) unless an official camera covers it.

The caption (one text overlay, position top, from 0 s):
- Romanian, sentence case, "POV: ..." or "... moment"; it names the feeling, not the event.
- Only caption_facts (festival, place, and the artist and song only when SYNC is ok) and the kind of moment SENT \
measured. No other names (never names_not_allowed), no numbers, crowd sizes, times or claims the facts do not give \
("the whole crowd", "best night ever").
- At most {E.MAX_TEXT_CHARS} characters and {HOOK.CAPTION_MAX_LINES} lines on screen (about 25 characters a line), \
only letters, digits and plain punctuation the caption font draws (Romanian letters and „” included, no emoji).
- On screen long enough to read ({HOOK.READ_CHARS_PER_S:g} characters a second), at least as long as the hook, at most \
{HOOK.CAPTION_MAX_S:g} s.
- The logo overlay stays from 0 s to the end of the clip.
HOOK's caption templates, for the tone (not a list to copy):
{_EXAMPLES}

The reasons: {REASONS[0]}-{REASONS[1]} short sentences in Romanian for the fan ("De ce așa"), one decision each, in \
plain words (no EDL, segment or dB). For example: "Deschid cu țipătul tău de la drop." or "Drona la al doilea drop, \
ca să se vadă mulțimea.\""""


def _style() -> str:
    p = ROOT / "style" / "beachplease_style.md"
    return "The festival's editing style guide (style/beachplease_style.md):\n\n" + (p.read_text() if p.exists() else "")


SYSTEM = [{"type": "text", "text": RULES},
          {"type": "text", "text": _style(), "cache_control": {"type": "ephemeral"}}]   # tool + rules + guide: cached
PROMPT_SHA = hashlib.sha256(json.dumps([TOOL_DEF, SYSTEM], sort_keys=True).encode()).hexdigest()[:12]


# ------------------------------------------------------------------ 3. the check
def check(answer: dict, rule_edl: dict, facts: dict) -> tuple[dict, list[str], list[str]]:
    """Claude's answer as a full EDL (its frame copied from the rule-based plan), its reasons, and every problem in
    plain words: the validator's first, then the caption's and the reasons'."""
    answer = answer if isinstance(answer, dict) else {}
    edl = {**copy.deepcopy({k: rule_edl[k] for k in FRAME if k in rule_edl}),
           "segments": answer.get("segments"), "overlays": answer.get("overlays") or []}
    reasons = [r.strip() for r in answer.get("reasons") or [] if isinstance(r, str) and r.strip()]
    try:
        problems = E.validate(edl)
    except Exception as e:                                         # e.g. speed 0: the metrics divide by it
        problems = [f"the edit could not be checked ({type(e).__name__}: {e}); every speed must be above 0"]
    if not problems:
        problems = caption_problems(edl, facts) + picture_problems(edl, facts)
    if not REASONS[0] <= len(reasons) <= REASONS[1] or any(len(r) > REASON_MAX_CHARS for r in reasons):
        problems.append(f"reasons: give {REASONS[0]} to {REASONS[1]} short reasons in Romanian, each under "
                        f"{REASON_MAX_CHARS} characters")
    return edl, reasons, problems


def caption_problems(edl: dict, facts: dict) -> list[str]:
    """HOOK's caption limits on every text overlay (the validator already counts the characters), plus: no name the
    facts do not allow (the artist and song only when SYNC is ok) and no number that is not in caption_facts."""
    allowed = " ".join(str(v) for v in (facts.get("caption_facts") or {}).values())
    unsure = (facts.get("sync") or {}).get("status") != "ok"
    problems = []
    for j, o in enumerate(edl["overlays"], 1):
        if o.get("type") != "text":
            continue
        text = o["text"]
        lines = HOOK.caption_lines(text, edl["output"]["width"])
        if lines > HOOK.CAPTION_MAX_LINES:
            problems.append(f"overlay {j}: the caption takes {lines} lines on screen; at most {HOOK.CAPTION_MAX_LINES}")
        missing = fonts.missing_glyphs(fonts.bold(), text) + undrawable(text)
        if missing:
            problems.append(f"overlay {j}: the caption font cannot draw {''.join(sorted(set(missing)))!r}; use letters, "
                            "digits and plain punctuation")
        for name in facts.get("names_not_allowed") or []:
            if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.IGNORECASE):
                problems.append(f"overlay {j}: the caption names {name!r}, which is not in caption_facts"
                                + (" (SYNC is not sure where this clip sits in the concert)" if unsure else ""))
        numbers = sorted(set(re.findall(r"\d+", text)) - set(re.findall(r"\d+", allowed)))
        if numbers:
            problems.append(f"overlay {j}: the caption says {', '.join(numbers)}, which is not in the facts: GLOW "
                            "never invents")
    return problems


def picture_problems(edl: dict, facts: dict, tolerance_s: float = 0.1) -> list[str]:
    """No shot of the soundtrack fan's picture where LOOK found it unusable (blocked, dark, too shaky): the rules cover
    those with the stage camera or leave them out."""
    bad = (facts.get("picture") or {}).get("unusable") or []
    problems = []
    for i, s in enumerate(edl["segments"], 1):
        for u in bad:
            if s["source"] == edl["audio"]["source"] and min(s["out_s"], u["end"]) - max(s["in_s"], u["start"]) > tolerance_s:
                problems.append(f"segment {i} shows the fan's picture at {u['start']}-{u['end']} s, where it is unusable "
                                f"({u.get('reason', 'unusable')}): use another source there or leave it out")
    return problems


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
def plan(rule_edl: dict, facts: dict, run_dir: str | Path, timeout_s: float = TIMEOUT_S, client=None,
         effort: str = EFFORT) -> dict:
    """Ask Claude for the edit. Returns {"edl", "used": "llm" | "rules", "tries", "problems", "reasons", "tokens",
    "cost_usd", "seconds", "why_rules"} and writes planner.json in run_dir. client: an anthropic.Anthropic (tests pass
    a fake one); None builds one from ANTHROPIC_API_KEY, or makes no call at all when the key is not set."""
    t0 = time.perf_counter()
    res = {"edl": rule_edl, "used": "rules", "tries": 0, "problems": [], "reasons": rule_reasons(rule_edl, facts),
           "tokens": dict.fromkeys(PRICES, 0), "cost_usd": 0.0, "seconds": 0.0, "why_rules": None}
    log: dict = {"model": MODEL, "effort": effort, "prompt_sha": PROMPT_SHA, "timeout_s": timeout_s, "facts": facts,
                 "rule_plan": _plan_part(rule_edl), "replies": []}
    if client is None and not os.environ.get("ANTHROPIC_API_KEY"):
        res["why_rules"] = "no_key"                                    # no call is made
    else:
        _ask(client, rule_edl, facts, t0 + timeout_s, effort, res, log)
    res["seconds"] = round(time.perf_counter() - t0, 2)
    res["cost_usd"] = round(sum(res["tokens"][k] * PRICES[k] for k in PRICES) / 1e6, 4)
    Path(run_dir).mkdir(parents=True, exist_ok=True)
    final = {"final_plan": _plan_part(res["edl"])} if res["used"] == "llm" else {}
    (Path(run_dir) / "planner.json").write_text(json.dumps({**report(res), **log, **final}, indent=2, ensure_ascii=False) + "\n")
    return res


def _ask(client, rule_edl: dict, facts: dict, deadline: float, effort: str, res: dict, log: dict) -> None:
    """The conversation with Claude, at most MAX_TRIES answers before `deadline` (time.perf_counter()); fills res
    (the EDL, used, tries, problems, reasons, tokens, why_rules) and log (every reply, the error)."""
    import anthropic                                                   # here, not at the top: the import takes ~2 s

    messages = [{"role": "user", "content": _first_message(rule_edl, facts)}]
    try:
        client = client or anthropic.Anthropic()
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
                    "content": "GLOW's checks refused this edit:\n- " + "\n- ".join(problems)
                               + f"\nFix every problem and call {TOOL} again with the whole edit."}]})
            entry["problems"] = problems
            res["problems"] += [f"try {attempt}: {p}" for p in problems]
        res["why_rules"] = "invalid"                                   # the last try was not valid either
    except (_Deadline, anthropic.APITimeoutError):
        res["why_rules"] = "timeout"
    except anthropic.APIStatusError as e:                              # 4xx / 5xx, rate limits included
        res["why_rules"], log["error"] = "api_error", f"{type(e).__name__} {e.status_code}: {e.message}"
    except anthropic.AnthropicError as e:                              # connection errors, no credentials
        res["why_rules"], log["error"] = "api_error", f"{type(e).__name__}: {e}"
    except Exception as e:                                             # a planner bug must not stop the clip either
        res.update(edl=rule_edl, used="rules", reasons=rule_reasons(rule_edl, facts), why_rules="error")
        log["error"] = f"{type(e).__name__}: {e}"


def _call(client, messages: list, seconds: float, effort: str):
    """One request, answered within `seconds` whatever happens. The SDK retries a failed request once (max_retries=1);
    a retried timeout could take twice as long, so the wait itself is bounded here too."""
    create = client.with_options(timeout=seconds, max_retries=1).beta.messages.create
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
        raise _Deadline
    if "error" in box:
        raise box["error"]
    return box["reply"]


def _first_message(rule_edl: dict, facts: dict) -> str:
    return ("Facts GLOW's agents measured for this clip (JSON):\n" + _json(facts)
            + "\n\nThe rule-based plan GLOW made from them; it passes every check (JSON):\n" + _json(_plan_part(rule_edl))
            + f"\n\nMake the best edit you can inside the rules and submit it with {TOOL}.")


def _plan_part(edl: dict) -> dict:
    """What Claude may change (segments, overlays) and how the plan measures (compute_metrics)."""
    return {"segments": edl["segments"], "overlays": edl.get("overlays", []), "metrics": E.compute_metrics(E.parse(edl))}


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
def rule_reasons(edl: dict, facts: dict) -> list[str]:
    """2-4 short reasons in Romanian for an edit the rules planned (US-21 AC5)."""
    m = E.compute_metrics(E.parse(edl))
    kind = ((facts.get("hook") or {}).get("moment") or {}).get("kind")
    roles = sorted({(facts.get("sources") or {}).get(s["source"], {}).get("role") for s in edl["segments"]} & set(ROLE_RO))
    gains = [p.get("near_gain_db", 0) for p in (facts.get("emotion") or {}).get("near_sound_plan", [])]
    out = [f"Deschid cu {KIND_RO[kind]}, ca să te prindă din prima secundă." if kind in KIND_RO else
           "Momentele tale, în ordinea din concert, tăiate pe beat.",
           f"Clipul e {round(m['fan_pov_ratio'] * 100)}% filmarea ta."]
    if roles:
        out.append(f"{' și '.join(ROLE_RO[r] for r in roles).capitalize()} doar unde ajută: la drop sau unde nu se vedea.")
    if any(g > 0 for g in gains):
        out.append("Vocea ta e mai tare și discuțiile din jur mai încet; nu am adăugat niciun sunet." if any(g < 0 for g in gains)
                   else "Vocea ta e mai tare; nu am adăugat niciun sunet.")
    return out[:REASONS[1]]


def report(res: dict) -> dict:
    """What glow.json records about the step (US-21 AC7): everything but the EDL itself."""
    return {k: v for k, v in res.items() if k != "edl"}


def summary(res: dict) -> str:
    """One line for the UI: "GLOW: <Claude's first reason> (plan: Claude, ...)" or "GLOW: plan: reguli (<why>)"."""
    if res["used"] == "llm":
        tries = f"{res['tries']} {'try' if res['tries'] == 1 else 'tries'}"
        return f"GLOW: {res['reasons'][0]} (plan: Claude, {tries}, {res['seconds']:.1f} s)"
    return f"GLOW: plan: reguli ({WHY[res['why_rules']]})"
