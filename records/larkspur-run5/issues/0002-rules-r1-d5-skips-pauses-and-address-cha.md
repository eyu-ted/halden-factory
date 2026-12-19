# #2 Rules R1, D5: Skips, Pauses, and Address Changes

Implement R1 window check for skips/pauses/address changes and D5 pause/cancel restrictions.

Rules: R1, D5
Files: app/rules.py, app/replies.py, tests/test_rules_2.py

## Tests that prove it

- test_r1_within_window
- test_r1_outside_window
- test_d5_pause_cancel_escalate

Order `larkspur-order-1`, run `01a28f60-99cb-7655-a0e0-4600cf3c27fa`.
