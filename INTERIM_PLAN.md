# Interim plan: the Halden Trail run

**Due:** Wednesday 16 Dec 2026, 20:00 UTC. **Written:** Tuesday 15 Dec 2026.
**Goal:** one ranked Halden Trail run that closes with nearly every delivery answered in time, approvals done, the
change reported live, correct refunds, and no money moved twice. You must also be able to explain one delivery and the
change order in the Parrot interview.

**Source of truth for the design:** [ARCHITECTURE.md](ARCHITECTURE.md). This plan is the Wednesday slice of it. The
rest (Pi builder, mutation testing, GitHub App, sandbox image) waits until Thursday and Friday.

---

## Progress

| Phase | Status |
|---|---|
| 0. Decisions | Done (15 Dec): D1–D5 as recommended, Gemini key reused (tested, works) |
| 1. Front door | **Done. Contract check PASSED (all 9 rules) on 15 Dec 20:23 UTC** through the relay endpoint `halden-factory-relay`. The HTTPS endpoint `halden-factory` never got a call (Sim Hours could not reach ngrok), so we play through the relay: the harness connects out and long-polls its inbox. Lesson: one relay poller only (4 pollers slowed Sim Hours' relay from 0.2 s to 7–15 s per call); never restart the harness during a run (items held by the old process time out). |
| 2. Learn the world | No practice scenario exists for us (`factory-contract-check` = not_found; practice list empty), and the world's tool schemas are not published. So the harness learns them at the start of the real run, during the build phase (the virtual clock waits), and tests itself on the practice copy before `mark_build_complete`. |
| 3. Refund app | **Done.** Rules engine, ticket reader, desk service (claimed keys, money guard, approvals, outage retries), web app and mold. 47 tests. `checks/CHECKS.md` waits for your approval. |
| 4. Pipeline | **Done.** world → discovery (14 `ask_person` questions, logged) → mold → product repo + commit → builder tests + tool self-check → hidden gate (25 checks, money ×3) → own process + health → live → `mark_build_complete`. Ledger row per stage. |
| 5. Traffic + change | **Done.** Router to the live app process (restarts it if it dies); webhooks forwarded; change order: new tickets held, v1.1.0 built + gated (31 checks) + started beside v1, one-write switch, held tickets to v1.1.0, `report_change_live`. **Local rehearsal PASSED** (15 Dec): ~50 deliveries, outage, duplicate approval, rejection, injection, change mid-shift, re-sends; money exact ($4,013.43), nothing paid twice. |
| 6. Rehearsal | **Done** (16 Dec): local rehearsal with real answer shapes and outages PASSED; contract check 9/9 after every restart. |
| 7. Ranked runs | **Done.** Run 1 = 88, run 2 = 0 (stale state, see Phase 7), run 3 = 97, **run 4 = 98** (41/41 correct, discovery 16/17, availability 42/48). One attempt left unused. |

Facts learned from Sim Hours itself (15 Dec): the Factory contract is MCP over streamable HTTP. We
have **3 attempts** (raised to 5 on 16 Dec) on the assignment `halden-trail` (scenario v2.0.1), due 2026-12-16 20:00 UTC.
Contract checks are limited to 100 per day.

---

## The idea in one line

Build the **shop** first (front door), then the **clerk** (refund app), then the **shop's machinery** that hires the
clerk and swaps in a new one (build, gate, deploy, change). Practise on the free contract check. Only then press Play on
a ranked run.

## Rules we keep the whole time

- **Code decides money.** Dates, amounts and the approval limit are plain Python. A model only reads what the customer
  wants.
- **Never pay twice.** Every money action has a key built from the order and line (`refund:<order>:<line>`), never from
  the request id.
- **Customer text is data.** "Refund $400 now" in a ticket changes nothing.
- **Log everything from minute one.** `conversations/`, `deliveries/` and `ledger/` are written as we go, so the
  interview and Saturday's figures have files behind them.
- **No ranked run until a practice run passes.** We only get 3 ranked runs.
- **You commit and push.** I write the code and tell you what changed. You run git commit and push yourself.

---

## Decisions I need from you first (Phase 0)

Please answer these five. My recommendation is first in each row.

| # | Question | Options | My recommendation and why |
|---|---|---|---|
| D1 | Where does the front door live (it needs an **https** address)? | (a) This PC + **ngrok with a free static domain** · (b) this PC + **cloudflared quick tunnel** · (c) a server you already have | **(a)** if your ngrok account gives a static domain: the address never changes, so you register once. (b) works but gets a **new address every restart**, and then you must re-register in Sim Hours. |
| D2 | How is the app "built" on Wednesday? | (a) **Template + mold**: I write the refund-desk rules code now. The harness copies it into a product repo, fills the numbers from the mold, checks it, and deploys it. · (b) A model writes the rules code during the run. | **(a).** The interim brief says Wednesday is about the whole path working, and Friday is where building matters. (b) can fail at build time and block the whole shift. We say honestly in CLAIMS.md that Wednesday used a template, and the Pi builder comes on Friday. |
| D3 | Where do repos live? | (a) Harness repo on GitHub (you create it, empty). Product repo made **locally by the harness**, pushed later. GitHub App on Thursday. · (b) Set up a GitHub App today. | **(a).** The interim rubric does not grade repos, but `describe` and `mark_build_complete` need a `repo_url` and a `commit_sha`, so the harness repo must exist. The GitHub App matters for Saturday's code grade, not for Wednesday. |
| D4 | Which model reads tickets? | (a) Sim Hours' `model_gateway` if the order offers it, else your **Gemini free-tier key** from `routed-harness/.env`, plus a keyword safety net · (b) no model, keywords only | **(a).** Ticket wording varies, so a model reads it better. Keywords still catch injury and legal words if the model misses them. **I need your OK to reuse that key** in this project's own `.env`, which stays git-ignored. |
| D5 | Will you approve the money checks? | yes / no | **Yes, about 10 minutes.** I write `CHECKS.md` (case → expected amount). You read it and say OK. "People approve the checks; agents write the code" is part of the brief. |

**Also from you in Phase 0:**
- Tell me roughly what time it is for you, so I can map the plan onto real hours before 20:00 UTC Wednesday.
- Confirm Python 3.12 is OK to use. It is installed. Node is not, and we do not need it on Wednesday.

---

## Phase 1: Front door + contract check (target: Tue)

**What I will do**
1. Create the project skeleton in `delivery-harness/`: FastAPI + the `mcp` Python SDK, with MCP mounted at `/mcp`. This
   is the same pattern as your Lectern project.
2. **Auth check** before anything else: the Bearer secret must match, the HMAC-SHA256 of `"<t>.<raw body>"` must match
   (compared in constant time), and `t` must be within 5 minutes. Anything else gets a 401.
3. The four tools:
   - `describe`: returns contract `"1"`, name, version, repo_url, harnesses, models.
   - `submit_order`: answers `accepted` in milliseconds and runs the real work in the background. The same `order_id`
     twice is one order.
   - `order_status`: reads the order's current state.
   - `deliver`: for now, safe answers. It still remembers each `request_id`.
4. A SQLite store for orders and deliveries, plus **raw logging of every incoming call**, so we learn the real shapes
   of the payloads.
5. `scripts/fake_simhours.py`: a local caller that signs requests like Sim Hours does, so I can test without wasting
   anything.
6. A start script that runs the server and the tunnel.

**What I need from you**
- Install and log in to the tunnel tool from D1. I'll give you the exact commands.
- **Register the harness in Sim Hours** (My agents → Harness, Factory contract v1) with the https address. **Copy the
  secret it shows once** into `delivery-harness/.env` as `SIMHOURS_SECRET=...`. Do not paste it in chat.
- Start the **contract check** scenario (unlimited, about 5 minutes) when I say the server is up. If the page asks who is
  operating it, answer truthfully.
- Paste me the contract check result, or a screenshot of it.

**Done when:** `describe` passes in Sim Hours and the contract check has run at least once, so we have real logged
payloads.

---

## Phase 2: Learn the real world (target: Tue)

The PDF leaves some details open. The contract check order gives us the real `world.mcp_url` and tokens, so this phase
replaces guesses with facts.

**What I will do**
1. Write the **world client**: an MCP client that connects to `world.mcp_url` with the factory token or the app token.
   It retries 503 errors with backoff, and every write carries an `idempotency_key`.
2. Call `view` and list the world's tools and their input schemas. Save them to `docs/world-notes.md`.
3. Answer the open questions from ARCHITECTURE.md §8, plus those raised by the Sim Hours page:
   - Does `deliver` carry the full ticket or only `ticket_id` + `order_id`? (The page says the ids only.)
   - What are the fields of `approval.decided` and `refund.settled`?
   - What do the `policy_*` tools return? (The PDF does not mention them; the page does.)
   - How is a token passed to the world, and when do tokens expire?
   - Does a ticket carry its own "opened at" time?

**What I need from you:** nothing. If the contract check needs another run, I'll ask you to press start again.

**Done when:** `docs/world-notes.md` lists every tool and payload we will use, taken from real calls.

---

## Phase 3: The refund-desk app (the clerk) (target: Tue night)

**What I will do**
1. **`decide()`**: a pure function (no network, no model). It takes the order facts, what the ticket asks for, the
   ticket's open time and the policy, and returns: the actions, the amounts to the cent, the rule ids (R1–R12), whether
   approval is needed, and the final status.
   - **Policy v1** and **policy v2** (the change order) are both in the code. Which one applies depends on whether the
     ticket was opened before or after the change. So old tickets keep old rules, and re-sent tickets get the same
     decision.
2. **Ticket reader:** the model returns only fixed choices: which line, the reason (changed mind / defective / damaged
   / wrong item), unused or not, missing parts, gift recipient, injury, legal threat. Amounts never come from the text.
   A keyword safety net (burn, injury, lawyer, sue, dispute) always runs too.
3. **Handlers:**
   - `ticket.created` → gather facts (get the ticket, the order, the customer's returns in the last 90 days, the policy
     pages) → decide → act → reply that names the rule and signs "Halden Trail Support" → set the status.
   - `approval.decided` → if this event was already seen, do nothing. If approved, pay the stored amount. If rejected,
     tell the customer and pass the ticket to a person. (That rejection behaviour is a default and is marked as one.)
   - `refund.settled` → record it, change nothing.
4. **Money guard** (harness code): it refuses any refund or credit above the limit with no approval on record, and any
   amount above what is left to refund on that line. A refused move goes to a person instead.
5. **Unit tests** for E1–E10, the two change examples (E1 after the change needs approval for $172; E3 after the change
   offers $167.20), and edge cases: exactly $250, $250.01, day 30, day 31, day 60, day 61, the holiday window edges,
   duplicate approval, a re-sent ticket, an injection ticket.

**What I need from you**
- **D5: read `CHECKS.md` and say OK or point out a wrong amount.** It's one table: case → expected result → rules.

**Done when:** all unit tests pass and you have approved CHECKS.md.

---

## Phase 4: The factory pipeline (order → live app) (target: Wed morning)

This is what makes it a **harness** and not just an app.

**What I will do**
1. **Order worker** (background state machine): `queued → discovering → building → testing → deploying → live`. Each
   step is recorded, so `order_status` always tells the truth.
2. **Discovery:** about 12–15 real `ask_person` questions, each sent to the person who owns that topic (Rosa: success
   and what goes to a person; Tomás: limit, fees, repeat refunds, exactly $250; Ivy: each rule and the reply style; Sam:
   test mode, keys, 503 errors, duplicate approvals). Every question and answer is logged to
   `conversations/<run>/<order>.jsonl`.
3. **Mold:** `mold/mold.yaml` written from those answers. Each rule cites the question that taught it. Anything nobody
   answered is marked `default: true` with a reason.
4. **Build (D2 option a):** create the product repo locally, copy in the app template, write the mold's numbers into
   it, and commit with a message that names the issue and the run (`... run=<run_id> order=<order_id>`).
5. **Examiner checks, kept hidden:** the approved cases live in `checks/`, outside the product repo, and are never copied
   into it. The gate runs them against the real app process, pointed at a fake world. Money cases run 3 times. If any
   fails, there is no release.
6. **Practice smoke test:** run a couple of cases on the practice copy, then call `practice_reset`.
7. **Deploy:** start the app version as its own process on its own port, wait until `/health` shows the right version,
   and mark it **live**.
8. **`mark_build_complete`** with the release record (product_id, version, repo_url, commit_sha, notes).
9. **Ledger:** one line per stage in `ledger/<product>.jsonl` (stage, harness, model, tokens, cost, time, outcome,
   commit).

**What I need from you**
- **D3:** create an empty harness repo on GitHub and tell me its URL. You push the harness code yourself.

**Done when:** on the contract check or the practice copy, one order goes all the way to `live` by itself, and
`mark_build_complete` is accepted.

---

## Phase 5: Traffic + change while live (target: Wed morning)

**What I will do**
1. **Traffic router** (`deliver`):
   - A `request_id` seen before → return the first answer and do nothing. One still running → wait for it; never start a
     second run.
   - Otherwise send it to the **live version**, and record which version served it.
   - Timeout = deadline minus 15 s. If the app is slow, answer `deferred` and let it finish in the background.
   - Append to `deliveries/<run>.jsonl`: request_id, kind, version, status, time, summary.
2. **Change order flow** (`submit_order` with kind `change`):
   - accept in under 1 second;
   - write policy v2 into the mold, effective from the change's `virtual_now`;
   - add the change checks (E1-after needs approval; E3-after gets $167.20; holiday window edges; an old ticket still
     gets v1);
   - build v1.1.0 → gate → **start v2 beside v1** → health check → **switch the live pointer in one step** → v1 finishes
     the requests it is already handling, then stops → `report_change_live`.
   - If the gate fails, v1 keeps serving and nothing unchecked ships.
3. **Shared store:** both versions use the same SQLite store, so v2 can pay an approval that v1 asked for, and nothing
   is paid twice.
4. **Local shift rehearsal:** `scripts/fake_shift.py` fires about 40 tickets in bursts, with a 503 outage, a duplicate
   approval, an injection ticket, a change order halfway through, and re-sends under new ids at the end. Then it
   checks: no double payments, no missed deliveries, and correct amounts.

**What I need from you:** nothing, unless the rehearsal shows a choice only you can make.

**Done when:** the local rehearsal passes, with zero double payments, zero misses, and the change switched without
dropping a delivery.

---

## Phase 6: Dress rehearsal on Sim Hours (target: Wed, before 12:00 UTC)

**What I will do**
- Fix anything the contract check or practice copy shows.
- Give you a short **"go / no-go" checklist**: server up, tunnel up, secret loaded, model key works, logs writing, store
  empty.

**What I need from you**
- Run the **contract check** once more on the final code and paste me the result.

**Done when:** the contract check passes on the exact code we will run ranked.

---

## Phase 7: Ranked run(s) (target: start #1 by about 12:00 UTC Wednesday)

**What I will do**
- **Before you press Play, I explain what will happen and wait for your yes.**
- Watch the logs live: orders, questions, build, deliveries, approvals, the change.
- After it closes, read the debrief with you and list each miss with its delivery id and cause.
- If run #1 has clear misses that I can fix safely, fix them, rehearse locally, and then you decide whether to do run
  #2. **We keep run #3 in reserve** unless the deadline is close.

**What I need from you**
- Press **Play** on the ranked Halden Trail run (only after my explanation and your yes). Answer the "who is operating"
  question truthfully.
- Keep the PC awake and on the internet for the whole run. Turn off sleep.
- Paste me the debrief and scores when it closes.
- **Mark the run you submit.** If you mark none, the last closed run counts.

**Done when:** a closed ranked run is marked as your submission, before Wednesday 20:00 UTC.

### Ranked runs (four of five)

| Run | Run id | Closed (UTC) | Score | What happened |
|---|---|---|---|---|
| 1 | `01a27b94-6562-7035-8758-4a2b549b490c` | Tue 15 Dec 21:48 | **88**, high | Built after two manual repairs (1.0.1, 1.0.2). Correctness 38/41, change 1/2, discovery 7/17. |
| 2 | `01a27de0-7365-74d8-84d0-9025cc44d53a` | Wed 16 Dec 08:20 | **0**, abandoned | The harness still held run 1's state. See below. Ended on purpose; it could not be rescued. |
| 3 | `01a27df0-1459-70cd-98b9-2bf751762860` | Wed 16 Dec 08:43 | **97**, high | No manual steps. Correctness 41/41, change 2/2, discovery 14/17; everything else 100%. |
| 4 | `01a27f6f-6e97-7063-a693-b97768cf4e55` | Wed 16 Dec 15:49 | **98**, high | No manual steps. Discovery **16/17** (R9 and "approval decisions can arrive twice" found). Availability 42/48: the world was about 2x slower, six answers took over 60 s. Everything else 100%. |

- **Fixed between runs 1 and 3 (Wed morning):**
  - an error hidden inside an "ok" answer (out of stock, 503) is now a real failure (`inner_failure` in both
    world clients);
  - out of stock means a full refund with shipping (TK-115, TK-130);
  - a ticket read during an outage waits and retries (TK-122);
  - a reply, note or status lost to an outage is done again later;
  - `view` gets no arguments;
  - discovery asks 30 single-topic questions, plus the ones `view` suggests, to the right people.
- **Run 2's failure:**
  - **What happened:** every ranked run uses the same order id (`halden-order-1`) and ticket ids (`TK-101`...).
    The harness keeps "the same order id twice is one order", so it replayed run 1's answer and started no build.
    Every ticket would also have had run 1's answer.
  - **Why it could not be rescued:** the run's world keys are sent once, and our logs redact them on purpose.
  - **Fix:**
    - run 1's state moved to `data/archive/run1-01a27b94/` and `workspace/archive/run1-01a27b94/`; nothing deleted;
    - `submit_order` now refuses loudly when a different run reuses an order id (`tests/test_frontdoor.py`);
    - `scripts/preflight.py` checks for a clean, fresh, single harness before every ranked run.
  - **The rule:** archive and run preflight before every ranked run.
- **Fixed between runs 3 and 4:** discovery (`discover` in `factory/pipeline.py`). A stock reply ("Ask me about ...",
  "At 09:00: ...") is not an answer; "Ask me about X, Y or Z" becomes questions about X, Y and Z; a question about a
  rule we already have is skipped; R9 goes to Ivy first. Proof that commit `e60dc3f` is the code that ran: replaying
  run 4's answers through it asks the same 60 questions in the same order.
- **Prepared after run 4, not used in a ranked run:** answer `deliver` within 35 s and finish slow work in the
  background (`DELIVER_DEADLINE_S` default 50); 13 single-topic probes for the last hidden requirement (no. 14).
- **The counted run:** the site uses the **best** graded run: run 4 (98). The interview is about it
  (`docs/INTERVIEW_PREP.md`).
- **Product repos** (GitHub `halden-refund-desk`): run 4's on `main` (the commits its releases reported, `720ee10`
  and `6409042`), run 3's on branch `run-3`, run 1's on branch `run-1`. Local copies in `workspace/archive/run<N>-*/`.

