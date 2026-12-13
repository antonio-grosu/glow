"""GLOW's planning step (glow/planner.py) with a fake Claude client: no network, no key.

  answers   a valid EDL; an invalid one fixed on the 2nd try; still invalid after 3 tries; no tool call; a refusal;
            max_tokens; a timeout (the SDK's, and the step's own deadline, the request abandoned); API errors; no key;
            every other failure of the step (facts, reasons, the client, planner.json) keeps the rules
  checks    the caption (names with or without diacritics, numbers, claims, one caption at the top long enough to
            read, the logo GLOW's); the reasons; official cameras, speed, near gain over talking, repeats; friends'
            phones only where the rules showed them (CREW / CHOIR)
  request   model, adaptive thinking, effort, the strict tool, tool_choice auto, the refusal fallback, the cache layout,
            timeout (GLOW_PLAN_TIMEOUT_S) and max_retries=0; aliases, never a file name or path; never the key
  facts     deterministic, compact, the artist and song only when SYNC is ok
  pipeline  the plan step event, glow.json, a Claude edit rendered and checked like any other, the rules rendered when
            it fails glow.verify, hook.json after a Claude plan, and no real client in the whole suite
"""
from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from glow import edl as E
from glow import orchestrator
from glow import planner as P
from tests.conftest import ROOT

CAPTION = "POV: cânți refrenul de la „Talk” cu Yeat"
META = {"event": "Beach, Please! 2026 (test)", "festival": "Beach, Please!", "place": "Costinești",
        "sets": [{"artist": "Yeat", "song": "Talk"}, {"artist": "Don Toliver", "song": "No Idea"}],
        "cameras": [{"name": "drone", "file": "footage/official/drone.mp4", "role": "wide", "master_offset_s": 0.0}]}


def make_clip(path: Path, seconds: int = 6) -> Path:
    """A vertical phone-like clip: a test picture over a tone in pink noise."""
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=size=360x640:rate=30:duration={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency=220:duration={seconds}",
                    "-f", "lavfi", "-i", f"anoisesrc=color=pink:amplitude=0.3:duration={seconds}:seed=7",
                    "-filter_complex", "[1:a][2:a]amix=inputs=2[a]", "-map", "0:v", "-map", "[a]",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)], check=True)
    return path


@pytest.fixture(scope="module")
def fan(tmp_path_factory) -> Path:
    return make_clip(tmp_path_factory.mktemp("planner") / "fan.mp4")


def rule_edl(fan: Path, status: str = "ok") -> dict:
    """A small valid rule-based plan: a 1.5 s hook, then the whole 6 s clip, the logo and HOOK's caption."""
    key = "fan:fan.mp4"
    return {"version": 1, "output": {"width": 1080, "height": 1920, "fps": 30, "max_duration_s": 180.0},
            "sources": {key: {"path": str(fan), "kind": "fan", "master_offset_s": 13.0, "sync_status": status}},
            "audio": {"source": key, "loudness_lufs": -15.0},
            "segments": [segment(3.0, 4.5, "HOOK: the strongest moment first"), segment(0.0, 6.0, "fan's own view")],
            "overlays": [{"type": "logo", "festival": "beachplease", "start_s": 0, "end_s": 7.5},
                         {"type": "text", "text": "POV: cânți cât te țin plămânii", "start_s": 0, "end_s": 2.0,
                          "position": "top"}]}


def segment(a: float, b: float, reason: str, speed: float = 1.0, source: str = "fan:fan.mp4", near: float = 0.0,
            gain: float = 0.0) -> dict:
    return {"source": source, "in_s": a, "out_s": b, "speed": speed, "layout": "fill", "reason": reason,
            "audio": {"gain_db": gain, "near_gain_db": near}}


def agents(status: str = "ok") -> tuple[dict, dict, dict, dict]:
    """SYNC, SENT, POW and HOOK results shaped as the agents return them (only the fields facts() reads)."""
    sync = {"status": status, "master_offset_s": 13.000001, "confidence": 0.99 if status == "ok" else 0.41,
            "artist": "Yeat", "song": "Talk", "section": "chorus",
            "sections": [{"name": "chorus", "from_s": 14.0, "to_s": 19.6}, {"name": "break", "from_s": 19.6, "to_s": 20.4}]}
    sent = {"duration": 6.0, "noisy": False, "bins": [{"t": 0.0, "energy": 0.1}] * 12,
            "peaks": [{"type": "singing", "t": 1.0234567, "end": 5.5, "strength": 0.8123}],
            "events": [{"type": "singing", "start": 1.0234567, "end": 5.5, "score": 0.9}],
            "mix_plan": [{"start": 1.02, "end": 5.5, "near_gain_db": 3.0, "reason": "fan singing the chorus lifted"}],
            "speed_plan": []}
    pow_res = {"agent": "POW", "window": {"start": 0.0, "end": 6.0, "seconds": 6.0, "why": "the whole clip"},
               "beats_in_window": [round(0.4 * k, 3) for k in range(16)], "official_ok": status == "ok",
               "music": {"bpm": 150.0, "drops": []}, "look": {"unusable": [], "shake_median_pct": 1.5},
               "shots": [], "cut_out": []}
    hook = {"hook": {"in_s": 3.0, "out_s": 4.5, "seconds": 1.5, "beats": 4},
            "moment": {"type": "singing", "t": 1.023, "end": 5.5, "strength": 0.812, "kind": "singing_chorus"},
            "caption": {"text": "POV: cânți cât te țin plămânii"}, "skipped": [],
            "time_to_peak_s": {"before": 2.5, "after": 0.0}}
    return sync, sent, pow_res, hook


def facts_for(fan: Path, status: str = "ok") -> dict:
    sync, sent, pow_res, hook = agents(status)
    return P.facts(sync, sent, pow_res, {**hook, "_edl": rule_edl(fan, status)}, META)


def better(fan: Path, caption: str = CAPTION, **change) -> dict:
    """What a good answer looks like: the singing first, a new caption, Romanian reasons."""
    edl = rule_edl(fan)
    answer = {"segments": [segment(1.0, 2.6, "HOOK: the fan sings the chorus"), segment(0.0, 6.0, "fan's own view")],
              "overlays": [{**edl["overlays"][0], "end_s": 7.6}, {**edl["overlays"][1], "text": caption, "end_s": 2.7}],
              "reasons": ["Deschid cu refrenul cântat de tine.", "Caption nou, cu ce ai cântat."]}
    return {**answer, **change}


# ------------------------------------------------------------------ the fake Claude client
def block(kind: str, **fields) -> SimpleNamespace:
    return SimpleNamespace(type=kind, **fields)


def usage(**n) -> SimpleNamespace:
    return SimpleNamespace(**{"input_tokens": 1200, "output_tokens": 900, "cache_creation_input_tokens": 0,
                              "cache_read_input_tokens": 4000, **n})


