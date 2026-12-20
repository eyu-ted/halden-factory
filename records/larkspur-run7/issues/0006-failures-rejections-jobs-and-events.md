# #6 Failures, rejections, jobs and events

on_rejected pays nothing and hands to accounts with the approval id (D4); a retryable refund failure is not looped, no credit instead, noted for accounts (D3); exceeds_remaining goes to accounts via on_error (D5); approval decisions acted once per approval id (D6); refund.settled recorded via EVENT_KINDS; change orders shipped then report_change_live if the tool exists. Scheduled job 'Weekly packing report' (Monday 09:00 Irish time): on_schedule in app/rules.py handles the schedule.packing_report delivery (also matching the kind schedule.Weekly packing report), takes the week from the payload, and calls kitchen_file_packing_report with a summary and key packing-report:<week>, so it is filed once per week; other schedule kinds return nothing to do.

Rules: D3, D4, D5, D6
Files: app/rules.py, app/replies.py, tests/test_rules_6.py

## Tests that prove it

- rejected approval: no steps, note has approval id
- duplicate decision runs once
- exceeds_remaining: handoff to accounts
- on_schedule for the packing report calls kitchen_file_packing_report once with the week and key packing-report:<week>
- on_schedule run twice for the same week files once
- on_schedule for an unknown schedule kind does nothing

Order `larkspur-order-1`, run `01a2913c-69a9-708f-befe-3321929d3ba4`.