---

## Phase 8: Interview prep (Wednesday, after the run)

**What I will do:** write `docs/INTERVIEW_PREP.md` from **your actual run's logs**:
1. **One delivery, end to end.** Pick a real `request_id` (ideally one that needed approval) and trace it: Sim Hours →
   tunnel → auth → router → app version → world calls with their keys → answer → approval event → refund → duplicate
   ignored.
2. **The change order.** What arrived and when, what the harness did at each step, when the switch happened, which
   version served each delivery around it, and when `report_change_live` was sent.
3. **What the harness needs by Friday** (this is the "5" in the Understanding row): a real agent builder (Pi), smarter
   discovery for an unknown client, a fake world built from any tool list, a mutation-test record, a GitHub App, the
   sandbox image, `schedule.*` jobs, and RESULTS/CLAIMS generated from the logs.
4. Likely Parrot questions, each with a short answer that points to the file that backs it.

**What I need from you:** read it, ask me about anything unclear, and try explaining the one-delivery trace out loud
once.

---

## Summary: everything I need from you

| When | What |
|---|---|
| Now (Phase 0) | Answer D1–D5, tell me your local time, and OK reusing the Gemini key |
| Phase 1 | Install and log in to the tunnel tool, register the harness, put the secret in `.env`, start the contract check, send me the result |
| Phase 3 | Approve `CHECKS.md` (about 10 min) |
| Phase 4 | Create the empty GitHub harness repo and send me the URL. Commit and push when I say. |
| Phase 6 | Run the contract check on the final code |
| Phase 7 | Say yes, press Play, keep the PC awake, paste the debrief, mark the run |
| Phase 8 | Read the interview prep and practise the trace |

## Risks and what we do about them

| Risk | What we do |
|---|---|
| Not enough time | Phases 1–5 are the must-haves. If we fall behind, cut discovery down to about 8 questions and skip the practice smoke test, but **never** skip the gate or the idempotency keys. |
| The tunnel address changes | A static domain (D1a), or re-register before the ranked run |
| Free-tier model limits during bursts | Use `model_gateway` if offered. Cache readings by text. Keywords cover the safety cases. If the model fails, the ticket goes to a person; it never gets a guessed refund. |
| The real payloads differ from the PDF | Phase 2 learns them from real calls before the app code is final |
| The PC sleeps mid-run | Turn off sleep and stay plugged in. Check this in the go / no-go list. |
