# #1 Facts: read the world

gather: helpdesk_get_ticket, orders_get (minor to major units, lines), payments_get, orders_get_subscription when known, helpdesk_search for duplicate tickets on the same order. Skip if the ticket is merged. Missing order id gives empty order_id; unknown order gives order_found false.

Rules: -
Files: app/facts.py, tests/test_facts.py

## Tests that prove it

- parses ticket fixture T-1001 and order ord_5001 into Facts with 3 lines and prices 5.00, 5.00, 2.00
- payments 1200 minor becomes Decimal 12.00
- merged ticket returns Skip
- order_unknown error gives order_found false

Order `larkspur-order-1`, run `01a28fb3-a67b-715a-80a0-9ded89115ee6`.
