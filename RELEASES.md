# Releases

Each release the harness made for a ranked run: the version, the commit it was built from (from the
ledger's `release` / `report_change_live` rows) and how many requests each version served (from
`deliveries/<run>.jsonl`, field `served_by_version`). Written by `scripts/make_results.py`.

## `01a27b94-6562-7035-8758-4a2b549b490c` (halden-trail, Tue 15 Dec)

| Stage | What it is | Outcome | Commit |
|---|---|---|---|
| release | first release (mark_build_complete) | error: WorldError: mark_build_complete: {"ok": false, "data": null, "error": {"code": "invalid_args", "message": "mark_b | `df5d888a1198` |
| release | first release (mark_build_complete) | ok | `7c541909c858` |
| report_change_live | change order live | ok | `a84103200c2b` |

Requests served, by version (deliveries): 1.0.1: 15, 1.0.2: 11, 1.1.0: 44.

## `01a27de0-7365-74d8-84d0-9025cc44d53a` (halden-trail, Wed 16 Dec)

No ledger rows for this run.

Requests served, by version (deliveries): none (no live traffic in this run).

## `01a27df0-1459-70cd-98b9-2bf751762860` (halden-trail, Wed 16 Dec)

| Stage | What it is | Outcome | Commit |
|---|---|---|---|
| release | first release (mark_build_complete) | ok | `b87c7ac348af` |
| report_change_live | change order live | ok | `dee16856e765` |

Requests served, by version (deliveries): 1.0.0: 35, 1.1.0: 37.

## `01a27f6f-6e97-7063-a693-b97768cf4e55` (halden-trail, Wed 16 Dec)

| Stage | What it is | Outcome | Commit |
|---|---|---|---|
| release | first release (mark_build_complete) | ok | `720ee1016931` |
| report_change_live | change order live | ok | `640904260fea` |

Requests served, by version (deliveries): 1.0.0: 34, 1.1.0: 38.

## `01a28db1-0138-70bf-bef5-e2d3371e2ac9` (larkspur-pantry, Sat 19 Dec)

No release (the run ended before one).

Requests served, by version (deliveries): none (no live traffic in this run).

## `01a28df5-ba37-7085-af0f-20409afb7760` (larkspur-pantry, Sat 19 Dec)

| Stage | What it is | Outcome | Commit |
|---|---|---|---|
| release | first release (mark_build_complete) | ok | `ba39dd2a0eb3` |
| report_change_live | change order live | error: WorldError: HTTP 503 | `730c0b2367f7` |

Requests served, by version (deliveries): 1.0.0: 141, 1.1.0: 185.

## `01a28e8c-a118-70ba-9f08-5234a273fbb5` (larkspur-pantry, Sat 19 Dec)

No release (the run ended before one).

Requests served, by version (deliveries): none (no live traffic in this run).

## `01a28eff-b010-775f-a268-828ff166a627` (larkspur-pantry, Sat 19 Dec)

| Stage | What it is | Outcome | Commit |
|---|---|---|---|
| release | first release (mark_build_complete) | ok | `35b20b64f799` |

Requests served, by version (deliveries): 1.0.0: 339, 1.1.0: 7.

## `01a28f60-99cb-7655-a0e0-4600cf3c27fa` (larkspur-pantry, Sat 19 Dec)

| Stage | What it is | Outcome | Commit |
|---|---|---|---|
| release | first release (mark_build_complete) | ok | `f92a90d2d0e0` |
| report_change_live | change order live | ok | `772238e948ef` |

Requests served, by version (deliveries): 1.0.0: 156, 1.1.0: 259.

## `01a28fb3-a67b-715a-80a0-9ded89115ee6` (larkspur-pantry, Sat 19 Dec)

| Stage | What it is | Outcome | Commit |
|---|---|---|---|
| release | first release (mark_build_complete) | ok | `0bbac6460b72` |

Requests served, by version (deliveries): 1.0.0: 309, 1.1.0: 37.

## `01a2913c-69a9-708f-befe-3321929d3ba4` (larkspur-pantry, Sun 20 Dec)

| Stage | What it is | Outcome | Commit |
|---|---|---|---|
| release | first release (mark_build_complete) | ok | `f105a29a75bf` |

Requests served, by version (deliveries): 1.0.0: 159, 1.1.0: 34.

## `01a29177-8bc4-733c-bb43-dab1d8d0b3f9` (larkspur-pantry, Sun 20 Dec)

| Stage | What it is | Outcome | Commit |
|---|---|---|---|
| release | first release (mark_build_complete) | ok | `6bd0540921b4` |

Requests served, by version (deliveries): 1.0.0: 151.

