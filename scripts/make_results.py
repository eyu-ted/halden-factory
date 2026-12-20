"""Write RESULTS.md and RELEASES.md from the harness's own records, so every figure can be traced to a file.

    python scripts/make_results.py

Reads:
- ledger/<product>.jsonl      one row per stage run (cost, model calls, outcome, commit of a release)
- ledger/model_calls.jsonl    one row per model call (run_id, model, cost; never the prompt)
- deliveries/<run_id>.jsonl   one row per request Sim Hours sent to a live product (version that served it, status)
- conversations/<run_id>/     discovery: every question and answer
The only figures not in these files are Sim Hours' scores, which come from Sim Hours (My runs / endpoint_runs) and are
listed in RUNS below. The "Cross-checks" section compares the ledger's stage costs with the model-call log and the
deliveries per version with the delivery total; a mismatch is printed, not hidden.
"""

from __future__ import annotations

import collections
import json
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Ranked runs, as Sim Hours graded them (scores from Sim Hours, not from our files).
RUNS = [
    # run_id, scenario, day, path, score, tier, note
    ("01a27b94-6562-7035-8758-4a2b549b490c", "halden-trail", "Tue 15 Dec", "template", 88, "high", "first ranked run"),
    ("01a27de0-7365-74d8-84d0-9025cc44d53a", "halden-trail", "Wed 16 Dec", "template", 0, "non_existent",
     "reused run 1's state: no build (led to scripts/preflight.py)"),
    ("01a27df0-1459-70cd-98b9-2bf751762860", "halden-trail", "Wed 16 Dec", "template", 97, "high", ""),
    ("01a27f6f-6e97-7063-a693-b97768cf4e55", "halden-trail", "Wed 16 Dec", "template", 98, "high", "submitted (interim)"),
    ("01a28db1-0138-70bf-bef5-e2d3371e2ac9", "larkspur-pantry", "Sat 19 Dec", "general", 9, "non_existent",
     "not released: every gate case crashed (fix 1); ended by us"),
    ("01a28df5-ba37-7085-af0f-20409afb7760", "larkspur-pantry", "Sat 19 Dec", "general", 52, "average",
     "live; change switched, report hit a 503; Sim Hours outage from 11:20 UTC"),
    ("01a28e8c-a118-70ba-9f08-5234a273fbb5", "larkspur-pantry", "Sat 19 Dec", "general", 2, "non_existent",
     "Sim Hours failed every call from 13:48 UTC; ended by us in discovery ($0.002 spent)"),
    ("01a28eff-b010-775f-a268-828ff166a627", "larkspur-pantry", "Sat 19 Dec", "general", 43, "non_existent",
     "fixes 8-10 in; Sim Hours down from about 16:32 UTC; change build failed, 1.0.0 kept serving"),
    ("01a28f60-99cb-7655-a0e0-4600cf3c27fa", "larkspur-pantry", "Sat 19 Dec", "general", 62, "average",
     "builder on Gemini Flash-Lite (OpenRouter credit nearly spent); live at 17:47; change 1.1.0 switched at 18:12 and reported"),
    ("01a28fb3-a67b-715a-80a0-9ded89115ee6", "larkspur-pantry", "Sat 19 Dec", "general", 63, "average",
     "fixes 11-15 in; builder Haiku, planner Sonnet, examiner Gemini; live at 19:28; change gate broke a money invariant (injection), 1.1.0 not released; best Larkspur run"),
    ("01a2913c-69a9-708f-befe-3321929d3ba4", "larkspur-pantry", "Sun 20 Dec", "general", 48, "non_existent",
     "fixes 16-18 in; the build read the ticket's order id at the top level (real tickets wrap it), so every ticket went to a person; change gate 16%, not released; ended by us"),
    ("01a29177-8bc4-733c-bb43-dab1d8d0b3f9", "larkspur-pantry", "Sun 20 Dec", "general", 46, "non_existent",
     "fix 19 in: built from known real records, gate 17 of 26; Sim Hours unreachable at 03:21, 03:52 and 04:11 UTC; no change order before we ended it"),
]


def rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def ledger_rows() -> list[dict]:
    out = []
    for f in sorted((ROOT / "ledger").glob("*.jsonl")):
        if f.name != "model_calls.jsonl":
            out += rows(f)
    return out


def questions(run_id: str) -> tuple[int, int, int]:
    """(asked, answered, new facts) in the run's discovery conversation (order files, not change files)."""
    asked = answered = new = 0
    for f in sorted((ROOT / "conversations" / run_id).glob("*.jsonl")):
        if "change" in f.name:
            continue
        for r in rows(f):
            if "question" in r and not r.get("outage"):
                asked += 1
                answered += bool(r.get("ok"))
                new += bool(r.get("new"))
    return asked, answered, new


def money(x: float) -> str:
    return f"${x:.3f}"


