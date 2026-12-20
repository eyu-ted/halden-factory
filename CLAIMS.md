# Claims, evidence and known gaps

Each claim names the file that does it and the test or record that shows it. Figures come from logs, not memory.
Where something is not done or not proven, it says so under **Known gaps**.

Record files named `records/...` are copies of each run's build records (mold, checks, gate record), taken out of
the git-ignored `data/` folder for this submission.

## What the harness does

| # | Claim | Where | Evidence |
|---|---|---|---|
| 1 | It builds an app for a client it has never seen, from the order alone: no template, no question list, no client checks. | [factory/general.py](factory/general.py) | Larkspur ranked run 2: 1.0.0 live about 20 minutes after the run started (11:00 to 11:20 UTC); rehearsals 5 and 6 went live on the fake Halden world |
| 2 | Discovery cites the answer behind every rule; a number must appear in its source; a rule nobody stated becomes a marked default with a reason. | [factory/discovery.py](factory/discovery.py), [factory/mold.py](factory/mold.py) | `tests/test_discovery.py`; `conversations/<run>/`; Larkspur run 2: 60 questions, 8 new facts, `records/larkspur-run2/mold.yaml` |
| 3 | The builder writes only business code, in a jail: it cannot write the chassis, the glue or the contract test, and cannot read the checks. | [factory/builder.py](factory/builder.py) (`Jail`) | `tests/test_builder.py`; run 2's builder log shows 3 refused writes to `app/product.py` |
| 4 | Hidden checks are written by a different model family from the builder's, from the mold and real records, never from the code. | [factory/examiner.py](factory/examiner.py), [factory/models.py](factory/models.py) (role `examiner`) | preflight: builder anthropic, examiner google; `records/larkspur-run2/CHECKS.md` |
| 5 | The gate runs every case end to end in its own process; money cases 3 times (clean, outage, failed writes); invariants on every run; the builder gets rule-level hints, never cases. | [factory/gate.py](factory/gate.py), [factory/gate_runner.py](factory/gate_runner.py) | `tests/test_gate.py`; `records/larkspur-run2/GATE.md` (10 of 15 pass, 1 set aside) |
| 6 | Code decides money. The chassis guard refuses a payment above what is left, or above the approval limit without an approval on record, whatever the product code says. | [chassis/guard.py](chassis/guard.py), [chassis/engine.py](chassis/engine.py) | `tests/test_chassis.py` (guard, mismatch, exactly-the-limit) |
| 7 | Exactly once: the front door answers a repeated `request_id` with its first answer; the app claims a business key before any write and sends it as the `idempotency_key`. | [factory/frontdoor.py](factory/frontdoor.py), [chassis/store.py](chassis/store.py) | contract check rules `idempotent` and `duplicate_message` passed (19 Dec, 09:16 and 10:59 UTC); `tests/test_chassis.py` |
| 8 | A change order is applied while live: a new policy version from the order's time, change cases, the gate, v2 beside v1, one-write switch, held requests sent to v2, v1 drained and retired. | [factory/change.py](factory/change.py), [factory/general.py](factory/general.py) | `tests/test_change.py` (end to end from a fresh context); Larkspur run 2: 1.1.0 built, gated, deployed and switched live, 1.0.0 retired (the final report then met a Sim Hours outage: see gaps) |
| 9 | Every model call is logged without its prompt; a stage's ledger row is the sum of its calls. | [factory/models.py](factory/models.py) | `ledger/model_calls.jsonl`, `ledger/<product>.jsonl`; `python scripts/routing_report.py` |
| 10 | Routing is by role, and each routing change has a measured reason. | [factory/models.py](factory/models.py) | [docs/ROUTING.md](docs/ROUTING.md) (3 changes with before/after figures) |
| 11 | The checks come out as a plain table a person can sign off (D4). The build does not wait for that sign-off. | `CHECKS.md` from [factory/examiner.py](factory/examiner.py) | `records/larkspur-run1/CHECKS.md`, `records/larkspur-run2/CHECKS.md`. Both still say "not yet approved": nobody signed them during the runs (see gaps) |
| 12 | The front door meets Factory contract v1. | [factory/frontdoor.py](factory/frontdoor.py), [factory/relay.py](factory/relay.py) | Sim Hours contract check 9/9 on the relay endpoint (19 Dec) |

## Results so far

