"""The builder with a scripted model and a made-up client (tour bookings): the jail holds, the harness writes the
glue, types and reading from the plan, each issue is a commit naming its issue, run, order and stage, a failing
test is repaired, and every step has a ledger row."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import httpx
import pytest

from factory import builder_prompts as P
from factory.builder import (Builder, Jail, JailError, derive, parse_files, plan_gaps, render_reading,
                             render_types, tool_list)
from factory.models import ModelHub

LOCAL = {"GEMINI_API_KEY": "test-key"}

TOOLS = [
    {"name": "bookings_get", "description": "One booking: id, paid and refunded (amounts in cents), starts_on, "
     "created_at and the customer's text.", "inputSchema": {"type": "object", "properties": {
         "booking_id": {"type": "string"}}, "required": ["booking_id"]}},
    {"name": "payments_refund", "description": "Refund a booking, in cents.", "inputSchema": {"type": "object",
     "properties": {"booking_id": {"type": "string"}, "amount": {"type": "integer"}, "reason": {"type": "string"},
                    "idempotency_key": {"type": "string"}}, "required": ["booking_id", "amount", "idempotency_key"]}},
    {"name": "desk_reply", "description": "Reply to the customer.", "inputSchema": {"type": "object", "properties": {
        "booking_id": {"type": "string"}, "text": {"type": "string"}, "idempotency_key": {"type": "string"}},
        "required": ["booking_id", "text", "idempotency_key"]}},
    {"name": "desk_note", "description": "Internal note.", "inputSchema": {"type": "object", "properties": {
        "booking_id": {"type": "string"}, "text": {"type": "string"}, "idempotency_key": {"type": "string"}},
        "required": ["booking_id", "text", "idempotency_key"]}},
    {"name": "desk_set_status", "description": "Set the status.", "inputSchema": {"type": "object", "properties": {
        "booking_id": {"type": "string"}, "status": {"type": "string", "enum": ["open", "closed", "pending",
                                                                                 "escalated"]},
        "idempotency_key": {"type": "string"}}, "required": ["booking_id", "status", "idempotency_key"]}},
    {"name": "chat_request_approval", "description": "Ask a person to approve an amount.", "inputSchema": {
        "type": "object", "properties": {"channel": {"type": "string"}, "subject": {"type": "string"},
                                         "amount": {"type": "integer"}, "reason": {"type": "string"},
                                         "idempotency_key": {"type": "string"}},
        "required": ["channel", "subject", "amount", "reason", "idempotency_key"]}},
]

MOLD = {
    "mold_version": 1, "product": {"name": "Tour desk", "summary": "Cancels tour bookings."},
    "order": {"order_id": "ord-7", "run_id": "run-7", "client_name": "Tours", "request_text": "Handle cancellations."},
    "request_kinds": [{"kind": "booking.cancel", "what": "a cancellation", "payload": ["booking_id"]},
                      {"kind": "approval.decided", "what": "", "payload": []}],
    "rules": [{"id": "T1", "title": "Notice", "text": "7 days notice or more: refund what was paid less a $10 fee.",
               "params": [{"name": "notice_days", "value": "7"}, {"name": "cancel_fee", "value": "10"}],
               "sources": ["q1"]},
              {"id": "T3", "title": "No booking", "text": "No booking found: ask which booking.", "params": [],
               "sources": ["q2"]},
              {"id": "T9", "title": "Safety", "text": "Anyone hurt goes to a person.", "params": [], "sources": ["q3"]},
              {"id": "T10", "title": "Approval", "text": "Above $250 waits for approval.", "params": [],
               "sources": ["q4"]}],
    "defaults": [], "money": {"approval_limit": "250", "approval_channel": "#tour-approvals", "sources": ["q4"]},
    "handoff": {"when": ["hurt"], "how": "status escalated", "sources": ["q3"]},
    "replies": {"style": "short", "signature": "Tours Support", "cite_rules": True, "sources": ["q5"]},
    "policies": [{"version": "v1", "effective_from": None,
                  "params": {"T1.notice_days": "7", "T1.cancel_fee": "10", "approval_limit": "250"}}],
}

FIXTURE = {"tool": "bookings_get", "kind": "read", "shape": {"booking": {"id": "str", "paid": "int"}},
           "samples": [{"args": {"booking_id": "B1"}, "response": {"status": "ok", "response": {"booking": {
               "id": "B1", "paid": 12000, "refunded": 0, "starts_on": "2026-12-30",
               "created_at": "2026-12-14T09:00:00-05:00", "text": "please cancel"}}}}], "errors": []}

PLAN = {
    "summary": "Cancel bookings by notice; approval above the limit.", "subject_arg": "booking_id",
    "types": [{"name": "Booking", "doc": "a booking", "fields": [
        {"name": "booking_id", "type": "str", "doc": ""}, {"name": "paid", "type": "Decimal", "doc": ""},
        {"name": "refunded", "type": "Decimal", "doc": ""}, {"name": "starts_on", "type": "date|None", "doc": ""}]},
        {"name": "Facts", "doc": "one request", "fields": [
            {"name": "booking_id", "type": "str", "doc": ""}, {"name": "opened_at", "type": "datetime", "doc": ""},
            {"name": "text", "type": "str", "doc": ""}, {"name": "booking", "type": "Booking|None", "doc": ""}]}],
    "reading_fields": [{"name": "injury", "type": "bool", "description": "someone was hurt", "safety": True,
                        "keywords": ["hurt", "injured"]}],
    "issues": [{"title": "Facts: read the world", "rules": [], "files": ["app/facts.py", "tests/test_facts.py"],
                "what": "gather", "tests": ["B1 from the fixture: paid $120.00"]},
               {"title": "Cancellation rules", "rules": ["T1", "T3", "T9"],
                "files": ["app/rules.py", "app/replies.py", "tests/test_rules_2.py"], "what": "decide",
                "tests": ["16 days notice, $120 paid: refund $110.00"]}],
    "rule_inputs": [{"rule": "T1", "facts": ["booking.paid", "starts_on", "opened_at"], "reading": [],
                     "how": "7+ days notice: paid less $10"},
                    {"rule": "T3", "facts": ["booking"], "reading": [], "how": "no booking: ask"},
                    {"rule": "T9", "facts": [], "reading": ["injury"], "how": "hurt: a person"},
                    {"rule": "T10", "facts": [], "reading": [], "how": "above $250: approval"}],
    "business_key": "booking id", "notes": [],
}


def block(path: str, body: str) -> str:
    return f"=== FILE: {path} ===\n{body.strip()}\n=== END FILE ===\n"


def example(path: str) -> str:
    """The worked example's file of that path (the prompts' own example is valid code for these tools)."""
    files, _ = parse_files(P.EXAMPLE)
    return files[path]


FACTS_TEST = '''
from pathlib import Path
from decimal import Decimal
from app.chassis.testing import FakeWorld
from app.facts import gather

ROOT = Path(__file__).resolve().parent.parent


class Ctx:
    def __init__(self, world):
        self.world, self.subject, self.tools = world, "B1", world.tools

    async def call(self, tool, values):
        return await self.world.call(tool, values)


async def test_the_fixture_booking_is_read_in_dollars():
    facts = await gather(Ctx(FakeWorld.from_repo(ROOT)), "booking.cancel", {"booking_id": "B1"}, None)
    assert facts.booking.paid == Decimal("120.00") and facts.opened_at.day == 14
'''

BUGGY_RULES = example("app/rules.py").replace('pol.number("T1.cancel_fee")', 'Decimal("12")')


class Scripted:
    """The model: answers each builder step by its system prompt and the issue it is asked for."""

    def __init__(self) -> None:
        self.steps: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        system = next((m["content"] for m in body["messages"] if m["role"] == "system"), "")
        user = body["messages"][-1]["content"]
        if system.startswith("You plan the build"):
            self.steps.append("analyse")
            text = json.dumps(PLAN)
        elif "# TEST OUTPUT" in user:
            self.steps.append("repair")
            text = "Fixed the fee.\n" + block("app/rules.py", example("app/rules.py"))
        elif "# NOW: issue #1" in user:
            self.steps.append("implement#1")
            text = "Facts.\n" + block("app/facts.py", example("app/facts.py")) + block("tests/test_facts.py", FACTS_TEST)
        elif "# NOW: issue #2" in user:
            self.steps.append("implement#2")
            # the rules with a bug (a hard-coded fee), and a try at writing the chassis: refused by the jail
            text = ("Rules.\n" + block("app/rules.py", BUGGY_RULES) + block("app/replies.py", example("app/replies.py"))
                    + block("tests/test_rules_2.py", example("tests/test_rules_2.py"))
                    + block("app/chassis/guard.py", "def check(*a, **k):\n    return None"))
        else:
            raise AssertionError(user[-300:])
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": text},
                                                      "finish_reason": "stop"}],
                                         "usage": {"prompt_tokens": 5000, "completion_tokens": 900}})


@pytest.fixture
def hub(tmp_path: Path) -> ModelHub:
    server = Scripted()
    h = ModelHub(tmp_path / "calls.jsonl", tmp_path / "io.jsonl", env=LOCAL, transport=httpx.MockTransport(server))
    h.server = server  # type: ignore[attr-defined]
    return h


async def test_the_builder_writes_a_passing_module_from_the_mold(tmp_path: Path, hub: ModelHub) -> None:
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    (fixtures / "bookings_get.json").write_text(json.dumps(FIXTURE), encoding="utf-8")
    b = Builder(hub, tmp_path / "repo", mold=MOLD, tools={"tools": TOOLS}, fixtures=fixtures,
                log_dir=tmp_path / "logs", ledger=tmp_path / "ledger.jsonl", product="tours")
    report = await b.run()
    await hub.aclose()
    assert report.ok, report.problems + [report.test_output[-2000:]]
    assert hub.server.steps == ["analyse", "implement#1", "implement#2", "repair"]  # type: ignore[attr-defined]
    repo = tmp_path / "repo"
    # the harness's glue: constants from the mold and the tools, not from the model
    product = (repo / "app" / "product.py").read_text(encoding="utf-8")
    assert "REQUEST_KINDS = {'booking.cancel'}" in product and "APPROVAL_CHANNEL = 'tour-approvals'" in product
    assert '"status": "desk_set_status"' in product and '"person": "escalated"' in product
    # the jail refused the chassis write, and the chassis is the harness's to the byte
    assert any("app/chassis/guard.py" in r for r in report.refused_writes)
    from factory import chassis_kit
    assert chassis_kit.verify(repo / "app" / "chassis") == (True, [])
    tool_log = [json.loads(x) for x in (tmp_path / "logs" / "builder_tools.jsonl").read_text(encoding="utf-8").splitlines()]
    assert all(not r["path"].startswith(("/", "..")) for r in tool_log)
    assert {"read", "write", "run_tests", "list"} <= {r["tool"] for r in tool_log}
    # each issue is a commit naming its issue, run, order and stage
    log = subprocess.run(["git", "log", "--format=%s|%b"], cwd=repo, capture_output=True, text=True).stdout
    assert "Facts: read the world (#1)" in log and "Cancellation rules (T1, T3, T9, T10) (#2)" in log
    assert "Repair: Cancellation rules (#2)" in log
    assert "run=run-7 order=ord-7 stage=implement" in log and "stage=repair" in log and "stage=analyse" in log
    assert (repo / "BUILD_PLAN.md").exists() and len(list((repo / "issues").glob("*.md"))) == 2
    # T10 was in no issue: the harness added it to the last rule issue and said so
    assert any("T10" in p for p in report.problems)
    # one ledger row per step, with the model calls summed
    rows = [json.loads(x) for x in (tmp_path / "ledger.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["stage"] for r in rows] == ["build.scaffold", "build.analyse", "build.implement#1",
                                          "build.implement#2", "build.verify"]
    assert rows[1]["model_calls"] == 1 and rows[3]["model_calls"] == 2 and rows[3]["commit"]
    assert all(r["harness"] == "halden-factory builder" for r in rows)


def test_the_jail_keeps_the_builder_in_app_and_tests(tmp_path: Path) -> None:
    (tmp_path / "app" / "chassis").mkdir(parents=True)
    jail = Jail(tmp_path, tmp_path / "log.jsonl")
    jail.write("app/rules.py", "x = 1\n")
    jail.write("./tests/test_x.py", "def test(): pass\n")
    for bad in ("../outside.py", "/etc/x.py", "C:/x.py", "app/chassis/guard.py", "app/product.py",
                "tests/test_contract.py", "checks/run_checks.py", "app/notes.md", ".git/hooks/pre-commit.py"):
        with pytest.raises(JailError):
            jail.write(bad, "x")
    with pytest.raises(JailError):
        jail.read("../../.env")
    assert (tmp_path / "app" / "rules.py").read_text() == "x = 1\n"
    refused = [json.loads(x) for x in (tmp_path / "log.jsonl").read_text().splitlines() if '"ok": false' in x]
    assert len(refused) == 10


def test_files_are_read_from_the_answer_and_cut_files_are_noticed() -> None:
    text = ("Here.\n=== FILE: app/a.py ===\n```python\nx = 1\n```\n=== END FILE ===\n"
            "=== FILE: app/b.py ===\ny = 2\n=== END FILE ===\n=== FILE: app/c.py ===\nz = ")
    files, cut = parse_files(text)
    assert files == {"app/a.py": "x = 1\n", "app/b.py": "y = 2\n"} and cut == ["app/c.py"]


def test_the_harness_derives_the_constants_from_the_mold_and_tools() -> None:
    d = derive(MOLD, tool_list({"tools": TOOLS}), "booking_id")
    assert d.request_kinds == ["booking.cancel"] and d.subject_arg == "booking_id"
    assert d.tools == {"reply": "desk_reply", "note": "desk_note", "status": "desk_set_status",
                       "approval": "chat_request_approval"}
    assert d.status == {"done": "closed", "waiting": "pending", "person": "escalated"}
    assert derive(MOLD, tool_list(TOOLS), "nonsense").subject_arg == "booking_id"  # from the payload


def test_types_and_reading_render_to_working_code() -> None:
    ns: dict[str, Any] = {}
    exec(compile(render_types(PLAN["types"]), "types.py", "exec"), ns)
    f = ns["Facts"]("B1")
    assert f.booking is None and f.opened_at is None and f.text == ""
    ns = {}
    fields = PLAN["reading_fields"] + [{"name": "why", "type": "enum", "description": "why", "safety": False,
                                        "default": "unclear", "values": [{"value": "weather", "keywords": ["storm"]}]},
                                       {"name": "which", "type": "ids", "description": "which tours", "safety": False}]
    exec(compile(render_reading(fields, "Tours"), "reading.py", "exec"), ns)
    r = ns["keyword_reading"]("A storm hurt my kid on the Glacier walk", [{"id": "B1", "name": "Glacier walk"}])
    assert r == {"injury": True, "why": "weather", "which": ["B1"]}
    assert ns["FIELDS"]["why"]["enum"] == ["weather", "unclear"] and "injury" in ns["SAFETY"]


def test_a_plan_that_names_fields_it_never_defined_has_gaps() -> None:
    assert plan_gaps(PLAN, MOLD) == []
    broken = {**PLAN, "rule_inputs": [{"rule": "T1", "facts": ["booking.fee"], "reading": ["condition"], "how": ""}]}
    gaps = plan_gaps(broken, MOLD)
    assert "T1 needs reading field 'condition', which reading_fields does not define" in gaps
    assert "T1 needs facts field 'booking.fee', which no type defines" in gaps
    assert "rule T9 has no entry in rule_inputs" in gaps


def test_a_scheduled_job_must_be_in_an_issue_and_the_examiner_tests_it(tmp_path: Path) -> None:
    from factory.examiner import Examiner
    mold = {**MOLD, "scheduled_jobs": [{"name": "nightly_expiry", "when": "every night", "what": "expire holds"}]}
    gaps = plan_gaps(PLAN, mold)
    assert any("scheduled job 'nightly_expiry'" in g and "schedule.nightly_expiry" in g for g in gaps)
    covered = {**PLAN, "issues": PLAN["issues"][:-1] + [{**PLAN["issues"][-1], "what": "on_schedule: nightly_expiry"}]}
    assert not [g for g in plan_gaps(covered, mold) if "scheduled job" in g]
    ex = Examiner(None, mold=mold, tools=[], fixtures=None, out_dir=tmp_path)
    assert "schedule.nightly_expiry" in ex.kinds and "job:nightly_expiry" in ex.rule_ids
    assert ex.batches()[-1] == ["job:nightly_expiry"]


async def test_an_answer_that_describes_a_fix_without_files_is_asked_once_for_the_files(tmp_path: Path) -> None:
    """Haiku once answered a repair in prose with no FILE block (make-6): the step must not fail on that alone."""
    answers = ["Only the missing-parts path is wrong: the deduction is ignored. I would change _refund_steps.",
               "Here it is.\n" + block("app/rules.py", "X = 1\n")]

    def server(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": answers.pop(0)},
                                                      "finish_reason": "stop"}],
                                         "usage": {"prompt_tokens": 10, "completion_tokens": 10}})
    h = ModelHub(tmp_path / "calls.jsonl", env=LOCAL, transport=httpx.MockTransport(server))
    b = Builder(h, tmp_path / "repo", mold=MOLD, tools={"tools": TOOLS}, fixtures=None, log_dir=tmp_path / "logs")
    files, _ = await b.ask_files("fix it", "build.repair#4-1")
    assert files == {"app/rules.py": "X = 1\n"} and not answers


def test_a_last_file_without_its_end_line_is_kept_when_it_is_whole_python() -> None:
    assert parse_files("=== FILE: app/rules.py ===\nX = 1\n\ndef f():\n    return X\n") == (
        {"app/rules.py": "X = 1\n\ndef f():\n    return X\n"}, [])
    assert parse_files("=== FILE: app/rules.py ===\nX = 1\ndef f(:\n") == ({}, ["app/rules.py"])  # really cut off


def test_the_contract_test_flags_clock_calls_not_the_facts_date(tmp_path: Path) -> None:
    """Rehearsal-3 spent its three repairs on a false alarm: facts.today (the request's date) was taken for the clock."""
    import ast
    from factory.builder import CONTRACT_TEST
    fn = next(n for n in ast.parse(CONTRACT_TEST).body
              if isinstance(n, ast.FunctionDef) and n.name == "test_decide_is_pure_and_reads_the_customer_only_through_the_reading")
    ns: dict = {"ROOT": tmp_path}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), "contract", "exec"), ns)
    (tmp_path / "app").mkdir()
    rules = tmp_path / "app" / "rules.py"
    rules.write_text("def decide(facts, reading, policies):\n    return (facts.today - facts.delivered_on).days\n",
                     encoding="utf-8")
    ns["test_decide_is_pure_and_reads_the_customer_only_through_the_reading"]()  # passes
    rules.write_text("from datetime import date\ndef decide(facts, reading, policies):\n    return date.today()\n",
                     encoding="utf-8")
    with pytest.raises(AssertionError, match=r"the clock \(today\(\)\)"):
        ns["test_decide_is_pure_and_reads_the_customer_only_through_the_reading"]()


