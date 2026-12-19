"""Phase 6: the general fake world, cases as data, the gate runner, rule-level hints and the examiner.

The end-to-end tests use the Halden holdout (checks/halden_holdout.py), run against the Halden example app.
- The 98-scoring app must pass it.
- A mutant (the $8 label fee set to 0) must be caught.
Both run without a model (keyword reading), in a few seconds.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from chassis.world import WorldError
from factory.cases import case_reads, check_case, expand, money_expr, parse_at, set_path
from factory.examiner import Examiner
from factory.fakeworld import CaseWorld
from factory.gate import hints_of
from factory.models import ModelHub

ROOT = Path(__file__).resolve().parent.parent
D = Decimal

TOOLS = [
    {"name": "bookings_get", "description": "One booking (amounts in cents).", "inputSchema": {"type": "object",
     "properties": {"booking_id": {"type": "string"}}, "required": ["booking_id"]}},
    {"name": "payments_refund", "description": "Refund a booking, in cents.", "inputSchema": {"type": "object",
     "properties": {"booking_id": {"type": "string"}, "amount": {"type": "integer", "description": "Minor units."},
                    "idempotency_key": {"type": "string"}}, "required": ["booking_id", "amount", "idempotency_key"]}},
    {"name": "tours_rebook", "description": "Rebook; refused when full (tour_full).", "inputSchema": {
        "type": "object", "properties": {"booking_id": {"type": "string"}, "idempotency_key": {"type": "string"}}}},
    {"name": "desk_set_status", "description": "Set the status.", "inputSchema": {"type": "object", "properties": {
        "booking_id": {"type": "string"}, "status": {"type": "string", "enum": ["open", "closed", "escalated"]},
        "idempotency_key": {"type": "string"}}}},
    {"name": "chat_request_approval", "description": "Ask a person to approve an amount.", "inputSchema": {
        "type": "object", "properties": {"subject": {"type": "string"}, "amount": {"type": "integer"},
                                         "idempotency_key": {"type": "string"}}}},
]
BASE = [{"tool": "bookings_get", "args": {"booking_id": "B-7"},
         "response": {"booking": {"id": "B-7", "tour_date": "2026-12-20", "paid": 12000, "remaining": 12000,
                                  "text": "Please cancel my tour."}}}]
ROLES = {"status": "desk_set_status", "approval": "chat_request_approval"}


def world(**kw):  # noqa: ANN001, ANN201
    return CaseWorld(TOOLS, reads=kw.pop("reads", BASE), money_tools={"payments_refund"}, roles=ROLES, **kw)


# -- arithmetic and helpers ------------------------------------------------------------------------------------
def test_amounts_are_plain_arithmetic_to_the_cent() -> None:
    assert money_expr("120 * 60 / 140 - 8") == D("43.43")
    assert money_expr("100 * (1 - 15%) - 8") == D("77.00")
    assert money_expr("$1,250.5") == D("1250.50")
    assert money_expr("round(10 / 3, 2) + min(1, 2)") == D("4.33")
    for bad in ("__import__('os').system('x')", "open('f')", "a + 1", "", "1 if 1 else 2"):
        with pytest.raises((ValueError, SyntaxError)):
            money_expr(bad)


def test_helpers_give_dates_times_and_cents_relative_to_the_case() -> None:
    at = parse_at("2026-12-14T09:00:00-05:00")
    assert expand("{date-13}", at) == "2026-12-01"
    assert expand("{cents:180.00}", at) == 18000 and isinstance(expand("{cents:180.00}", at), int)
    assert expand("{at+2h}", at) == "2026-12-14T11:00:00-05:00"
    assert expand({"x": ["delivered {date-1}"]}, at) == {"x": ["delivered 2026-12-13"]}
    assert expand("{approval_id}", at, "ap_3") == "ap_3"
    with pytest.raises(LookupError):
        expand("{approval_id}", at, None)
    rec = {"order": {"lines": {"L1": {"paid": 1}}}}
    set_path(rec, "order.lines.L1.paid", 5)
    set_path(rec, "order.lines.L2", {"paid": 2})  # a new key at the last step
    assert rec["order"]["lines"]["L1"]["paid"] == 5 and "L2" in rec["order"]["lines"]
    with pytest.raises(KeyError):
        set_path(rec, "order.nope.paid", 1)


# -- the fake world -------------------------------------------------------------------------------------------
async def test_the_fake_world_answers_in_the_envelope_and_honours_keys_refusals_and_faults() -> None:
    w = world(refuse=[{"tool": "tours_rebook", "error": "tour_full"}],
              money_left=[{"match": {"booking_id": "B-7"}, "left": "120.00"}])
    got = await w.call("bookings_get", {"booking_id": "B-7"})
    assert got["status"] == "ok" and got["response"]["booking"]["paid"] == 12000
    with pytest.raises(WorldError) as nf:
        await w.call("bookings_get", {"booking_id": "B-404"})
    assert not nf.value.retryable
    a = await w.call("payments_refund", {"booking_id": "B-7", "amount": 5000, "idempotency_key": "k1"})
    b = await w.call("payments_refund", {"booking_id": "B-7", "amount": 5000, "idempotency_key": "k1"})
    assert a["response"] == b["response"] and b["replayed"] is True and len(w.money()) == 1
    assert w.money_total() == D("50.00")
    with pytest.raises(WorldError) as over:  # 50 paid, 70 left: 80 is refused and recorded
        await w.call("payments_refund", {"booking_id": "B-7", "amount": 8000, "idempotency_key": "k2"})
    assert over.value.data["error"] == "exceeds_remaining" and w.violations
    with pytest.raises(WorldError) as full:
        await w.call("tours_rebook", {"booking_id": "B-7", "idempotency_key": "r1"})
    assert full.value.data["error"] == "tour_full" and not full.value.retryable
    w.down, w.outage = 1, {"bookings_get": 1}
    for _ in range(2):
        with pytest.raises(WorldError) as out:
            await w.call("bookings_get", {"booking_id": "B-7"})
        assert out.value.retryable
    assert (await w.call("bookings_get", {"booking_id": "B-7"}))["status"] == "ok"


def test_a_case_is_checked_before_it_runs() -> None:
    good = {"id": "T1-a", "rules": ["T1"], "title": "t", "at": "2026-12-13T10:00:00+01:00",
            "set": [{"tool": "bookings_get", "path": "booking.tour_date", "value": "{date+7}"}],
            "deliveries": [{"kind": "booking.cancel", "payload": {"booking_id": "B-7"}}],
            "expect": {"money": [{"tool": "payments_refund", "match": {"booking_id": "B-7"}, "amount": "120"}],
                       "approval": None, "status": "closed"}}
    kw = dict(tools=TOOLS, base=BASE, kinds=["booking.cancel", "approval.decided"], money_tools={"payments_refund"},
              roles=ROLES, status_words=["open", "closed", "escalated"], rule_ids=["T1", "T3"])
    assert check_case(good, **kw) == []
    assert case_reads(good, BASE)[0]["response"]["booking"]["tour_date"] == "2026-12-20"
    bad = json.loads(json.dumps(good))
    bad["set"][0]["path"] = "booking.nope.x"
    bad["expect"]["money"][0]["amount"] = "120 dollars"
    bad["expect"]["status"] = "done"
    bad["deliveries"].append({"kind": "approval.decided", "payload": {"approval_id": "{approval_id}"}})
    problems = " | ".join(check_case(bad, **kw))
    for words in ("setup", "amount", "status 'done'", "approval_id"):
        assert words in problems, problems


def test_the_request_a_case_delivers_must_exist_in_its_world() -> None:
    """Rehearsal-4: D2 delivered ticket T-100 with no ticket record, so any app could only say "not found"."""
    kw = dict(tools=TOOLS, base=BASE, kinds=["booking.cancel"], money_tools={"payments_refund"}, roles=ROLES,
              status_words=[], rule_ids=["T1"])
    case = {"id": "T1-a", "rules": ["T1"], "title": "t", "at": "2026-12-13T10:00:00+01:00",
            "deliveries": [{"kind": "booking.cancel", "payload": {"booking_id": "B-9", "order_id": "O-404"}}],
            "expect": {"money": [], "status": None}}
    assert any("no bookings_get record" in p for p in check_case(case, **kw))
    case["add"] = [{"tool": "bookings_get", "args": {"booking_id": "B-9"}, "response": {"booking": {"id": "B-9"}}}]
    assert check_case(case, **kw) == []  # the order it names may be missing on purpose (an order-not-found case)


def test_the_requests_own_record_says_it_was_made_at_the_cases_time() -> None:
    base = [{"tool": "bookings_get", "args": {"booking_id": "B-7"},
             "response": {"booking": {"id": "B-7", "created_at": "2026-12-01T09:00:00+01:00", "tour_date": "2026-12-20"}}}]
    case = {"id": "T1-a", "at": "2026-12-13T10:00:00+01:00",
            "deliveries": [{"kind": "booking.cancel", "payload": {"booking_id": "B-7"}}]}
    assert case_reads(case, base)[0]["response"]["booking"]["created_at"] == "2026-12-13T10:00:00+01:00"
    case["set"] = [{"tool": "bookings_get", "path": "booking.created_at", "value": "2026-12-02T09:00:00+01:00"}]
    assert case_reads(case, base)[0]["response"]["booking"]["created_at"] == "2026-12-02T09:00:00+01:00"


def test_money_left_must_compute_and_cannot_sit_below_the_cases_own_payment() -> None:
    kw = dict(tools=TOOLS, base=BASE, kinds=["booking.cancel"], money_tools={"payments_refund"}, roles=ROLES,
              status_words=[], rule_ids=["T1"])
    case = {"id": "T1-a", "rules": ["T1"], "title": "t", "at": "2026-12-13T10:00:00+01:00",
            "deliveries": [{"kind": "booking.cancel", "payload": {"booking_id": "B-7"}}],
            "money_left": [{"match": {"booking_id": "B-7"}, "left": "120 - 0"}],
            "expect": {"money": [{"tool": "payments_refund", "match": {"booking_id": "B-7"}, "amount": "110"}]}}
    assert check_case(case, **kw) == []  # arithmetic is fine (DeepSeek wrote "24 - 8")
    assert world(money_left=case["money_left"]).left[0]["left"] == D("120.00")
    case["money_left"][0]["left"] = "100"
    assert any("below the payment the case expects" in p for p in check_case(case, **kw))
    case["money_left"][0]["left"] = "about 100"
    assert any("money_left 'about 100'" in p for p in check_case(case, **kw))


def test_a_broken_case_is_set_aside_not_a_hint_and_a_changed_chassis_is_restored(tmp_path: Path) -> None:
    from factory import chassis_kit
    from factory.gate import GateResult, broken_cases, restore_chassis
    res = GateResult(results=[
        {"id": "X-1", "rules": ["T1"], "ok": False, "runs": [{"variant": "clean", "ok": False, "failures": [
            {"category": "case_error", "detail": "InvalidOperation: left"}]}]},
        {"id": "X-2", "rules": ["T1"], "ok": False, "runs": [{"variant": "clean", "ok": False, "failures": [
            {"category": "amount_high", "detail": "paid 120.00, expected 110.00"}]}]}])
    assert list(broken_cases(res)) == ["X-1"]
    assert hints_of(res.results, {"rules": [{"id": "T1", "title": "Notice"}]}) == [
        "T1 Notice: paid more than the rule allows"]
    dest = tmp_path / "app" / "chassis"
    chassis_kit.install(dest)
    (dest / "engine.py").write_text("# changed\n", encoding="utf-8")
    assert not chassis_kit.verify(dest)[0]
    line = restore_chassis(tmp_path, ["engine.py"])
    assert chassis_kit.verify(dest)[0] and "restored the harness's copy" in line


def test_hints_name_the_rule_and_the_kind_of_mistake_never_the_case() -> None:
    results = [{"id": "T1-edge-7", "rules": ["T1"], "ok": False, "runs": [
        {"variant": "clean", "ok": False, "failures": [
            {"category": "amount_high", "detail": "payments_refund paid 120.00, expected 110.00"},
            {"category": "status_wrong", "detail": "final status 'open', expected 'closed'"}]}]},
        {"id": "T3-x", "rules": ["T3"], "ok": False, "runs": [
            {"variant": "clean", "ok": True, "failures": []},
            {"variant": "outage", "ok": False, "failures": [{"category": "money_missing", "detail": "expected 60.00"}]}]}]
    hints = hints_of(results, {"rules": [{"id": "T1", "title": "Notice"}, {"id": "T3", "title": "Late"}]})
    text = " ".join(hints)
    assert "T1 Notice: paid more than the rule allows" in text and "should end as 'closed'" in text
    assert "T3 Late: moved no money where the rule pays (only when the world's first calls fail" in text
    assert "120" not in text and "110" not in text and "60.00" not in text and "edge-7" not in text


# -- the gate runner end to end, on the Halden holdout --------------------------------------------------------------
def holdout(template: Path, out: Path) -> dict:
    p = subprocess.run([sys.executable, str(ROOT / "checks" / "halden_holdout.py"), "--template", str(template),
                        "--reader", "keywords", "--out", str(out)], capture_output=True, text=True, cwd=str(ROOT),
                       encoding="utf-8", errors="replace", timeout=600)
    return json.loads(p.stdout.splitlines()[0])


def test_the_holdout_passes_on_the_98_app_and_catches_a_mutant(tmp_path: Path) -> None:
    example = ROOT / "examples" / "halden_on_chassis"
    good = holdout(example, tmp_path / "good")
    assert good["passed"] and good["pass"] == good["total"] >= 20, good
    mutant = tmp_path / "mutant"
    shutil.copytree(example, mutant, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    mold = (mutant / "mold.yaml").read_text(encoding="utf-8")
    (mutant / "mold.yaml").write_text(mold.replace('label_fee: "8.00"', 'label_fee: "0.00"'), encoding="utf-8")
    bad = holdout(mutant, tmp_path / "bad")
    assert not bad["passed"] and "E1" in bad["failed"] and "X1" in bad["failed"], bad


# -- the examiner, with a scripted model --------------------------------------------------------------------------------
MOLD = {"product": {"name": "Tour desk"}, "request_kinds": [{"kind": "booking.cancel", "payload": ["booking_id"]}],
        "rules": [{"id": "T1", "title": "Notice", "text": "7 days or more before the tour: full refund.", "params": []}],
        "defaults": [], "money": {"approval_limit": "500", "money_tools": ["payments_refund"]},
        "policies": [{"version": "v1", "effective_from": None, "params": {"approval_limit": "500"}}]}
GOOD = {"id": "T1-edge-7", "rules": ["T1"], "title": "exactly 7 days: full", "why": "T1", "at": "2026-12-13T10:00:00+01:00",
        "set": [{"tool": "bookings_get", "path": "booking.tour_date", "value": "{date+7}"}],
        "deliveries": [{"kind": "booking.cancel", "payload": {"booking_id": "B-7"}}],
        "expect": {"money": [{"tool": "payments_refund", "match": {"booking_id": "B-7"}, "amount": "120"}],
                   "approval": None, "status": "closed"}}


async def test_the_examiner_sends_broken_cases_back_once_and_writes_the_sign_off_table(tmp_path: Path) -> None:
    asked: list[str] = []
    broken = {**GOOD, "id": "T1-bad", "expect": {"money": [{"tool": "payments_charge", "amount": "1"}]}}

    def model(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        last = body["messages"][-1]["content"]
        asked.append("again" if "cannot run" in last else "first")
        cases = [GOOD, broken] if asked[-1] == "first" else [GOOD, {**GOOD, "id": "T1-edge-6", "title": "6 days"}]
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant",
                                                                  "content": json.dumps({"cases": cases})},
                                                      "finish_reason": "stop"}],
                                         "usage": {"prompt_tokens": 100, "completion_tokens": 50}})

    hub = ModelHub(tmp_path / "calls.jsonl", env={"NVIDIA_API_KEY": "k"}, transport=httpx.MockTransport(model))
    fx = tmp_path / "fixtures"
    fx.mkdir()
    (fx / "bookings_get.json").write_text(json.dumps({"tool": "bookings_get", "kind": "read",
                                                      "samples": [{"args": BASE[0]["args"], "response": BASE[0]["response"]}]}))
    rep = await Examiner(hub, mold=MOLD, tools=TOOLS, fixtures=fx, out_dir=tmp_path / "examiner").run()
    assert asked == ["first", "again"]
    assert [c["id"] for c in rep.cases] == ["T1-edge-7", "T1-edge-6"] and rep.coverage == {"T1": ["T1-edge-7", "T1-edge-6"]}
    table = (tmp_path / "examiner" / "CHECKS.md").read_text(encoding="utf-8")
    assert "payments_refund $120.00" in table and "not yet approved" in table
    assert json.loads((tmp_path / "examiner" / "cases.json").read_text())["cases"][0]["id"] == "T1-edge-7"
