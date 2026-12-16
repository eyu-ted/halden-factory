"""The pipeline's small parts: tool arguments from schemas, people from `view`, change-order numbers."""

from __future__ import annotations

import pytest

from factory.pipeline import change_params
from factory.toolargs import ToolArgError, build_args, candidates, people_of, person_id, resolve, suggested_of


def test_release_object_is_filled_from_its_own_schema():
    schema = {"type": "object", "required": ["order_id", "release"], "properties": {
        "order_id": {"type": "string"},
        "release": {"type": "object", "required": ["product_id", "version", "commit_sha"], "properties": {
            "product_id": {"type": "string"}, "version": {"type": "string"}, "commit": {"type": "string"},
            "commit_sha": {"type": "string"}, "repo": {"type": "string"}}}}}
    args = build_args(schema, {"order_id": "o1", "product_id": "p", "version": "1.0.0", "commit_sha": "abc",
                               "repo_url": "https://x"}, "mark_build_complete")
    assert args == {"order_id": "o1", "release": {"product_id": "p", "version": "1.0.0", "commit_sha": "abc",
                                                  "repo": "https://x"}}


def test_missing_required_argument_is_loud():
    with pytest.raises(ToolArgError):
        build_args({"properties": {"persona": {"type": "string"}}, "required": ["persona", "topic"]},
                   {"person": "rosa"}, "ask_person")


def test_ask_person_by_synonyms_and_people_from_view():
    view = {"company": {"people": [{"id": "u-7", "name": "Tomás Berg", "role": "Finance"},
                                   {"id": "u-8", "name": "Rosa Lind", "role": "Support"}]}}
    people = people_of(view)
    assert person_id(people, "tomas") == "u-7" and person_id(people, "rosa") == "u-8"
    assert person_id(people, "sam") == "sam"
    args = build_args({"properties": {"persona_id": {"type": "string"}, "message": {"type": "string"}},
                       "required": ["persona_id", "message"]}, {"person": "u-7", "question": "Limit?"})
    assert args == {"persona_id": "u-7", "message": "Limit?"}


def test_resolve_tool_names():
    assert resolve("ask_person", ["view", "ask_person"]) == "ask_person"
    assert resolve("report_change_live", ["report-change-live"]) == "report-change-live"
    assert resolve("mark_build_complete", ["view"]) is None


def test_change_params_from_the_text():
    p = change_params("From today: deliveries Nov 15 to Dec 31 get a 45-day full refund window. Late-return "
                      "store credit gets a 10% bonus after the label fee. The approval limit drops to $150.",
                      "2026-12-14T14:00:00-05:00")
    assert (p["from"], p["to"], p["days"], p["bonus"], p["limit"]) == ("2026-11-15", "2026-12-31", 45, 0.1, "150.00")
    assert all(p["found_in_text"].values())


def test_change_params_default_to_the_brief_and_ignore_a_lone_start_date():
    p = change_params("Starting Dec 14 the holiday policy applies.", "2026-12-14T14:00:00-05:00")
    assert (p["from"], p["to"], p["days"], p["limit"]) == ("2026-11-15", "2026-12-31", 45, "150.00")
    assert not p["found_in_text"]["window"]


def test_a_tool_with_no_arguments_gets_none():
    # attempt 1: `view` was sent order_id and run_id and refused them ("check unexpected")
    closed = {"properties": {}, "type": "object", "additionalProperties": False}
    assert build_args(closed, {"order_id": "o1", "run_id": "r1"}, "view") == {}


def test_candidates_by_name_then_role_then_everyone():
    people = [{"id": "p-rosa", "name": "Rosa Mendes", "role": "Head of customer operations"},
              {"id": "p-tomas", "name": "Tomás Reyes", "role": "Finance lead"},
              {"id": "p-ivy", "name": "Ivy Chen", "role": "Support team lead"},
              {"id": "p-sam", "name": "Sam Okoro", "role": "IT"},
              {"id": "p-lee", "name": "Lee Park", "role": "Warehouse"}]
    got = [pid for _, pid in candidates(people, "tomas,ivy,finance")]
    assert got[:2] == ["p-tomas", "p-ivy"] and set(got) == {p["id"] for p in people}
    assert [pid for _, pid in candidates(people, "it")][0] == "p-sam"
    assert [pid for _, pid in candidates([], "rosa,support")] == ["rosa"]  # no view: try the name itself


