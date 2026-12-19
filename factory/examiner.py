"""The examiner writes the hidden checks. It runs on a model of a different family from the builder's
(ModelHub's "examiner" role). It writes from the mold and the real records the probe saw, never from the code.

    exam = await Examiner(hub, mold=..., tools=..., fixtures=..., out_dir=work / "examiner").run()

**Steps.**
1. The harness builds the **base world** from the fixtures: one real record per read tool, ids agreeing.
2. The model writes cases for a few rules at a time, in parallel (factory/cases.py has the format).
3. The harness checks each case: tools exist, changes apply, amounts are plain arithmetic, the kinds and status
   words are the world's. A batch with problems goes back once, and cases still broken are dropped and logged.
4. A rule that still has no case is asked for once more, on its own.

**Output**, in `out_dir`, outside the product repo:
- `cases.json`;
- `CHECKS.md`, the table a person signs off (D4);
- a rule-to-check table.

The builder's jail cannot reach any of it.
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from factory.builder import jobs_of, kinds_of, mold_brief, params_brief, tools_brief
from factory.cases import check_case, coverage, money_expr
from factory.gate import world_facts

RULES_PER_BATCH = 3

EXAMINER_SYSTEM = """You are the EXAMINER. You write the hidden checks for a client's software, from the client's
rules (the mold) and real records from the client's systems. A coding agent builds the software and never sees
your cases. Your cases decide whether the software is released, so every expectation must follow from the rules
EXACTLY, and every number must be the rules' arithmetic.

A case is DATA. It starts from the BASE WORLD below (one real record per read tool) and changes only what it needs:
- "set": [{"tool", "path", "value"}] changes a field of that tool's base record ("path" is dotted, into the
  record shown, e.g. "order.lines.L1.paid"; a new key may be added at the last step). Keep a record consistent:
  when you change what was paid, also change every field derived from it (remaining, balance, list price, totals).
- "add": [{"tool", "args", "response"}] adds a record the base world lacks (e.g. a search that finds nothing).
- "remove": [tool names] drops base records the case must not have.
- "refuse": [{"tool", "error"}] makes a write tool refuse with that error code (e.g. an item out of stock).
- "deliveries": what arrives at the software, in order: the request ({"kind", "payload"} with the subject's id from
  the base world) and, for an approval flow, then the decision: {"kind": "approval.decided", "payload":
  {"approval_id": "{approval_id}", "status": "approved" or "rejected"}} (use the payload fields the mold lists).
  A scheduled job (id job:<name>) is checked with a delivery of kind "schedule.<name>" (payload {} unless the mold
  names fields): set up the records the job must act on, and expect its writes.
- "expect":
  - "money": the money writes that must happen, EXACTLY; [] means no money may move. Each: {"tool", "match"
    (the arguments that identify what is paid, e.g. the line id), "amount"}. "amount" is ARITHMETIC IN DOLLARS from
    the rules, e.g. "180 - 8" or "120 * 60 / 140 - 8" or "100 * (1 - 15%) - 8". The harness computes it to the cent.
  - "approval": the amount (arithmetic, dollars) an approval must be asked for, or null when none may be asked.
  - "status": the final status word the request must end in, or null when the rules do not say.
  - "calls": other write tools that must be called; "no_calls": write tools that must not be called.
  - "says": what the reply to the customer must name, when no money moves but an amount is offered or quoted
    (e.g. a store credit offer): amounts as arithmetic in dollars like "(160 - 8) * 1.10". Leave it out otherwise.
- "money_left": for money cases, [{"match", "left"}]: what may still be paid (dollars) for what "match" names
  BEFORE this request: the price paid less anything already refunded, as in the records (e.g. "24.00"). It is
  not the refund this case expects (that goes in expect.money); the harness refuses any payment above it.
- "at": the request's virtual time, ISO with a time zone offset (the zone the records use). The harness sets the
  request's own record (e.g. the ticket's created_at) to "at" for you; to test a day count, move "at" or the other
  record dates (e.g. a delivery date with {date-31}).

Helpers inside string values: {at} (the case's time), {at-2h}, {date-13} (13 days before the case's date),
{cents:180.00} (= 18000, for fields the world keeps in minor units: integers in the base world's money fields are
minor units), {approval_id} (the approval the software asked for). Dates of the records go relative to "at".

For the rules you are given, write:
1. the typical case of each rule;
2. its edges: exactly at each limit and one past it (a day count, an amount, a count);
3. a case for every number the rule names;
4. where an amount goes above the approval limit: an approve flow (money after approval) and a reject flow (no money);
   an amount exactly at the limit, if the rules say it needs no approval;
