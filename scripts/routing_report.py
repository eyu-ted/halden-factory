"""Routing evidence from the call logs: per model and per kind of work, how calls went.

    python scripts/routing_report.py data/replay/make-3 data/replay/make-5 ...      (default: every data/replay/*)

Reads each folder's logs/model_calls.jsonl (one line per model call, written by factory/models.py) and prints, per
model and per work kind (examine, analyse, implement/repair, change, referee, other): calls, answered, cut off while thinking,
refused (HTTP 4xx), unavailable (503 / timeouts), unusable answers (bad JSON, schema misses, content-filter
refusals), failovers away from it, median latency and cost at list price.
Every figure in docs/ROUTING.md comes from this output.
"""

from __future__ import annotations

import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def kind_of(purpose: str) -> str:
    p = purpose.split("#")[0]
    if p.startswith("examine"):
        return "examine"
    if p.startswith("build.analyse"):
        return "analyse"
    if p.startswith(("build.implement", "build.repair", "build.change")):
        return "code"
    if p.startswith("change"):
        return "change"
    if p.startswith("gate.referee"):
        return "referee"
    return "other"


def main(folders: list[str]) -> int:
    dirs = [Path(f) for f in folders] or sorted((ROOT / "data" / "replay").glob("*"))
    rows: dict[tuple[str, str], dict] = defaultdict(lambda: {"calls": 0, "ok": 0, "cut": 0, "refused": 0, "down": 0,
                                                             "bad": 0, "away": 0, "lat": [], "cost": 0.0})
    seen = 0
    for d in dirs:
        f = d / "logs" / "model_calls.jsonl"
        if not f.exists():
            continue
        seen += 1
        for line in f.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            if r.get("event") == "failover":
                rows[(r.get("from", "?"), kind_of(r.get("purpose", "")))]["away"] += 1
                continue
            if r.get("event") != "call":
                continue
            x = rows[(r["model"], kind_of(r.get("purpose", "")))]
            x["calls"] += 1
            x["cost"] += r.get("cost_usd") or 0.0
            x["lat"].append(r.get("latency_s") or 0.0)
            err = r.get("error") or ""
            if r.get("ok"):
                x["ok"] += 1
            elif "cut off" in err:
                x["cut"] += 1
            elif "503" in err or "Timeout" in err or "gave up" in err:
                x["down"] += 1
            elif "HTTP 4" in err:
                x["refused"] += 1
            elif "bad json" in err or "schema:" in err or "content filter" in err:
                x["bad"] += 1
    print(f"{seen} run folders: {', '.join(d.name for d in dirs if (d / 'logs' / 'model_calls.jsonl').exists())}")
    print(f"{'model':42s} {'work':8s} {'calls':>5s} {'ok':>4s} {'cut':>4s} {'4xx':>4s} {'down':>4s} {'bad':>4s} {'away':>4s} "
          f"{'med s':>6s} {'cost $':>8s}")
    for (model, kind), x in sorted(rows.items()):
        med = statistics.median(x["lat"]) if x["lat"] else 0.0
        print(f"{model[:42]:42s} {kind:8s} {x['calls']:5d} {x['ok']:4d} {x['cut']:4d} {x['refused']:4d} {x['down']:4d} "
              f"{x['bad']:4d} {x['away']:4d} {med:6.1f} {x['cost']:8.4f}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
