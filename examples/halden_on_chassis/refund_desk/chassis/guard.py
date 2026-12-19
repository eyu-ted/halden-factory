"""The money guard: the last check before money moves, whatever the rules said. Harness-owned.

It refuses a money step when
  - its amount is negative, or more than the step's cap (what is left to pay on that line);
  - the plan's total is above the approval limit (from the mold's policy) and no approval is on record (the total
    is the larger of the plan's stated amount and what its money steps pay: rehearsal-5 stated $250 and paid
    $258 past a $250 limit);
  - on the approved path, the plan's total is more than the amount the person approved.
The rules should never produce such a plan. The guard exists for the day they do.
"""

from __future__ import annotations

from decimal import Decimal

from .plan import Plan, Step


def check(step: Step, plan: Plan, limit: Decimal | None, approved: bool,
          approved_amount: Decimal | None = None) -> str | None:
    """None when the step may run, else the reason it may not."""
    if step.kind != "money" or step.amount is None:
        return None
    if step.amount < 0:
        return f"a negative amount (${step.amount})"
    if step.cap is not None and step.amount > step.cap:
        return f"${step.amount} is more than the ${step.cap} left to pay"
    moving = sum((s.amount or Decimal(0) for s in plan.steps if s.kind == "money"), Decimal(0))
    total = max(plan.money_total(), moving)  # what the steps really pay, even when the plan states less
    if not approved and limit is not None and total > limit:
        return f"${total} is above the approval limit ${limit} and no approval is on record"
    if approved and approved_amount is not None and total > approved_amount:
        return f"${total} is more than the ${approved_amount} that was approved"
    return None
