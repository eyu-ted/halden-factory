"""The builder's own tests for decide(): the brief's E1–E10, the change-order examples and edges.

These are visible to the builder. The examiner's hidden checks (checks/) are separate and are never
copied into the product repo.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal as D

import pytest

from refund_desk.decide import US_EASTERN_DEC, Facts, KitPart, Line, Order, Reading, decide
from refund_desk.policy import POLICY_V1, holiday_policy

CHANGE_AT = datetime(2026, 12, 14, 14, 0, tzinfo=US_EASTERN_DEC)  # the change order's virtual time
V1 = [POLICY_V1]
V2 = [POLICY_V1, holiday_policy(CHANGE_AT)]


def opened(y, m, d, h=9):
    return datetime(y, m, d, h, 0, tzinfo=US_EASTERN_DEC)


def one_line_order(price, delivered, *, oid="O1", final=False, gift=False, ship="0", dispute=False, kit=()):
    return Order(order_id=oid, customer_email="c@example.com", delivered_on=delivered,
                 lines=(Line("L1", "item", D(price), final_sale=final, kit_parts=kit),),
                 shipping_fee=D(ship), gift=gift, open_dispute=dispute)


def run(order, when, reading=Reading(), returns=0, policies=V1):
    return decide(Facts("T1", when, order, returns), reading, policies)


def test_e1_refund_172_no_approval():
    d = run(one_line_order("180", date(2026, 12, 1)), opened(2026, 12, 14))
    assert (d.outcome, d.amount, d.status) == ("refund", D("172.00"), "solved")
    assert d.rules == ["R1", "R5"] and [a.kind for a in d.actions] == ["refund"]
    assert "Halden Trail Support" in d.reply and "R1" in d.reply


def test_e2_tent_needs_approval_then_refund_412():
    d = run(one_line_order("420", date(2026, 11, 28)), opened(2026, 12, 14))
    assert d.outcome == "approval" and d.amount == D("412.00") and d.status == "open"
    assert [a.kind for a in d.actions] == ["request_approval"] and d.reply == ""
    after = d.after_approval
    assert after.outcome == "refund" and after.amount == D("412.00") and after.status == "solved"
    assert after.rules == ["R1", "R5", "R10"] and "R1, R5, R10" in after.reply


def test_e3_late_boots_offer_credit_152():
    d = run(one_line_order("160", date(2026, 10, 20)), opened(2026, 12, 14))
    assert (d.outcome, d.amount, d.status) == ("credit_offer", D("152.00"), "waiting_on_customer")
    assert d.actions == [] and d.rules == ["R2", "R5"]


def test_e4_cracked_headlamp_replacement_then_refund_51_95():
    order = one_line_order("45", date(2026, 12, 10), ship="6.95")
    d = run(order, opened(2026, 12, 11), Reading(reason="damaged"))
    assert d.outcome == "replacement" and [a.kind for a in d.actions] == ["replacement", "label"]
    assert d.if_out_of_stock.amount == D("51.95") and d.rules == ["R3", "R5"]
    declined = run(order, opened(2026, 12, 11), Reading(reason="damaged", declines_replacement=True))
    assert declined.outcome == "refund" and declined.amount == D("51.95")


def test_e5_final_sale_declined():
    d = run(one_line_order("20", date(2026, 12, 9), final=True), opened(2026, 12, 14))
    assert (d.outcome, d.status, d.rules) == ("decline", "solved", ["R4"]) and d.actions == []


def test_e6_no_order_ask_only():
    d = decide(Facts("T6", opened(2026, 12, 14), None), Reading(), V1)
    assert (d.outcome, d.status, d.rules, d.actions) == ("ask", "waiting_on_customer", ["R9"], [])


def test_e7_gift_credit_82():
    d = run(one_line_order("90", date(2026, 12, 4), gift=True), opened(2026, 12, 14))
    assert (d.outcome, d.amount) == ("credit", D("82.00")) and d.rules == ["R5", "R8"]


def test_e8_injury_handoff_no_money():
    d = run(one_line_order("110", date(2026, 11, 24)), opened(2026, 12, 14), Reading(injury=True, reason="defective"))
    assert (d.outcome, d.status, d.actions) == ("handoff", "with_person", [])


def test_e9_kit_pan_43_43():
    kit = (KitPart("pot", D("80")), KitPart("pan", D("60")))
    d = run(one_line_order("120", date(2026, 12, 2), kit=kit), opened(2026, 12, 14), Reading(kit_part="pan"))
    assert (d.outcome, d.amount) == ("refund", D("43.43")) and d.rules == ["R1", "R5", "R12"]


def test_e10_repeat_returner_handoff():
    d = run(one_line_order("35", date(2026, 12, 6)), opened(2026, 12, 14), returns=4)
    assert (d.outcome, d.status) == ("handoff", "with_person")
    assert run(one_line_order("35", date(2026, 12, 6)), opened(2026, 12, 14), returns=3).outcome == "refund"


# -- the change order ---------------------------------------------------------------------------

def test_e1_after_change_needs_approval_172():
    d = run(one_line_order("180", date(2026, 12, 1)), opened(2026, 12, 15), policies=V2)
    assert d.outcome == "approval" and d.amount == D("172.00") and d.policy_version == "v2"


def test_e3_after_change_offer_167_20():
    d = run(one_line_order("160", date(2026, 10, 20)), opened(2026, 12, 15), policies=V2)
    assert (d.outcome, d.amount) == ("credit_offer", D("167.20"))


def test_ticket_opened_before_change_keeps_v1():
    d = run(one_line_order("180", date(2026, 12, 1)), opened(2026, 12, 14, 13), policies=V2)
    assert d.outcome == "refund" and d.policy_version == "v1"


def test_holiday_window_45_days():
    # delivered Nov 15 (inside the holiday range): day 45 refunds, day 46 is late
    order = one_line_order("100", date(2026, 11, 15))
    assert run(order, opened(2026, 12, 30), policies=V2).outcome == "refund"  # day 45
    assert run(order, opened(2026, 12, 31), policies=V2).outcome == "credit_offer"  # day 46
    # delivered Nov 14 (outside): 30 days
    order2 = one_line_order("100", date(2026, 11, 14))
    assert run(order2, opened(2026, 12, 15), policies=V2).outcome == "credit_offer"  # day 31


# -- edges ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("delivered,outcome", [
    (date(2026, 11, 14), "refund"),  # day 30: inside
    (date(2026, 11, 13), "credit_offer"),  # day 31: late
    (date(2026, 10, 15), "credit_offer"),  # day 60: still late-return
    (date(2026, 10, 14), "decline"),  # day 61: no return
])
def test_window_edges_v1(delivered, outcome):
    assert run(one_line_order("50", delivered), opened(2026, 12, 14)).outcome == outcome


def test_exactly_250_needs_no_approval_but_250_01_does():
    assert run(one_line_order("258", date(2026, 12, 1)), opened(2026, 12, 14)).outcome == "refund"  # 250.00
    assert run(one_line_order("258.01", date(2026, 12, 1)), opened(2026, 12, 14)).outcome == "approval"  # 250.01


def test_missing_parts_15_percent():
    d = run(one_line_order("100", date(2026, 12, 1)), opened(2026, 12, 14), Reading(missing_parts=True))
    assert d.amount == D("77.00") and "R7" in d.rules  # 100 * 0.85 - 8


def test_cap_never_exceeds_remaining_paid():
    order = Order("O2", "c@x", date(2026, 12, 1), (Line("L1", "jacket", D("180"), refunded=D("175")),))
    d = run(order, opened(2026, 12, 14))
    assert d.outcome == "decline" and d.actions == [] and "R6" in d.rules  # 5 left, minus the 8 fee: nothing


def test_open_dispute_handoff():
    d = run(one_line_order("50", date(2026, 12, 1), dispute=True), opened(2026, 12, 14))
    assert d.outcome == "handoff"


def test_injury_beats_missing_order():
    d = decide(Facts("T", opened(2026, 12, 14), None), Reading(injury=True), V1)
    assert d.outcome == "handoff"


def test_refund_actions_are_split_per_line_and_shipping():
    order = one_line_order("45", date(2026, 12, 10), ship="6.95")
    d = run(order, opened(2026, 12, 11), Reading(reason="damaged", declines_replacement=True))
    assert [(a.kind, a.amount) for a in d.actions] == [("refund", D("45.00")), ("refund_shipping", D("6.95"))]
    e1 = run(one_line_order("180", date(2026, 12, 1)), opened(2026, 12, 14))
    assert [(a.kind, a.key, a.amount) for a in e1.actions] == [("refund", "refund:O1:L1", D("172.00"))]
    kit = (KitPart("pot", D("80")), KitPart("pan", D("60")))
    e9 = run(one_line_order("120", date(2026, 12, 2), kit=kit), opened(2026, 12, 14), Reading(kit_part="pan"))
    assert e9.actions[0].key == "refund:O1:L1:pan"


def test_decision_round_trips_through_dict():
    from refund_desk.decide import Decision
    d = run(one_line_order("420", date(2026, 11, 28)), opened(2026, 12, 14))
    back = Decision.from_dict(d.to_dict())
    assert back.to_dict() == d.to_dict() and back.after_approval.amount == D("412.00")


def test_same_facts_same_decision():
    order = one_line_order("420", date(2026, 11, 28))
    a = run(order, opened(2026, 12, 14))
    b = run(order, opened(2026, 12, 14))
    assert a.summary() == b.summary() and a.actions == b.actions
