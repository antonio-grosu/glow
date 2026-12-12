"""GLOW's planning step (glow/planner.py) with a fake Claude client: no network, no key.

  answers   a valid EDL; an invalid one fixed on the 2nd try; still invalid after 3 tries; no tool call; a refusal;
            max_tokens; a timeout (the SDK's, and the step's own deadline); API errors; no key
  caption   the artist or song while SYNC is not ok, another artist, a number, 4 lines, an emoji: refused
  request   model, adaptive thinking, effort, the strict tool, tool_choice auto, the refusal fallback, the cache layout,
            timeout and max_retries; planner.json never holds the key
  facts     deterministic, compact, the artist and song only when SYNC is ok
  pipeline  the plan step event, glow.json, and a Claude edit rendered and checked like any other
"""
from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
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


def segment(a: float, b: float, reason: str, speed: float = 1.0) -> dict:
    return {"source": "fan:fan.mp4", "in_s": a, "out_s": b, "speed": speed, "layout": "fill", "reason": reason,
            "audio": {"gain_db": 0.0, "near_gain_db": 0.0}}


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
    assert res["edl"]["segments"][0]["reason"] == "HOOK: the fan sings the chorus"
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


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_a_refusal_or_max_tokens_keeps_the_rules_without_reading_the_content(fan, tmp_path, stop):
    details = SimpleNamespace(category="cyber", explanation="declined") if stop == "refusal" else None
    claude = FakeClaude(SimpleNamespace(stop_reason=stop, model=P.MODEL, content=[], usage=usage(), stop_details=details))
    res = plan(fan, tmp_path, claude)
    assert (res["used"], res["tries"], res["why_rules"]) == ("rules", 1, stop)
    assert res["edl"] == rule_edl(fan) and len(claude.requests) == 1
    if stop == "refusal":
        assert written(tmp_path)["replies"][0]["stop_details"] == {"category": "cyber", "explanation": "declined"}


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
    """The 1st answer takes most of the time and is not valid: no 2nd call is waited for past the deadline."""
    claude = FakeClaude(reply(better(fan, segments=[segment(1.0, 1.1, "too short")])), reply(better(fan)), delay=0.6)
    res = plan(fan, tmp_path, claude, timeout_s=1.0)
    assert (res["used"], res["why_rules"], res["tries"]) == ("rules", "timeout", 2) and res["seconds"] < 1.6
    assert claude.options[0]["timeout"] <= 1.0 and claude.options[1]["timeout"] <= 0.4      # what was left of the 1 s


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
    """The check above, in a pytest started with a key in its environment (a fake one: nothing is sent)."""
    env = {**os.environ, "ANTHROPIC_API_KEY": "sk-ant-fake-key-for-the-test"}
    out = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                          f"{Path(__file__).relative_to(ROOT)}::test_no_real_client_is_built_under_pytest"],
                         cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0 and "1 passed" in out.stdout, out.stdout[-2000:]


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
    assert problems == [] and {k: edl[k] for k in P.FRAME} == {k: rule_edl(fan)[k] for k in P.FRAME}


def test_reasons_are_two_to_four_short_sentences(fan):
    for reasons in ([], ["Una."], ["a", "b", "c", "d", "e"], ["x" * 200, "b"]):
        assert any(p.startswith("reasons:") for p in P.check(better(fan, reasons=reasons), rule_edl(fan), facts_for(fan))[2])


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
    assert first["role"] == "user" and P._json(facts_for(fan)) in first["content"]      # the facts after the cache
    assert claude.options == [{"timeout": pytest.approx(20, abs=0.5), "max_retries": 1}]


def test_the_cached_prefix_is_the_same_for_every_clip(fan, tmp_path):
    a, b = FakeClaude(reply(better(fan))), FakeClaude(reply(better(fan)))
    plan(fan, tmp_path / "a", a)
    plan(fan, tmp_path / "b", b, status="unsure")
    assert a.requests[0]["tools"] == b.requests[0]["tools"] and a.requests[0]["system"] == b.requests[0]["system"]
    assert a.requests[0]["messages"] != b.requests[0]["messages"]


def test_the_tool_schema_is_strict(fan):
    def walk(node):
        if isinstance(node, dict):
            assert not {"oneOf", "default", "title", "minItems", "discriminator"} & set(node)
            if "properties" in node:
                assert node["additionalProperties"] is False and set(node["required"]) == set(node["properties"])
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(P.TOOL_DEF["input_schema"])
    seg = P.TOOL_DEF["input_schema"]["$defs"]["Segment"]
    assert set(seg["properties"]) == set(E.Segment.model_fields)                      # in step with glow/edl.py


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
    monkeypatch.setattr(anthropic, "Anthropic", lambda *a, **k: claude)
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
    assert all(s["reason"].startswith("GLOW: ") for s in edl["segments"])
    assert next(o for o in edl["overlays"] if o["type"] == "text")["text"] == "POV: tu și prietenii tăi"
    assert len(claude.requests) == 1
