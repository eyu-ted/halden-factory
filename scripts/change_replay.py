"""Phase 7: the Halden holiday change through the general path, on a product the general path made.

    python scripts/change_replay.py --make data/replay/make-5 --builder anthropic/claude-haiku-5.5 \
        --examiner gemini-3.5-flash-lite --fallback deepseek/deepseek-v4.1-flash

Copies <make>/repo to <out>/repo (the make stays as it was), then runs factory.general.make_change, the code a
change order runs before deploy and switch: the change text becomes policy v2 from CHANGE_AT, the builder edits the
rules (or not, if only numbers change), the examiner adds change cases, the old cases move to before the change,
and the gate runs with repairs. Then the holdout with --after-change scores it: C1 (approval for $172), C2 (credit
offered $167.20) and C3 (opened before the change: still v1) next to the 24 cases from before.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from factory.general import make_change  # noqa: E402
from factory.models import ModelHub  # noqa: E402
from scripts.make_replay import models_env  # noqa: E402

TEXT = ("Holiday returns: for deliveries from Nov 15 to Dec 31 the full refund window is 45 days. Late-return store "
        "credit gets a 10% bonus after the label fee. The approval limit drops to $150.")  # as scripts/rehearse.py
CHANGE_AT = "2026-12-14T14:00:00-05:00"


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--make", required=True, help="a make_replay output folder (repo/, examiner/)")
    ap.add_argument("--text", default=TEXT)
    ap.add_argument("--at", default=CHANGE_AT, help="the change order's virtual_now")
    ap.add_argument("--builder", default="")
    ap.add_argument("--examiner", default="")
    ap.add_argument("--fallback", default="")
    ap.add_argument("--reader", default="keywords", choices=["model", "keywords"])
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    make = Path(a.make).resolve()
    out = Path(a.out) if a.out else make.parent / f"{make.name}-change-{time.strftime('%H%M%S')}"
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(make / "repo", out / "repo")
    env = models_env(a.builder, a.examiner, a.fallback)
    hub = ModelHub(out / "logs" / "model_calls.jsonl", out / "logs" / "model-io.jsonl", env=env)
    roles = await hub.roles()
    print(f"models: builder {roles['builder']}, examiner {roles['examiner']}, strong {roles['strong']}")
    t0 = time.time()
    rep = await make_change(hub, out / "repo", make, out, a.text,
                            {"order_id": "halden-change-1", "run_id": "replay", "virtual_now": a.at,
                             "request_text": a.text}, ledger=out / "ledger.jsonl", product="replay",
                            reader=a.reader, env={**os.environ, **env})
    await hub.aclose()
    g = rep.gate
    print(json.dumps({"seconds": round(time.time() - t0, 1), "plan": rep.change, "cases": len(rep.cases),
                      "gate": {"passed": g.passed, "total": g.total, "failed": g.failed[:12], "hints": g.hints[:8]},
                      "commit": rep.commit}, indent=1, default=str)[:6000])
    rows = [json.loads(x) for x in (out / "ledger.jsonl").read_text(encoding="utf-8").splitlines()] \
        if (out / "ledger.jsonl").exists() else []
    calls = [json.loads(x) for x in (out / "logs" / "model_calls.jsonl").read_text(encoding="utf-8").splitlines()]
    calls = [c for c in calls if c.get("event") == "call"]
    print(f"model calls: {len(calls)}, ${sum(c['cost_usd'] for c in calls):.4f} at list price; ledger rows {len(rows)}")
    print("holdout with the change cases (never seen by the builder or the examiner):")
    p = subprocess.run([sys.executable, str(ROOT / "checks" / "halden_holdout.py"), "--product", str(out / "repo"),
                        "--reader", a.reader, "--after-change", "--out", str(out / "holdout")], capture_output=True,
                       text=True, encoding="utf-8", errors="replace", cwd=str(ROOT))
    print(p.stdout[-4000:], p.stderr[-1500:])
    return 0 if g.passed else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
