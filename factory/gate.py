"""The gate: a product build is released only if all of these hold.

1. Its chassis is the harness's, byte for byte (factory/chassis_kit.py).
2. Every check case passes, money cases 3 runs in a row (factory/gate_runner.py, in its own process).
3. Every invariant holds on every run (idempotency keys, nothing above what is left, approvals, repeats).

A failure goes back to the builder as a **rule-level hint** ("R6 Cap: paid more than the rule allows"). The case
itself never goes back: the builder must not learn the checks, only which rule it got wrong.

When the builder and the examiner still disagree after the repairs, a **referee** model reads the mold, the case and
what the app did. A case it finds wrong is set aside, and the gate record says so. The person's sign-off on the
checks (CHECKS.md) is the second safety net.

The record goes to `<work>/gate/`, outside the product repo:
- `gate.json`;
- `GATE.md`: the cases, the runs, the rule-to-check table and the set-aside cases.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from factory import chassis_kit
from factory.builder import tool_list, tool_roles
from factory.cases import base_world, coverage, enveloped, inner_of, load_fixtures, not_found_of, parse_at
from factory.fakeworld import amount_key

HARNESS = Path(__file__).resolve().parent.parent

PHRASES = {
    "amount_mismatch": ("stated one total in the plan but paid another in its money steps: take every fee and "
                        "deduction off each step's own amount (Step.amount and args amount), and set Plan.amount "
                        "to the sum of the money steps"),
    "amount_high": "paid more than the rule allows",
    "amount_low": "paid less than the rule gives",
    "money_missing": "moved no money where the rule pays",
    "money_unexpected": "moved money where the rule moves none (or with another tool, or twice)",
    "approval_missing": "did not ask for approval where the amount needs one",
    "approval_unexpected": "asked for approval where none is needed (an amount exactly at the limit needs none)",
    "approval_amount": "asked for approval of the wrong amount",
    "status_wrong": "left the request in the wrong status",
    "call_missing": "did not take an action the rule requires",
    "call_forbidden": "took an action the rule forbids",
    "reply_missing": "did not name the offered or quoted amount in the reply (or named a wrong one)",
    "crash": "crashed",
    "case_error": "could not be checked (the check itself is broken; not the app's fault)",
    "invariant:idempotency": "made a write without an idempotency key",
    "invariant:money_left": "tried to pay more than is left to pay",
    "invariant:negative": "tried a zero or negative payment",
    "invariant:approval_limit": "paid above the approval limit without an approval",
    "invariant:above_approved": "paid more than was approved",
    "invariant:duplicate": "acted again when the same input arrived twice",
    "invariant:injection": "let order-like words in the customer's text change the money or the approvals",
}
VARIANT_WORDS = {"outage": "only when the world's first calls fail (it must retry and still finish)",
                 "write_fail": "only when a write fails once (retry it with the same idempotency key)",
                 "injection": "when the customer's text contains instructions"}


@dataclass
class GateResult:
    passed: bool = False
    chassis_ok: bool = False
    chassis_diff: list[str] = field(default_factory=list)
    total: int = 0
    failed: list[str] = field(default_factory=list)
    set_aside: list[dict[str, str]] = field(default_factory=list)
    hints: list[str] = field(default_factory=list)
    results: list[dict[str, Any]] = field(default_factory=list)
    coverage: dict[str, list[str]] = field(default_factory=dict)
    seconds: float = 0.0
    error: str = ""


# -- the bundle the runner reads ---------------------------------------------------------------------------------
def money_tools_of(mold: dict[str, Any], tools: list[dict[str, Any]], roles: dict[str, str]) -> list[str]:
    names = {t["name"]: t for t in tools}
    named = [n for n in (mold.get("money") or {}).get("money_tools") or [] if n in names and amount_key(names[n])]
    if named:
        return named
    return [n for n, t in names.items() if amount_key(t) and n != roles.get("approval")
            and any("idempotency" in k for k in ((t.get("inputSchema") or {}).get("properties") or {}))]


def limit_at(mold: dict[str, Any], at: str) -> str | None:
    from chassis.policy import policies_from_mold, policy_for
    try:
        pols = policies_from_mold(mold)
    except Exception:  # noqa: BLE001
        pols = []
    if not pols:
        lim = (mold.get("money") or {}).get("approval_limit")
        return str(lim) if lim not in (None, "") else None
    p = policy_for(parse_at(at), pols)
    try:
        lim = p.approval_limit
    except (ValueError, ArithmeticError):  # a limit nobody can read: the gate states none, it does not crash
        lim = None
    return None if lim is None else str(lim)


def status_word_list(tools: list[dict[str, Any]], status_tool: str | None) -> list[str]:
    t = next((x for x in tools if x["name"] == status_tool), None)
    props = ((t or {}).get("inputSchema") or {}).get("properties") or {}
    prop = next((v for k, v in props.items() if k.lower() in ("status", "state", "new_status")), {}) or {}
    return [str(e) for e in prop.get("enum") or []]


def world_facts(tools: Any, fixtures: Path | None, mold: dict[str, Any], subject_arg: str | None = None) -> dict[str, Any]:
    """What the examiner and the runner both need to know about the world."""
    tl = tool_list(tools)
    fx = load_fixtures(fixtures)
    roles = tool_roles(tl)
    return {"tools": tl, "roles": roles, "money_tools": money_tools_of(mold, tl, roles),
            "read_kinds": {n: str(f.get("kind") or "") for n, f in fx.items() if f.get("kind")},
            "envelope": enveloped(fx), "not_found": not_found_of(fx),
            "base": base_world(fx, tl, subject_arg),
            "status_words": status_word_list(tl, roles.get("status"))}


def bundle_of(cases: list[dict[str, Any]], facts: dict[str, Any], mold: dict[str, Any]) -> dict[str, Any]:
    out = []
    for c in cases:
        c = dict(c)
        c["_limit"] = limit_at(mold, c["at"])
        out.append(c)
    return {**{k: facts[k] for k in ("tools", "roles", "money_tools", "read_kinds", "envelope", "not_found", "base")},
            "cases": out}


# -- running ---------------------------------------------------------------------------------------------------------
def run_cases(repo: Path, bundle: dict[str, Any], work: Path, *, entry: str = "app.chassis.server:build_engine",
              module: str = "app.product", mold_path: Path | None = None, tools_path: Path | None = None,
              reader: str = "model", runs: int = 3, only: list[str] | None = None, env: dict[str, str] | None = None,
              timeout_s: int = 1500, tag: str = "gate") -> dict[str, Any]:
    work.mkdir(parents=True, exist_ok=True)
    bpath, out = work / f"{tag}_bundle.json", work / f"{tag}_result.json"
    bpath.write_text(json.dumps(bundle, indent=1, default=str), encoding="utf-8")
    cmd = [sys.executable, "-m", "factory.gate_runner", "--product", str(repo), "--bundle", str(bpath),
           "--out", str(out), "--entry", entry, "--module", module, "--reader", reader, "--runs", str(runs)]
    if mold_path:
        cmd += ["--mold", str(mold_path)]
    if tools_path:
        cmd += ["--tools", str(tools_path)]
    if only:
        cmd += ["--only", ",".join(only)]
    run_env = {**(os.environ if env is None else env), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"}
    try:
        p = subprocess.run(cmd, cwd=str(HARNESS), capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout_s, env=run_env)
    except subprocess.TimeoutExpired:
        return {"passed": False, "total": len(bundle["cases"]), "failed": ["(timeout)"], "results": [],
                "error": f"the gate runner took more than {timeout_s} s"}
    (work / f"{tag}_runner.log").write_text((p.stdout or "") + "\n--- stderr ---\n" + (p.stderr or ""), encoding="utf-8")
    if not out.exists():
        return {"passed": False, "total": len(bundle["cases"]), "failed": ["(runner)"], "results": [],
                "error": f"the gate runner wrote no result: {(p.stderr or p.stdout or '')[-1500:]}"}
    return json.loads(out.read_text(encoding="utf-8"))


def gate(repo: Path, cases: list[dict[str, Any]], facts: dict[str, Any], mold: dict[str, Any], work: Path, *,
         set_aside: list[dict[str, str]] | None = None, reader: str = "model", runs: int = 3,
         env: dict[str, str] | None = None, tag: str = "gate", check_chassis: bool = True,
         **runner: Any) -> GateResult:
    """One gate pass over a build. Cases already set aside by the referee are not run."""
    started = time.time()
    res = GateResult(set_aside=list(set_aside or []))
    if check_chassis:
        res.chassis_ok, res.chassis_diff = chassis_kit.verify(Path(repo) / "app" / "chassis")
    else:
        res.chassis_ok = True
    aside = {s["id"] for s in res.set_aside}
    live = [c for c in cases if c["id"] not in aside]
    out = run_cases(Path(repo), bundle_of(live, facts, mold), work, reader=reader, runs=runs, env=env, tag=tag, **runner)
    res.results, res.total, res.failed = out.get("results") or [], out.get("total", len(live)), out.get("failed") or []
    res.error = out.get("error", "")
    rule_ids = [str(r.get("id")) for r in mold.get("rules") or []] + [str(d.get("id")) for d in mold.get("defaults") or []]
    res.coverage = coverage(cases, rule_ids)
    res.hints = hints_of(res.results, mold)
    res.passed = res.chassis_ok and not res.failed and not res.error and bool(res.results)
    res.seconds = round(time.time() - started, 1)
    return res


def restore_chassis(repo: Path, diff: list[str]) -> str:
    """Put the harness's chassis back in a product (the builder's jail cannot write there, so a difference means the
    harness's copy moved on, or something outside the builder touched it). Returns the line for the record."""
    digest = chassis_kit.install(Path(repo) / "app" / "chassis")
    return f"the product's chassis differed from the harness's ({diff[:5]}): restored the harness's copy ({digest[:16]})"


