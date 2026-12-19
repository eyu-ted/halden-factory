# #4 Allergens, handoffs, subscriptions, replies and merges

R5: never pack a meal sharing an allergen with the customer; an allergy report goes to a person (D7). D7: legal threats, allergy reports and unclassifiable tickets go to a person, posted to the accounts channel only as a note because no other channel is named. D8: skip, pause, cancel and swap are sent as subscription_* steps, which need review. D9: a pause beyond the allowed length or without stated notice goes to a person. D10: short, plain, polite replies with no rule ids. D11: a merged ticket gets no reply; merge with helpdesk_merge and reply only on the surviving ticket.

Rules: R5, D7, D8, D9, D10, D11
Files: app/rules.py, app/replies.py, tests/test_rules_4.py

## Tests that prove it

- A meal with sesame for a customer allergic to sesame is not offered; an allergy_report flag sends the ticket to a person with status with_person.
- A legal_threat ticket produces handoff and no money step.
- A skip request produces a subscription_skip step with key skip:<subscription>:<week>, marked for review.
- A pause without stated notice goes to a person and moves nothing.
- A ticket merged into another gets no helpdesk_reply call; the surviving ticket gets the reply.

Order `larkspur-order-1`, run `01a28eff-b010-775f-a268-828ff166a627`.
