"""The chassis on its own, with a small made-up product that is not Halden (tour bookings): the engine keeps
money exactly once, guards it, asks for approval above the limit, retries through outages, falls back on a
refusal, sends what it cannot do to a person, and runs scheduled work. Also: the reader, plans, and the
chassis hash."""

from __future__ import annotations

import asyncio
import types
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest

from chassis import guard
from chassis.engine import Engine, refusal_code
from chassis.plan import Approval, Plan, Skip, Step
from chassis.policy import Policy
from chassis.reader import Reader
from chassis.store import Store
from chassis.world import WorldError
from factory import chassis_kit

NOW = "2026-12-14T09:00:00-05:00"


class World:
    """Bookings and payments, with outages and refusals on demand. Remembers idempotency keys like a real API."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.money: list[dict[str, Any]] = []
        self.replies: dict[str, list[str]] = {}
        self.status: dict[str, str] = {}
        self.notes: dict[str, list[str]] = {}
        self.approvals: list[dict[str, Any]] = []
        self.keys: dict[str, Any] = {}
        self.down = 0
        self.seats_left = 1
        self.bookings = {"B1": {"booking_id": "B1", "paid": "120.00", "tour": "Glacier walk", "text": "Cancel, please"},
                         "B2": {"booking_id": "B2", "paid": "400.00", "tour": "Heli tour", "text": "Cancel my heli tour"}}

    async def call(self, name: str, args: dict[str, Any]) -> Any:
        self.calls.append((name, args))
        if self.down > 0:
            self.down -= 1
            raise WorldError(f"{name}: 503", retryable=True)
        k = args.get("idempotency_key")
        if k and k in self.keys:
            return self.keys[k]
        out = getattr(self, name)(args)
        if k:
            self.keys[k] = out
        return out

    def bookings_get(self, a: dict[str, Any]) -> Any:
        return {"status": "ok", "response": self.bookings[a["booking_id"]]}

    def payments_refund(self, a: dict[str, Any]) -> Any:
        self.money.append({"kind": "refund", "amount": a["amount"], "key": a["idempotency_key"]})
        return {"refund_id": f"R{len(self.money)}"}

    def bookings_rebook(self, a: dict[str, Any]) -> Any:
        if self.seats_left <= 0:
            return {"status": "error", "response": {"error": "sold_out"}}
        self.seats_left -= 1
        return {"ok": True}

    def desk_reply(self, a: dict[str, Any]) -> Any:
        self.replies.setdefault(a["booking_id"], []).append(a["text"])
        return {"ok": True}

    def desk_note(self, a: dict[str, Any]) -> Any:
        self.notes.setdefault(a["booking_id"], []).append(a["note"])
        return {"ok": True}

    def desk_set_status(self, a: dict[str, Any]) -> Any:
        self.status[a["booking_id"]] = a["status"]
        return {"ok": True}

    def chat_request_approval(self, a: dict[str, Any]) -> Any:
        self.approvals.append(a)
        return {"status": "ok", "response": {"approval": {"approval_id": f"ap{len(self.approvals)}"}}}


def tours_product(**over: Any) -> Any:
    """A product module written the way CHASSIS.md says, for cancelling tour bookings."""

    async def gather(ctx: Any, kind: str, payload: dict[str, Any], now: Any) -> Any:
        b = await ctx.call("bookings_get", {"booking_id": ctx.subject})  # the chassis strips the envelope
        if b.get("merged"):
            return Skip("merged")
        return {"booking": b, "rebook": payload.get("rebook", False)}

    def decide(facts: dict[str, Any], reading: dict[str, Any], policies: list[Policy]) -> Plan:
        b, pol = facts["booking"], policies[-1]
        paid = D(b["paid"])
        refund = Plan("refund", ["T1"], [Step("money", "payments_refund",
                                              {"booking_id": b["booking_id"], "amount": paid},
                                              f"refund:{b['booking_id']}", amount=paid, cap=paid)],
                      reply=f"Refunded ${paid}. Policy: T1.", status="solved", policy_version=pol.version)
        if reading.get("injury"):
            return Plan("handoff", ["T9"], note="safety: a person calls the customer", status="with_person")
        if facts["rebook"]:
            return Plan("rebook", ["T2"], [Step("write", "bookings_rebook", {"booking_id": b["booking_id"]},
                                                f"rebook:{b['booking_id']}", on_error={"sold_out": refund})],
                        reply="Rebooked. Policy: T2.", status="solved", policy_version=pol.version)
        if paid > pol.approval_limit:
            return Plan("approval", ["T1", "T10"], note=f"waiting for approval of ${paid}",
                        approval=Approval(paid, f"refund ${paid} for {b['booking_id']}", f"approval:refund:{b['booking_id']}",
                                          then=refund), policy_version=pol.version)
        return refund

    async def on_schedule(ctx: Any, kind: str, payload: dict[str, Any], now: Any) -> tuple[str, str]:
        ctx.store.put("last_sweep", now)
        return "handled", f"{kind}: swept"

    mod = types.SimpleNamespace(
        REQUEST_KINDS={"booking.cancel"}, SUBJECT_ARG="booking_id", APPROVAL_CHANNEL="tour-approvals",
        TOOLS={"reply": "desk_reply", "note": "desk_note", "status": "desk_set_status",
               "approval": "chat_request_approval"},
        subject_of=lambda kind, p: p.get("booking_id"), gather=gather, decide=decide,
        keyword_reading=lambda text, choices: {"injury": "hurt" in text.lower()},
        text_of=lambda f: f["booking"]["text"], on_schedule=on_schedule,
        business_key=lambda f, r: f"booking:{f['booking']['booking_id']}")
    for k, v in over.items():
        setattr(mod, k, v)
    return mod


def engine(world: World, tmp: Path, product: Any = None, store: Store | None = None, version: str = "1.0.0",
           tools: dict[str, Any] | None = None) -> Engine:
    e = Engine(world, tools or {}, store or Store(tmp / "p.db"), product or tours_product(),
               [Policy("v1", None, {"approval_limit": "250"})], version, tmp)
    e.retry_base = 0.01
    return e


async def settle(*engines: Engine) -> None:
    for _ in range(400):
        if not any(e.background for e in engines):
            return
        await asyncio.sleep(0.01)
    raise AssertionError("background work did not finish")


# -- the engine ---------------------------------------------------------------------------------------

async def test_refund_once_with_key_reply_and_status(tmp_path):
    w = World()
    e = engine(w, tmp_path)
    status, summary = await e.handle("booking.cancel", {"booking_id": "B1"}, NOW)
    assert status == "handled" and summary.startswith("B1: refund"), summary
    assert w.money == [{"kind": "refund", "amount": "120.00", "key": "refund:B1"}]
    assert w.replies["B1"] == ["Refunded $120.00. Policy: T1."] and w.status["B1"] == "solved"


async def test_same_request_twice_at_once_and_by_two_versions_pays_once(tmp_path):
    w = World()
    store = Store(tmp_path / "shared.db")
    v1, v2 = engine(w, tmp_path, store=store), engine(w, tmp_path, store=store, version="1.1.0")
    await asyncio.gather(*[e.handle("booking.cancel", {"booking_id": "B1"}, NOW) for e in (v1, v2, v1)])
    status, summary = await v2.handle("booking.cancel", {"booking_id": "B1"}, NOW)
    assert "again" in summary and len(w.money) == 1 and len(w.replies["B1"]) == 1


async def test_above_limit_waits_for_approval_then_pays_once(tmp_path):
    w = World()
    e = engine(w, tmp_path)
    status, _ = await e.handle("booking.cancel", {"booking_id": "B2"}, NOW)
    assert status == "deferred" and w.money == [] and w.approvals[0]["channel"] == "tour-approvals"
    assert w.notes["B2"] == ["waiting for approval of $400.00"]
    ev = {"approval_id": "ap1", "decision": "approved", "event_id": "e1"}
    status, summary = await e.handle("approval.decided", ev, NOW)
    assert status == "handled", summary
    await e.handle("approval.decided", ev, NOW)  # the same event again
    await e.handle("booking.cancel", {"booking_id": "B2"}, NOW)  # and the request again
    assert w.money == [{"kind": "refund", "amount": "400.00", "key": "refund:B2"}] and w.status["B2"] == "solved"


async def test_rejected_approval_goes_to_a_person_and_pays_nothing(tmp_path):
    w = World()
    e = engine(w, tmp_path)
    await e.handle("booking.cancel", {"booking_id": "B2"}, NOW)
    status, _ = await e.handle("approval.decided", {"approval_id": "ap1", "decision": "rejected"}, NOW)
    assert status == "handled" and w.money == [] and w.status["B2"] == "with_person"
    assert "rejected" in w.notes["B2"][-1]


async def test_money_guard_refuses_more_than_left_and_above_limit(tmp_path):
    def greedy(facts: Any, reading: Any, policies: Any) -> Plan:
        return Plan("refund", ["T1"], [Step("money", "payments_refund", {"booking_id": "B1", "amount": D("500")},
                                            "refund:B1", amount=D("500"), cap=D("120.00"))], status="solved")
    w = World()
    e = engine(w, tmp_path, tours_product(decide=greedy))
    status, summary = await e.handle("booking.cancel", {"booking_id": "B1"}, NOW)
    assert status == "handled" and "money guard" in summary and w.money == []
    assert w.status["B1"] == "with_person"
    step = Step("money", "x", {}, "k", amount=D("300"))
    assert "approval limit" in guard.check(step, Plan("r", [], [step]), D("250"), approved=False)
    assert guard.check(step, Plan("r", [], [step]), D("250"), approved=True, approved_amount=D("300")) is None
    assert "approved" in guard.check(step, Plan("r", [], [step]), D("250"), approved=True, approved_amount=D("299"))
    assert "negative" in guard.check(Step("money", "x", {}, "k", amount=D("-1")), Plan("r", []), None, False)


async def test_outage_is_deferred_then_finished_in_background(tmp_path):
    w = World()
    w.down = 3
    e = engine(w, tmp_path)
    status, _ = await e.handle("booking.cancel", {"booking_id": "B1"}, NOW)
    assert status == "deferred"
    await settle(e)
    assert len(w.money) == 1 and w.status["B1"] == "solved"


async def test_a_refusal_switches_to_its_fallback_plan(tmp_path):
    w = World()
    w.seats_left = 0
    e = engine(w, tmp_path)
    status, summary = await e.handle("booking.cancel", {"booking_id": "B1", "rebook": True}, NOW)
    assert status == "handled" and "refund" in summary
    assert len(w.money) == 1 and w.replies["B1"] == ["Refunded $120.00. Policy: T1."]


async def test_a_missing_tool_goes_to_a_person_with_a_note(tmp_path):
    def needs_hand(facts: Any, reading: Any, policies: Any) -> Plan:
        return Plan("voucher", ["T4"], [Step("write", "vouchers_issue", {"booking_id": "B1"}, "voucher:B1",
                                             by_hand="issue a $20 voucher")], reply="A voucher is coming.",
                    status="solved")
    w = World()
    tools = {n: {"name": n, "inputSchema": {}} for n in ("bookings_get", "desk_reply", "desk_note", "desk_set_status")}
    e = engine(w, tmp_path, tours_product(decide=needs_hand), tools=tools)
    status, _ = await e.handle("booking.cancel", {"booking_id": "B1"}, NOW)
    assert status == "handled" and w.status["B1"] == "with_person"
    assert any("issue a $20 voucher" in n for n in w.notes["B1"])


async def test_safety_words_go_to_a_person_and_skip_and_schedule_work(tmp_path):
    w = World()
    w.bookings["B3"] = {"booking_id": "B3", "paid": "50.00", "text": "I got hurt on the walk"}
    w.bookings["B4"] = {"booking_id": "B4", "paid": "50.00", "text": "x", "merged": True}
    e = engine(w, tmp_path)
    await e.handle("booking.cancel", {"booking_id": "B3"}, NOW)
    assert w.money == [] and w.status["B3"] == "with_person"
    status, summary = await e.handle("booking.cancel", {"booking_id": "B4"}, NOW)
    assert status == "handled" and "merged" in summary and "B4" not in w.status
    assert await e.handle("schedule.nightly", {}, NOW) == ("handled", "schedule.nightly: swept")
    assert e.store.get("last_sweep") == NOW
    assert (await e.handle("whatever.kind", {}, NOW))[0] == "rejected"
    assert (await e.handle("refund.settled", {"event_id": "s1"}, NOW))[0] == "handled"


async def test_values_sent_only_when_the_schema_requires_them(tmp_path):
    def ship(facts: Any, reading: Any, policies: Any) -> Plan:
        return Plan("refund", ["T5"], [Step("money", "payments_refund", {"booking_id": "B1", "amount": D("5")},
                                            "refund-fee:B1", amount=D("5"), if_required={"line_id": "FEE"})])
    for required, sent in ((["booking_id", "line"], True), (["booking_id"], False)):
        w = World()
        props = {"booking_id": {"type": "string"}, "line": {"type": "string"}, "amount": {"type": "number"},
                 "idempotency_key": {"type": "string"}}
        tools = {"bookings_get": {"name": "bookings_get", "inputSchema": {}},
                 "payments_refund": {"name": "payments_refund",
                                     "inputSchema": {"properties": props, "required": required}}}
        e = engine(w, tmp_path / str(sent), tours_product(decide=ship), tools=tools)
        await e.handle("booking.cancel", {"booking_id": "B1"}, NOW)
        args = next(a for n, a in w.calls if n == "payments_refund")
        assert ("line" in args) is sent, args


# -- pieces -------------------------------------------------------------------------------------------

def test_refusal_codes_are_read_from_status_fields_not_any_mention():
    codes = {"out_of_stock": None}
    assert refusal_code({"status": "out_of_stock"}, codes) == "out_of_stock"
    assert refusal_code({"status": "error", "response": {"error": "out of stock"}}, codes) == "out_of_stock"
    assert refusal_code({"out_of_stock": True}, codes) == "out_of_stock"
    assert refusal_code({"out_of_stock": False, "status": "ok"}, codes) is None
    assert refusal_code("payments_replacement: out_of_stock", codes) == "out_of_stock"
    assert refusal_code({"note": "we were out_of_stock last week"}, codes) is None


def test_plans_survive_the_store():
    then = Plan("refund", ["R1"], [Step("money", "pay", {"amount": D("10.50"), "id": "x"}, "k", amount=D("10.50"),
                                        on_error={"nope": Plan("decline", ["R2"], reply="no")})], amount=D("10.50"))
    p = Plan("approval", ["R1", "R10"], approval=Approval(D("10.50"), "why", "ak", then, "T1", {"order_id": "O1"}),
             policy_version="v2")
    back = Plan.from_dict(p.to_dict())
    assert back == p and back.approval.then.steps[0].args["amount"] == D("10.50")
    assert p.acts() and not Plan("ask", ["R9"], reply="which order?").acts()


class FakeHub:
    def __init__(self, data: dict[str, Any] | Exception) -> None:
        self.data, self.calls = data, 0

    async def chat(self, *a: Any, **k: Any) -> Any:
        self.calls += 1
        if isinstance(self.data, Exception):
            raise self.data
        return types.SimpleNamespace(data=self.data)


async def test_reader_or_safety_flags_and_falls_back_to_keywords():
    from chassis.models import ModelError
    fields = {"reason": {"type": "string", "enum": ["defect", "changed_mind", "unclear"], "default": "unclear"},
              "injury": {"type": "boolean", "default": False}}
    safety = {"injury": r"\b(hurt|burn\w*)\b"}
    kw = lambda text, choices: {"reason": "defect" if "broke" in text else "unclear"}  # noqa: E731
    hub = FakeHub({"reason": "changed_mind", "injury": False})
    r = Reader(fields, hub=hub, keyword_reading=kw, safety=safety)
    reading, source = await r.read("It burned my hand, I want my money back")
    assert reading["injury"] is True and reading["reason"] == "changed_mind" and source == "model"
    await r.read("It burned my hand, I want my money back")
    assert hub.calls == 1  # cached
    unclear = Reader(fields, hub=FakeHub({"reason": "unclear", "injury": False}), keyword_reading=kw, safety=safety)
    assert (await unclear.read("it broke"))[0]["reason"] == "defect"
    down = Reader(fields, hub=FakeHub(ModelError("429")), keyword_reading=kw, safety=safety)
    reading, source = await down.read("it broke")
    assert reading == {"reason": "defect", "injury": False} and source.startswith("keywords")


async def test_reader_takes_list_answers_and_never_crashes_on_an_odd_one():
    """make-6: a list field (which lines) made merge raise TypeError on every ticket with the model reader."""
    fields = {"lines": {"type": "array", "items": {"type": "string"}, "default": []},
              "injury": {"type": "boolean", "default": False}}
    kw = lambda text, choices: {"lines": [], "injury": False}  # noqa: E731
    r = Reader(fields, hub=FakeHub({"lines": ["L1"], "injury": False}), keyword_reading=kw, safety={})
    reading, source = await r.read("return the jacket", [{"id": "L1", "name": "Jacket"}])
    assert reading["lines"] == ["L1"] and source == "model"
    empty = Reader(fields, hub=FakeHub({"lines": [], "injury": False}), keyword_reading=kw, safety={})
    assert (await empty.read("hm"))[0]["lines"] == []
    odd = Reader(fields, hub=FakeHub("not a dict"), keyword_reading=kw, safety={})
    reading, source = await odd.read("hm")
    assert reading == {"lines": [], "injury": False} and source.startswith("keywords (model answer unusable")


def test_chassis_hash_install_and_verify(tmp_path):
    dest = tmp_path / "app" / "chassis"
    assert chassis_kit.install(dest) == chassis_kit.digest()
    assert chassis_kit.verify(dest) == (True, [])
    (dest / "guard.py").write_text("def check(*a, **k):\n    return None\n", encoding="utf-8")
    same, differ = chassis_kit.verify(dest)
    assert not same and differ == ["guard.py"]


def test_the_halden_example_carries_the_current_chassis():
    root = Path(__file__).resolve().parent.parent
    same, differ = chassis_kit.verify(root / "examples" / "halden_on_chassis" / "refund_desk" / "chassis")
    assert same, f"run scripts/sync_chassis.py examples/halden_on_chassis/refund_desk/chassis ({differ})"


@pytest.mark.parametrize("limit,amount,needs", [("250", "250.00", False), ("250", "250.01", True)])
def test_exactly_the_limit_needs_no_approval(limit, amount, needs):
    step = Step("money", "pay", {}, "k", amount=D(amount))
    refused = guard.check(step, Plan("r", [], [step]), Policy("v1", None, {"approval_limit": limit}).approval_limit, False)
    assert (refused is not None) is needs


@pytest.mark.parametrize("raw", ["not stated", "unknown", "not stated; refunds above any limit need approval", ""])
def test_a_limit_the_team_never_gave_is_no_limit_known_not_a_crash(raw):
    # Larkspur run 1 (19 Dec): discovery wrote approval_limit: not stated; every gate case crashed in limit_for
    assert Policy("v1", None, {"approval_limit": raw}).approval_limit is None
    assert Policy("v1", None, {"approval_limit": raw, "money.approval_limit": "$75"}).approval_limit == D("75")
    step = Step("money", "pay", {}, "k", amount=D("21.00"))
    assert guard.check(step, Plan("r", [], [step]), Policy("v1", None, {"approval_limit": raw}).approval_limit,
                       False) is None


def test_the_web_app_answers_health_and_deliver(tmp_path):
    from starlette.testclient import TestClient

    from chassis.server import build_engine, create_app
    mold = tmp_path / "mold.yaml"
    mold.write_text("policies:\n  - version: v1\n    effective_from: null\n    params: {approval_limit: '250'}\n",
                    encoding="utf-8")
    product = tours_product(FIELDS={"injury": {"type": "boolean", "default": False}}, SAFETY={"injury": r"\bhurt\b"})
    w = World()
    env = {"APP_VERSION": "1.0.0", "MOLD_PATH": str(mold), "PRODUCT_DB": str(tmp_path / "p.db"),
           "LOG_DIR": str(tmp_path / "logs")}  # no model keys: the reader uses keywords
    e = build_engine(env, world=w, product=product)
    assert e.reader is not None and e.reader.hub is None and e.policies[0].approval_limit == D("250")
    with TestClient(create_app(e)) as client:
        assert client.get("/health").json() == {"ok": True, "version": "1.0.0", "policies": ["v1"]}
        r = client.post("/deliver", json={"request_id": "r1", "kind": "booking.cancel", "virtual_now": NOW,
                                          "payload": {"booking_id": "B1"}, "budget_s": 10}).json()
    assert r["status"] == "handled" and r["version"] == "1.0.0" and len(w.money) == 1
    e.store.close()


async def test_a_plan_that_does_nothing_goes_to_a_person(tmp_path: Path) -> None:
    """make-6: the rules returned a 'continue' plan (no step, reply or status) for most tickets; they went unanswered."""
    eng = engine(World(), tmp_path)
    plan = eng.decided("B-7", Plan("continue", ["T9"], policy_version="v1"))
    assert plan.outcome == "handoff" and plan.status == eng.status_word("person") and "no decision" in plan.note
    keep = Plan("decline", ["T4"], reply="Sorry.", policy_version="v1")
    assert eng.decided("B-7", keep) is keep


def test_policy_numbers_are_read_from_phrases_and_prose_is_refused():
    """The general rehearsal's mold wrote the approval limit as a sentence; every money decision then crashed."""
    p = Policy("v1", None, {"approval_limit": "$250; a refund or credit above $250 needs approval",
                            "R1.window": "30 days", "R7.cut": "15%", "R5.fee": "$1,000.50", "R1.day_0": "day of delivery"})
    assert p.approval_limit == D("250") and p.number("R1.window") == 30 and p.number("R7.cut") == 15
    assert p.number("R5.fee") == D("1000.50")
    with pytest.raises(ValueError):
        p.number("R1.day_0")