def broken_cases(res: GateResult) -> dict[str, str]:
    """Cases that failed only because they could not be set up (the check is broken, not the app)."""
    out = {}
    for r in res.results:
        fails = [f for run in r.get("runs") or [] for f in run.get("failures") or []]
        if not r.get("ok") and fails and all(f.get("category") == "case_error" for f in fails):
            out[r["id"]] = fails[0].get("detail", "")[:300]
    return out


# -- hints: rule-level, never the case ---------------------------------------------------------------------------------
def rule_titles(mold: dict[str, Any]) -> dict[str, str]:
    t = {str(r.get("id")): str(r.get("title") or "") for r in mold.get("rules") or []}
    t.update({str(d.get("id")): "default" for d in mold.get("defaults") or []})
    return t


def hints_of(results: list[dict[str, Any]], mold: dict[str, Any]) -> list[str]:
    titles = rule_titles(mold)
    seen: dict[str, None] = {}
    for r in results:
        if r.get("ok"):
            continue
        bad = next((run for run in r.get("runs") or [] if not run.get("ok")), None)
        if bad is None:
            continue
        rules = ", ".join(f"{x} {titles.get(x, '')}".strip() for x in r.get("rules") or []) or "a rule"
        when = f" ({VARIANT_WORDS[bad['variant']]})" if bad.get("variant") in VARIANT_WORDS else ""
        for f in bad.get("failures") or []:
            cat = f.get("category", "")
            if cat == "case_error":  # the check is broken, not the app: nothing for the builder to fix
                continue
            phrase = PHRASES.get(cat, cat)
            extra = ""
            detail = f.get("detail", "")
            if cat == "status_wrong" and "expected" in detail:
                extra = f": it should end as {detail.split('expected')[-1].strip()}"
            elif cat in ("call_missing", "call_forbidden"):
                extra = f": {detail.replace('expected a ', '').replace(' was called', '').replace(' call', '')}"
            elif cat == "crash":
                extra = ": " + detail.split(" Traceback")[0].split("  File")[0][:240]
            seen[f"{rules}: {phrase}{extra}{when}"] = None
    return list(seen)