| Run | Path | Result |
|---|---|---|
| Halden interim, Wed 16 Dec (4 ranked runs) | template | 88, 0, 97, **98** (98 submitted) |
| Rehearsal 4 (fake Halden world, hidden holdout) | general | not released (43% of gate cases) |
| Rehearsal 5 | general | live; holdout 9 of 27 |
| Rehearsal 6 | general | live; holdout 17 of 27; change built, failed at its last call (fixed) |
| Larkspur ranked run 1, Sat 19 Dec | general | **9**: not released (every gate case crashed: see below) |
| Larkspur ranked run 2, Sat 19 Dec | general | **52** ("average"): live from 11:20 UTC, change switched to 1.1.0, run closed 12:11 UTC. Sim Hours' worlds failed from about 11:20 UTC (status post: "slow stretches ... we've found the cause") |
| Larkspur ranked run 3, Sat 19 Dec | general | **2**: ended by us at 14:19 UTC, still in discovery. Sim Hours failed every call from 13:48 UTC (503, "internal", timeouts) and discovery had no time limit, so the app would have gone live minutes before the token expired; $0.002 spent, so the money was kept for another run (fix 10) |
| Larkspur ranked run 4, Sat 19 Dec | general | **43**: fixes 8-10 in. Discovery 60 of 60 answered; 1.0.0 live at 16:11 UTC (20 minutes); the app read every ticket and acted (refunds, credits, approvals, handoffs to `accounts`). Sim Hours went down from about 16:32 UTC (0 of 35 world calls in one 4-minute window), so most later tickets were deferred and never finished; the change build failed its own tests and 1.0.0 kept serving; address changes were sent with an empty address (gaps) |
| Larkspur ranked run 5, Sat 19 Dec | general | **62** ("average"). Builder on Gemini Flash-Lite (free tier), examiner on Claude Haiku: the OpenRouter credit was nearly spent. 1.0.0 live at 17:47 UTC (10 minutes); gate 15 of 34 cases. The change order was built, its gate passed 18 of 47 cases (over the 30% release rule, [records/larkspur-run5/change-1.1.0/GATE.md](records/larkspur-run5/change-1.1.0/GATE.md)), 1.1.0 was started beside 1.0.0, switched and reported live (`report_change_live` ok, commit `772238e`). 415 deliveries: 156 served by 1.0.0, 259 by 1.1.0 ([RESULTS.md](RESULTS.md)). Sim Hours was slow from about 17:53 UTC (world calls timing out); the run closed at 18:40 UTC and the harness stopped itself. Sim Hours' debrief returned an internal error when we asked for it |
| Larkspur ranked run 6, Sat 19 Dec | general | **63** ("average"), the best Larkspur run and the one submitted. Fixes 11-15 in; builder Claude Haiku, planner Claude Sonnet (build plan and gate repairs), examiner Gemini Flash-Lite. The assumed orders now listed priced lines, and refunds were per meal, not per order. The examiner's checks were weak (a "skip" case kept a missing-item ticket); the referee set 27 of 49 aside and 1.0.0 went live at 19:28 UTC with 10 of 22 passing ([records/larkspur-run6/GATE.md](records/larkspur-run6/GATE.md)). The change build read the live app's real orders (fix 15, `live_samples` in [conversations/01a28fb3-a67b-715a-80a0-9ded89115ee6/larkspur-change-1.jsonl](conversations/01a28fb3-a67b-715a-80a0-9ded89115ee6/larkspur-change-1.jsonl)), but its gate broke a money invariant on the injection run, so 1.1.0 was not released and 1.0.0 kept serving; the 37 requests held during the change build were reported deferred. Every one of 2,172 world calls succeeded. The run closed at 20:09 UTC; the harness did not hear `run_ended` and was stopped by hand at 02:12 UTC (no model calls after 20:04) |
| Larkspur ranked run 7, Sun 20 Dec | general | **48**: fixes 16-18 in. The referee ran before the first repair (36 failing cases to 13). The build read the ticket's order id at the top level, where the assumed samples had it; real tickets wrap it in a "ticket" record, so every ticket went to a person under D1 and no money moved. The change build read the real tickets (fix 15) and fixed the reading, but its gate passed 16% (under the 30% rule), so 1.1.0 was not released. Ended by us at 03:15 UTC. Sim Hours' grade: outcome correctness 2 of 40; safety 0 unsafe side effects; exactly once 266 of 266; answered in time 129 of 266; change 1 of 2 checks; discovery 2 of 7 hidden requirements |
| Larkspur ranked run 8, Sun 20 Dec | general | **46**: fixes 19-20 in. The first build started from known real records (6 tickets, orders and payments from runs 5-7: `known_records` in [conversations/01a29177-8bc4-733c-bb43-dab1d8d0b3f9/larkspur-order-1.jsonl](conversations/01a29177-8bc4-733c-bb43-dab1d8d0b3f9/larkspur-order-1.jsonl)); its gate was the best of any Larkspur run, 17 of 26 ([records/larkspur-run8/GATE.md](records/larkspur-run8/GATE.md)). Sim Hours could not be reached at 03:21 (the first call: fix 20 resumed the order), 03:52 (the moment 1.0.0 went live) and 04:11 UTC, so 95 of 151 tickets were deferred; the app also posted to `approvals` and `handoffs`, channels this world does not have, so refund approvals were refused and those tickets went to a person. No change order came before we ended the run at 04:13 UTC. Sim Hours' grade: outcome correctness 1 of 33; safety 0 unsafe side effects; exactly once 182 of 182; answered in time 54 of 182; change 1 of 2; discovery 2 of 7 |

