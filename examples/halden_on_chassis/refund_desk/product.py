"""Halden Trail's refund desk as a product module on the chassis (see refund_desk/chassis/CHASSIS.md).

    gather  : ticket (merged? -> skip) -> order (by id, else the customer's one order) -> returns in 90 days
    read    : Halden's reader (model + keywords), and an order flagged as a gift makes the customer a recipient
    decide  : refund_desk.decide (the rules R1-R12, pure) -> to_plan (Decision -> chassis Plan of Steps)
    keys    : order + lines + kit part, so a second ticket about the same lines gets the same plan

The chassis does the rest: claimed keys, the money guard, approvals, retries, reply / note / status.
"""

from __future__ import annotations

import asyncio
import dataclasses
from datetime import datetime
from pathlib import Path
from typing import Any

from refund_desk import adapter as A
from refund_desk.chassis import logs
from refund_desk.chassis.plan import Approval, Plan, Skip, Step
from refund_desk.chassis.world import WorldError
from refund_desk.decide import US_EASTERN_DEC, Decision, Facts, Line
from refund_desk.decide import decide as halden_decide
from refund_desk.mold import policies_from_mold  # noqa: F401 - typed Halden policies (used by build_engine)
from refund_desk.reader import Reader, keyword_reading

REQUEST_KINDS = {"ticket.created"}
SUBJECT_ARG = "ticket_id"
TOOLS = {"reply": "helpdesk_reply", "note": "helpdesk_note", "status": "helpdesk_set_status",
         "approval": "teamchat_request_approval"}
STATUS = {"done": "solved", "waiting": "waiting_on_customer", "person": "with_person"}
APPROVAL_CHANNEL = "refund-approvals"  # the team chat tools take the channel name without the # (Sam, q13)
EVENT_KINDS = {"refund.settled"}
FINAL_STATUSES = {"solved", "waiting_on_customer", "with_person"}  # "open" is not set: the ticket stays as it is


@dataclasses.dataclass
class Gathered:
    facts: Facts
    subject_line: str
    body: str
    email: str | None
    customer: str | None

    @property
    def lines(self) -> tuple[Line, ...]:
        return self.facts.order.lines if self.facts.order else ()


def parse_now(x: Any) -> datetime:
    return A.to_datetime(x) or datetime.now(US_EASTERN_DEC)


def subject_of(kind: str, payload: dict[str, Any]) -> str:
    return str(A.pick(payload, "ticket_id", "id", "ticket", default="") or "")


# -- gather ---------------------------------------------------------------------------------------------

async def gather(ctx: Any, kind: str, payload: dict[str, Any], now: Any) -> Gathered | Skip:
    tid = ctx.subject
    ticket = A.norm_ticket(await ctx.call("helpdesk_get_ticket", {"ticket_id": tid}))
    if ticket.get("merged_into"):  # the ticket it was merged into carries the request
        ctx.log({"event": "merged_ticket", "merged_into": ticket["merged_into"]})
        return Skip(f"merged into {ticket['merged_into']}")
    # the world says its amounts are in cents ("Amounts in cents"): read them as minor units
    cents = "cents" in str((ctx.tools.get("payments_get_order") or {}).get("description", "")).lower()
    customer = ticket.get("customer_id") or A.pick(payload, "customer_id", "customer", default=None)
    opened_at = ticket["opened_at"] or A.to_datetime(A.pick(payload, "created_at", "opened_at")) or parse_now(now)
    order_id = A.pick(payload, "order_id", default=None) or ticket["order_id"]
    email = ticket["email"] or A.pick(payload, "email", "customer_email", default=None)
    text = f"{ticket['subject']}\n{ticket['body']}"
    order = await get_order(ctx, str(order_id), cents) if order_id else None
    if order is None and (customer or email):
        order = await find_order(ctx, customer or email, text, email, cents)
    email = email or (order.customer_email if order else None)
    returns = 0
    if order is not None and (customer or email):
        returns = A.count_returns(await ctx.call("helpdesk_customer_returns", {
            "customer_id": customer or email, "email": email, "days": 90, "ticket_id": tid}))
    return Gathered(Facts(tid, opened_at, order, returns), ticket["subject"], ticket["body"], email, customer)


async def get_order(ctx: Any, order_id: str, cents: bool) -> Any:
    try:
        raw = await ctx.call("payments_get_order", {"order_id": order_id})
    except WorldError as exc:
        if exc.retryable:
            raise
        ctx.log({"event": "order_not_found", "order_id": order_id, "error": str(exc)[:300]})
        return None
    order = A.norm_order(raw, cents=cents)
    if order is None:
        ctx.log({"event": "order_unreadable", "order_id": order_id, "raw": logs.redact(raw)})
    return order


async def find_order(ctx: Any, who: str, text: str, email: str | None, cents: bool) -> Any:
    """The customer's one order (by customer id or email); several: the one the message names."""
    try:
        ids = A.order_ids_of(await ctx.call("payments_find_orders", {"query": who, "email": email or who}))
    except WorldError as exc:
        if exc.retryable:
            raise
        return None
    orders = [o for o in [await get_order(ctx, i, cents) for i in ids] if o is not None]
    if email:
        orders = [o for o in orders if not o.customer_email or o.customer_email.lower() == email.lower()]
    if len(orders) == 1:
        return orders[0]
    low = text.lower()
    named = [o for o in orders if any(ln.name and ln.name.lower() in low for ln in o.lines)]
    return named[0] if len(named) == 1 else None  # several or none: R9 asks the customer


def describe(g: Gathered) -> dict[str, Any]:
    f = g.facts
    return {"order_id": f.order.order_id if f.order else None, "opened_at": f.opened_at.isoformat(),
            "returns_90d": f.returns_last_90d}


