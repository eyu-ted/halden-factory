"""Check cases as data: what the examiner writes and the gate runs. Harness code; it knows no client.

A case starts from the **base world**: one real answer per read tool, taken from the probe's fixtures. Ids follow
from one answer to the next (ticket -> order -> customer). The case changes only what its rule needs:

    {"id": "R1-edge", "rules": ["R1"], "title": "...", "why": "the arithmetic in words",
     "at": "2026-12-14T09:00:00-05:00",                       # the delivery's virtual now
     "set": [{"tool": "orders_get", "path": "order.lines.L1.paid", "value": "{cents:180.00}"}],
     "add": [{"tool": "orders_find", "args": {"query": "a@b.c"}, "response": {"order_ids": []}}],
     "remove": ["orders_get"],                                # base records the case must not have
     "refuse": [{"tool": "items_replace", "error": "out_of_stock"}],
     "deliveries": [{"kind": "ticket.created", "payload": {"ticket_id": "T-1"}},
                    {"kind": "approval.decided", "payload": {"approval_id": "{approval_id}", "status": "approved"}}],
     "money_left": [{"match": {"order_id": "O-1", "line_id": "L1"}, "left": "180.00"}],
     "expect": {"money": [{"tool": "payments_refund", "match": {"line_id": "L1"}, "amount": "180.00 - 8.00"}],
                "approval": "412.00" | null, "status": "solved" | null,
                "calls": ["items_replace"], "no_calls": ["payments_credit"]}}

Helpers inside string values:
- `{at}` is the case's time, and `{at-2h}` / `{at+30m}` shift it.
- `{date-13}` is 13 days before the case's date, in the case's time zone.
- `{cents:180.00}` is 18000 (an integer, for fields in minor units).
- `{approval_id}` is the id the world gave the app's last approval request.

Amounts are arithmetic on dollars (`"120 * 60 / 140 - 8"`). The harness computes them to the cent, so a model's
arithmetic slip cannot hide in a number.
"""

from __future__ import annotations

import ast
import copy
import json
import operator
import re
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from factory.fakeworld import args_match, props_of, tool_list

D = Decimal
HELPER = re.compile(r"\{(at|date|cents|approval_id)([^{}]*)\}")


def cents(x: Decimal) -> Decimal:
    return x.quantize(D("0.01"), rounding=ROUND_HALF_UP)


# -- arithmetic ------------------------------------------------------------------------------------------
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}


def money_expr(expr: Any) -> Decimal:
    """A dollar amount from arithmetic such as "120 * 60 / 140 - 8" or "100 * (1 - 15%) - 8", to the cent."""
    if isinstance(expr, bool):
        raise ValueError("an amount cannot be true/false")
    if isinstance(expr, (int, float, Decimal)):
        return cents(D(str(expr)))
    text = str(expr).replace("$", "").replace("×", "*").replace("÷", "/").strip()
    text = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text)  # 1,250.50 -> 1250.50 (not the comma in round(x, 2))
    text = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"(\1/100)", text)
    if not text:
        raise ValueError("empty amount")

    def ev(n: ast.AST) -> Decimal:
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
            return D(str(n.value))
        if isinstance(n, ast.BinOp) and type(n.op) in OPS:
            return OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            v = ev(n.operand)
            return -v if isinstance(n.op, ast.USub) else v
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("min", "max", "round"):
            vals = [ev(a) for a in n.args]
            if n.func.id == "round":
                places = int(vals[1]) if len(vals) > 1 else 0
                return vals[0].quantize(D(1).scaleb(-places), rounding=ROUND_HALF_UP)
            return min(vals) if n.func.id == "min" else max(vals)
        raise ValueError(f"not plain arithmetic: {ast.dump(n)[:80]}")

    return cents(ev(ast.parse(text, mode="eval")))


# -- helpers in values -------------------------------------------------------------------------------------
def parse_at(at: Any) -> datetime:
    t = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError(f"'at' needs a time zone offset: {at}")
    return t


def _shift(at: datetime, rest: str) -> datetime:
    m = re.fullmatch(r"\s*([+-])\s*(\d+)\s*([dhm])\s*", rest)
    if not m:
        raise ValueError(f"bad time shift {rest!r}")
    n = int(m.group(2)) * (1 if m.group(1) == "+" else -1)
    return at + {"d": timedelta(days=n), "h": timedelta(hours=n), "m": timedelta(minutes=n)}[m.group(3)]


