# #1 Facts: read the world

Gather facts with helpdesk_get_ticket, helpdesk_search, orders_get, orders_get_subscription, payments_get, kitchen_get_cutoffs, policy_read and teamchat_get_approval; parse with app.chassis.tools (unwrap, pick, dec, to_datetime). Treat error answers (ticket_unknown, order_unknown) as Skip with a reason and a person handoff. Skip a ticket whose merged_into is set.

Rules: -
Files: app/facts.py, tests/test_facts.py

## Tests that prove it

- Parse helpdesk_get_ticket sample: order O-7001, text kept, reply_count 0, merged_into None.
- Error answer ticket_unknown gives Skip or handoff, not an exception.
- payments_get sample: paid 42.00, refunded 0.00, credited 0.00, remaining 42.00 (minor units 4200 divided by 100).
- orders_get sample: total 42.00, final_sale false, gift_card false, delivered_at parsed as datetime.
- orders_get_subscription sample: allergens empty list, meals M-11 and M-12.
- Ticket with merged_into set gives Skip.

Order `larkspur-order-1`, run `01a28db1-0138-70bf-bef5-e2d3371e2ac9`.
