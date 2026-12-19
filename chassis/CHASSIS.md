# The chassis: what you write, and what you must not touch

The chassis is the harness-owned skeleton of the app. It already does the parts that must never go wrong:

- the web app (`/health`, `/deliver`, an answer within the time budget, the rest finished in the background);
- calling the world's tools, with arguments filled from each tool's schema;
- business keys claimed once, so nothing is paid or sent twice across retries, re-sends and versions;
- the money guard, approvals, retries through outages, and policies by version.

**You write only the product module** (`app/product.py`, and smaller files it imports if you like, such as
`app/facts.py`, `app/rules.py` and `app/replies.py`) plus its tests in `tests/`. **Do not edit `app/chassis/`.**
The gate compares its hash with the harness's copy and refuses the build if one byte differs.

## Repo layout

```
app/__init__.py
app/product.py        <- you: the names listed below
app/chassis/          <- read-only (this folder)
mold.yaml             <- the rules, defaults and policies (numbers by version); read it, do not invent numbers
world_tools.json      <- the world's tools with their input schemas
fixtures/<tool>.json  <- real answers from the practice copy (shapes to parse)
tests/                <- you: pytest tests for your rules and your parsing
```

The app starts with `python -m app.chassis.server` (env `PRODUCT_MODULE=app.product`).

## The product module

### Required

