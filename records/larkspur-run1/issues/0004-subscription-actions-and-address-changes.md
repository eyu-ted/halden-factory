# #4 Subscription actions and address changes

Skip, pause, cancel and swap through subscription_skip, subscription_pause, subscription_cancel and subscription_swap, each marked needs review (R9). Cutoffs per delivery day from kitchen_get_cutoffs and the policy in force at opened_at: a change after the cutoff (Tuesday box Sunday 18:00, Thursday box Tuesday 18:00, Saturday box Thursday 18:00, Irish time) applies to the following week; the boundary exactly at cutoff is treated as after (open question, default). The 48-hour window is never applied (R3). Address change before packing: orders_update_address; after packing: hand to a person (D8). Week-less skip and pause go to a person.

Rules: R1, R2, R3, R9, D8
Files: app/rules.py, app/replies.py, tests/test_rules_4.py

## Tests that prove it

- Skip for Tuesday box at Sunday 18:00 exactly: treated as after cutoff, skip applies to following week.
- Skip for Tuesday box one minute before Sunday 18:00: applies to this week.
- Change 49 hours before delivery, after cutoff: not rejected by a 48-hour rule; cutoff alone decides (R3).
- Policy change at its effective time: request opened before uses old policy.
- Address change before packing: orders_update_address with the new address, status solved.
- Address change after packing: handoff, no address write (D8).
- Pause with week unclear: handoff, no subscription write.
- Cancel with needs review: subscription_cancel step, reply says it is marked for review.

Order `larkspur-order-1`, run `01a28db1-0138-70bf-bef5-e2d3371e2ac9`.
