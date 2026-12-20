# halden-factory: design

A delivery harness. Sim Hours sends it an order from a client it has never seen. The harness interviews the
client's people, writes down what it learned (the **mold**), has a coding agent build the app on a harness-owned
skeleton (the **chassis**), tests the app with checks the builder never sees, releases it, answers the live shift's
requests through it, and swaps in a new version when a change order arrives mid-shift.

One Python service. The factory is the control plane: Sim Hours, discovery, build, gate, release. Each released app
version is its own small web server, one process per version: the data plane. Longer notes:
[ARCHITECTURE.md](ARCHITECTURE.md) (the first design; some parts changed, as listed below).

## Seven rules the design keeps

| # | Rule | Where it lives |
|---|---|---|
| 1 | **Code decides money; a model only reads.** A model turns the customer's message into fixed fields; plain code does dates, amounts and limits. | the chassis engine ([chassis/engine.py](chassis/engine.py)); the product's pure `decide()` |
| 2 | **Exactly once, twice over.** The front door remembers each `request_id`; the app claims a business key (for example `refund:<order>:<line>`) before calling the world and sends it as the `idempotency_key`. | [factory/frontdoor.py](factory/frontdoor.py), [chassis/store.py](chassis/store.py) |
| 3 | **The harness owns the chassis; the agent writes only the business rules.** Retries, keys, the money guard and approvals are harness code, copied into each app and hash-checked by the gate. | [chassis/](chassis/), [factory/chassis_kit.py](factory/chassis_kit.py) |
| 4 | **Checks are hidden from the builder and written by a different model family.** The builder gets only rule-level hints ("R6: paid more than the rule allows"), never a case. | [factory/examiner.py](factory/examiner.py), [factory/gate.py](factory/gate.py) |
| 5 | **Policies carry dates.** A request uses the policy in force when it was opened, so a change order applies cleanly and a re-sent old ticket gets the same answer. | [chassis/policy.py](chassis/policy.py), [factory/change.py](factory/change.py) |
| 6 | **Every figure comes from a log.** Each model call is logged (no prompt text); a stage's ledger row is the sum of its calls. | [factory/models.py](factory/models.py), `ledger/` |
| 7 | **People approve the checks; agents write the code.** The examiner writes `CHECKS.md` for a person to sign off (D4). Today the build does not wait for it (a gap: see CLAIMS.md). | [factory/examiner.py](factory/examiner.py) |

## A new client, start to finish (the general path)

[factory/general.py](factory/general.py). No template, no question list, no client checks: everything comes from
the order and the world.

```
submit_order ─> world ─> probe ─> discovery ─> assume ─> make ───────────────────────────> deploy ─> live
                tools    read-only  up to 60     example   build ∥ examine ─> gate ─> repairs     own     mark_build_
                and      samples    questions;   records   (builder)  (other   (end to  from       process complete
                view     of each    mold with    when the             family)  end,     hints;     and port
                         read tool  sources      world has                     money    referee;
                                    and defaults no samples                    ×3)      release rule
```

1. **world, probe** ([factory/probe.py](factory/probe.py)): list the tools, read real records from the practice
   copy (read-only, never fails the order).
2. **discovery** ([factory/discovery.py](factory/discovery.py)): a model plans questions from the brief; people
   are asked (60 at most); stock replies lead to the topics people name; the riskiest defaults are confirmed.
   The **mold** ([factory/mold.py](factory/mold.py)) cites the answer behind every rule; a number must appear in
   its source; a rule nobody stated becomes a marked default with a reason. Facts heard in the confirmation
   round are folded in too.
3. **assume** ([factory/assume.py](factory/assume.py)): when the world has no records to read yet, one model call
   writes a small linked example world, every record marked `assumed`, so the builder and the examiner agree on
   shapes.
4. **make** ([factory/make.py](factory/make.py)):
   - the **builder** ([factory/builder.py](factory/builder.py)), our own agent loop in a file jail: analyse the
     mold into a plan, then one issue at a time (code, tests, up to 2 repairs), then verify and up to 3 repairs;
   - the **examiner**, at the same time, on another model family: cases as data from the mold and the samples,
     written to `CHECKS.md` for the person;
   - the **gate** ([factory/gate_runner.py](factory/gate_runner.py)): chassis hash, then every case end to end in
     its own process against a fake world; money cases 3 times (clean, outage, failed writes); invariants on
     every run (keys, nothing above what is left, approvals, repeats, injection twins);
   - up to 3 repair rounds from hints, then a **referee** model sets aside cases it finds wrong (recorded).
   - **Release rule:** the gate passes, or, with the chassis intact and no money invariant broken, at least 30%
     of cases pass (`FACTORY_RELEASE_MIN_SHARE`; `FACTORY_RELEASE=strict` turns this off). An order with no app
     fails every delivery; the chassis guard holds on any build.
