# #1 Facts: read the world

gather: helpdesk_get_ticket, orders_get, payments_get (minor units /100), kitchen_get_cutoffs, and allergens from the subscription when present. Skip if merged_into is set. Unknown order gives order_known false. Let outages rise.

Rules: -
Files: app/facts.py, tests/test_facts.py

## Tests that prove it

- parse LK-1 fixture: order LKO-1, 3 lines, paid 59.00, remaining 59.00
- minor units 5900 become Decimal 59.00
- merged ticket gives Skip
- order_unknown gives order_known false, not a crash
- retryable error rises

Order `larkspur-order-1`, run `01a29177-8bc4-733c-bb43-dab1d8d0b3f9`.
