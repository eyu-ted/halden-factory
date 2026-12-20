# #5 Cutoffs and allergens

Judge skip/pause/cancel/address/swap against the cutoff of the delivery day in Irish time (tue Sun 18:00, thu Tue 18:00, sat Thu 18:00); a change at exactly the cutoff counts as late; late applies to the following week. A swap to a meal with a customer allergen is refused and sent to a person.

Rules: R4, R5, R6
Files: app/rules.py, app/replies.py, tests/test_rules_5.py

## Tests that prove it

- before cutoff: on time, passed to review
- after cutoff: following week in the reply
- exactly at cutoff: late
- allergen concern: person
- non delivery day: person

Order `larkspur-order-1`, run `01a2913c-69a9-708f-befe-3321929d3ba4`.
