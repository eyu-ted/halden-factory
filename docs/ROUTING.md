# Routing changes, with their reasons and measured effects

Routing is by role (factory/models.py): strong, builder, examiner (a different family from the builder), reader,
cheap. A source's models fill the roles by name; `MODEL_<ROLE>` overrides one; `MODEL_<ROLE>_FALLBACK` and
`MODEL_FALLBACK` name stand-ins for when a model gives up. Every figure below comes from the call logs
(`data/replay/*/logs/model_calls.jsonl`), summed by `python scripts/routing_report.py <folders>`. Costs are at list
price (factory/prices.yaml). The Gemini and NVIDIA free tiers cost nothing in fact.

## Change 1 (Fri 18 Dec): the builder from Gemini 3.5 Flash Lite to Claude Haiku 5.5 (OpenRouter)

**Before.** Phase 5's builds used Gemini 3.5 Flash Lite on the free tier for the strong and builder roles. The
examiner used NVIDIA Nemotron, a different family.

**What went wrong (measured, 8 runs: build-102406/102845/103245, make-1 to make-5):**

| Model | Work | Calls | Answered | Failed | Median latency |
|---|---|---|---|---|---|
| gemini-3.5-flash-lite | code | 37 | 36 | 1 unavailable | 8.8 s |
| gemini-3.5-flash-lite | analyse | 6 | 5 | 1 unavailable | 15.5 s |
| gemini-3.5-flash-lite | examine | 26 | 23 | 3 unavailable (503 "high demand", 6 tries each) | 13.6 s |
| nvidia/nemotron-3.5-lightning-30b-a3b | examine | 4 | 0 | 4 timeouts (242 s each) | 242 s |
| deepseek/deepseek-v4.1-flash | all | 21 | 4 | 16 cut off while thinking | 51-65 s |
| anthropic/claude-haiku-5.5 | code | 16 | 13 | 3 cut off while thinking (now retried with less thinking) | 35 s |

Two failures decided it:
- make-1 was blocked because the free Gemini tier answered 503 six times in a row on the analyse step. The build
  failed with no model fault in our code.
- Nemotron as examiner timed out on all four of its long prompts.

**Why Haiku.**
- It answered every code step once three client bugs were fixed (below).
- It is a different family from the examiner.
- It is cheap: $0.10 / $0.50 per million tokens, about $0.006-0.009 per implement step.

DeepSeek v4.1 Flash, the other paid candidate, thought until the token limit on 16 of 21 calls at its default
effort.

**Three client bugs this exposed, each fixed in factory/models.py and tested in tests/test_models.py:**
1. **OpenRouter's own thinking control.** Haiku 5.5 on OpenRouter thinks adaptively: one implement step spent all
   16,000 output tokens on reasoning and gave no answer (replayed: `reasoning_tokens: 16000`, content empty). Our
   `reasoning_effort` field does not reach it, so OpenRouter calls now carry `reasoning: {"effort": "low"}`. The
   same step then answered: 7,818 reasoning tokens plus a 15,007-character answer, $0.009. After a cut-off the client
   retries with less thinking (low, then none) and remembers that per model.
2. **Strict structured output drops open fields.** With `json_schema`, Gemini wrote only declared keys, so the
   examiner's cases came back as `"money": [{}]` with empty payloads: make-4 had about 1 usable case per batch. Open
   schemas (cases, change plans) now go as JSON mode with the schema in the prompt (`loose_schema`). make-5's
   examiner wrote 56 cases, 0 dropped, every rule covered.
3. **A schema refusal learnt concurrently.** Parallel examiner calls each hit the same 400 ("schema not supported")
   and only one learnt it. 27 of Haiku's 41 examine calls were refused this way before the fix.

**After (make-6 and make-7: Haiku builds, Gemini examines, DeepSeek stands in):**

