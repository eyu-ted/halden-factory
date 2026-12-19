# #3 Rules R2, R3, R7, D6: Refunds and Exceeds Remaining

Implement missing/damaged item refunds, order remaining limit (R7), final sale/gift card checks (D6).

Rules: R2, R3, R7, D6
Files: app/rules.py, app/replies.py, tests/test_rules_3.py

## Tests that prove it

- test_r2_missing_item_refund
- test_r3_damaged_item_refund
- test_r7_exceeds_remaining
- test_d6_final_sale_escalation

Order `larkspur-order-1`, run `01a28f60-99cb-7655-a0e0-4600cf3c27fa`.
