"""General discovery: the interview's rules, the mold's traceability checks, and the whole flow (context, plan,
ask, review, mold, confirm) with a fake model server and the replayed Halden people. No network."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml

from factory import mold as moldlib
from factory.discovery import Interview, make_context, read_documents, run_discovery, similar, suggested_queue
from factory.models import ModelHub
from factory.world import WorldError
from scripts.fake_people import FACTS, HALDEN_REQUEST, HaldenPeople, halden_view

LOCAL = {"GEMINI_API_KEY": "g-key", "NVIDIA_API_KEY": "n-key", "GEMINI_RPM": "0", "NVIDIA_RPM": "0"}


class Ctx:
    """The pipeline Ctx's surface the discovery code uses, talking to the replayed people."""

    def __init__(self, tmp_path: Path, docs: dict[str, str] | None = None) -> None:
        self.conv = tmp_path / "conversations" / "run" / "order-1.jsonl"
        self.conv.parent.mkdir(parents=True)
        self.oid, self.run_id, self.people, self.docs = "order-1", "run", HaldenPeople(), docs or {}
        self.ftools: dict[str, dict[str, Any]] = {
            "ask_person": {"inputSchema": {}}, "view": {"inputSchema": {}},
            "policy_list": {"inputSchema": {"type": "object", "properties": {}}},
            "policy_read": {"inputSchema": {"type": "object", "properties": {"policy_id": {"type": "string"}},
                                            "required": ["policy_id"]}}}
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def tool(self, name: str, values: dict[str, Any]) -> Any:
        self.calls.append((name, values))
        if name == "ask_person":
            return {"persona_id": values["person"], "reply": self.people.reply(values["person"], values["question"])}
        if name == "policy_list":
            return {"policies": [{"id": k, "title": k.title()} for k in self.docs]}
        if name == "policy_read":
            return {"ok": True, "data": {"text": self.docs[values["policy_id"]]}}
        raise AssertionError(name)

    def log(self) -> list[dict[str, Any]]:
        return [json.loads(x) for x in self.conv.read_text(encoding="utf-8").splitlines()]


# -- the interview ----------------------------------------------------------------------------------