async def test_a_zero_payment_is_skipped_not_sent(tmp_path):
    """make-6 tried a $0.00 refund (nothing left on the line); it reached the world. Nothing to pay is no write."""
    w = World()
    e = engine(w, tmp_path)
    plan = Plan("refund", ["T1"], steps=[Step("money", "payments_refund", {"booking_id": "B1"}, "refund:B1:0",
                                              amount=D("0"))], reply="Nothing left to refund.", status="solved",
                policy_version="v1")
    status, _ = await e.execute("B1", plan)
    assert status == "handled" and w.money == [] and w.status["B1"] == "solved"


def test_the_guard_counts_what_the_steps_pay_not_only_what_the_plan_states() -> None:
    """Rehearsal-5: a plan stated $250 (the fee taken off the total) while its step paid $258 past the $250 limit."""
    step = Step("money", "payments_refund", {"amount": D("258.00")}, "refund:O1:L1", amount=D("258.00"))
    plan = Plan("refund", ["R1", "R5"], [step], amount=D("250.00"))
    assert "approval limit" in guard.check(step, plan, D("250"), approved=False)


def test_a_plan_whose_total_disagrees_with_its_payments_is_logged_for_the_gate(tmp_path) -> None:
    import json
    from factory.gate_runner import mismatches
    eng = types.SimpleNamespace(logged=[])
    eng.log = eng.logged.append
    step = Step("money", "payments_refund", {"amount": D("258.00")}, "refund:O1:L1", amount=D("258.00"))
    plan = Plan("refund", ["R1"], [step], status="solved", amount=D("250.00"))
    assert Engine.decided(eng, "T1", plan) is plan  # the plan still runs: the guard decides about the money
    assert eng.logged[0]["event"] == "amount_mismatch" and eng.logged[0]["steps"] == "258.00"
    ok = Plan("refund", ["R1"], [step], status="solved", amount=D("258.00"))
    eng.logged.clear()
    Engine.decided(eng, "T1", ok)
    assert eng.logged == []
    desk = tmp_path / "desk.jsonl"
    desk.write_text(json.dumps({"event": "amount_mismatch", "stated": "250.00", "steps": "258.00"}) + "\n",
                    encoding="utf-8")
    assert mismatches(desk) == [{"category": "amount_mismatch",
                                 "detail": "the plan states 250.00 but its money steps pay 258.00"}]
    assert mismatches(tmp_path / "none.jsonl") == []


