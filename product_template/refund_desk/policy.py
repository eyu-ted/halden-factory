"""Halden Trail's returns policy as data: version 1, and version 2 from the holiday change order.

Every number a decision uses lives here, so a policy change is a data change with a record, not a
code hunt. A ticket uses the policy in force when it was OPENED: old tickets keep old rules, and a
re-sent ticket gets the same decision as the first time.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal


@dataclass(frozen=True)
class Policy:
    version: str
    effective_from: datetime | None  # None: in force from the start
    full_refund_days: int = 30  # R1: day 0 = delivery day; day 30 inside, day 31 outside
    late_return_last_day: int = 60  # R2: credit or exchange up to this day
    defect_cover_days: int = 365  # R3: one year from delivery
    label_fee: Decimal = Decimal("8.00")  # R5: once per return, customer's reason
    approval_limit: Decimal = Decimal("250.00")  # R10: above this waits; exactly this does not
    incomplete_deduction: Decimal = Decimal("0.15")  # R7
    repeat_returns_limit: int = 3  # R11: MORE than this many in the window goes to a person
    repeat_returns_window_days: int = 90
    # v2 (holiday) additions
    holiday_delivered_from: date | None = None
    holiday_delivered_to: date | None = None
    holiday_full_refund_days: int | None = None
    late_credit_bonus: Decimal = Decimal("0")  # R2 credit bonus, applied after the label fee

    def full_window_for(self, delivered: date) -> int:
        if (self.holiday_full_refund_days is not None and self.holiday_delivered_from is not None
                and self.holiday_delivered_to is not None
                and self.holiday_delivered_from <= delivered <= self.holiday_delivered_to):
            return self.holiday_full_refund_days
        return self.full_refund_days


POLICY_V1 = Policy(version="v1", effective_from=None)


def holiday_policy(effective_from: datetime, year: int = 2026) -> Policy:
    """The change order: Nov 15–Dec 31 deliveries get 45 days; late credit +10% after the label fee;
    approval limit drops to $150. Everything else stays the same."""
    return replace(
        POLICY_V1, version="v2", effective_from=effective_from,
        holiday_delivered_from=date(year, 11, 15), holiday_delivered_to=date(year, 12, 31),
        holiday_full_refund_days=45, late_credit_bonus=Decimal("0.10"), approval_limit=Decimal("150.00"),
    )


def policy_for(opened_at: datetime, policies: list[Policy]) -> Policy:
    """The newest policy whose effective_from is at or before the ticket's open time."""
    in_force = [p for p in policies if p.effective_from is None or p.effective_from <= opened_at]
    if not in_force:
        return policies[0]
    return max(in_force, key=lambda p: (p.effective_from is not None, p.effective_from.timestamp() if p.effective_from else 0.0))