def _helper(name: str, rest: str, at: datetime, approval_id: str | None) -> Any:
    if name == "at":
        return (at if not rest.strip() else _shift(at, rest)).isoformat()
    if name == "date":
        if not rest.strip():
            return at.date().isoformat()
        m = re.fullmatch(r"\s*([+-])\s*(\d+)\s*d?\s*", rest)
        if not m:
            raise ValueError(f"bad date shift {rest!r}")
        n = int(m.group(2)) * (1 if m.group(1) == "+" else -1)
        return (at.date() + timedelta(days=n)).isoformat()
    if name == "cents":
        return int(money_expr(rest.lstrip(":")) * 100)
    if name == "approval_id":
        if approval_id is None:
            raise LookupError("the app asked for no approval, so there is no approval id to decide on")
        return approval_id
    raise ValueError(name)


def expand(value: Any, at: datetime, approval_id: str | None = None) -> Any:
    """Replace the helpers in a value (recursively). A string that is only a helper takes the helper's type."""
    if isinstance(value, dict):
        return {k: expand(v, at, approval_id) for k, v in value.items()}
    if isinstance(value, list):
        return [expand(v, at, approval_id) for v in value]
    if not isinstance(value, str) or "{" not in value:
        return value
    whole = HELPER.fullmatch(value.strip())
    if whole:
        return _helper(whole.group(1), whole.group(2), at, approval_id)
    return HELPER.sub(lambda m: str(_helper(m.group(1), m.group(2), at, approval_id)), value)


# -- paths -----------------------------------------------------------------------------------------------
def set_path(obj: Any, path: str, value: Any) -> None:
    parts = [p for p in str(path).replace("/", ".").split(".") if p != ""]
    if not parts:
        raise KeyError("empty path")
    cur = obj
    for i, p in enumerate(parts):
        last = i == len(parts) - 1
        if isinstance(cur, list):
            if not p.lstrip("-").isdigit() or int(p) >= len(cur):
                if last and p in ("+", "append"):
                    cur.append(value)
                    return
                raise KeyError(f"no item {p!r} in a list of {len(cur)} at {path!r}")
            if last:
                cur[int(p)] = value
                return
            cur = cur[int(p)]
        elif isinstance(cur, dict):
            if last:
                cur[p] = value
                return
            if p not in cur:
                # a dict keyed by id (lines.L1 ...) may get a new key only at the last step
                raise KeyError(f"no field {p!r} at {path!r} (fields: {list(cur)[:12]})")
            cur = cur[p]
        else:
            raise KeyError(f"{path!r} goes into a {type(cur).__name__}")


# -- the base world from the probe's fixtures ---------------------------------------------------------------
def inner_of(resp: Any) -> Any:
    """A response without the world's envelope ({"status", "response", ...} -> the response)."""
    if isinstance(resp, dict) and "response" in resp and "status" in resp and \
            set(resp) <= {"status", "response", "replayed", "tool", "ok", "error"}:
        return resp["response"]
    return resp


