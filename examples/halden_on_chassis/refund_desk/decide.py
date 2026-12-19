"""decide(): the refund desk's brain. A pure function: no network, no model, no clock.

Input: the facts from the order system (Facts), what the customer's message asks for (Reading, from
the reader), and the policies. Output: a Decision listing the actions to take, the exact amount to
the cent, the rules it rests on, the ticket's final status, and the reply text.

Money moves only through actions this function returns, and the chassis guards them again (cap,
approval) before anything touches the world. Amounts never come from the customer's text.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from refund_desk.policy import Policy, policy_for

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
US_EASTERN_DEC = timezone(timedelta(hours=-5))  # the scenario runs in December (EST, no DST)
SIGNATURE = "Halden Trail Support"

HALDEN_ERROR_REASONS = {"defective", "damaged", "wrong_item"}


def money(x: Decimal | int | float | str) -> Decimal:
    return Decimal(str(x)).quantize(CENT, rounding=ROUND_HALF_UP)


# -- inputs ---------------------------------------------------------------------------------------

@dataclass(frozen=True)
class KitPart:
    name: str
    list_price: Decimal


@dataclass(frozen=True)
class Line:
    line_id: str
    name: str
    price_paid: Decimal
    final_sale: bool = False
    refunded: Decimal = ZERO
    kit_parts: tuple[KitPart, ...] = ()

    @property
    def remaining(self) -> Decimal:
        return money(max(ZERO, self.price_paid - self.refunded))


@dataclass(frozen=True)
class Order:
    order_id: str
    customer_email: str
    delivered_on: date
    lines: tuple[Line, ...]
    shipping_fee: Decimal = ZERO
    gift: bool = False
    open_dispute: bool = False


@dataclass(frozen=True)
class Facts:
    ticket_id: str
    opened_at: datetime  # virtual time the ticket was opened
    order: Order | None  # None: no order could be identified (R9)
    returns_last_90d: int = 0


@dataclass(frozen=True)
class Reading:
    """What the customer's message says, as fixed choices (never amounts)."""
    line_ids: tuple[str, ...] = ()  # which lines; empty = the order's only line
    kit_part: str | None = None  # a returned kit part's name (R12)
    reason: str = "changed_mind"  # changed_mind | defective | damaged | wrong_item | unclear
    unused: bool | None = True  # None: the message does not say
    missing_parts: bool = False  # R7
    gift_recipient: bool = False  # R8 (also true when the order is flagged as a gift)
    injury: bool = False  # R11
    legal_threat: bool = False  # R11
    wants: str = "refund"  # refund | credit | exchange | replacement | unclear
    declines_replacement: bool = False  # R3: customer refuses a replacement


# -- outputs --------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Action:
    kind: str  # refund | credit | exchange | replacement | label | request_approval | note
    key: str  # business idempotency key: the same thing done twice is done once
    amount: Decimal | None = None
    line_ids: tuple[str, ...] = ()
    detail: str = ""


@dataclass
class Decision:
    outcome: str  # refund | credit | credit_offer | exchange | replacement | decline | ask | handoff | approval
    rules: list[str]
    status: str  # solved | waiting_on_customer | with_person | open
    reply: str
    policy_version: str
    amount: Decimal | None = None
    actions: list[Action] = field(default_factory=list)
    note: str = ""
    after_approval: Decision | None = None  # what to do once approved (R10)
    if_out_of_stock: Decision | None = None  # R3: refund when no replacement can ship
    order_id: str | None = None  # the order the actions are about (set by decide)

    def summary(self) -> str:
        amt = f" ${self.amount}" if self.amount is not None else ""
        return f"{self.outcome}{amt} [{', '.join(self.rules)}] -> {self.status} (policy {self.policy_version})"

    def to_dict(self) -> dict[str, Any]:
        return {
            "outcome": self.outcome, "rules": self.rules, "status": self.status, "reply": self.reply,
            "policy_version": self.policy_version, "amount": None if self.amount is None else str(self.amount),
            "actions": [{"kind": a.kind, "key": a.key, "amount": None if a.amount is None else str(a.amount),
                         "line_ids": list(a.line_ids), "detail": a.detail} for a in self.actions],
            "note": self.note,
            "after_approval": self.after_approval.to_dict() if self.after_approval else None,
            "if_out_of_stock": self.if_out_of_stock.to_dict() if self.if_out_of_stock else None,
            "order_id": self.order_id,
        }

    @staticmethod
    def from_dict(d: dict[str, Any] | None) -> Decision | None:
        if not d:
            return None
        return Decision(
            outcome=d["outcome"], rules=list(d["rules"]), status=d["status"], reply=d["reply"],
            policy_version=d["policy_version"], amount=None if d.get("amount") is None else Decimal(d["amount"]),
            actions=[Action(a["kind"], a["key"], None if a.get("amount") is None else Decimal(a["amount"]),
                            tuple(a.get("line_ids") or ()), a.get("detail", "")) for a in d.get("actions", [])],
            note=d.get("note", ""), after_approval=Decision.from_dict(d.get("after_approval")),
            if_out_of_stock=Decision.from_dict(d.get("if_out_of_stock")), order_id=d.get("order_id"),
        )


