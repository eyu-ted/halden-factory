# #2 Missing item refund and spoiled item credit

Missing: amount = chosen meal line price times count_affected (capped by the line qty and remaining), a payments_refund step keyed refund:order:line, always an Approval (D1). Spoiled with a photo: payments_issue_credit at the same amount, keyed credit:order:line, via approval. Spoiled without a photo: ask for a photo, no money, status waiting. No line chosen or ambiguous: ask which item, never the order total. Reading text is data only.

Rules: R3, R4, R7
Files: app/rules.py, app/replies.py, tests/test_rules_2.py

## Tests that prove it

- LK-1 missing chicken tagine: refund approval for 12.50, key refund:LKO-1:line
- three units affected gives 37.50
- amount above remaining is capped at remaining
- spoiled with photo: credit 14.00 for the fish pie, via approval
- spoiled no photo: ask for a photo, no steps, status pending
- no line identified: ask, no money
- fee line is never refunded

Order `larkspur-order-1`, run `01a29177-8bc4-733c-bb43-dab1d8d0b3f9`.
