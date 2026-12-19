"""A change order for any client: the change text becomes a new policy version in the mold. Harness code.

1. **plan_change**: a model reads the change text and the mold. It returns what changes:
   - numbers that change (existing policy params);
   - new numbers (new params);
   - rules whose text changes;
   - new rules;
   - from when the change applies (default: the order's virtual now);
   - up to 3 questions for the client.
2. **apply_change** writes a new policy version (v2, v3 ...) in force from that time. The old versions are kept, and
   a request uses the policy in force when it was **opened**. Old rule texts are kept in each rule's `history`.
3. **The path depends on what changed:**
   - **fast path:** only numbers the code already reads change. No code change; the gate checks it.
   - **build path:** new numbers, new rules or changed rule texts. The builder edits the module.
4. **Old cases** are moved to just before the change (their dates are relative to `at`, so their meaning holds).
   The examiner then writes change cases after it. The gate runs them all.
"""

from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta
from typing import Any

from factory.builder import mold_brief, params_brief
from factory.cases import parse_at

CHANGE_SYSTEM = """You turn a client's CHANGE ORDER into a precise change of its mold (the rules its software
follows). Read the change text and the current mold. Answer JSON only:
{"summary": "one line",
 "effective_from": "ISO time with offset from which NEW requests follow the change (the change text's date/time
   if it gives one, else the order's virtual now given below)",
 "params": {"<RULE>.<param>": "new value"}      // only existing policy params whose value changes (keys as listed)
 "new_params": {"<RULE>.<param>": "value"}      // numbers the change introduces that no param holds yet
 "rules": [{"id": "R2", "text": "the rule's complete NEW text, with every number in it"}],   // changed rules
 "new_rules": [{"id": "<next free id>", "title": "...", "text": "...", "params": [{"name": "...", "value": "...",
   "unit": "..."}]}],
 "applies_to": "requests opened from effective_from" or what the text says instead,
 "questions": ["at most 3 short questions to the client, only where the change is unclear"]}
Rules: never change what the text does not change; copy every number exactly; percentages as written ("10" for
10%); a date range that limits the change goes into the rule text and into new_params (e.g. "R1.holiday_from").
Requests opened before effective_from keep the old rules: say so in applies_to unless the text says otherwise."""

CHANGE_SCHEMA = {"type": "object", "properties": {
    "summary": {"type": "string"}, "effective_from": {"type": "string"},
    "params": {"type": "object"}, "new_params": {"type": "object"},
    "rules": {"type": "array", "items": {"type": "object", "properties": {"id": {"type": "string"},
                                                                         "text": {"type": "string"}}}},
    "new_rules": {"type": "array", "items": {"type": "object"}},
    "applies_to": {"type": "string"}, "questions": {"type": "array", "items": {"type": "string"}}},
    "required": ["summary", "effective_from"]}


def latest_policy(mold: dict[str, Any]) -> dict[str, Any]:
    pols = mold.get("policies") or [{"version": "v1", "effective_from": None, "params": {}}]
    return pols[-1]


async def plan_change(hub: Any, mold: dict[str, Any], text: str, virtual_now: str | None) -> dict[str, Any]:
    user = (f"# THE CURRENT MOLD\n```yaml\n{mold_brief(mold)}```\n\n# POLICY PARAMS NOW\n{params_brief(mold)}\n\n"
            f"# THE ORDER'S VIRTUAL NOW\n{virtual_now or 'not given'}\n\n# THE CHANGE ORDER\n{text}\n\nThe change, as JSON.")
    reply = await hub.chat("strong", user, system=CHANGE_SYSTEM, schema=CHANGE_SCHEMA, max_tokens=6000, temperature=0,
                           loose_schema=True, purpose="change.plan")
    plan = dict(reply.data or {})
    plan["model"] = reply.model
    return clean_plan(plan, mold, virtual_now)


def clean_plan(plan: dict[str, Any], mold: dict[str, Any], virtual_now: str | None) -> dict[str, Any]:
    """Keep the plan to what can be applied: known params in `params`, unknown ones in `new_params`, real rule ids."""
    have = {str(k) for k in (latest_policy(mold).get("params") or {})}
    params = {str(k): str(v) for k, v in (plan.get("params") or {}).items() if v not in (None, "")}
    new = {str(k): str(v) for k, v in (plan.get("new_params") or {}).items() if v not in (None, "")}
    for k in list(params):
        if k not in have:
            new[k] = params.pop(k)
    for k in list(new):
        if k in have:
            params[k] = new.pop(k)
    old = latest_policy(mold).get("params") or {}
    params = {k: v for k, v in params.items() if str(old.get(k)) != v}  # a "change" to the same value is none
    ids = {str(r.get("id")) for r in mold.get("rules") or []}
    rules = [{"id": str(r["id"]), "text": str(r.get("text") or "")} for r in plan.get("rules") or []
             if isinstance(r, dict) and str(r.get("id")) in ids and r.get("text")]
    new_rules = [r for r in plan.get("new_rules") or [] if isinstance(r, dict) and r.get("id") and r.get("text")]
    try:
        when = parse_at(plan.get("effective_from") or virtual_now).isoformat()
    except (ValueError, TypeError):
        when = virtual_now or datetime.now().astimezone().isoformat()
    out = {**plan, "params": params, "new_params": new, "rules": rules, "new_rules": new_rules,
           "effective_from": when, "questions": [str(q) for q in plan.get("questions") or []][:3]}
    out["needs_code"] = bool(new or rules or new_rules)
    return out


