"""The model hub: sources, roles, both API styles, retries, JSON answers, guiderails, and usage that adds up."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from factory.models import (BudgetExceeded, Killed, ModelError, ModelHub, endpoints_from_env, endpoints_from_gateway,
                            family_of, parse_json, schema_errors, stage_run)

LOCAL = {"GEMINI_API_KEY": "g-key", "NVIDIA_API_KEY": "n-key", "GEMINI_RPM": "0", "NVIDIA_RPM": "0"}
SCHEMA = {"type": "object", "properties": {"line": {"type": "string"}, "unused": {"type": "boolean"}},
          "required": ["line", "unused"]}


def openai_ok(content: str, tin: int = 100, tout: int = 20) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": content}}],
                                     "usage": {"prompt_tokens": tin, "completion_tokens": tout}})


class Script:
    """A fake model server: answers from a list, records every request."""

    def __init__(self, answers: list[httpx.Response]) -> None:
        self.answers, self.requests = list(answers), []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.answers.pop(0)

    def body(self, i: int) -> dict[str, Any]:
        return json.loads(self.requests[i].content)


def hub(tmp_path: Path, script: Script, env: dict[str, str] | None = None, **kw: Any) -> ModelHub:
    return ModelHub(tmp_path / "calls.jsonl", tmp_path / "io.jsonl", kill_file=tmp_path / "KILL",
                    env=env if env is not None else LOCAL, transport=httpx.MockTransport(script), **kw)


def calls(tmp_path: Path) -> list[dict[str, Any]]:
    return [r for r in map(json.loads, (tmp_path / "calls.jsonl").read_text().splitlines()) if r["event"] == "call"]


# -- sources --------------------------------------------------------------------------------------

def test_local_source_has_both_free_tiers_with_their_models() -> None:
    eps, budget, source = endpoints_from_env(LOCAL)
    assert source == "local" and budget is None
    assert [(e.name, e.family, e.models) for e in eps] == [
        ("gemini", "google", ("gemini-3.5-flash-lite",)),
        ("nvidia", "nvidia", ("nvidia/nemotron-3.5-lightning-30b-a3b",))]


def test_sandbox_variables_win_over_local_keys() -> None:
    env = {**LOCAL, "SIMHOURS_MODEL_OPENAI_BASE_URL": "http://models.sandbox/v1/",
           "SIMHOURS_MODEL_ANTHROPIC_BASE_URL": "http://models.sandbox/anthropic", "SIMHOURS_MODEL_API_KEY": "sk",
           "SIMHOURS_BUDGET_USD": "3.5"}
    eps, budget, source = endpoints_from_env(env)
    assert source == "sandbox" and budget == 3.5
    assert [(e.style, e.base_url, e.metered) for e in eps] == [
        ("openai", "http://models.sandbox/v1", True), ("anthropic", "http://models.sandbox/anthropic", True)]


@pytest.mark.parametrize("gw", [
    {"openai_base_url": "https://gw.example/v1", "anthropic_base_url": "https://gw.example/anthropic",
     "api_key": "Bearer abc", "budget_usd": 2},
    {"addresses": {"openai": "https://gw.example/v1", "anthropic": "https://gw.example/anthropic"},
     "key": "abc", "budget": {"usd": "2"}},
])
def test_gateway_is_read_by_meaning_not_by_exact_field_names(gw: dict[str, Any]) -> None:
    eps, budget = endpoints_from_gateway(gw)
    assert budget == 2.0
    assert [(e.style, e.base_url, e.api_key, e.metered) for e in eps] == [
        ("openai", "https://gw.example/v1", "abc", True), ("anthropic", "https://gw.example/anthropic", "abc", True)]


def test_a_change_order_without_a_gateway_keeps_the_runs_gateway(tmp_path: Path) -> None:
    h = hub(tmp_path, Script([]))
    h.configure(gateway={"base_url": "https://gw.example/v1", "api_key": "k"}, run_id="run-1")
    assert h.source == "gateway"
    h.configure(gateway=None, run_id="run-1")  # the change order, same run
    assert h.source == "gateway"
    h.configure(gateway=None, run_id="run-2")  # a new run without a gateway
    assert h.source == "local"


# -- roles ----------------------------------------------------------------------------------------

async def test_local_roles_builder_and_examiner_are_different_families(tmp_path: Path) -> None:
    roles = await hub(tmp_path, Script([])).roles()
    assert roles["builder"] == roles["strong"] == "gemini-3.5-flash-lite"
    assert roles["examiner"] == roles["cheap"] == roles["reader"] == "nvidia/nemotron-3.5-lightning-30b-a3b"


async def test_gateway_roles_come_from_its_model_list(tmp_path: Path) -> None:
    listing = httpx.Response(200, json={"data": [{"id": m} for m in [
        "gpt-5-mini", "claude-sonnet-5-5", "claude-haiku-5-5", "text-embedding-3-small", "gpt-5"]]})
    h = hub(tmp_path, Script([listing]))
    h.configure(gateway={"openai_base_url": "https://gw.example/v1", "api_key": "k"}, run_id="r")
    roles = await h.roles()
    assert roles["builder"] in ("gpt-5", "claude-sonnet-5-5")
    assert family_of(roles["examiner"]) != family_of(roles["builder"])
    assert "text-embedding-3-small" not in h.describe_models()


async def test_an_override_names_the_model_for_a_role(tmp_path: Path) -> None:
    h = hub(tmp_path, Script([]), env={**LOCAL, "MODEL_BUILDER": "nvidia/nemotron-3.5-lightning-30b-a3b"})
    roles = await h.roles()
    assert roles["builder"] == "nvidia/nemotron-3.5-lightning-30b-a3b"
    assert roles["examiner"] == "gemini-3.5-flash-lite"  # still the other family


# -- calls ----------------------------------------------------------------------------------------

async def test_json_answer_is_parsed_checked_and_priced(tmp_path: Path) -> None:
    s = Script([openai_ok('```json\n{"line": "L1", "unused": true}\n```', tin=1000, tout=200)])
    h = hub(tmp_path, s)
    r = await h.chat("builder", "read this", system="you read tickets", schema=SCHEMA, purpose="test")
    assert r.data == {"line": "L1", "unused": True}
    assert (r.model, r.tokens_in, r.tokens_out) == ("gemini-3.5-flash-lite", 1000, 200)
    assert r.cost_usd == pytest.approx((1000 * 0.30 + 200 * 2.50) / 1e6)
    body = s.body(0)
    assert body["response_format"]["type"] == "json_schema" and body["temperature"] == 0
    assert body["messages"][0] == {"role": "system", "content": "you read tickets"}
    assert s.requests[0].headers["authorization"] == "Bearer g-key"
    assert str(s.requests[0].url).endswith("/v1beta/openai/chat/completions")


async def test_stage_usage_is_the_sum_of_its_calls(tmp_path: Path) -> None:
    s = Script([openai_ok('{"line": "L1", "unused": true}', 100, 10), openai_ok("plain", 50, 5),
                openai_ok('{"line": "L2", "unused": false}', 70, 7)])
    h = hub(tmp_path, s)
    with stage_run("o1:discovery:1:abc"):
        await h.chat("builder", "a", schema=SCHEMA)
        await h.chat("examiner", "b")
    await h.chat("builder", "outside any stage", schema=SCHEMA)
    u = h.usage_of("o1:discovery:1:abc")
    logged = [c for c in calls(tmp_path) if c["stage_run_id"] == "o1:discovery:1:abc"]
    assert u["calls"] == len(logged) == 2
    assert u["tokens_in"] == sum(c["tokens_in"] for c in logged) == 150
    assert u["tokens_out"] == sum(c["tokens_out"] for c in logged) == 15
    assert u["cost_usd"] == pytest.approx(sum(c["cost_usd"] for c in logged))
    assert u["models"] == ["gemini-3.5-flash-lite", "nvidia/nemotron-3.5-lightning-30b-a3b"]
    assert h.usage_of("never-ran")["calls"] == 0


async def test_refused_json_schema_falls_back_to_json_object(tmp_path: Path) -> None:
    s = Script([httpx.Response(400, text='{"error": "response_format json_schema is not supported"}'),
                openai_ok('{"line": "L1", "unused": false}')])
    r = await hub(tmp_path, s).chat("examiner", "x", schema=SCHEMA)
    assert r.data == {"line": "L1", "unused": False}
    assert s.body(1)["response_format"] == {"type": "json_object"}
    assert "schema" in s.body(1)["messages"][0]["content"]


async def test_rate_limits_and_outages_are_retried(tmp_path: Path) -> None:
    s = Script([httpx.Response(429, headers={"retry-after": "0"}, text="slow down"),
                httpx.Response(503, headers={"retry-after": "0"}, text="busy"), openai_ok("fine")])
    r = await hub(tmp_path, s).chat("cheap", "x")
    assert r.text == "fine" and len(s.requests) == 3


async def test_a_hard_error_is_not_retried_and_is_logged(tmp_path: Path) -> None:
    s = Script([httpx.Response(401, text="bad key")])
    h = hub(tmp_path, s, env={"NVIDIA_API_KEY": "n-key", "NVIDIA_RPM": "0"})  # one model: nobody to fail over to
    with pytest.raises(ModelError, match="HTTP 401"):
        await h.chat("cheap", "x")
    assert len(s.requests) == 1 and calls(tmp_path)[0]["ok"] is False


async def test_a_model_that_gives_up_fails_over_to_the_other_source(tmp_path: Path) -> None:
    s = Script([httpx.Response(401, text="bad key"), openai_ok("fine")])
    h = hub(tmp_path, s)
    r = await h.chat("cheap", "x")  # cheap = Nemotron here; its key is refused, Gemini answers
    assert r.text == "fine" and r.model.startswith("gemini") and len(s.requests) == 2
    log = [json.loads(x) for x in (tmp_path / "calls.jsonl").read_text().splitlines()]
    assert any(e["event"] == "failover" and e["to"].startswith("gemini") for e in log)


async def test_the_budget_stops_every_model_no_failover(tmp_path: Path) -> None:
    s = Script([])
    h = hub(tmp_path, s)
    h.budget, h.spent = 1.0, 1.0
    with pytest.raises(BudgetExceeded):
        await h.chat("cheap", "x")
    assert not s.requests


async def test_unusable_json_gets_one_more_try(tmp_path: Path) -> None:
    s = Script([openai_ok("I think the line is L1"), openai_ok('{"line": "L1", "unused": true}')])
    h = hub(tmp_path, s)
    r = await h.chat("builder", "x", schema=SCHEMA)
    assert r.data["line"] == "L1"
    assert [c["ok"] for c in calls(tmp_path)] == [False, True]  # both calls counted, the bad one marked


async def test_anthropic_style_uses_a_forced_tool_for_json(tmp_path: Path) -> None:
    answer = httpx.Response(200, json={"content": [{"type": "tool_use", "name": "answer",
                                                    "input": {"line": "L3", "unused": True}}],
                                       "usage": {"input_tokens": 40, "output_tokens": 9}})
    s = Script([answer])
    env = {"SIMHOURS_MODEL_ANTHROPIC_BASE_URL": "http://models.sandbox", "SIMHOURS_MODEL_API_KEY": "sk",
           "MODEL_BUILDER": "claude-sonnet-5-5"}
    h = hub(tmp_path, s, env=env)
    h.endpoints = [h.endpoints[0].__class__(**{**h.endpoints[0].__dict__, "models": ("claude-sonnet-5-5",)})]
    r = await h.chat("builder", "x", system="sys", schema=SCHEMA)
    assert r.data == {"line": "L3", "unused": True} and (r.tokens_in, r.tokens_out) == (40, 9)
    assert r.priced is False and r.cost_usd == 0.0  # no published price on file: never guessed
    req = s.requests[0]
    assert str(req.url) == "http://models.sandbox/v1/messages"
    assert req.headers["x-api-key"] == "sk" and req.headers["anthropic-version"] == "2023-06-01"
    body = s.body(0)
    assert body["system"] == "sys" and body["tool_choice"] == {"type": "tool", "name": "answer"}


async def test_an_answer_cut_off_while_thinking_is_counted_then_asked_with_more_room(tmp_path: Path) -> None:
    cut = httpx.Response(200, json={"choices": [{"message": {"content": "", "reasoning_content": "Let me think..."},
                                                 "finish_reason": "length"}],
                                    "usage": {"prompt_tokens": 54, "completion_tokens": 400}})
    s = Script([cut, openai_ok('{"line": "L1", "unused": true}', 54, 30)])
    h = hub(tmp_path, s)
    with stage_run("o:gate:1:x"):
        r = await h.chat("examiner", "x", schema=SCHEMA, max_tokens=400)
    assert r.data == {"line": "L1", "unused": True}
    assert s.body(1)["max_tokens"] == 1600
    assert [(c["ok"], c["tokens_out"]) for c in calls(tmp_path)] == [(False, 400), (True, 30)]
    assert h.usage_of("o:gate:1:x")["tokens_out"] == 430  # the cut-off call's tokens still add up


async def test_reasoning_effort_is_sent_and_dropped_when_refused(tmp_path: Path) -> None:
    s = Script([httpx.Response(400, text="Unrecognized request argument supplied: reasoning_effort"),
                openai_ok("<think>hmm, day 30</think>plain answer")])
    r = await hub(tmp_path, s).chat("builder", "x", reasoning="none")
    assert s.body(0)["reasoning_effort"] == "none" and "reasoning_effort" not in s.body(1)
    assert r.text == "plain answer"  # thinking shown inline is not part of the answer


async def test_openrouter_thinks_little_and_less_again_after_a_cut_off(tmp_path: Path) -> None:
    """Haiku 5.5 on OpenRouter spent all 16,000 tokens of a build step thinking (measured 2026-12-18): its calls
    carry reasoning as OpenRouter's object, low by default, and none after a cut-off."""
    cut = httpx.Response(200, json={"choices": [{"message": {"content": None}, "finish_reason": "length"}],
                                    "usage": {"prompt_tokens": 50, "completion_tokens": 4000}})
    s = Script([cut, openai_ok("the code")])
    env = {"OPENROUTER_API_KEY": "o-key", "OPENROUTER_MODELS": "anthropic/claude-haiku-5.5", "OPENROUTER_RPM": "0",
           "MODEL_BUILDER": "anthropic/claude-haiku-5.5"}
    h = hub(tmp_path, s, env)
    r = await h.chat("builder", "x", max_tokens=4000)
    assert r.text == "the code" and "reasoning_effort" not in s.body(0)
    assert s.body(0)["reasoning"] == {"effort": "low"} and s.body(1)["reasoning"] == {"enabled": False}
    assert s.body(1)["max_tokens"] == 16000
    s.answers.append(openai_ok("more code"))
    await h.chat("builder", "y", max_tokens=4000)
    assert s.body(2)["reasoning"] == {"enabled": False}  # learnt: this model starts at no thinking now


