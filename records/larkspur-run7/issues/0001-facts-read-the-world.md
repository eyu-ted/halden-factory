# #1 Facts: read the world

gather: read ticket, order, payments, subscription (only if its id can be found), kitchen cutoffs, helpdesk_search for same-order tickets. Convert minor units to Decimal /100, parse local times, Skip merged tickets. Retryable errors rise.

Rules: -
Files: app/facts.py, tests/test_facts.py

## Tests that prove it

- parses the fixtures into Facts with price 14.00 per line and remaining 42.00
- merged ticket gives Skip
- ticket without order id gives empty order_id and no order calls
- second ticket for the same order has is_first_ticket false

Order `larkspur-order-1`, run `01a2913c-69a9-708f-befe-3321929d3ba4`.
