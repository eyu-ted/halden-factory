"""Fixes 11-15, from run 5 (Sat 19 Dec, score 62): every refund was the whole order, because the first build
worked from assumed samples with no order lines, and a scheduled job crashed on a name it never imported."""

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx

from factory.assume import assume_samples, has_priced_lines, per_item_rules
from factory.builder import Jail, undefined_names
from factory.live import add_live_samples, live_note, new_fields
from factory.models import ModelHub

# -- fix 11: assumed samples carry the item lines a rule prices ------------------------------------------------

MOLD = {"product": {"name": "Box desk"}, "rules": [
    {"id": "R2", "title": "Missing item refund", "text": "A missing item is refunded to the card at the meal's price."},
    {"id": "R5", "title": "Allergens", "text": "We never pack a meal with a declared allergen."}]}
ORDER_TOOL = {"tool": "orders_get", "kind": "read", "description": "One order.", "shape": None, "samples": [],
              "errors": [], "input_schema": {"type": "object", "properties": {"order_id": {"type": "string"}},
                                             "required": ["order_id"]}}


class Hub:
    def __init__(self, *answers: list[dict[str, Any]]) -> None:
        self.answers, self.calls = list(answers), []

    async def chat(self, role: str, user: Any, **kw: Any) -> SimpleNamespace:
        self.calls.append((role, user, kw))
        return SimpleNamespace(data={"records": self.answers.pop(0)}, model="test-model")


def order_fixtures(tmp_path: Path) -> Path:
    d = tmp_path / "fixtures"
    d.mkdir()
    (d / "orders_get.json").write_text(json.dumps(ORDER_TOOL), encoding="utf-8")
    return d


def test_rules_that_price_one_item_are_found() -> None:
    assert per_item_rules(MOLD) == ["R2"]
    assert per_item_rules({"rules": [{"id": "R1", "text": "Refund the item's cost less a 10% fee."}]}) == ["R1"]
    assert per_item_rules({"rules": [{"id": "R1", "text": "Refund what was paid for the order."}]}) == []
    assert has_priced_lines({"order": {"lines": [{"item": "tagine", "price": "12.50"}]}})
    assert not has_priced_lines({"order": {"total": 5900, "address": {"city": "Dublin"}}})


async def test_assumed_order_without_lines_is_asked_again_once_for_lines(tmp_path: Path) -> None:
    d = order_fixtures(tmp_path)
    flat = [{"tool": "orders_get", "args": {"order_id": "O-1"}, "response": {"order_id": "O-1", "total": 1850}}]
    lined = [{"tool": "orders_get", "args": {"order_id": "O-1"}, "response": {"order_id": "O-1", "total": 1850,
              "lines": [{"id": "L1", "name": "curry", "kind": "meal", "price": 1200, "qty": 1},
                        {"id": "L2", "name": "delivery", "kind": "fee", "price": 650, "qty": 1}]}}]
    hub = Hub(flat, lined)
    out = await assume_samples(hub, d, mold=MOLD)
    assert out["assumed"] == ["orders_get"] and len(hub.calls) == 2
    assert "R2" in hub.calls[1][1][-1]["content"] and hub.calls[1][2]["purpose"] == "assume.samples.lines"
    saved = json.loads((d / "orders_get.json").read_text(encoding="utf-8"))
    assert has_priced_lines(saved["samples"][0]["response"])


async def test_no_second_ask_when_no_rule_prices_an_item(tmp_path: Path) -> None:
    d = order_fixtures(tmp_path)
    hub = Hub([{"tool": "orders_get", "args": {"order_id": "O-1"}, "response": {"order_id": "O-1", "total": 1850}}])
    await assume_samples(hub, d, mold={"rules": [{"id": "R1", "text": "Refund what was paid."}]})
    assert len(hub.calls) == 1


