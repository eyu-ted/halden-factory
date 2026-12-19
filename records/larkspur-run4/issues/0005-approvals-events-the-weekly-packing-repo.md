# #5 Approvals, events, the weekly packing report and the last rule checks

D2: on_rejected moves no money, writes a note, sets status with_person and tells the customer nothing has been paid yet. D3: during a payments brownout, do not resend a failed payments_refund; call payments_get, hold the refund and queue it for a person. D4: on approval.decided, act once per approval id; confirm with teamchat_get_approval and ignore repeats. Refund settlement: on_event for refund.settled only records the settlement and marks the request solved. The scheduled job is on_schedule for kind schedule.packing_report (the mold's kind name; the brief's label Weekly packing report refers to this job): on Monday 09:00 Irish time, call kitchen_file_packing_report with week and summary, key packing:<week>, once per week. Submit_order change orders ship and then report_change_live, as the mold's operations part asks.

Rules: D2, D3, D4, schedule.packing_report
Files: app/rules.py, app/replies.py, tests/test_rules_5.py

## Tests that prove it

- on_rejected for a 300.00 approval gives no money step, status with_person, and a reply saying nothing has been paid yet.
- A second approval.decided for the same apr_9001 calls teamchat_get_approval once and acts zero times.
- A payments brownout on refund leaves payments_refund unrepeated and queues the refund for a person.
- on_schedule for schedule.packing_report calls kitchen_file_packing_report once with the week and key packing:<week>; a second run the same week files nothing new (fake world).
- refund.settled marks a refund solved only after the settlement event, and a repeat settlement changes nothing.

Order `larkspur-order-1`, run `01a28eff-b010-775f-a268-828ff166a627`.