def reply(answer: dict | None = None, stop: str = "tool_use", content: list | None = None, **extra) -> SimpleNamespace:
    """A Messages API reply: an (empty) thinking block, then the submit_edl call."""
    if content is None:
        content = [block("thinking", thinking="", signature="sig"),
                   block("tool_use", id=f"toolu_{id(answer)}", name="submit_edl", input=answer)]
    return SimpleNamespace(stop_reason=stop, model=P.MODEL, content=content, usage=usage(), stop_details=None, **extra)


class FakeClaude:
    """Stands in for anthropic.Anthropic: answers from a list (a reply, or an exception to raise), records requests."""

    def __init__(self, *answers, delay: float = 0.0):
        self.answers, self.delay = list(answers), delay
        self.requests: list[dict] = []
        self.options: list[dict] = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def with_options(self, **options):
        self.options.append(options)
        return self

    def _create(self, **request):
        self.requests.append(copy.deepcopy(request))
        time.sleep(self.delay)
        answer = self.answers.pop(0)
        answer = answer() if callable(answer) else answer           # e.g. one that waits for the test
        if isinstance(answer, Exception):
            raise answer
        return answer


REQUEST = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


def plan(fan, tmp_path, client, status: str = "ok", **kw) -> dict:
    return P.plan(rule_edl(fan, status), facts_for(fan, status), tmp_path, client=client, **kw)


def written(tmp_path: Path) -> dict:
    return json.loads((tmp_path / "planner.json").read_text())


# ------------------------------------------------------------------ answers
def test_a_valid_edl_is_used_with_its_reasons(fan, tmp_path):
    claude = FakeClaude(reply(better(fan)))
    res = plan(fan, tmp_path, claude)
    assert (res["used"], res["tries"], res["why_rules"], res["problems"]) == ("llm", 1, None, [])
    assert res["reasons"] == ["Deschid cu refrenul cântat de tine.", "Caption nou, cu ce ai cântat."]
    assert [s["reason"] for s in res["edl"]["segments"]] == ["GLOW plan (Claude): the opening",
                                                              "GLOW plan (Claude): the fan's own view"]   # GLOW's own
    assert E.validate(res["edl"]) == [] and res["edl"]["overlays"][1]["text"] == CAPTION
    assert res["tokens"] == {"input_tokens": 1200, "output_tokens": 900, "cache_creation_input_tokens": 0,
                             "cache_read_input_tokens": 4000}
    assert res["cost_usd"] == pytest.approx((1200 * 4 + 900 * 20 + 4000 * 0.2) / 1e6, abs=1e-4)
    log = written(tmp_path)
    assert log["used"] == "llm" and log["facts"] == facts_for(fan) and log["replies"][0]["stop_reason"] == "tool_use"
    assert log["final_plan"]["overlays"][1]["text"] == CAPTION and log["rule_plan"]["metrics"]["duration_s"] == 7.5
    assert P.summary(res) == "GLOW: Deschid cu refrenul cântat de tine. (plan: Claude, 1 try, %.1f s)" % res["seconds"]


def test_an_invalid_edl_goes_back_with_the_problems_and_is_fixed(fan, tmp_path):
    short = better(fan, segments=[segment(1.0, 2.6, "HOOK"), segment(0.0, 9.0, "past the end of the clip")])
    claude = FakeClaude(reply(short), reply(better(fan)))
    res = plan(fan, tmp_path, claude)
    assert (res["used"], res["tries"]) == ("llm", 2)
    assert any(p.startswith("try 1: segment 2: out_s (9.0) is past the end") for p in res["problems"])
    second = claude.requests[1]["messages"]
    assert [m["role"] for m in second] == ["user", "assistant", "user"]
    assert [b.type for b in second[1]["content"]] == ["thinking", "tool_use"]    # sent back unchanged
    [result] = second[2]["content"]
    assert result["type"] == "tool_result" and result["is_error"] is True
    assert result["tool_use_id"] == second[1]["content"][1].id and "past the end" in result["content"]
    assert claude.requests[1]["system"] == claude.requests[0]["system"]           # the cached prefix stays the same


def test_still_invalid_after_three_tries_keeps_the_rules(fan, tmp_path):
    under = better(fan, segments=[segment(1.0, 1.1, "too short")])
    claude = FakeClaude(reply(under), reply(under), reply(under))
    res = plan(fan, tmp_path, claude)
    assert (res["used"], res["tries"], res["why_rules"]) == ("rules", 3, "invalid")
    assert res["edl"] == rule_edl(fan) and len(claude.requests) == 3
    assert sum(p.startswith("try 3:") for p in res["problems"]) >= 1
    assert P.summary(res) == "GLOW: plan: reguli (still not valid after 3 tries)"
    assert res["reasons"] == P.rule_reasons(rule_edl(fan), facts_for(fan))
    assert len(written(tmp_path)["replies"]) == 3


def test_an_answer_without_the_tool_counts_as_a_try(fan, tmp_path):
    claude = FakeClaude(reply(content=[block("text", text="Here is my plan...")], stop="end_turn"), reply(better(fan)))
    res = plan(fan, tmp_path, claude)
    assert (res["used"], res["tries"]) == ("llm", 2) and "no submit_edl call" in res["problems"][0]
    assert claude.requests[1]["messages"][2] == {"role": "user", "content": res["problems"][0].split(": ", 1)[1]}


@pytest.mark.parametrize("stop,details,logged", [
    ("refusal", SimpleNamespace(category="cyber", explanation="declined"), {"category": "cyber", "explanation": "declined"}),
    ("max_tokens", None, None)])
def test_a_refusal_or_max_tokens_keeps_the_rules_without_reading_the_content(fan, tmp_path, stop, details, logged):
    claude = FakeClaude(SimpleNamespace(stop_reason=stop, model=P.MODEL, content=[], usage=usage(), stop_details=details))
    res = plan(fan, tmp_path, claude)
    assert (res["used"], res["tries"], res["why_rules"]) == ("rules", 1, stop)
    assert res["edl"] == rule_edl(fan) and len(claude.requests) == 1
    assert written(tmp_path)["replies"][0]["stop_details"] == logged


def test_a_timeout_keeps_the_rules(fan, tmp_path):
    res = plan(fan, tmp_path, FakeClaude(anthropic.APITimeoutError(request=REQUEST)))
    assert (res["used"], res["why_rules"]) == ("rules", "timeout")
    assert P.summary(res) == "GLOW: plan: reguli (no answer in time)"


def test_the_step_never_waits_longer_than_its_timeout(fan, tmp_path):
    t0 = time.perf_counter()
    res = plan(fan, tmp_path, FakeClaude(reply(better(fan)), delay=3.0), timeout_s=0.5)
    assert (res["used"], res["why_rules"]) == ("rules", "timeout")
    assert time.perf_counter() - t0 < 2.0 and res["seconds"] < 2.0