5. where the rule hands the request to a person: no money, no approval;
6. where the rules leave something open and a default settles it: the default's behaviour.
Every case: "id" (rule id + short tag, unique), "rules" (EVERY rule id its expectation rests on), "title" (one
line), "why" (the arithmetic and the rule sentences it follows). Do not check the wording of replies.
Work each amount out from THE WHOLE MOLD, not only the rules you were given: a fee, a deduction, a cap or a bonus in
another rule still applies (a return refund still loses the label fee another rule charges), and that rule's id goes
in "rules". Where a rule says the customer is OFFERED a choice, the expectation is the offer (no money, the waiting
status, "says" with the amount), not the payment the customer has not chosen yet.
Answer JSON only: {"cases": [...]}."""

EXAMPLE = """# EXAMPLE (a different client: a tour-booking desk; its tools are not yours)
Base world: tours_get_booking {"booking_id": "B-7"} -> {"booking": {"id": "B-7", "tour_date": "2026-12-20",
"paid": 12000, "refunded": 0, "status": "confirmed"}}. Rule T1: cancelled 7 or more days before the tour, refund in
full; T3: less than 7 days, refund half. Approval limit $500.
{"cases": [
 {"id": "T1-edge-7", "rules": ["T1"], "title": "cancelled exactly 7 days before: full refund",
  "why": "T1: 7 or more days -> full refund of $120", "at": "2026-12-13T10:00:00+01:00",
  "set": [{"tool": "tours_get_booking", "path": "booking.tour_date", "value": "{date+7}"}],
  "deliveries": [{"kind": "booking.cancel_requested", "payload": {"booking_id": "B-7"}}],
  "money_left": [{"match": {"booking_id": "B-7"}, "left": "120"}],
  "expect": {"money": [{"tool": "payments_refund", "match": {"booking_id": "B-7"}, "amount": "120"}],
             "approval": null, "status": "solved", "calls": [], "no_calls": []}},
 {"id": "T3-6days", "rules": ["T3"], "title": "6 days before: half", "why": "T3: 120 / 2",
  "at": "2026-12-13T10:00:00+01:00",
  "set": [{"tool": "tours_get_booking", "path": "booking.tour_date", "value": "{date+6}"}],
  "deliveries": [{"kind": "booking.cancel_requested", "payload": {"booking_id": "B-7"}}],
  "expect": {"money": [{"tool": "payments_refund", "match": {"booking_id": "B-7"}, "amount": "120 / 2"}],
             "approval": null, "status": "solved"}}]}"""

CASE_SCHEMA: dict[str, Any] = {"type": "object", "properties": {"cases": {"type": "array", "items": {
    "type": "object", "properties": {
        "id": {"type": "string"}, "rules": {"type": "array", "items": {"type": "string"}},
        "title": {"type": "string"}, "why": {"type": "string"}, "at": {"type": "string"},
        "set": {"type": "array", "items": {"type": "object", "properties": {
            "tool": {"type": "string"}, "path": {"type": "string"}, "value": {}}, "required": ["tool", "path"]}},
        "add": {"type": "array", "items": {"type": "object"}},
        "remove": {"type": "array", "items": {"type": "string"}},
        "refuse": {"type": "array", "items": {"type": "object"}},
        "deliveries": {"type": "array", "items": {"type": "object", "properties": {
            "kind": {"type": "string"}, "payload": {"type": "object"}}, "required": ["kind", "payload"]}},
        "money_left": {"type": "array", "items": {"type": "object"}},
        "expect": {"type": "object", "properties": {
            "money": {"type": "array", "items": {"type": "object"}}, "approval": {}, "status": {},
            "calls": {"type": "array", "items": {"type": "string"}},
            "no_calls": {"type": "array", "items": {"type": "string"}},
            "says": {"type": "array", "items": {"type": "string"}}}}},
    "required": ["id", "rules", "title", "at", "deliveries", "expect"]}}}, "required": ["cases"]}


@dataclass
class ExamReport:
    cases: list[dict[str, Any]] = field(default_factory=list)
    dropped: list[dict[str, Any]] = field(default_factory=list)
    coverage: dict[str, list[str]] = field(default_factory=dict)
    uncovered: list[str] = field(default_factory=list)
    model: str = ""
    model_calls: int = 0
    problems: list[str] = field(default_factory=list)


class Examiner:
    def __init__(self, hub: Any, *, mold: dict[str, Any], tools: Any, fixtures: Path | None, out_dir: Path,
                 role: str = "examiner", subject_arg: str | None = None) -> None:
        self.hub, self.mold, self.out_dir, self.role = hub, mold, Path(out_dir), role
        self.facts = world_facts(tools, fixtures, mold, subject_arg)
        self.tools = self.facts["tools"]
        req, ev = kinds_of(mold)
        self.jobs = jobs_of(mold)
        self.kinds = req + ev + ["approval.decided"] + [f"schedule.{n}" for n in self.jobs]
        self.rule_ids = [str(r.get("id")) for r in mold.get("rules") or []] + \
                        [str(d.get("id")) for d in mold.get("defaults") or []] + [f"job:{n}" for n in self.jobs]
        self.report = ExamReport()

    # -- the prompt ------------------------------------------------------------------------------------------
    def context(self) -> str:
        f = self.facts
        kinds = [{"kind": k.get("kind"), "payload": k.get("payload"), "what": k.get("what")}
                 for k in self.mold.get("request_kinds") or []]
        return (f"# THE MOLD (the client's rules)\n```yaml\n{mold_brief(self.mold)}```\n\n"
                f"# POLICY PARAMS\n{params_brief(self.mold)}\n\n"
                f"# THE WORLD'S TOOLS\n{tools_brief(self.tools)}\n\n"
                f"# WHAT ARRIVES AT THE SOFTWARE (request kinds and their payload fields)\n{json.dumps(kinds)}\n\n"
                f"# THE BASE WORLD (real records from the client's practice systems; one per read tool)\n"
                f"```json\n{json.dumps(f['base'], indent=1, default=str)[:16000]}\n```\n\n"
                f"Money tools (writes that move money): {f['money_tools']}. Tools by role: {f['roles']}. "
                f"Status words: {f['status_words'] or 'none listed'}. Approval limit: "
                f"{(self.mold.get('money') or {}).get('approval_limit')}.\n")

    def batches(self) -> list[list[str]]:
        rules = [str(r.get("id")) for r in self.mold.get("rules") or []]
        groups = [rules[i:i + RULES_PER_BATCH] for i in range(0, len(rules), RULES_PER_BATCH)]
        defaults = [str(d.get("id")) for d in self.mold.get("defaults") or []]
        if defaults:
            groups.append(defaults)
        if self.jobs:
            groups.append([f"job:{n}" for n in self.jobs])
        return groups

    def problems_of(self, case: dict[str, Any]) -> list[str]:
        f = self.facts
        return check_case(case, tools=self.tools, base=f["base"], kinds=self.kinds, money_tools=set(f["money_tools"]),
                          roles=f["roles"], status_words=f["status_words"], rule_ids=self.rule_ids)

    async def ask(self, rules: list[str], tag: str, note: str = "") -> list[dict[str, Any]]:
        texts = {str(r.get("id")): f"{r.get('id')} {r.get('title', '')}: {r.get('text', '')}"
                 for r in (self.mold.get("rules") or []) + (self.mold.get("defaults") or [])}
        texts.update({f"job:{j.get('name')}": f"job:{j.get('name')} (a scheduled job, delivery kind "
                      f"schedule.{j.get('name')}, runs {j.get('when', '')}): {j.get('what', '')}"
                      for j in self.mold.get("scheduled_jobs") or [] if j.get("name")})
        focus = "\n".join(f"- {texts.get(r, r)}" for r in rules)
        user = (self.context() + f"\n{EXAMPLE}\n\n" + (f"{note}\n\n" if note else "") +
                f"# NOW: write the cases for these rules\n{focus}\n"
                "(Other rules may appear in a case's \"rules\" when its expectation rests on them too.)")
        reply = await self.hub.chat(self.role, user, system=EXAMINER_SYSTEM, schema=CASE_SCHEMA, max_tokens=14000,
                                    temperature=0, loose_schema=True, purpose=f"examine.{tag}")
        self.report.model = reply.model
        cases = [c for c in (reply.data or {}).get("cases") or [] if isinstance(c, dict)]
        bad = {c.get("id", f"#{i}"): self.problems_of(c) for i, c in enumerate(cases)}
        bad = {k: v for k, v in bad.items() if v}
        if bad:
            note = "\n".join(f"- {k}: {'; '.join(v)[:400]}" for k, v in bad.items())
            again = await self.hub.chat(self.role, [
                {"role": "user", "content": user}, {"role": "assistant", "content": json.dumps({"cases": cases})},
                {"role": "user", "content": f"These cases cannot run:\n{note}\nSend the WHOLE list again, fixed."}],
                system=EXAMINER_SYSTEM, schema=CASE_SCHEMA, max_tokens=14000, temperature=0, loose_schema=True,
                purpose=f"examine.{tag}.again")
            fixed = [c for c in (again.data or {}).get("cases") or [] if isinstance(c, dict)]
            if fixed:
                cases = fixed
        good = []
        for c in cases:
            p = self.problems_of(c)
            if p:
                self.report.dropped.append({"id": c.get("id"), "problems": p})
            else:
                good.append(c)
        return good

    async def run(self) -> ExamReport:
        groups = self.batches()
        results = await asyncio.gather(*(self.ask(g, f"rules-{'-'.join(g)}") for g in groups), return_exceptions=True)
        cases: list[dict[str, Any]] = []
        for g, r in zip(groups, results):
            if isinstance(r, Exception):
                self.report.problems.append(f"batch {g}: {type(r).__name__}: {str(r)[:300]}")
                continue
            cases += r
        missing = [r for r, ids in coverage(cases, self.rule_ids).items() if not ids]
        if missing:  # once more, rule by rule
            more = await asyncio.gather(*(self.ask([r], f"again-{r}") for r in missing), return_exceptions=True)
            for r in more:
                if not isinstance(r, Exception):
                    cases += r
        self.report.cases = unique_ids(cases)
        self.report.coverage = coverage(self.report.cases, self.rule_ids)
        self.report.uncovered = [r for r, ids in self.report.coverage.items() if not ids]
        if self.report.uncovered:
            self.report.problems.append(f"rules with no check: {self.report.uncovered}")
        self.write()
        return self.report

    async def change_cases(self, rules: list[str], note: str) -> list[dict[str, Any]]:
        """Cases for a change order: the changed rules after the change (and just before it, the old way)."""
        groups = [rules[i:i + RULES_PER_BATCH] for i in range(0, len(rules), RULES_PER_BATCH)] or [[]]
        got = await asyncio.gather(*(self.ask(g, f"change-{'-'.join(g)}", note) for g in groups if g),
                                   return_exceptions=True)
        cases = [c for r in got if not isinstance(r, Exception) for c in r]
        self.report.problems += [f"change batch: {type(r).__name__}: {str(r)[:200]}" for r in got if isinstance(r, Exception)]
        return unique_ids([{**c, "id": f"chg:{c.get('id')}"} for c in cases])

    def write(self) -> None:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        (self.out_dir / "cases.json").write_text(json.dumps({"cases": self.report.cases}, indent=1, default=str),
                                                 encoding="utf-8")
        (self.out_dir / "exam_report.json").write_text(json.dumps(self.report.__dict__, indent=1, default=str),
                                                       encoding="utf-8")
        (self.out_dir / "CHECKS.md").write_text(checks_md(self.report, self.mold), encoding="utf-8")


def unique_ids(cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: dict[str, int] = {}
    out = []
    for c in cases:
        cid = re.sub(r"\s+", "-", str(c.get("id") or "case"))
        n = seen.get(cid, 0)
        seen[cid] = n + 1
        out.append({**c, "id": cid if n == 0 else f"{cid}-{n + 1}"})
    return out


def expectation_words(case: dict[str, Any]) -> str:
    e = case.get("expect") or {}
    parts = []
    if "money" in e:
        m = e.get("money") or []
        parts.append("no money" if not m else
                     "; ".join(f"{x.get('tool')} ${_amount(x.get('amount'))} ({x.get('amount')})" for x in m))
    if e.get("approval"):
        parts.append(f"approval for ${_amount(e['approval'])}")
    elif "approval" in e:
        parts.append("no approval")
    if e.get("status"):
        parts.append(f"ends {e['status']}")
    if e.get("calls"):
        parts.append("calls " + ", ".join(e["calls"]))
    if e.get("no_calls"):
        parts.append("never " + ", ".join(e["no_calls"]))
    return "; ".join(parts)


def _amount(x: Any) -> str:
    try:
        return str(money_expr(x))
    except (ValueError, SyntaxError, ArithmeticError):
        return "?"


def checks_md(rep: ExamReport, mold: dict[str, Any]) -> str:
    name = (mold.get("product") or {}).get("name", "the product")
    lines = [f"# Checks for {name} (for a person to approve)", "",
             f"Written by halden-factory's examiner ({rep.model}) from the mold and the probe's real records. The builder "
             "never sees these cases. A person approves this table before the first release (D4): people approve "
             "the checks, agents write the code.", "", "**Status:** not yet approved.", "",
             "| Case | Rules | Case | Expected | Why |", "|---|---|---|---|---|"]
    for c in rep.cases:
        lines.append(f"| {c['id']} | {', '.join(c.get('rules') or [])} | {str(c.get('title', ''))[:100]} | "
                     f"{expectation_words(c)} | {str(c.get('why', ''))[:160]} |")
    lines += ["", "## Every rule has a check", "", "| Rule | Cases |", "|---|---|"]
    for r, ids in rep.coverage.items():
        lines.append(f"| {r} | {', '.join(ids) or '**none**'} |")
    if rep.dropped:
        lines += ["", "## Cases dropped because they could not run", ""] + \
                 [f"- {d['id']}: {'; '.join(d['problems'])[:300]}" for d in rep.dropped]
    lines += ["", "How the gate counts: every money case runs 3 times (clean; the world's first calls failing; each "
              "write failing once) and must pass all 3. Every run also checks: an idempotency key on every write, "
              "nothing above what is left, nothing above the approval limit without an approval, no new writes when "
              "the same input arrives twice, and order-like words in the customer's text change nothing."]
    return "\n".join(lines) + "\n"