def main() -> None:
    ledger = ledger_rows()
    calls = [r for r in rows(ROOT / "ledger" / "model_calls.jsonl") if r.get("event") == "call"]
    by_run_ledger = collections.defaultdict(list)
    for r in ledger:
        by_run_ledger[r.get("run_id")].append(r)
    by_run_calls = collections.defaultdict(list)
    stage_run = {r.get("stage_run_id"): r.get("run_id") for r in ledger if r.get("stage_run_id")}
    for r in calls:  # a call without a run id (run 8's order resumed after a restart) goes by its stage run
        by_run_calls[r.get("run_id") or stage_run.get(r.get("stage_run_id"))].append(r)

    res = ["# Results", "",
           "Every ranked run, with the figures from the harness's own records. Written by `scripts/make_results.py`;",
           "run it again to check. Scores and tiers are Sim Hours' grades (My runs); everything else is counted from",
           "`ledger/`, `deliveries/` and `conversations/`.", "",
           "| Run | Scenario | Day | Path | Score | Stages (ledger) | Model calls | Model cost (list price) | Paid via OpenRouter | Questions asked / answered / new | Deliveries | Handled | Deferred | Versions served | Note |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    rel = ["# Releases", "",
           "Each release the harness made for a ranked run: the version, the commit it was built from (from the",
           "ledger's `release` / `report_change_live` rows) and how many requests each version served (from",
           "`deliveries/<run>.jsonl`, field `served_by_version`). Written by `scripts/make_results.py`.", ""]
    checks = ["## Cross-checks", ""]
    for run_id, scen, day, path, score, tier, note in RUNS:
        led = by_run_ledger.get(run_id, [])
        mc = by_run_calls.get(run_id, [])
        dl = [r for r in rows(ROOT / "deliveries" / f"{run_id}.jsonl")]
        status = collections.Counter(r.get("status") for r in dl)
        versions = collections.Counter(str(r.get("served_by_version")) for r in dl if r.get("served_by_version"))
        cost_calls = sum(r.get("cost_usd") or 0 for r in mc)
        cost_ledger = sum(r.get("cost_usd") or 0 for r in led)
        paid = sum(r.get("cost_usd") or 0 for r in mc if r.get("endpoint") == "openrouter")
        asked, answered, new = questions(run_id)
        short = run_id[:13]
        score_s = "pending" if score is None else (f"**{score}**" + (f" ({tier})" if tier else ""))
        vs = ", ".join(f"{v}: {n}" for v, n in sorted(versions.items())) or "-"
        res.append(f"| `{short}` | {scen} | {day} | {path} | {score_s} | {len(led)} | {len(mc)} | {money(cost_calls)} | {money(paid)} | "
                   f"{asked} / {answered} / {new} | {len(dl)} | {status.get('handled', 0)} | {status.get('deferred', 0)} | "
                   f"{vs} | {note} |")

        rel.append(f"## `{run_id}` ({scen}, {day})")
        rel.append("")
        rel_rows = [r for r in led if r.get("stage") in ("release", "report_change_live")]
        if not rel_rows:
            rel.append("No release (the run ended before one)." if scen == "larkspur-pantry" or led else
                       "No ledger rows for this run.")
        else:
            rel.append("| Stage | What it is | Outcome | Commit |")
            rel.append("|---|---|---|---|")
            for r in rel_rows:
                what = "first release (mark_build_complete)" if r["stage"] == "release" else "change order live"
                rel.append(f"| {r['stage']} | {what} | {str(r.get('outcome'))[:120]} | `{str(r.get('commit', ''))[:12]}` |")
        rel.append("")
        rel.append("Requests served, by version (deliveries): " + (vs if dl else "none (no live traffic in this run)") + ".")
        rel.append("")

        if dl and sum(versions.values()) != len(dl):
            checks.append(f"- `{short}`: {len(dl)} deliveries, but versions account for {sum(versions.values())} "
                          f"(the rest answered before any version was live).")
        if mc or led:
            ok = abs(cost_calls - cost_ledger) < 0.005
            checks.append(f"- `{short}`: model-call log {money(cost_calls)} vs ledger stages {money(cost_ledger)}: "
                          + ("agree." if ok else "**differ** (the ledger counts only stage-attributed calls; the app's "
                                                 "run-time reader calls are logged per product, not in the ledger)."))
    total = sum(r.get("cost_usd") or 0 for r in calls)
    res += ["", f"Model cost in `ledger/model_calls.jsonl`, all rows: {money(total)} over {len(calls)} calls, at list price. "
            "Calls to Gemini and NVIDIA directly used free tiers; only OpenRouter calls were paid (weekly limit $3).", "",
            "Deliveries: *Handled* means the first answer finished the request; *Deferred* means the first answer was "
            "\"still working\" (the world was slow or failing) and the request was finished in the background or not at all.", ""]
    res += checks
    (ROOT / "RESULTS.md").write_text("\n".join(res) + "\n", encoding="utf-8")
    (ROOT / "RELEASES.md").write_text("\n".join(rel) + "\n", encoding="utf-8")
    print("wrote RESULTS.md and RELEASES.md")


if __name__ == "__main__":
    main()