# -- guiderails -----------------------------------------------------------------------------------

async def test_budget_stops_calls_once_spent(tmp_path: Path) -> None:
    s = Script([openai_ok("one", tin=1_000_000, tout=0)])
    h = hub(tmp_path, s, env={**LOCAL, "MODEL_BUDGET_USD": "0.25"})
    await h.chat("builder", "x")  # costs $0.30, over the $0.25 budget
    with pytest.raises(BudgetExceeded):
        await h.chat("builder", "y")
    assert len(s.requests) == 1


async def test_kill_switch_file_and_call_both_stop_everything(tmp_path: Path) -> None:
    h = hub(tmp_path, Script([]))
    (tmp_path / "KILL").write_text("stop")
    with pytest.raises(Killed):
        await h.chat("cheap", "x")
    (tmp_path / "KILL").unlink()
    h.kill("operator pressed stop")
    with pytest.raises(Killed, match="operator"):
        await h.chat("cheap", "x")


# -- helpers --------------------------------------------------------------------------------------

def test_parse_json_and_schema_errors() -> None:
    assert parse_json('Sure! {"a": [1, 2]} hope that helps') == {"a": [1, 2]}
    with pytest.raises(ValueError):
        parse_json("no json here")
    assert schema_errors({"line": "L1"}, SCHEMA) == ["$: missing 'unused'"]
    assert schema_errors({"line": 3, "unused": True}, SCHEMA) == ["$.line: expected string, got int"]
    assert schema_errors({"k": "z"}, {"type": "object", "properties": {"k": {"enum": ["a", "b"]}}}) == [
        "$.k: 'z' not in ['a', 'b']"]


