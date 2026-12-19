"""What a product's rules return: a Plan of world writes, written by the builder's pure decide(). Harness-owned.

A Plan says what to do for one request (a ticket, a booking, a claim ...): the steps (world writes, each with a
business key), an approval to ask for first when needed, the reply to the customer, an internal note and the
final status, and the rules it rests on. The engine carries it out; the money guard checks every money step.

Keys: a step's key names the business action ("refund:<order>:<line>"), never the request. The engine claims
the key in the store before calling the world and sends it as the idempotency_key, so the same action is done
once across retries, re-sent requests and versions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

CENT = Decimal("0.01")


def money(x: Decimal | int | float | str) -> Decimal:
    """An amount in major units (dollars), rounded half up to the cent."""
    return Decimal(str(x)).quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass
class Step:
    kind: str  # money | write (any other world change)
    tool: str  # the world tool (its name from world_tools.json)
    args: dict[str, Any]  # values by meaning; build_args fills the tool's schema from them
    key: str  # the business action's key: sent as idempotency_key, claimed once
    amount: Decimal | None = None  # money steps: the amount moved, in major units (the guard checks it)
    cap: Decimal | None = None  # money steps: the most this step may move (what is left to pay)
    if_required: dict[str, Any] = field(default_factory=dict)  # values sent only if the tool's schema requires them
    on_error: dict[str, "Plan"] = field(default_factory=dict)  # a refusal code -> what to do instead
    by_hand: str = ""  # no such tool, or arguments we cannot fill: this note goes to a person instead
    optional_note: str = ""  # a refusal does not fail the request: this note goes to a person

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "tool": self.tool, "args": _plain(self.args), "key": self.key,
                "amount": _s(self.amount), "cap": _s(self.cap), "if_required": _plain(self.if_required),
                "on_error": {k: v.to_dict() for k, v in self.on_error.items()}, "by_hand": self.by_hand,
                "optional_note": self.optional_note}

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Step":
        return Step(kind=d["kind"], tool=d["tool"], args=_unplain(d.get("args") or {}), key=d["key"],
                    amount=_d(d.get("amount")), cap=_d(d.get("cap")), if_required=_unplain(d.get("if_required") or {}),
                    on_error={k: Plan.from_dict(v) for k, v in (d.get("on_error") or {}).items()},
                    by_hand=d.get("by_hand", ""), optional_note=d.get("optional_note", ""))


@dataclass
class Approval:
    amount: Decimal  # what a person is asked to approve, in major units
    reason: str  # what they read: the request, the amount, the rules
    key: str  # business key of the approval request ("approval:refund:<order>:<line>")
    then: "Plan"  # what to do once approved (its money must not exceed `amount`)
    subject: str = ""  # what the approval is about (a ticket or an order id); default: the request's subject
    args: dict[str, Any] = field(default_factory=dict)  # more values for the approval tool (an order id ...)

    def to_dict(self) -> dict[str, Any]:
        return {"amount": _s(self.amount), "reason": self.reason, "key": self.key, "then": self.then.to_dict(),
                "subject": self.subject, "args": _plain(self.args)}

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Approval":
        return Approval(amount=_d(d["amount"]) or Decimal(0), reason=d["reason"], key=d["key"],
                        then=Plan.from_dict(d["then"]), subject=d.get("subject", ""),
                        args=_unplain(d.get("args") or {}))


@dataclass
class Plan:
    outcome: str  # a short word: refund, credit, decline, ask, handoff, approval ...
    rules: list[str]  # the rule ids it rests on (from the mold)
    steps: list[Step] = field(default_factory=list)
    reply: str = ""  # to the customer
    status: str = ""  # the request's final status, in the product's words (the tool's enum)
    note: str = ""  # internal note for the team
    approval: Approval | None = None  # ask first; the steps of `approval.then` run once approved
    amount: Decimal | None = None  # the plan's total money, major units (default: the sum of its money steps)
    policy_version: str = ""

    def money_total(self) -> Decimal:
        if self.amount is not None:
            return self.amount
        return sum((s.amount or Decimal(0) for s in self.steps if s.kind == "money"), Decimal(0))

    def moves_money(self) -> bool:
        return self.approval is not None or any(s.kind == "money" for s in self.steps)

    def acts(self) -> bool:
        """It changes the world beyond a reply (steps or an approval): a second request about the same business
        thing then gets this same plan."""
        return self.approval is not None or bool(self.steps)

    def summary(self) -> str:
        amt = f" ${self.amount}" if self.amount is not None else ""
        pol = f" (policy {self.policy_version})" if self.policy_version else ""
        return f"{self.outcome}{amt} [{', '.join(self.rules)}] -> {self.status or 'no status'}{pol}"

    def to_dict(self) -> dict[str, Any]:
        return {"outcome": self.outcome, "rules": list(self.rules), "steps": [s.to_dict() for s in self.steps],
                "reply": self.reply, "status": self.status, "note": self.note,
                "approval": self.approval.to_dict() if self.approval else None, "amount": _s(self.amount),
                "policy_version": self.policy_version}

    @staticmethod
    def from_dict(d: dict[str, Any] | None) -> "Plan | None":
        if not d:
            return None
        return Plan(outcome=d["outcome"], rules=list(d.get("rules") or []),
                    steps=[Step.from_dict(s) for s in d.get("steps") or []], reply=d.get("reply", ""),
                    status=d.get("status", ""), note=d.get("note", ""),
                    approval=Approval.from_dict(d["approval"]) if d.get("approval") else None,
                    amount=_d(d.get("amount")), policy_version=d.get("policy_version", ""))


class Skip:
    """gather() found nothing to do for this request (for example a ticket merged into another one)."""

    def __init__(self, reason: str) -> None:
        self.reason = reason


def _s(x: Decimal | None) -> str | None:
    return None if x is None else str(x)


def _d(x: Any) -> Decimal | None:
    return None if x is None or x == "" else Decimal(str(x))


def _plain(d: dict[str, Any]) -> dict[str, Any]:
    return {k: ({"$dec": str(v)} if isinstance(v, Decimal) else v) for k, v in d.items()}


def _unplain(d: dict[str, Any]) -> dict[str, Any]:
    return {k: (Decimal(v["$dec"]) if isinstance(v, dict) and set(v) == {"$dec"} else v) for k, v in d.items()}
