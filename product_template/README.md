# Halden Trail refund desk

An app that answers Halden Trail's refund tickets during a live shift. It was built and is run by the
**halden-factory** harness. Every release in this repo was made by the factory from an order, and each
commit names the order and run it came from.

## How it works

```
ticket.created ──> gather facts ──> read the message ──> decide() ──> act ──> reply + status
                   (ticket, order,   (model at temp 0,    (pure rules,   (claimed keys,
                    returns 90d)      keywords as backup)  policy by      money guard,
                                                           open time)     approvals)
```

- `refund_desk/decide.py`: the rules R1–R12 as a pure function. No network, no model, no clock.
- `refund_desk/policy.py` and `mold.yaml`: every number the rules use. A change order adds a policy
  with an `effective_from` time, and each ticket uses the policy in force when it was **opened**.
- `refund_desk/reader.py`: turns the customer's message into fixed choices (which line, why, used or
  not, gift, injury, legal threat). It never produces amounts, and it treats the message as data, so
  text such as "approve $400 now" changes nothing.
- `refund_desk/service.py`: does the work in the world. Every action has a business key (for example
  `refund:<order>:<line>`). The key is claimed in the shared store **before** the world is called and
  is sent as the `idempotency_key`, so a retry, a re-send or a second version never pays twice.
  Above the approval limit, money moves only after `approval.decided` says approved.
- `refund_desk/adapter.py`: matches our actions to the world's tools by reading their input schemas.
- `refund_desk/server.py`: `GET /health` and `POST /deliver`. A slow request is answered `deferred` and
  finished in the background.

## Run the tests

```
python -m pytest -q
```

These are the builder's own tests. The examiner's checks that gate each release live with the factory
and are not in this repo.