async def test_stock_replies_lead_to_the_topics_the_person_names(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    iv = Interview(ctx, halden_view(), max_questions=20)
    await iv.run([("q01", "=tomas", [], "What is the weather like?"), ("q02", "=tomas", [], "Anything else?")])
    got = [(a["q"], a["answer"][:12]) for a in iv.out]
    # timed remark, then the pointer, whose four topics become questions to Tomas only
    assert got[0] == ("q01", "At 09:00: A ")
    assert iv.out[1]["stock_reply"] and iv.out[1]["hints"] == ["approvals", "limits", "fees", "repeat refunds"]
    assert [a["q"] for a in iv.out[2:]] == ["h01", "h02", "h03", "h04"]
    assert {a["person_id"] for a in iv.out} == {"tomas"}
    answers = [a["answer"] for a in iv.out]
    assert any(x.startswith("R10 Approval") for x in answers) and any(x.startswith("R5 Shipping") for x in answers)
    assert iv.disclosed >= {"R10", "R5", "R6"}
    # "limits" gave the approval rule again: heard before, so not new
    assert [a["new"] for a in iv.out[2:4]] == [True, False]


async def test_a_topic_moves_to_the_next_person_until_someone_answers(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    iv = Interview(ctx, halden_view())
    await iv.run([("q01", "=rosa,sam,ivy", [], "How are gift returns handled?")])
    assert [(a["q"], a["person_id"], a["new"]) for a in iv.out] == [
        ("q01", "rosa", False), ("q01b", "sam", False), ("q01c", "ivy", True)]
    assert iv.out[-1]["answer"].startswith("R8 Gifts")


async def test_nobody_is_asked_the_same_question_twice_and_the_budget_holds(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    iv = Interview(ctx, halden_view(), max_questions=3)
    await iv.run([("q01", "=ivy", [], "How do gifts work?"), ("q02", "=ivy", [], "how do  GIFTS work?")])
    assert len(iv.out) == 1
    await iv.run([(f"x{i}", "=sam", [], f"Question {i} about errors?") for i in range(5)])
    assert len(iv.out) == 3 and iv.left == 0
    assert any(r.get("event") == "question_budget_spent" for r in ctx.log())


class FlakyCtx(Ctx):
    """Sim Hours in an outage: ask_person answers HTTP 503 (Larkspur run 3, from 13:48 UTC)."""

    def __init__(self, tmp_path: Path, fail_first: int = 0, always: bool = False) -> None:
        super().__init__(tmp_path)
        self.fail_left, self.always = fail_first, always

    async def tool(self, name: str, values: dict[str, Any]) -> Any:
        if name == "ask_person" and (self.always or self.fail_left > 0):
            self.fail_left -= 1
            self.calls.append((name, values))
            raise WorldError("ask_person: HTTP 503", retryable=True)
        return await super().tool(name, values)


def fake_time(iv: Interview) -> tuple[list[float], list[float]]:
    now, waits = [0.0], []

    async def sleep(s: float) -> None:
        waits.append(s)
        now[0] += s

    iv.clock, iv.sleep = (lambda: now[0]), sleep
    return now, waits


async def test_an_outage_is_waited_out_and_the_same_question_asked_again(tmp_path: Path) -> None:
    ctx = FlakyCtx(tmp_path, fail_first=3)
    iv = Interview(ctx, halden_view())
    _, waits = fake_time(iv)
    await iv.run([("q01", "=ivy", [], "How are gift returns handled?")])
    assert waits == [5.0, 10.0, 20.0]
    assert [(a["q"], a["person_id"], a["ok"]) for a in iv.out] == [("q01", "ivy", True)]
    assert iv.out[0]["answer"].startswith("R8 Gifts") and iv.left == 59  # the failed tries are not counted
    assert sum(1 for r in ctx.log() if r.get("outage")) == 3


async def test_a_long_outage_stops_the_interview_and_the_build_goes_on(tmp_path: Path) -> None:
    ctx = FlakyCtx(tmp_path, always=True)
    iv = Interview(ctx, halden_view())
    _, waits = fake_time(iv)
    got = await iv.run([(f"q{i:02d}", "=ivy", [], f"Question {i} about gifts?") for i in range(10)])
    assert got == [] and iv.out == [] and iv.stopped == "outage"
    assert 600 <= sum(waits) <= 600 + 60  # ten minutes of outage, then stop
    assert any(r.get("event") == "interview_stopped" and r["why"] == "outage" for r in ctx.log())
    asked = len(ctx.calls)
    assert await iv.run([("q99", "=ivy", [], "One more?")]) == [] and len(ctx.calls) == asked  # no more asking


async def test_the_interview_stops_when_its_time_is_spent(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    iv = Interview(ctx, halden_view())
    now, _ = fake_time(iv)
    await iv.run([("q01", "=ivy", [], "How are gift returns handled?")])
    now[0] += 1501
    assert await iv.run([("q02", "=sam", [], "Anything about errors?")]) == []
    assert iv.stopped == "time" and len(iv.out) == 1


async def test_suggested_questions_come_from_view_in_order() -> None:
    q = suggested_queue(halden_view())
    assert [(x[0], x[1]) for x in q][:3] == [("s01", "=rosa"), ("s02", "=rosa"), ("s03", "=tomas")]
    assert len(q) == 6


async def test_documents_are_read_without_spending_questions(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path, docs={"returns": "Returns within 30 days get a full refund."})
    docs = await read_documents(ctx, ctx.ftools)
    assert docs == [{"id": "returns", "title": "Returns", "text": "Returns within 30 days get a full refund."}]
    assert ("policy_read", {"policy_id": "returns"}) in ctx.calls
    context = make_context({"request_text": HALDEN_REQUEST}, halden_view(), [], docs)
    assert context["documents"][0]["id"] == "returns" and context["brief"]


# -- the mold's checks ------------------------------------------------------------------------------

def test_a_rule_nobody_stated_becomes_a_default_with_a_reason() -> None:
    m = {"rules": [{"id": "R1", "title": "Window", "text": "30 days.", "params": [], "sources": ["q03 (ivy)", "q99"]},
                   {"id": "R1", "title": "Again", "text": "dup", "params": [], "sources": ["brief"]},
                   {"id": "R7", "title": "Bonus", "text": "Refund $5 extra.", "params": [], "sources": ["q42"]}],
         "defaults": [{"id": "D1", "text": "Reject means no refund.", "reason": "", "risk": "weird"}],
         "money": {"approval_limit": "$250", "approval_rule": "above", "sources": ["s03", "nope"]},
         "operations": [{"topic": "retries", "what_to_do": "retry", "sources": []}],
         "scheduled_jobs": []}
    problems = moldlib.check_mold(m, answered={"q03", "s03"})
    assert [r["id"] for r in m["rules"]] == ["R1", "R1b"]
    assert m["rules"][0]["sources"] == ["q03"] and m["rules"][1]["sources"] == ["brief"]
    d = {x["id"]: x for x in m["defaults"]}
    assert d["D-R7"]["risk"] == "money" and d["D-R7"]["default"] and d["D-R7"]["reason"]
    assert d["D1"]["reason"] and d["D1"]["risk"] == "customer"
    assert m["money"]["sources"] == ["s03"] and m["operations"][0]["default"] is True
    assert any("R7" in p for p in problems) and any("q99" in p for p in problems)


def test_policy_params_flatten_rule_numbers() -> None:
    m = {"rules": [{"id": "R10", "params": [{"name": "Approval limit", "value": "250", "unit": "USD"}]}],
         "money": {"approval_limit": "$250"}}
    assert moldlib.policy_params(m) == {"R10.approval_limit": "250", "approval_limit": "250"}  # a plain number


def test_a_mentioned_rule_is_not_a_rule_and_numbers_must_come_from_the_sources() -> None:
    texts = {"s04": "R2 Late returns. Day 31 to day 60 get store credit. After day 60, no return unless R3 applies.",
             "p09": "R4 Final sale. Final-sale items cannot be returned unless defective.",
             "t01": "Any single refund above $250 needs approval. Exactly $250 does not.",
             "brief": "We sell outdoor gear.", "request": ""}
    m = {"rules": [
        {"id": "R2", "title": "Late", "text": "...", "params": [{"name": "end", "value": "60"}], "sources": ["s04"]},
        {"id": "R3", "title": "Extended", "text": "No return after 60 unless R3.", "params": [],
         "sources": ["s04"]},
        {"id": "R4", "title": "Final sale", "text": "...", "params": [{"name": "fee", "value": "9 USD"}],
         "sources": ["p09"]},
        {"id": "R10", "title": "Approval", "text": "...", "params": [{"name": "limit", "value": "$250"}],
         "sources": ["t01"]}],  # an answer that states no numbered rule may teach a numbered one
        "defaults": []}
    problems = moldlib.check_mold(m, answered=set(texts) - {"brief", "request"}, texts=texts)
    assert [r["id"] for r in m["rules"]] == ["R2", "R4", "R10"]
    d = m["defaults"][0]
    assert d["id"] == "D-R3" and "R2" in d["reason"] and d["default"]
    assert m["rules"][1]["params"][0]["unsourced"] is True and "unsourced" not in m["rules"][0]["params"][0]
    assert any("R4.fee" in p for p in problems)
    assert moldlib.numbers_in("three returns in 90 days, $1,250.50") == {"3", "90", "1250.50"}


async def test_signals_point_at_rules_never_stated(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    iv = Interview(ctx, halden_view())
    await iv.run([("a", "=ivy", [], "How do we handle late returns?"), ("b", "=ivy", [], "How do kits work?"),
                  ("c", "=ivy", [], "What is the weather?"), ("d", "=ivy", [], "Anything else?")])
    sig = " | ".join(iv.signals())
    assert "mentions but nobody has stated yet: R3" in sig  # R2 says "unless R3 applies"
    assert "not been heard at all: R1, R4, R5, R6, R7, R8, R9, R10, R11" in sig
    assert "ivy says" in sig and "specific one" in sig


async def test_a_repeat_goes_on_only_to_the_people_the_question_names(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    iv = Interview(ctx, halden_view())
    await iv.run([("a", "tomas", [], "Which refunds need approval?"),
                  ("b", "tomas", [], "What is the approval limit?"),  # repeat: nobody else is tried
                  ("c", "tomas,sam", [], "Who approves refunds?")])  # repeat: sam is named, so sam is asked
    assert [(r["q"], r["person_id"]) for r in iv.out] == [("a", "tomas"), ("b", "tomas"), ("c", "tomas"),
                                                         ("cb", "sam")]


async def test_the_interview_learns_who_owns_a_slot(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    iv = Interview(ctx, halden_view(), learn=True)
    await iv.run([("p01", "rosa,ivy", ["core_rules"], "How do gift returns work?"),
                  ("p02", "rosa,ivy", ["core_rules"], "How do kit returns work?"),
                  ("p03", "rosa,ivy", ["success"], "What is the weekly volume, how many?")])
    # rosa gave a stock reply on core_rules and ivy a new fact: ivy is asked first from then on
    assert [(r["q"], r["person_id"]) for r in iv.out] == [("p01", "rosa"), ("p01b", "ivy"), ("p02", "ivy"),
                                                         ("p03", "rosa")]
    assert iv.owner == {"core_rules": "ivy", "success": "rosa"} and iv.misses == {("rosa", "core_rules"): 1}


def test_similar_questions_are_the_same_question() -> None:
    assert similar("What happens when an approval request in team chat is rejected?",
                   "What happens when an approval is rejected?")
    assert similar("Which policy rules change most often and who decides a change?", "Which policy rules change most often?")
    assert not similar("What if a customer gives no order number?", "What should the app do when the order id is missing?")
    assert not similar("Can approval decisions arrive twice?", "What should we know about approvals?")


async def test_a_hint_topic_already_asked_is_not_asked_again(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    iv = Interview(ctx, halden_view(), learn=True)
    await iv.run([("s03", "=tomas", [], "Which refunds need your approval?"), ("x", "=tomas", [], "Hello?"),
                  ("y", "=tomas", [], "Anything else?")])
    # the pointer names approvals, limits, fees, repeat refunds; approvals was asked already (s03)
    assert [r["q"] for r in iv.out] == ["s03", "x", "y", "h01", "h02", "h03"]
    assert "approvals" not in " ".join(r["question"] for r in iv.out if r["q"].startswith("h"))
    assert any(r.get("event") == "hint_skipped" and r["topic"] == "approvals" for r in ctx.log())


# -- the whole flow, with a fake model server -------------------------------------------------------

PLAN = {"known_from_brief": ["about 400 requests a week"], "questions": [
    {"slot": "money", "to": ["tomas"], "question": "Is there a fee for the return shipping label?"},
    {"slot": "exceptions", "to": ["ivy"], "question": "How are gift returns handled?"},
    {"slot": "core_rules", "to": ["Ivy Chen"], "question": "What is the return window, and is day 30 inside it?"}]}
REVIEW = {"followups": [{"slot": "faults", "to": ["sam"], "question": "Can approval decisions arrive twice?",
                        "why": "faults slot"}]}
MOLD = {
    "product": {"name": "Returns desk", "summary": "Answers return requests."},
    "request_kinds": [{"kind": "ticket.created", "what": "a customer ticket", "payload": ["ticket_id", "order_id"]}],
    "rules": [
        {"id": "R1", "title": "Return window", "text": "Day 0 is delivery; day 30 inside.",
         "params": [{"name": "window_days", "value": "30", "unit": "days"}], "sources": ["p03"]},
        {"id": "R5", "title": "Shipping", "text": "$8 label fee unless our error.",
         "params": [{"name": "label_fee", "value": "8", "unit": "USD"}], "sources": ["p01", "q99"]},
        {"id": "R8", "title": "Gifts", "text": "Store credit only.", "params": [], "sources": ["p02"]},
        {"id": "R10", "title": "Approval", "text": "Above $250 waits; exactly $250 does not.",
         "params": [{"name": "limit", "value": "250", "unit": "USD"}], "sources": ["s03"]},
        {"id": "R11", "title": "Hand to a person", "text": "Injury, legal, dispute, >3 returns in 90 days.",
         "params": [], "sources": ["s02"]},
        {"id": "R13", "title": "Loyalty bonus", "text": "Refund $5 extra to members.", "params": [],
         "sources": ["q42"]}],
    "defaults": [{"id": "D1", "text": "Refunds go back to the original payment method",
                  "reason": "Nobody said where refunds go.", "risk": "money", "ask": "tomas"},
                 {"id": "D2", "text": "Use the customer's first name", "reason": "Friendlier.", "risk": "low"},
                 {"id": "D3", "text": "A defective item is replaced, never refunded",
                  "reason": "Nobody said how defects work.", "risk": "money", "ask": "ivy"}],
    "money": {"approval_limit": "$250", "approval_rule": "above $250", "approval_channel": "refund-approvals",
              "money_tools": ["payments_refund"], "notes": "", "sources": ["s03", "f01"]},
    "handoff": {"when": ["injury"], "how": "pass to a person", "sources": ["s02"]},
    "replies": {"style": "plain", "signature": "Halden Trail Support", "cite_rules": True, "sources": ["s05"]},
    "operations": [{"topic": "duplicate approvals", "what_to_do": "act once per approval_id", "sources": ["f01"]},
                   {"topic": "rate limits", "what_to_do": "slow down", "sources": []}],
    "scheduled_jobs": [],
    "success": {"measure": "routine tickets closed without a person", "targets": ["70%"], "sources": ["s01"]},
    "open_questions": []}
CONFIRM = {"updates": [{"id": "D1", "outcome": "confirmed", "text": ""},
                       {"id": "D3", "outcome": "changed", "text": "Defects are covered 1 year; replace first."},
                       {"id": "D-R13", "outcome": "changed", "text": "Members get $5."}]}  # D-R13 got no answer


class ModelServer:
    """Answers each discovery step by its system prompt."""

    def __init__(self) -> None:
        self.steps: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        system = next((m["content"] for m in body["messages"] if m["role"] == "system"), "")
        for key, step, data in (("plan a discovery", "plan", PLAN), ("review a discovery", "review", REVIEW),
                                ("write the mold", "mold", MOLD), ("For each default", "confirm", CONFIRM)):
            if key in system:
                self.steps.append(step)
                return httpx.Response(200, json={"choices": [{"message": {"role": "assistant",
                                                                          "content": json.dumps(data)}}],
                                                 "usage": {"prompt_tokens": 1000, "completion_tokens": 200}})
        raise AssertionError(system[:80])


@pytest.fixture
def hub(tmp_path: Path) -> ModelHub:
    server = ModelServer()
    h = ModelHub(tmp_path / "calls.jsonl", tmp_path / "io.jsonl", kill_file=tmp_path / "KILL", env=LOCAL,
                 transport=httpx.MockTransport(server))
    h.server = server  # type: ignore[attr-defined]
    return h


async def test_run_discovery_end_to_end(tmp_path: Path, hub: ModelHub) -> None:
    ctx = Ctx(tmp_path)
    order = {"order_id": "order-1", "run_id": "run", "client_name": "Halden Trail", "request_text": HALDEN_REQUEST}
    answers, mold = await run_discovery(ctx, hub, view=halden_view(), order=order, app_tools=[])
    await hub.aclose()
    # the second review only repeated a question already asked, so the rounds stopped there
    assert hub.server.steps == ["plan", "review", "review", "mold", "confirm"]  # type: ignore[attr-defined]
    ids = [a["q"] for a in answers]
    # suggested questions first, then the plan, then the review's follow-up, then the confirmation
    assert ids[:6] == ["s01", "s02", "s03", "s04", "s05", "s06"]
    assert ids.index("p01") < ids.index("i11") < ids.index("f01") < ids.index("c01")
    # the intro round: each person's "ask me about" reply became questions to them (Sam's two facts)
    hints = [a for a in answers if a["q"].startswith("h") and a["person_id"] == "sam"]
    assert {a["answer"][:10] for a in hints if a["new"]} == {"Test mode ", "Approvals "}
    assert len(answers) <= 60
    heard = {a["answer"] for a in answers if a.get("ok")}
    assert any(a.startswith("R5 Shipping") for a in heard) and any(a.startswith("R8 Gifts") for a in heard)
    assert ctx.people.found(list(heard)) <= FACTS

    rules = {r["id"]: r for r in mold["rules"]}
    assert set(rules) >= {"R1", "R5", "R8", "R10", "R11"} and "R13" not in rules
    assert rules["R5"]["sources"] == ["p01"]  # q99 was never asked: dropped
    # the rule nobody stated is a default; a new answer confirms or changes a default; stock replies do neither
    defaults = {d["id"]: d for d in mold["defaults"]}
    assert "D-R13" in defaults and defaults["D-R13"]["default"] and defaults["D-R13"]["reason"]
    assert defaults["D1"]["confirmed_by"] == {"q": "c01", "person": "tomas"}
    assert "D3" not in defaults and rules["R-D3"]["sources"] == ["c02"]
    assert defaults["D-R13"]["asked"] == "c03" and defaults["D-R13"]["answer"] == "no new information"
    assert all(d["reason"] for d in mold["defaults"])
    assert mold["policies"][0]["params"]["R10.limit"] == "250"
    assert next(o for o in mold["operations"] if o["topic"] == "rate limits")["default"] is True
    assert mold["discovery"]["questions_asked"] == len(answers)
    # every new fact is cited somewhere, or kept word for word for the builder
    cited = moldlib.cited_ids(mold)
    for a in answers:
        if a.get("new"):
            assert a["q"] in cited or any(u["q"] == a["q"] for u in mold["uncited_facts"])
    assert any(u["answer"].startswith("Test mode") for u in mold["uncited_facts"])

    events = [r.get("event") for r in ctx.log()]
    for e in ("context", "plan", "review", "confirm", "mold_checks"):
        assert e in events

    moldlib.write(tmp_path, mold)
    saved = yaml.safe_load((tmp_path / "mold" / "mold.yaml").read_text(encoding="utf-8"))
    assert saved["rules"] == mold["rules"]
    md = (tmp_path / "mold" / "MOLD.md").read_text(encoding="utf-8")
    assert "| R10 |" in md and "D-R13" in md

    usage = [json.loads(x) for x in (tmp_path / "calls.jsonl").read_text().splitlines()]
    assert sum(1 for r in usage if r["event"] == "call") == 5


async def test_without_ask_person_the_mold_comes_from_the_brief_only(tmp_path: Path, hub: ModelHub) -> None:
    ctx = Ctx(tmp_path)
    answers, mold = await run_discovery(ctx, hub, view=halden_view(), order={"request_text": HALDEN_REQUEST},
                                        app_tools=[], ftools={"view": {}})
    await hub.aclose()
    assert answers == [] and hub.server.steps == ["mold"]  # type: ignore[attr-defined]
    assert mold["rules"] == []  # every rule cited questions that were never asked
    assert any(d["id"] == "D-R10" for d in mold["defaults"])


def test_the_mold_keeps_the_approval_limit_a_number_and_the_words_in_the_rule() -> None:
    from factory.mold import money_of, policy_params
    raw = {"approval_limit": "$250; a refund or credit above $250 needs approval, $250 exactly does not",
           "approval_rule": "R10 Approval: above $250 waits.", "sources": ["s1"]}
    m = money_of(raw)
    assert m["approval_limit"] == "250" and "$250 exactly does not" in m["approval_rule"]
    assert money_of({"approval_limit": "250"}) == {"approval_limit": "250"}
    assert policy_params({"rules": [], "money": raw})["approval_limit"] == "250"


# -- late facts: a fact heard in the confirmation round, after the mold was written (Larkspur run 2) ----------

LARK_MOLD = {
    "rules": [{"id": "R1", "title": "Missing items", "text": "Refund the meal's price to the card.", "params": [],
               "sources": ["p01"]}],
    "defaults": [{"id": "D1", "text": "Do not move money and send the ticket to Aoife when an approval is rejected",
                  "reason": "Nobody said.", "risk": "money", "ask": "aoife"},
                 {"id": "D4", "text": "Until a limit is confirmed, all refunds and credits go through approval",
                  "reason": "No limit stated.", "risk": "money", "ask": "aoife"}],
    "money": {"approval_limit": "not stated", "approval_rule": "not stated; see D4", "sources": []}}
LATE_ANSWER = "Refunds of €300.00 or more need my approval in #accounts before money moves."


class LateServer:
    """The confirm step finds the answer off topic for both defaults; the late-facts step places it."""

    def __init__(self, late: dict[str, Any]) -> None:
        self.steps: list[str] = []
        self.late = late

    def __call__(self, request: httpx.Request) -> httpx.Response:
        system = next(m["content"] for m in json.loads(request.content)["messages"] if m["role"] == "system")
        if "For each default" in system:
            step, data = "confirm", {"updates": [{"id": "D1", "outcome": "no_answer", "text": ""},
                                                 {"id": "D4", "outcome": "no_answer", "text": ""}]}
        elif "written before these facts arrived" in system:
            step, data = "late", self.late
        else:
            raise AssertionError(system[:80])
        self.steps.append(step)
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": json.dumps(data)}}],
                                         "usage": {"prompt_tokens": 100, "completion_tokens": 50}})


class ConfirmInterview:
    """The Interview's surface confirm_defaults uses: Aoife answers both confirmations with the €300 rule."""

    def __init__(self, tmp_path: Path) -> None:
        self.ctx, self.left = Ctx(tmp_path), 10

    async def run(self, queue: list[Any]) -> list[dict[str, Any]]:
        out = []
        for i, (q, _who, rules, text) in enumerate(queue):
            out.append({"q": q, "person_id": "aoife", "rules": rules, "question": text, "ok": True,
                        "new": i == 0, "answer": LATE_ANSWER})
        return out


def late_hub(tmp_path: Path, late: dict[str, Any]) -> ModelHub:
    server = LateServer(late)
    h = ModelHub(tmp_path / "calls.jsonl", tmp_path / "io.jsonl", kill_file=tmp_path / "KILL", env=LOCAL,
                 transport=httpx.MockTransport(server))
    h.server = server  # type: ignore[attr-defined]
    return h


async def test_a_limit_heard_in_the_confirmation_round_reaches_the_policy(tmp_path: Path) -> None:
    from copy import deepcopy

    from factory.discovery import confirm_defaults
    late = {"money": {"approval_limit": "€300.00", "approval_rule": "Refunds of €300.00 or more need approval",
                      "sources": ["c01"]},
            "rules": [], "settled_defaults": ["D4"]}
    hub, iv, mold = late_hub(tmp_path, late), ConfirmInterview(tmp_path), deepcopy(LARK_MOLD)
    await confirm_defaults(hub, iv, {"people": [{"id": "aoife", "name": "Aoife", "role": "accounts"}]}, mold, 3)
    await hub.aclose()
    assert hub.server.steps == ["confirm", "late"]  # type: ignore[attr-defined]
    assert mold["money"]["approval_limit"] == "€300.00" and "c01" in mold["money"]["sources"]
    assert [d["id"] for d in mold["defaults"]] == ["D1"]  # D4 guessed what the fact now states
    assert moldlib.policy_params(mold)["approval_limit"] == "299.99"  # "or more": exactly €300 waits
    assert "c01" in moldlib.cited_ids(mold)  # no longer only an uncited fact
    assert any(r.get("event") == "late_facts" and r["money"] for r in iv.ctx.log())


async def test_a_late_fact_never_brings_a_number_nobody_said(tmp_path: Path) -> None:
    from copy import deepcopy

    from factory.discovery import fold_late_facts
    late = {"money": {"approval_limit": "$500", "approval_rule": "above $500", "sources": ["c01"]},
            "rules": [{"title": "Invented", "text": "Credit $9 extra.", "params": [{"name": "extra", "value": "9"}],
                       "sources": ["zz"]}],
            "settled_defaults": ["D4"]}
    hub, iv, mold = late_hub(tmp_path, late), ConfirmInterview(tmp_path), deepcopy(LARK_MOLD)
    rec = {"q": "c01", "person_id": "aoife", "question": "?", "answer": LATE_ANSWER, "ok": True, "new": True}
    await fold_late_facts(hub, iv, mold, [rec])
    await hub.aclose()
    # $500 is not in what Aoife said, and the rule cites a fact that is not a late one: nothing changes
    assert mold["money"] == LARK_MOLD["money"] and mold["rules"] == LARK_MOLD["rules"]
    assert [d["id"] for d in mold["defaults"]] == ["D1", "D4"]


def test_or_more_puts_the_limit_itself_behind_approval_and_only_once() -> None:
    from factory.mold import money_of
    m = money_of({"approval_limit": "€300.00", "approval_rule": "Refunds of €300.00 or more need approval"})
    assert m["approval_limit"] == "299.99" and money_of(m)["approval_limit"] == "299.99"
    assert money_of({"approval_limit": "300", "approval_rule": "at least €300 waits"})["approval_limit"] == "299.99"
    # "above" keeps the limit; "3 or more returns" is not about the limit's amount
    assert money_of({"approval_limit": "250", "approval_rule": "above $250 waits"})["approval_limit"] == "250"
    assert money_of({"approval_limit": "250",
                     "approval_rule": "above $250; 3 or more returns go to a person"})["approval_limit"] == "250"


def test_the_servers_own_failure_is_an_outage_but_run_ended_and_refusals_are_not() -> None:
    from factory.world import _err_retryable
    assert _err_retryable({"code": "internal", "message": "the call failed"})  # Larkspur run 3
    assert _err_retryable({"code": -32603, "message": ""})
    assert _err_retryable({"code": "busy", "message": "Service unavailable, try again"})
    assert not _err_retryable({"code": "run_ended", "message": "the run has ended"})
    assert not _err_retryable({"code": "person_unknown", "message": "no such person"})