def test_families() -> None:
    assert [family_of(m) for m in ["claude-opus-5-5", "gpt-5-mini", "gemini-3.5-pro", "nvidia/nemotron-3.5-lightning-30b-a3b",
                                   "meta/llama-3.3-70b-instruct", "qwen3-coder"]] == [
        "anthropic", "openai", "google", "nvidia", "meta", "alibaba"]


async def test_concurrent_calls_all_learn_a_refused_schema(tmp_path: Path) -> None:
    """Five calls at once all refused for their schema: each sends again without it (none fails over or gives up)."""
    import asyncio
    refused = httpx.Response(400, text='{"error": "output_config.format.schema: Empty schema ({}) is not supported"}')
    seen: list[bool] = []

    def server(request: httpx.Request) -> httpx.Response:
        with_schema = (json.loads(request.content).get("response_format") or {}).get("type") == "json_schema"
        seen.append(with_schema)
        return refused if with_schema else openai_ok('{"line": "L1", "unused": true}')

    h = ModelHub(tmp_path / "calls.jsonl", env={"NVIDIA_API_KEY": "n", "NVIDIA_RPM": "0"},
                 transport=httpx.MockTransport(server))
    got = await asyncio.gather(*(h.chat("builder", "x", schema=SCHEMA) for _ in range(5)))
    assert all(r.data == {"line": "L1", "unused": True} for r in got)
    assert 1 <= seen.count(True) <= 5 and seen.count(False) == 5  # every call answered, none gave up
    # the race itself: a request built before another call learnt the quirk is still sent again without it
    text = '{"error": "output_config.format.schema: Empty schema ({}) is not supported"}'
    assert ModelHub._learn_quirk(text, {"no_json_schema"}, True, sent=set()) is True
    assert ModelHub._learn_quirk(text, {"no_json_schema"}, True, sent={"no_json_schema"}) is False