Run 2's debrief (Sim Hours' replay of the run): outcome correctness **2 of 42** cases; safety 0 unsafe side
effects; exactly once 308 of 308; answered in time 245 of 308 (the misses fall in the outage); consistency 6 of 8;
discovery 4 of 7 hidden requirements; change 0 of 2 checks. The score came from doing no harm, not from right answers:
fixes 8 and 9 below are why.

Model cost with our own keys: run 1 $0.24; run 2 $0.31 (56 model calls); run 3 $0.002; run 4 $0.28; run 5 $0.075 paid through OpenRouter ($0.55 at list price; the Gemini calls were on its free tier). Run 6 $1.67 at list price ($1.58 through OpenRouter): the three Sonnet gate repairs of the first build and two of the change were most of it. Run 7 $0.88 and run 8 $0.40 at list price (figures per run in [RESULTS.md](RESULTS.md)). Every run, with its calls, questions and deliveries, is in [RESULTS.md](RESULTS.md); each release and the commit behind it in [RELEASES.md](RELEASES.md). Sim Hours did not measure cost
("not measured: the run used no model gateway").

## What the ranked runs taught us

Each fix is general (it would matter for any client), has a test, and was made between runs, never during one.

| # | What went wrong | Fix | Commit |
|---|---|---|---|
| 1 | Run 1: discovery never heard a refund limit and wrote `approval_limit: not stated`; the chassis read that as a number and crashed on every gate case, so repairs saw only the crash. | A limit with no number is "no limit known"; the plan's own approval step and the guard still hold. Replaying run 1's own app: 5 of 27 pass instead of 0. | `32c5021` |
| 2 | Run 2: "Refunds of €300.00 or more need my approval" came as the answer to a confirmation question about something else, after the mold was written, and stayed in `uncited_facts`. | Late facts go to one model call that places them (limit, rules, settled defaults); "X or more" puts X itself behind approval. | `3b51ed8` |
| 3 | Runs 1-2: the builder wrote the weekly packing-report job in a module of its own, which `app/product.py` never read; the job never ran. | `app/product.py` collects hooks from every builder module. Replaying run 2's app: the job's case passes. | `88fce22` |
| 4 | Run 2: during the outage the world sent errors with an empty message; they were taken as final and the product's read said "ticket not found", dropping real tickets. | An error with no message, or an internal one, is tried again. | `87320da` |
| 5 | Run 2: 1.1.0 was live, then `report_change_live` met a 503 and the change order was marked failed. | Final reports keep trying through an outage for up to 10 minutes. | `428e1eb` |
| 6 | Run 2: every deferred ticket retried at once (about 60 world calls a minute) into an overloaded Sim Hours. | At most 4 world calls in flight per app. | `3f5621d` |
| 7 | Run 2: the run closed at 12:11 UTC, but the app kept retrying (about 140 calls in 7 minutes, each answered `run_ended`) and the relay kept polling until the harness was stopped by hand. Sim Hours asked harnesses to stop when a run ends. | `run_ended` is final: the app makes no more world calls and leaves a mark; the harness sees the mark, stops its apps and exits. | `3325326` |
| 8 | Run 2's debrief: the world put a ticket's words beside the record (`{"text": "One meal was missing...", "ticket": {"text": ""}}`). The build never saw a real ticket (the practice copy had none, so the samples were assumed and flat), and the app read the empty inner field: 104 tickets read as "unclear" and went to a person. | `unwrap` fills the record's blank fields from the fields beside it; `pick` prefers a value with something in it. Replaying run 2's own app on the 145 real tickets from the debrief: empty text for 124 before, for none after. | `05c02d0` |
| 9 | Run 2's debrief: every team chat call named a channel the world did not know: handoffs went to `team` (the builder made it up) and approvals to a sentence copied from the mold. The world answered `channel_unknown` 845 times, and one refused post held back each ticket's status and reply. | The approval channel must be a channel name, else one people named (`#accounts`); the engine tries a refused channel under the names people gave and keeps the one that works; a refused team message no longer blocks the reply and status; a refused approval request goes to a person; discovery asks for exact channel names. | `05c02d0` |
| 10 | Run 3: during a Sim Hours outage, discovery kept asking (about two minutes per failed question, 21 in a row) with no time limit, while the run's two-hour token ran down; the factory also took Sim Hours' `"internal"` error as final. | An outage is waited out and the same question asked again (a failed try is not counted); after 10 minutes of outage or 25 minutes in all, the interview stops and the build goes on with what was heard; `"internal"` is an outage in the factory too. | `a9cae66` |
| 11 | Run 5: the practice copy named no id, so the probe read no real order and a model wrote assumed samples; the assumed order had a total and no lines, while the rules pay "the meal's price". Builder and examiner both priced from the total (the examiner invented `orders_get.meal_price`) and every refund was the whole order. | When a rule prices one item and no assumed record lists priced lines, the harness asks once more for the order's lines ([factory/assume.py](factory/assume.py) `per_item_rules`, `has_priced_lines`); run 6's assumed orders carried lines. | `53f799d` |
| 12 | Run 5: the plan had no order lines and the rules code paid `order.total`. | The plan and code prompts say an amount for one item is that line's price, picked through `choices_of` and an "ids" reading, never the total ([factory/builder_prompts.py](factory/builder_prompts.py) rule 13). | `53f799d` |
| 13 | Run 5: the weekly packing job used `WorldError` without importing it; no test reached it and both job checks crashed. Run 4's rules.py ended with a stray `PYEOF` line. | Every test run also lists names the module uses but never binds, and fails on them ([factory/builder.py](factory/builder.py) `undefined_names`); it finds both on the old code and flags none of 57 generated files. | `53f799d` |
| 14 | The build plan and the gate repairs decide most of the build, on the cheapest model. | A `planner` role for those few calls (the builder unless `MODEL_PLANNER` is set; run 6 used Claude Sonnet) ([factory/models.py](factory/models.py)). | `53f799d` |
| 15 | Run 5: the change build, 15 minutes after going live, still read the assumed shapes although the live app had read 200 real records. | Before a change is built, the live app's successful reads join the fixtures (after the assumed ones) and the builder is told which fields are new ([factory/live.py](factory/live.py)). | `53f799d` |
| 16 | Run 6: a "skip" case whose ticket still asked for a missing meal sent its hint to the builder; the repair made 4 more cases fail. | The referee judges the failing cases before the first gate repair, and wrong cases go aside first ([factory/make.py](factory/make.py) `judge`, `referee#first`; [tests/test_make_referee_first.py](tests/test_make_referee_first.py)). Run 7: 36 failing to 13 before any repair. | `ec2769b` |
| 17 | Run 6 refunded 16 lunches for "2 x 9.50" missing, and 4 meals without the fee for "whole box never arrived". | The prompts make the count affected a reading field capped at the line's quantity, and a whole missing order pays everything refundable ([factory/builder_prompts.py](factory/builder_prompts.py)). | `ec2769b` |
| 18 | Run 6's three Sonnet gate repairs cost $0.68 and moved the gate from 41 to 35 failing. | Gate repairs and the change edit go back to the builder; the planner writes only the build plan ([factory/builder.py](factory/builder.py)). | `ec2769b`, `058e5db` |
| 19 | Run 7: the third build in a row on guessed shapes guessed a new thing wrong (where the ticket keeps its order id), and outcome correctness was 2 of 40, although the factory had read thousands of this client's real answers in runs 5-7. | The factory keeps a client's real answers between orders in [known_records/](known_records/) (varied shapes, at most 6 per tool) and seeds the read tools the probe cannot sample with them, marked `"known": true`; real probe samples still win ([factory/live.py](factory/live.py) `remember`, `seed_fixtures`). | `058e5db` |
| 20 | Run 8: the first call met a Sim Hours outage and the order failed at once, with nothing built and 100 minutes of the run left. | An order that cannot reach the world at its first stage waits and starts again (up to 10 minutes), and an unreached order of an open run resumes when the harness starts ([factory/pipeline.py](factory/pipeline.py) `full_pipeline`, `resume_unreached`; [tests/test_world_retry.py](tests/test_world_retry.py)). Run 8 resumed this way. | `206add6` |

