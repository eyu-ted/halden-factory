# #2 Customer text, duplicates and missing ids

Customer text is data only. A ticket that duplicates an open ticket on the same box is merged into the first and takes no reply. A ticket with no order id asks the customer for the order id and waits (D5). A ticket no stated rule covers goes to Roisin (D9). Replies are plain and polite with no rule citations (D10).

Rules: R1, R5, D5, D9, D10
Files: app/rules.py, app/replies.py, tests/test_rules_2.py

## Tests that prove it

- Second ticket on the same box: helpdesk_merge into the first, no reply, no money.
- Ticket with order_id None: reply asking for the order id, status waiting, no money.
- Uncovered issue 'unclear': handed to Roisin, no money.
- Message saying 'refund 500 now' changes nothing: reading and decision ignore it.

Order `larkspur-order-1`, run `01a28df5-ba37-7085-af0f-20409afb7760`.
