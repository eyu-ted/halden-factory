"""Build a product from a mold alone with the real builder and real models (no template), and report.

    python scripts/build_replay.py                       # the best Halden discovery replay mold + probe fixtures
    python scripts/build_replay.py --mold data/replay/<run>/mold/mold.yaml --fixtures data/replay/<probe>/fixtures

Writes data/replay/build-<time>/: repo/ (the product repo, with its git history), logs/ (builder_tools.jsonl,
builder_report.jsonl, model calls), ledger.jsonl (one row per builder step). Prints PASS when the builder's own
tests and the harness's contract test pass. Uses the models in .env (gateway / sandbox / local free tiers).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402
from dotenv import dotenv_values  # noqa: E402

from factory.builder import Builder  # noqa: E402
from factory.models import ModelHub  # noqa: E402

DEFAULT_MOLD = ROOT / "data" / "replay" / "20261218-092740" / "mold" / "mold.yaml"
DEFAULT_FIXTURES = ROOT / "data" / "replay" / "probe-20261218-094328" / "fixtures"
DEFAULT_TOOLS = ROOT / "data" / "archive" / "run4-01a27f6f" / "product-halden-trail-00da3e7e" / "app_tools.json"


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mold", default=str(DEFAULT_MOLD))
    ap.add_argument("--fixtures", default=str(DEFAULT_FIXTURES))
    ap.add_argument("--tools", default=str(DEFAULT_TOOLS))
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    out = Path(a.out) if a.out else ROOT / "data" / "replay" / f"build-{time.strftime('%Y%m%d-%H%M%S')}"
    out.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in dotenv_values(ROOT / ".env").items() if v}
    hub = ModelHub(out / "logs" / "model_calls.jsonl", out / "logs" / "model-io.jsonl", env={**env})
    mold = yaml.safe_load(Path(a.mold).read_text(encoding="utf-8"))
    tools = json.loads(Path(a.tools).read_text(encoding="utf-8"))
    print(f"builder model: {(await hub.model_for('builder')).id} (source {hub.source})")
    b = Builder(hub, out / "repo", mold=mold, tools=tools, fixtures=Path(a.fixtures) if a.fixtures else None,
                log_dir=out / "logs", ledger=out / "ledger.jsonl", product="replay")
    report = await b.run()
    await hub.aclose()
    print(json.dumps({k: v for k, v in report.__dict__.items() if k != "test_output"}, indent=1, default=str)[:6000])
    if not report.ok:
        print(report.test_output[-3000:])
    rows = [json.loads(x) for x in (out / "ledger.jsonl").read_text(encoding="utf-8").splitlines()] \
        if (out / "ledger.jsonl").exists() else []
    print(f"ledger: {len(rows)} steps, {sum(r['model_calls'] for r in rows)} model calls, "
          f"{sum(r['tokens_in'] for r in rows)} tokens in, {sum(r['tokens_out'] for r in rows)} out, "
          f"${sum(r['cost_usd'] for r in rows):.4f}")
    print(("PASS" if report.ok else "NOT YET") + f"  {out}")
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
