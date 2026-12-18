"""The probe: sorting tools, following ids from one answer to the next, shapes, and the saved fixtures.
The practice copy here is shaped like the real Halden answers (copied from run 4's logs)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from factory.probe import Pools, classify, entity, harvest, merge, run_probe, shape
from factory.world import WorldError

IDEM = {"idempotency_key": {"type": "string"}}


def tool(name: str, props: dict[str, Any], required: list[str] | None = None, desc: str = "") -> dict[str, Any]:
    p = {k: (v if isinstance(v, dict) else {"type": v}) for k, v in props.items()}
    return {"name": name, "description": desc,
            "inputSchema": {"type": "object", "properties": p, "required": required if required is not None else list(p)}}


TOOLS = [
    tool("view", {}), tool("ask_person", {"persona_id": "string", "question": "string"}),
    tool("mark_build_complete", {"order_id": "string", "release": "object"}),
    tool("report_change_live", {"order_id": "string", "version": "string"}),
    tool("practice_reset", {"instance": "string"}, []),
    tool("helpdesk_get_ticket", {"ticket_id": "string"}, desc="One helpdesk ticket: customer, order id, text."),
    tool("helpdesk_customer_returns", {"customer": "string", "days": {"type": "integer", "minimum": 1}},
         desc="How many returns a customer made in the last `days` days."),
    tool("payments_get_order", {"order_id": "string"}, desc="One order: customer, email, lines."),
    tool("payments_find_orders", {"query": "string"}, desc="Ids of the orders of a customer id or an email address."),
    tool("policy_list", {}, desc="The ids and titles of the policy pages."),
    tool("policy_read", {"page_id": "string"}),
    tool("teamchat_get_approval", {"approval_id": "string"}),
    tool("helpdesk_reply", {"ticket_id": "string", "text": "string", **IDEM}),
    tool("helpdesk_note", {"ticket_id": "string", "text": "string", **IDEM}),
    tool("helpdesk_set_status", {"ticket_id": "string", "status": {"type": "string", "enum": ["open", "solved"]}, **IDEM}),
    tool("payments_refund", {"order_id": "string", "line_id": "string", "amount": {"type": "integer", "minimum": 1},
                             "reason": "string", **IDEM}),
    tool("payments_credit", {"order_id": "string", "line_id": "string", "amount": "integer", "customer": "string",
                             "reason": "string", **IDEM}),
    tool("payments_label", {"order_id": "string", "line_id": "string", "free": "boolean", **IDEM}),
    tool("payments_exchange", {"order_id": "string", "line_id": "string", "sku": "string", **IDEM}),
    tool("payments_replacement", {"order_id": "string", "line_id": "string", **IDEM}),
    tool("teamchat_post", {"channel": "string", "text": "string", **IDEM}),
    tool("teamchat_request_approval", {"channel": "string", "subject": "string", "amount": "integer",
                                       "reason": "string", **IDEM}),
]


def order(oid: str, cust: str, email: str, gift: bool = False) -> dict[str, Any]:
    return {"order": {"id": oid, "customer": cust, "email": email, "delivered_on": "2026-12-08", "gift": gift,
                      "dispute_open": False, "lines": {
                          "L1": {"line_id": "L1", "sku": "hiking-socks", "name": "Hiking socks 3-pack", "qty": 1,
                                 "paid": 2400, "list_price": 2400, "final_sale": False, "parts": [], "refunded": 0,
                                 "credited": 0, "remaining": 2400},
                          "SHIP": {"line_id": "SHIP", "sku": "shipping", "name": "Shipping", "qty": 1, "paid": 800,
                                   "list_price": 800, "final_sale": False, "parts": [], "refunded": 0, "credited": 0,
                                   "remaining": 800}}}}


class Practice:
    """A practice copy: tickets TK-131 and TK-132, their orders and customers, two policy pages."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.tickets = {
            "TK-131": {"merged_into": "", "notes": 0, "replies": 0, "ticket": {
                "id": "TK-131", "customer": "cust-131", "email": "dee.hale@example.com", "order_id": "HO-131",
                "channel": "email", "text": "Returning the hiking socks from HO-131, unused, wrong size.",
                "status": "open", "created_at": "2026-12-14T08:10:00-05:00"}},
            "TK-132": {"merged_into": "TK-131", "notes": 1, "replies": 0, "ticket": {
                "id": "TK-132", "customer": "cust-132", "email": "bo@example.com", "order_id": "",
                "channel": "chat", "text": "Where is my refund?", "status": "open", "created_at": None}}}
        self.orders = {"HO-131": order("HO-131", "cust-131", "dee.hale@example.com"),
                       "HO-132": order("HO-132", "cust-132", "bo@example.com", gift=True)}

    async def __call__(self, name: str, args: dict[str, Any]) -> Any:
        self.calls.append((name, args))
        if name == "helpdesk_get_ticket":
            if args["ticket_id"] in self.tickets:
                return self.tickets[args["ticket_id"]]
            raise WorldError(f"{name}: not found", data={"error": "not_found"})
        if name == "payments_get_order":
            if args["order_id"] in self.orders:
                return self.orders[args["order_id"]]
            raise WorldError(f"{name}: not found", data={"error": "order_not_found"})
        if name == "helpdesk_customer_returns":
            return {"count": 1, "customer": args["customer"], "days": args["days"],
                    "returns": [{"order_id": "HO-9131", "date": "2026-10-02"}]}
        if name == "payments_find_orders":
            q = args["query"]
            return {"order_ids": [o for o, v in self.orders.items()
                                  if q in (v["order"]["customer"], v["order"]["email"])]}
        if name == "policy_list":
            return {"pages": [{"id": "returns", "title": "Returns", "updated": "2026-01-01"},
                              {"id": "shipping", "title": "Shipping", "updated": "2025-06-01"}]}
        if name == "policy_read":
            return {"page_id": args["page_id"], "text": f"The {args['page_id']} policy."}
        if name == "teamchat_get_approval":
            raise WorldError(f"{name}: not found", data={"error": "approval_not_found"})
        if name == "payments_refund":
            return {"ok": True, "refund_id": "rf_1", "remaining": 2399, "status": "pending"}
        if name == "practice_reset":
            return {"reset": True}
        return {"ok": True}


