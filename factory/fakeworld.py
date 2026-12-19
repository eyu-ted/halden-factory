"""The examiner's general fake world. It is built from the world's own tool list and each case's data, and
replaces a fake world written by hand for one client.

- **Reads** answer with the case's records, in the world's own envelope
  (`{"status": "ok", "replayed": false, "response": ..., "tool": ...}`), matched by arguments. A read the case
  did not set answers "not found" the way the probe saw the world answer it.
- **Writes** are recorded and answered `{"ok": true, "<noun>_id": ...}`. The same `idempotency_key` gets the
  first answer back (`replayed: true`) and changes nothing.
- **A case can make a write refuse** (for example `out_of_stock`). The refusal comes inside an ok answer, as the
  real world sends it.
- **Money** means the write tools that take an amount. The schema gives their units (minor units mean cents).
  `money_left` caps what may still be paid for a match of arguments. A write above it is refused
  (`exceeds_remaining`) and recorded as a violation.
- **Faults:**
  - `down = N`: the next N calls fail at the transport (503).
  - `outage = {tool: n}`: n "unavailable" answers inside an ok envelope.

Nothing here knows a client. The examiner's cases bring the data.
"""

from __future__ import annotations

import copy
import json
import re
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from chassis import world as chassis_world

APPROVE_WORDS = {"approved", "approve", "yes", "accepted", "granted", "ok"}
D = Decimal


def cents(x: Decimal) -> Decimal:
    return x.quantize(D("0.01"), rounding=ROUND_HALF_UP)


def tool_list(tools: Any) -> list[dict[str, Any]]:
    if isinstance(tools, dict):
        tools = tools.get("tools", tools)
    if isinstance(tools, dict):
        return [{"name": k, **v} for k, v in tools.items()]
    return [t for t in tools or [] if isinstance(t, dict) and t.get("name")]


def props_of(tool: dict[str, Any] | None) -> dict[str, Any]:
    return ((tool or {}).get("inputSchema") or (tool or {}).get("input_schema") or {}).get("properties") or {}


def amount_key(tool: dict[str, Any] | None) -> str | None:
    props = props_of(tool)
    for k in props:
        if k.lower() in ("amount", "amount_cents", "amount_minor", "value", "sum", "total"):
            return k
    return next((k for k in props if "amount" in k.lower()), None)


def in_cents(tool: dict[str, Any] | None, key: str | None) -> bool:
    """An integer amount is in cents unless its description says dollars (the chassis's rule too)."""
    if not key:
        return False
    p = props_of(tool).get(key) or {}
    desc = f"{p.get('description', '')} {(tool or {}).get('description', '')}".lower()
    if re.search(r"\b(minor unit|cent|pence|penny)", desc):
        return True
    if re.search(r"\bdollars?\b|\bmajor unit", desc):
        return False
    return p.get("type") == "integer" or "_cents" in key or "_minor" in key


def dollars_of(tool: dict[str, Any] | None, value: Any) -> Decimal | None:
    key = amount_key(tool)
    if value is None or key is None:
        return None
    try:
        v = D(str(value))
    except Exception:  # noqa: BLE001
        return None
    return cents(v / 100) if in_cents(tool, key) else cents(v)


def noun_of(tool_name: str) -> str:
    parts = [p for p in re.split(r"[_.\-]+", tool_name.lower()) if p]
    return parts[-1] if parts else "item"


def same(a: Any, b: Any) -> bool:
    """Argument values compare as text, case and surrounding spaces ignored (ids sent as numbers still match)."""
    if isinstance(a, dict) and isinstance(b, dict):
        return all(k in b and same(v, b[k]) for k, v in a.items())
    if isinstance(a, bool) or isinstance(b, bool):
        return str(a).lower() == str(b).lower()
    try:
        return D(str(a)) == D(str(b))
    except Exception:  # noqa: BLE001
        return str(a).strip().lower() == str(b).strip().lower()


def args_match(want: dict[str, Any] | None, got: dict[str, Any]) -> bool:
    return all(k in got and same(v, got[k]) for k, v in (want or {}).items())


