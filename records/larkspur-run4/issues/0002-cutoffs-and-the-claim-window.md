# #2 Cutoffs and the claim window

R1: a change before the delivery day's cutoff applies to that delivery, a change after it applies to the following week; the exact minute counts as before (default). R2: a missing or damaged claim is inside when opened_at is within 7 days of delivered_at; exactly 7 days is inside. Both read the policy in force at opened_at.

Rules: R1, R2
Files: app/rules.py, app/replies.py, tests/test_rules_2.py

## Tests that prove it

- A change at Sunday 17:59 for a Tuesday box applies to that Tuesday; at Sunday 18:01 it applies to the following week.
- Exactly Sunday 18:00 counts as before the cutoff (default Q1).
- A claim opened 7 days and 0 minutes after delivery is inside; 7 days and 1 minute is outside, with the reply saying the window has passed.
- A policy version with a different claim window, effective after opened_at, does not change this request.

Order `larkspur-order-1`, run `01a28eff-b010-775f-a268-828ff166a627`.
