"""Rehearse general discovery on Halden as if it were an unknown client, with the real models.

The harness gets what a new client would give it: the order's request and the real `view` of run 4 (brief,
people, roles, suggested questions, systems). The people are scripts/fake_people.py: the real Halden answers,
replayed. No template, no question list, no rule list. Then the mold is scored against what the people knew.

    .venv/Scripts/python scripts/discovery_replay.py

Done when (FINAL_PLAN.md, Phase 2): the mold has all of R1-R12, every rule cites the questions that taught it,
and every default is marked with a reason. Everything goes to data/replay/<time>/ (git-ignored): the
conversation, the model calls, the mold (mold.yaml, MOLD.md) and score.json. No key is printed.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from factory import mold as moldlib  # noqa: E402
from factory.config import ROOT, load_dotenv  # noqa: E402
from factory.discovery import run_discovery  # noqa: E402
from factory.models import ModelError, ModelHub, stage_run  # noqa: E402
from scripts.fake_people import FACTS, HALDEN_REQUEST, HaldenPeople, halden_view  # noqa: E402

ARCHIVE = ROOT / "data" / "archive" / "run4-01a27f6f" / "product-halden-trail-00da3e7e"
RULES = [f"R{i}" for i in range(1, 13)]
# Numbers the people gave that the mold must keep exactly (where each one lives in the real answers).
NUMBERS = {"$250 approval": r"\$?250\b", "$8 label fee": r"\$?8\b", "30-day window": r"\b30\b",
           "day 60": r"\b60\b", "15% deduction": r"\b15\s*%", "1 year defects": r"\b(1|one)[- ]year",
           "70% target": r"\b70\s*%", "3 returns in 90 days": r"\b90\b"}


class ReplayCtx:
    """What the Interview needs from the pipeline's Ctx: tool(), conv, oid, run_id, ftools."""

    def __init__(self, folder: Path, people: HaldenPeople, ftools: dict[str, dict[str, Any]]) -> None:
        self.conv = folder / "conversations" / "replay" / "halden-order-1.jsonl"
        self.conv.parent.mkdir(parents=True, exist_ok=True)
        self.oid, self.run_id, self.people, self.ftools = "halden-order-1", "replay", people, ftools

    async def tool(self, name: str, values: dict[str, Any]) -> Any:
        if name == "ask_person":
            pid = values["person"]
            return {"persona_id": pid, "reply": self.people.reply(pid, values["question"])}
        if name.startswith("policy_"):  # never read in a real run: the replay has no documents either
            return {"policies": []}
        return {"ok": True}


def load_tools() -> dict[str, dict[str, Any]]:
    path = ARCHIVE / "factory_tools.json"
    if not path.is_file():
        return {"ask_person": {"inputSchema": {}}, "view": {"inputSchema": {}}}
    raw = json.loads(path.read_text(encoding="utf-8"))
    tools = raw if isinstance(raw, list) else raw.get("tools", [])
    return {t["name"]: t for t in tools}


def score(mold: dict[str, Any], answers: list[dict[str, Any]], people: HaldenPeople) -> dict[str, Any]:
    heard = [a.get("answer") or "" for a in answers if a.get("ok")]
    facts_found = people.found(heard)
    rules = {r["id"]: r for r in mold.get("rules") or []}
    q_sourced = {rid: [s for s in r["sources"] if s not in ("brief", "request") and not s.startswith("doc:")]
                 for rid, r in rules.items()}
    text = json.dumps({k: mold.get(k) for k in ("rules", "money", "handoff", "success", "defaults")})
    defaults = mold.get("defaults") or []
    return {
        "questions_asked": len(answers),
        "facts_heard": f"{len(facts_found)}/{len(FACTS)}",
        "facts_missed": sorted(a[:70] for _, a in FACTS - facts_found),
        "rules_in_mold": sorted(rules, key=lambda r: (len(r), r)),
        "R1_R12_present": [r for r in RULES if r in rules],
        "R1_R12_missing": [r for r in RULES if r not in rules],
        "rules_without_question_source": [r for r in rules if not q_sourced[r]],
        "numbers_kept": {k: bool(re.search(p, text, re.I)) for k, p in NUMBERS.items()},
        "defaults": len(defaults),
        "defaults_without_reason": [d["id"] for d in defaults if not str(d.get("reason") or "").strip()],
        "approval_limit": (mold.get("money") or {}).get("approval_limit"),
        "approval_channel": (mold.get("money") or {}).get("approval_channel"),
        "signature": (mold.get("replies") or {}).get("signature"),
        "checks": (mold.get("discovery") or {}).get("checks"),
    }


async def main() -> int:
    load_dotenv(ROOT / ".env")
    folder = ROOT / "data" / "replay" / time.strftime("%Y%m%d-%H%M%S")
    folder.mkdir(parents=True, exist_ok=True)
    hub = ModelHub(folder / "model_calls.jsonl", folder / "model-io.jsonl", kill_file=ROOT / "data" / "KILL")
    print(f"source: {hub.source}; endpoints: {[e.name for e in hub.endpoints]}")
    try:
        print(f"roles: {await hub.roles()}")
    except ModelError as exc:
        print(f"NO-GO: {exc}")
        return 1
    people, view = HaldenPeople(), halden_view()
    app_tools = []
    if (ARCHIVE / "app_tools.json").is_file():
        raw = json.loads((ARCHIVE / "app_tools.json").read_text(encoding="utf-8"))
        app_tools = raw if isinstance(raw, list) else raw.get("tools", [])
    order = {"order_id": "halden-order-1", "run_id": "replay", "client_name": "Halden Trail",
             "request_text": HALDEN_REQUEST}
    ctx = ReplayCtx(folder, people, load_tools())
    t0 = time.time()
    with stage_run("replay:discovery:1"):
        answers, mold = await run_discovery(ctx, hub, view=view, order=order, app_tools=app_tools)
    took = time.time() - t0
    moldlib.write(folder, mold)
    result = score(mold, answers, people)
    result["seconds"] = round(took, 1)
    result["model_usage"] = hub.usage_of("replay:discovery:1")
    (folder / "score.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    await hub.aclose()
    print(json.dumps(result, indent=2, ensure_ascii=False))
    ok = not result["R1_R12_missing"] and not result["rules_without_question_source"] \
        and not result["defaults_without_reason"]
    print(f"\nmold: {folder / 'mold' / 'MOLD.md'}")
    print("PASS" if ok else "NOT YET")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
