"""Calling the world's tools by meaning, and reading their answers by common names. Harness-owned.

- resolve_tool: the world's name for a tool (exact, then the same words in another spelling).
- build_args: a tool's arguments from our values, by exact name first, then by synonym, coerced to the
  schema's types (a Decimal amount becomes cents when the tool takes integer minor units). A required
  argument we cannot fill raises ToolError, so nothing is ever guessed.
- pick / unwrap / as_list / dec / to_date / to_datetime / truthy: read answers whatever their wrapping.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

DEFAULT_TZ = timezone(timedelta(hours=-5))  # a naive time is read in the product's zone (set by the product)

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


class ToolError(Exception):
    """A tool we do not have, or arguments we cannot fill from what we know."""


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
        desc = str(prop.get("description") or "").lower()
        if t == "integer" and re.search(r"\b(dollars|major units|whole units)\b", desc):
            return int(value.to_integral_value())
        if t == "integer" or "cents" in name:  # integer money is minor units (cents, pence) unless it says not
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


def requires(schema: dict[str, Any] | None, meaning: str) -> bool:
    """Does the tool's schema require this value (by its name or a synonym)?"""
    names = set(SYNONYMS.get(meaning, [])) | {meaning.lower()}
    return any(str(r).lower() in names for r in (schema or {}).get("required") or [])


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
        raise ToolError(f"{tool}: cannot fill required {missing} from {sorted(k for k in values if values[k] is not None)}")
    return args


# -- reading answers ------------------------------------------------------------------------------

def _blank(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def pick(d: Any, *names: str, default: Any = None) -> Any:
    """The first of `names` with a value. A blank string counts only when no later name has more:
    pick({"text": "", "message": "hi"}, "text", "message") is "hi"."""
    if not isinstance(d, dict):
        return default
    low = {k.lower(): v for k, v in d.items()}
    found: list[Any] = []
    for n in names:
        if n in d and d[n] is not None:
            found.append(d[n])
        elif n.lower() in low and low[n.lower()] is not None:
            found.append(low[n.lower()])
    for v in found:
        if not _blank(v):
            return v
    return found[0] if found else default


WRAPPERS = ("response", "result", "data", "payload", "body")


def _with_siblings(inner: dict[str, Any], outer: dict[str, Any], name: str) -> dict[str, Any]:
    """The named record, with the fields beside it filling what it lacks or leaves blank. A world can send
    {"text": "One meal was missing", "ticket": {"text": "", ...}}: the words are beside the record, not in it
    (Larkspur run 2: every ticket read as empty, so 104 of them went to a person as "unclear")."""
    out = dict(inner)
    for k, v in outer.items():
        if k != name and _blank(out.get(k)) and not _blank(v):
            out[k] = v
    return out


def unwrap(raw: Any, *names: str) -> Any:
    """{order: {...}} -> {...}, also through wrappers such as {status, response: {order: {...}}}. Fields next to
    the named record fill the ones it lacks or leaves blank."""
    cur = raw
    for _ in range(5):
        if not isinstance(cur, dict):
            return cur
        for n in names:
            if isinstance(cur.get(n), dict):
                return _with_siblings(cur[n], cur, n)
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
        return datetime.fromtimestamp(x, DEFAULT_TZ).date()
    s = str(x).strip()
    try:
        if len(s) == 10:
            return date.fromisoformat(s)
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt.astimezone(DEFAULT_TZ).date() if dt.tzinfo else dt.date()
    except ValueError:
        m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
        return date(int(m[1]), int(m[2]), int(m[3])) if m else None


def to_datetime(x: Any) -> datetime | None:
    if x is None or x == "":
        return None
    if isinstance(x, (int, float)):
        return datetime.fromtimestamp(x, DEFAULT_TZ)
    try:
        dt = datetime.fromisoformat(str(x).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=DEFAULT_TZ)
    except ValueError:
        return None


def truthy(x: Any) -> bool:
    if isinstance(x, str):
        return x.strip().lower() in {"true", "yes", "1", "open", "active"}
    if isinstance(x, dict):
        return truthy(pick(x, "open", "status", "active", default=False))
    return bool(x)