def apply_change(mold: dict[str, Any], plan: dict[str, Any], order: dict[str, Any]) -> dict[str, Any]:
    """A new mold: a new policy version from effective_from; changed and new rules; the change recorded."""
    m = copy.deepcopy(mold)
    pols = m.setdefault("policies", [])
    if not pols:
        pols.append({"version": "v1", "effective_from": None, "params": {}})
    version = f"v{len(pols) + 1}"
    params = {**(pols[-1].get("params") or {}), **plan.get("params", {}), **plan.get("new_params", {})}
    if "approval_limit" in params:
        lim = next((v for k, v in params.items() if k.endswith(".limit") and k in {**plan.get("params", {}),
                                                                                  **plan.get("new_params", {})}), None)
        if lim is not None:  # the rule's approval limit changed: the money guard's limit follows it
            params["approval_limit"] = lim
    pols.append({"version": version, "effective_from": plan["effective_from"], "params": params})
    rules = {str(r.get("id")): r for r in m.get("rules") or []}
    for ch in plan.get("rules") or []:
        r = rules.get(ch["id"])
        if r is not None:
            r.setdefault("history", []).append({"until": plan["effective_from"], "text": r.get("text")})
            r["text"] = ch["text"]
            r.setdefault("sources", []).append(f"change:{order.get('order_id')}")
    for nr in plan.get("new_rules") or []:
        m.setdefault("rules", []).append({"id": str(nr["id"]), "title": str(nr.get("title") or ""),
                                          "text": str(nr["text"]), "params": nr.get("params") or [],
                                          "sources": [f"change:{order.get('order_id')}"],
                                          "since": plan["effective_from"]})
    m.setdefault("changes", []).append({
        "order_id": order.get("order_id"), "policy": version, "effective_from": plan["effective_from"],
        "summary": plan.get("summary", ""), "params": plan.get("params", {}), "new_params": plan.get("new_params", {}),
        "rules": [r["id"] for r in plan.get("rules") or []], "new_rules": [r["id"] for r in plan.get("new_rules") or []],
        "applies_to": plan.get("applies_to") or "requests opened from effective_from",
        "path": "build" if plan.get("needs_code") else "fast (numbers only, no code change)",
        "request_text": str(order.get("request_text") or "")[:2000]})
    return m


def before_change(cases: list[dict[str, Any]], effective_from: str) -> list[dict[str, Any]]:
    """The old cases, moved to a day before the change when they fall after it: their records' dates are relative
    to `at`, so each keeps its meaning under the old policy."""
    t0 = parse_at(effective_from)
    out = []
    for c in cases:
        c = json.loads(json.dumps(c))
        try:
            at = parse_at(c["at"])
        except (KeyError, ValueError):
            out.append(c)
            continue
        if at >= t0:
            c["at"] = (t0 - timedelta(days=1)).astimezone(at.tzinfo).isoformat()
            for d in c.get("deliveries") or []:
                d.pop("at", None)
        c["id"] = c["id"] if c["id"].startswith("old:") else f"old:{c['id']}"
        out.append(c)
    return out


def changed_rule_ids(plan: dict[str, Any]) -> list[str]:
    ids = {k.split(".")[0] for k in {**plan.get("params", {}), **plan.get("new_params", {})} if "." in k}
    ids |= {r["id"] for r in plan.get("rules") or []} | {str(r["id"]) for r in plan.get("new_rules") or []}
    if "approval_limit" in {**plan.get("params", {}), **plan.get("new_params", {})}:
        ids.add("approval_limit")
    return sorted(ids)


CHANGE_CASES_NOTE = """THIS IS A CHANGE ORDER. The client changed its rules (THE CHANGE, below), from {at}. Requests
opened from then follow the NEW rules (policy {version}); requests opened before keep the old ones. Write cases for
the changed rules with "at" AFTER {at} (and records whose dates fit), including each new number at its edges, and
one case per changed rule with "at" just BEFORE {at} that still follows the OLD rule.
# THE CHANGE
{change}"""
