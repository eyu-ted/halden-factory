"""Checkpoint B: make Halden from the mold alone (build and examine at once, then gate, repairs, referee), then score
the result with the Halden holdout (checks/halden_holdout.py). Neither the builder nor the examiner ever saw the
holdout.

    python scripts/make_replay.py                                  # models from .env (local free tiers)
    python scripts/make_replay.py --examiner anthropic/claude-haiku-5.5   # the examiner on OpenRouter (opt-in, paid)

Writes data/replay/make-<time>/: repo/ (the product, with its git history), examiner/ (cases.json, CHECKS.md),
gate/ (GATE.md, gate.json), logs/, ledger.jsonl and holdout/.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402
from dotenv import dotenv_values  # noqa: E402

from factory.make import make_product  # noqa: E402
from factory.models import ModelHub  # noqa: E402
from scripts.build_replay import DEFAULT_FIXTURES, DEFAULT_MOLD, DEFAULT_TOOLS  # noqa: E402


def models_env(builder: str = "", examiner: str = "", fallback: str = "") -> dict[str, str]:
    """.env plus the roles named on the command line (OpenRouter models are opt-in: only the ones named here)."""
    env = {k: v for k, v in dotenv_values(ROOT / ".env").items() if v}
    named = [m for m in [examiner, builder, *fallback.split(",")] if m and "/" in m and "nvidia/" not in m]
    if named:
        env["OPENROUTER_MODELS"] = ",".join(dict.fromkeys(named))
    if examiner:
        env["MODEL_EXAMINER"] = examiner
    if builder:
        env["MODEL_BUILDER"] = builder
        env["MODEL_STRONG"] = builder
    if fallback:
        env["MODEL_FALLBACK"] = fallback
    return env


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mold", default=str(DEFAULT_MOLD))
    ap.add_argument("--fixtures", default=str(DEFAULT_FIXTURES))
    ap.add_argument("--tools", default=str(DEFAULT_TOOLS))
    ap.add_argument("--examiner", default="", help="a model id for the examiner role, e.g. anthropic/claude-haiku-5.5")
    ap.add_argument("--builder", default="", help="a model id for the builder role")
    ap.add_argument("--fallback", default="", help="model ids (comma) that stand in when a model gives up")
    ap.add_argument("--reader", default="model", choices=["model", "keywords"])
    ap.add_argument("--repairs", type=int, default=3)
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    out = Path(a.out) if a.out else ROOT / "data" / "replay" / f"make-{time.strftime('%Y%m%d-%H%M%S')}"
    out.mkdir(parents=True, exist_ok=True)
    env = models_env(a.builder, a.examiner, a.fallback)
    hub = ModelHub(out / "logs" / "model_calls.jsonl", out / "logs" / "model-io.jsonl", env=env)
    roles = await hub.roles()
    print(f"models: builder {roles['builder']}, examiner {roles['examiner']}, reader {roles['reader']} (source {hub.source})")
    mold = yaml.safe_load(Path(a.mold).read_text(encoding="utf-8"))
    tools = json.loads(Path(a.tools).read_text(encoding="utf-8"))
    import os
    gate_env = {**os.environ, **env}
    rep = await make_product(hub, repo=out / "repo", work=out, mold=mold, tools=tools,
                             fixtures=Path(a.fixtures) if a.fixtures else None, ledger=out / "ledger.jsonl",
                             product="replay", reader=a.reader, env=gate_env, max_repairs=a.repairs)
    await hub.aclose()
    print(json.dumps({k: v for k, v in rep.__dict__.items() if k != "build"}, indent=1, default=str)[:5000])
    rows = [json.loads(x) for x in (out / "ledger.jsonl").read_text(encoding="utf-8").splitlines()] \
        if (out / "ledger.jsonl").exists() else []
    print(f"ledger: {len(rows)} stage rows, {sum(r['model_calls'] for r in rows)} model calls, "
          f"{sum(r['tokens_in'] for r in rows)} tokens in, {sum(r['tokens_out'] for r in rows)} out, "
          f"${sum(r['cost_usd'] for r in rows):.4f} at list price")
    print("RELEASED" if rep.released else "BLOCKED", rep.seconds, "s")
    if (out / "repo" / "app" / "product.py").exists():
        print("holdout (never seen by the builder or the examiner):")
        p = subprocess.run([sys.executable, str(ROOT / "checks" / "halden_holdout.py"), "--product", str(out / "repo"),
                            "--reader", a.reader, "--out", str(out / "holdout")], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", cwd=str(ROOT))
        print(p.stdout[-4000:], p.stderr[-1500:])
    return 0 if rep.released else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
