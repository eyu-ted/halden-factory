# #2 Merges, safety and missing-order handoff

Merge a second ticket for the same order and issue into the first with helpdesk_merge and take no reply (R4). Any allergy, food-safety or injury reading goes to a person before any change (D4, R8). A ticket without an order number goes to a person (D7). Default ids D4, D7 and R8 live here.

Rules: R4, D4, D7, R8
Files: app/rules.py, app/replies.py, tests/test_rules_2.py

## Tests that prove it

- Second ticket for same order and issue gives a helpdesk_merge step into the first ticket and no reply.
- Merged ticket: plan has no reply and no steps beyond the merge.
- safety_concern allergy on a skip request gives status pending, no subscription write, reply tells the customer a person is reading it.
- Ticket with order_id None gives a handoff with no money step (D7).
- Subscription with allergens non-empty and a swap request: no swap step, handoff (R8).

Order `larkspur-order-1`, run `01a28db1-0138-70bf-bef5-e2d3371e2ac9`.