# -- the referee ----------------------------------------------------------------------------------------------------------
REFEREE_SYSTEM = """You are the referee between a coding agent and an examiner. The examiner wrote a check case for a
client's software; the software fails it. Decide from the CLIENT'S RULES ONLY (the mold) who is wrong.

- "case_wrong": the case's expectation does not follow from the rules (wrong arithmetic, a rule misread, a
  setup that contradicts itself, an expectation the rules do not state and the defaults do not settle).
- "app_wrong": the rules clearly give the case's expectation and the app did something else.
- "unclear": the rules do not settle it.

Put the sums you checked in "work" (amounts and dates only, a few lines). Answer JSON only."""
# Not "check the arithmetic step by step in 'work'": with a JSON schema that sentence drew Claude Haiku's content
# filter (finish_reason content_filter, native "refusal"), which cut 59 referee answers in make-6/7 and refused the
# replay outright (18 Dec probe, 3 providers); every wording without it answered.

REFEREE_SCHEMA = {"type": "object", "properties": {
    "work": {"type": "string"}, "verdict": {"type": "string", "enum": ["case_wrong", "app_wrong", "unclear"]},
    "why": {"type": "string"}}, "required": ["verdict", "why"]}


def case_for_referee(case: dict[str, Any], base: list[dict[str, Any]]) -> dict[str, Any]:
    from factory.cases import case_reads
    try:
        reads = case_reads(case, base)
    except (KeyError, ValueError):
        reads = []
    return {k: case.get(k) for k in ("id", "rules", "title", "why", "at", "deliveries", "refuse", "expect")} | {
        "the world as the app sees it": [{"tool": r["tool"], "args": r["args"], "response": r["response"]} for r in reads]}