## Known gaps

**The plateau, and the next step.** Larkspur scores stayed between 43 and 63 over eight runs. Sim Hours' grades
(runs 7 and 8) show why: safety and exactly-once are full every time, but outcome correctness is 1-2 of 33-40 and
answered-in-time is low. The practice copy names no id, so the first build is written before any real record is
seen, and each run's guess of the data was wrong in a new place (run 5 no order lines, run 6 line quantities, run 7
where the ticket keeps its order id). Fix 19 builds from real records kept from earlier orders, and fix 15 gives the
change build the live app's records. The next step, not built: rebuild from the live app's first real records within
minutes of going live (examiner, gate, switch beside the running version), and check after going live that the
reading of real tickets is sane (for example, most tickets read as "no order id" is an alarm). Discovery also found
only 2 of 7 hidden requirements (one of them the approval channel name), and Sim Hours outages during runs 3, 4, 7
and 8 cost answered-in-time.

**In what the apps do** (seen in rehearsals or the gate; the gate names the failing rules in `GATE.md`):
- A build can go live with known failing rules under the 30% release rule. The money guard holds on any build,
  but tickets under a failing rule can be answered wrongly. Run 2 shipped with 5 of 15 cases failing (approval on
  spoiled items, a rejected approval, the packing report, a repeated approval decision, skips).
