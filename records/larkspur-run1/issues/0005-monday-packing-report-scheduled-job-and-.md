# #5 Monday packing report, scheduled job and the rest

on_schedule files last week's packing report with kitchen_file_packing_report on Monday 09:00 Irish time, summarising skips, pauses and swaps per delivery day (R7, contents in policy). on_rejected keeps the ticket open with status pending, notes the refusal, moves no money (D2). Handoff text for every default id that routes to a person, and the mid-shift change order is shipped then report_change_live is called per operations. Status pending is the person state; solved only after a reply goes out. Build and live mode: nothing extra in code beyond the tools' names.

Rules: R7, R2, D2, D6
Files: app/rules.py, app/replies.py, tests/test_rules_5.py

## Tests that prove it

- Monday 09:00 schedule call files kitchen_file_packing_report with week and summary listing skips, pauses and swaps per delivery day.
- Packing report with zero actions still files a report saying none.
- on_rejected: status pending, no money step, note recorded.
- Duplicate approval.decided for the same request is ignored after the first.
- Tuesday, Thursday, Saturday are the only delivery days (R2) in the summary.

Order `larkspur-order-1`, run `01a28db1-0138-70bf-bef5-e2d3371e2ac9`.