async def test_a_second_answer_still_without_lines_leaves_the_first(tmp_path: Path) -> None:
    d = order_fixtures(tmp_path)
    flat = [{"tool": "orders_get", "args": {"order_id": "O-1"}, "response": {"order_id": "O-1", "total": 1850}}]
    hub = Hub(flat, [])
    out = await assume_samples(hub, d, mold=MOLD)
    assert out["assumed"] == ["orders_get"] and len(hub.calls) == 2


# -- fix 13: names the module uses but never defines fail its tests ---------------------------------------------

def test_undefined_names_are_found_and_working_code_is_not_flagged() -> None:
    bad = ("from app.chassis.world import call\n\nasync def job(ctx):\n    try:\n        await call()\n"
           "    except WorldError as exc:\n        return exc\n")
    assert undefined_names(bad) == [("WorldError", 6)]
    good = ("from __future__ import annotations\nimport json\nfrom typing import Any\n\n"
            "def f(x: Missing, *a, **k) -> AlsoMissing:\n    y: Unknown = [i for i in a]\n"
            "    g = lambda z: z + 1\n    try:\n        pass\n    except ValueError as e:\n        print(e)\n"
            "    return json.dumps([y, g, k, x, Any, __name__])\n\nclass C:\n    pass\n")
    assert undefined_names(good) == []
    assert undefined_names("x = (\n") == []          # pytest reports a syntax error itself
    assert undefined_names("from m import *\nprint(q)") == []  # a star import can bind anything


def test_leftover_heredoc_marker_is_caught() -> None:
    """Run 4's rules.py ended with a stray 'PYEOF' line from a shell heredoc."""
    assert undefined_names("def decide():\n    return 1\nPYEOF\n") == [("PYEOF", 3)]