def test_tools_are_sorted_by_what_they_do() -> None:
    kinds = {t["name"]: classify(t) for t in TOOLS}
    assert {n for n, k in kinds.items() if k[0] == "control"} == {
        "view", "ask_person", "mark_build_complete", "report_change_live", "practice_reset"}
    assert {n for n, k in kinds.items() if k[0] == "read"} == {
        "helpdesk_get_ticket", "helpdesk_customer_returns", "payments_get_order", "payments_find_orders",
        "policy_list", "policy_read", "teamchat_get_approval"}
    assert kinds["teamchat_request_approval"] == ("write", "approval")
    assert {n for n, k in kinds.items() if k[1] == "money"} == {
        "payments_refund", "payments_credit", "payments_label", "payments_exchange", "payments_replacement"}
    assert kinds["helpdesk_set_status"] == ("write", "status")
    assert {n for n, k in kinds.items() if k[1] == "message"} == {"helpdesk_reply", "helpdesk_note", "teamchat_post"}


def test_entity_names_the_thing() -> None:
    assert [entity(x) for x in ("ticket_id", "customerId", "lines", "page_id", "status", "query", "returns")] == [
        "ticket", "customer", "line", "page", "status", "query", "return"]


def test_harvest_follows_ids_and_maps() -> None:
    pools = Pools()
    harvest(order("HO-131", "cust-131", "dee@example.com"), pools, {"customer", "sku"})
    assert pools.by["order"] == ["HO-131"] and pools.by["line"] == ["L1", "SHIP"]
    assert pools.by["customer"] == ["cust-131"] and pools.by["email"] == ["dee@example.com"]
    assert "hiking-socks" in pools.by["sku"]