async def test_a_loose_schema_gets_json_mode_with_the_schema_in_the_prompt(tmp_path: Path) -> None:
    """Strict structured output writes only declared keys (Gemini: "money": [{}]); open schemas go as JSON mode."""
    s = Script([openai_ok('{"line": "L1", "unused": true}'), openai_ok('{"line": "L1", "unused": true}')])
    h = hub(tmp_path, s)
    await h.chat("examiner", "x", schema=SCHEMA, loose_schema=True)
    await h.chat("examiner", "x", schema=SCHEMA)
    assert s.body(0)["response_format"] == {"type": "json_object"} and '"unused"' in s.body(0)["messages"][0]["content"]
    assert s.body(1)["response_format"]["type"] == "json_schema"


async def test_json_cut_off_partway_gets_more_room_not_the_same_call(tmp_path: Path) -> None:
    """The referee's JSON stopped partway (finish_reason length) 59 times in make-6/7 and was asked again the same way."""
    cut = httpx.Response(200, json={"choices": [{"message": {"content": '{"line": "L1", "unus'},
                                                 "finish_reason": "length"}],
                                    "usage": {"prompt_tokens": 50, "completion_tokens": 1000}})
    s = Script([cut, openai_ok('{"line": "L1", "unused": true}')])
    r = await hub(tmp_path, s).chat("examiner", "x", schema=SCHEMA, max_tokens=1000)
    assert r.data == {"line": "L1", "unused": True} and s.body(1)["max_tokens"] == 4000
    assert "partway through the JSON" in calls(tmp_path)[0]["error"]


