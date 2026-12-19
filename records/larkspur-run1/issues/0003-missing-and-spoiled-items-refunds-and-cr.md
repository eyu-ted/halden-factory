# #3 Missing and spoiled items: refunds and credit

Missing item (item_problem missing) refunds the meal's price to the card with payments_refund, capped at the remaining amount (R5, R10). Because no approval limit is stated, every refund is requested first with teamchat_request_approval (D1); the approved path runs the refund once. Spoiled item: ask for a photo and move no money unless photo_sent; with a photo, store credit for the meal via payments_issue_credit, needs review (R6, R9). Customer-choice complaints get no money. Complaint window R11 (7 days) is unconfirmed, so it is applied only as a note for a person. Final sale, gift or bundled orders go to a person (D5). A refusal of approval or no answer keeps the ticket pending and moves no money (D2). A payments outage on refund is left pending, no retry, no credit in its place (D3). The approval.decided webhook: act on the first decision per approval only (D6). Refund amounts are the meal price, Plan.amount equals the sum of money steps, and the cap is remaining.

Rules: R5, R6, R10, R11, D1, D2, D3, D5, D6
Files: app/rules.py, app/replies.py, tests/test_rules_3.py

## Tests that prove it

- Missing meal priced 12.00 with remaining 42.00, no approval yet: approval requested for 12.00, no refund step yet.
- Approved approval for 12.00 runs payments_refund for 12.00 once, key refund:O-7001:M-12.
- Second approval.decided for the same request is ignored (D6).
- Remaining 5.00 with a 12.00 meal: request is capped at 5.00 and a person is told, nothing above remaining.
- Spoiled meal with no photo: reply asks for a photo, no money step, status pending.
- Spoiled meal with photo: payments_issue_credit for the meal price in dollars (cents sent as integer), key credit:O-7001:M-12, needs review.
- Customer-choice size complaint: no money step, reply explains.
- Final sale order with a missing meal: handoff, no refund (D5).
- Refusal of approval: status pending, no money, reply says the request is being checked (D2).
- payments_refund fails with payments down: no retry, no credit, ticket pending (D3).
- Two requests about the same missing meal pay 12.00 once (same key).

Order `larkspur-order-1`, run `01a28db1-0138-70bf-bef5-e2d3371e2ac9`.
