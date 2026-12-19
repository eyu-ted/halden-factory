"""Phase 7: a change order for any client becomes a new policy version (fast path when only numbers change, build
path otherwise); old cases move to before the change; the pipeline picks the general path."""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from chassis.policy import policies_from_mold, policy_for
from factory.cases import parse_at
from factory.change import apply_change, before_change, changed_rule_ids, clean_plan, plan_change
from factory.models import ModelHub

MOLD = {
    "rules": [{"id": "T1", "title": "Notice", "text": "7 days or more before the tour: refund less a $10 fee.",
               "params": [{"name": "fee", "value": "10"}], "sources": ["q1"]},
              {"id": "T10", "title": "Approval", "text": "Above $250 waits for approval.",
               "params": [{"name": "limit", "value": "250"}], "sources": ["q2"]}],
    "money": {"approval_limit": "250"},
    "policies": [{"version": "v1", "effective_from": None,
                  "params": {"T1.fee": "10", "T10.limit": "250", "approval_limit": "250"}}],
}
ORDER = {"order_id": "chg-1", "request_text": "From Dec 15 the fee is $5 and the approval limit is $150."}


def test_numbers_only_is_the_fast_path_and_the_limit_follows() -> None:
    plan = clean_plan({"summary": "fee and limit", "effective_from": "2026-12-15T00:00:00-05:00",
                       "params": {"T1.fee": "5", "T10.limit": "150", "T1.window": "9"}}, MOLD, None)
    assert plan["params"] == {"T1.fee": "5", "T10.limit": "150"} and plan["new_params"] == {"T1.window": "9"}
    assert plan["needs_code"] is True  # T1.window is a new number: the code must read it
    fast = clean_plan({"summary": "x", "effective_from": "2026-12-15T00:00:00-05:00",
                       "params": {"T1.fee": "5", "T10.limit": "150", "T1.ghost": None}}, MOLD, None)
    assert fast["needs_code"] is False and changed_rule_ids(fast) == ["T1", "T10"]
    m = apply_change(MOLD, fast, ORDER)
    pols = policies_from_mold(m)
    assert [p.version for p in pols] == ["v1", "v2"]
    before = policy_for(parse_at("2026-12-14T23:00:00-05:00"), pols)
    after = policy_for(parse_at("2026-12-15T09:00:00-05:00"), pols)
    assert before.version == "v1" and str(before.approval_limit) in ("250", "250.00")
    assert after.version == "v2" and str(after.approval_limit) in ("150", "150.00") and after.number("T1.fee") == 5
    assert m["changes"][-1]["path"].startswith("fast") and MOLD["policies"][-1]["version"] == "v1"  # input untouched


def test_a_changed_rule_text_is_the_build_path_and_keeps_its_history() -> None:
    plan = clean_plan({"summary": "late cancellations", "effective_from": "2026-12-15T00:00:00-05:00",
                       "rules": [{"id": "T1", "text": "5 days or more: refund less a $10 fee."},
                                 {"id": "T99", "text": "not a rule"}],
                       "new_rules": [{"id": "T11", "title": "Holiday", "text": "Holiday tours refund in full."}]},
                      MOLD, None)
    assert plan["needs_code"] and [r["id"] for r in plan["rules"]] == ["T1"]
    m = apply_change(MOLD, plan, ORDER)
    t1 = next(r for r in m["rules"] if r["id"] == "T1")
    assert t1["text"].startswith("5 days") and t1["history"][0]["text"].startswith("7 days")
    assert any(r["id"] == "T11" and r["since"] for r in m["rules"])


def test_old_cases_move_to_just_before_the_change() -> None:
    cases = [{"id": "T1-a", "at": "2026-12-20T10:00:00-05:00", "deliveries": [{"kind": "k", "payload": {}, "at": "x"}]},
             {"id": "T1-b", "at": "2026-12-01T10:00:00-05:00", "deliveries": []}]
    out = before_change(cases, "2026-12-15T00:00:00-05:00")
    assert [c["id"] for c in out] == ["old:T1-a", "old:T1-b"]
    assert parse_at(out[0]["at"]) < parse_at("2026-12-15T00:00:00-05:00") and "at" not in out[0]["deliveries"][0]
    assert out[1]["at"] == "2026-12-01T10:00:00-05:00" and cases[0]["id"] == "T1-a"


