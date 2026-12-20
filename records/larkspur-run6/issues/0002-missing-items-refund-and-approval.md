# #2 Missing items refund and approval

Missing item: refund line price times quantity affected to the card, capped by remaining; 300.00 or more asks approval in #accounts first; dedupe keys.

Rules: R3, R5, D4, D5, D7
Files: app/rules.py, app/replies.py, tests/test_rules_2.py

## Tests that prove it

- missing Chickpea curry 5.00 gives refund of 5.00 with key refund:ord_5001:l_1, status solved
- amount 299.99 no approval; 300.00 asks approval
- remaining 3.00 caps the refund at 3.00
- no line identified gives a person, never the total
- refund step has on_error exceeds_remaining leading to a person note, no retry

Order `larkspur-order-1`, run `01a28fb3-a67b-715a-80a0-9ded89115ee6`.