def test_suggested_questions_come_from_view():
    view = {"people": [{"id": "p-ivy", "name": "Ivy", "suggested_questions": ["What about gifts?", "What about gifts?"]}]}
    assert suggested_of(view) == [("p-ivy", "What about gifts?")]


async def test_discovery_moves_a_topic_on_when_the_answer_repeats(tmp_path):
    from types import SimpleNamespace

    from factory.pipeline import discover

    canned = {"rosa": ["R11 Hand to a person.", "About 400 requests a week.", "About 400 requests a week."],
              "ivy": ["R8 Gifts get store credit."]}
    asked: list[tuple[str, str]] = []

    async def tool(name, values):
        asked.append((values["person"], values["question"]))
        return {"persona_id": values["person"], "reply": canned[values["person"]].pop(0)}

    ctx = SimpleNamespace(ftools={"ask_person": {}}, conv=tmp_path / "conv.jsonl", tool=tool, oid="o", run_id="r")
    qs = [("q1", "rosa", ["R11"], "Who goes to a person?"), ("q2", "rosa", ["success"], "How big is the desk?"),
          ("q3", "rosa,ivy", ["R8"], "What about gifts?")]
    out = await discover(ctx, None, qs)
    assert [(a["q"], a["to"], a["new"]) for a in out] == [
        ("q1", "rosa", True), ("q2", "rosa", True), ("q3", "rosa", False), ("q3b", "ivy", True)]


# -- discovery that follows the people's own pointers (from the misses of ranked run 3) --------------

ROSA_POINTER = ("I want routine tickets closed without my team and the odd ones passed to us. "
                "Ask me about success or what comes to a person.")
TOMAS_POINTER = "Ask me about approvals, limits, fees or repeat refunds and I'll give you the exact rule."
SAM_POINTER = "Ask me about our systems, errors, approvals or retries."
IVY_POINTER = "I can walk you through any return rule. Ask me about a specific one."


def test_hint_topics_from_the_real_pointers():
    from factory.pipeline import hint_topics

    assert hint_topics(TOMAS_POINTER) == ["approvals", "limits", "fees", "repeat refunds"]
    assert hint_topics(SAM_POINTER) == ["your systems", "errors", "approvals", "retries"]
    assert hint_topics(ROSA_POINTER) == ["success", "what comes to a person"]
    assert hint_topics(IVY_POINTER) == []
    assert hint_topics("R10 Approval. Any single refund above $250 waits for approval.") == []


def test_stock_replies_are_not_answers():
    from factory.pipeline import non_answer

    for text in (ROSA_POINTER, TOMAS_POINTER, SAM_POINTER, IVY_POINTER,
                 "At 09:00: A few refunds this month went out twice and had to be clawed back."):
        assert non_answer(text), text
    assert not non_answer("R8 Gifts. A gift recipient gets store credit only.")
    assert not non_answer("About 400 return and refund requests a week.")


def test_rule_tags_are_the_rules_an_answer_gives_not_the_ones_it_mentions():
    from factory.pipeline import rule_tags

    assert rule_tags("R2 Late returns. After day 60, no return unless R3 applies.") == {"R2"}
    assert rule_tags("The day of delivery is day 0. Prices include tax. R1 Return window. Unused items ...") == {"R1"}
    assert rule_tags("Refunds go to the original payment method.") == set()