async def test_plan_change_asks_the_model_and_cleans_its_answer(tmp_path: Path) -> None:
    def model(request: httpx.Request) -> httpx.Response:
        user = json.loads(request.content)["messages"][-1]["content"]
        assert "From Dec 15 the fee is $5" in user and "T1.fee" in user
        answer = {"summary": "fee $5, limit $150", "effective_from": "2026-12-15T00:00:00-05:00",
                  "params": {"T1.fee": "5", "T10.limit": "150"}, "questions": ["a", "b", "c", "d"]}
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": json.dumps(answer)}}],
                                         "usage": {"prompt_tokens": 10, "completion_tokens": 10}})
    hub = ModelHub(tmp_path / "c.jsonl", env={"NVIDIA_API_KEY": "k", "NVIDIA_RPM": "0"},
                   transport=httpx.MockTransport(model))
    plan = await plan_change(hub, MOLD, ORDER["request_text"], "2026-12-15T08:00:00-05:00")
    assert plan["params"] == {"T1.fee": "5", "T10.limit": "150"} and not plan["needs_code"]
    assert len(plan["questions"]) == 3


def test_the_pipeline_takes_the_general_path_unless_told_otherwise(tmp_path: Path, monkeypatch) -> None:  # noqa: ANN001
    from factory.pipeline import path_for

    class C:
        kind, repo = "new_product", tmp_path / "repo"

    monkeypatch.delenv("FACTORY_PATH", raising=False)
    assert path_for(C()) == "general"
    monkeypatch.setenv("FACTORY_PATH", "template")
    assert path_for(C()) == "template"
    C.kind = "change"
    (tmp_path / "repo" / "app" / "chassis").mkdir(parents=True)
    assert path_for(C()) == "general"  # a change follows the path its product was built on


def test_cases_the_referee_set_aside_are_not_carried_into_the_change_gate(tmp_path: Path) -> None:
    """Rehearsal-5: 11 cases the referee had found wrong came back as "old:" cases and blocked the change."""
    import json
    from factory.general import set_aside_ids
    assert set_aside_ids(tmp_path) == set()
    (tmp_path / "gate").mkdir()
    (tmp_path / "gate" / "gate.json").write_text(json.dumps({"set_aside": [
        {"id": "R1-typical", "verdict": "case_wrong"}, {"id": "D2-x", "verdict": "case_error"}, {"verdict": "?"}]}),
        encoding="utf-8")
    assert set_aside_ids(tmp_path) == {"R1-typical", "D2-x"}


async def test_a_change_order_loads_the_factory_tools_it_reports_with(tmp_path: Path) -> None:
    """Rehearsal-6: the general change order built and checked the change, then failed with "the world has no
    'report_change_live' tool (has [])" because its fresh context never loaded the factory tools."""
    import json
    from types import SimpleNamespace
    from factory.pipeline import load_ftools
    (tmp_path / "factory_tools.json").write_text(json.dumps([{"name": "report_change_live", "inputSchema": {}}]),
                                                  encoding="utf-8")
    ctx = SimpleNamespace(ftools={}, home=tmp_path, fworld=None)
    await load_ftools(ctx)
    assert list(ctx.ftools) == ["report_change_live"]

    class World:
        async def list_tools(self):  # noqa: ANN202
            return [{"name": "view"}, {"name": "report_change_live"}]
    ctx = SimpleNamespace(ftools={}, home=tmp_path / "none", fworld=World())
    await load_ftools(ctx)
    assert sorted(ctx.ftools) == ["report_change_live", "view"]


