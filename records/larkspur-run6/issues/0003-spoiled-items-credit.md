# #3 Spoiled items credit

Spoiled with photo gives store credit at the line price; without photo ask for a photo, no money, status pending. R8: day 0 unconfirmed so the 7-day window is not enforced; noted.

Rules: R4, R8
Files: app/rules.py, app/replies.py, tests/test_rules_3.py

## Tests that prove it

- spoiled with photo gives credit 5.00 key credit:ord_5001:l_1
- no photo gives ask reply, no steps, status pending
- credit capped by remaining

Order `larkspur-order-1`, run `01a28fb3-a67b-715a-80a0-9ded89115ee6`.