async def test_undefined_names_fail_the_test_run_even_when_pytest_passes(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "app" / "chassis").mkdir(parents=True)
    (repo / "tests").mkdir()
    (repo / "app" / "rules.py").write_text("def job():\n    raise WorldError('x')\n", encoding="utf-8")
    (repo / "app" / "chassis" / "world.py").write_text("print(UNDEFINED_IN_CHASSIS)\n", encoding="utf-8")
    (repo / "tests" / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    ok, out = await Jail(repo, tmp_path / "jail.jsonl").run_tests()
    assert not ok and "app/rules.py:2: name 'WorldError' is not defined" in out
    assert "UNDEFINED_IN_CHASSIS" not in out  # the chassis is the harness's, not the builder's


# -- fix 14: a planner role for the build plan and the gate repairs ----------------------------------------------

def or_hub(tmp_path: Path, env: dict[str, str]) -> ModelHub:
    return ModelHub(tmp_path / "calls.jsonl", tmp_path / "io.jsonl", kill_file=tmp_path / "KILL", env=env,
                    transport=httpx.MockTransport(lambda r: httpx.Response(500)))


async def test_planner_is_the_builder_unless_named(tmp_path: Path) -> None:
    env = {"OPENROUTER_API_KEY": "k", "OPENROUTER_RPM": "0",
           "OPENROUTER_MODELS": "anthropic/claude-haiku-5.5,anthropic/claude-sonnet-5.5,google/gemini-3.5-flash-lite",
           "MODEL_BUILDER": "anthropic/claude-haiku-5.5", "MODEL_EXAMINER": "google/gemini-3.5-flash-lite"}
    roles = await or_hub(tmp_path, env).roles()
    assert roles["planner"] == roles["builder"] == "anthropic/claude-haiku-5.5"
    roles = await or_hub(tmp_path, {**env, "MODEL_PLANNER": "anthropic/claude-sonnet-5.5"}).roles()
    assert roles["planner"] == "anthropic/claude-sonnet-5.5" and roles["builder"] == "anthropic/claude-haiku-5.5"


# -- fix 15: the change build reads the live app's real records -------------------------------------------------

def live_world(tmp_path: Path) -> tuple[Path, Path]:
    fx = tmp_path / "fixtures"
    fx.mkdir()
    (fx / "orders_get.json").write_text(json.dumps({**ORDER_TOOL, "assumed": True, "samples": [
        {"args": {"order_id": "ord-1"}, "response": {"order_id": "ord-1", "total": 1850}, "assumed": True}]}),
        encoding="utf-8")
    (fx / "payments_refund.json").write_text(json.dumps({"tool": "payments_refund", "kind": "write"}),
                                             encoding="utf-8")
    logs = tmp_path / "logs" / "1.0.0"
    logs.mkdir(parents=True)
    real = {"order": {"id": "LKO-1", "total": 5900, "lines": [{"item": "chicken tagine", "price": "12.50", "qty": 1}]}}
    rows = [{"tool": "orders_get", "args": {"order_id": "LKO-1"}, "ok": True,
             "result": {"status": "ok", "replayed": False, "response": real}},
            {"tool": "orders_get", "args": {"order_id": "LKO-1"}, "ok": True,          # same args: once
             "result": {"status": "ok", "response": real}},
            {"tool": "orders_get", "args": {"order_id": "LKO-9"}, "ok": False, "error": "timeout"},  # failed: no
            {"tool": "payments_refund", "args": {"order_id": "LKO-1"}, "ok": True, "result": {}}]    # a write: no
    (logs / "world_calls.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    return fx, tmp_path / "logs"


def test_live_reads_join_the_fixtures_after_the_assumed_ones(tmp_path: Path) -> None:
    fx, logs = live_world(tmp_path)
    report = add_live_samples(fx, logs)
    assert report["orders_get"]["added"] == 1 and report["orders_get"]["assumed_before"]
    assert "order.lines" in report["orders_get"]["new_fields"]
    assert "order.total" not in report["orders_get"]["new_fields"]  # the wrapper key alone is not a new field
    saved = json.loads((fx / "orders_get.json").read_text(encoding="utf-8"))
    assert saved["samples"][0]["args"] == {"order_id": "ord-1"}  # the first build's checks still find their record
    assert saved["samples"][1]["live"] and saved["samples"][1]["response"]["order"]["lines"]
    assert add_live_samples(fx, logs) == {}  # nothing new the second time
    note = live_note(fx, report)
    assert "REAL" in note and "chicken tagine" in note and "order.lines" in note


def test_no_note_when_real_records_add_no_field(tmp_path: Path) -> None:
    assert live_note(tmp_path, {"orders_get": {"added": 2, "new_fields": []}}) == ""
    assert new_fields({"total", "lines", "lines[].price"}, {"order", "order.total", "order.lines",
                                                            "order.lines[].price"}) == []


# -- fix 19: known records from earlier orders seed the fixtures -------------------------------------------------

def test_known_records_seed_only_tools_without_a_real_sample(tmp_path: Path) -> None:
    from factory.live import remember, seed_fixtures
    fx, logs = live_world(tmp_path)
    real_tool = {"tool": "kitchen_get_cutoffs", "kind": "read", "samples": [{"args": {}, "response": {"tz": "x"}}]}
    (fx / "kitchen_get_cutoffs.json").write_text(json.dumps(real_tool), encoding="utf-8")
    known = tmp_path / "known"
    assert remember(logs, known, {"orders_get", "kitchen_get_cutoffs"}) == {"orders_get": 1}
    out = seed_fixtures(fx, known)
    assert out == {"orders_get": 1}
    saved = json.loads((fx / "orders_get.json").read_text(encoding="utf-8"))
    assert saved["known"] and saved["samples"][0]["known"] and "lines" in json.dumps(saved["samples"][0])
    assert all(not s.get("assumed") for s in saved["samples"])  # assume_samples will leave this tool alone
    assert json.loads((fx / "kitchen_get_cutoffs.json").read_text(encoding="utf-8")) == real_tool
    assert seed_fixtures(fx, known) == {}  # now it has real samples: nothing more


def test_known_records_keep_varied_shapes_first() -> None:
    from factory.live import _varied
    s = [{"args": {"id": i}, "response": {"a": 1}} for i in range(5)] + [{"args": {"id": 9}, "response": {"b": 1}}]
    assert [x["args"]["id"] for x in _varied(s, 2)] == [0, 9]