async def test_the_general_change_order_reaches_report_change_live_from_a_fresh_context(tmp_path: Path,
                                                                                         monkeypatch) -> None:  # noqa: ANN001
    """The whole general change order with no model: make_change and the deploy are stubs, the context starts with no
    factory tools (as every new order does), and the real Ctx.tool must find report_change_live."""
    import json
    import types
    from factory import general
    from factory import pipeline as P
    from factory.gate import GateResult

    (tmp_path / "factory_tools.json").write_text(json.dumps([{"name": "report_change_live", "inputSchema": {
        "type": "object", "properties": {"order_id": {"type": "string"}, "version": {"type": "string"},
                                         "commit_sha": {"type": "string"}}}}]), encoding="utf-8")
    sent: list[tuple[str, dict]] = []

    class World:
        async def call(self, name, args, retry=True):  # noqa: ANN001, ANN202
            sent.append((name, args))
            return {"status": "ok"}

    async def make_change(*a, **kw):  # noqa: ANN002, ANN003, ANN202
        return types.SimpleNamespace(change={"needs_code": False, "summary": "Limit to $150",
                                             "effective_from": "2026-12-14T14:00:00-05:00"},
                                     mold={"policies": [{"version": "v1"}, {"version": "v2"}]},
                                     gate=GateResult(passed=True, total=3, chassis_ok=True), commit="abc123")

    async def deploy(ctx, version, sha):  # noqa: ANN001, ANN202
        return 9102

    async def nothing(*a, **kw):  # noqa: ANN002, ANN003, ANN202
        return None

    async def stage(name, state, work, **kw):  # noqa: ANN001, ANN003, ANN202
        return await work()

    monkeypatch.setattr(general, "make_change", make_change)
    monkeypatch.setattr(general, "deploy_general", deploy)
    monkeypatch.setattr(P, "hold_watchdog", nothing)
    monkeypatch.setattr(P, "drain", nothing)
    monkeypatch.setattr(P, "retire", nothing)
    monkeypatch.setattr(P, "repo_url", lambda ctx: "https://example.invalid/repo")
    live = {"p1": "1.0.0"}
    store = types.SimpleNamespace(live_version=lambda pid: live.get(pid),
                                  set_live=lambda pid, v: live.__setitem__(pid, v))
    statuses: list[tuple] = []
    f = types.SimpleNamespace(hub=None, holds={}, spawn=lambda coro, name: coro.close())
    ctx = types.SimpleNamespace(f=f, ftools={}, home=tmp_path, fworld=World(), store=store, pid="p1", oid="change-1",
                                run_id="r1", repo=tmp_path / "repo", order={"request_text": "limit $150"},
                                ledger=None, conv=tmp_path / "conv.jsonl", stage=stage,
                                status=lambda *a, **kw: statuses.append(a))
    ctx.tool = types.MethodType(P.Ctx.tool, ctx)
    ctx.report = types.MethodType(P.Ctx.report, ctx)
    ctx.s = types.SimpleNamespace(data_dir=tmp_path)
    monkeypatch.setattr(general, "next_version", lambda ctx, old: "1.1.0")
    await general.change_order(ctx)
    assert [n for n, _ in sent] == ["report_change_live"]
    assert sent[0][1]["version"] == "1.1.0" and sent[0][1]["commit_sha"] == "abc123"
    assert live["p1"] == "1.1.0" and statuses[-1][0] == "live"


async def test_a_final_report_keeps_trying_through_a_world_outage(tmp_path: Path, monkeypatch) -> None:  # noqa: ANN001
    """Larkspur run 2 (19 Dec): 1.1.0 was live, then report_change_live met a 503 and the change order failed. A final
    report now keeps trying through an outage (within FACTORY_REPORT_PATIENCE_S); a refusal still fails at once."""
    import types

    import pytest

    from factory import pipeline as P
    from factory.world import WorldError
    tools = [{"name": "report_change_live", "inputSchema": {"type": "object", "properties": {
        "order_id": {"type": "string"}, "version": {"type": "string"}}}}]
    waits: list[float] = []

    async def no_wait(s: float) -> None:
        waits.append(s)

    monkeypatch.setattr(P.asyncio, "sleep", no_wait)

    def ctx_with(answers: list) -> types.SimpleNamespace:  # noqa: ANN001
        sent: list = []

        class World:
            async def call(self, name, args, retry=True):  # noqa: ANN001, ANN202
                sent.append(name)
                a = answers.pop(0)
                if isinstance(a, Exception):
                    raise a
                return a

        c = types.SimpleNamespace(fworld=World(), ftools={t["name"]: t for t in tools}, oid="change-1",
                                  s=types.SimpleNamespace(data_dir=tmp_path), sent=sent)
        c.tool = types.MethodType(P.Ctx.tool, c)
        c.report = types.MethodType(P.Ctx.report, c)
        return c

    outage = WorldError("HTTP 503", retryable=True)
    c = ctx_with([outage, outage, {"status": "ok"}])
    assert await c.report("report_change_live", {"order_id": "change-1", "version": "1.1.0"}) == {"status": "ok"}
    assert c.sent == ["report_change_live"] * 3 and waits == [5.0, 10.0]
    assert (tmp_path / "raw" / "errors.jsonl").exists()

    c = ctx_with([WorldError("report_change_live: version unknown", retryable=False)])
    with pytest.raises(WorldError):
        await c.report("report_change_live", {"order_id": "change-1", "version": "9.9.9"})
    assert c.sent == ["report_change_live"]  # a refusal is final at once

    monkeypatch.setattr(P, "REPORT_PATIENCE_S", 12.0)
    waits.clear()
    c = ctx_with([outage] * 10)
    with pytest.raises(WorldError):  # patience is bounded: after 5 s and 10 s waits, a 20 s wait passes 12 s
        await c.report("report_change_live", {"order_id": "change-1", "version": "1.1.0"})
    assert c.sent == ["report_change_live"] * 3 and waits == [5.0, 10.0]
