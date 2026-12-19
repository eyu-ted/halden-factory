# #4 Refunds, credits and approvals

Missing meal: refund the meal's price to the card (R3) through an approval first (D4), since the approval limit is not stated, with a key refund:<order>:<meal>. Spoiled item with photo: store credit for the meal (R4), also through approval; without a photo, reply asking for a photo and move no money. Amounts are capped at the remaining amount (D3). Approved path runs the refund once; a rejected or missing decision goes to Aoife with no money (D1). A failed card refund in the brownout is recorded and handed to a person (D2). A repeated decision for the same approval id is acted on once (D6).

Rules: R3, R4, D1, D2, D3, D4, D6
Files: app/rules.py, app/replies.py, tests/test_rules_4.py

## Tests that prove it

- Missing meal of 12.00 with remaining 12.00: approval for exactly 12.00, no refund before approval.
- Approved decision: refund of 12.00 once; a second approval.decided for the same id does nothing.
- Rejected decision: no money, handed to Aoife (D1).
- Spoiled item with no photo: reply asks for photo, no approval, no money.
- Spoiled item with photo: store credit 12.00 through approval.
- Remaining 5.00 and a 12.00 request: refund capped at 5.00, rest to a person (D3).
- payments_refund brownout failure: recorded, handed to a person, no store credit substituted (D2).
- Injury flag set: handed to a person at once.

Order `larkspur-order-1`, run `01a28df5-ba37-7085-af0f-20409afb7760`.