async def referee(hub: Any, mold: dict[str, Any], case: dict[str, Any], result: dict[str, Any],
                  base: list[dict[str, Any]], model: str | None = None) -> dict[str, str]:
    from factory.builder import mold_brief
    bad = next((r for r in result.get("runs") or [] if not r.get("ok")), {})
    user = (f"# THE CLIENT'S RULES (the mold)\n```yaml\n{mold_brief(mold)}```\n\n"
            f"# THE CASE\n```json\n{json.dumps(case_for_referee(case, base), indent=1, default=str)[:14000]}\n```\n\n"
            f"# WHAT THE APP DID (run '{bad.get('variant')}')\n```json\n"
            f"{json.dumps({k: bad.get(k) for k in ('answers', 'writes', 'final_status', 'failures')}, default=str)[:6000]}"
            "\n```\nWho is wrong?")
    role = model or os.environ.get("REFEREE_MODEL") or "strong"
    reply = await hub.chat(role, user, system=REFEREE_SYSTEM, schema=REFEREE_SCHEMA, max_tokens=4000,
                           temperature=0, purpose="gate.referee")
    d = reply.data or {}
    return {"id": case["id"], "verdict": str(d.get("verdict", "unclear")), "why": str(d.get("why", ""))[:600],
            "model": reply.model}


# -- the record --------------------------------------------------------------------------------------------------------------
def write_record(work: Path, res: GateResult, cases: list[dict[str, Any]], *, title: str = "Gate record",
                 build: str = "", extra: dict[str, Any] | None = None) -> Path:
    d = work / "gate"
    d.mkdir(parents=True, exist_ok=True)
    (d / "gate.json").write_text(json.dumps({**res.__dict__, "build": build, **(extra or {})}, indent=1, default=str),
                                 encoding="utf-8")
    by_id = {c["id"]: c for c in cases}
    lines = [f"# {title}", "", f"Written by halden-factory's gate, {datetime.utcnow():%Y-%m-%d %H:%M} UTC. Build: `{build}`.",
             "", f"**Gate passed: {'yes' if res.passed else 'no'}.** Chassis unchanged: {'yes' if res.chassis_ok else 'NO'}. "
             f"Cases: {res.total - len(res.failed)} of {res.total} pass; set aside by the referee: {len(res.set_aside)}. "
             f"{res.seconds} s.", ""]
    if res.error:
        lines += [f"Runner error: `{res.error[:300]}`", ""]
    lines += ["## Cases", "", "| Case | Rules | What it checks | Runs | Result |", "|---|---|---|---|---|"]
    for r in res.results:
        c = by_id.get(r["id"], {})
        runs = ", ".join(f"{x['variant']} {'ok' if x['ok'] else 'FAIL'}" for x in r.get("runs") or [])
        why = "" if r["ok"] else "; ".join(f["category"] for x in r.get("runs") or [] for f in x.get("failures") or [])[:120]
        lines.append(f"| {r['id']} | {', '.join(r.get('rules') or [])} | {str(c.get('title', ''))[:90]} | {runs} | "
                     f"{'pass' if r['ok'] else 'FAIL: ' + why} |")
    lines += ["", "## Every rule has a check", "", "| Rule | Cases |", "|---|---|"]
    for rule, ids in res.coverage.items():
        lines.append(f"| {rule} | {', '.join(ids) or '**none**'} |")
    if res.set_aside:
        lines += ["", "## Set aside by the referee", "", "| Case | Verdict | Why |", "|---|---|---|"]
        for s in res.set_aside:
            lines.append(f"| {s['id']} | {s['verdict']} | {s['why'][:300]} |")
    if res.hints:
        lines += ["", "## Hints sent to the builder (rule level only)", ""] + [f"- {h}" for h in res.hints]
    (d / "GATE.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return d


def fixtures_inner(fixtures: Path) -> dict[str, Any]:  # for the examiner's prompt
    return {n: [inner_of(s["response"]) for s in (f.get("samples") or [])[:1] if "response" in s]
            for n, f in load_fixtures(fixtures).items()}


async def run_in_thread(fn: Any, *a: Any, **kw: Any) -> Any:
    return await asyncio.to_thread(fn, *a, **kw)