# -- read -----------------------------------------------------------------------------------------------

async def read(ctx: Any, g: Gathered, reader: Reader | None) -> tuple[Any, str]:
    if reader is None:
        reading, source = keyword_reading(f"{g.subject_line}\n{g.body}".strip(), g.lines), "keywords"
    else:
        reading, source = await asyncio.to_thread(reader.read, g.subject_line, g.body, g.lines)
    if g.facts.order is not None and g.facts.order.gift and not reading.gift_recipient:
        reading = dataclasses.replace(reading, gift_recipient=True)
    return reading, source


def make_reader(env: dict[str, str], log_dir: Path) -> Reader:
    from refund_desk.reader import gemini_model_fn
    model_fn = None
    if env.get("GEMINI_API_KEY"):
        model_fn = gemini_model_fn(env["GEMINI_API_KEY"], env.get("GEMINI_MODEL", "gemini-3.5-flash-lite"))
    return Reader(model_fn, on_call=lambda rec: logs.append(Path(log_dir) / "model_calls.jsonl", rec))


# -- decide ---------------------------------------------------------------------------------------------

def decide(g: Gathered, reading: Any, policies: list[Any]) -> Plan:
    return to_plan(halden_decide(g.facts, reading, policies), g)


def business_key(g: Gathered, reading: Any) -> str | None:
    order = g.facts.order
    if order is None:
        return None
    ids = "+".join(sorted(reading.line_ids)) or (g.lines[0].line_id if len(g.lines) == 1 else "?")
    return f"{order.order_id}:{ids}:{(reading.kit_part or '').lower()}"


def to_plan(d: Decision | None, g: Gathered) -> Plan:
    if d is None:
        return Plan("nothing", [])
    tid = g.facts.ticket_id
    approval = None
    steps: list[Step] = []
    for act in d.actions:
        if act.kind == "request_approval":
            summary = (f"Approval needed: {act.detail}. Order {d.order_id}. Rules {', '.join(d.rules)} "
                       f"(policy {d.policy_version}).")
            approval = Approval(amount=act.amount or d.amount, reason=summary, key=act.key,
                                then=to_plan(d.after_approval, g), subject=tid, args={"order_id": d.order_id})
            break
        steps.append(step_for(act, d, g))
    return Plan(outcome=d.outcome, rules=list(d.rules), steps=steps, reply=d.reply,
                status=d.status if d.status in FINAL_STATUSES else "", note=d.note, approval=approval,
                amount=d.amount, policy_version=d.policy_version)


def step_for(act: Any, d: Decision, g: Gathered) -> Step:
    tid, oid = g.facts.ticket_id, d.order_id
    ids = ", ".join(act.line_ids)
    first = act.line_ids[0] if act.line_ids else None
    line = next((ln for ln in g.lines if ln.line_id == first), None)
    base = {"order_id": oid, "ticket_id": tid}
    if act.kind == "refund":
        return Step("money", "payments_refund", {**base, "line_id": first, "amount": act.amount,
                                                 "reason": d.note[:200] or d.outcome},
                    act.key, amount=act.amount, cap=line.remaining if line else None,
                    by_hand=f"refund ${act.amount} on line {ids}")
    if act.kind == "refund_shipping":  # R5: the original shipping, on its own (on line SHIP if the tool needs one)
        return Step("money", "payments_refund", {**base, "amount": act.amount, "reason": "original shipping fee (R5)"},
                    act.key, amount=act.amount,
                    cap=g.facts.order.shipping_fee if g.facts.order else None, if_required={"line_id": "SHIP"},
                    optional_note=f"Could not refund the original shipping fee ${act.amount} (R5) automatically; "
                                  "a person should refund it by hand.")
    if act.kind == "credit":
        return Step("money", "payments_credit", {**base, "line_id": first, "amount": act.amount, "email": g.email,
                                                 "customer_id": g.customer or g.email,
                                                 "reason": d.note[:200] or d.outcome},
                    act.key, amount=act.amount, by_hand=f"store credit ${act.amount} for line {ids}")
    if act.kind == "replacement":
        fallback = {"out_of_stock": to_plan(d.if_out_of_stock, g)} if d.if_out_of_stock is not None else {}
        return Step("write", "payments_replacement", {**base, "line_id": first}, act.key, on_error=fallback,
                    by_hand=act.detail or f"replacement for line {ids}")
    if act.kind == "exchange":  # the world may need a sku we cannot know (size/colour): a person picks it
        return Step("write", "payments_exchange", {**base, "line_id": first}, act.key,
                    by_hand=f"exchange of line {ids} (pick the new size or colour)")
    if act.kind == "label":
        return Step("write", "payments_label", {**base, "line_id": first, "free": True}, act.key,
                    by_hand=f"a free return label for line {ids}")
    return Step("write", act.kind, {**base, "line_id": first}, act.key, by_hand=act.detail or f"{act.kind} for line {ids}")


def refusal_code(step: Step, raw: Any) -> str | None:
    """Halden's world says out of stock in several shapes (adapter.out_of_stock reads them all)."""
    if "out_of_stock" in step.on_error and A.out_of_stock(raw):
        return "out_of_stock"
    return None


def on_rejected(subject: str, approval_id: str) -> Plan:
    text = ("Hello,\n\nThank you for your patience. Our team has reviewed your request and a member of the "
            "team will contact you about the next steps.\n\nPolicy: R10.\n\nHalden Trail Support")
    return Plan("handoff", ["R10"], reply=text, status="with_person",
                note=f"Approval {approval_id} was rejected; the request is with a person (default D2).")
