"""Check the model source for real: which source and roles the harness would use, and one tiny JSON call
per distinct model (builder and examiner). Part of the go / no-go list before a ranked run.

    .venv/Scripts/python scripts/models_smoke.py            # reads .env (local free tiers, or SIMHOURS_MODEL_*)

The calls are logged to data/raw/models-smoke-calls.jsonl (git-ignored). No key is ever printed.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from factory.config import ROOT, load_dotenv  # noqa: E402
from factory.models import ModelError, ModelHub, stage_run  # noqa: E402

SCHEMA = {"type": "object", "properties": {"days": {"type": "integer"}, "inside_window": {"type": "boolean"}},
          "required": ["days", "inside_window"]}
QUESTION = ("An item was delivered on December 1 (day 0). The customer writes on December 31. "
            "The return window is 30 days, day 30 included. How many days after delivery is that, "
            "and is it inside the window?")


async def main() -> int:
    load_dotenv(ROOT / ".env")
    hub = ModelHub(ROOT / "data" / "raw" / "models-smoke-calls.jsonl", kill_file=ROOT / "data" / "KILL")
    print(f"source: {hub.source}; endpoints: {[e.name for e in hub.endpoints]}; budget: {hub.budget}")
    try:
        roles = await hub.roles()
    except ModelError as exc:
        print(f"NO-GO: {exc}")
        return 1
    for role, model in roles.items():
        print(f"  {role:9s} -> {model}")
    ok = True
    with stage_run("smoke:models:1:local"):
        for model in dict.fromkeys([roles["builder"], roles["examiner"]]):
            try:
                r = await hub.chat(model, QUESTION, system="Answer with JSON only.", schema=SCHEMA, purpose="smoke",
                                   max_tokens=400, reasoning="none")
                right = r.data == {"days": 30, "inside_window": True}
                ok &= right
                print(f"  {model}: {r.data} ({'right' if right else 'WRONG'}), {r.tokens_in} in / {r.tokens_out} out, "
                      f"{r.latency_s:.1f} s, ${r.cost_usd:.6f}{'' if r.priced else ' (unpriced)'}")
            except ModelError as exc:
                ok = False
                print(f"  {model}: FAILED {exc}")
    u = hub.usage_of("smoke:models:1:local")
    print(f"stage total: {u['calls']} calls, {u['tokens_in']} in / {u['tokens_out']} out, ${u['cost_usd']:.6f}")
    await hub.aclose()
    print("GO" if ok else "NO-GO")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
