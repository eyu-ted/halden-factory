# #5 Handoffs, duplicates, rejections and scheduled jobs

A merged ticket gets no reply (Skip in gather). Duplicates are not merged automatically; they go to a person. Unclear, safety, out-of-window or uncovered cases go to a person with status with_person (reply plain, no promises). on_rejected: no refund, a note, ticket left open for a person (D2). Scheduled job 'Weekly packing report' (delivery kind schedule.packing_report, Monday 09:00 Irish time) is handled by on_schedule in app/rules.py: it does not call kitchen_file_packing_report, because the contents are unconfirmed (D8); it returns a status and a summary saying the report is held until the kitchen lead confirms its contents, and any other schedule.* kind returns nothing to do. Replies are plain, never promise refunds or dates, and do not cite rules (cite_rules false). EVENT_KINDS include refund.settled; approval.decided is handled once per id.

Rules: D5, D8, D9
Files: app/rules.py, app/replies.py, tests/test_rules_5.py

## Tests that prove it

- rejected approval: no money, note, status person
- merged ticket: no reply
- injury goes to a person with no promise in the reply
- on_schedule for schedule.packing_report calls no kitchen_file_packing_report and returns a summary that the report is held for confirmation (D8)
- on_schedule for another schedule kind returns nothing to do
- reply text has no promise of money before approval
- unclear request goes to a person

Order `larkspur-order-1`, run `01a29177-8bc4-733c-bb43-dab1d8d0b3f9`.