5. **deploy, live:** the app runs as its own process; the live pointer names it; the router
   ([factory/router.py](factory/router.py)) sends each delivery there.

## Where things live: checks, product repos, records

**The checks are in this harness repository, never in a product repository.** The builder works in the product repo and
cannot read them (the jail in [factory/builder.py](factory/builder.py) refuses any path outside it).
- **Per run, written by the examiner:** `data/products/<product>/make/examiner/` (`cases.json`, `CHECKS.md`) and the gate's
  record `data/products/<product>/make/gate/` (`gate.json`, `GATE.md`). `data/` is the harness's working state and is
  git-ignored; the copies kept for each Larkspur ranked run are in [records/](records/) (`CHECKS.md`, `GATE.md`, `mold.yaml`,
  `MOLD.md` per run).
- **The Halden checks a person approved** (template path, interim): [checks/CHECKS.md](checks/CHECKS.md), with the hidden
  holdout used in rehearsals ([checks/halden_holdout.py](checks/halden_holdout.py)) and the fake world
  ([checks/fake_world.py](checks/fake_world.py)).
- **The code that runs them:** [factory/gate.py](factory/gate.py) and [factory/gate_runner.py](factory/gate_runner.py) (each
  case end to end in its own process, against the chassis's fake world), the release rule in
  [factory/general.py](factory/general.py) (`release_decision`).

**Product repositories and issues.** For every product the harness makes a git repository
(`workspace/products/<product>/`) under its own identity, `halden-factory <factory@halden-factory.invalid>`: the build plan
becomes issue files (`issues/0001-...md`), and every commit names its issue, run, order, stage and model (for example
`Repair from the gate (D2, D3, ...) (#7)` / `run=01a28f60-... order=larkspur-order-1 stage=repair model=gemini-3.5-flash-lite`).
A release is a commit sha reported to Sim Hours (`mark_build_complete`, `report_change_live`; see [RELEASES.md](RELEASES.md)).
These repositories are **not pushed** to GitHub: the GitHub App that would own them (D2) was not set up. The issue files
and the full commit log of each Larkspur run's product repo are copied into [records/](records/) (`issues/`,
`product-repo-log.txt`).

**Records.** [conversations/](conversations/) (discovery, every question and answer, per run), [ledger/](ledger/) (one row
per stage run, and every model call without its prompt), [deliveries/](deliveries/) (every request a live product
answered, with the version that served it), [RELEASES.md](RELEASES.md) and [RESULTS.md](RESULTS.md) (both written from
those files by [scripts/make_results.py](scripts/make_results.py)).


**Known records** ([known_records/](known_records/)): real answers from a client's systems, kept between orders (at most 6 varied samples per read tool; [factory/live.py](factory/live.py) `remember`). When the probe cannot read a tool (no id to start from), the next order's fixtures start from these, marked `"known": true`, instead of assumed samples (fix 19).

## A change order while live

[factory/change.py](factory/change.py), `change_order` in [factory/general.py](factory/general.py): new requests
are held; a model turns the change text into a new policy version from the order's time; numbers only take the
fast path, anything else goes back to the builder; the examiner writes change cases and the old cases move to just
before the change; the gate runs; v2 starts beside v1; the pointer switches in one write; held requests go to v2;
v1 drains and retires; `report_change_live`. If any step fails, v1 keeps serving.

## Models, by role

[factory/models.py](factory/models.py) routes by role, not by model name: `strong` (planning, discovery, the mold),
`builder`, `examiner` (a different family from the builder's), `reader` (customer messages at run time), `cheap`.
Sources in order: the order's model gateway, the sandbox's, our own keys. `MODEL_<ROLE>` names a model;
`MODEL_<ROLE>_FALLBACK` and `MODEL_FALLBACK` give stand-ins. Failures it handles: a provider's content filter,
"grammar too large", an answer cut off mid-JSON, a bare list for an object. Each routing change, with its reason and
measured effect: [docs/ROUTING.md](docs/ROUTING.md).

## What changed from the first design, and why

- **No Pi builder, no template on Friday:** our own agent loop on a chassis replaced both (one less dependency; the
  chassis carries the parts that must not go wrong).
- **The referee and the 30% release rule:** in rehearsal the examiner was wrong about as often as the builder; with
  no rule for that, a good build never shipped. Both are recorded in `GATE.md`.
- **Assumed samples:** a new client's world starts empty (nothing names an id before the first ticket), so the
  builder and examiner guessed shapes differently.
- **Six fixes from the 19 Dec ranked runs**, each with a test: [CLAIMS.md](CLAIMS.md), "What the ranked runs
  taught us".
- **Sandbox image (F2):** postponed by 10 Academy to the following week; not part of this submission.
