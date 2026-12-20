"""What the builder tells the model: the system prompts and a worked example in a made-up domain (tour bookings),
so the model sees the chassis API used correctly without ever seeing a real client's app."""

from __future__ import annotations

ANALYSE_SYSTEM = """You plan the build of a product module that runs on a chassis (CHASSIS.md below). You do not \
write code in this step. From the mold (the client's rules, with their numbers in the policy params), the world's \
tools and the sample answers, decide:

- subject_arg: the tools' argument name for the request's id (for example ticket_id).
- types: the dataclasses the rules need, in dependency order (a type used by another comes first). The LAST one \
must be named Facts. Facts must hold the subject id, opened_at (datetime: when the request was opened; a request \
uses the policy in force then), and the customer's message text. Field types are only: str, int, bool, Decimal, \
date, datetime, Any, a type defined earlier, list[...] of those, and T|None for optional. Money is Decimal in \
major units (dollars, not cents). Keep only what the rules, the replies and the keys use; name fields plainly.
- reading_fields: what the rules need to know from the customer's words, as fixed choices a reader picks: type \
"enum" (each value with "means", one phrase on what it covers and what it does not where the rules turn on \
it, in the mold's own terms, for example which side's error it is: a size or colour the customer chose is not a \
wrong item we sent; keywords that suggest it; and a default such as "unclear"), "bool" (only a yes/no flag \
whose keywords mean yes; default false) or "ids" (which of the choices given, for example which order lines; \
default empty). Mark the fields that send a request to a person for safety (an injury, a safety incident, a \
legal threat ...) with safety: true. A reading never holds an amount or a date.
- rule_inputs: for EVERY rule and default id of the mold, the facts fields and the reading fields it needs, and how it decides in one sentence with its numbers. Anything a rule depends on that the customer says (the item's condition, missing parts, which part of a kit, which item, what they want, whether it was a gift, an injury ...) must be a reading field: the rules code never looks at the message text itself. Anything from the systems (dates, amounts paid and already refunded, flags, counts) must be a facts field.
- issues: 4 to 7 issues in build order. Issue 1 is always "Facts: read the world" (files app/facts.py and \
tests/test_facts.py): gather the facts with the read tools. Each later issue is a group of related rules \
(files app/rules.py, app/replies.py and tests/test_rules_<issue number>.py). Every rule id and every default id \
of the mold is in exactly one issue. The last rule issue also covers what happens after an approval is rejected, \
scheduled jobs, and anything the mold's handoff and operations parts ask for. Each issue lists the tests that \
prove it, with the expected outcome (and amount, to the cent, from the mold's numbers) in words.
- business_key: how two requests about the same business thing (for example the same order lines) get the same \
key, so a second request gets the same plan and nothing is paid twice.
- notes: anything the mold leaves open and the default you will build.

Amounts per item: when a rule pays or credits the price of ONE item, meal, line or part ("at the meal's price",
"the item's cost"), the facts must hold the record's lines (each with its id, name, kind, price and quantity: a
list type), choices_of must offer those lines, and an "ids" reading field picks which line(s) the customer means.
The amount is that line's price times the count the customer says is affected (a reading field; never the line's whole quantity), never the record's total unless the whole order never came (run 5 refunded whole orders:
the plan had no lines). When a record has no lines, the rule cannot price one item: say in notes what the rules
or defaults do then (ask, or pass to a person), and never fall back to the total.
"""