def test_each_choice_says_what_it_means_to_the_reader() -> None:
    """The reader sees only the field's description: "too big" was read as wrong_item (a free label, no $8 fee)."""
    from factory.builder import render_reading
    src = render_reading([{"name": "reason", "type": "enum", "description": "why they return it", "safety": False,
                           "values": [{"value": "changed_mind", "means": "they no longer want it, or chose the "
                                       "wrong size themselves", "keywords": ["too big"]},
                                      {"value": "wrong_item", "means": "we sent a different item", "keywords": []}]}],
                         "Desk")
    ns: dict = {}
    exec(src, ns)
    d = ns["FIELDS"]["reason"]["description"]
    assert d.startswith("why they return it. Choices: changed_mind = they no longer want it")
    assert "wrong_item = we sent a different item" in d


def test_a_hook_in_a_module_of_the_builders_own_reaches_the_product(tmp_path: Path) -> None:
    # Larkspur runs 1-2: the builder wrote on_schedule in app/events.py (then app/schedule.py); product.py read
    # hooks from facts.py and rules.py only, so the weekly packing report never ran
    import sys

    from factory.builder import Derived
    app = tmp_path / "app"
    app.mkdir()
    (app / "__init__.py").write_text("", encoding="utf-8")
    (app / "facts.py").write_text("async def gather(ctx, subject):\n    return {}\n", encoding="utf-8")
    (app / "rules.py").write_text("def decide(facts, reading, policy, now):\n    return 'rules'\n"
                                  "async def on_event(ctx, kind, payload, now):\n    return ('handled', 'rules')\n",
                                  encoding="utf-8")
    (app / "reading.py").write_text("FIELDS, SAFETY, DOMAIN = {}, [], 'x'\n"
                                    "def keyword_reading(text, choices=None):\n    return {}\n", encoding="utf-8")
    (app / "events.py").write_text("async def on_schedule(ctx, kind, payload, now):\n    return ('handled', 'weekly')\n"
                                   "async def on_event(ctx, kind, payload, now):\n    return ('handled', 'events')\n",
                                   encoding="utf-8")
    d = Derived(["ticket.created"], [], "ticket_id", {"status": "set_status"}, {"done": "solved"}, None, "a desk")
    (app / "product.py").write_text(d.product_py(), encoding="utf-8")
    code = ("import asyncio; from app import product as p; "
            "print(p.on_schedule.__module__, p.on_event.__module__, p.decide.__module__, "
            "asyncio.run(p.on_schedule(None, 'schedule.weekly', {}, None))[1])")
    out = subprocess.run([sys.executable, "-c", code], cwd=str(tmp_path), capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert out.stdout.split() == ["app.events", "app.rules", "app.rules", "weekly"]  # rules.py wins a clash