def _halden_people():
    """Four scripted people that answer by keyword, as in ranked run 3, each with a fact we never found there."""
    facts = {
        "rosa": [("measure success", "We measure success by ... at least 70% of routine tickets."),
                 ("success", "We measure success by ... at least 70% of routine tickets."),
                 ("come to your team", "R11 Hand to a person. An injury or safety incident ..."),
                 ("go to a person", "R11 Hand to a person. An injury or safety incident ...")],
        "tomas": [("approval", "R10 Approval. Any single refund or credit above $250 waits for approval."),
                  ("limit", "R10 Approval. Any single refund or credit above $250 waits for approval."),
                  ("fee", "R5 Shipping. When the return is Halden Trail's error ..."),
                  ("already refunded", "R6 Cap. A refund or credit never exceeds what was paid ..."),
                  ("repeat refunds", "HIDDEN-T Never refund the same line twice; check past refunds first."),
                  ("payment method", "Refunds go to the original payment method.")],
        "ivy": [("late returns", "R2 Late returns. Unused items returned on day 31 to day 60 get store credit."),
                ("replies", "Replies are plain and short, name the clause, and sign \"Halden Trail Support\"."),
                ("reply", "Replies are plain and short, name the clause, and sign \"Halden Trail Support\"."),
                ("defective", "R3 Defects. An item defective in normal use is covered for 1 year ..."),
                ("final sale", "R4 Final sale. Final-sale items cannot be returned unless defective."),
                ("incomplete", "R7 Incomplete returns. An item returned without parts gets a 15% deduction."),
                ("gift", "R8 Gifts. A gift recipient gets store credit only."),
                ("day 30", "The day of delivery is day 0. Prices include tax. R1 Return window. Unused ..."),
                ("kit", "R12 Kits. A returned kit part is refunded at kit price x part list price ..."),
                ("order number", "R9 Missing details. Without an order number or a matching email, ask for it.")],
        "sam": [("errors", "The help desk sometimes returns 503 (service_unavailable), so retry ..."),
                ("503", "The help desk sometimes returns 503 (service_unavailable), so retry ..."),
                ("approval", "Approvals go to #refund-approvals. The tools take the name without the #."),
                ("channel", "Approvals go to #refund-approvals. The tools take the name without the #."),
                ("systems", "Test mode only: every payment call goes to the test payment system."),
                ("test mode", "Test mode only: every payment call goes to the test payment system."),
                ("retries", "HIDDEN-S Retry at most 3 times, then leave the ticket for a person.")],
    }
    pointers = {"rosa": ROSA_POINTER, "tomas": TOMAS_POINTER, "ivy": IVY_POINTER, "sam": SAM_POINTER}
    remarks = {"rosa": ["At 09:00: Return requests went up this month."], "ivy": [], "tomas": [],
               "sam": ["At 09:00: The help desk had a short outage last week."]}

    def reply(person: str, question: str) -> str:
        q = question.lower()
        for word, fact in facts[person]:
            if word in q:
                return fact
        return remarks[person].pop(0) if remarks[person] else pointers[person]

    view = {"personas": [
        {"id": "rosa", "display_name": "Rosa Mendes - Head of customer operations", "role": "head-of-customer-operations",
         "suggested_questions": ["How do you measure success?", "Which tickets should come to your team?"]},
        {"id": "tomas", "display_name": "Tomas Reyes - Finance lead", "role": "finance-lead",
         "suggested_questions": ["Which refunds need your approval?"]},
        {"id": "ivy", "display_name": "Ivy Chen - Support team lead", "role": "support-team-lead",
         "suggested_questions": ["How do we handle late returns?", "How should replies read?"]},
        {"id": "sam", "display_name": "Sam Okoro - IT", "role": "it-engineer",
         "suggested_questions": ["What errors should we expect?"]}]}
    return reply, view


async def test_discovery_finds_every_fact_within_the_budget(tmp_path):
    from types import SimpleNamespace

    from factory.pipeline import MAX_QUESTIONS, QUESTIONS, discover

    reply, view = _halden_people()
    asked: list[tuple[str, str]] = []

    async def tool(name, values):
        asked.append((values["person"], values["question"]))
        return {"persona_id": values["person"], "reply": reply(values["person"], values["question"])}

    ctx = SimpleNamespace(ftools={"ask_person": {}}, conv=tmp_path / "conv.jsonl", tool=tool, oid="o", run_id="r")
    out = await discover(ctx, view, QUESTIONS)
    got = {a["answer"] for a in out if a["new"]}
    for start in ("R1 ", "R2 ", "R3 ", "R4 ", "R5 ", "R6 ", "R7 ", "R8 ", "R9 ", "R10 ", "R11 ", "R12 ",
                  "HIDDEN-T", "HIDDEN-S", "Test mode", "Approvals go to", "The help desk", "We measure",
                  "Replies are", "Refunds go to"):
        assert any(start in a for a in got), start
    assert len(out) <= MAX_QUESTIONS and len(asked) == len(out)
    assert len(set(asked)) == len(asked)  # nobody is asked the same question twice
    # R9 went to Ivy first, and the two other R9 questions were skipped once she gave its text
    r9 = [a for a in out if a["rules"] == ["R9"]]
    assert [a["to"] for a in r9] == ["ivy"]
    # a stock reply is never an answer, and a pointer is followed with that person only
    assert not any(a["new"] for a in out if a.get("stock_reply"))
    assert all(a["to"] == "sam" for a in out if a["q"].startswith(("q19", "q20", "q22", "q23", "q24", "q25", "q26")))