def test_the_deadline_covers_every_try(fan, tmp_path):
    """The 1st answer is not valid; the 2nd never comes: the step ends at its deadline, the 2nd request gets only what
    was left of the time and is logged as abandoned (with max_retries=0 the SDK sends nothing after it)."""
    gate = threading.Event()
    claude = FakeClaude(reply(better(fan, segments=[segment(1.0, 1.1, "too short")])),
                        lambda: (gate.wait(10), reply(better(fan)))[1])
    try:
        res = plan(fan, tmp_path, claude, timeout_s=1.0)
    finally:
        gate.set()
    assert (res["used"], res["why_rules"], res["tries"]) == ("rules", "timeout", 2) and res["seconds"] < 3.0
    assert claude.options[1]["timeout"] < claude.options[0]["timeout"] <= 1.0
    assert written(tmp_path)["abandoned"] is True and {o["max_retries"] for o in claude.options} == {0}


@pytest.mark.parametrize("error", [
    anthropic.RateLimitError("slow down", response=httpx2.Response(429, request=REQUEST), body=None),
    anthropic.InternalServerError("boom", response=httpx2.Response(500, request=REQUEST), body=None),
    anthropic.AuthenticationError("invalid x-api-key", response=httpx2.Response(401, request=REQUEST), body=None),
    anthropic.APIConnectionError(request=REQUEST)])
def test_an_api_error_keeps_the_rules(fan, tmp_path, error):
    res = plan(fan, tmp_path, FakeClaude(error))
    assert (res["used"], res["why_rules"]) == ("rules", "api_error")
    assert type(error).__name__ in written(tmp_path)["error"]


def test_a_planner_bug_keeps_the_rules(fan, tmp_path, monkeypatch):
    monkeypatch.setattr(P, "caption_problems", lambda edl, facts: 1 / 0)
    res = plan(fan, tmp_path, FakeClaude(reply(better(fan))))
    assert (res["used"], res["why_rules"], res["edl"]) == ("rules", "error", rule_edl(fan))
    assert "ZeroDivisionError" in written(tmp_path)["error"]


def test_speed_zero_is_a_problem_for_claude_not_a_crash(fan, tmp_path):
    claude = FakeClaude(reply(better(fan, segments=[segment(1.0, 2.6, "HOOK", speed=0.0), segment(0.0, 6.0, "x")])),
                        reply(better(fan)))
    res = plan(fan, tmp_path, claude)
    assert (res["used"], res["tries"]) == ("llm", 2) and "speed" in res["problems"][0]


def test_no_key_makes_no_call(fan, tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(anthropic, "Anthropic", lambda *a, **k: pytest.fail("a client was built without a key"))
    res = P.plan(rule_edl(fan), facts_for(fan), tmp_path)
    assert (res["used"], res["tries"], res["why_rules"], res["tokens"]["input_tokens"]) == ("rules", 0, "no_key", 0)
    assert res["edl"] == rule_edl(fan) and P.summary(res) == "GLOW: plan: reguli (no API key)"
    assert written(tmp_path)["replies"] == []


def test_no_real_client_is_built_under_pytest(fan, tmp_path, monkeypatch):
    """tests/conftest.py removes ANTHROPIC_API_KEY for every test, so the orchestrator's tests never reach the API."""
    monkeypatch.setattr(anthropic, "Anthropic", lambda *a, **k: pytest.fail("a real Claude client was built"))
    assert os.environ.get("ANTHROPIC_API_KEY") is None
    assert P.plan(rule_edl(fan), facts_for(fan), tmp_path)["why_rules"] == "no_key"


def test_a_key_set_outside_pytest_never_reaches_the_tests():
    """A pytest started with a (fake) key in its environment, where building any Anthropic client ends the process:
    the check above, and CHOIR's stand-in, whose module-scoped fixture runs before any function-scoped one."""
    boom = "def boom(*a, **k):\n    print('A REAL CLAUDE CLIENT WAS BUILT', flush=True); os._exit(3)\n"
    code = (f"import os, sys, anthropic, pytest\n{boom}anthropic.Anthropic = boom\n"
            f"sys.exit(pytest.main(['-q', '-p', 'no:cacheprovider', '{Path(__file__).relative_to(ROOT)}"
            "::test_no_real_client_is_built_under_pytest', 'tests/test_choir.py::test_standin_end_to_end_every_check_passes']))")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=600,
                         env={**os.environ, "ANTHROPIC_API_KEY": "sk-ant-sentinel-not-a-real-key"})
    assert out.returncode == 0 and "2 passed" in out.stdout, out.stdout[-2000:]


# ------------------------------------------------------------------ the caption check
@pytest.mark.parametrize("status,caption,expected", [
    ("unsure", "POV: cânți refrenul cu Yeat", "names 'Yeat'"),
    ("unsure", "POV: cânți „Talk” cu toată lumea", "names 'Talk'"),
    ("ok", "POV: Don Toliver cântă și tu țipi", "names 'Don Toliver'"),
    ("ok", "POV: 50 000 de oameni cântă refrenul cu tine", "000, 50, which is not in the facts"),
    ("ok", "POV: cânți refrenul cu Yeat " + "și nu te mai oprești " * 3, "lines on screen"),
    ("ok", "POV: cânți refrenul cu Yeat 🔥", "cannot draw"),
])
def test_the_caption_check_refuses_what_the_facts_do_not_give(fan, tmp_path, status, caption, expected):
    edl, _, problems = P.check(better(fan, caption=caption[:90]), rule_edl(fan, status), facts_for(fan, status))
    assert any(expected in p for p in problems), problems


def test_the_caption_may_name_the_artist_and_song_when_sync_is_ok(fan):
    assert P.check(better(fan), rule_edl(fan), facts_for(fan))[2] == []


def test_the_glyph_check_finds_emoji_but_never_romanian_text():
    """glow.fonts.missing_glyphs finds nothing with InterDisplay (its reference U+E000 is a glyph there); undrawable()
    finds the emoji and passes every HOOK template."""
    facts = {"artist": "Yeat", "song": "Talk", "festival": "Beach, Please!", "place": "Costinești"}
    for kind in HOOK_TEMPLATES():
        for template, _ in kind:
            assert P.undrawable(template.format(**facts)) == "", template
    assert P.undrawable("POV: țipi 🔥☃") == "🔥☃" and P.undrawable("„ăâîșț” ĂÂÎȘȚ ?!.,:-") == ""


def HOOK_TEMPLATES():
    from glow.agents import hook as HOOK
    return HOOK.TEMPLATES.values()


def test_a_caption_naming_the_artist_while_sync_is_unsure_is_refused_end_to_end(fan, tmp_path):
    named = better(fan, caption="POV: cânți refrenul cu Yeat")
    res = plan(fan, tmp_path, FakeClaude(reply(named), reply(named), reply(named)), status="unsure")
    assert (res["used"], res["why_rules"]) == ("rules", "invalid")
    assert any("names 'Yeat'" in p and "SYNC is not sure" in p for p in res["problems"])