async def test_an_error_with_no_message_is_tried_again_not_taken_as_final() -> None:
    # Larkspur run 2 (19 Dec): while failing, the world answered tools/call with an empty error message; taken as
    # final, the product's read said "not found" and dropped real tickets
    import json

    import httpx

    from chassis.world import WorldClient
    sent: list[str] = []

    def world(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        method = body.get("method")
        if method != "tools/call":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": body.get("id"), "result": {}})
        name = body["params"]["name"]
        sent.append(name)
        if name == "refuse":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"],
                                             "error": {"code": -32602, "message": "unknown ticket field"}})
        if sent.count(name) == 1:
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "error": {"code": -32000, "message": ""}})
        if sent.count(name) == 2:
            env = {"ok": False, "data": None, "error": {"code": "internal", "message": "the call failed"}}
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"],
                                             "result": {"content": [{"type": "text", "text": json.dumps(env)}]}})
        env = {"ok": True, "data": {"ticket": {"id": "LR-1"}}, "error": None}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"],
                                         "result": {"content": [{"type": "text", "text": json.dumps(env)}]}})

    w = WorldClient("http://world/mcp", "t", transport=httpx.MockTransport(world), base_delay=0)
    assert await w.call("helpdesk_get_ticket", {"ticket_id": "LR-1"}) == {"ticket": {"id": "LR-1"}}
    assert sent == ["helpdesk_get_ticket"] * 3  # empty message, then "internal", then the answer
    with pytest.raises(WorldError) as caught:  # a real refusal says why: final at once, never retried
        await w.call("refuse", {})
    assert caught.value.retryable is False and sent.count("refuse") == 1
    await w.aclose()


