# #3 Subscription changes and cutoffs

Skip, pause, cancel, address change and swap are checked against the cutoff for the delivery day (Tuesday box closes Sunday 18:00, Thursday box Tuesday 18:00, Saturday box Thursday 18:00, Irish time). A change after the cutoff applies to the following week. Every such change goes to a person for review first (D7) and a cancelled subscription the customer wants back goes to a person (D8). The 48-hour page is not used. The cutoff minute itself is treated as after the cutoff (notes).

Rules: R2, D7, D8
Files: app/rules.py, app/replies.py, tests/test_rules_3.py

## Tests that prove it

- Tuesday box, change Saturday 17:59 Irish time: before cutoff, sent to person for review, week not moved.
- Change at exactly Sunday 18:00 for a Tuesday box: treated as after cutoff, next week.
- Change at Sunday 18:01: next week.
- Cancelled subscription with wants_back true: handed to Roisin, no subscription tool called.
- Policy in force at opened_at decides the cutoff used.

Order `larkspur-order-1`, run `01a28df5-ba37-7085-af0f-20409afb7760`.
