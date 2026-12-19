# Go / no-go before a ranked run (Phase 8)

For: "TRP2 Week 2 Final 1: The Friday Scenario Run" (Larkspur Pantry box desk). 6 attempts, the best run counts,
due **Sat 19 Dec 2026, 20:00 UTC**. Claude never starts the run: you press Play.

Checked Sat 19 Dec. "Before Play" lines are done in the hour before you press Play.

## 1. The code (checked)

| # | Item | How it is checked | State |
|---|---|---|---|
| 1 | Harness tests | `.venv/Scripts/python.exe -m pytest -q tests` | **GO**: 142 pass |
| 2 | The example on the chassis | `cd examples/halden_on_chassis; ../../.venv/Scripts/python.exe -m pytest -q` | **GO**: 55 pass |
| 3 | The chassis the harness installs | preflight | **GO**: `86432044b72c5296` |
| 4 | The general path is in force (no template) | preflight "path in force: general" | **GO** |
| 5 | A new client goes live end to end | rehearsals 5 and 6 (`scripts/rehearse_general.py`) | **GO**: both went live, rode the outage, answered every delivery, paid nothing above what was left |
| 6 | Tickets right on a client it never saw | rehearsal-6, judged against the 27 hidden Halden checks | **GO with known gaps**: 17 of 27 (rehearsal-5: 9; rehearsal-4: not released) |
| 7 | The change order | rehearsal-6 built and checked the change, then failed at its last call (no `report_change_live` in a fresh context) | **GO after the fix**: fixed and proven by `test_the_general_change_order_reaches_report_change_live_from_a_fresh_context` (fails without the fix with the same error). Not yet seen in a full rehearsal (skipped to save budget) |
| 8 | Discovery | rehearsal-6 | **GO**: 19 of 19 facts heard in 60 questions |

### Known gaps (each has a fix in the builder's prompts since rehearsal-6 started, not yet seen in a full run)
- A late-return **offer paid store credit at once** instead of waiting for the customer (E3, X2, X3, C2). Rule 12
  now says an offer moves no money and ends in the waiting status.
- **Defect -> replacement first** was refunded instead (E4, OUTAGE-read), and **kit-part pricing** (E9). Rule logic
  the gate tests; repairs did not reach it in rehearsal-6.
- An approval flow (E2-flow, D2) asked for no approval, so the decision could not be sent.

## 2. Before Play (you, with Claude's help)

| # | Item | How |
|---|---|---|
| 9 | Routing in `.env` | add the block in section 3 (or keep the current `.env`, which fails today: Gemini free tier 503s, Nemotron timeouts) |
| 10 | Old state archived, folders clean | preflight "no harness database yet", "no earlier product folders" (**GO now**: clean) |
| 11 | Exactly one harness, started after the last code change | `.venv/Scripts/python.exe -m factory` in one terminal; preflight "one harness running" and "started after the newest code change" |
| 12 | One relay poller | start-up line `relay worker: polling ... with 1 pollers` |
| 13 | The PC stays awake | start-up line `keep-awake: on`; plugged in, lid open (idle sleep is 180 min otherwise) |
| 14 | The front door answers | preflight "/health" |
| 15 | Contract check on the exact code to play | **PASSED 9/9, Sat 09:16 UTC** (relay endpoint, harness started after the newest code change) |
| 16 | Logs writing | `records/ledger/` and `data/raw/` grow after the contract check |
| 17 | Budget | OpenRouter: **$1.01 of $3 left this week** (key endpoint, Sat). A run with no model gateway costs about $0.35-0.50 (rehearsals 5-6). Halden's ranked orders had no gateway, so expect none. Enough for about two runs |
| 18 | You stay for the build | sign off `CHECKS.md` (D4); the build takes about 12-15 minutes |

## 3. Routing for `.env` (needs your yes: it spends the OpenRouter budget)

```
OPENROUTER_MODELS=anthropic/claude-haiku-5.5,google/gemini-3.5-flash-lite,deepseek/deepseek-v4.1-flash
MODEL_BUILDER=anthropic/claude-haiku-5.5
MODEL_STRONG=anthropic/claude-haiku-5.5
MODEL_EXAMINER=google/gemini-3.5-flash-lite
MODEL_FALLBACK=gemini-3.5-flash-lite,deepseek/deepseek-v4.1-flash
```

- Builder, strong (discovery, mold, referee, assumed samples): Claude Haiku 5.5 on OpenRouter.
- Examiner: paid Gemini 3.5 Flash Lite on OpenRouter (a different family from the builder).
- Reader (each live ticket): stays on the free NVIDIA Nemotron, as now.
- Stand-ins: the free Gemini tier, then DeepSeek.
- A ranked order's `model_gateway`, if it has one, replaces all of this. Reasons and figures: `docs/ROUTING.md`.

## 4. Verdict

**GO for ranked run 1**, once items 9-16 are done, with the known gaps above. Ranked attempts are best-of-6, so a
first run that shows a new client's real shapes is worth more than another rehearsal on Halden.
