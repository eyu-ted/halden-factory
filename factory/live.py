"""Real records from the live app, for the change order's build (fix 15).

Why (run 5, Sat 19 Dec): the practice copy named no ticket or order id, so the first build was written against
ASSUMED samples (factory/assume.py). The assumed order had a total and no lines; the real orders list their meals
with prices. The app refunded whole orders for one missing meal, and the change build, 15 minutes later, was still
written against the assumed shapes, although the live app had by then read more than 200 real records
(logs/<version>/world_calls.jsonl).

So before a change is built, the harness reads the live app's successful read calls, adds up to three distinct
real answers per read tool to the repo's fixtures (marked "live": true, after the samples already there, so the
first build's checks still find their own records), and tells the builder which fields the real records have that
the fixtures did not. The change build then fixes the facts as well as the rules. Reads only: nothing is called.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

PER_TOOL = 3


def _answer(result: Any) -> Any:
    """The answer as the app's ctx.call returns it: without the world's envelope."""
    if isinstance(result, dict) and "response" in result and str(result.get("status", "ok")) == "ok":
        return result["response"]
    return result


def live_reads(logs_dir: Path, read_tools: set[str], per_tool: int = PER_TOOL) -> dict[str, list[dict[str, Any]]]:
    """{tool: [{args, response}]} from every version's world_calls.jsonl: ok calls of read tools, distinct args."""
    out: dict[str, list[dict[str, Any]]] = {}
    seen: set[tuple[str, str]] = set()
    for f in sorted(Path(logs_dir).glob("*/world_calls.jsonl")) if Path(logs_dir).is_dir() else []:
        try:
            rows = f.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in rows:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            tool = r.get("tool")
            if tool not in read_tools or not r.get("ok") or len(out.get(tool, [])) >= per_tool:
                continue
            ans = _answer(r.get("result"))
            if not isinstance(ans, (dict, list)) or (isinstance(ans, dict) and ans.get("error")):
                continue
            key = (tool, json.dumps(r.get("args"), sort_keys=True, default=str))
            if key in seen:
                continue
            seen.add(key)
            out.setdefault(tool, []).append({"args": r.get("args") or {}, "response": ans})
    return out


def key_paths(x: Any, prefix: str = "") -> set[str]:
    """Field paths of an answer: 'order.lines[].price'. Lists are one level ('[]'); dicts keyed by id are not
    told apart from records (good enough to say which fields are new)."""
    out: set[str] = set()
    if isinstance(x, dict):
        for k, v in x.items():
            p = f"{prefix}.{k}" if prefix else str(k)
            out.add(p)
            out |= key_paths(v, p)
    elif isinstance(x, list):
        for v in x[:5]:
            out |= key_paths(v, prefix + "[]")
    return out


def _bare(path: str) -> str:
    """'order.lines[].price' -> 'lines[].price': the same field with or without a wrapper key."""
    return path.split(".", 1)[1] if "." in path else path


def new_fields(before: set[str], after: set[str]) -> list[str]:
    """Paths in the real answers that the fixtures lack, a wrapper key ({"order": {...}}) not counting as new."""
    known = before | {_bare(b) for b in before}
    out = [p for p in after if p not in known and _bare(p) not in known
           and not any(k.startswith(p + ".") or k.startswith(p + "[]") or _bare(k).startswith(p + ".")
                       for k in known)
           and not any(a.startswith(p + ".") and _bare(a) in known for a in after)]  # p is only a wrapper
    return sorted(out)


def add_live_samples(fixtures_dir: Path, logs_dir: Path) -> dict[str, Any]:
    """Add the live app's real answers to the fixtures; return {tool: {"added": n, "new_fields": [...]}}."""
    report: dict[str, Any] = {}
    if not Path(fixtures_dir).is_dir():
        return report
    files: dict[str, tuple[Path, dict[str, Any]]] = {}
    for p in sorted(Path(fixtures_dir).glob("*.json")):
        if p.name == "tools.json":
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and d.get("tool") and d.get("kind", "read") == "read":
            files[d["tool"]] = (p, d)
    found = live_reads(Path(logs_dir), set(files))
    for tool, samples in found.items():
        p, d = files[tool]
        old = [s for s in d.get("samples") or [] if "response" in s]
        known = {json.dumps(s.get("args"), sort_keys=True, default=str) for s in old}
        new = [s for s in samples if json.dumps(s["args"], sort_keys=True, default=str) not in known]
        if not new:
            continue
        before = set().union(*(key_paths(s["response"]) for s in old)) if old else set()
        after = set().union(*(key_paths(s["response"]) for s in new))
        d.setdefault("samples", []).extend({**s, "live": True} for s in new)
        p.write_text(json.dumps(d, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
        report[tool] = {"added": len(new), "new_fields": new_fields(before, after)[:30],
                        "assumed_before": bool(d.get("assumed"))}
    return report


def live_note(fixtures_dir: Path, report: dict[str, Any], limit: int = 1800) -> str:
    """The builder's section on the real records; '' when the real records add no field."""
    changed = {t: r for t, r in report.items() if r.get("new_fields")}
    if not changed:
        return ""
    parts = ["The first build read ASSUMED samples (no real record could be read before going live). These are "
             "REAL answers the live app received. Fields the real records have that the fixtures did not:"]
    for tool, r in changed.items():
        parts.append(f"- {tool}: {', '.join(r['new_fields'])}")
        try:
            d = json.loads((Path(fixtures_dir) / f"{tool}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for s in [s for s in d.get("samples") or [] if s.get("live")][:2]:
            parts.append(f"  real: args {json.dumps(s['args'])} -> {json.dumps(s['response'], default=str)[:limit]}")
    parts.append("Make app/facts.py (and app/types.py if a field is needed) read these real shapes, keep the "
                 "assumed shapes working too (the older checks use them), and fix any rule these fields change "
                 "(for example an amount for one item comes from that item's line, not the total). Add a gather "
                 "test on one real record above (FakeWorld.from_repo(ROOT) and world.answer(tool, value)).")
    return "\n".join(parts)
