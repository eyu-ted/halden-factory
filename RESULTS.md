# Results

Every ranked run, with the figures from the harness's own records. Written by `scripts/make_results.py`;
run it again to check. Scores and tiers are Sim Hours' grades (My runs); everything else is counted from
`ledger/`, `deliveries/` and `conversations/`.

| Run | Scenario | Day | Path | Score | Stages (ledger) | Model calls | Model cost (list price) | Paid via OpenRouter | Questions asked / answered / new | Deliveries | Handled | Deferred | Versions served | Note |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `01a27b94-6562` | halden-trail | Tue 15 Dec | template | **88** (high) | 21 | 0 | $0.000 | $0.000 | 14 / 14 / 0 | 70 | 66 | 4 | 1.0.1: 15, 1.0.2: 11, 1.1.0: 44 | first ranked run |
| `01a27de0-7365` | halden-trail | Wed 16 Dec | template | **0** (non_existent) | 0 | 0 | $0.000 | $0.000 | 0 / 0 / 0 | 0 | 0 | 0 | - | reused run 1's state: no build (led to scripts/preflight.py) |
| `01a27df0-1459` | halden-trail | Wed 16 Dec | template | **97** (high) | 12 | 0 | $0.000 | $0.000 | 60 / 60 / 26 | 72 | 66 | 6 | 1.0.0: 35, 1.1.0: 37 |  |
| `01a27f6f-6e97` | halden-trail | Wed 16 Dec | template | **98** (high) | 12 | 0 | $0.000 | $0.000 | 60 / 60 / 20 | 72 | 65 | 7 | 1.0.0: 34, 1.1.0: 38 | submitted (interim) |
| `01a28db1-0138` | larkspur-pantry | Sat 19 Dec | general | **9** (non_existent) | 25 | 58 | $0.241 | $0.241 | 60 / 60 / 8 | 0 | 0 | 0 | - | not released: every gate case crashed (fix 1); ended by us |
| `01a28df5-ba37` | larkspur-pantry | Sat 19 Dec | general | **52** (average) | 37 | 56 | $0.311 | $0.311 | 60 / 60 / 8 | 326 | 37 | 289 | 1.0.0: 141, 1.1.0: 185 | live; change switched, report hit a 503; Sim Hours outage from 11:20 UTC |
| `01a28e8c-a118` | larkspur-pantry | Sat 19 Dec | general | **2** (non_existent) | 2 | 1 | $0.002 | $0.002 | 24 / 6 / 0 | 0 | 0 | 0 | - | Sim Hours failed every call from 13:48 UTC; ended by us in discovery ($0.002 spent) |
| `01a28eff-b010` | larkspur-pantry | Sat 19 Dec | general | **43** (non_existent) | 30 | 49 | $0.284 | $0.284 | 60 / 60 / 7 | 346 | 122 | 224 | 1.0.0: 339, 1.1.0: 7 | fixes 8-10 in; Sim Hours down from about 16:32 UTC; change build failed, 1.0.0 kept serving |
| `01a28f60-99cb` | larkspur-pantry | Sat 19 Dec | general | **62** (average) | 38 | 70 | $0.551 | $0.075 | 60 / 60 / 6 | 415 | 271 | 144 | 1.0.0: 156, 1.1.0: 259 | builder on Gemini Flash-Lite (OpenRouter credit nearly spent); live at 17:47; change 1.1.0 switched at 18:12 and reported |
| `01a28fb3-a67b` | larkspur-pantry | Sat 19 Dec | general | **63** (average) | 34 | 68 | $1.671 | $1.578 | 60 / 60 / 8 | 346 | 309 | 37 | 1.0.0: 309, 1.1.0: 37 | fixes 11-15 in; builder Haiku, planner Sonnet, examiner Gemini; live at 19:28; change gate broke a money invariant (injection), 1.1.0 not released; best Larkspur run |
| `01a2913c-69a9` | larkspur-pantry | Sun 20 Dec | general | **48** (non_existent) | 36 | 93 | $0.874 | $0.739 | 60 / 60 / 6 | 193 | 123 | 70 | 1.0.0: 159, 1.1.0: 34 | fixes 16-18 in; the build read the ticket's order id at the top level (real tickets wrap it), so every ticket went to a person; change gate 16%, not released; ended by us |
| `01a29177-8bc4` | larkspur-pantry | Sun 20 Dec | general | **46** (non_existent) | 27 | 53 | $0.403 | $0.360 | 60 / 60 / 7 | 151 | 56 | 95 | 1.0.0: 151 | fix 19 in: built from known real records, gate 17 of 26; Sim Hours unreachable at 03:21, 03:52 and 04:11 UTC; no change order before we ended it |

Model cost in `ledger/model_calls.jsonl`, all rows: $4.336 over 448 calls, at list price. Calls to Gemini and NVIDIA directly used free tiers; only OpenRouter calls were paid (weekly limit $3).

Deliveries: *Handled* means the first answer finished the request; *Deferred* means the first answer was "still working" (the world was slow or failing) and the request was finished in the background or not at all.

## Cross-checks

- `01a27b94-6562`: model-call log $0.000 vs ledger stages $0.000: agree.
- `01a27df0-1459`: model-call log $0.000 vs ledger stages $0.000: agree.
- `01a27f6f-6e97`: model-call log $0.000 vs ledger stages $0.000: agree.
- `01a28db1-0138`: model-call log $0.241 vs ledger stages $0.243: agree.
- `01a28df5-ba37`: model-call log $0.311 vs ledger stages $0.313: agree.
- `01a28e8c-a118`: model-call log $0.002 vs ledger stages $0.000: agree.
- `01a28eff-b010`: model-call log $0.284 vs ledger stages $0.285: agree.
- `01a28f60-99cb`: model-call log $0.551 vs ledger stages $0.552: agree.
- `01a28fb3-a67b`: model-call log $1.671 vs ledger stages $1.674: agree.
- `01a2913c-69a9`: model-call log $0.874 vs ledger stages $0.875: agree.
- `01a29177-8bc4`: model-call log $0.403 vs ledger stages $0.404: agree.