def load_fixtures(fixtures: Path | None) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if not fixtures or not Path(fixtures).is_dir():
        return out
    for p in sorted(Path(fixtures).glob("*.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("tool"):
            out[data["tool"]] = data
    return out


def enveloped(fixtures: dict[str, dict[str, Any]]) -> bool:
    """Does the world wrap its answers? From the samples; with no samples, assume it does (Sim Hours does)."""
    samples = [s["response"] for f in fixtures.values() for s in f.get("samples") or [] if "response" in s
               and not s.get("assumed")]  # assumed samples are written bare; they say nothing about the envelope
    if not samples:
        return True
    return any(inner_of(r) is not r for r in samples)


def not_found_of(fixtures: dict[str, dict[str, Any]]) -> Any:
    """What the world answers for an id it does not know, if the probe saw it."""
    for f in fixtures.values():
        for s in f.get("samples") or []:
            if s.get("unknown_id") and isinstance(s.get("response"), dict):
                return s["response"]
    return None


def base_world(fixtures: dict[str, dict[str, Any]], tools: Any, subject_arg: str | None = None) -> list[dict[str, Any]]:
    """One real answer per read tool, chosen so the ids agree: start from the subject's record, then prefer a
    sample whose arguments appear in what was already chosen."""
    reads = {n: f for n, f in fixtures.items() if f.get("kind", "read") == "read"}
    good = {n: [s for s in f.get("samples") or [] if "response" in s and not s.get("unknown_id")]
            for n, f in reads.items()}
    good = {n: s for n, s in good.items() if s}
    names = sorted(good, key=lambda n: (0 if subject_arg and subject_arg in props_of(_tool(tools, n)) else 1, n))
    chosen: list[dict[str, Any]] = []
    text = ""
    pending = list(names)
    for _ in range(len(names) + 1):
        progress = False
        for n in list(pending):
            samples = good[n]
            hit = next((s for s in samples if s.get("args") and all(str(v) in text for v in s["args"].values())), None)
            if hit is None and (not chosen or not samples[0].get("args")):
                hit = samples[0]
            if hit is None:
                continue
            resp = inner_of(hit["response"])
            chosen.append({"tool": n, "args": dict(hit.get("args") or {}), "response": copy.deepcopy(resp)})
            text += json.dumps(resp, default=str) + json.dumps(hit.get("args") or {})
            pending.remove(n)
            progress = True
        if not progress:
            break
    for n in pending:  # no sample agrees with the rest: take the first one anyway
        s = good[n][0]
        chosen.append({"tool": n, "args": dict(s.get("args") or {}), "response": copy.deepcopy(inner_of(s["response"]))})
    return chosen


def _tool(tools: Any, name: str) -> dict[str, Any] | None:
    return next((t for t in tool_list(tools) if t["name"] == name), None)


# -- a case's world -------------------------------------------------------------------------------------------
def case_reads(case: dict[str, Any], base: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The base records with the case's changes. Raises KeyError/ValueError on a change that does not apply."""
    at = parse_at(case["at"])
    removed = set(case.get("remove") or [])
    reads = [copy.deepcopy(r) for r in base if r["tool"] not in removed]
    for ch in case.get("set") or []:
        targets = [r for r in reads if r["tool"] == ch.get("tool")]
        if not targets:
            raise KeyError(f"set: no base record for {ch.get('tool')!r} (have {[r['tool'] for r in reads]})")
        value = expand(ch.get("value"), at)
        for r in targets:
            if str(ch.get("path", "")).startswith("args."):
                set_path(r["args"], ch["path"][5:], value)
            else:
                set_path(r["response"], ch.get("path", ""), value)
    align_request_time(reads, case, at)
    for add in case.get("add") or []:
        reads.append({"tool": add["tool"], "args": expand(add.get("args") or {}, at),
                      "response": expand(add.get("response"), at), **({"error": add["error"]} if add.get("error") else {})})
    return reads


REQUEST_TIME = re.compile(r"^(created|opened|submitted|requested|received)(_at|_on|_time|_date)?$", re.I)


def align_request_time(reads: list[dict[str, Any]], case: dict[str, Any], at: datetime) -> None:
    """A case's "at" is when the request was made, so the request's own record (the one read with the delivery's
    id, e.g. the ticket) says so too: its created/opened/submitted time becomes "at", unless the case sets that
    field itself. Without this, an examiner who moved only "at" to test day 31 left the ticket saying day 6, and
    the app (rightly reading the ticket) refunded under the day-30 rule (make-7)."""
    first = next((d.get("payload") or {} for d in case.get("deliveries") or [] if isinstance(d, dict)), {})
    ids = {(k, str(v)) for k, v in first.items() if isinstance(v, (str, int)) and str(v)}
    touched = {(ch.get("tool"), str(ch.get("path", "")).split(".")[-1]) for ch in case.get("set") or []}

    def walk(node: Any, tool: str) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                if isinstance(v, str) and REQUEST_TIME.match(str(k)) and (tool, k) not in touched:
                    try:
                        parse_at(v) if len(v) > 10 else date.fromisoformat(v)
                    except (ValueError, TypeError):
                        continue
                    node[k] = at.date().isoformat() if len(v) == 10 else at.isoformat()
                else:
                    walk(v, tool)
        elif isinstance(node, list):
            for x in node:
                walk(x, tool)

    for r in reads:
        if ids & {(k, str(v)) for k, v in (r.get("args") or {}).items()}:
            walk(r.get("response"), r["tool"])


def is_money_case(case: dict[str, Any]) -> bool:
    e = case.get("expect") or {}
    return bool(e.get("money")) or bool(e.get("approval"))


def subject_missing(case: dict[str, Any], reads: list[dict[str, Any]], tools: Any) -> str:
    """The request the case delivers must exist in its world. Rehearsal-4's D2 and D3 delivered ticket T-100 with no
    ticket record, so every app could only answer "ticket not found" and the case failed whatever the app did.
    The subject is the first id in the first delivery that a one-argument read tool looks up (a ticket, a booking);
    other ids (an order the case means to be missing) may stay absent."""
    deliveries = [d for d in case.get("deliveries") or [] if not str(d.get("kind", "")).startswith("schedule.")]
    payload = (deliveries[0].get("payload") if deliveries else None) or {}
    lookups: dict[str, str] = {}
    for t in tool_list(tools):
        sch = t.get("inputSchema") or t.get("input_schema") or {}
        req = list(sch.get("required") or [])
        if len(req) == 1 and "idempotency_key" not in (sch.get("properties") or {}):
            lookups.setdefault(req[0], t["name"])
    for key, value in payload.items():
        if key not in lookups or not isinstance(value, (str, int)) or str(value) == "" or "{" in str(value):
            continue
        tool = lookups[key]
        if any(r.get("tool") == tool and str((r.get("args") or {}).get(key)) == str(value) for r in reads):
            return ""
        return (f"the delivery names {key} {value!r} but the world has no {tool} record for it: add one (\"add\") "
                f"with the fields the rules need, or the app can only answer that it was not found")
    return ""


def check_case(case: dict[str, Any], *, tools: Any, base: list[dict[str, Any]], kinds: list[str],
               money_tools: set[str], roles: dict[str, str], status_words: list[str],
               rule_ids: list[str]) -> list[str]:
    """What is wrong with a case, in words (empty when it can run)."""
    names = {t["name"] for t in tool_list(tools)}
    problems: list[str] = []
    for f in ("id", "at", "deliveries", "expect"):
        if not case.get(f):
            problems.append(f"missing {f}")
    if problems:
        return problems
    rules = [r for r in case.get("rules") or [] if r in rule_ids]
    if not rules:
        problems.append(f"names no known rule ({case.get('rules')}; known {rule_ids})")
    try:
        parse_at(case["at"])
        missing = subject_missing(case, case_reads(case, base), tools)
        if missing:
            problems.append(missing)
    except (KeyError, ValueError, TypeError, LookupError) as exc:
        problems.append(f"setup: {exc}")
    for part in ("add", "refuse"):
        for x in case.get(part) or []:
            if x.get("tool") not in names:
                problems.append(f"{part}: unknown tool {x.get('tool')!r}")
    for d in case["deliveries"]:
        if kinds and d.get("kind") not in kinds and not str(d.get("kind", "")).startswith("schedule."):
            problems.append(f"delivery kind {d.get('kind')!r} is not one of {kinds}")
        if not isinstance(d.get("payload"), dict):
            problems.append("a delivery without a payload object")
    e = case["expect"]
    for cap in case.get("money_left") or []:
        try:
            left = money_expr(str(cap.get("left")))
        except (ValueError, SyntaxError, ArithmeticError, TypeError) as exc:
            problems.append(f"money_left {cap.get('left')!r}: {exc}")
            continue
        for m in e.get("money") or []:
            try:
                cm, mm = cap.get("match") or {}, m.get("match") or {}
                if mm and (args_match(cm, mm) or args_match(mm, cm)) and money_expr(m.get("amount")) > left:
                    problems.append(f"money_left {cap.get('left')!r} is below the payment the case expects "
                                    f"({m.get('amount')!r}): left is what may still be paid BEFORE this request")
            except (ValueError, SyntaxError, ArithmeticError, TypeError):
                pass
    for m in e.get("money") or []:
        if m.get("tool") not in money_tools:
            problems.append(f"expect.money: {m.get('tool')!r} is not a money tool ({sorted(money_tools)})")
        try:
            if money_expr(m.get("amount")) <= 0:
                problems.append(f"expect.money: amount {m.get('amount')!r} is not positive")
        except (ValueError, SyntaxError, ArithmeticError) as exc:
            problems.append(f"expect.money: amount {m.get('amount')!r}: {exc}")
    if e.get("approval") not in (None, "", False):
        if not roles.get("approval"):
            problems.append("expect.approval but the world has no approval tool")
        try:
            money_expr(e["approval"])
        except (ValueError, SyntaxError, ArithmeticError) as exc:
            problems.append(f"expect.approval {e['approval']!r}: {exc}")
    if e.get("status") and status_words and e["status"] not in status_words:
        problems.append(f"expect.status {e['status']!r} is not one of {status_words}")
    for t in list(e.get("calls") or []) + list(e.get("no_calls") or []):
        if t not in names:
            problems.append(f"expect: unknown tool {t!r}")
    if e.get("says") is not None and (not isinstance(e["says"], list) or not roles.get("reply")):
        problems.append("expect.says must be a list, and the world needs a reply tool")
    uses_id = "{approval_id}" in json.dumps(case["deliveries"])
    if uses_id and not e.get("approval"):
        problems.append("a decision on {approval_id} needs expect.approval (the amount asked)")
    return problems


def coverage(cases: list[dict[str, Any]], rule_ids: list[str]) -> dict[str, list[str]]:
    table = {r: [] for r in rule_ids}
    for c in cases:
        for r in c.get("rules") or []:
            if r in table:
                table[r].append(c["id"])
    return table