async def test_a_content_filter_refusal_is_not_asked_again(tmp_path: Path) -> None:
    """Haiku's filter cut the referee's JSON (finish_reason content_filter); the client asked the same thing again."""
    refused = httpx.Response(200, json={"choices": [{"message": {"content": '{"work": "Delivered 2026-12-08, ret'},
                                                     "finish_reason": "content_filter"}],
                                        "usage": {"prompt_tokens": 50, "completion_tokens": 12}})
    s = Script([refused, openai_ok('{"line": "L1", "unused": true}')])
    r = await hub(tmp_path, s).chat("examiner", "x", schema=SCHEMA)
    assert r.data == {"line": "L1", "unused": True}
    assert s.body(1)["model"] != s.body(0)["model"]  # another model answered: the refused one was not asked again
    assert "content filter" in calls(tmp_path)[0]["error"]


async def test_a_schema_too_big_for_strict_decoding_goes_as_json_mode_for_that_call_only(tmp_path: Path) -> None:
    """Haiku refused the mold's schema: "The compiled grammar is too large ... Simplify your tool schema"."""
    big = httpx.Response(400, json={"error": {"message": "Provider returned error", "code": 400, "metadata": {
        "raw": "invalid_request_error: The compiled grammar is too large, which would cause performance issues. "
               "Simplify your tool schema"}}})
    s = Script([big, openai_ok('{"line": "L1", "unused": true}'), openai_ok('{"line": "L2", "unused": false}')])
    h = hub(tmp_path, s)
    r = await h.chat("examiner", "x", schema=SCHEMA)
    assert r.data == {"line": "L1", "unused": True}
    assert s.body(0)["response_format"]["type"] == "json_schema"
    assert s.body(1)["response_format"]["type"] == "json_object" and s.body(1)["model"] == s.body(0)["model"]
    await h.chat("examiner", "y", schema=SCHEMA)
    assert s.body(2)["response_format"]["type"] == "json_schema"  # the next call is strict again


async def test_a_bare_list_answer_fills_the_schemas_one_list(tmp_path: Path) -> None:
    """The examiner's schema is {"cases": [...]}; DeepSeek and Gemini answered the list alone (rehearsal-4)."""
    cases = {"type": "object", "properties": {"cases": {"type": "array", "items": {"type": "object"}}},
             "required": ["cases"]}
    s = Script([openai_ok('[{"id": "R1-a"}, {"id": "R1-b"}]')])
    r = await hub(tmp_path, s).chat("examiner", "x", schema=cases)
    assert r.data == {"cases": [{"id": "R1-a"}, {"id": "R1-b"}]} and len(s.requests) == 1
    from factory.models import fit_list
    assert fit_list([1], SCHEMA) == [1]  # a schema without exactly one list field is left alone
