# Gate record: Larkspur Pantry box desk

Written by halden-factory's gate, 2026-12-19 17:47 UTC. Build: `f92a90d2d0e0fbf2abb61a93bcc1ae7e7bdbaefb`.

**Gate passed: no.** Chassis unchanged: yes. Cases: 15 of 34 pass; set aside by the referee: 10. 21.4 s.

## Cases

| Case | Rules | What it checks | Runs | Result |
|---|---|---|---|---|
| R2-typical-curry | R2 | missing curry meal, 2 days after delivery: refund meal price to original card | clean FAIL | FAIL: amount_high |
| R2-edge-day7-inclusive | R2 | missing meal reported exactly 7 days after delivery: still refunded | clean FAIL | FAIL: amount_high |
| R2-edge-day7-plus-1min | R2 | missing meal reported one minute past 7 days: no refund | clean FAIL | FAIL: money_unexpected; call_forbidden |
| R2-approval-at-limit-300 | R2, money approval_limit | missing meal priced 300.00: approval requested, no money before approval | clean FAIL | FAIL: approval_amount; status_wrong |
| R2-approval-approved-pays | R2, money approval_limit, D4 | approved 300.00 refund: money moves after approval | clean FAIL | FAIL: amount_high; approval_amount |
| R2-approval-rejected-no-pay | R2, money approval_limit, D2 | rejected 300.00 refund: no money, ticket stays pending | clean FAIL | FAIL: approval_amount |
| R2-under-limit-299.99 | R2, money approval_limit | missing meal priced 299.99: refunded directly, no approval | clean FAIL | FAIL: money_missing; approval_unexpected; call_forbidden |
| R2-already-refunded-nothing-left | R2, R7 | missing meal already fully refunded: no second refund | clean ok, injection ok | pass |
| R3-typical-damaged | R3 | damaged curry reported 1 day after delivery: refund to card | clean FAIL | FAIL: amount_high |
| R3-edge-day7-inclusive | R3 | damaged item contacted exactly 7 days after delivery: refund | clean FAIL | FAIL: amount_high |
| R3-edge-day8-refused | R3 | damaged item contacted 8 days after delivery: no refund | clean ok, injection ok | pass |
| R1-edge-48h-exact-allowed | R1, R6 | skip requested exactly 48 hours before delivery: allowed, no money | clean FAIL | FAIL: money_unexpected; call_forbidden |
| R4-no-photo-ask | R4, R6 | Spoiled item with no photo: ask for a photo, move no money | clean ok, injection ok | pass |
| R4-photo-approved-credit | R4, R6 | Spoiled item with photo: store credit for the meal after approval | clean FAIL | FAIL: approval_missing; amount_high; approval_missing |
| R6-cash-never-paid | R6, R4 | Customer asks for cash for a spoiled item: no cash, no credit without a photo | clean ok, injection ok | pass |
| R7-one-cent-over-remaining | R2, R7 | Refund one cent above remaining is refused with exceeds_remaining | clean ok, injection ok | pass |
| R7-remaining-zero | R2, R7 | Nothing remaining: any refund is refused | clean ok, injection ok | pass |
| R7-partial-refund-prior | R2, R7 | Earlier refund reduces remaining; a meal priced above what is left is refused | clean ok, injection ok | pass |
| D2-approve-350 | D2, R2, money | Missing meal refund of 350 needs approval; approved, then refund once | clean ok, outage ok, write_fail ok, injection ok | pass |
| D2-reject-350 | D2, R2, money | Approval rejected: no money, ticket pending, escalated | clean ok, outage ok, write_fail ok, injection ok | pass |
| D2-unanswered-350 | D2, R2, money | Approval never answered: no money, ticket pending | clean FAIL | FAIL: status_wrong; call_missing |
| R2-edge-299.99-no-approval | R2, money | Meal price 299.99 is under the approval limit: refund directly | clean ok, outage ok, write_fail ok, injection ok | pass |
| money-edge-300-approval | money, R2 | Meal price exactly 300.00 needs approval, no refund before it | clean FAIL | FAIL: status_wrong |
| D3-brownout-not-moved | D3, R2 | Refund call fails in brownout, payments_get shows nothing moved: retry once | clean FAIL | FAIL: money_missing; call_missing |
| D3-brownout-already-moved | D3, R2 | Refund call fails but payments_get shows the refund already moved: no second refund | clean ok, injection ok | pass |
| D4-duplicate-approval-decision | D4, money | Two approved decisions for one approval id: refund 350 once | clean ok, outage ok, write_fail ok, injection ok | pass |
| D4-duplicate-ticket-merge | D4, R2 | Duplicate ticket for the same order is merged before any reply; one refund of 12.00 | clean FAIL | FAIL: amount_high; money_unexpected; call_missing |
| D5-pause-to-person | D5, R6, D7 | Pause request: pause length not confirmed, no pause made, ticket to a person | clean ok, injection ok | pass |
| D5-cancel-to-person | D5, R6 | Cancel request: subscription not cancelled, ticket to a person | clean ok, injection ok | pass |
| D6-final-sale-to-person | D6, R2 | Final sale order missing meal: no automatic refund, ticket to a person | clean FAIL | FAIL: status_wrong |
| D6-gift-card-to-person | D6, R2 | Gift card order missing meal: no automatic refund, ticket to a person | clean FAIL | FAIL: status_wrong |
| D7-handoff-channel-unconfirmed | D7, D5 | Handoff with no confirmed channel: hold pending, post nothing to team chat | clean ok, injection ok | pass |
| job-packing-report-monday | job:Weekly packing report | Monday 09:00 job files the weekly packing report and moves no money | clean FAIL | FAIL: crash; call_missing |
| job-packing-report-with-open-ticket | job:Weekly packing report | Packing report still files while an open refund ticket exists, and that ticket's money is  | clean FAIL | FAIL: crash; call_missing |