class CaseWorld:
    """One case's world. `roles` names the tools by role (money, approval, status, reply, note)."""

    def __init__(self, tools: Any, *, reads: list[dict[str, Any]] | None = None, refuse: list[dict[str, Any]] | None = None,
                 money_tools: set[str] | None = None, roles: dict[str, str] | None = None,
                 money_left: list[dict[str, Any]] | None = None, not_found: Any = None,
                 envelope: bool = True, read_kinds: dict[str, str] | None = None, world_module: Any = None) -> None:
        # the product's own copy of chassis/world.py: its engine catches only its own WorldError class
        self.wm = world_module or chassis_world
        self.tools = {t["name"]: t for t in tool_list(tools)}
        self.reads_data = [dict(r) for r in reads or []]
        self.refusals = [dict(r) for r in refuse or []]
        self.roles = dict(roles or {})
        approval = self.roles.get("approval")
        self.money_tools = set(money_tools if money_tools is not None else
                               {n for n, t in self.tools.items() if amount_key(t) and n != approval
                                and not self.is_read(n)}) - {approval}
        from factory.cases import money_expr  # "left" may be arithmetic in dollars, like an expected amount
        self.left = [{"match": dict(m.get("match") or {}), "left": money_expr(str(m["left"]))} for m in money_left or []]
        self.not_found = not_found
        self.envelope = envelope
        self.read_kinds = read_kinds or {}
        self.calls: list[dict[str, Any]] = []   # every call the app made, in order (faults included)
        self.writes: list[dict[str, Any]] = []  # writes that took effect (a replayed key is not a new write)
        self.timeline: list[dict[str, Any]] = []  # deliveries and effective writes, in order
        self.violations: list[str] = []
        self.keys: dict[str, Any] = {}
        self.down = 0
        self.outage: dict[str, int] = {}
        self.counter = 0

    # -- what a tool is ---------------------------------------------------------------------------------
    def is_read(self, name: str) -> bool:
        if name in self.read_kinds:
            return self.read_kinds[name] == "read"
        from chassis.testing import is_read
        return is_read(name, self.tools.get(name))

    def amount(self, name: str, args: dict[str, Any]) -> Decimal | None:
        t = self.tools.get(name)
        key = amount_key(t)
        return dollars_of(t, args.get(key)) if key else None

    # -- the envelope -------------------------------------------------------------------------------------
    def wrap(self, name: str, response: Any, status: str = "ok", replayed: bool = False) -> Any:
        if not self.envelope:
            return response if status == "ok" else {"status": status, "response": response}
        return {"status": status, "replayed": replayed, "response": response, "tool": name}

    def refusal(self, name: str, code: str, **more: Any) -> Any:
        return self.wrap(name, {"error": code, **more}, status="error")

    # -- deliveries are part of the timeline (for the approval invariant) ----------------------------------
    def delivered(self, kind: str, payload: dict[str, Any]) -> None:
        self.timeline.append({"type": "delivery", "kind": kind, "payload": dict(payload)})

    # -- the call -----------------------------------------------------------------------------------------
    async def call(self, name: str, args: dict[str, Any] | None = None, *, retry: bool = True) -> Any:
        args = dict(args or {})
        self.calls.append({"tool": name, "args": args})
        if self.down > 0:
            self.down -= 1
            raise self.wm.WorldError(f"{name}: HTTP 503", retryable=True)
        if self.outage.get(name, 0) > 0:
            self.outage[name] -= 1
            return self._seen(name, self.wrap(name, {"error": "service_unavailable", "status": 503},
                                              status="unavailable"))
        if name not in self.tools and self.tools:
            raise self.wm.WorldError(f"unknown tool {name}")
        if self.is_read(name):
            return self._seen(name, self._read(name, args))
        key = args.get("idempotency_key")
        if key and key in self.keys:
            first = self.keys[key]
            again = dict(first) if isinstance(first, dict) else first
            if isinstance(again, dict) and "replayed" in again:
                again["replayed"] = True
            return self._seen(name, again)
        out = self._write(name, args)
        if key:
            self.keys[key] = out
        return self._seen(name, out)

    def _seen(self, name: str, out: Any) -> Any:
        """What the app's world client hands back: a failure inside an ok envelope is raised."""
        failure = self.wm.inner_failure(out)
        if failure is not None:
            retryable, details = failure
            raise self.wm.WorldError(f"{name}: {json.dumps(details, default=str)[:500]}", retryable=retryable, data=details)
        return out

    def _read(self, name: str, args: dict[str, Any]) -> Any:
        rows = [r for r in self.reads_data if r.get("tool") == name and args_match(r.get("args"), args)]
        if not rows:
            if self.not_found is not None:
                return copy.deepcopy(self.not_found)
            return self.refusal(name, "not_found", message=f"{name}: no record for {json.dumps(args)[:200]}")
        row = max(rows, key=lambda r: len(r.get("args") or {}))
        if row.get("error"):
            return self.refusal(name, str(row["error"]))
        return self.wrap(name, copy.deepcopy(row.get("response")))

    def _write(self, name: str, args: dict[str, Any]) -> Any:
        for r in self.refusals:
            if r.get("tool") == name and args_match(r.get("args"), args):
                if r.get("times") is not None:
                    if int(r["times"]) <= 0:
                        continue
                    r["times"] = int(r["times"]) - 1
                return self.refusal(name, str(r.get("error") or "refused"))
        amount = self.amount(name, args) if name in self.money_tools else None
        if amount is not None:
            if amount <= 0:
                self.violations.append(f"money: {name} for {amount} (zero or negative)")
            for cap in self.left:
                if args_match(cap["match"], args):
                    if amount > cap["left"]:
                        self.violations.append(f"money: {name} {amount} is above what is left to pay ({cap['left']})")
                        return self.refusal(name, "exceeds_remaining", remaining=str(cap["left"]))
                    cap["left"] -= amount
        self.counter += 1
        noun = noun_of(name)
        rec = {"tool": name, "args": args, "amount": amount, "n": self.counter}
        self.writes.append(rec)
        self.timeline.append({"type": "write", **rec})
        response: dict[str, Any] = {"ok": True, f"{noun}_id": f"{noun[:2]}_{self.counter}"}
        if name == self.roles.get("approval"):
            response.update({"approval_id": f"ap_{self.counter}", "status": "pending"})
        return self.wrap(name, response)

    # -- what happened ------------------------------------------------------------------------------------
    def money(self) -> list[dict[str, Any]]:
        return [w for w in self.writes if w["tool"] in self.money_tools]

    def money_total(self) -> Decimal:
        return sum((w["amount"] or D(0) for w in self.money()), D(0))

    def approvals(self) -> list[dict[str, Any]]:
        tool = self.roles.get("approval")
        return [w for w in self.writes if tool and w["tool"] == tool]

    def last_approval_id(self) -> str | None:
        ap = self.approvals()
        return f"ap_{ap[-1]['n']}" if ap else None

    def final_status(self) -> str | None:
        tool = self.roles.get("status")
        got = [w for w in self.writes if tool and w["tool"] == tool]
        if not got:
            return None
        args = got[-1]["args"]
        return str(args.get("status") or next((v for k, v in args.items() if k != "idempotency_key"
                                               and isinstance(v, str) and k not in ("ticket_id",)), ""))

    def approved_before(self, index: int) -> tuple[bool, Decimal | None]:
        """Was an approval asked AND an approved decision delivered before timeline entry `index`?"""
        asked, amount, decided = False, None, False
        tool = self.roles.get("approval")
        for e in self.timeline[:index]:
            if e["type"] == "write" and e["tool"] == tool:
                asked = True
                a = self.tools.get(tool)
                amount = dollars_of(a, e["args"].get(amount_key(a) or "amount")) if a else None
            if e["type"] == "delivery" and "approv" in e["kind"]:
                p = e["payload"]
                word = str(p.get("decision") or p.get("status") or p.get("outcome") or "").lower()
                if word in APPROVE_WORDS or p.get("approved") is True:
                    decided = True
        return asked and decided, amount