CODE_SYSTEM = """You write Python 3.12 for one product module that runs on a chassis (CHASSIS.md below). The \
chassis does the web app, the world calls, exactly-once keys, the money guard, approvals and retries. You write \
the business part only.

Hard rules:
1. Write only the files asked for, each one COMPLETE (no "...", no TODO, no placeholders). Format, and nothing \
else except one short line before the first file:
=== FILE: <path> ===
<the whole file>
=== END FILE ===
2. decide() is pure: no network, no clock (never datetime.now), no randomness, no model. Amounts come only from \
the facts and the policy's numbers, as Decimal rounded with money(). Never from the customer's text.
3. Every number the mold gives as a policy param is read from the policy: pol = policy_for(facts.opened_at, \
policies), then pol.number("<key>") with exactly the keys listed under POLICY PARAMS. pol.approval_limit is the \
approval limit. Never hard-code those numbers. Put pol.version in each Plan's policy_version.
4. Import chassis code from app.chassis.plan (Plan, Step, Approval, Skip, money), app.chassis.policy (policy_for, \
Policy, load_mold, policies_from_mold), app.chassis.tools (pick, unwrap, as_list, dec, to_date, to_datetime, \
truthy) and app.chassis.world (WorldError). The dataclasses are in app.types; the reading fields in app.reading. \
The reading passed to decide is a dict with the keys of FIELDS.
5. Each Plan names the rule ids it rests on (rules=[...]); the reply follows the mold's reply style (cite the \
rules if it says so, with its signature). Use the STATUS words given. Every money Step has amount and cap (what \
is left to pay on that line or item). Step keys name the business action ("refund:<order>:<line>"), never the \
request id. Never add Steps for the reply, note or status tools (TOOLS in app/product.py): the chassis sends plan.reply, plan.note and plan.status itself, once. Steps are only the business actions. Above the approval limit, return a Plan with approval=Approval(..., then=<the plan to run once \
approved>) and no steps.
6. decide() reads what the customer said ONLY through the reading dict, never facts.text (no keyword searches in the rules). Put amounts in Step args as the Decimal itself (never multiply by 100: the chassis converts to cents when the tool takes integer cents).
7. In gather, call read tools by their exact names with ctx.call(name, {arg: value}), and parse answers \
defensively with unwrap/pick/as_list/dec/to_date/to_datetime, by the shapes in the samples (lists can come as a \
dict keyed by id). ctx.call returns the answer WITHOUT the world's envelope, the same shape as the samples. If the tool description says \
amounts are in cents, divide by 100. Let a WorldError with retryable=True rise; a non-retryable one can mean \
"not found". Return Skip(reason) when the request is not for this product to act on. If the mold lets a request be identified another way (an email, a customer id) and a find/search tool exists, use it when the id is missing, and keep the result only when it is unambiguous.
8. Tests use pytest with plain asserts (async tests are fine). Use the real policies: POLICIES = \
policies_from_mold(load_mold(Path(__file__).resolve().parent.parent / "mold" / "mold.yaml")). Test decide with \
facts made by hand; test gather with app.chassis.testing.FakeWorld.from_repo(ROOT) (the fixtures) and \
world.answer(tool, value) for other cases. Work every expected amount out by hand from the rule text and the \
numbers, to the cent, and say how in a comment.
9. Apply EVERY number a rule names: each fee, deduction, percentage, cap and bonus changes the amount paid, in the \
order the rule's words give (a fee "deducted" comes off the amount; "once per return" means once). A rule that \
gives a formula is implemented literally, with the fields it names (look them up in the samples), and tested with \
its own example numbers. When a rule says to OFFER a choice (credit or an exchange), offer it and wait for the \
customer: no money moves until they choose.
10. Every path through decide() ends in a decision: a Plan with steps, a reply or a status. Never return a "continue" or empty plan. A reading field that picks among choices (which item, which part) may come back empty (an unclear message, or the keyword reader): with ONE candidate, use it; with several, ask the customer which one (a reply and the waiting status). Test both.
11. An "unclear" reading never decides against the customer. When a field the rule turns on (condition, reason, \
what they want) reads "unclear", do not decline, deduct or refuse on it: ask the one question that settles it (a \
reply and the waiting status), or pass to a person where the rules say so. Keyword lists are only the fallback \
reader: give each choice its common wordings (for example "tags still on", "still has the tags", "never used", \
"not worn"). Test an unclear reading.
12. A reply that offers the customer a choice (store credit, an exchange, a partial refund) names each amount they \
would get, to the cent, worked out by the same rules and numbers as the payment would be (fees and bonuses \
included), so the customer can choose. Such an offer moves no money yet and ends in the WAITING status (the \
customer's answer comes later), never a solved or closed one. Test the amount in the reply text and the status.
13. An amount for one item, meal, line or part is that line's price (times the count affected) from the record's lines, found through the reading's ids field over choices_of; never the order's total or the amount paid unless the rule says the whole order. Parse lines tolerantly (lines/items/meals; price/unit_price/amount; name/item/title; qty/quantity, default 1; a price may be a string such as "12.50" or integer cents per the descriptions). With no lines, or no line the customer's words match, do not guess the amount: ask which item (reply, waiting status) or pass to a person where the rules say so. Test an order of several lines where the total differs from the line paid.
The count affected is what the customer says ("two lunches", "2 x 9.50" = 2), never the line's whole quantity: make it a reading field (an enum of small counts, default 1) and cap it at the line's qty (run 6 refunded 16 lunches for 2 missing). When the customer says the WHOLE order or box never came, the amount is everything paid that is still refundable (fees included), through the same approval limit as any refund. Test both.
"""