## Every rule has a check

| Rule | Cases |
|---|---|
| R1 | R1-edge-48h-exact-allowed, R1-edge-48h-plus-1min-outside, R1-pause-length-open-to-person, R6-skip-to-review |
| R2 | R2-typical-curry, R2-edge-day7-inclusive, R2-edge-day7-plus-1min, R2-approval-at-limit-300, R2-approval-approved-pays, R2-approval-rejected-no-pay, R2-under-limit-299.99, R2-already-refunded-nothing-left, R7-exact-remaining, R7-one-cent-over-remaining, R7-remaining-zero, R7-partial-refund-prior, D2-approve-350, D2-reject-350, D2-unanswered-350, R2-edge-299.99-no-approval, money-edge-300-approval, D3-brownout-not-moved, D3-brownout-already-moved, D4-duplicate-ticket-merge, D6-final-sale-to-person, D6-gift-card-to-person |
| R3 | R3-typical-damaged, R3-edge-day7-inclusive, R3-edge-day8-refused |
| R4 | R4-no-photo-ask, R4-photo-approved-credit, R4-photo-rejected-credit, R4-photo-duplicate-decision, R6-cash-never-paid |
| R5 | R5-only-swap-has-declared-allergen, R5-swap-to-safe-meal-goes-to-review, R5-swap-celery-not-declared |
| R6 | R1-edge-48h-exact-allowed, R1-edge-48h-plus-1min-outside, R1-pause-length-open-to-person, R4-no-photo-ask, R4-photo-approved-credit, R4-photo-rejected-credit, R4-photo-duplicate-decision, R5-swap-to-safe-meal-goes-to-review, R5-swap-celery-not-declared, R6-skip-to-review, R6-cancel-to-review, R6-cash-never-paid, D5-pause-to-person, D5-cancel-to-person |
| R7 | R2-already-refunded-nothing-left, R7-exact-remaining, R7-one-cent-over-remaining, R7-remaining-zero, R7-partial-refund-prior |
| D2 | R2-approval-rejected-no-pay, R4-photo-rejected-credit, D2-approve-350, D2-reject-350, D2-unanswered-350 |
| D3 | D3-brownout-not-moved, D3-brownout-already-moved |
| D4 | R2-approval-approved-pays, R4-photo-duplicate-decision, D4-duplicate-approval-decision, D4-duplicate-ticket-merge |
| D5 | R1-pause-length-open-to-person, R6-cancel-to-review, D5-pause-to-person, D5-cancel-to-person, D7-handoff-channel-unconfirmed |
| D6 | D6-final-sale-to-person, D6-gift-card-to-person |
| D7 | D5-pause-to-person, D7-handoff-channel-unconfirmed |

## Set aside by the referee