| Model | Work | Calls | Answered | Failed | Failovers away | Median latency | Cost |
|---|---|---|---|---|---|---|---|
| anthropic/claude-haiku-5.5 | analyse | 3 | 3 | 0 | 0 | 36.5 s | $0.018 |
| anthropic/claude-haiku-5.5 | code | 28 | 26 | 2 cut off while thinking | 0 | 21.9 s | $0.205 |
| anthropic/claude-haiku-5.5 | referee | 97 | 38 | 59 unusable answers (change 2) | 24 | 4.5 s | $0.060 |
| deepseek/deepseek-v4.1-flash | referee | 25 | 24 | 1 | 0 | 4.5 s | $0.011 |
| deepseek/deepseek-v4.1-flash | examine | 6 | 3 | 3 cut off | 0 | 37.1 s | $0.033 |
| gemini-3.5-flash-lite | examine | 10 | 7 | 3 unavailable (503) | 3 | 89.6 s | $0.054 |

Every build step answered. Both runs reached the gate (make-6: 88 calls, $0.17; make-7: 81 calls, $0.21).

## Change 2 (Fri 18 Dec): the referee's wording, and a content-filter refusal now fails over

**What went wrong.** 59 of Haiku's 97 referee answers in make-6 and make-7 were unusable. The JSON stopped partway
through the `work` field, after only 49 to 312 tokens, for example
`{"work": "Delivered 2026-12-08, return at 2026-12-14 is day 6, inside 30-day window (R1 full refund). Item`. The
client then asked the same question again, which failed the same way, and only then failed over to DeepSeek (24
times).

**The cause (probed 18 Dec, `scratchpad/ref_bisect.py`, about $0.01).** Replaying one referee call returned
`finish_reason: content_filter` (native reason `refusal`) and 0 tokens, from three providers (Azure, Google,
Claude Platform on AWS). The trigger was one sentence of the referee's system prompt together with the JSON schema:
"Check the arithmetic yourself, step by step, in "work"." It reads like a request to copy out the model's reasoning.

| Variant (same case, same model) | Result |
|---|---|
| system prompt plus schema, as sent | refused, 0 tokens |
| without the system prompt | answered |
| without the schema | answered |
| without that sentence | answered |
| "Put the sums you checked in "work" (amounts and dates only, a few lines)." | answered |
| without the `work` field | answered |

**The fix.**
- The referee's prompt now uses the last wording that answered (factory/gate.py).
- `finish_reason: content_filter` is recorded as a refusal and fails over to the next model at once (factory/models.py,
  test `test_a_content_filter_refusal_is_not_asked_again`).
- An answer cut off by the token limit partway through its JSON now gets more room and less thinking, as one cut off
  before any text already did (test `test_json_cut_off_partway_gets_more_room_not_the_same_call`).
- `scripts/routing_report.py` now has a `referee` work kind and a `bad` column (unusable answers).

## Change 3 (Fri 18 Dec, evening): the examiner from the free Gemini tier to paid Gemini on OpenRouter

**What went wrong (rehearsal-4, `data/replay/rehearse-4`):** the examiner wrote 26 cases where make-5 wrote 56,
because no examiner model answered reliably.

| Model | Work | Calls | Answered | Failed | Median latency |
|---|---|---|---|---|---|
| gemini-3.5-flash-lite (free tier) | examine | 13 | 5 | 7 unavailable (503 "high demand", 6 tries each), 1 bare list | 86.0 s |
| deepseek/deepseek-v4.1-flash | examine | 14 | 4 | 4 cut off while thinking, 6 answered a bare list instead of `{"cases": [...]}` | 44.6 s |
| nvidia/nemotron-3.5-lightning-30b-a3b | examine | 3 | 0 | 3 timeouts (242 s) | 242 s |

**The change.**
- The examiner is now `google/gemini-3.5-flash-lite` through OpenRouter: the same model that wrote make-5's 56
  cases, on a paid route without the free tier's 503s ($0.30 / $2.50 per million tokens).
- The free tier and DeepSeek stand in for it (`--fallback gemini-3.5-flash-lite,deepseek/deepseek-v4.1-flash`).
- The family stays different from the builder (google against anthropic).
- A bare list where the schema wants one list field is now read as that field (`fit_list`, factory/models.py),
  so DeepSeek's 6 "bad" answers would have counted.

**After:** rehearsal-5 (see FINAL_PLAN row 8).

**Run-time routing.** A ranked order's `model_gateway`, when it has one, is the source (Sim Hours meters it), and the
roles come from its model list. The routing above is the fallback when an order has no gateway: Gemini and NVIDIA
free tiers, plus OpenRouter models only when `OPENROUTER_MODELS` and `MODEL_<ROLE>` name them (opt-in, on our own
$3/week key).