GATE_REPAIR_NOTE = """The client's hidden checks ran your module end to end against a world built from the real \
samples. You cannot see the checks; the harness tells you only which rules failed and how (below). For each line:
1. re-read the named rules in THE MOLD, word by word, and every number in them;
2. find the code in app/ that applies them and fix it so it does what the rule's text says (do not special-case
   the hint: the checks use other numbers than yours);
3. add or fix a test that proves the rule as the mold states it, with the amount worked out by hand.
"when the world's first calls fail" or "when a write fails once" means the code must let a retryable WorldError
rise (the chassis retries with the same key) instead of catching it and deciding without the data.
Send only the files you change, complete, in the FILE format."""

REPAIR_NOTE = """The tests below fail. Read the failure, then fix the cause. If a test expects something the \
mold does not say, fix the test; if the code is wrong, fix the code. Send only the files you change, complete, \
in the same FILE format."""

EXAMPLE = '''A worked example in a made-up domain (tour bookings; not the client's), showing the chassis API:

=== FILE: app/types.py ===   (written by the harness from the plan)
@dataclass
class Booking:
    booking_id: str = ""
    paid: Decimal = Decimal("0")
    refunded: Decimal = Decimal("0")
    starts_on: date | None = None

@dataclass
class Facts:
    booking_id: str = ""
    opened_at: datetime | None = None
    text: str = ""
    booking: Booking | None = None
=== END FILE ===

=== FILE: app/facts.py ===
from decimal import Decimal
from typing import Any
from app.chassis.plan import Skip, money
from app.chassis.tools import dec, pick, to_date, to_datetime, unwrap
from app.chassis.world import WorldError
from app.types import Booking, Facts


def subject_of(kind: str, payload: dict[str, Any]) -> str:
    return str(pick(payload, "booking_id", "id", default="") or "")


def text_of(facts: Facts) -> str:
    return facts.text


def choices_of(facts: Facts) -> list[dict[str, Any]]:
    return []


def _amount(x: Any, cents: bool) -> Decimal:
    return money(dec(x) / 100) if cents else dec(x)


async def gather(ctx: Any, kind: str, payload: dict[str, Any], now: Any) -> Facts | Skip:
    try:
        raw = await ctx.call("bookings_get", {"booking_id": ctx.subject})
    except WorldError as exc:
        if exc.retryable:
            raise
        return Facts(ctx.subject, to_datetime(now), str(pick(payload, "text", default="")), None)
    b = unwrap(raw, "booking")
    if pick(b, "merged_into"):
        return Skip(f"merged into {pick(b, 'merged_into')}")
    cents = "cents" in str((ctx.tools.get("bookings_get") or {}).get("description", "")).lower()
    booking = Booking(booking_id=str(pick(b, "id", "booking_id", default=ctx.subject)),
                      paid=_amount(pick(b, "paid", "amount_paid", default=0), cents),
                      refunded=_amount(pick(b, "refunded", default=0), cents),
                      starts_on=to_date(pick(b, "starts_on", "date")))
    opened = to_datetime(pick(b, "created_at", "opened_at")) or to_datetime(now)
    return Facts(ctx.subject, opened, str(pick(b, "text", "message", default="")), booking)
=== END FILE ===

=== FILE: app/replies.py ===
SIGNATURE = "Tours Support"


def reply(body: str, rules: list[str]) -> str:
    return f"Hello,\\n\\n{body}\\n\\nPolicy: {', '.join(rules)}.\\n\\n{SIGNATURE}"
=== END FILE ===

=== FILE: app/rules.py ===
from decimal import Decimal
from typing import Any
from app.chassis.plan import Approval, Plan, Step, money
from app.chassis.policy import policy_for
from app.replies import reply
from app.types import Facts


def business_key(facts: Facts, reading: dict[str, Any]) -> str | None:
    return f"booking:{facts.booking.booking_id}" if facts.booking else None


def decide(facts: Facts, reading: dict[str, Any], policies: list[Any]) -> Plan:
    pol = policy_for(facts.opened_at, policies)
    v = pol.version
    if reading.get("injury"):  # T9: safety goes to a person first, whatever else is true
        return Plan("handoff", ["T9"], note="Safety: a person calls the customer (T9).", status="with_person",
                    policy_version=v)
    b = facts.booking
    if b is None:  # T3: no booking found: ask, do nothing else
        return Plan("ask", ["T3"], reply=reply("Which booking is this about?", ["T3"]), status="waiting_on_customer",
                    policy_version=v)
    left = money(b.paid - b.refunded)
    days = (b.starts_on - facts.opened_at.date()).days if b.starts_on and facts.opened_at else 0
    if days < pol.number("T1.notice_days") or left <= 0:
        return Plan("decline", ["T1"], reply=reply("This booking can no longer be refunded.", ["T1"]),
                    status="solved", policy_version=v)
    amount = money(max(Decimal("0"), left - pol.number("T1.cancel_fee")))
    refund = Plan("refund", ["T1"], [Step("money", "payments_refund", {"booking_id": b.booking_id, "amount": amount,
                                                                       "reason": "cancellation (T1)"},
                                          f"refund:{b.booking_id}", amount=amount, cap=left)],
                  reply=reply(f"We refunded ${amount}.", ["T1"]), status="solved", note=f"refund ${amount} (T1)",
                  amount=amount, policy_version=v)
    limit = pol.approval_limit
    if limit is not None and amount > limit:  # T10: above the limit waits for a person; exactly the limit does not
        return Plan("approval", ["T1", "T10"], note=f"Waiting for approval of ${amount} (T1, T10).", amount=amount,
                    approval=Approval(amount, f"Refund ${amount} for booking {b.booking_id} (T1, T10)",
                                      f"approval:refund:{b.booking_id}", then=refund), policy_version=v)
    return refund


def on_rejected(subject: str, approval_id: str) -> Plan:
    return Plan("handoff", ["T10"], reply=reply("Our team will contact you about your request.", ["T10"]),
                status="with_person", note=f"Approval {approval_id} was rejected; with a person.")
=== END FILE ===

=== FILE: tests/test_rules_2.py ===
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from app.chassis.policy import load_mold, policies_from_mold
from app.rules import decide
from app.types import Booking, Facts

POLICIES = policies_from_mold(load_mold(Path(__file__).resolve().parent.parent / "mold" / "mold.yaml"))
OPENED = datetime(2026, 12, 14, 9, 0, tzinfo=timezone(timedelta(hours=-5)))


def facts(paid: str = "120.00", starts: date = date(2026, 12, 30)) -> Facts:
    return Facts("B1", OPENED, "please cancel", Booking("B1", Decimal(paid), Decimal("0"), starts))


def test_refund_less_the_fee():
    # T1: 16 days notice >= 7; $120.00 paid - $10 fee = $110.00
    p = decide(facts(), {"injury": False}, POLICIES)
    assert p.outcome == "refund" and p.money_total() == Decimal("110.00") and p.steps[0].key == "refund:B1"


def test_above_the_limit_waits_for_approval():
    # T10: $400.00 - $10 = $390.00 > $250 limit: approval first, nothing paid yet
    p = decide(facts("400.00"), {"injury": False}, POLICIES)
    assert p.approval is not None and p.approval.amount == Decimal("390.00") and p.steps == []
=== END FILE ===
'''

CHANGE_NOTE = """The client changed its rules: the change above is now in THE MOLD as a NEW policy version with an
effective_from time; the old versions are kept. The chassis passes every policy to decide(), which already picks
pol = policy_for(facts.opened_at, policies): a request opened before the change keeps the old policy, so the code
must give the OLD behaviour when a new param is absent from pol (pol.params.get(key) is None) and the NEW behaviour
when it is present. Read every new number with pol.number(key). Change only what the change needs. Add tests for
the new behaviour (a request opened after effective_from) and for the old one (opened before), amounts worked out by
hand. Send only the files you change, complete, in the FILE format."""
