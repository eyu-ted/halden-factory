# #2 Handoffs for missing order and duplicates

No order id goes to the care lead with no money and no changes; a second ticket for an order goes to a person; subscription changes needing review go to a person; refund or spoiled claims have no known chat channel so no team chat post is made and a note is left for Tomás.

Rules: D1, D2, D7, D8
Files: app/rules.py, app/replies.py, tests/test_rules_2.py

## Tests that prove it

- no order id: handoff to person, no steps
- second ticket same order: person, no steps
- skip request: handed to person for review (D7), no subscription write
- handoff note holds ticket id, order id, reason

Order `larkspur-order-1`, run `01a2913c-69a9-708f-befe-3321929d3ba4`.
