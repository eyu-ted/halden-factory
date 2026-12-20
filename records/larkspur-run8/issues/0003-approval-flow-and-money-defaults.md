# #3 Approval flow and money defaults

All money goes via Approval since the limit is unknown (any amount above 0 asks). The refund step uses on_error exceeds_remaining to hand to a person. Never reissue on failure and leave the ticket open for a person (D3). Same business key means the second request gets the same plan (D4). A listed allergen on a refunded line or an allergen issue goes to a person (R5).

Rules: D1, D2, D3, D4, R5
Files: app/rules.py, app/replies.py, tests/test_rules_3.py

## Tests that prove it

- any refund amount yields an approval, no direct money step
- refund failure leads to a person note and no retry
- second ticket for the same line gives the same keys
- allergen_issue goes to a person
- order not found: ask for the order number

Order `larkspur-order-1`, run `01a29177-8bc4-733c-bb43-dab1d8d0b3f9`.
