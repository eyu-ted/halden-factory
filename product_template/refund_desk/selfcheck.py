"""The builder's self-check against the real world's tool list (world_tools.json):
can every tool the desk uses be found, and can its required arguments be filled?

    python -m refund_desk.selfcheck world_tools.json   -> one JSON line; exit 1 if a must-have tool fails
"""

from __future__ import annotations

import json
import sys
from decimal import Decimal
from pathlib import Path

from refund_desk.adapter import AdapterError, build_args, resolve_tool

MUST = {"helpdesk_get_ticket", "payments_get_order", "payments_refund", "payments_credit", "helpdesk_reply",
        "helpdesk_set_status", "teamchat_request_approval"}

SAMPLES = {
    "helpdesk_get_ticket": {"ticket_id": "T1"},
    "payments_get_order": {"order_id": "O1"},
    "payments_find_orders": {"query": "C1", "email": "c@example.com"},
    "helpdesk_customer_returns": {"email": "c@example.com", "customer_id": "C1", "days": 90,
                                  "ticket_id": "T1"},
    "payments_refund": {"order_id": "O1", "line_id": "L1", "amount": Decimal("1.00"), "reason": "R1",
                        "ticket_id": "T1", "idempotency_key": "refund:O1:L1"},
    "payments_credit": {"order_id": "O1", "line_id": "L1", "amount": Decimal("1.00"), "email": "c@example.com",
                        "customer_id": "C1", "reason": "R8", "ticket_id": "T1",
                        "idempotency_key": "credit:O1:L1"},
    "payments_exchange": {"order_id": "O1", "line_id": "L1", "ticket_id": "T1", "idempotency_key": "exchange:O1:L1"},
    "payments_replacement": {"order_id": "O1", "line_id": "L1", "ticket_id": "T1",
                             "idempotency_key": "replacement:O1:L1"},
    "payments_label": {"order_id": "O1", "line_id": "L1", "free": True, "ticket_id": "T1",
                       "idempotency_key": "label:O1:L1"},
    "helpdesk_reply": {"ticket_id": "T1", "text": "Hello", "idempotency_key": "reply:T1:x"},
    "helpdesk_note": {"ticket_id": "T1", "note": "note", "idempotency_key": "note:T1:x"},
    "helpdesk_set_status": {"ticket_id": "T1", "status": "solved", "idempotency_key": "status:T1:solved"},
    "teamchat_request_approval": {"channel": "refund-approvals", "subject": "T1", "amount": Decimal("300.00"),
                                  "reason": "x", "summary": "x",
                                  "ticket_id": "T1", "order_id": "O1", "idempotency_key": "approval:x"},
}


def check(tools: dict[str, dict]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for want, values in SAMPLES.items():
        name = want if want in tools else resolve_tool(want, list(tools))
        if name is None:
            out[want] = {"ok": False, "world_name": None, "error": "no such tool in the world"}
            continue
        try:
            args = build_args(name, tools[name].get("inputSchema"), values)
            props = set(((tools[name].get("inputSchema") or {}).get("properties") or {}))
            out[want] = {"ok": True, "world_name": name, "args": sorted(args),
                         "idempotency": "idempotency_key" in args or not props,
                         "unfilled_optional": sorted(props - set(args))}
        except AdapterError as exc:
            out[want] = {"ok": False, "world_name": name, "error": str(exc)}
    return out


def main() -> int:
    raw = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    listed = raw.get("tools", raw) if isinstance(raw, dict) else raw
    tools = {t["name"]: t for t in listed}
    res = check(tools)
    bad = sorted(k for k in MUST if not res[k]["ok"])
    print(json.dumps({"ok": not bad, "must_fail": bad, "tools": res}))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
