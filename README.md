# halden-factory

A delivery harness for Sim Hours' Factory contract v1. It takes an order from a client it has never seen,
interviews the client's people, builds the app with a coding agent on a harness-owned skeleton, checks it with
hidden tests written by a different model family, releases it, runs the live shift through it, and applies a
change order mid-shift without dropping a request.

- How it works: [DESIGN.md](DESIGN.md) (two pages); the first, longer design: [ARCHITECTURE.md](ARCHITECTURE.md).
- What we claim, the evidence for each claim, and the known gaps: [CLAIMS.md](CLAIMS.md).
- Routing changes with measured effects: [docs/ROUTING.md](docs/ROUTING.md).

## Start it

Windows, Python 3.12 (the same steps work on Linux with `bin/` for `Scripts\`).

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m pytest -q tests                      # the harness's tests; no network, no model
cd examples\halden_on_chassis; ..\..\.venv\Scripts\python -m pytest -q; cd ..\..
```

Put the settings in `.env` (git-ignored; never commit it). Names only:

| Setting | What it is |
|---|---|
| `SIMHOURS_SIGNING_SECRET` | the endpoint's signing secret (HTTPS transport: every call is verified) |
| `SIMHOURS_RELAY_URL`, `SIMHOURS_RELAY_KEY` | relay transport: the harness connects out and long-polls its inbox (no public URL needed) |
| `PORT`, `HOST`, `PUBLIC_URL` | the front door (default `127.0.0.1:8080`, MCP at `/mcp`, health at `/health`) |
| `HARNESS_REPO_URL`, `PRODUCT_REPO_URL` | reported by `describe` and in each release |
| `FACTORY_PIPELINE=full` | run the whole pipeline (`probe` only records the world's tools) |
| `GEMINI_API_KEY`, `NVIDIA_API_KEY`, `OPENROUTER_API_KEY` | our own model keys, used when an order brings no model gateway |
| `OPENROUTER_MODELS`, `MODEL_<ROLE>`, `MODEL_FALLBACK` | which model fills which role (below) |

Then, in one terminal (exactly one harness at a time):

```powershell
.venv\Scripts\python -m factory                  # front door + relay worker; holds the PC awake while it runs
.venv\Scripts\python scripts\preflight.py        # in another terminal: READY before a ranked run
```

Stop the harness as soon as a run ends: an app that keeps calling with an expired token adds load on Sim Hours.

A full rehearsal against a fake world in the real Halden shapes, judged by a hidden holdout (spends model money,
about $0.35-0.50): `.venv\Scripts\python scripts\rehearse_general.py`.

### Settings that change behaviour

| Setting | Default | Effect |
|---|---|---|
| `FACTORY_PATH` | `general` | `template` uses the proven Halden desk instead of building from the order |
| `FACTORY_RELEASE_MIN_SHARE` | `0.3` | the share of gate cases a build must pass when the gate still fails after repairs and the referee |
| `FACTORY_RELEASE` | unset | `strict`: the gate must pass in full |
| `FACTORY_REPORT_PATIENCE_S` | `600` | how long `mark_build_complete` / `report_change_live` keep trying through a world outage |
| `CHASSIS_WORLD_MAX_IN_FLIGHT` | `4` | world calls an app makes at once |
| `RELAY_POLLERS` | `1` | relay inbox pollers |
| `KEEP_AWAKE` | on | `0` lets Windows sleep while the harness runs |

## Harnesses and models

**The builder is our own agent loop** ([factory/builder.py](factory/builder.py)): it plans issues from the mold
and writes code and tests one issue at a time inside a file jail, then repairs from test output. `describe` reports
it as `factory-builder (own agent loop, factory/builder.py)`. No third-party coding agent is used at run time.

Models are chosen by role ([factory/models.py](factory/models.py)). The settings Larkspur ranked runs 1-4 used:

| Role | Model | Source |
|---|---|---|
| strong (discovery, mold, plans) | Claude Haiku 5.5 | OpenRouter |
| builder | Claude Haiku 5.5 | OpenRouter |
| examiner (a different family) | Gemini 3.5 Flash Lite | OpenRouter (paid; the free tier answered 503 too often) |
| reader, cheap | NVIDIA Nemotron 3.5 Lightning | NVIDIA free tier |
| fallback | Gemini 3.5 Flash Lite (free), DeepSeek v4.1 Flash | Google, OpenRouter |

Ranked run 5 changed two roles, because the OpenRouter credit was nearly spent: **builder** Gemini 3.5 Flash Lite (Google, free tier) and **examiner** Claude Haiku 5.5 (OpenRouter), so the two stay in different families.

Runs 6-8 used **builder** Claude Haiku 5.5, **examiner** Gemini 3.5 Flash-Lite and a **planner** role (`MODEL_PLANNER`, Claude Sonnet 5.5) for the build plan; run 6 also used it for the gate repairs and the change edit. Each run's figures are in [RESULTS.md](RESULTS.md).

An order's `model_gateway`, when it has one, takes over every role, so Sim Hours meters the cost itself.

## Layout

| Path | What |
|---|---|
| `factory/` | the harness: front door, relay, pipeline, discovery, mold, probe, assume, builder, examiner, gate, change, router, models |
| `chassis/` | the app skeleton the harness copies into every product (read-only to the builder; hash-checked) |
| `product_template/` | the proven Halden desk (`FACTORY_PATH=template`) |
| `examples/halden_on_chassis/` | the Halden desk rebuilt on the chassis, with its tests |
| `checks/` | the Halden checks a person approved, and the hidden holdout used to judge rehearsals (never shown to the builder). Where every product's checks live: [DESIGN.md](DESIGN.md#where-things-live-checks-product-repos-records) |
| `scripts/` | preflight, rehearsals, replays, the fake Halden world and people, routing report, chassis sync |
| `tests/` | the harness's tests |
| `conversations/<run>/` | every discovery question and answer, per order |
| `ledger/` | one row per stage (model, tokens, cost, time, outcome, commit) and the model-call log |
| `deliveries/<run>.jsonl` | every delivery: request id, version that served it, status, time |
| `records/larkspur-run*/` | per Larkspur ranked run: the mold, the examiner's `CHECKS.md`, the gate's `GATE.md`, the product repo's issues and commit log |
| `RESULTS.md`, `RELEASES.md` | every ranked run and release, written from `ledger/`, `deliveries/` and `conversations/` by `scripts/make_results.py` |
| `CLAIMS.md` | what the harness claims, each with the file that shows it; known gaps |
| `data/`, `workspace/` | run state, product homes and product repos (git-ignored) |

## Credits

**Ours:** everything in `factory/`, `chassis/`, `scripts/`, `checks/`, `tests/`, `product_template/` and
`examples/`, written for this challenge (TRP2 weeks 1-2). The products are written by the harness at run time, not
by hand.

**Used, not ours:**
- Python libraries: `mcp` (MCP server), `starlette` and `uvicorn` (web), `httpx`, `pydantic`, `PyYAML`, `pytest`,
  `pytest-asyncio`, `google-genai` (the template desk's reader); versions in [requirements.txt](requirements.txt).
- Models: Anthropic Claude Haiku 5.5 and Google Gemini 3.5 Flash Lite (through OpenRouter), NVIDIA Nemotron,
  DeepSeek v4.1 Flash.
- Sim Hours (10 Academy): the Factory contract v1, the worlds, the relay, the grading.
- Claude Code (Anthropic) as an AI pair programmer while writing the harness.
