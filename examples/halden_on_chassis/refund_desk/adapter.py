"""Halden's readers of the world's answers: orders, tickets, returns, order lists.

Calling tools by meaning (resolve_tool, build_args) and reading answers by common names (pick, unwrap ...) are
the chassis's (refund_desk/chassis/tools.py); they are re-exported here so older imports keep working.
Every unknown shape is logged by the caller, so a miss is visible in the logs, never silent.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from refund_desk.chassis.tools import (  # noqa: F401 - re-exported
    ENUM_SYNONYMS, SYNONYMS, WRAPPERS, ToolError, _coerce, _enum_value, _type_of, as_list, build_args, dec, pick,
    resolve_tool, to_date, to_datetime, truthy, unwrap,
)
from refund_desk.decide import KitPart, Line, Order

AdapterError = ToolError  # the old name


SHIPPING_LINE_IDS = {"ship", "shipping"}


def money_of(x: Any, cents: bool) -> Decimal:
    """A world amount in dollars. With cents=True, integer amounts are minor units (18000 -> 180.00)."""
    if cents and isinstance(x, (int, float)) and not isinstance(x, bool):
        return (Decimal(str(x)) / 100).quantize(Decimal("0.01"))
    if cents and isinstance(x, str) and x.strip().isdigit():
        return (Decimal(x.strip()) / 100).quantize(Decimal("0.01"))
    return dec(x)


def norm_order(raw: Any, cents: bool = False) -> Order | None:
    """The world's order as our Order. With cents=True amounts are minor units. A line whose id is SHIP
    is the shipping fee, not an item. Already refunded or credited money is taken from `remaining`."""
    o = unwrap(raw, "order", "result", "data")
    if not isinstance(o, dict) or not o:
        return None
    lines_raw = as_list(pick(o, "lines", "items", "line_items", "order_lines", default=[]))
    lines = []
    shipping = money_of(pick(o, "shipping_fee", "shipping", "shipping_paid", "shipping_cost", default=0), cents)
    for i, ln in enumerate(lines_raw):
        if not isinstance(ln, dict):
            continue
        lid = str(pick(ln, "line_id", "id", "line", "sku", default=f"line{i + 1}"))
        parts_raw = as_list(pick(ln, "kit_parts", "parts", "components", "kit", default=[]))
        parts = tuple(KitPart(str(pick(p, "name", "part", "title", "sku", default=f"part{j}")),
                              money_of(pick(p, "list_price", "list", "price", "msrp"), cents))
                      for j, p in enumerate(parts_raw) if isinstance(p, dict))
        qty = pick(ln, "quantity", "qty", default=1) or 1
        paid_raw = pick(ln, "price_paid", "paid", "amount_paid", "line_total", "total_paid", "total")
        paid = money_of(paid_raw, cents) if paid_raw is not None else \
            money_of(pick(ln, "price", "unit_price", default=0), cents) * Decimal(str(qty))
        if lid.lower() in SHIPPING_LINE_IDS:
            shipping = paid
            continue
        remaining = pick(ln, "remaining", "remaining_paid", "refundable", default=None)
        if remaining is not None:
            used = max(Decimal("0.00"), paid - money_of(remaining, cents))
        else:
            used = money_of(pick(ln, "refunded", "amount_refunded", "refunded_amount", "already_refunded", default=0),
                            cents) + money_of(pick(ln, "credited", "amount_credited", default=0), cents)
        lines.append(Line(
            line_id=lid,
            name=str(pick(ln, "name", "title", "product", "product_name", "description", "sku", default="item")),
            price_paid=paid,
            final_sale=truthy(pick(ln, "final_sale", "is_final_sale", "finalsale", default=False)),
            refunded=used,
            kit_parts=parts,
        ))
    delivered = to_date(pick(o, "delivered_on", "delivered_at", "delivery_date", "delivered", "delivered_date"))
    if delivered is None:
        return None
    dispute = pick(o, "dispute_open", "open_dispute", "has_open_dispute", "dispute", "payment_dispute", default=False)
    return Order(
        order_id=str(pick(o, "order_id", "id", "order_number", default="")),
        customer_email=str(pick(o, "email", "customer_email", default="") or ""),
        delivered_on=delivered, lines=tuple(lines), shipping_fee=shipping,
        gift=truthy(pick(o, "gift", "is_gift", "gift_order", default=False)),
        open_dispute=truthy(dispute),
    )


def customer_of(raw: Any) -> str | None:
    """The customer id on a ticket or an order (`customer` may be an id string or an object)."""
    o = unwrap(raw, "order", "ticket", "result", "data")
    c = pick(o, "customer_id", "customer", default=None)
    if isinstance(c, dict):
        c = pick(c, "id", "customer_id", default=None)
    return str(c) if c not in (None, "") else None


def norm_ticket(raw: Any) -> dict[str, Any]:
    t = unwrap(raw, "ticket", "result", "data")
    t = t if isinstance(t, dict) else {}
    messages = as_list(pick(t, "messages", "conversation", "comments", default=[]))
    texts = [str(pick(m, "body", "text", "message", "content", default="")) for m in messages if isinstance(m, dict)]
    body = pick(t, "body", "description", "message", "text", "content", default="") or ""
    if not body and texts:
        body = texts[0]
    requester = pick(t, "requester", "customer", "from", default={})
    email = pick(t, "customer_email", "email", "requester_email", "from_email", default=None)
    if email is None and isinstance(requester, dict):
        email = pick(requester, "email", default=None)
    elif email is None and isinstance(requester, str) and "@" in requester:
        email = requester
    if isinstance(email, str) and "@" not in email:
        email = None  # a customer id, not an email
    return {
        "ticket_id": str(pick(t, "ticket_id", "id", default="")),
        "subject": str(pick(t, "subject", "title", default="") or ""),
        "body": str(body),
        "email": email,
        "customer_id": customer_of(t),
        "order_id": pick(t, "order_id", "order_number", "order", default=None) or None,
        "opened_at": to_datetime(pick(t, "created_at", "opened_at", "created", "submitted_at", default=None)),
        "status": pick(t, "status", default=None),
        "merged_into": pick(t, "merged_into", "merged_into_ticket", "merged_to", default=None)
        or pick(unwrap(raw), "merged_into", "merged_into_ticket", "merged_to", default=None) or None,
    }


def count_returns(raw: Any) -> int:
    raw = unwrap(raw, "returns_summary")
    if isinstance(raw, list):
        return len(raw)
    if isinstance(raw, dict):
        n = pick(raw, "count", "total", "n", "returns_count", default=None)
        if isinstance(n, (int, float)):
            return int(n)
        lst = pick(raw, "returns", "items", "results", default=None)
        if isinstance(lst, (list, dict)):
            return len(lst)
    if isinstance(raw, (int, float)):
        return int(raw)
    return 0


def order_ids_of(raw: Any) -> list[str]:
    raw = unwrap(raw, "orders_summary")
    lst = raw if isinstance(raw, list) else as_list(pick(raw, "orders", "order_ids", "ids", "results", "items", default=[]))
    out = []
    for o in lst:
        if isinstance(o, dict):
            oid = pick(o, "order_id", "id", "order_number")
            if oid:
                out.append(str(oid))
        elif isinstance(o, (str, int)):
            out.append(str(o))
    return out


def approval_id_of(raw: Any) -> str | None:
    v = pick(unwrap(raw, "approval", "result"), "approval_id", "id", "request_id", default=None)
    return str(v) if v is not None else None


def out_of_stock(raw: Any) -> bool:
    if isinstance(raw, dict) and isinstance(raw.get("response"), dict):  # {status, response: {error: out_of_stock}}
        if out_of_stock(raw["response"]):
            return True
    if isinstance(raw, dict):
        if truthy(pick(raw, "out_of_stock", "oos", default=False)):
            return True
        if pick(raw, "in_stock", "available", default=None) is False:
            return True
        status = str(pick(raw, "status", "result", "error", default="")).lower()
        return "out_of_stock" in status or "out of stock" in status
    return "out of stock" in str(raw).lower() or "out_of_stock" in str(raw).lower()
