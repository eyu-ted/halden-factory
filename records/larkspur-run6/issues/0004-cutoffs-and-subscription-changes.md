# #4 Cutoffs and subscription changes

Skip, pause, cancel, swap, address change: not applied (D1), asked for review by a person; the reply states which week it lands in using the cutoffs (Tue box Sun 18:00 etc., exactly the cutoff counts as late). No 48-hour window.

Rules: R1, R2, D1, D8
Files: app/rules.py, app/replies.py, tests/test_rules_4.py

## Tests that prove it

- change at Sunday 18:00 exactly goes to the following week
- change Sunday 17:59 for a Tuesday box is the current box
- reply never mentions 48 hours
- change request gives a person note and status person, no write step

Order `larkspur-order-1`, run `01a28fb3-a67b-715a-80a0-9ded89115ee6`.
