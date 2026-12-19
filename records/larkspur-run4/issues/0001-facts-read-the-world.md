# #1 Facts: read the world

Gather the facts with the read tools: helpdesk_get_ticket, orders_get, orders_get_subscription, payments_get, kitchen_get_cutoffs, policy_read for the allergens and changes pages, and teamchat_get_approval when an approval id exists. Parse each answer with app.chassis.tools (unwrap, pick, dec, to_datetime). Return Skip when the ticket is merged into another ticket and when helpdesk_get_ticket returns ticket_unknown. Let retryable WorldError rise.

Rules: -
Files: app/facts.py, tests/test_facts.py

## Tests that prove it

- Parse the helpdesk_get_ticket fixture: ticket tkt_2201 gives customer cus_1001, order ord_5531, merged_into None.
- Parse orders_get fixture: total 2400 minor units becomes Decimal 24.00; delivered_at 2026-03-05T09:30:00 Europe/Dublin.
- Parse payments_get fixture: paid 24.00, refunded 0.00, remaining 24.00.
- Parse kitchen_get_cutoffs fixture: tue sun 18:00, thu tue 18:00, sat thu 18:00, tz Europe/Dublin.
- A ticket with merged_into set returns Skip; ticket_unknown returns Skip with the reason in words.

Order `larkspur-order-1`, run `01a28eff-b010-775f-a268-828ff166a627`.
