"""Fix 16 (run 6): the referee judges the failing cases BEFORE the first gate repair, so a wrong case never steers
the builder."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

from factory import make
from factory.gate import GateResult


class FakeBuilder:
    repairs: list[list[str]] = []

    def __init__(self, *a: Any, **kw: Any) -> None:
        pass

    async def run(self) -> Any:
        return SimpleNamespace(ok=True, __dict__={"ok": True})

    async def step(self, name: str, work: Any) -> Any:
        return await work()

    async def gate_repair(self, hints: list[str], n: int) -> dict[str, Any]:
        FakeBuilder.repairs.append(list(hints))
        return {}

    async def commit(self, *a: Any) -> str:
        return ""

    async def git(self, *a: Any) -> str:
        return "abc\n"


class FakeExaminer:
    def __init__(self, *a: Any, **kw: Any) -> None:
        self.facts = {"base": []}

    async def run(self) -> Any:
        cases = [{"id": "good"}, {"id": "wrong-skip-case"}, {"id": "app-bug"}]
        return SimpleNamespace(cases=cases, uncovered=[], problems=[])


class Hub:
    source = "test"

    def usage_of(self, sid: str) -> dict[str, Any]:
        return {"models": [], "calls": 0, "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0, "unpriced_calls": 0}


async def test_wrong_cases_go_aside_before_any_repair(tmp_path: Path, monkeypatch: Any) -> None:
    FakeBuilder.repairs = []
    gates: list[list[str]] = []

    def fake_gate(repo: Path, cases: list[dict[str, Any]], facts: Any, mold: Any, work: Path, *,
                  set_aside: list[dict[str, str]] | None = None, **kw: Any) -> GateResult:
        aside = {a["id"] for a in set_aside or []}
        failing = [c for c in ("wrong-skip-case", "app-bug") if c not in aside]
        gates.append(failing)
        return GateResult(passed=not failing, chassis_ok=True, total=3 - len(aside), failed=failing,
                          hints=[f"hint for {c}" for c in failing],
                          results=[{"id": c, "ok": c not in failing} for c in ("good", "wrong-skip-case", "app-bug")])

    async def fake_referee(hub: Any, mold: Any, case: dict[str, Any], result: Any, base: Any) -> dict[str, Any]:
        return {"id": case["id"], "verdict": "case_wrong" if case["id"] == "wrong-skip-case" else "app_wrong"}

    monkeypatch.setattr(make, "Builder", FakeBuilder)
    monkeypatch.setattr(make, "Examiner", FakeExaminer)
    monkeypatch.setattr(make, "gate", fake_gate)
    monkeypatch.setattr(make, "referee", fake_referee)
    monkeypatch.setattr(make.chassis_kit, "verify", lambda p: (True, []))
    monkeypatch.setattr(make, "write_record", lambda *a, **kw: tmp_path / "GATE.md")
    rep = await make.make_product(Hub(), repo=tmp_path, work=tmp_path / "work", mold={"rules": []}, tools=[],
                                  fixtures=None, max_repairs=1)
    assert gates[0] == ["wrong-skip-case", "app-bug"] and gates[1] == ["app-bug"]  # judged, then gated again
    assert FakeBuilder.repairs == [["hint for app-bug"]]  # the wrong case's hint never reached the builder
    assert [a["id"] for a in rep.set_aside] == ["wrong-skip-case"]
    assert [g["gate"] for g in rep.gates][:2] == ["gate1", "gate1r"]