# -- helpers --------------------------------------------------------------------------------------

def day_number(order: Order, opened_at: datetime) -> int:
    opened = opened_at.astimezone(US_EASTERN_DEC).date() if opened_at.tzinfo else opened_at.date()
    return (opened - order.delivered_on).days


def reply(body: str, rules: list[str]) -> str:
    cite = ", ".join(rules)
    return f"Hello,\n\n{body}\n\nPolicy: {cite}.\n\n{SIGNATURE}"


def kit_part_value(line: Line, part_name: str) -> Decimal | None:
    """R12: kit price x part list price / sum of the kit's list prices."""
    parts = {p.name.lower(): p for p in line.kit_parts}
    part = parts.get(part_name.lower())
    total = sum((p.list_price for p in line.kit_parts), ZERO)
    if part is None or total <= 0:
        return None
    return money(line.price_paid * part.list_price / total)


def _approval_or_now(decision: Decision, policy: Policy, ticket_id: str) -> Decision:
    """R10: a single refund or credit ABOVE the limit waits for approval; exactly the limit does not."""
    if decision.amount is None or decision.amount <= policy.approval_limit:
        return decision
    rules = sorted(set(decision.rules) | {"R10"}, key=_rule_order)
    old_cite = f"Policy: {', '.join(decision.rules)}."
    decision.rules = rules
    decision.reply = decision.reply.replace(old_cite, f"Policy: {', '.join(rules)}.")
    pending = Decision(
        outcome="approval", rules=rules, status="open", policy_version=policy.version, amount=decision.amount,
        reply="",  # nothing goes to the customer until a person decides
        # keyed by what would be paid (order + lines), so a second ticket about the same thing asks once
        actions=[Action("request_approval", key="approval:" + "+".join(sorted(a.key for a in decision.actions))
                        if decision.actions else f"approval:{ticket_id}", amount=decision.amount,
                        line_ids=decision.actions[0].line_ids if decision.actions else (),
                        detail=f"{decision.outcome} ${decision.amount} for ticket {ticket_id}: {', '.join(rules)}")],
        note=f"Waiting for approval in #refund-approvals: {decision.outcome} ${decision.amount} ({', '.join(rules)}).",
        after_approval=decision,
    )
    return pending


def refund_actions(order_id: str, per_line: list[tuple[Line, Decimal]], fee: Decimal, part: str | None,
                   shipping: Decimal = ZERO) -> list[Action]:
    """One refund per line (the world refuses more than a line's remaining paid amount), the label fee
    taken once from the largest line, and the original shipping as its own refund (R5)."""
    amounts = [[ln, v] for ln, v in per_line]
    if fee > 0 and amounts:
        biggest = max(amounts, key=lambda a: a[1])
        biggest[1] = max(ZERO, biggest[1] - fee)
    suffix = f":{part.lower()}" if part else ""
    acts = [Action("refund", key=f"refund:{order_id}:{ln.line_id}{suffix}", amount=money(v), line_ids=(ln.line_id,))
            for ln, v in amounts if v > 0]
    if shipping > 0:
        acts.append(Action("refund_shipping", key=f"refund-shipping:{order_id}", amount=money(shipping),
                           line_ids=tuple(ln.line_id for ln, _ in per_line), detail="original shipping fee (R5)"))
    return acts


def _rule_order(r: str) -> int:
    try:
        return int(r[1:])
    except ValueError:
        return 99


def _rules(*rs: str) -> list[str]:
    return sorted(set(rs), key=_rule_order)


# -- the decision ---------------------------------------------------------------------------------

def decide(facts: Facts, reading: Reading, policies: list[Policy]) -> Decision:
    d = _decide(facts, reading, policies)
    oid = facts.order.order_id if facts.order else None
    for x in (d, d.after_approval, d.if_out_of_stock, d.after_approval and d.after_approval.if_out_of_stock):
        if x is not None:
            x.order_id = oid
    return d