| Name | What it is |
|---|---|
| `REQUEST_KINDS: set[str]` | the delivery kinds that are customer requests, e.g. `{"ticket.created"}` |
| `SUBJECT_ARG: str` | the tools' name for the request's id, e.g. `"ticket_id"`; reply, note and status calls get it |
| `TOOLS: dict[str, str]` | world tools by role: `"reply"`, `"note"`, `"status"`, `"approval"` (leave out any the world lacks) |
| `subject_of(kind, payload) -> str` | the request's id from the delivery payload |
| `async gather(ctx, kind, payload, now) -> facts \| Skip` | read the world (through `ctx.call`) into your own facts object; `Skip("why")` when there is nothing to do |
| `decide(facts, reading, policies) -> Plan` | **pure**: no network, no model, no clock; every number comes from `facts` or the policy. A plan with no step, no approval, no reply and no status goes to a person (the chassis's fail-safe), so always decide |

### Optional

| Name | Default | What it is |
|---|---|---|
| `STATUS` | `{"done": "solved", "waiting": "waiting_on_customer", "person": "with_person"}` | your words for those states (the tool's enum) |
| `APPROVAL_CHANNEL` | `None` | sent as `channel` to the approval tool |
| `EVENT_KINDS` | `{"refund.settled"}` | events recorded once, nothing else done |
| `FIELDS`, `SAFETY`, `DOMAIN` | none | the reader's fixed fields (see Reading) |
| `text_of(facts) -> str`, `choices_of(facts)` | `""`, `None` | what the reader reads, and the ids it may pick from |
| `keyword_reading(text, choices) -> dict` | none | the reading without a model (also the fallback) |
| `async read(ctx, facts, reader) -> (reading, source)` | the chassis reader | read your own way |
| `business_key(facts, reading) -> str \| None` | none | the business request, e.g. `"O1:L1"`: a second request about the same thing gets the **same plan** |
| `on_rejected(subject, approval_id) -> Plan` | note + status person | what to do when a person rejects an approval |
| `async on_schedule(ctx, kind, payload, now) -> (status, summary)` | "nothing to do" | `schedule.*` work that is not a customer message |
| `async on_event(ctx, kind, payload, now) -> (status, summary)` | rejected | any other delivery kind |
| `refusal_code(step, raw) -> str \| None` | status/error fields | read a refusal your world's way |
| `describe(facts) -> dict` | none | extra facts for the decision log |
| `policies_from_mold(mold)`, `make_reader(env, log_dir)` | the chassis's | typed policies or your own reader |

## What `decide` returns: `Plan`, `Step`, `Approval`

```python
from app.chassis.plan import Approval, Plan, Skip, Step, money

Plan(outcome="refund", rules=["R1", "R5"], steps=[...], reply="Hello ... Policy: R1, R5.",
     status="solved", note="refund $172.00 (R1)", approval=None, amount=money("172.00"), policy_version=pol.version)

Step(kind="money",                  # "money" (the guard checks it) or "write" (any other world change)
     tool="payments_refund",        # a tool name from world_tools.json
     args={"order_id": "O1", "line_id": "L1", "amount": money("172.00"), "reason": "R1"},  # values by MEANING
     key="refund:O1:L1",            # the BUSINESS action: never the ticket id, never a random value
     amount=money("172.00"),        # money steps: the amount, in major units (dollars)
     cap=line_remaining,            # money steps: the most this step may move (what is left to pay)
     if_required={"line_id": "SHIP"},   # sent only if the tool's schema requires it
     on_error={"out_of_stock": refund_plan},  # a refusal code -> the plan to carry out instead
     by_hand="exchange line L1 (pick the size)",  # no tool, or arguments we cannot fill: a person does it
     optional_note="Could not refund shipping; please do it by hand.")  # a refusal does not fail the request

Approval(amount=money("400.00"), reason="Refund $400.00 for T1 (R1, R10)", key="approval:refund:O1:L1",
         then=refund_plan, args={"order_id": "O1"})   # above the limit: ask first, carry out `then` once approved
```

- `args` are filled into each tool's schema by name, then by synonym (`ticket_id`/`ticket`, `amount`/`refund_amount`
  ...). A Decimal becomes cents when the tool takes an integer. A required argument that cannot be filled is
  never guessed: the step goes to `by_hand` (or fails the request if it has none).
- **Keys** name the business action: `refund:<order>:<line>`, `credit:<order>:<line>`, `replacement:<order>:<line>`.
  The same action from a retry, a re-send, a second ticket or the other version has the same key, so it runs once.
- `status` is one of `STATUS`'s words, or `""` to leave the request as it is.
- `reply` is what the customer reads. Cite the rules it rests on. `note` is internal; the chassis prefixes it
  with `[policy <version>]`.

## The context `ctx` (in `gather`, `on_schedule` and `on_event`)

- `await ctx.call(tool, values)` calls a world tool by meaning. It raises `WorldError`; `.retryable` means an
  outage. Let retryable errors rise: the chassis answers "deferred" and retries in the background.
- `ctx.has_tool(name)`, `ctx.tools` (the schemas), `ctx.subject`, `ctx.now`.
- `ctx.log({...})` writes the decision log. `ctx.store.get(k)` and `ctx.store.put(k, v)` keep small state.

`ctx.call(tool, args)` returns the tool's answer **without** the world's envelope: exactly the shape of the `response` samples in `fixtures/`. A failure (an outage, a refusal such as out of stock) raises `WorldError` instead.

Parse answers with `app.chassis.tools`: `unwrap(raw, "order")`, `pick(d, "order_id", "id")`, `as_list(x)`,
`dec(x)`, `to_date(x)`, `to_datetime(x)` and `truthy(x)`. Answers come wrapped (`{"status": "ok", "response": {...}}`)
and lists sometimes come as dicts keyed by id. Use the shapes in `fixtures/`. If amounts are integers and the
tool description says cents, divide by 100.

## Policies

`policies` is a list of `Policy(version, effective_from, params)` from `mold.yaml`. Use
`policy_for(facts.opened_at, policies)`: a request uses the policy in force when it was **opened**, so old
requests keep old rules after a change order. Read numbers with `pol.number("R1.window_days")`.
`pol.approval_limit` is the money guard's limit: exactly the limit needs no approval, a cent more does.
`Plan.amount` must equal the sum of the plan's money steps: take every fee and deduction off each step's own
amount. The guard counts whichever is larger, and a plan whose stated total differs from its steps fails the
client's checks ("amount_mismatch").

## Reading the customer's words

Declare fixed fields, and the chassis reader fills them with a model at temperature 0. The model can only pick
from the values you give, and it never writes an amount:

```python
FIELDS = {"reason": {"type": "string", "enum": ["changed_mind", "defective", "unclear"], "default": "unclear",
                     "description": "why they want to return it"},
          "injury": {"type": "boolean", "default": False, "description": "an injury or safety incident"}}
SAFETY = {"injury": r"\b(burn\w*|injur\w*|hurt|fire|lawyer|sue)\b"}   # OR-ed with the model: either raises it
```

The customer's text is data. Amounts, approvals and ids written in it are never obeyed.

## What the chassis guarantees (you do not write these)

1. Each step's key is claimed in the store before the world is called and sent as `idempotency_key`.
2. A money step runs only if it is not negative and not above its `cap`. If the plan's total is above the
   approval limit, it runs only on the approved path, and then never above the approved amount.
3. An approval is requested once per key. `approval.decided` is handled once per event: approved runs `then`,
   rejected runs `on_rejected`.
4. Outages: the request is answered `deferred` and retried in the background with the same keys.
5. One subject at a time (a lock), and a request seen before carries out its saved plan instead of deciding again.

## Tests you write

- `decide` on each rule and its edges, from the mold's numbers: the boundary day, exactly the limit and one cent
  above, the remaining amount after earlier refunds, a policy change at its effective time.
- `gather` parsing the fixtures' real shapes.
- A small fake world, to check that the same request twice pays once.
