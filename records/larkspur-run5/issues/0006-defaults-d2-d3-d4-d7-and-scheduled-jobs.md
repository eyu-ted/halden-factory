# #6 Defaults D2, D3, D4, D7 and Scheduled Jobs

Implement approval rejection handling (D2), payment brownout check via payments_get (D3), duplicate ticket deduplication/merge (D4), team chat handoffs (D7), and scheduled weekly packing report.

Rules: D2, D3, D4, D7
Files: app/rules.py, app/replies.py, tests/test_rules_6.py

## Tests that prove it

- test_d2_approval_rejected
- test_d3_payment_brownout
- test_d4_duplicate_tickets
- test_schedule_packing_report

Order `larkspur-order-1`, run `01a28f60-99cb-7655-a0e0-4600cf3c27fa`.
