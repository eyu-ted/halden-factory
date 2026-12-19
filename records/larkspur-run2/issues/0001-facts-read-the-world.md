# #1 Facts: read the world

Gather the ticket, order, payments, cutoffs, merge state and any approval status through ctx.call; parse the fixture shapes with unwrap, pick, dec and to_datetime; divide order totals and payment amounts by 100; Skip when the ticket is already merged.

Rules: -
Files: app/facts.py, tests/test_facts.py

## Tests that prove it

- Parsing helpdesk_get_ticket sample gives order ord_1001 and text intact.
- orders_get total 1200 becomes Decimal 12.00.
- payments_get sample gives remaining 12.00.
- ticket_unknown error returns a Skip or handoff, not a crash.
- Outage (retryable WorldError) propagates.

Order `larkspur-order-1`, run `01a28df5-ba37-7085-af0f-20409afb7760`.
