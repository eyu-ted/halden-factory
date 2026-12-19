# #5 Weekly packing report, scheduled job, webhooks and handoffs

Scheduled job 'Weekly packing report' (delivery kind schedule.Weekly packing report, due Monday 09:00 Irish time) is handled by on_schedule in app/rules.py: it files the week's packing report with kitchen_file_packing_report, keyed by the week so a repeat files nothing new. Also wires on_rejected, on_event for refund.settled recorded against its refund, and the handoff cases (final sale, gift and bundle orders to a person, missing ids, approvals above limit). Covers the rule and default ids not claimed above: all rule ids and default ids are in one issue, and this issue makes sure the handoff paths and operations parts are carried out.

Rules: -
Files: app/rules.py, tests/test_rules_5.py

## Tests that prove it

- on_schedule for schedule.Weekly packing report files one report for the week via kitchen_file_packing_report with the week's key.
- Same schedule delivered twice: the report is filed once (same idempotency key).
- Rejected approval: note and status with_person, no money.
- refund.settled recorded once.
- Final sale order: handed to a person, no money.
- Approval for 12.00 approved then replayed: money moves once.

Order `larkspur-order-1`, run `01a28df5-ba37-7085-af0f-20409afb7760`.
