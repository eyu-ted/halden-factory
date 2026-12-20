"""Make a product for an order, from the mold alone, and release it only through the gate. Harness code.

1. **Build and examine at the same time.** The builder writes the module (factory/builder.py). The examiner, on a
   model of another family, writes the hidden checks (factory/examiner.py). Neither sees the other's work.
2. **Gate** (factory/gate.py): the chassis hash, then every case end to end in its own process, money cases 3 times.
3. If the gate fails, the builder gets the gate's **rule-level hints** (never the cases) and repairs, up to
   MAX_GATE_REPAIRS times, with a gate after each repair.
4. If it still fails, a **referee** model reads the mold and each failing case. Cases it finds wrong are set aside
   (and recorded), and the gate runs once more.
5. The record (`<work>/gate/GATE.md`, `gate.json`) and the examiner's `CHECKS.md` stay outside the product repo.

Each stage writes one ledger row with its model calls summed. The gate's row also counts the app reader's calls
made inside the gate.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from factory import chassis_kit, logs
from factory.builder import Builder
from factory.examiner import Examiner
from factory.gate import GateResult, broken_cases, gate, referee, restore_chassis, write_record
from factory.models import ModelError, new_stage_run_id, stage_run

MAX_GATE_REPAIRS = 3


@dataclass
class MakeReport:
    released: bool = False
    repo: str = ""
    build_ok: bool = False
    build: dict[str, Any] = field(default_factory=dict)
    cases: int = 0
    uncovered: list[str] = field(default_factory=list)
    gates: list[dict[str, Any]] = field(default_factory=list)
    set_aside: list[dict[str, str]] = field(default_factory=list)
    hints: list[str] = field(default_factory=list)
    seconds: float = 0.0
    gate_dir: str = ""
    problems: list[str] = field(default_factory=list)
    commit: str = ""


class Stages:
    """One ledger row per stage run (the builder writes its own rows the same way)."""

    def __init__(self, hub: Any, ledger: Path | None, order: dict[str, Any], product: str) -> None:
        self.hub, self.ledger, self.order, self.product = hub, ledger, order, product

    async def run(self, name: str, harness: str, work: Any, extra_usage: Any = None) -> Any:
        sid = new_stage_run_id(str(self.order.get("order_id") or "make"), name)
        started, outcome = time.time(), "ok"
        with stage_run(sid):
            try:
                out = await work()
                if isinstance(out, GateResult):
                    outcome = "released" if out.passed else f"blocked: {len(out.failed)} failing"
                return out
            except Exception as exc:
                outcome = f"error: {type(exc).__name__}: {str(exc)[:300]}"
                raise
            finally:
                u = self.hub.usage_of(sid)
                more = extra_usage() if extra_usage else {}
                if self.ledger is not None:
                    logs.append(self.ledger, {
                        "run_id": self.order.get("run_id"), "order_id": self.order.get("order_id"),
                        "product": self.product, "stage": name, "stage_run_id": sid, "harness": harness,
                        "model": "+".join(sorted(set(u["models"]) | set(more.get("models", [])))) or "none",
                        "model_calls": u["calls"] + more.get("calls", 0),
                        "tokens_in": u["tokens_in"] + more.get("tokens_in", 0),
                        "tokens_out": u["tokens_out"] + more.get("tokens_out", 0),
                        "cost_usd": round(u["cost_usd"] + more.get("cost_usd", 0.0), 6),
                        "unpriced_calls": u["unpriced_calls"] + more.get("unpriced_calls", 0),
                        "model_source": self.hub.source, "wall_s": round(time.time() - started, 2),
                        "outcome": outcome, "commit": ""})


def reader_usage(path: Path) -> dict[str, Any]:
    """The app reader's model calls inside one gate run (logged by the product's own ModelHub)."""
    u: dict[str, Any] = {"calls": 0, "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0, "unpriced_calls": 0, "models": []}
    if not path.exists():
        return u
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if r.get("event") not in (None, "call"):
            continue
        u["calls"] += 1
        u["tokens_in"] += int(r.get("tokens_in") or 0)
        u["tokens_out"] += int(r.get("tokens_out") or 0)
        u["cost_usd"] += float(r.get("cost_usd") or 0.0)
        u["unpriced_calls"] += 0 if r.get("priced", True) else 1
        if r.get("model") and r["model"] not in u["models"]:
            u["models"].append(r["model"])
    return u


def gate_summary(n: str, res: GateResult) -> dict[str, Any]:
    return {"gate": n, "passed": res.passed, "chassis_ok": res.chassis_ok, "total": res.total,
            "pass": res.total - len(res.failed), "failed": res.failed, "hints": len(res.hints), "seconds": res.seconds,
            "error": res.error[:300]}


async def make_product(hub: Any, *, repo: Path, work: Path, mold: dict[str, Any], tools: Any, fixtures: Path | None,
                       order: dict[str, Any] | None = None, ledger: Path | None = None, product: str = "",
                       reader: str = "model", env: dict[str, str] | None = None,
                       max_repairs: int = MAX_GATE_REPAIRS) -> MakeReport:
    started = time.time()
    order = order or mold.get("order") or {}
    work = Path(work)
    rep = MakeReport(repo=str(repo))
    stages = Stages(hub, ledger, order, product)
    builder = Builder(hub, Path(repo), mold=mold, tools=tools, fixtures=fixtures, order=order, log_dir=work / "logs",
                      ledger=ledger, product=product)
    examiner = Examiner(hub, mold=mold, tools=tools, fixtures=fixtures, out_dir=work / "examiner")
    build, exam = await asyncio.gather(builder.run(),
                                       stages.run("examine", "halden-factory examiner", examiner.run),
                                       return_exceptions=True)
    if isinstance(build, Exception):
        rep.problems.append(f"build: {type(build).__name__}: {str(build)[:300]}")
        rep.seconds = round(time.time() - started, 1)
        return rep
    rep.build_ok = build.ok
    rep.build = {k: v for k, v in build.__dict__.items() if k != "test_output"}
    if isinstance(exam, Exception):
        rep.problems.append(f"examine: {type(exam).__name__}: {str(exam)[:300]}")
        rep.seconds = round(time.time() - started, 1)
        return rep
    cases = exam.cases
    rep.cases, rep.uncovered = len(cases), exam.uncovered
    rep.problems += exam.problems
    if not cases:
        rep.problems.append("the examiner wrote no case that can run: nothing to gate on, so nothing is released")
        rep.seconds = round(time.time() - started, 1)
        return rep
    facts = examiner.facts
    aside: list[dict[str, str]] = []
    res = GateResult()

    async def one_gate(tag: str) -> GateResult:
        same, diff = chassis_kit.verify(Path(repo) / "app" / "chassis")
        if not same:  # the builder cannot touch app/chassis/: the harness puts its own copy back before any gate
            rep.problems.append(restore_chassis(Path(repo), diff))
            await builder.commit("Restore the harness's chassis", 0, "chassis")
        calls_log = work / f"{tag}_result.model_calls.jsonl"
        return await stages.run(tag.replace("gate", "gate#"), "halden-factory gate",
                                lambda: asyncio.to_thread(gate, Path(repo), cases, facts, mold, work, set_aside=aside,
                                                          reader=reader, env=env, tag=tag),
                                extra_usage=lambda: reader_usage(calls_log))

    by_id = {c["id"]: c for c in cases}

    async def judge(res: GateResult, label: str) -> list[dict[str, Any]]:
        """The referee on every failing case; returns the ones it finds wrong (case_wrong)."""
        results = {r["id"]: r for r in res.results}
        verdicts = await stages.run(label, "halden-factory referee", lambda: asyncio.gather(
            *(referee(hub, mold, by_id[cid], results[cid], facts["base"]) for cid in res.failed if cid in by_id),
            return_exceptions=True))
        rep.problems += [f"referee: {type(v).__name__}: {str(v)[:200]}" for v in verdicts if isinstance(v, Exception)]
        return [v for v in verdicts if isinstance(v, dict) and v.get("verdict") == "case_wrong"]

    for n in range(1, max_repairs + 2):
        res = await one_gate(f"gate{n}")
        rep.gates.append(gate_summary(f"gate{n}", res))
        broken = broken_cases(res)
        if broken:  # a check that cannot even be set up is the examiner's mistake: set aside, on the record
            aside += [{"id": cid, "verdict": "case_error", "why": why} for cid, why in broken.items()]
            rep.problems.append(f"set aside {len(broken)} case(s) that could not be set up: {sorted(broken)[:8]}")
            res = await one_gate(f"gate{n}c")
            rep.gates.append(gate_summary(f"gate{n}c", res))
        if n == 1 and not res.passed and res.failed and res.chassis_ok:
            # Referee FIRST (run 6): a "skip" case whose ticket still asked for a missing meal sent its hints to
            # the builder, and the repair made 4 more cases fail. Wrong cases go aside before any repair.
            wrong = await judge(res, "referee#first")
            if wrong:
                aside += wrong
                res = await one_gate("gate1r")
                rep.gates.append(gate_summary("gate1r", res))
        if res.passed or n > max_repairs or not res.hints:
            break
        try:
            await builder.step(f"build.repair#gate-{n}", lambda h=list(res.hints), k=n: builder.gate_repair(h, k))
        except (ModelError, RuntimeError) as exc:  # e.g. an answer with no files: the build stays as it was
            rep.problems.append(f"gate repair {n} gave nothing usable ({str(exc)[:200]}); repairs stop here")
            break
    if not res.passed and res.failed and res.chassis_ok:
        new = await judge(res, "referee")
        if new:
            aside += new
            res = await one_gate("gatefinal")
            rep.gates.append(gate_summary("gatefinal", res))
    rep.set_aside, rep.hints, rep.released = aside, res.hints, res.passed
    try:
        rep.commit = (await builder.git("rev-parse", "HEAD")).strip()
    except RuntimeError:
        rep.commit = ""
    rep.gate_dir = str(write_record(work, res, cases, title=f"Gate record: {(mold.get('product') or {}).get('name', '')}",
                                    build=rep.commit, extra={"gates": rep.gates}))
    rep.seconds = round(time.time() - started, 1)
    logs.append(work / "make_report.jsonl", rep.__dict__)
    return rep