async def test_one_seed_id_leads_to_every_read_tool(tmp_path: Path) -> None:
    world = Practice()
    summary = await run_probe(world, TOOLS, seed_text="A customer wrote on ticket TK-131 yesterday.",
                              out_dir=tmp_path / "fixtures")
    # ticket -> order and customer -> returns and order search; neighbours give TK-132; pages from the list
    assert summary["reads_sampled"] == ["helpdesk_customer_returns", "helpdesk_get_ticket", "payments_find_orders",
                                        "payments_get_order", "policy_list", "policy_read"]
    assert summary["reads_without_sample"] == ["teamchat_get_approval"]
    called = [c for c in world.calls]
    assert ("helpdesk_get_ticket", {"ticket_id": "TK-132"}) in called  # a neighbour of TK-131
    assert ("payments_find_orders", {"query": "cust-131"}) in called
    assert ("helpdesk_customer_returns", {"customer": "cust-131", "days": 90}) in called
    assert not any(classify(next(t for t in TOOLS if t["name"] == n))[0] == "write" for n, _ in called)

    fx = json.loads((tmp_path / "fixtures" / "payments_get_order.json").read_text(encoding="utf-8"))
    assert fx["shape"]["order"]["lines"] == {"<id>": fx["shape"]["order"]["lines"]["<id>"]}
    assert fx["shape"]["order"]["lines"]["<id>"]["paid"] == "int"
    ticket = json.loads((tmp_path / "fixtures" / "helpdesk_get_ticket.json").read_text(encoding="utf-8"))
    assert len(ticket["samples"]) >= 2 and ticket["shape"]["ticket"]["created_at"] == "null|str"
    approval = json.loads((tmp_path / "fixtures" / "teamchat_get_approval.json").read_text(encoding="utf-8"))
    assert approval["samples"] == [] and approval["errors"][0]["data"] == {"error": "approval_not_found"}
    md = (tmp_path / "fixtures" / "PROBE.md").read_text(encoding="utf-8")
    assert "| payments_refund | write (money) |" in md and "teamchat_get_approval" in md
    assert not (tmp_path / "fixtures" / "payments_refund.json").exists()  # writes are off by default


async def test_without_any_id_we_still_learn_what_not_found_looks_like(tmp_path: Path) -> None:
    world = Practice()
    summary = await run_probe(world, TOOLS, out_dir=tmp_path / "fx")
    # the two tools that answer an unknown id with an empty result give a sample marked as such
    assert summary["reads_sampled"] == ["helpdesk_customer_returns", "payments_find_orders", "policy_list",
                                        "policy_read"]
    found = json.loads((tmp_path / "fx" / "payments_find_orders.json").read_text(encoding="utf-8"))
    assert found["samples"] == [{"args": {"query": "probe-unknown-0"}, "response": {"order_ids": []},
                                 "unknown_id": True}]
    assert "probe-unknown-0" not in json.dumps(summary["ids_seen"])
    fx = json.loads((tmp_path / "fx" / "payments_get_order.json").read_text(encoding="utf-8"))
    assert fx["errors"][0]["args"] == {"order_id": "probe-unknown-0"} and fx["errors"][0]["data"]["error"] == "order_not_found"


async def test_writes_only_when_asked_then_the_copy_is_reset(tmp_path: Path) -> None:
    world = Practice()
    summary = await run_probe(world, TOOLS, seed_text="TK-131", writes=True, hints={"channel": "refund-approvals"})
    refund = [a for n, a in world.calls if n == "payments_refund"]
    assert refund == [{"order_id": "HO-131", "line_id": "L1", "amount": 1,
                       "reason": "Factory probe on the practice copy. Please ignore.",
                       "idempotency_key": "probe:payments_refund:1"}]
    assert ("teamchat_request_approval", {"channel": "refund-approvals", "subject": "Factory probe on the practice copy. "
                                          "Please ignore.", "amount": 1, "reason": "Factory probe on the practice copy. "
                                          "Please ignore.", "idempotency_key": "probe:teamchat_request_approval:1"}) \
        in world.calls
    assert world.calls[-1] == ("practice_reset", {}) and summary["writes_probed"] >= 5


def test_shape_and_merge() -> None:
    assert shape({"a": [1, 2], "b": None, "m": {"L1": {"x": 1}, "L2": {"x": "y"}}}) == {
        "a": ["int"], "b": "null", "m": {"<id>": {"x": "int|str"}}}
    assert merge({"a": "str"}, {"a": "null", "b": "int"}) == {"a": "null|str", "b": "int"}
    assert merge(shape({"r": [{"x": 1}]}), shape({"r": []})) == {"r": [{"x": "int"}]}  # an empty list adds nothing
