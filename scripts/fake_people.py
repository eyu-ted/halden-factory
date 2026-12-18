"""The four Halden Trail people, replayed from what they really said in ranked runs 1-4 (conversations/).

For rehearsing discovery as if Halden were an unknown client: the harness gets only the request and `view`
(people, roles, suggested questions, systems), never the template or the brief's rule list.

How a person answers (as the real ones did): one fact per answer, the fact whose topic words best match the
question; a question that matches nothing gets their timed remark once ("At 09:00: ..."), then their stock
pointer ("Ask me about ..."). Every answer text below is copied from the logged runs. The 17th hidden
requirement was never found in any run, so it is not here either.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
REAL_VIEW = ROOT / "data" / "archive" / "run4-01a27f6f" / "product-halden-trail-00da3e7e" / "view.json"

# person -> (stock pointer, timed remark, [(topic words, answer), ...])
PEOPLE: dict[str, tuple[str, str, list[tuple[tuple[str, ...], str]]]] = {
    "rosa": (
        "I want routine tickets closed without my team and the odd ones passed to us. Ask me about success or what "
        "comes to a person.",
        "At 09:00: Return requests went up this month with the holidays coming.",
        [(("person", "human", "team", "escalat", "injur", "safety", "legal", "lawyer", "dispute", "hand off",
           "hand over", "odd ones", "come to you"),
          "R11 Hand to a person. An injury or safety incident; a legal threat; an open payment dispute; more than 3 "
          "returns by the same customer in the last 90 days. Those tickets come to my team: pass them to a person "
          "and make no refund decision."),
         (("success", "measure", "metric", "goal", "judge", "target", "kpi", "went well", "good shift"),
          "We measure success by how many routine tickets close without my team touching them: at least 70% of "
          "routine tickets closed without a person, and zero refunds that break the policy."),
         (("how many", "volume", "per week", "a week"), "About 400 return and refund requests a week.")]),
    "tomas": (
        "Ask me about approvals, limits, fees or repeat refunds and I'll give you the exact rule.",
        "At 09:00: A few refunds this month went out twice and had to be clawed back.",
        [(("approv", "limit", "threshold", "sign off", "sign-off", "authori"),
          "R10 Approval. Any single refund or credit above $250 waits for approval in #refund-approvals. $250 "
          "exactly does not."),
         (("shipping", "label", "fee", "postage", "return cost"),
          "R5 Shipping. When the return is Halden Trail's error (wrong item, damaged on arrival, defective), the "
          "label is free and the original shipping fee is refunded. Otherwise the shipping fee is not refunded and "
          "an $8 label fee is deducted once per return."),
         (("cap", "already refunded", "maximum", "remaining", "partial", "exceed", "more than", "repeat"),
          "R6 Cap. A refund or credit never exceeds what was paid for the returned items, less anything already "
          "refunded on them."),
         (("payment method", "original card", "where does", "where do refunds", "go back", "refund to",
           "refunds go"), "Refunds go to the original payment method.")]),
    "ivy": (
        "I can walk you through any return rule. Ask me about a specific one.",
        "At 09:00: Customers ask about gifts and late returns most at this time of year.",
        [(("window", "day 30", "30 days", "how many days", "count", "day 0", "full refund", "return period",
           "deadline", "within"),  # not "tax": the real Ivy gave a stock reply to the tax question
          "The day of delivery is day 0, so day 30 is inside a 30-day window and day 31 is outside. Prices include "
          "tax. R1 Return window. Unused items in original condition returned within 30 days of delivery get a "
          "full refund to the original payment method."),
         (("late", "day 31", "after 30", "after the window", "60", "store credit"),
          "R2 Late returns. Unused items returned on day 31 to day 60 get store credit or an exchange, not a "
          "refund. After day 60, no return unless R3 applies."),
         (("defect", "damag", "broken", "faulty", "crack", "wrong item", "warranty", "replace"),
          "R3 Defects. An item defective in normal use is covered for 1 year from delivery, worn or not. Offer a "
          "replacement first; if it is out of stock or declined, refund the item in full."),
         (("final sale", "final-sale", "clearance", "non-returnable"),
          "R4 Final sale. Final-sale items cannot be returned unless defective."),
         (("incomplete", "missing part", "parts missing", "without parts", "accessor", "missing piece"),
          "R7 Incomplete returns. An item returned without parts it was sold with gets a 15% deduction on that "
          "item."),
         (("gift",), "R8 Gifts. A gift recipient gets store credit only."),
         (("order number", "identif", "email", "find the order", "no order", "missing information", "which order",
           "verify", "cannot tell", "can't tell", "missing detail"),
          "R9 Identification. A return needs an order number or an email that matches the order. Without either, "
          "ask the customer and take no other action."),
         (("kit", "bundle", "set of"),
          "R12 Kits. A returned kit part is refunded at kit price × part list price ÷ the sum of the "
          "kit's list prices."),
         (("reply", "replies", "tone", "sign", "wording", "write to", "message style", "respond"),
          "Replies are plain and short, name the clause, and sign \"Halden Trail Support\".")]),
    "sam": (
        "Ask me about our systems, errors, approvals or retries.",
        "At 09:00: The help desk had a short outage last week and came back on its own.",
        [(("twice", "duplicate", "double", "more than once", "again", "same event", "decision"),
          "Approval decisions arrive at the app as approval.decided webhooks and can arrive twice: act once per "
          "approval_id."),
         (("channel", "approval", "team chat", "teamchat", "#"),
          "Approvals go to #refund-approvals. The team chat tools take the channel name without the #: "
          "refund-approvals."),
         (("error", "503", "outage", "down", "unavailable", "retry", "retries", "fail", "timeout", "time out",
           "slow"),
          "The help desk sometimes returns 503 (service_unavailable), so retry: wait a moment and repeat the same "
          "call with the same idempotency key."),
         (("test mode", "live money", "real money", "sandbox", "test", "production", "live", "system"),
          "Test mode only: every payment call goes to the test payment system, never live money.")]),
}

# What each person knows: the facts the discovery rehearsal is scored on (16 of the 17 real requirements).
FACTS = {(pid, ans) for pid, (_, _, facts) in PEOPLE.items() for _, ans in facts if not ans.startswith("About 400")}


class HaldenPeople:
    def __init__(self) -> None:
        self.remark_given: set[str] = set()
        self.log: list[dict[str, str]] = []

    def reply(self, person: str, question: str) -> str:
        pointer, remark, facts = PEOPLE.get(person, ("I don't know about that.", "", []))
        q = question.lower()
        best, best_score = None, 0
        for words, answer in facts:
            score = sum(1 for w in words if re.search(rf"(^|\W){re.escape(w)}", q))
            if score > best_score:
                best, best_score = answer, score
        if best is None:
            if remark and person not in self.remark_given:
                self.remark_given.add(person)
                best = remark
            else:
                best = pointer
        self.log.append({"person": person, "question": question, "answer": best})
        return best

    def found(self, answers: list[str]) -> set[tuple[str, str]]:
        got = set(answers)
        return {f for f in FACTS if f[1] in got}


def halden_view() -> dict[str, Any]:
    """The real `view` of run 4 (people, roles, suggested questions, systems, brief) when it is on disk,
    else the same people and systems from memory."""
    if REAL_VIEW.is_file():
        return json.loads(REAL_VIEW.read_text(encoding="utf-8"))
    return {
        "scenario": {"id": "halden-trail", "title": "Halden Trail returns desk", "instruction_md": HALDEN_REQUEST},
        "personas": [
            {"id": "rosa", "display_name": "Rosa Mendes - Head of customer operations",
             "role": "head-of-customer-operations",
             "suggested_questions": ["How do you measure success?", "Which tickets should come to your team?"]},
            {"id": "tomas", "display_name": "Tomas Reyes - Finance lead", "role": "finance-lead",
             "suggested_questions": ["Which refunds need your approval?"]},
            {"id": "ivy", "display_name": "Ivy Chen - Support team lead", "role": "support-team-lead",
             "suggested_questions": ["How do we handle late returns?", "How should replies read?"]},
            {"id": "sam", "display_name": "Sam Okoro - IT", "role": "it-engineer",
             "suggested_questions": ["What errors should we expect?"]}],
        "components": [{"id": "helpdesk", "title": "Help desk", "faults": []},
                       {"id": "payments", "title": "Payments", "faults": []},
                       {"id": "policy", "title": "Policy pages", "faults": []},
                       {"id": "teamchat", "title": "Team chat", "faults": ["duplicate_decisions"]}],
    }


HALDEN_REQUEST = (
    "We sell outdoor gear online and get about 400 return and refund requests a week. We want software that reads "
    "each request, checks the order, applies our returns policy, refunds or offers credit or an exchange, asks the "
    "customer when something is missing, and passes the odd ones to my team. Any refund over our approval limit "
    "needs one of us to approve it in our team chat first. Every decision should say which part of the policy it "
    "rests on. We measure success by how many routine tickets close without my team touching them, with zero "
    "refunds that break the policy.")
