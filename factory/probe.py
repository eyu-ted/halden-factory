"""Probe: learn the client's data shapes from the practice copy before anything is built. Works for any client.

The builder and the examiner both need real examples to write against (on Halden the response shapes were mapped
by hand). The world gives the factory token a practice copy of the client's systems for exactly this.

1. sort   Every world tool is control (view, ask_person, mark_build_complete, report_change_live,
          practice_reset), read, or write; a write is money, message, status, approval or other. Code, no model.
2. read   Each read tool is called with ids we can find: seeds in the brief, the request, the tool descriptions,
          the documents and the people's answers, then the ids earlier answers hold (a ticket names its order,
          an order its customer and lines), then neighbours of ids seen (TK-131 -> TK-130, TK-132) for more
          examples. Up to SAMPLES_PER_TOOL samples per tool. A tool we find no id for is called once with an id
          that cannot exist, which records what "not found" looks like.
3. write  Off by default: a refund or an approval request on the practice copy sends a webhook to our harness
          (the tool descriptions say so). With writes=True, each write tool whose arguments we can fill is
          called once with a probe idempotency key, and practice_reset restores the copy afterwards.
4. save   fixtures/<tool>.json (samples, errors, the merged shape), fixtures/tools.json, fixtures/PROBE.md.
          Secrets are hidden (logs.redact). Reading costs no questions and changes nothing.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Awaitable, Callable

from factory import logs
from factory.toolargs import ToolArgError
from chassis.engine import world_response  # noqa: E402
from factory.world import WorldError

Call = Callable[[str, dict[str, Any]], Awaitable[Any]]

SAMPLES_PER_TOOL = 3
MAX_CALLS = 80
UNKNOWN_ID = "probe-unknown-0"
PROBE_TEXT = "Factory probe on the practice copy. Please ignore."

CONTROL = re.compile(r"^(view|ask_person|mark_build_complete|report_change_live|practice_reset)$"
                     r"|practice_|build_complete|change_live|^ask_")
WRITE_VERB = re.compile(r"(^|_)(create|add|post|send|reply|note|set|update|delete|remove|cancel|close|assign|escalate|"
                        r"refund|credit|charge|pay|payout|issue|label|exchange|replace|replacement|request|approve|"
                        r"reject|merge|tag|notify|submit|book|reserve|transfer|void|adjust|grant|reopen|resolve)(_|$)")
READ_VERB = re.compile(r"(^|_)(get|find|list|search|read|lookup|fetch|show|query|count|check|history|info|details)(_|$)")
APPROVAL = re.compile(r"approv", re.I)
MONEY = re.compile(r"refund|credit|charge|pay|payout|invoice|voucher|discount|compensat|reimburs|label|exchange|"
                   r"replace", re.I)
STATUS = re.compile(r"status|close|assign|escalat|resolve|reopen|tag|priority|merge|state", re.I)
MESSAGE = re.compile(r"reply|post|send|email|message|note|notify|sms|comment|chat", re.I)
ID_TOKEN = re.compile(r"\b(?=[A-Za-z0-9_-]*\d)[A-Za-z]{1,10}[-_][A-Za-z0-9_-]{1,20}\b")
EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
ID_KEY = re.compile(r"^[A-Za-z]{0,6}[-_]?\d{1,8}$")  # keys of an id map: {"L1": {...}, "L2": {...}}
TEXT_PARAM = re.compile(r"text|reason|subject|note|summary|message|body|comment|title", re.I)


# -- 1. sort ------------------------------------------------------------------------------------------

def props_of(tool: dict[str, Any]) -> dict[str, Any]:
    return ((tool.get("inputSchema") or {}).get("properties") or {})


def required_of(tool: dict[str, Any]) -> list[str]:
    return [r for r in (tool.get("inputSchema") or {}).get("required") or [] if r in props_of(tool)]


def classify(tool: dict[str, Any]) -> tuple[str, str | None]:
    """(kind, write_kind): kind is control, read or write; write_kind is money, message, status, approval, other."""
    name = tool.get("name", "")
    if CONTROL.search(name):
        return "control", None
    props = props_of(tool)
    write = "idempotency_key" in props or (bool(WRITE_VERB.search(name)) and not READ_VERB.search(name))
    if not write:
        return "read", None
    if APPROVAL.search(name):
        return "write", "approval"
    if MONEY.search(name) or any(re.search(r"amount|price|cents", p, re.I) for p in props):
        return "write", "money"
    if STATUS.search(name):
        return "write", "status"
    if MESSAGE.search(name):
        return "write", "message"
    return "write", "other"


# -- 2. ids ---------------------------------------------------------------------------------------------

def entity(name: str) -> str:
    """The thing a field or parameter names: ticket_id -> ticket, lines -> line, customerId -> customer."""
    n = re.sub(r"([a-z])([A-Z])", r"\1_\2", str(name)).lower()
    n = re.sub(r"(_ids?|ids?)$", "", n).strip("_") or n
    if n.endswith(("ss", "us", "is")):
        return n
    if n.endswith("ies"):
        return n[:-3] + "y"
    if n.endswith("s") and not n.endswith("ss") and len(n) > 3:
        return n[:-1]
    return n


class Pools:
    """Ids and values seen so far, by the thing they name, in the order seen. Guesses come after real ones."""

    def __init__(self) -> None:
        self.by: dict[str, list[str]] = {}
        self.guess: dict[str, list[str]] = {}
        self.seeds: list[str] = []

    def add(self, what: str, value: Any) -> None:
        if isinstance(value, bool) or not isinstance(value, (str, int)) or str(value).strip() in ("", UNKNOWN_ID):
            return
        v = str(value)
        lst = self.by.setdefault(what, [])
        if v not in lst:
            lst.append(v)

    def add_seeds(self, text: str) -> None:
        for v in ID_TOKEN.findall(text) + EMAIL.findall(text):
            if v not in self.seeds:
                self.seeds.append(v)

    def neighbours(self) -> None:
        """TK-131 -> TK-130 and TK-132: more examples of the same kind of thing."""
        for what, values in self.by.items():
            g = self.guess.setdefault(what, [])
            for v in values[:3]:
                m = re.match(r"^(.*?)(\d+)$", v)
                if m and len(v) < 40:
                    head, num = m.group(1), m.group(2)
                    for n in (int(num) - 1, int(num) + 1):
                        if n >= 0:
                            cand = f"{head}{str(n).zfill(len(num))}"
                            if cand not in values and cand not in g:
                                g.append(cand)

    def values_for(self, param: str, hint: str = "") -> list[str]:
        """Real values for a parameter first, then guesses, then seeds that look like the same kind of id."""
        what = entity(param)
        out = list(self.by.get(what, []))
        if not out:  # a free-text parameter like "query": use the pools its description names
            for other, vals in self.by.items():
                if other != what and re.search(rf"\b{re.escape(other)}", hint, re.I):
                    out += vals[:3]
        out += self.guess.get(what, [])
        prefixes = {re.match(r"^[A-Za-z]+", v).group(0).lower() for v in self.by.get(what, [])
                    if re.match(r"^[A-Za-z]+", v)}
        seeds = sorted(self.seeds, key=lambda s: (s.split("-")[0].split("_")[0].lower() not in prefixes))
        return list(dict.fromkeys(out + seeds))


def harvest(value: Any, pools: Pools, params: set[str], parent: str = "") -> None:
    """Collect every id and every value of a field that some tool takes as a parameter."""
    if isinstance(value, dict):
        if id_map(value):
            for k in value:
                pools.add(entity(parent), k)
        for k, v in value.items():
            if isinstance(v, (str, int)) and not isinstance(v, bool):
                if isinstance(v, str) and (len(v) > 80 or TEXT_PARAM.search(k)):
                    continue  # free text is not an id
                if k == "id" and parent:
                    pools.add(entity(parent), v)
                elif re.search(r"(_id|Id)$", k) or k in params:
                    pools.add(entity(k), v)
                elif "email" in k.lower() and isinstance(v, str) and EMAIL.fullmatch(v):
                    pools.add("email", v)
            elif isinstance(v, list) and re.search(r"(_ids|Ids)$", k):
                for x in v:
                    pools.add(entity(k), x)
            harvest(v, pools, params, k)
    elif isinstance(value, list):
        for x in value:
            harvest(x, pools, params, parent)


def plain_value(name: str, prop: dict[str, Any]) -> Any:
    """A value for a parameter that is not an id: its default, its first allowed value, or a safe small one."""
    if "default" in prop and prop["default"] is not None:
        return prop["default"]
    if prop.get("enum"):
        return prop["enum"][0]
    t = prop.get("type")
    if t == "integer" or t == "number":
        if "day" in name.lower():
            return 90
        return max(1, int(prop.get("minimum") or 1))
    if t == "boolean":
        return False
    return None


def candidate_args(tool: dict[str, Any], pools: Pools, limit: int = 4) -> tuple[list[dict[str, Any]], list[str]]:
    """Argument sets to try for a read tool, best first, and the parameters we found nothing for."""
    props, options, missing = props_of(tool), {}, []
    for p in required_of(tool):
        prop = props[p] if isinstance(props[p], dict) else {}
        plain = plain_value(p, prop)
        if plain is not None:
            options[p] = [plain]
            continue
        vals = pools.values_for(p, f"{tool.get('description', '')} {prop.get('description', '')}")
        if not vals:
            missing.append(p)
        options[p] = vals[:limit]
    if missing:
        return [], missing
    if not options:
        return [{}], []
    n = max(len(v) for v in options.values())
    return [{p: v[min(i, len(v) - 1)] for p, v in options.items()} for i in range(min(n, limit))], []


# -- shapes -----------------------------------------------------------------------------------------------

def id_map(value: Any) -> bool:
    """{"L1": {...}, "SHIP": {...}}: a map from ids to records (every key looks like an id, or every record
    holds its own key as a value)."""
    if not (isinstance(value, dict) and value and all(isinstance(v, dict) for v in value.values())):
        return False
    return all(ID_KEY.match(str(k)) for k in value) or all(k in map(str, v.values()) for k, v in value.items())


def shape(value: Any) -> Any:
    """The types of a response, keeping its keys: {"order": {"id": "str", "lines": {"<id>": {...}}}}."""
    if isinstance(value, dict):
        if id_map(value):
            merged: Any = None
            for v in value.values():
                merged = merge(merged, shape(v))
            return {"<id>": merged}
        return {k: shape(v) for k, v in value.items()}
    if isinstance(value, list):
        merged = None
        for v in value:
            merged = merge(merged, shape(v))
        return [merged] if merged is not None else []
    return {bool: "bool", int: "int", float: "float", str: "str", type(None): "null"}.get(type(value), "any")


def merge(a: Any, b: Any) -> Any:
    """One shape for two samples: keys from both, types joined ("str|null")."""
    if a is None:
        return b
    if b is None:  # no information (an empty list), not the type "null"
        return a
    if isinstance(a, dict) and isinstance(b, dict):
        return {k: merge(a.get(k), b.get(k)) if k in a and k in b else (a.get(k) if k in a else b.get(k))
                for k in list(a) + [k for k in b if k not in a]}
    if isinstance(a, list) and isinstance(b, list):
        return [merge(a[0] if a else None, b[0] if b else None)] if (a or b) else []
    if isinstance(a, str) and isinstance(b, str):
        return a if a == b else "|".join(sorted(set(a.split("|")) | set(b.split("|"))))
    return a if a == b else "any"


# -- the probe --------------------------------------------------------------------------------------------

def _key(tool: str, args: dict[str, Any]) -> str:
    return tool + json.dumps(args, sort_keys=True, default=str)


async def run_probe(call: Call, tools: list[dict[str, Any]], *, seed_text: str = "", hints: dict[str, str] | None = None,
                    writes: bool = False, out_dir: Path | None = None, log: Path | None = None,
                    max_calls: int = MAX_CALLS) -> dict[str, Any]:
    """Probe the practice copy. `call(name, args)` calls one world tool with the factory token and raises
    WorldError when the world refuses. Returns the summary also saved in fixtures/tools.json."""
    hints = hints or {}
    kinds = {t["name"]: classify(t) for t in tools}
    params = {p for t in tools for p in props_of(t)}
    pools = Pools()
    pools.add_seeds(seed_text + " " + " ".join(t.get("description") or "" for t in tools))
    for k, v in hints.items():
        pools.add(entity(k), v)
    reads = sorted((t for t in tools if kinds[t["name"]][0] == "read"), key=lambda t: len(required_of(t)))
    samples: dict[str, list[dict[str, Any]]] = {t["name"]: [] for t in tools}
    errors: dict[str, list[dict[str, Any]]] = {t["name"]: [] for t in tools}
    tried: set[str] = set()
    calls = 0

    async def attempt(tool: dict[str, Any], args: dict[str, Any]) -> bool:
        nonlocal calls
        calls += 1
        name = tool["name"]
        try:
            resp = await call(name, args)
        except (WorldError, ToolArgError) as exc:
            if len(errors[name]) < 2:
                errors[name].append({"args": args, "error": str(exc)[:500],
                                     "data": logs.redact(getattr(exc, "data", None))})
            return False
        sample = {"args": args, "response": logs.redact(world_response(resp))}  # what ctx.call hands the product
        if UNKNOWN_ID in json.dumps(args, default=str):
            sample["unknown_id"] = True  # what the tool answers for an id that does not exist
        samples[name].append(sample)
        harvest(resp, pools, params)
        return True

    near = False
    for round_no in range(6):  # ids one answer gives feed the next round
        progress = False
        if round_no == 2 and not near:
            pools.neighbours()
            near = True
        for tool in reads:
            name = tool["name"]
            if len(samples[name]) >= SAMPLES_PER_TOOL:
                continue
            arg_sets, _ = candidate_args(tool, pools)
            for args in arg_sets:
                if calls >= max_calls or len(samples[name]) >= SAMPLES_PER_TOOL:
                    break
                if _key(name, args) in tried:
                    continue
                tried.add(_key(name, args))
                progress |= await attempt(tool, args)
        if calls >= max_calls:
            break
        if not progress:
            if near or not pools.by:
                break
            pools.neighbours()
            near = True

    for tool in reads:  # nothing found: what does "not found" look like?
        name = tool["name"]
        if samples[name] or errors[name] or calls >= max_calls:
            continue
        args = {}
        for p in required_of(tool):
            prop = props_of(tool)[p] if isinstance(props_of(tool)[p], dict) else {}
            plain = plain_value(p, prop)
            args[p] = plain if plain is not None else UNKNOWN_ID
        if _key(name, args) not in tried:
            tried.add(_key(name, args))
            await attempt(tool, args)

    wrote = 0
    if writes:
        for tool in tools:
            name = tool["name"]
            if kinds[name][0] != "write" or calls >= max_calls:
                continue
            args, missing = {}, []
            for p in required_of(tool):
                prop = props_of(tool)[p] if isinstance(props_of(tool)[p], dict) else {}
                if p == "idempotency_key":
                    args[p] = f"probe:{name}:1"
                elif TEXT_PARAM.search(p) and prop.get("type", "string") == "string" and not prop.get("enum"):
                    args[p] = PROBE_TEXT
                elif re.search(r"amount|price|cents", p, re.I):
                    args[p] = max(1, int(prop.get("minimum") or 1))
                elif plain_value(p, prop) is not None:
                    args[p] = plain_value(p, prop)
                else:
                    vals = pools.by.get(entity(p)) or []
                    if vals:
                        args[p] = vals[0]
                    else:
                        missing.append(p)
            if missing:
                errors[name].append({"skipped": True, "why": f"no value for {missing}"})
                continue
            wrote += await attempt(tool, args)
        reset = next((t["name"] for t in tools if t["name"] == "practice_reset"), None)
        if wrote and reset:
            try:
                await call(reset, {})
            except (WorldError, ToolArgError) as exc:
                errors.setdefault(reset, []).append({"args": {}, "error": str(exc)[:300]})

    summary = {
        "tools": [{"name": t["name"], "kind": kinds[t["name"]][0], "write_kind": kinds[t["name"]][1],
                   "required": required_of(t), "samples": len(samples[t["name"]]),
                   "errors": len([e for e in errors[t["name"]] if not e.get("skipped")])} for t in tools],
        "reads_sampled": sorted(t["name"] for t in reads if samples[t["name"]]),
        "reads_without_sample": sorted(t["name"] for t in reads if not samples[t["name"]]),
        "writes_probed": wrote, "calls": calls, "seeds": pools.seeds[:20],
        "ids_seen": {k: v[:10] for k, v in pools.by.items()},
    }
    if log is not None:
        logs.append(log, {"event": "probe", **{k: summary[k] for k in ("reads_sampled", "reads_without_sample",
                                                                        "writes_probed", "calls")}})
    if out_dir is not None:
        save(out_dir, tools, kinds, samples, errors, summary)
    return summary


def save(out_dir: Path, tools: list[dict[str, Any]], kinds: dict[str, tuple[str, str | None]],
         samples: dict[str, list[dict[str, Any]]], errors: dict[str, list[dict[str, Any]]],
         summary: dict[str, Any]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for t in tools:
        name = t["name"]
        if kinds[name][0] == "control" or not (samples[name] or errors[name]):
            continue
        merged: Any = None
        for s in samples[name]:
            merged = merge(merged, shape(s["response"]))
        (out_dir / f"{name}.json").write_text(json.dumps({
            "tool": name, "kind": kinds[name][0], "write_kind": kinds[name][1],
            "description": t.get("description", ""), "input_schema": t.get("inputSchema"),
            "shape": merged, "samples": samples[name], "errors": errors[name]},
            indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    (out_dir / "tools.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False, default=str),
                                         encoding="utf-8")
    lines = ["# What the client's systems answer (probed on the practice copy)", "",
             "Written by the factory before building. Code and tests are written against these real examples.", "",
             "| Tool | Kind | Needs | Samples | Errors | Shape |", "|---|---|---|---|---|---|"]
    for t in summary["tools"]:
        if t["kind"] == "control":
            continue
        kind = t["kind"] + (f" ({t['write_kind']})" if t["write_kind"] else "")
        merged = None
        for s in samples[t["name"]]:
            merged = merge(merged, shape(s["response"]))
        short = json.dumps(merged, ensure_ascii=False)[:160] if merged is not None else ""
        lines.append(f"| {t['name']} | {kind} | {', '.join(t['required'])} | {t['samples']} | {t['errors']} | "
                     f"`{short}` |")
    lines += ["", f"- calls: {summary['calls']}; writes probed: {summary['writes_probed']}",
              f"- read tools with no sample: {', '.join(summary['reads_without_sample']) or 'none'}"]
    (out_dir / "PROBE.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