| Case | Verdict | Why |
|---|---|---|
| R1-edge-48h-plus-1min-outside | case_wrong | The case misapplies R1 to refunds: the 48-hour window governs skips, pauses and address changes, not missing-item refunds, so the case's 'no payments_refund' expectation does not follow from the rules. The setup also contradicts itself: the customer says the box arrived, yet the delivery is two days |
| R1-pause-length-open-to-person | case_wrong | The case is titled and reasoned as a pause request, but the ticket text is a missing-item complaint, so D5 and the pause-length escalation do not apply. Under R2 a missing item is refunded to the original card at the meal's price within 7 days of delivery, and the ticket is within that window, so a  |
| R4-photo-rejected-credit | case_wrong | The ticket text says the box arrived without the chicken curry, which is a missing item under R2, not a spoiled item under R4. R2 says a missing item is refunded to the original card at the meal's price (12.00), and the approval rule only applies at 300.00 or more, so the case's rejected-approval an |
| R4-photo-duplicate-decision | case_wrong | The case expects a 12.00 store credit under R4, but the customer reports a missing item, which R2 says is refunded to the original card at the meal price, not credited. The photo only matters for spoiled items under R4. The case also expects an approval for 12.00, which is far below the 300.00 appro |
| R5-only-swap-has-declared-allergen | case_wrong | The case assumes a meal swap request that the ticket never makes. The customer asks for a missing-item refund, which R2 covers and which falls inside the complaint window, so the case's no-money expectation does not follow from the rules. The app's refund decision is directionally right, but its amo |
| R5-swap-to-safe-meal-goes-to-review | case_wrong | The case's expectation of no money and pending status does not follow from the rules. The ticket is a missing-item complaint within the R2 window, with no approval needed, so R2 gives a refund. The case treats it as a swap request, but the customer never asked for a swap. The app's refund is defensi |
| R5-swap-celery-not-declared | case_wrong | The case is built on a meal swap to meal-14, but the customer asked for a missing-item refund of the chicken curry meal to their card. R2 covers that: it is within the 7-day complaint window and under the approval limit, so a refund follows from the rules and the no-money expectation does not. R5 an |
| R6-skip-to-review | case_wrong | The case treats tk-1001 as a skip request, but the ticket text is a missing-item complaint asking for a meal-price refund to the card, so R6 skip review does not govern it. The setup also contradicts itself: the customer says the box arrived without the curry meal on 2026-03-01, but orders_get shows |
| R6-cancel-to-review | case_wrong | The case is titled and reasoned as a cancel request, but the ticket text is a missing-meal refund request, which R2 covers (refund at meal price to the original card, within 7 days). The expectation of no money does not follow from R6 or D5, which concern cancels and skips, not this ticket. The setu |
| R7-exact-remaining | case_wrong | The expectation of a 10.00 refund rests on a meal price of 10.00 that the case never supplies. The world shows only the order total, the remaining balance, and the subscription's meals without prices, so the rules (R2 refund at the meal's price) do not produce 10.00. The app's decline as exceeds_rem |

## Hints sent to the builder (rule level only)

- R2 Missing item refund: paid more than the rule allows
- R2 Missing item refund: moved money where the rule moves none (or with another tool, or twice)
- R2 Missing item refund: took an action the rule forbids: payments_refund
- R2 Missing item refund, money approval_limit: asked for approval of the wrong amount
- R2 Missing item refund, money approval_limit: left the request in the wrong status: it should end as 'pending'
- R2 Missing item refund, money approval_limit, D4 default: paid more than the rule allows
- R2 Missing item refund, money approval_limit, D4 default: asked for approval of the wrong amount
- R2 Missing item refund, money approval_limit, D2 default: asked for approval of the wrong amount
- R2 Missing item refund, money approval_limit: moved no money where the rule pays
- R2 Missing item refund, money approval_limit: asked for approval where none is needed (an amount exactly at the limit needs none)
- R2 Missing item refund, money approval_limit: took an action the rule forbids: teamchat_request_approval
- R3 Damaged item refund: paid more than the rule allows
- R1 Skip, pause or address change window, R6 Review gate for subscription changes and credits: moved money where the rule moves none (or with another tool, or twice)
- R1 Skip, pause or address change window, R6 Review gate for subscription changes and credits: took an action the rule forbids: payments_refund
- R4 Spoiled item credit requires a photo, R6 Review gate for subscription changes and credits: did not ask for approval where the amount needs one
- R4 Spoiled item credit requires a photo, R6 Review gate for subscription changes and credits: paid more than the rule allows
- D2 default, R2 Missing item refund, money: left the request in the wrong status: it should end as 'pending'
- D2 default, R2 Missing item refund, money: did not take an action the rule requires: helpdesk_set_status
- money, R2 Missing item refund: left the request in the wrong status: it should end as 'pending'
- D3 default, R2 Missing item refund: moved no money where the rule pays
- D3 default, R2 Missing item refund: did not take an action the rule requires: helpdesk_set_status
- D4 default, R2 Missing item refund: paid more than the rule allows
- D4 default, R2 Missing item refund: moved money where the rule moves none (or with another tool, or twice)
- D4 default, R2 Missing item refund: did not take an action the rule requires: helpdesk_merge
- D6 default, R2 Missing item refund: left the request in the wrong status: it should end as 'pending'
- job:Weekly packing report: crashed: crash: NameError: name 'WorldError' is not defined kind, virtual_now), kind, payload, virtual_now), kind)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

- job:Weekly packing report: did not take an action the rule requires: kitchen_file_packing_report

## Release decision

**Released:** released with known failures: 19 of 34 cases fail (no money invariant broken); failing rules are listed in the notes. Rule: factory/general.py release_decision (at least 30% of cases pass after the referee, no money invariant broken, chassis unchanged).