async def test_no_more_than_the_limit_of_world_calls_run_at_once() -> None:
    # Sim Hours, 19 Dec: simultaneous updates of one run made the server rebuild it; bursts of calls made it worse
    import asyncio
    import json

    import httpx

    from chassis.world import WorldClient
    now = {"in": 0, "max": 0}

    async def world(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body.get("method") != "tools/call":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": body.get("id"), "result": {}})
        now["in"] += 1
        now["max"] = max(now["max"], now["in"])
        await asyncio.sleep(0.01)
        now["in"] -= 1
        env = {"ok": True, "data": {"n": body["params"]["arguments"]["n"]}, "error": None}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"],
                                         "result": {"content": [{"type": "text", "text": json.dumps(env)}]}})

    w = WorldClient("http://world/mcp", "t", transport=httpx.MockTransport(world), max_in_flight=3)
    got = await asyncio.gather(*(w.call("orders_get", {"n": i}) for i in range(12)))
    await w.aclose()
    assert [g["n"] for g in got] == list(range(12)) and now["max"] == 3


async def test_run_ended_stops_every_later_call_and_leaves_a_mark(tmp_path) -> None:  # noqa: ANN001
    # Larkspur run 2 (19 Dec): Sim Hours answered run_ended and the app kept retrying (140 calls after the end)
    import json

    import httpx

    from chassis.world import WorldClient
    sent: list[str] = []

    def world(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body.get("method") != "tools/call":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": body.get("id"), "result": {}})
        sent.append(body["params"]["name"])
        env = {"ok": False, "data": None, "error": {"code": "run_ended", "message": "the run has ended"},
               "grade": {"composite": 52}}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"],
                                         "result": {"content": [{"type": "text", "text": json.dumps(env)}]}})

    log = tmp_path / "logs" / "1.1.0" / "world_calls.jsonl"
    w = WorldClient("http://world/mcp", "t", transport=httpx.MockTransport(world), base_delay=0, log_path=log)
    with pytest.raises(WorldError) as first:
        await w.call("helpdesk_get_ticket", {"ticket_id": "LR-1"})
    assert first.value.retryable is False and sent == ["helpdesk_get_ticket"]  # not retried
    assert (log.parent / "RUN_ENDED").exists()
    with pytest.raises(WorldError) as later:
        await w.call("payments_refund", {"amount": 12})
    assert later.value.retryable is False and sent == ["helpdesk_get_ticket"]  # no network call at all
    await w.aclose()
