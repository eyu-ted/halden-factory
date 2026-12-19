"""Assumed samples: one linked example world, written from the tool descriptions, when the probe read nothing real.

Why (rehearsal-4, Fri 18 Dec): Halden's brief, view and order name no ticket or order id, so the probe got only
"not found" answers and the gate's base world held one record. The builder guessed the shapes from the tool
descriptions; the examiner guessed them differently (lines as a list, a ticket without its wrapper, a ticket left
out altogether). 13 of 23 gate cases failed, and four repair rounds changed nothing, because the two guesses
disagreed rather than the rules. A real run on a new client starts the same way: nothing before the first
delivery names an id.

So, when a read tool has no real sample, one model call writes a small linked world from the descriptions (a
ticket that names an order, an order that names its customer, that customer's returns), and the samples go into
the same fixtures the builder and the examiner already read. Both now write against one assumption, and the
gate tests the rules. Every such sample says "assumed": true, PROBE.md says so in words, real samples always
win, and the app still reads answers through the chassis's tolerant helpers (unwrap, as_list, pick). The live
app's world_calls.jsonl hold the real shapes for the first change order.
"""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Any

from factory.probe import merge, shape

RECORDS = {"type": "object", "properties": {"records": {"type": "array", "items": {
    "type": "object", "properties": {"tool": {"type": "string"}, "args": {"type": "object"}, "response": {}},
    "required": ["tool", "args", "response"]}}}, "required": ["records"]}

SYSTEM = """We could not read a client's systems before building its software, so we need example answers to write
the code and its checks against. For each tool listed under NEEDED, write 2 records: the arguments, and the answer
that system would give. Rules:
- Follow each tool's description exactly: every field it names, under a plain snake_case name taken from its words.
  Money in the units the descriptions state (if any tool says "in cents", money fields are integer cents
  everywhere unless a description says otherwise).
- The records link up into ONE small world: an id one answer names is the argument of another tool's record (the
  ticket's order id is an order record's argument; its customer id is a customer record's argument).
- Give every field the client's rules (below) need to decide: dates the rules count from, flags they test, the
  amounts paid and already refunded, lists of lines or parts (each with its own id), counts.
- Dates near the reference date: ISO dates (2026-12-08) and date-times with an offset.
- The answer is the plain value the tool returns, with no status envelope. Where the REAL SAMPLES of other tools
  show a style (a wrapper key such as {"order": {...}}, field names, units), follow it.
- The FIRST record of every tool is the plain, ordinary case the rules settle on their own, with no person
  involved: inside every window and limit, below every count that sends a request to a person, no dispute, no
  safety issue, no special flag (final sale, gift), a clear message asking for the usual outcome. The checks are
  built on these first records, so they must not trip any exception (rehearsal-5: a first customer with 4 recent
  returns sent every check to a person).
- The SECOND record of a tool differs in one way the rules care about (one outside a limit, one flag set).
Answer JSON only: {"records": [{"tool": ..., "args": {...}, "response": ...}, ...]}."""


PER_ITEM = re.compile(r"\b(item|meal|line|product|part|dish|box item)(?:'s|s')?\s+(price|cost)\b"
                      r"|\bprice of (?:the|each|one|that) (?:item|meal|line|product|part|dish)\b"
                      r"|\bper (?:item|meal|line|product|part)\b", re.I)
PRICE_KEY = re.compile(r"price|cost|amount", re.I)


def per_item_rules(mold: dict[str, Any] | None) -> list[str]:
    """Rule ids whose words pay or credit the price of ONE item (so a record must list items with prices)."""
    out = []
    for r in (mold or {}).get("rules") or []:
        words = " ".join(str(r.get(k) or "") for k in ("title", "text")) + " " + json.dumps(r.get("numbers") or [])
        if PER_ITEM.search(words):
            out.append(str(r.get("id")))
    return out


def has_priced_lines(x: Any) -> bool:
    """True when some answer holds a list of records with a price-like field (an order's lines)."""
    if isinstance(x, list):
        if any(isinstance(i, dict) and any(PRICE_KEY.search(str(k)) for k in i) for i in x):
            return True
        return any(has_priced_lines(i) for i in x)
    if isinstance(x, dict):
        return any(has_priced_lines(v) for v in x.values())
    return False


def missing_reads(fixtures_dir: Path) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """(read tools with no real sample, every fixture by tool)."""
    out, by_tool = [], {}
    for p in sorted(fixtures_dir.glob("*.json")):
        if p.name == "tools.json":
            continue
        try:
            f = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(f, dict) or not f.get("tool"):
            continue
        by_tool[f["tool"]] = f
        real = [s for s in f.get("samples") or [] if "response" in s and not s.get("unknown_id")
                and not s.get("assumed")]
        if f.get("kind", "read") == "read" and not real:
            out.append(f)
    return out, by_tool


