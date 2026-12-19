"""Assumed samples: when the probe reads nothing real, one linked example world for the builder and the examiner."""

import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from factory.assume import assume_samples
from factory.cases import base_world, enveloped, load_fixtures

TICKET = {"tool": "desk_get_ticket", "kind": "read", "description": "One ticket: customer, order id, text, status.",
          "input_schema": {"type": "object", "properties": {"ticket_id": {"type": "string"}}, "required": ["ticket_id"]},
          "shape": None, "samples": [], "errors": [{"args": {"ticket_id": "x"}, "error": "not_found"}]}
ORDER = {"tool": "shop_get_order", "kind": "read", "description": "One order: lines with paid amounts, in cents.",
         "input_schema": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]},
         "shape": None, "samples": [], "errors": []}
FIND = {"tool": "shop_find_orders", "kind": "read", "description": "Order ids of a customer.",
        "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
        "shape": {"order_ids": []}, "samples": [{"args": {"query": "c@x"}, "response": {
            "status": "ok", "replayed": False, "response": {"order_ids": []}, "tool": "shop_find_orders"}}], "errors": []}


class Hub:
    def __init__(self, records: list[dict[str, Any]]) -> None:
        self.records, self.calls = records, []

    async def chat(self, role: str, user: str, **kw: Any) -> SimpleNamespace:
        self.calls.append((role, user, kw))
        return SimpleNamespace(data={"records": self.records}, model="test-model")


def fixtures(tmp_path: Path) -> Path:
    d = tmp_path / "fixtures"
    d.mkdir()
    for f in (TICKET, ORDER, FIND):
        (d / f"{f['tool']}.json").write_text(json.dumps(f), encoding="utf-8")
    (d / "tools.json").write_text("{}", encoding="utf-8")
    (d / "PROBE.md").write_text("# probe\n", encoding="utf-8")
    return d


async def test_read_tools_without_a_real_sample_get_one_linked_assumed_world(tmp_path: Path) -> None:
    d = fixtures(tmp_path)
    hub = Hub([
        {"tool": "desk_get_ticket", "args": {"ticket_id": "T-1"},
         "response": {"ticket": {"id": "T-1", "order_id": "O-1", "text": "Too big, unworn."}}},
        {"tool": "shop_get_order", "args": {"order_id": "O-1"},
         "response": {"order": {"id": "O-1", "lines": [{"line_id": "L1", "paid": 18000}]}}},
        {"tool": "shop_get_order", "args": {"order": "O-2"}, "response": {}},           # wrong argument: dropped
        {"tool": "shop_find_orders", "args": {"query": "c@x"}, "response": {"order_ids": ["O-1"]}},  # has a real one
        {"tool": "nope", "args": {}, "response": {}},                                    # unknown tool: dropped
    ])
    out = await assume_samples(hub, d, mold={"product": {"name": "Desk"}, "rules": []}, today=date(2026, 12, 14))
    assert out["assumed"] == ["desk_get_ticket", "shop_get_order"] and out["missing"] == []
    assert "Reference date: 2026-12-14" in hub.calls[0][1] and hub.calls[0][2]["loose_schema"]
    fx = load_fixtures(d)
    assert fx["desk_get_ticket"]["assumed"] and fx["desk_get_ticket"]["samples"][0]["assumed"]
    assert len(fx["shop_get_order"]["samples"]) == 1
    assert len(fx["shop_find_orders"]["samples"]) == 1  # a tool with a real sample is left alone
    assert enveloped(fx)  # judged from the real (enveloped) sample only
    assert "Assumed samples" in (d / "PROBE.md").read_text(encoding="utf-8")
    base = base_world(fx, [TICKET | {"name": TICKET["tool"]}, ORDER | {"name": ORDER["tool"]}], "ticket_id")
    assert {r["tool"]: r["args"] for r in base}["shop_get_order"] == {"order_id": "O-1"}


async def test_nothing_is_assumed_when_every_read_tool_has_a_real_sample(tmp_path: Path) -> None:
    d = tmp_path / "fixtures"
    d.mkdir()
    (d / "shop_find_orders.json").write_text(json.dumps(FIND), encoding="utf-8")
    hub = Hub([])
    out = await assume_samples(hub, d)
    assert out["assumed"] == [] and hub.calls == []


async def test_a_failing_model_never_stops_the_build(tmp_path: Path) -> None:
    class Down:
        async def chat(self, *a: Any, **kw: Any) -> Any:
            raise RuntimeError("503")
    out = await assume_samples(Down(), fixtures(tmp_path))
    assert out["assumed"] == [] and "model failed" in out["note"]
