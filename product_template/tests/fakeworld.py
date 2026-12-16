"""A small in-memory Halden world for tests: helpdesk, payments and team chat.

It behaves like the brief says the real one does where it matters for money:
- a refund above a line's remaining paid amount is refused;
- a write with an idempotency_key already seen returns the first answer and changes nothing;
- `down` makes the next N calls fail with a retryable 503 (an outage).
- `real_shapes` answers like the real Sim Hours world: {"status", "response"}, where a refusal
  ({"status": "error", "response": {"error": "out_of_stock"}}) or an outage in `outage_tools`
  ({"status": "unavailable", ...503}) comes inside an ok answer. Those pass the same check the real
  WorldClient makes (`inner_failure`), so the desk sees what it would see live.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import json

from refund_desk.chassis.world import WorldError, inner_failure


class FakeWorld:
    def __init__(self) -> None:
        self.tickets: dict[str, dict[str, Any]] = {}
        self.orders: dict[str, dict[str, Any]] = {}
        self.returns: dict[str, int] = {}
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.money: list[dict[str, Any]] = []  # refunds and credits that really happened
        self.replies: dict[str, list[str]] = {}
        self.notes: dict[str, list[str]] = {}
        self.status: dict[str, str] = {}
        self.approvals: list[dict[str, Any]] = []
        self.keys: dict[str, Any] = {}
        self.down = 0
        self.in_stock = True
        self.real_shapes = False
        self.outage_tools: dict[str, int] = {}  # tool -> how many next calls answer "unavailable" (real shape)

    # -- set-up helpers --------------------------------------------------------------------------
    def add_order(self, oid: str, delivered: str, lines: list[dict[str, Any]], email: str = "c@example.com",
                  shipping: str = "0.00", gift: bool = False, dispute: bool = False) -> None:
        self.orders[oid] = {"order_id": oid, "customer_email": email, "delivered_at": delivered,
                            "shipping_fee": shipping, "gift": gift, "open_dispute": dispute,
                            "lines": [{"refunded": "0.00", **ln} for ln in lines]}

    def add_ticket(self, tid: str, body: str, created: str, order_id: str | None = None,
                   email: str = "c@example.com", subject: str = "Return") -> None:
        self.tickets[tid] = {"ticket_id": tid, "subject": subject, "body": body, "created_at": created,
                             "order_id": order_id, "requester": {"email": email}, "status": "open"}

    def paid_total(self) -> Decimal:
        return sum((Decimal(m["amount"]) for m in self.money), Decimal("0"))

    # -- the world -------------------------------------------------------------------------------
    async def call(self, name: str, args: dict[str, Any] | None = None, *, retry: bool = True) -> Any:
        args = dict(args or {})
        self.calls.append((name, args))
        if self.down > 0:
            self.down -= 1
            raise WorldError(f"{name}: 503 service unavailable", retryable=True)
        if self.outage_tools.get(name, 0) > 0:
            self.outage_tools[name] -= 1
            return self._as_client_sees(name, {"status": "unavailable", "replayed": False, "tool": name,
                                               "response": {"error": "service_unavailable", "status": 503}})
        key = args.get("idempotency_key")
        if key and key in self.keys:
            return self._as_client_sees(name, self.keys[key])
        out = getattr(self, name)(args)
        if self.real_shapes:
            failed = isinstance(out, dict) and (out.get("error") or out.get("status") == "out_of_stock")
            if failed and "error" not in out:
                out = {"error": out.get("status"), **{k: v for k, v in out.items() if k != "status"}}
            out = {"status": "error" if failed else "ok", "replayed": False, "response": out, "tool": name}
        if key:
            self.keys[key] = out
        return self._as_client_sees(name, out)

    @staticmethod
    def _as_client_sees(name: str, out: Any) -> Any:
        failure = inner_failure(out)
        if failure is not None:
            retryable, details = failure
            raise WorldError(f"{name}: {json.dumps(details, default=str)[:500]}", retryable=retryable, data=details)
        return out

    def helpdesk_get_ticket(self, a: dict[str, Any]) -> Any:
        t = self.tickets.get(a["ticket_id"])
        if t is None:
            raise WorldError("ticket not found")
        return {"ticket": t}

    def payments_get_order(self, a: dict[str, Any]) -> Any:
        o = self.orders.get(a["order_id"])
        if o is None:
            raise WorldError("order not found")
        return {"order": o}

    def payments_find_orders(self, a: dict[str, Any]) -> Any:
        return {"orders": [{"order_id": o["order_id"]} for o in self.orders.values()
                           if o["customer_email"] == a.get("email")]}

    def helpdesk_customer_returns(self, a: dict[str, Any]) -> Any:
        return {"count": self.returns.get(a.get("email", ""), 0)}

    def _line(self, oid: str, lid: str) -> dict[str, Any]:
        for ln in self.orders[oid]["lines"]:
            if ln["line_id"] == lid:
                return ln
        raise WorldError(f"no line {lid} on {oid}")

    def payments_refund(self, a: dict[str, Any]) -> Any:
        amount = Decimal(str(a["amount"]))
        if a.get("line_id"):
            ln = self._line(a["order_id"], a["line_id"])
            left = Decimal(ln["price_paid"]) - Decimal(ln["refunded"])
            if amount > left:
                raise WorldError(f"refund {amount} is more than the remaining paid {left}")
            ln["refunded"] = str(Decimal(ln["refunded"]) + amount)
        self.money.append({"kind": "refund", "order_id": a["order_id"], "line_id": a.get("line_id"),
                           "amount": str(amount), "key": a.get("idempotency_key")})
        return {"refund_id": f"rf{len(self.money)}", "status": "pending"}

    def payments_credit(self, a: dict[str, Any]) -> Any:
        self.money.append({"kind": "credit", "order_id": a.get("order_id"), "amount": str(a["amount"]),
                           "key": a.get("idempotency_key")})
        return {"credit_id": f"cr{len(self.money)}"}

    def payments_exchange(self, a: dict[str, Any]) -> Any:
        return {"exchange_id": "ex1"}

    def payments_replacement(self, a: dict[str, Any]) -> Any:
        if not self.in_stock:
            return {"status": "out_of_stock"}
        return {"replacement_id": "rp1", "status": "shipped"}

    def payments_label(self, a: dict[str, Any]) -> Any:
        return {"label_id": "lb1"}

    def helpdesk_reply(self, a: dict[str, Any]) -> Any:
        self.replies.setdefault(a["ticket_id"], []).append(a["text"])
        return {"ok": True}

    def helpdesk_note(self, a: dict[str, Any]) -> Any:
        self.notes.setdefault(a["ticket_id"], []).append(a["note"])
        return {"ok": True}

    def helpdesk_set_status(self, a: dict[str, Any]) -> Any:
        self.status[a["ticket_id"]] = a["status"]
        return {"ok": True}

    def teamchat_request_approval(self, a: dict[str, Any]) -> Any:
        aid = f"ap{len(self.approvals) + 1}"
        self.approvals.append({"approval_id": aid, **a})
        return {"approval_id": aid, "status": "pending"}