def valid_records(records: Any, needed: dict[str, dict[str, Any]], per_tool: int = 3) -> list[dict[str, Any]]:
    keep: list[dict[str, Any]] = []
    count: dict[str, int] = {}
    for r in records if isinstance(records, list) else []:
        if not isinstance(r, dict) or r.get("tool") not in needed:
            continue
        sch = needed[r["tool"]].get("input_schema") or {}
        args, props = r.get("args"), (sch.get("properties") or {})
        if not isinstance(args, dict) or any(k not in args for k in sch.get("required") or []):
            continue
        if props and any(k not in props for k in args):
            continue
        if not isinstance(r.get("response"), (dict, list)) or count.get(r["tool"], 0) >= per_tool:
            continue
        count[r["tool"]] = count.get(r["tool"], 0) + 1
        keep.append({"tool": r["tool"], "args": args, "response": r["response"]})
    return keep


async def assume_samples(hub: Any, fixtures_dir: Path, *, mold: dict[str, Any] | None = None,
                         today: date | None = None, role: str = "strong") -> dict[str, Any]:
    """Write assumed samples for read tools the probe could not sample. Never raises: returns what it did."""
    if not fixtures_dir.is_dir():
        return {"assumed": [], "note": "no fixtures folder"}
    needed_list, by_tool = missing_reads(fixtures_dir)
    if not needed_list:
        return {"assumed": [], "note": "every read tool has a real sample"}
    needed = {f["tool"]: f for f in needed_list}
    real = {n: [s for s in f.get("samples") or [] if "response" in s and not s.get("unknown_id")][:1]
            for n, f in by_tool.items() if n not in needed}
    real = {n: s for n, s in real.items() if s}
    from factory.builder import mold_brief
    user = (f"Reference date: {(today or date.today()).isoformat()}\n\n"
            f"# NEEDED\n```json\n{json.dumps([{k: f.get(k) for k in ('tool', 'description', 'input_schema')} for f in needed_list], indent=1)}\n```\n\n"
            f"# REAL SAMPLES of other tools (follow their style)\n```json\n{json.dumps(real, indent=1, default=str)[:6000]}\n```\n\n"
            f"# THE CLIENT'S RULES\n```yaml\n{mold_brief(mold)[:9000] if mold else '(none yet)'}\n```")
    try:
        reply = await hub.chat(role, user, system=SYSTEM, schema=RECORDS, max_tokens=8000, temperature=0,
                               purpose="assume.samples", loose_schema=True)
    except Exception as exc:  # noqa: BLE001 - assumed samples help; their absence must not stop a build
        return {"assumed": [], "note": f"model failed: {type(exc).__name__}: {str(exc)[:200]}"}
    records = valid_records((reply.data or {}).get("records"), needed)
    priced = per_item_rules(mold)
    if priced and records and not has_priced_lines([r["response"] for r in records]):
        # run 5: the rules paid "the meal's price" but the assumed order held only a total, so builder and examiner
        # both worked from the total (the examiner invented an orders_get.meal_price field) and every refund was
        # the whole order. Asked again once, by the harness, with the rule ids that need the lines.
        try:
            again = await hub.chat(role, [
                {"role": "user", "content": user},
                {"role": "assistant", "content": json.dumps(reply.data, default=str)},
                {"role": "user", "content": f"Rules {', '.join(priced)} pay the price of one item, but no record lists "
                 "items with their prices. Send ALL the records again, with the record that holds the amounts "
                 "(the order) carrying a list of its lines: each line with its own id, name, kind, price and "
                 "quantity, the line prices adding up to the total with any fee as its own line."}],
                system=SYSTEM, schema=RECORDS, max_tokens=8000, temperature=0, purpose="assume.samples.lines",
                loose_schema=True)
            better = valid_records((again.data or {}).get("records"), needed)
            if better and has_priced_lines([r["response"] for r in better]):
                records = better
        except Exception:  # noqa: BLE001 - the first answer stands
            pass
    done: dict[str, int] = {}
    for r in records:
        f = needed[r["tool"]]
        f.setdefault("samples", []).append({"args": r["args"], "response": r["response"], "assumed": True})
        f["shape"] = merge(f.get("shape"), shape(r["response"]))
        f["assumed"] = True
        done[r["tool"]] = done.get(r["tool"], 0) + 1
    for name in done:
        (fixtures_dir / f"{name}.json").write_text(json.dumps(needed[name], indent=2, ensure_ascii=False, default=str),
                                                    encoding="utf-8")
    probe_md = fixtures_dir / "PROBE.md"
    lines = ["", "## Assumed samples (no real example could be read)", "",
             "The practice copy gave no id to start from, so these samples were WRITTEN from the tool descriptions "
             f"by {getattr(reply, 'model', 'a model')}, as one linked example world. They are marked "
             "`\"assumed\": true` in each file. Real answers may differ in shape: read them with the chassis's "
             "tolerant helpers (unwrap, as_list, pick).", ""]
    lines += [f"- {n}: {k} assumed sample(s)" for n, k in sorted(done.items())]
    lines += [f"- {n}: none (the model gave no usable record)" for n in sorted(set(needed) - set(done))]
    try:
        with probe_md.open("a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    except OSError:
        pass
    return {"assumed": sorted(done), "missing": sorted(set(needed) - set(done)), "model": getattr(reply, "model", ""),
            "note": f"{sum(done.values())} assumed samples for {len(done)} of {len(needed)} read tools"}