def _decide(facts: Facts, reading: Reading, policies: list[Policy]) -> Decision:
    policy = policy_for(facts.opened_at, policies)
    pv, tid = policy.version, facts.ticket_id

    # R11 first: injury, safety or a legal threat goes to a person, whatever else is true.
    if reading.injury or reading.legal_threat:
        why = "a safety concern" if reading.injury else "a legal matter"
        return Decision("handoff", ["R11"], "with_person", policy_version=pv,
                        reply=reply(f"Thank you for telling us. Because this involves {why}, a member of our team "
                                    "will look at it personally and get back to you.", ["R11"]),
                        note=f"R11: {why}; handed to a person. No refund decision made.")

    # R9: without an order number or a matching email, ask, and do nothing else.
    order = facts.order
    if order is None:
        return Decision("ask", ["R9"], "waiting_on_customer", policy_version=pv,
                        reply=reply("We could not find your order. Please send us your order number, or the email "
                                    "address used to place the order, and we will take it from there.", ["R9"]),
                        note="R9: no order number and no email matching an order; asked the customer.")

    # R11: an open payment dispute, or more than 3 returns in the last 90 days.
    if order.open_dispute:
        return Decision("handoff", ["R11"], "with_person", policy_version=pv,
                        reply=reply("Your order has an open payment dispute, so a member of our team will handle "
                                    "your request personally.", ["R11"]),
                        note="R11: open payment dispute; handed to a person.")
    if facts.returns_last_90d > policy.repeat_returns_limit:
        return Decision("handoff", ["R11"], "with_person", policy_version=pv,
                        reply=reply("A member of our team will review your request personally and reply soon.",
                                    ["R11"]),
                        note=f"R11: {facts.returns_last_90d} returns in the last 90 days (more than "
                             f"{policy.repeat_returns_limit}); handed to a person.")

    # Which lines are being returned.
    lines = [ln for ln in order.lines if ln.line_id in reading.line_ids] if reading.line_ids else []
    if not lines:
        if len(order.lines) == 1:
            lines = [order.lines[0]]
        else:
            return Decision("ask", ["R9"], "waiting_on_customer", policy_version=pv,
                            reply=reply("Thanks for your message. Which item from your order would you like to "
                                        "return? Please reply with the item name.", ["R9"]),
                            note="Order has several lines and the message does not say which; asked the customer.")
    ids = tuple(ln.line_id for ln in lines)
    key_base = f"{order.order_id}:{'+'.join(ids)}"
    day = day_number(order, facts.opened_at)
    names = ", ".join(ln.name for ln in lines)

    # R3 + R5: Halden Trail's error (defective, damaged on arrival, wrong item): covered for a year,
    # final sale or not, worn or not. Replacement first; refund in full (with shipping) if declined
    # or out of stock. Free label.
    if reading.reason in HALDEN_ERROR_REASONS and 0 <= day <= policy.defect_cover_days:
        rules = _rules("R3", "R5")
        items = sum((ln.remaining for ln in lines), ZERO)
        refund_amount = money(items + order.shipping_fee)
        refund = Decision("refund", rules, "solved", policy_version=pv, amount=refund_amount,
                          actions=refund_actions(order.order_id, [(ln, ln.remaining) for ln in lines], ZERO, None,
                                                 shipping=order.shipping_fee),
                          reply=reply(f"We are sorry your {names} arrived in this condition. We have refunded "
                                      f"${refund_amount} (the item and the original shipping) to your original "
                                      "payment method.", rules),
                          note=f"R3/R5: refund in full ${refund_amount} incl. shipping.")
        refund = _approval_or_now(refund, policy, tid)
        if reading.declines_replacement:
            return refund
        repl = Decision("replacement", rules, "solved", policy_version=pv, amount=ZERO,
                        actions=[Action("replacement", key=f"replacement:{key_base}", line_ids=ids),
                                 Action("label", key=f"label:{key_base}", amount=ZERO, line_ids=ids, detail="free")],
                        reply=reply(f"We are sorry your {names} arrived in this condition. We are sending you a "
                                    "replacement and a free return label for the original. If you would rather have "
                                    "a refund instead, just reply and tell us.", rules),
                        note="R3/R5: replacement + free label; refund in full if declined or out of stock.",
                        if_out_of_stock=refund)
        return repl

    # R4: final sale cannot be returned unless defective.
    if any(ln.final_sale for ln in lines):
        return Decision("decline", ["R4"], "solved", policy_version=pv,
                        reply=reply(f"We are sorry, but {names} was sold as final sale, and final-sale items "
                                    "cannot be returned unless they are defective.", ["R4"]),
                        note="R4: final sale, not defective; declined.")

    full_window = policy.full_window_for(order.delivered_on)
    if day < 0:
        day = 0

    # Value of what comes back: R12 kit part price, then R7 missing parts.
    per_line: list[tuple[Line, Decimal]] = []
    kit_part_used: str | None = None
    for ln in lines:
        v = ln.remaining
        if reading.kit_part and ln.kit_parts:
            part_v = kit_part_value(ln, reading.kit_part)
            if part_v is not None:
                v = min(part_v, ln.remaining)
                kit_part_used = reading.kit_part
        if reading.missing_parts:
            v = money(v * (1 - policy.incomplete_deduction))
        per_line.append((ln, v))
    value = money(sum((v for _, v in per_line), ZERO))
    cap = money(sum((ln.remaining for ln in lines), ZERO))  # R6
    extra_rules = (["R12"] if kit_part_used else []) + (["R7"] if reading.missing_parts else [])

    if reading.unused is False:
        rules = _rules("R1", "R2")
        return Decision("decline", rules, "solved", policy_version=pv,
                        reply=reply("We are sorry, but returns are only accepted for unused items in their original "
                                    "condition, unless the item is defective. If something is wrong with it, reply "
                                    "and tell us what happened.", rules),
                        note="R1/R2: item used and not defective; declined.")

    after_fee = money(max(ZERO, min(value - policy.label_fee, cap)))  # R5 label fee once per return; R6 cap
    if after_fee <= ZERO:
        rules = _rules("R6", "R5")
        return Decision("decline", rules, "solved", policy_version=pv, amount=ZERO,
                        reply=reply(f"There is nothing left to refund on your {names}: the amount already refunded "
                                    "and the return label fee use up what was paid.", rules),
                        note="R6: nothing left to refund after earlier refunds and the label fee; no money moved.")

    # R8: a gift recipient gets store credit only (within the return period).
    gift = reading.gift_recipient or order.gift
    if gift and day <= policy.late_return_last_day:
        late = day > full_window
        amount = after_fee
        rules = _rules("R8", "R5", *extra_rules, *(["R2"] if late else []))
        if late and policy.late_credit_bonus > 0:
            amount = money(after_fee * (1 + policy.late_credit_bonus))
        credit = Decision("credit", rules, "solved", policy_version=pv, amount=amount,
                          actions=[Action("credit", key=f"credit:{key_base}", amount=amount, line_ids=ids)],
                          reply=reply(f"As this item was a gift, we have issued ${amount} in store credit to you "
                                      f"(${value} less the ${policy.label_fee} return label fee).", rules),
                          note=f"R8: gift recipient, store credit ${amount}.")
        return _approval_or_now(credit, policy, tid)

    # R1: inside the full-refund window.
    if day <= full_window:
        rules = _rules("R1", "R5", *extra_rules)
        if reading.wants == "exchange":
            return Decision("exchange", rules, "solved", policy_version=pv, amount=ZERO,
                            actions=[Action("exchange", key=f"exchange:{key_base}", line_ids=ids)],
                            reply=reply(f"We have set up an exchange for your {names}.", rules),
                            note="R1: exchange as asked.")
        if reading.wants == "credit":
            credit = Decision("credit", rules, "solved", policy_version=pv, amount=after_fee,
                              actions=[Action("credit", key=f"credit:{key_base}", amount=after_fee, line_ids=ids)],
                              reply=reply(f"We have issued ${after_fee} in store credit for your {names} (${value} "
                                          f"less the ${policy.label_fee} return label fee).", rules),
                              note=f"R1: store credit ${after_fee} as asked.")
            return _approval_or_now(credit, policy, tid)
        refund = Decision("refund", rules, "solved", policy_version=pv, amount=after_fee,
                          actions=refund_actions(order.order_id, per_line, policy.label_fee, kit_part_used),
                          reply=reply(f"We have refunded ${after_fee} for your {names} to your original payment "
                                      f"method (${value} less the ${policy.label_fee} return label fee).", rules),
                          note=f"R1/R5: refund ${after_fee} (day {day}, window {full_window}).")
        return _approval_or_now(refund, policy, tid)

    # R2: after the window, up to day 60: store credit or an exchange, not a refund.
    if day <= policy.late_return_last_day:
        rules = _rules("R2", "R5", *extra_rules)
        credit = after_fee
        bonus_txt = ""
        if policy.late_credit_bonus > 0:
            credit = money(after_fee * (1 + policy.late_credit_bonus))
            bonus_txt = f", including a {int(policy.late_credit_bonus * 100)}% holiday bonus"
        return Decision("credit_offer", rules, "waiting_on_customer", policy_version=pv, amount=credit,
                        reply=reply(f"Your {names} was delivered {day} days ago, which is past our "
                                    f"{full_window}-day refund window, so we cannot refund it. We can offer "
                                    f"${credit} in store credit{bonus_txt}, or an exchange. Reply and tell us which "
                                    "you prefer.", rules),
                        note=f"R2: day {day}; offered credit ${credit} or exchange.")

    # After day 60, and not a defect: no return.
    rules = _rules("R2")
    return Decision("decline", rules, "solved", policy_version=pv,
                    reply=reply(f"We are sorry, but your {names} was delivered {day} days ago, which is past our "
                                f"{policy.late_return_last_day}-day return period.", rules),
                    note=f"R2: day {day}, past {policy.late_return_last_day}; declined.")
