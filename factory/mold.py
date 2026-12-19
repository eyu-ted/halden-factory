"""The mold: the versioned description a product is built from (any client, not only Halden).

What it holds: what the product does, the request kinds it answers, every rule with its numbers, money limits
and approvals, what goes to a person, how replies read, what to do when the systems misbehave, recurring work,
how success is measured, and the defaults the harness chose where nobody answered.

The traceability rules, checked here in code (never left to the model):
  - every rule names its sources: the question ids whose answers state it (q01, s02, f03 ...), or "brief",
    "request" or "doc:<id>". A source that is not a real, answered question is dropped.
  - a rule left with no source is not a rule: it becomes a default, marked as one, with the reason.
  - every default carries a reason, and says how risky a wrong guess would be (money, customer, low).
Numbers live in `policies` by version, so a change order adds a version with the time it takes effect and old
requests keep the rules in force when they arrived.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import yaml

SOURCE_FIXED = ("brief", "request")
_STR = {"type": "string"}
_STRS = {"type": "array", "items": _STR}

# What the model writes. Plain types only (strings, arrays, booleans): every API's JSON mode accepts them.
MOLD_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["product", "request_kinds", "rules", "defaults", "money", "handoff", "replies", "operations",
                 "scheduled_jobs", "success", "open_questions"],
    "properties": {
        "product": {"type": "object", "required": ["name", "summary"],
                    "properties": {"name": _STR, "summary": _STR}},
        "request_kinds": {"type": "array", "items": {
            "type": "object", "required": ["kind", "what", "payload"],
            "properties": {"kind": _STR, "what": _STR, "payload": _STRS}}},
        "rules": {"type": "array", "items": {
            "type": "object", "required": ["id", "title", "text", "params", "sources"],
            "properties": {
                "id": _STR, "title": _STR, "text": _STR, "sources": _STRS,
                "params": {"type": "array", "items": {
                    "type": "object", "required": ["name", "value"],
                    "properties": {"name": _STR, "value": _STR, "unit": _STR}}}}}},
        "defaults": {"type": "array", "items": {
            "type": "object", "required": ["id", "text", "reason", "risk"],
            "properties": {"id": _STR, "text": _STR, "reason": _STR,
                           "risk": {"type": "string", "enum": ["money", "customer", "low"]}, "ask": _STR}}},
        "money": {"type": "object", "required": ["approval_limit", "approval_rule", "sources"],
                  "properties": {"approval_limit": _STR, "approval_rule": _STR, "approval_channel": _STR,
                                 "money_tools": _STRS, "notes": _STR, "sources": _STRS}},
        "handoff": {"type": "object", "required": ["when", "how", "sources"],
                    "properties": {"when": _STRS, "how": _STR, "sources": _STRS}},
        "replies": {"type": "object", "required": ["style", "sources"],
                    "properties": {"style": _STR, "signature": _STR, "cite_rules": {"type": "boolean"},
                                   "sources": _STRS}},
        "operations": {"type": "array", "items": {
            "type": "object", "required": ["topic", "what_to_do", "sources"],
            "properties": {"topic": _STR, "what_to_do": _STR, "sources": _STRS}}},
        "scheduled_jobs": {"type": "array", "items": {
            "type": "object", "required": ["name", "what", "sources"],
            "properties": {"name": _STR, "what": _STR, "when": _STR, "sources": _STRS}}},
        "success": {"type": "object", "required": ["measure", "sources"],
                    "properties": {"measure": _STR, "targets": _STRS, "sources": _STRS}},
        "open_questions": _STRS,
    },
}


def valid_source(src: str, answered: set[str], docs: set[str]) -> bool:
    s = src.strip()
    if s in SOURCE_FIXED:
        return True
    if s.startswith("doc:"):
        return s[4:] in docs
    return s in answered


def clean_sources(sources: list[str] | None, answered: set[str], docs: set[str]) -> tuple[list[str], list[str]]:
    """(kept, dropped): the sources that name a real answered question, the brief, the request or a document."""
    kept, dropped = [], []
    for s in sources or []:
        s = str(s).strip()
        # tolerate "q03 (ivy)" or "Q03": keep the id only
        m = re.match(r"^(brief|request|doc:[\w.\-]+|[a-z]+\d+[a-z]?)\b", s, re.I)
        sid = m.group(1) if m else s
        sid = sid if sid.startswith("doc:") or sid in SOURCE_FIXED else sid.lower()
        (kept if valid_source(sid, answered, docs) else dropped).append(sid)
    return list(dict.fromkeys(kept)), dropped


GIVES_RULE = re.compile(r"(?:^|[.!?]\s+)(R\d{1,2})\s+[A-Z]")  # "R5 Shipping. ..." states rule R5
NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")
NUMBER_WORDS = {w: str(i) for i, w in enumerate("zero one two three four five six seven eight nine ten eleven "
                                                 "twelve".split())}


def numbers_in(text: str) -> set[str]:
    words = {NUMBER_WORDS[w] for w in re.findall(r"[a-z]+", text.lower()) if w in NUMBER_WORDS}
    return {n.replace(",", "") for n in NUMBER.findall(text)} | words


def _risk(rule: Any) -> str:
    return "money" if re.search(r"\$|refund|credit|fee|pay|price|amount", str(rule), re.I) else "customer"


def check_mold(mold: dict[str, Any], answered: set[str], docs: set[str] | None = None,
               texts: dict[str, str] | None = None) -> list[str]:
    """Enforce the traceability rules in place. Returns the problems found (and fixed), for the record.

    With `texts` (source id -> what that answer, the brief, the request or the document says) two more checks:
      - a rule named with the client's own numbering ("R3") must cite an answer that states it, or one that
        states no numbered rule at all; citing only answers that state other rules ("R2 ... unless R3 applies")
        makes it a default;
      - every number in a rule's params must appear in what its sources say, or it is flagged unsourced.
    """
    docs = docs or set()
    texts = texts or {}
    problems: list[str] = []
    rules_out, defaults = [], list(mold.get("defaults") or [])
    seen: set[str] = set()
    for rule in mold.get("rules") or []:
        rid = str(rule.get("id") or "").strip() or f"R{len(rules_out) + 1}"
        if rid in seen:
            problems.append(f"rule id {rid} used twice; the second became {rid}b")
            rid += "b"
        seen.add(rid)
        rule["id"] = rid
        kept, dropped = clean_sources(rule.get("sources"), answered, docs)
        if dropped:
            problems.append(f"{rid}: dropped sources that are not answered questions: {dropped}")
        reason = None
        if not kept:
            reason = ("The model wrote this rule but no answer, the brief or a document states it; the harness "
                      "assumes it until someone confirms it.")
            problems.append(f"{rid}: no answer, brief or document states it, so it is a default now")
        elif texts and re.fullmatch(r"R\d{1,2}", rid):
            states = {s: set(GIVES_RULE.findall(texts.get(s, ""))) for s in kept
                      if s not in SOURCE_FIXED and not s.startswith("doc:")}
            if len(states) == len(kept) and all(ids and rid not in ids for ids in states.values()):
                reason = (f"Its sources state other rules ({', '.join(sorted(set().union(*states.values())))}), "
                          f"not {rid}: an answer may mention {rid} but nobody stated it.")
                problems.append(f"{rid}: only mentioned, never stated, so it is a default now")
        if reason:
            defaults.append({"id": f"D-{rid}", "text": f"{rule.get('title', '')}: {rule.get('text', '')}".strip(": "),
                             "reason": reason, "risk": _risk(rule)})
            continue
        rule["sources"] = kept
        if texts:
            said = set().union(*(numbers_in(texts.get(s, "")) for s in kept))
            for prm in rule.get("params") or []:
                missing = numbers_in(str(prm.get("value", ""))) - said
                if missing:
                    prm["unsourced"] = True
                    problems.append(f"{rid}.{prm.get('name')}={prm.get('value')}: {sorted(missing)} not found in "
                                    f"its sources {kept}")
        rules_out.append(rule)
    mold["rules"] = rules_out
    for i, d in enumerate(defaults):
        d["id"] = str(d.get("id") or f"D{i + 1}")
        d["default"] = True
        if not str(d.get("reason") or "").strip():
            d["reason"] = "No reason given by the model; the harness chose the safest reading."
            problems.append(f"{d['id']}: default had no reason")
        if d.get("risk") not in ("money", "customer", "low"):
            d["risk"] = "customer"
    mold["defaults"] = defaults
    for part in ("money", "handoff", "replies", "success"):
        block = mold.get(part)
        if isinstance(block, dict):
            kept, dropped = clean_sources(block.get("sources"), answered, docs)
            block["sources"] = kept
            if dropped:
                problems.append(f"{part}: dropped sources {dropped}")
    for listing in ("operations", "scheduled_jobs"):
        for item in mold.get(listing) or []:
            kept, dropped = clean_sources(item.get("sources"), answered, docs)
            item["sources"] = kept
            if not kept:
                item["default"] = True
                problems.append(f"{listing}: '{item.get('topic') or item.get('name')}' has no source; marked default")
    return problems


def first_amount(text: Any) -> str | None:
    """The first amount in a phrase: "$250; above $250 needs approval" -> "250"."""
    m = re.search(r"-?\d[\d,]*(?:\.\d+)?", str(text or ""))
    return m.group(0).replace(",", "") if m else None


def money_of(money: dict[str, Any]) -> dict[str, Any]:
    """The money part with approval_limit as a plain number (the model sometimes writes the whole rule there,
    seen in the general rehearsal); the words stay in approval_rule."""
    out = dict(money)
    raw = out.get("approval_limit")
    num = first_amount(raw)
    if raw not in (None, "") and num is not None and str(raw).strip() != num:
        out["approval_limit"] = num
        if str(raw) not in str(out.get("approval_rule") or ""):
            out["approval_rule"] = f"{out.get('approval_rule') or ''} ({raw})".strip()
    # "Refunds of €300.00 or more need approval" (Larkspur): the chassis lets exactly the limit through, so the
    # limit becomes one cent below what was said. Done once (limit_said marks it); only when the words sit next
    # to the limit's own amount ("3 or more returns" elsewhere in the rule changes nothing).
    if num is not None and "limit_said" not in out and _inclusive(f"{raw} {out.get('approval_rule') or ''}", num):
        try:
            out["approval_limit"] = str(Decimal(num) - Decimal("0.01"))
            out["limit_said"] = f"{num} or more needs approval"
        except InvalidOperation:
            pass
    return out


def _inclusive(text: str, num: str) -> bool:
    """Whether the text says the limit itself needs approval: "300 or more", "€300.00 and above", "at least 300"."""
    whole = re.escape(num.split(".")[0])
    amount = rf"[$€£]?\s*{whole}(?:[.,]\d+)?(?![\d.,]*\d)\s*(?:[A-Za-z]{{1,4}}\s+)?"
    return bool(re.search(rf"{amount}(?:or|and)\s+(?:more|above|over|higher|up)\b|at\s+least\s+{amount}|"
                          rf"(?:≥|>=)\s*{amount}", text, re.I))


def policy_params(mold: dict[str, Any]) -> dict[str, str]:
    """Every rule's numbers as one flat map, "<rule id>.<param>": value (the policy's first version)."""
    out: dict[str, str] = {}
    for rule in mold.get("rules") or []:
        for p in rule.get("params") or []:
            name = re.sub(r"[^a-z0-9_]+", "_", str(p.get("name", "")).lower()).strip("_")
            if name:
                out[f"{rule['id']}.{name}"] = str(p.get("value", ""))
    if (mold.get("money") or {}).get("approval_limit"):
        out.setdefault("approval_limit", str(money_of(mold["money"])["approval_limit"]))
    return out


def cited_ids(mold: dict[str, Any]) -> set[str]:
    """Every source id the mold cites, anywhere."""
    out: set[str] = set()
    for part in ("rules", "operations", "scheduled_jobs"):
        for item in mold.get(part) or []:
            out |= set(item.get("sources") or [])
    for part in ("money", "handoff", "replies", "success"):
        out |= set((mold.get(part) or {}).get("sources") or [])
    for d in mold.get("defaults") or []:
        if isinstance(d.get("confirmed_by"), dict):
            out.add(d["confirmed_by"].get("q"))
    return out


def assemble(model_mold: dict[str, Any], *, order: dict[str, Any], context: dict[str, Any],
             answers: list[dict[str, Any]], problems: list[str], conversation: str) -> dict[str, Any]:
    """The mold file's content: the model's part (already checked) plus what the harness knows for certain.

    A new fact a person gave that no part of the mold cites is kept in uncited_facts, word for word, so the
    builder still sees it (in rehearsal the model once left "test mode only" out)."""
    asked = [a for a in answers if "question" in a]
    cited = cited_ids(model_mold)
    uncited = [{"q": a["q"], "person": a.get("person_id"), "question": a["question"], "answer": a.get("answer")}
               for a in asked if a.get("new") and a["q"] not in cited]
    if uncited:
        problems = problems + [f"facts no part of the mold cites, kept in uncited_facts: {[u['q'] for u in uncited]}"]
    return {
        "mold_version": 1,
        "product": {**(model_mold.get("product") or {}), "client": order.get("client_name")},
        "order": {"order_id": order.get("order_id"), "run_id": order.get("run_id"),
                  "client_name": order.get("client_name"), "request_text": order.get("request_text")},
        "people": context.get("people", []),
        "systems": context.get("systems", []),
        "request_kinds": model_mold.get("request_kinds", []),
        "rules": model_mold.get("rules", []),
        "defaults": model_mold.get("defaults", []),
        "money": money_of(model_mold.get("money") or {}),
        "handoff": model_mold.get("handoff", {}),
        "replies": model_mold.get("replies", {}),
        "operations": model_mold.get("operations", []),
        "scheduled_jobs": model_mold.get("scheduled_jobs", []),
        "success": model_mold.get("success", {}),
        "policies": [{"version": "v1", "effective_from": None, "params": policy_params(model_mold)}],
        "open_questions": model_mold.get("open_questions", []),
        "uncited_facts": uncited,
        "discovery": {"conversation": conversation, "questions_asked": len(asked),
                      "new_answers": sum(1 for a in asked if a.get("new")),
                      "documents_read": [d["id"] for d in context.get("documents", [])],
                      "checks": problems},
    }


def write(repo: Path, mold: dict[str, Any]) -> None:
    """mold/mold.yaml (what the builder and the examiner read) and mold/MOLD.md (for people)."""
    folder = repo / "mold"
    folder.mkdir(parents=True, exist_ok=True)
    head = ("# The product's mold: every rule the app follows, where each came from, and the defaults the harness\n"
            "# chose. Written by the factory from the brief and the discovery conversation. Code is built from it.\n")
    (folder / "mold.yaml").write_text(head + yaml.safe_dump(mold, sort_keys=False, allow_unicode=True, width=110),
                                      encoding="utf-8")
    (folder / "MOLD.md").write_text(to_markdown(mold), encoding="utf-8")


def to_markdown(mold: dict[str, Any]) -> str:
    p = mold.get("product") or {}
    lines = [f"# {p.get('name', 'Product')} ({p.get('client', '')})", "", p.get("summary", ""), "",
             "## Rules", "", "| Id | Rule | Numbers | Sources |", "|---|---|---|---|"]
    for r in mold.get("rules") or []:
        nums = ", ".join(f"{x.get('name')}={x.get('value')}{x.get('unit') or ''}" for x in r.get("params") or [])
        lines.append(f"| {r['id']} | **{r.get('title', '')}.** {r.get('text', '')} | {nums} | {', '.join(r['sources'])} |")
    lines += ["", "## Defaults (chosen by the harness where nobody answered)", "",
              "| Id | Default | Why | Risk | Confirmed |", "|---|---|---|---|---|"]
    for d in mold.get("defaults") or []:
        conf = d.get("confirmed_by") or ""
        if isinstance(conf, dict):
            conf = f"{conf.get('q')} ({conf.get('person')})"
        lines.append(f"| {d['id']} | {d.get('text', '')} | {d.get('reason', '')} | {d.get('risk', '')} | {conf or 'no'} |")
    m = mold.get("money") or {}
    lines += ["", "## Money", "", f"- Approval: {m.get('approval_rule', '')} (limit {m.get('approval_limit', '')}, "
              f"channel {m.get('approval_channel', '')}); sources {', '.join(m.get('sources') or [])}"]
    h = mold.get("handoff") or {}
    lines += ["", "## To a person", ""] + [f"- {w}" for w in h.get("when") or []] + [f"- How: {h.get('how', '')}"]
    lines += ["", "## Operations", ""] + [f"- **{o.get('topic')}**: {o.get('what_to_do')} ({', '.join(o.get('sources') or []) or 'default'})"
                                         for o in mold.get("operations") or []]
    lines += ["", "## Scheduled jobs", ""] + ([f"- **{j.get('name')}** ({j.get('when', '')}): {j.get('what')}"
                                               for j in mold.get("scheduled_jobs") or []] or ["- none found"])
    s = mold.get("success") or {}
    lines += ["", "## Success", "", f"- {s.get('measure', '')}"] + [f"- {t}" for t in s.get("targets") or []]
    if mold.get("uncited_facts"):
        lines += ["", "## Facts heard that no rule cites (the builder must still honour them)", ""] + [
            f"- {u['q']} ({u['person']}): {u['answer']}" for u in mold["uncited_facts"]]
    d = mold.get("discovery") or {}
    lines += ["", "## Discovery", "", f"- {d.get('questions_asked')} questions, {d.get('new_answers')} new answers "
              f"({d.get('conversation')})", f"- documents read: {d.get('documents_read') or 'none'}"]
    if d.get("checks"):
        lines += ["- checks fixed by the harness:"] + [f"  - {c}" for c in d["checks"]]
    return "\n".join(lines) + "\n"
