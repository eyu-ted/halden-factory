# #5 Duplicates, allergens, missing order, handoff, rejection and scheduled jobs

Duplicate ticket is merged with helpdesk_merge into the first, no reply. Swaps never add an allergen. No order id asks the customer. Final sale or gift card goes to a person. Safety incident or unknown type goes to a person. on_rejected: no money, tells the customer it is with the team, status person. Scheduled job 'Weekly packing report' (delivery kind schedule.packing_report, Monday 09:00; also accept the kind named schedule.Weekly packing report) is handled by on_schedule in app/rules.py: it files the report with kitchen_file_packing_report (week from ctx.now as an ISO week, summary text, key packing_report:<week>) so it runs once per week; a failed call that is retryable rises for retry. refund.settled is recorded once via EVENT_KINDS.

Rules: R6, R7, D2, D3, D6, D9
Files: app/rules.py, app/replies.py, tests/test_rules_5.py

## Tests that prove it

- duplicate ticket gives merge step and no reply
- no order id gives ask and no action
- final sale refund goes to a person with no money step
- rejected approval gives note and person status, no money
- on_schedule for schedule.packing_report calls kitchen_file_packing_report once with the ISO week and key packing_report:<week>; a second run the same week does not file again
- on_schedule with an unknown schedule kind returns nothing to do
- safety flag goes to a person

Order `larkspur-order-1`, run `01a28fb3-a67b-715a-80a0-9ded89115ee6`.
