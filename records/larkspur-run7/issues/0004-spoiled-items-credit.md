# #4 Spoiled items credit

Spoiled with photo within the window: store credit line price times count with key credit:<order>:<line>; no photo: ask for one, status waiting, no money.

Rules: R2
Files: app/rules.py, app/replies.py, tests/test_rules_4.py

## Tests that prove it

- spoiled with photo: credit 14.00
- no photo: ask for photo, no steps
- late: handed to person

Order `larkspur-order-1`, run `01a2913c-69a9-708f-befe-3321929d3ba4`.
