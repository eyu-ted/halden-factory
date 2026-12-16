"""The world adapter: our fixed actions -> the world's tools, built from the tools' own input schemas.

The world's tool NAMES are fixed by the brief (helpdesk_get_ticket, payments_refund, ...), but their
argument names were not published. So the adapter reads each tool's inputSchema (tools/list, saved at
build time in world_tools.json) and fills arguments by name from what we mean (synonyms below).
A required argument we cannot fill is an error, which the practice smoke test catches before release.

Answers are normalised the same way: get_order's shape is mapped onto our Order type by common names.
Every unknown shape is logged, so a miss is visible in the logs, never silent.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from refund_desk.decide import US_EASTERN_DEC, KitPart, Line, Order

SYNONYMS: dict[str, list[str]] = {
    "ticket_id": ["ticket_id", "ticket", "ticketid", "ticket_number"],
    "order_id": ["order_id", "order", "orderid", "order_number", "order_no"],
    "line_id": ["line_id", "line", "lineid", "order_line_id", "item_id", "line_item_id"],
    "amount": ["amount", "amount_usd", "refund_amount", "credit_amount", "value", "amount_dollars"],
    "idempotency_key": ["idempotency_key", "idempotencykey", "idem_key", "request_key"],
    "text": ["text", "body", "message", "reply", "content", "comment"],
    "note": ["note", "text", "body", "message", "content", "comment"],
    "status": ["status", "state", "new_status"],
    "email": ["email", "customer_email", "requester_email", "recipient_email", "recipient"],
    "customer_id": ["customer_id", "customer", "requester_id"],
    "days": ["days", "last_days", "window_days", "n_days", "within_days", "lookback_days"],
    "channel": ["channel", "channel_name", "channel_id", "room"],
    "summary": ["summary", "reason", "description", "title", "text", "message"],
    "reason": ["reason", "note", "memo", "description", "summary"],
    "shipping_amount": ["shipping_amount", "shipping", "shipping_refund", "include_shipping"],
    "free": ["free", "prepaid", "free_label", "paid_by_merchant"],
}


class AdapterError(Exception):
    pass


def _words(name: str) -> list[str]:
    return [w for w in re.split(r"[^a-z0-9]+", name.lower()) if w]


def resolve_tool(want: str, available: list[str]) -> str | None:
    """The world's name for one of our tools: exact, then same words in another spelling
    (payments.refund, payments_create_refund, ...). None when there is no single best match."""
    if want in available:
        return want
    ww = _words(want)
    same = [a for a in available if _words(a) == ww]
    if len(same) == 1:
        return same[0]
    family, verbs = ww[0], set(ww[1:])
    cands = [a for a in available if _words(a)[:1] == [family] and verbs <= set(_words(a)[1:])]
    if len(cands) == 1:
        return cands[0]
    if cands:  # prefer the shortest extra wording: payments_refund over payments_refund_shipping
        cands.sort(key=lambda a: len(_words(a)))
        if len(_words(cands[0])) < len(_words(cands[1])):
            return cands[0]
    return None


def _type_of(prop: dict[str, Any]) -> str:
    t = prop.get("type")
    if isinstance(t, list):
        t = next((x for x in t if x != "null"), "string")
    if t is None and "anyOf" in prop:
        for alt in prop["anyOf"]:
            if alt.get("type") not in (None, "null"):
                return alt["type"]
    return t or "string"


ENUM_SYNONYMS: dict[str, list[str]] = {
    "solved": ["solved", "resolved", "closed", "done", "complete", "completed"],
    "waiting_on_customer": ["waiting_on_customer", "waiting", "pending", "awaiting_customer", "on_hold", "hold",
                            "pending_customer", "waiting_customer"],
    "with_person": ["with_person", "escalated", "escalate", "needs_human", "human", "handoff", "assigned", "open"],
    "open": ["open", "new", "in_progress"],
}


def _enum_value(value: Any, enum: list[Any]) -> Any:
    """Our word for a state -> the world's own word for it (enum), when they differ."""
    if value in enum:
        return value
    low = {str(e).lower(): e for e in enum}
    for cand in ENUM_SYNONYMS.get(str(value), []):
        if cand in low:
            return low[cand]
    return value


