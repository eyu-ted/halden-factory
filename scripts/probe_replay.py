"""Rehearse the probe on real Halden answers: a practice copy that replies with what the real world replied in
runs 1-4 (data/archive/*/logs/*/world_calls.jsonl). An argument set the logs never saw is "not found".

    .venv/Scripts/python scripts/probe_replay.py               # with the brief only (Halden's has no ids)
    .venv/Scripts/python scripts/probe_replay.py --seed TK-131  # as if the brief named one ticket

Fixtures go to data/replay/probe-<time>/fixtures/ (git-ignored). No network.
"""

from __future__ import annotations

import argparse
import asyncio
import glob
import json
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from factory.config import ROOT  # noqa: E402
from factory.probe import run_probe  # noqa: E402
from factory.world import WorldError  # noqa: E402
from scripts.fake_people import halden_view  # noqa: E402

ARCHIVE = ROOT / "data" / "archive"
TOOLS = ARCHIVE / "run4-01a27f6f" / "product-halden-trail-00da3e7e" / "factory_tools.json"


def _key(name: str, args: dict[str, Any]) -> str:
    return name + json.dumps({k: v for k, v in args.items() if k != "idempotency_key"}, sort_keys=True)


class RealReplay:
    """Answers a read with the real response logged for the same tool and arguments."""

    def __init__(self) -> None:
        self.answers: dict[str, Any] = {}
        self.calls: list[tuple[str, dict[str, Any]]] = []
        for f in glob.glob(str(ARCHIVE / "*" / "*" / "logs" / "*" / "world_calls.jsonl")):
            for line in open(f, encoding="utf-8"):
                r = json.loads(line)
                res = r.get("result")
                if r.get("ok") and isinstance(res, dict) and res.get("status") == "ok":
                    self.answers.setdefault(_key(r["tool"], r.get("args") or {}), res.get("response"))

    async def __call__(self, name: str, args: dict[str, Any]) -> Any:
        self.calls.append((name, args))
        k = _key(name, args)
        if k in self.answers:
            return self.answers[k]
        raise WorldError(f"{name}: not in the logs (replay)", data={"error": "not_in_replay_logs"})


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", default="", help="ids to put in the seed text, as if the brief named them")
    a = ap.parse_args()
    raw = json.loads(TOOLS.read_text(encoding="utf-8"))
    tools = raw if isinstance(raw, list) else raw.get("tools", [])
    view = halden_view()
    world = RealReplay()
    out = ROOT / "data" / "replay" / f"probe-{time.strftime('%Y%m%d-%H%M%S')}" / "fixtures"
    seed_text = (view.get("scenario") or {}).get("instruction_md", "") + " " + a.seed
    summary = await run_probe(world, tools, seed_text=seed_text, out_dir=out)
    print(f"real responses known: {len(world.answers)}; probe calls: {summary['calls']}")
    print(f"seeds: {summary['seeds']}")
    print(f"read tools sampled: {summary['reads_sampled']}")
    print(f"read tools with no sample: {summary['reads_without_sample']}")
    print(f"ids seen: {json.dumps(summary['ids_seen'])[:600]}")
    print(f"fixtures: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