def test_the_rule_based_plan_itself_passes_every_check(fan):
    """Claude may submit the rule-based plan unchanged: it must not be refused."""
    for status in ("ok", "unsure"):
        rule, f = rule_edl(fan, status), facts_for(fan, status)
        answer = {"segments": rule["segments"], "overlays": rule["overlays"], "reasons": P.rule_reasons(rule, f)}
        assert P.check(answer, rule, f)[2] == []


def test_no_fan_picture_where_look_found_it_unusable(fan):
    sync, sent, pow_res, hook = agents()
    pow_res["look"]["unusable"] = [{"start": 2.0, "end": 2.6, "reason": "blocked"}]
    f = P.facts(sync, sent, pow_res, {**hook, "_edl": rule_edl(fan)}, META)
    problems = P.check(better(fan), rule_edl(fan), f)[2]
    assert problems == ["segment 1 shows the fan's picture at 2.0-2.6 s, where it is unusable (blocked): use another "
                        "source there or leave it out",
                        "segment 2 shows the fan's picture at 2.0-2.6 s, where it is unusable (blocked): use another "
                        "source there or leave it out"]
    edge = better(fan, segments=[segment(1.0, 2.05, "HOOK"), segment(2.55, 6.0, "after"), segment(0.0, 2.0, "before")])
    assert P.picture_problems(P.check(edge, rule_edl(fan), f)[0], f) == []                # touching is not showing


def test_claude_cannot_change_the_sources_the_soundtrack_or_the_format(fan):
    answer = {**better(fan), "sources": {"cctv": {"path": "cctv.mp4", "kind": "official", "master_offset_s": 0}},
              "audio": {"source": "cctv"}, "output": {"width": 1920, "height": 1080}}
    edl, _, problems = P.check(answer, rule_edl(fan), facts_for(fan))
    assert problems == [] and {k: edl.get(k) for k in P.FRAME} == {k: rule_edl(fan).get(k) for k in P.FRAME}


def test_reasons_are_two_to_four_short_sentences(fan):
    for reasons in ([], ["Una."], ["a", "b", "c", "d", "e"], ["x" * 200, "b"]):
        assert any(p.startswith("reasons:") for p in P.check(better(fan, reasons=reasons), rule_edl(fan), facts_for(fan))[2])



def test_choir_text_never_calls_the_crowd_friends():
    """CHOIR's other phones belong to other people in the crowd: text that calls them friends is refused (the real API
    did it in both CHOIR runs before the prompt said so); in CREW they are the fan's friends."""
    text = "Două bătăi din telefoanele prietenilor tăi, pe ritm."
    assert any("friends" in p for p in P.text_problems("reason 2", text, {"flow": P.FLOW["CHOIR"]}))
    assert P.text_problems("reason 2", text, {"flow": P.FLOW["CREW"]}) == []


def test_choir_shows_at_least_as_many_phones_as_the_rule_montage():
    """The team's decision (13 Dec 2026): in CHOIR Claude may re-cut the montage, but with at least as many different
    phones as the rules' (the real API had cut 15 shots to 4-7, mostly the fan's own phone). CREW is not limited."""
    src = {"fan:a.mp4": {"kind": "fan"}, "fan:b.mp4": {"kind": "fan"}, "fan:c.mp4": {"kind": "fan"},
           "official:stage.mp4": {"kind": "official"}}
    edl = lambda *keys: {"sources": src, "segments": [{"source": k} for k in keys]}   # noqa: E731
    rules, choir = edl("fan:a.mp4", "fan:b.mp4", "fan:c.mp4", "fan:a.mp4"), {"flow": P.FLOW["CHOIR"]}
    assert P.choir_problems(edl("fan:c.mp4", "fan:a.mp4", "fan:b.mp4"), rules, choir) == []
    [problem] = P.choir_problems(edl("fan:a.mp4", "fan:b.mp4", "official:stage.mp4"), rules, choir)
    assert "at least 3 different phones" in problem and "you show 2" in problem
    assert P.choir_problems(edl("fan:a.mp4"), rules, {"flow": P.FLOW["CREW"]}) == []

# ------------------------------------------------------------------ the request
def test_the_request_follows_the_api_contract(fan, tmp_path):
    claude = FakeClaude(reply(better(fan)))
    plan(fan, tmp_path, claude, timeout_s=20)
    [r] = claude.requests
    assert (r["model"], r["max_tokens"], r["thinking"], r["output_config"]) == \
        ("claude-opus-5-5", 16000, {"type": "adaptive"}, {"effort": "medium"})
    assert r["tool_choice"] == {"type": "auto", "disable_parallel_tool_use": True}        # forced choice 400s here
    assert (r["betas"], r["fallbacks"]) == (["server-side-fallback-2026-07-01"], "default")
    [tool] = r["tools"]
    assert tool["name"] == "submit_edl" and tool["strict"] is True
    assert set(tool["input_schema"]["required"]) == {"segments", "overlays", "reasons"}
    assert "cache_control" not in r["system"][0] and r["system"][-1]["cache_control"] == {"type": "ephemeral"}
    assert "Beach, Please! / NIBIRU editing style" in r["system"][-1]["text"]           # the style guide, cached
    assert "CCTV" in r["system"][0]["text"] and "60%" in r["system"][0]["text"]
    [first] = r["messages"]
    sent = P._json(P._alias(facts_for(fan), {"fan:fan.mp4": "fan:1"}))                     # aliased, after the cache
    assert first["role"] == "user" and sent in first["content"] and "fan.mp4" not in first["content"]
    assert claude.options == [{"timeout": pytest.approx(20, abs=0.5), "max_retries": 0}]


def test_the_cached_prefix_is_the_same_bytes_in_every_process():
    """A cache hit needs byte-identical tools + system: no set or hash order may leak into them (worker restarts)."""
    shas = {subprocess.run([sys.executable, "-c", "from glow import planner; print(planner.PROMPT_SHA)"], cwd=ROOT,
                           env={**os.environ, "PYTHONHASHSEED": seed}, capture_output=True, text=True).stdout.strip()
            for seed in ("1", "2")}
    assert shas == {P.PROMPT_SHA}


def test_the_tool_schema_is_strict(fan):
    def walk(node):
        if isinstance(node, dict):
            assert not ({"oneOf", *P.UNSUPPORTED} & set(node))
            if "properties" in node:
                assert node["additionalProperties"] is False and set(node["required"]) == set(node["properties"])
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(P.TOOL_DEF["input_schema"])
    seg = P.TOOL_DEF["input_schema"]["$defs"]["Segment"]
    assert set(seg["properties"]) == set(E.Segment.model_fields) - {"layout", "reason"}   # GLOW writes those two
    assert P.TOOL_DEF["input_schema"]["properties"]["overlays"]["items"] == {"$ref": "#/$defs/TextOverlay"}  # no logo
    limits = {"type": "object", "properties": {k: {"type": "number", k: 1} for k in P.UNSUPPORTED}}
    assert all(set(v) == {"type"} for v in P._strict(limits)["properties"].values())  # a future Field(ge=...) is stripped


