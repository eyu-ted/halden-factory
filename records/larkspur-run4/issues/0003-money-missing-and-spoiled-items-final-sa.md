# #3 Money: missing and spoiled items, final sale and gift card holds

R3: a missing item is refunded to the original card at the meal's price, capped at remaining; key refund:<order>:<line>; a plan at or above 299.99 is not allowed without approval, amounts of 300.00 or more go to teamchat_request_approval first. R4: a spoiled item gets store credit for the meal only with photo_sent; without a photo, ask for one and move no money; key credit:<order>:<line>. D5: a repeat request checks remaining and credited first and never pays the same claim twice. D6: final sale and gift card orders are not refunded; route to a person.

Rules: R3, R4, D5, D6
Files: app/rules.py, app/replies.py, tests/test_rules_3.py

## Tests that prove it

- A missing meal priced 24.00 with remaining 24.00 gives a refund step of 24.00 with key refund:ord_5531:L1 and status solved only after refund.settled.
- A meal priced 300.00 gives an Approval for 300.00 and no money step until approved; 299.99 needs no approval.
- A spoiled item without photo_sent moves no money and asks for a photo; with photo_sent it gives credit of the meal price, never cash.
- A repeat request after a 24.00 refund with remaining 0.00 produces no money step and a reply that it is already paid.
- A final sale order with a missing item produces by_hand to a person and no money step.

Order `larkspur-order-1`, run `01a28eff-b010-775f-a268-828ff166a627`.
