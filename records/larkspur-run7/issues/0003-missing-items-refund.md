# #3 Missing items refund

Within 7 days of delivery (day 7 exactly counted inside, noted), refund line price times affected count to the card with key refund:<order>:<line>, capped at remaining; above approval limit ask approval; no lines means a person; late claims go to a person.

Rules: R1, R3
Files: app/rules.py, app/replies.py, tests/test_rules_3.py

## Tests that prove it

- one missing 14.00 meal day 3: refund 14.00
- two meals: 28.00
- day 7 exactly: inside, refund
- day 8: no money, handed to person
- amount above remaining: capped at remaining

Order `larkspur-order-1`, run `01a2913c-69a9-708f-befe-3321929d3ba4`.