def test_planner_json_never_holds_the_key(fan, tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-sentinel-not-a-real-key")
    plan(fan, tmp_path, FakeClaude(reply(better(fan, segments=[segment(1.0, 1.1, "x")])), reply(better(fan))))
    text = (tmp_path / "planner.json").read_text().lower()
    assert "sk-ant-sentinel" not in text and "x-api-key" not in text and "authorization" not in text


def test_a_fallback_reply_is_sent_back_without_the_declined_models_thinking():
    content = [block("thinking", thinking="", signature="a"), block("fallback"), block("thinking", thinking="", signature="b"),
               block("tool_use", id="t", name="submit_edl", input={})]
    assert [getattr(b, "signature", b.type) for b in P._echo(content)] == ["fallback", "b", "tool_use"]
    assert P._echo(content[2:]) == content[2:]


# ------------------------------------------------------------------ facts
def test_facts_are_deterministic_compact_and_rounded(fan):
    sync, sent, pow_res, hook = agents()
    a = P.facts(sync, sent, pow_res, {**hook, "_edl": rule_edl(fan)}, META)
    shuffled = [dict(reversed(list(d.items()))) for d in (sync, sent, pow_res, hook)]
    b = P.facts(*shuffled[:3], {**shuffled[3], "_edl": rule_edl(fan)}, dict(reversed(list(META.items()))))
    assert P._json(a) == P._json(b) and list(a) == sorted(a)
    assert a["emotion"]["peaks"][0] == {"end": 5.5, "strength": 0.812, "t": 1.023, "type": "singing"}
    assert "bins" not in P._json(a) and a["music"]["beats"] == {"count": 16, "every_s": 0.4, "first_s": 0.0,
                                                               "last_s": 6.0, "note": "a straight grid: first_s + k * every_s"}
    assert a["sync"]["sections"][0] == {"from_s": 1.0, "name": "chorus", "to_s": 6.6}      # in the fan file's seconds
    assert a["sources"]["fan:fan.mp4"]["seconds"] == pytest.approx(6.0, abs=0.1)
    assert len(P._json(a)) < 4000


def test_facts_name_the_artist_and_song_only_when_sync_is_ok(fan):
    ok, unsure = facts_for(fan), facts_for(fan, "unsure")
    assert ok["caption_facts"] == {"artist": "Yeat", "festival": "Beach, Please!", "place": "Costinești", "song": "Talk"}
    assert ok["names_not_allowed"] == ["Don Toliver", "No Idea"] and ok["sync"]["artist"] == "Yeat"
    assert unsure["caption_facts"] == {"festival": "Beach, Please!", "place": "Costinești"}
    assert unsure["names_not_allowed"] == ["Don Toliver", "No Idea", "Talk", "Yeat"]
    assert "artist" not in unsure["sync"] and "sections" not in unsure["sync"]


def test_facts_survive_empty_agent_results():
    assert P.facts({}, {}, {}, {}, {})["flow"] == "one fan clip"


# ------------------------------------------------------------------ in the pipeline
def test_the_plan_step_reports_its_event_and_glow_json_records_it(tmp_path, monkeypatch, demo_edl):
    """Agents replaced by stubs (as tests/test_events.py does): the plan step between HOOK and the EDL, no key."""
    class Agent:
        def __init__(self, out):
            self.out = out

        def run(self, *args, **kwargs):
            return self.out

        def summary(self, out):
            return None
    monkeypatch.setattr(orchestrator, "with_constant_frame_rate", lambda clip, d: clip)
    for name, out in (("SYNC", {}), ("SENT", {}), ("POW", {}), ("HOOK", {"_edl": demo_edl})):
        monkeypatch.setattr(orchestrator, name, Agent(out))
    events = []
    report = orchestrator.run(tmp_path / "clip.mp4", run_dir=tmp_path, render=False, log=lambda *a: None,
                              on_step=events.append, metadata_path=tmp_path / "none.json")
    assert [(e["step"], e["state"]) for e in events][-2:] == [("plan", "started"), ("plan", "done")]
    assert events[-1]["line"] == "GLOW: plan: reguli (no API key)" and report["lines"][-1] == events[-1]["line"]
    assert report["plan"]["used"] == "rules" and report["plan"]["why_rules"] == "no_key" and "edl" not in report["plan"]
    assert "plan" in report["seconds"] and (tmp_path / "planner.json").exists()


def test_a_claude_edit_is_rendered_and_checked_like_any_other(tmp_path, monkeypatch):
    """The whole chain on a clip with no footage at all (SYNC finds nothing: the fan's own picture), with a fake
    Claude that opens on another moment with a new caption: glow.json says llm, and every glow.verify check passes."""
    from glow.agents import hook as HOOK
    from glow.agents import pow as POW
    from glow.agents import sync as SYNC

    for agent in (SYNC, POW, HOOK, P):
        monkeypatch.setattr(agent, "ROOT", tmp_path / "no-footage")
    run_dir = tmp_path / "run"

    def answer() -> dict:
        """HOOK's plan of this run with Claude's reasons on every cut and a new caption."""
        rule = json.loads((run_dir / "hook.edl.json").read_text())
        duration = E.compute_metrics(E.parse(rule))["duration_s"]
        caption = {"type": "text", "text": "POV: tu și prietenii tăi", "start_s": 0, "end_s": min(2.0, duration),
                   "position": "top"}
        return {"segments": [{**s, "reason": "GLOW: " + s["reason"]} for s in rule["segments"]],
                "overlays": [o for o in rule["overlays"] if o["type"] == "logo"] + [caption],
                "reasons": ["Deschid cu primul beat.", "Caption nou."]}

    class Lazy(FakeClaude):
        def _create(self, **request):
            self.answers = [reply(answer())]
            return super()._create(**request)

    claude = Lazy()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-fake-key-for-the-test")
    monkeypatch.setattr(P, "_client", lambda: claude)
    events = []
    report = orchestrator.run(make_clip(tmp_path / "fan.mp4"), run_dir=run_dir, log=lambda line: None,
                              on_step=events.append)
    assert [e["step"] for e in events if e["state"] == "done"] == \
        ["constant_fps", "sync", "sent", "pow", "hook", "plan", "render", "verify"]
    assert report["ok"], [c for c in report["checks"] if not c["ok"]]
    glow = json.loads((run_dir / "glow.json").read_text())
    assert glow["plan"]["used"] == "llm" and glow["plan"]["reasons"] == ["Deschid cu primul beat.", "Caption nou."]
    assert glow["lines"][-1].startswith("GLOW: Deschid cu primul beat. (plan: Claude, 1 try")
    edl = json.loads((run_dir / "edit.edl.json").read_text())
    assert all(s["reason"].startswith("GLOW plan (Claude): ") for s in edl["segments"])          # GLOW writes them
    assert next(o for o in edl["overlays"] if o["type"] == "text")["text"] == "POV: tu și prietenii tăi"
    assert len(claude.requests) == 1


# ------------------------------------------------------------------ the review's findings (runs/review_508351/REPORT.md)
def stub_run(monkeypatch, tmp_path, hook_out: dict, **kw) -> tuple[dict, list[dict]]:
    """orchestrator.run with the agents replaced by stubs (as tests/test_events.py does)."""
    class Agent:
        run = lambda self, *a, **k: hook_out if self.hook else {}        # noqa: E731
        summary = lambda self, out: None                                # noqa: E731

        def __init__(self, hook=False):
            self.hook = hook
    monkeypatch.setattr(orchestrator, "with_constant_frame_rate", lambda clip, d: clip)
    for name in ("SYNC", "SENT", "POW", "HOOK"):
        monkeypatch.setattr(orchestrator, name, Agent(name == "HOOK"))
    events: list[dict] = []
    report = orchestrator.run(tmp_path / "clip.mp4", run_dir=tmp_path, log=lambda *a: None, on_step=events.append,
                              metadata_path=tmp_path / "none.json", **kw)
    return report, events


@pytest.mark.parametrize("fails", ["verify", "render"])
def test_finding_1_a_claude_edit_that_fails_verify_is_replaced_by_the_rules(fan, tmp_path, monkeypatch, fails):
    rule, rendered = rule_edl(fan), []
    hook_json = {"hook": {"in_s": 3.0}, "moment": {"t": 3.0, "kind": "singing"}, "caption": {"text": "x", "template": "x"}}
    (tmp_path / "hook.json").write_text(json.dumps(hook_json))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-fake-key-for-the-test")
    monkeypatch.setattr(P, "_client", lambda: FakeClaude(reply(better(fan, caption="POV: cânți cât te țin plămânii"))))

    def render(edl, video):
        rendered.append(edl["segments"])
        if fails == "render" and len(rendered) == 1:
            raise RuntimeError("ffmpeg failed")
        return {"seconds": 0.1, "loudness": None}
    verdicts = [{"ok": False, "checks": [{"name": "near gains", "ok": False, "detail": "1.68 dB"}]}] * (fails == "verify")
    monkeypatch.setattr("glow.render.render", render)
    monkeypatch.setattr("glow.verify.verify", lambda edl, video: verdicts.pop(0) if verdicts else {"ok": True, "checks": []})
    report, events = stub_run(monkeypatch, tmp_path, {"_edl": rule})
    assert report["ok"] and report["plan"]["why_rules"] == "verify_failed" and report["plan"]["used"] == "rules"
    assert report["plan"]["verify_failed"] == (["near gains: 1.68 dB"] if fails == "verify" else ["render: RuntimeError: ffmpeg failed"])
    assert rendered[-1] == rule["segments"] != rendered[0]                       # the rules rendered last
    assert json.loads((tmp_path / "edit.edl.json").read_text())["segments"] == rule["segments"]
    assert json.loads((tmp_path / "hook.json").read_text()) == hook_json and not (tmp_path / "hook.rules.json").exists()
    assert written(tmp_path)["why_rules"] == "verify_failed" and events[-1]["step"] == "verify"
    assert report["lines"][-1] == "GLOW: plan: reguli (Claude's edit failed glow.verify)" and "plan_claude" in report["seconds"]


def agents_rich() -> tuple[dict, dict]:
    """A clip with a drone, two drops, a blocked view, slow motion and nearby talking (soundtrack seconds), and its EDL
    frame: the shapes edit_problems() reads."""
    facts = {"music": {"beats": {"every_s": 0.4}, "drops": [{"t": 2.0}]}, "picture": {"unusable": [{"start": 4.0, "end": 4.6}]},
             "emotion": {"slow_motion": [{"start": 1.0, "end": 2.0, "speed": 0.5}],
                         "near_sound_plan": [{"start": 5.0, "end": 6.0, "near_gain_db": -8.0}]}}
    frame = {"version": 1, "output": {"width": 1080, "height": 1920, "fps": 30, "max_duration_s": 180.0},
             "sources": {"fan:fan.mp4": {"path": "x", "kind": "fan", "master_offset_s": 13.0},
                         "official:drone.mp4": {"path": "d", "kind": "official", "master_offset_s": 0.0}},
             "audio": {"source": "fan:fan.mp4", "loudness_lufs": -15.0, "near_stem": "near.wav"}, "overlays": []}
    return facts, frame


def drone(a: float, b: float) -> dict:
    return segment(a + 13.0, b + 13.0, "drone", source="official:drone.mp4")    # a, b: the fan's seconds


@pytest.mark.parametrize("segments,expected", [
    ([segment(0, 1.0, "f"), segment(1.0, 2.0, "slow", speed=0.5), drone(3.0, 3.8), segment(3.8, 4.0, "f"), drone(4.0, 4.8),
      segment(4.8, 6.0, "talk", near=-8.0)], None),         # what POW does (scale shot, cover, slow motion): no problem
    ([segment(0, 7.0, "f"), drone(7.0, 7.8)], "official camera"),                   # a quiet stretch
    ([segment(0, 2.8, "f"), drone(2.8, 6.0)], "official camera"),                   # 8 beats at the drop
    ([segment(0, 3.0, "f"), segment(3.0, 3.5, "slow", speed=0.25)], "speed"),        # slow motion SENT never suggested
    ([segment(0, 4.0, "fast", speed=4.0)], "speed"),
    ([segment(4.8, 6.0, "talk up", near=9.0, gain=6.0)], "talking near the phone"),
    ([segment(1.0, 2.0, "loop")] * 3, "plays 3 times")])
def test_finding_2_the_rules_pow_and_hook_keep(segments, expected):
    facts, frame = agents_rich()
    problems = P.edit_problems({**frame, "segments": segments}, facts)
    assert (problems == []) if expected is None else any(expected in p for p in problems), problems


@pytest.mark.parametrize("overlays,expected", [
    ([{"type": "text", "text": CAPTION, "start_s": 0, "end_s": 2.7, "position": "top"}] * 2, "exactly one caption"),
    ([{"type": "text", "text": CAPTION, "start_s": 1.0, "end_s": 2.7, "position": "lower"}], "at the top"),
    ([{"type": "text", "text": CAPTION, "start_s": 0, "end_s": 0.3, "position": "top"}], "the caption stays 2.67-3.00 s"),
    ([{"type": "logo", "festival": "nibiru", "start_s": 0, "end_s": 1.0},
      {"type": "text", "text": CAPTION, "start_s": 0, "end_s": 2.7, "position": "top"}], None)])
def test_finding_2_one_caption_long_enough_to_read_and_glows_logo(fan, overlays, expected):
    edl, _, problems = P.check(better(fan, overlays=overlays), rule_edl(fan), facts_for(fan))
    assert (problems == []) if expected is None else any(expected in p for p in problems), problems
    if expected is None:                                    # the rule plan's logo, stretched; Claude's ignored
        assert edl["overlays"][0] == {"type": "logo", "festival": "beachplease", "start_s": 0, "end_s": 7.6}


def test_finding_2_layout_follows_the_cameras_role(fan):
    facts = {**facts_for(fan), "sources": {"fan:fan.mp4": {"kind": "fan", "layout": "fill"},
                                           "official:drone.mp4": {"kind": "official", "role": "wide", "layout": "letterbox"}}}
    rule = rule_edl(fan)
    rule["sources"]["official:drone.mp4"] = {"path": str(fan), "kind": "official", "master_offset_s": 0.0}
    edl = P.check(better(fan, segments=[{**segment(1, 2, "x"), "source": "official:drone"}]), rule, facts)[0]
    assert edl["segments"][0]["layout"] == "letterbox" and edl["segments"][0]["source"] == "official:drone.mp4"


def test_finding_3_a_friends_phone_only_where_the_rules_showed_it(fan):
    sync, sent, _, hook = agents()
    rule = rule_edl(fan)
    rule["sources"]["fan:friend.mp4"] = {**rule["sources"]["fan:fan.mp4"], "master_offset_s": 14.0}
    rule["segments"].insert(1, segment(2.0, 3.0, "friend", source="fan:friend.mp4"))
    crew = {"agent": "CREW", "clips": [], "_hook_input": {"look": {"unusable": [{"start": 5.5, "end": 6.0}]}}}
    facts = P.facts(sync, sent, crew, {**hook, "_edl": rule}, META)
    assert facts["sources"]["fan:friend.mp4"]["shown_by_rules"] == [{"end": 3.0, "start": 2.0}]
    assert facts["sources"]["fan:fan.mp4"]["unusable"] == [{"end": 6.0, "start": 5.5}]
    seen = [segment(2.2, 2.8, "inside", source="fan:friend.mp4"), segment(3.5, 4.5, "outside", source="fan:friend.mp4")]
    problems = P.picture_problems({**rule, "segments": seen}, facts)
    assert len(problems) == 1 and problems[0].startswith("segment 2 shows a friend's phone at 3.5-4.5 s")


@pytest.mark.parametrize("status,text,expected", [
    ("unsure", "POV: Ştefan Bănică cântă și tu țipi", "names 'Ștefan Bănică'"),          # a cedilla, not a comma
    ("unsure", "POV: Stefan Banica cântă și tu țipi", "names 'Ștefan Bănică'"),
    ("ok", "POV: drop-ul lui Travis Scott și tu țipi", "names Travis, Scott"),            # in no set at all
    ("ok", "POV: tot Costineștiul sare", "claims"), ("ok", "POV: cel mai tare drop din viața ta", "claims"),
    ("ok", "POV: cincizeci de mii de oameni cântă cu tine", "claims"),
    ("ok", "POV: vara asta la Costinești", None),                                         # "Vara" is another set's song
    ("ok", "POV: Beach, Please! 2026 și tu țipi", None), ("ok", "POV: al 2-lea drop de la Yeat", None)])
def test_findings_4_and_12_names_numbers_and_claims_in_what_the_fan_reads(fan, status, text, expected):
    facts = {**facts_for(fan, status), "music": {"drops": [{"t": 1.0}, {"t": 4.0}]}}
    facts["names_not_allowed"] = facts["names_not_allowed"] + ["Ștefan Bănică", "Vara"]
    problems = P.text_problems("overlay 2: the caption", text, facts)
    assert (problems == []) if expected is None else any(expected in p for p in problems), problems


def test_findings_4_and_13_the_reasons_too_and_every_problem_at_once(fan):
    answer = better(fan, caption="POV: Don Toliver și tu țipi", segments=[segment(1.0, 2.6, "x"), segment(0.0, 9.0, "x")],
                    reasons=["Deschid cu refrenul de la „Talk” cu Yeat.", "50 000 de oameni au țipat cu tine."])
    problems = P.check(answer, rule_edl(fan, "unsure"), facts_for(fan, "unsure"))[2]
    for expected in ("past the end", "the caption names 'Don Toliver'", "reason 1 names 'Talk'", "reason 2 says 000, 50"):
        assert any(expected in p for p in problems), (expected, problems)


def test_finding_5_no_file_name_or_path_reaches_anthropic(tmp_path):
    run_dir = tmp_path / "Maria-Popescu-15-ani_20261212-230000_abc123"
    clip = make_clip((run_dir / "upload").mkdir(parents=True) or run_dir / "upload" / "Maria-Popescu-15-ani.mp4")
    rule = json.loads(json.dumps(rule_edl(clip)).replace("fan:fan.mp4", "fan:Maria-Popescu-15-ani.mp4"))
    sync, sent, pow_res, hook = agents()
    facts = P.facts(sync, sent, pow_res, {**hook, "_edl": rule}, META)
    past_end = better(clip, segments=[segment(1.0, 2.6, "x", source="fan:1"), segment(0.0, 9.0, "x", source="fan:1")])
    claude = FakeClaude(reply(past_end), reply(better(clip, segments=[segment(1.0, 2.6, "x", source="fan:1"),
                                                                      segment(0.0, 6.0, "x", source="fan:1")])))
    res = P.plan(rule, facts, run_dir, client=claude)
    assert res["used"] == "llm" and res["edl"]["segments"][0]["source"] == "fan:Maria-Popescu-15-ani.mp4"
    assert "past the end of fan:1" in str(claude.requests[1]["messages"][2])
    for request in claude.requests:
        sent_text = json.dumps(request, default=str)
        assert "Maria" not in sent_text and "abc123" not in sent_text and str(tmp_path) not in sent_text


@pytest.mark.parametrize("breaks", ["facts", "rule_reasons", "client", "planner.json"])
def test_finding_6_every_failure_of_the_step_keeps_the_rules(fan, tmp_path, monkeypatch, breaks):
    facts = facts_for(fan)
    if breaks == "facts":
        facts = lambda: {}["from_s"]                                           # noqa: E731 - a KeyError inside facts()
    if breaks == "rule_reasons":
        monkeypatch.setattr(P, "rule_reasons", lambda edl, f: 1 / 0)
    if breaks == "client":                                                     # stands in for `import anthropic`
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-fake-key-for-the-test")
        monkeypatch.setattr(P, "_client", lambda: 1 / 0)
    if breaks == "planner.json":
        (tmp_path / "planner.json").mkdir()
    res = P.plan(rule_edl(fan), facts, tmp_path)
    assert res["edl"] == rule_edl(fan) and res["used"] == "rules" and res["reasons"]
    assert res["why_rules"] == ("no_key" if breaks == "planner.json" else "error")
    assert ("IsADirectoryError" in res["log_error"]) if breaks == "planner.json" else written(tmp_path)["error"]


def test_finding_6_a_bug_in_facts_never_fails_the_clip(tmp_path, monkeypatch, demo_edl):
    monkeypatch.setattr(P, "facts", lambda *a, **k: {}["from_s"])
    report, _ = stub_run(monkeypatch, tmp_path, {"_edl": demo_edl}, render=False)
    assert report["plan"]["why_rules"] == "error" and "KeyError" in written(tmp_path)["error"]


def test_finding_7_the_sdk_sends_no_retry_and_iterations_are_counted(fan, tmp_path):
    """Through the installed SDK on a MockTransport (nothing leaves the machine): a 500 is not retried by the SDK;
    a fallback reply's tokens are summed over usage.iterations (cost labelled an estimate)."""
    bodies = []
    usage_ = {"input_tokens": 1, "output_tokens": 1, "iterations": [
        {"type": "message", "input_tokens": 3000, "output_tokens": 0, "cache_read_input_tokens": 4000},
        {"type": "fallback_message", "input_tokens": 3000, "output_tokens": 900}]}

    def handler(request):
        bodies.append(request)
        if len(bodies) == 1:
            return httpx2.Response(500, json={"type": "error", "error": {"type": "api_error", "message": "boom"}})
        return httpx2.Response(200, json={"id": "m", "type": "message", "role": "assistant", "model": P.MODEL,
                                          "stop_reason": "max_tokens", "stop_sequence": None, "content": [], "usage": usage_})
    client = anthropic.Anthropic(api_key="sk-dummy-local-only", http_client=httpx2.Client(transport=httpx2.MockTransport(handler)))
    assert plan(fan, tmp_path, client)["why_rules"] == "api_error" and len(bodies) == 1
    res = plan(fan, tmp_path, client)
    assert res["tokens"] == {"input_tokens": 6000, "output_tokens": 900, "cache_creation_input_tokens": 0,
                             "cache_read_input_tokens": 4000} and res["cost_is_estimate"] is True


def test_finding_9_hook_json_describes_the_final_edit(fan, tmp_path):
    from glow.agents import echo

    _, _, _, hook = agents()
    (tmp_path / "hook.json").write_text(json.dumps(hook))
    res = plan(fan, tmp_path, FakeClaude(reply(better(fan))))
    final = json.loads((tmp_path / "hook.json").read_text())
    assert json.loads((tmp_path / "hook.rules.json").read_text()) == hook
    assert final["caption"]["text"] == CAPTION and final["hook"]["in_s"] == 1.0
    assert final["moment"] == {"type": "singing", "t": 1.023, "end": 5.5, "strength": 0.812, "kind": "singing_chorus"}
    features = echo.edit_features(res["edl"], final)                          # ECHO; the poster reads moment.t
    assert (features["hook_type"], features["caption_template"]) == ("singing_chorus", None)


def test_finding_10_the_rules_reasons_are_true_of_the_edit(fan):
    _, frame = agents_rich()
    friend = {**frame, "sources": {"fan:fan.mp4": frame["sources"]["fan:fan.mp4"],
                                   "fan:friend.mp4": {"path": "y", "kind": "fan", "master_offset_s": 13.0}},
              "segments": [segment(0, 3.0, "f", near=4.0), segment(3.0, 4.0, "g", source="fan:friend.mp4")]}
    facts = {**facts_for(fan), "emotion": agents_rich()[0]["emotion"]}                 # SENT also lowers talking
    assert P.rule_reasons(friend, facts)[1:] == ["Clipul e 100% filmările voastre, de pe 2 telefoane.",
                                                 "Vocile de lângă telefon sunt mai tari; nu am adăugat niciun sunet."]
    assert P.rule_reasons(friend, {**facts, "flow": P.FLOW["CHOIR"]})[1] == "Clipul e făcut din 2 telefoane din public."


def test_the_cameras_reason_names_them_as_a_romanian_list():
    """Three cameras: "a, b și c", never "a și b și c" (demo check, 13 Dec)."""
    assert [P._ro_list(x) for x in (["a"], ["a", "b"], ["a", "b", "c"])] == ["a", "a și b", "a, b și c"]
    roles = sorted(P.ROLE_RO)
    assert (P._ro_list([P.ROLE_RO[r] for r in roles]).capitalize()
            == "Camera de pe scenă, camera din spatele artistului și drona")


@pytest.mark.parametrize("value,expected", [("7.5", 7.5), ("abc", 30.0), ("-1", 30.0), (None, 30.0)])
def test_finding_11_glow_plan_timeout_s_sets_the_steps_time(fan, tmp_path, monkeypatch, value, expected):
    if value is not None:
        monkeypatch.setenv("GLOW_PLAN_TIMEOUT_S", value)
    claude = FakeClaude(reply(better(fan)))
    plan(fan, tmp_path, claude)
    assert written(tmp_path)["timeout_s"] == expected and claude.options[0]["timeout"] == pytest.approx(expected, abs=0.5)


# ------------------------------------------------------------------ official highlights (BE-25, review of PR #87)
def test_an_official_highlight_stays_one_through_the_planner(tmp_path):
    """DIRECTOR does not call the planner today. If an official highlight ever goes through it, it stays one: purpose
    is copied from the rule plan with the rest of the frame, so the validator never applies the fan-edit rules (60% fan
    footage, the fan's own sound) to it, neither to Claude's answer nor in what goes back to Claude."""
    from tests import official_cases

    rule = official_cases.highlight(official_cases.build())
    names = P.aliases(rule, {})
    answer = {"segments": [{"source": names[s["source"]], "in_s": s["in_s"], "out_s": s["out_s"], "speed": 1.0,
                            "audio": {"gain_db": 0.0, "near_gain_db": 0.0}} for s in rule["segments"]],
              "overlays": [], "reasons": ["Drona la drop, ca să se vadă mulțimea.", "Sunetul e cel al camerei de pe scenă."]}
    edl, _, found = P.check(answer, rule, {})
    assert edl["purpose"] == "official_highlight" and E.validate(edl) == []
    fan_rules = ("fan footage is", "the soundtrack must be the fan's own recording")
    assert not any(r in p for p in found for r in fan_rules), found

    claude = FakeClaude(reply(answer), reply(answer), reply(answer))
    res = P.plan(rule, {}, tmp_path, client=claude)
    assert res["edl"]["purpose"] == "official_highlight" and res["why_rules"] in (None, "invalid"), res["why_rules"]
    assert res["tries"] >= 1 and not any(r in p for p in res["problems"] for r in fan_rules), res["problems"]