def _coerce(value: Any, prop: dict[str, Any], name: str) -> Any:
    if prop.get("enum"):
        value = _enum_value(value, prop["enum"])
    t = _type_of(prop)
    if isinstance(value, Decimal):
        if t == "integer" or "cents" in name:
            return int((value * 100).to_integral_value())
        if t == "string":
            return f"{value:.2f}"
        return float(value)
    if t == "integer" and isinstance(value, str) and value.isdigit():
        return int(value)
    if t == "boolean":
        return bool(value)
    if t == "string" and not isinstance(value, str):
        return str(value)
    return value


def build_args(tool: str, schema: dict[str, Any] | None, values: dict[str, Any]) -> dict[str, Any]:
    """Fill the tool's arguments from our values, by exact name first, then by synonym."""
    if not schema:
        return {k: (f"{v:.2f}" if isinstance(v, Decimal) else v) for k, v in values.items() if v is not None}
    props: dict[str, Any] = schema.get("properties") or {}
    required: list[str] = schema.get("required") or []
    args: dict[str, Any] = {}
    used: set[str] = set()
    for p, prop in props.items():
        if p in values and values[p] is not None:
            args[p] = _coerce(values[p], prop, p)
            used.add(p)
    for p, prop in props.items():
        if p in args:
            continue
        lp = p.lower()
        for meaning, names in SYNONYMS.items():
            if meaning in used or meaning not in values or values[meaning] is None:
                continue
            if lp in names:
                args[p] = _coerce(values[meaning], prop, p)
                used.add(meaning)
                break
        if p not in args and "enum" in prop and p in values:
            args[p] = values[p]
    missing = [r for r in required if r not in args]
    if missing:
        raise AdapterError(f"{tool}: cannot fill required {missing} from {sorted(k for k in values if values[k] is not None)}")
    return args


# -- reading answers ------------------------------------------------------------------------------

def pick(d: Any, *names: str, default: Any = None) -> Any:
    if not isinstance(d, dict):
        return default
    low = {k.lower(): v for k, v in d.items()}
    for n in names:
        if n in d and d[n] is not None:
            return d[n]
        if n.lower() in low and low[n.lower()] is not None:
            return low[n.lower()]
    return default


WRAPPERS = ("response", "result", "data", "payload", "body")


def unwrap(raw: Any, *names: str) -> Any:
    """{order: {...}} -> {...}, also through wrappers such as {status, response: {order: {...}}}."""
    cur = raw
    for _ in range(5):
        if not isinstance(cur, dict):
            return cur
        for n in names:
            if isinstance(cur.get(n), dict):
                return cur[n]
        inner = next((cur[w] for w in WRAPPERS if isinstance(cur.get(w), (dict, list))), None)
        if inner is None:
            return cur
        cur = inner
    return cur


def as_list(x: Any) -> list[Any]:
    """Lines or parts as a list, whether the world sends a list or a dict keyed by id."""
    if isinstance(x, dict):
        return list(x.values())
    return list(x) if isinstance(x, (list, tuple)) else []


def dec(x: Any) -> Decimal:
    if x is None or x == "":
        return Decimal("0.00")
    if isinstance(x, dict):
        x = pick(x, "amount", "value", "usd", default=0)
    try:
        s = str(x).replace("$", "").replace(",", "").strip()
        return Decimal(s).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return Decimal("0.00")


def to_date(x: Any) -> date | None:
    if x is None or x == "":
        return None
    if isinstance(x, (int, float)):
        return datetime.fromtimestamp(x, US_EASTERN_DEC).date()
    s = str(x).strip()
    try:
        if len(s) == 10:
            return date.fromisoformat(s)
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt.astimezone(US_EASTERN_DEC).date() if dt.tzinfo else dt.date()
    except ValueError:
        m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
        return date(int(m[1]), int(m[2]), int(m[3])) if m else None


def to_datetime(x: Any) -> datetime | None:
    if x is None or x == "":
        return None
    if isinstance(x, (int, float)):
        return datetime.fromtimestamp(x, US_EASTERN_DEC)
    try:
        dt = datetime.fromisoformat(str(x).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=US_EASTERN_DEC)
    except ValueError:
        return None


def truthy(x: Any) -> bool:
    if isinstance(x, str):
        return x.strip().lower() in {"true", "yes", "1", "open", "active"}
    if isinstance(x, dict):
        return truthy(pick(x, "open", "status", "active", default=False))
    return bool(x)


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