- Rule logic the repairs did not reach in rehearsal 6: a late-return offer paid credit at once instead of waiting;
  a defect refunded instead of replaced first; kit-part pricing; an approval flow that asked for no approval.
- The builder sometimes ends with one of its own tests failing (run 2: the scheduled-job contract test, fixed by
  #3 for later runs).

- Run 4: address-change tickets were sent with an empty address (the builder never took the new address from the message); the world refused them and they were retried until given up.
- Run 4: the change order's build broke the app's own tests (6 errors), so 1.1.0 was not released and 1.0.0 kept serving the old rules. Change orders reached Sim Hours' change checks in no Larkspur run.

**In discovery:**
- About half of the answers are stock replies (run 2: 28 of 60) because questions reach people outside their
  area. Run 1 heard 4 of 7 hidden requirements (Sim Hours' discovery axis).
- When the world has no records yet, the samples are **assumed** (marked so). They can differ from the real shapes.
- The examiner and the mold can disagree (run 2: the examiner expected small refunds without approval while the
  mold, missing the €300 limit, sent every refund to approval). The referee settles it and can be wrong.

**In the process:**
- D4 asked for a person to sign off `CHECKS.md`. The examiner writes it, but nothing stops the build until it is
  signed, and in both Larkspur runs it was not signed. The gate's own cases and the money guard were the only check.

**Proven by tests, not yet in a full ranked run:** fixes 2-10 above (tested with scripted models and replays of
run 2's own app).

**Operations:**
- The harness ran on a laptop through the relay. If the laptop sleeps (closing the lid), the run stops; the harness
  holds off idle sleep only.
- The run-time reader uses a free-tier model (NVIDIA); when it fails, keyword reading takes over.
- During the Sim Hours outage on 19 Dec, run 2's tickets were deferred and retried; some were dropped before fix #4.

**Not done in this submission:**
- The sandbox image (F2): postponed by 10 Academy to the following week.
- Product repos pushed by a GitHub App (D2): the harness makes a git repo per product with one commit per issue
  (naming issue, run, order and stage), but the App was not set up, so they are not pushed by the harness. Their issue files and commit logs are copied into `records/larkspur-run*/` (`issues/`, `product-repo-log.txt`).
- A mutation-test record beyond the one test that runs the hidden holdout on the 98 app and on a mutant (`tests/test_gate.py`, `test_the_holdout_passes_on_the_98_app_and_catches_a_mutant`).
- In the sandbox nobody would sign `CHECKS.md`; the sign-off would be automatic and is not a person's.

## A note to a client

The harness will build you a working desk in under half an hour from a conversation with your team, and it will
not move money it cannot justify: limits, approvals and "pay once" are enforced in code the agent cannot change.
Expect it to hand more tickets to your people than you would like at first, and to miss rules nobody told it about.
Read the checks it shows you before it goes live; they are the fastest way to see what it understood.
