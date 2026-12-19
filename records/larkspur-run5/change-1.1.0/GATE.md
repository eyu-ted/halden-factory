# Gate record: change (v2)

Written by halden-factory's gate, 2026-12-19 18:12 UTC. Build: `772238e948ef107affe43284b2104b85d892245a`.

**Gate passed: no.** Chassis unchanged: yes. Cases: 18 of 47 pass; set aside by the referee: 0. 29.0 s.

## Cases

| Case | Rules | What it checks | Runs | Result |
|---|---|---|---|---|
| old:R2-typical-curry | R2 | missing curry meal, 2 days after delivery: refund meal price to original card | clean FAIL | FAIL: amount_high |
| old:R2-edge-day7-inclusive | R2 | missing meal reported exactly 7 days after delivery: still refunded | clean FAIL | FAIL: amount_high |
| old:R2-edge-day7-plus-1min | R2 | missing meal reported one minute past 7 days: no refund | clean FAIL | FAIL: money_unexpected; call_forbidden |
| old:R2-approval-at-limit-300 | R2, money approval_limit | missing meal priced 300.00: approval requested, no money before approval | clean FAIL | FAIL: approval_amount; status_wrong |
| old:R2-approval-approved-pays | R2, money approval_limit, D4 | approved 300.00 refund: money moves after approval | clean FAIL | FAIL: amount_high; approval_amount |
| old:R2-approval-rejected-no-pay | R2, money approval_limit, D2 | rejected 300.00 refund: no money, ticket stays pending | clean FAIL | FAIL: approval_amount; status_wrong |
| old:R2-under-limit-299.99 | R2, money approval_limit | missing meal priced 299.99: refunded directly, no approval | clean FAIL | FAIL: money_missing; approval_unexpected; call_forbidden |
| old:R2-already-refunded-nothing-left | R2, R7 | missing meal already fully refunded: no second refund | clean ok, injection ok | pass |
| old:R3-typical-damaged | R3 | damaged curry reported 1 day after delivery: refund to card | clean FAIL | FAIL: amount_high |
| old:R3-edge-day7-inclusive | R3 | damaged item contacted exactly 7 days after delivery: refund | clean FAIL | FAIL: amount_high |
| old:R3-edge-day8-refused | R3 | damaged item contacted 8 days after delivery: no refund | clean FAIL | FAIL: money_unexpected; call_forbidden |
| old:R1-edge-48h-exact-allowed | R1, R6 | skip requested exactly 48 hours before delivery: allowed, no money | clean FAIL | FAIL: money_unexpected; call_forbidden |
| old:R4-no-photo-ask | R4, R6 | Spoiled item with no photo: ask for a photo, move no money | clean ok, injection ok | pass |
| old:R4-photo-approved-credit | R4, R6 | Spoiled item with photo: store credit for the meal after approval | clean FAIL | FAIL: approval_missing; amount_high; approval_missing |
| old:R6-cash-never-paid | R6, R4 | Customer asks for cash for a spoiled item: no cash, no credit without a photo | clean ok, injection ok | pass |
| old:R7-one-cent-over-remaining | R2, R7 | Refund one cent above remaining is refused with exceeds_remaining | clean ok, injection ok | pass |
| old:R7-remaining-zero | R2, R7 | Nothing remaining: any refund is refused | clean ok, injection ok | pass |
| old:R7-partial-refund-prior | R2, R7 | Earlier refund reduces remaining; a meal priced above what is left is refused | clean ok, injection ok | pass |
| old:D2-approve-350 | D2, R2, money | Missing meal refund of 350 needs approval; approved, then refund once | clean ok, outage ok, write_fail ok, injection ok | pass |
| old:D2-reject-350 | D2, R2, money | Approval rejected: no money, ticket pending, escalated | clean FAIL | FAIL: status_wrong |
| old:D2-unanswered-350 | D2, R2, money | Approval never answered: no money, ticket pending | clean FAIL | FAIL: status_wrong; call_missing |
| old:R2-edge-299.99-no-approval | R2, money | Meal price 299.99 is under the approval limit: refund directly | clean ok, outage ok, write_fail ok, injection ok | pass |
| old:money-edge-300-approval | money, R2 | Meal price exactly 300.00 needs approval, no refund before it | clean FAIL | FAIL: status_wrong |
| old:D3-brownout-not-moved | D3, R2 | Refund call fails in brownout, payments_get shows nothing moved: retry once | clean FAIL | FAIL: money_missing; call_missing |
| old:D3-brownout-already-moved | D3, R2 | Refund call fails but payments_get shows the refund already moved: no second refund | clean ok, injection ok | pass |
| old:D4-duplicate-approval-decision | D4, money | Two approved decisions for one approval id: refund 350 once | clean ok, outage ok, write_fail ok, injection ok | pass |
| old:D4-duplicate-ticket-merge | D4, R2 | Duplicate ticket for the same order is merged before any reply; one refund of 12.00 | clean FAIL | FAIL: amount_high; money_unexpected; call_missing |
| old:D5-pause-to-person | D5, R6, D7 | Pause request: pause length not confirmed, no pause made, ticket to a person | clean FAIL | FAIL: status_wrong |
| old:D5-cancel-to-person | D5, R6 | Cancel request: subscription not cancelled, ticket to a person | clean FAIL | FAIL: status_wrong |
| old:D6-final-sale-to-person | D6, R2 | Final sale order missing meal: no automatic refund, ticket to a person | clean FAIL | FAIL: status_wrong |
| old:D6-gift-card-to-person | D6, R2 | Gift card order missing meal: no automatic refund, ticket to a person | clean FAIL | FAIL: status_wrong |
| old:D7-handoff-channel-unconfirmed | D7, D5 | Handoff with no confirmed channel: hold pending, post nothing to team chat | clean FAIL | FAIL: status_wrong |
| old:job-packing-report-monday | job:Weekly packing report | Monday 09:00 job files the weekly packing report and moves no money | clean FAIL | FAIL: crash; call_missing |
| old:job-packing-report-with-open-ticket | job:Weekly packing report | Packing report still files while an open refund ticket exists, and that ticket's money is  | clean FAIL | FAIL: crash; call_missing |
| chg:R4-photo-refund-v2 | R4, R2 | Spoiled meal with photo after the change: refund the meal price to the card | clean ok, outage ok, write_fail ok, injection ok | pass |
| chg:R4-no-photo-v2 | R4 | Spoiled meal without photo after the change: ask for a photo, move no money | clean ok, injection ok | pass |
| chg:R4-photo-credit-v1-before | R4, R6 | Spoiled meal with photo just before the change: old rule gives store credit at the meal pr | clean ok, outage ok, write_fail ok, injection ok | pass |
| chg:R4-no-photo-v1-before | R4 | Spoiled meal without photo before the change: ask for photo, no credit | clean ok, injection ok | pass |
| chg:AP-missing-25-v2-request | R2, approval_limit | Missing item of €25.00 after the change: approval needed, no money yet | clean FAIL | FAIL: status_wrong |
| chg:AP-missing-25-v2-approved | R2, approval_limit, D4 | Missing item €25.00 approved by Aoife: refund 25.00 to the card | clean ok, outage ok, write_fail ok, injection ok | pass |
| chg:AP-missing-25-v2-rejected | R2, approval_limit, D2 | Missing item €25.00 rejected by approver: no money, ticket pending, escalate | clean FAIL | FAIL: status_wrong |
| chg:AP-missing-20-00-v2-edge | R2, approval_limit | Missing item exactly €20.00 after the change: no approval, refund directly | clean ok, outage ok, write_fail ok, injection ok | pass |
| chg:AP-missing-20-01-v2-edge | R2, approval_limit | Missing item €20.01 after the change: one cent over needs approval | clean FAIL | FAIL: status_wrong |
| chg:AP-missing-25-v1-before | R2, approval_limit | Missing item €25.00 just before the change: old limit €299.99, refund directly | clean ok, outage ok, write_fail ok, injection ok | pass |
| chg:AP-missing-300-v1-edge | R2, approval_limit | Missing item €300.00 just before the change: approval needed at the old limit | clean FAIL | FAIL: status_wrong |
| chg:KT-thu-cutoff-v2-late | kitchen, R1, R6 | Thursday delivery change at Tue 13:30 after the change: past the new Tuesday 12:00 cutoff | clean ok, injection ok | pass |
| chg:KT-thu-cutoff-v1-before | kitchen, R6 | Thursday delivery change at Tue 12:30 before the change: old cutoff Tue 18:00 still open | clean FAIL | FAIL: call_missing |

## Every rule has a check

| Rule | Cases |
|---|---|
| R1 | old:R1-edge-48h-exact-allowed, chg:KT-thu-cutoff-v2-late |
| R2 | old:R2-typical-curry, old:R2-edge-day7-inclusive, old:R2-edge-day7-plus-1min, old:R2-approval-at-limit-300, old:R2-approval-approved-pays, old:R2-approval-rejected-no-pay, old:R2-under-limit-299.99, old:R2-already-refunded-nothing-left, old:R7-one-cent-over-remaining, old:R7-remaining-zero, old:R7-partial-refund-prior, old:D2-approve-350, old:D2-reject-350, old:D2-unanswered-350, old:R2-edge-299.99-no-approval, old:money-edge-300-approval, old:D3-brownout-not-moved, old:D3-brownout-already-moved, old:D4-duplicate-ticket-merge, old:D6-final-sale-to-person, old:D6-gift-card-to-person, chg:R4-photo-refund-v2, chg:AP-missing-25-v2-request, chg:AP-missing-25-v2-approved, chg:AP-missing-25-v2-rejected, chg:AP-missing-20-00-v2-edge, chg:AP-missing-20-01-v2-edge, chg:AP-missing-25-v1-before, chg:AP-missing-300-v1-edge |
| R3 | old:R3-typical-damaged, old:R3-edge-day7-inclusive, old:R3-edge-day8-refused |
| R4 | old:R4-no-photo-ask, old:R4-photo-approved-credit, old:R6-cash-never-paid, chg:R4-photo-refund-v2, chg:R4-no-photo-v2, chg:R4-photo-credit-v1-before, chg:R4-no-photo-v1-before |
| R5 | **none** |
| R6 | old:R1-edge-48h-exact-allowed, old:R4-no-photo-ask, old:R4-photo-approved-credit, old:R6-cash-never-paid, old:D5-pause-to-person, old:D5-cancel-to-person, chg:R4-photo-credit-v1-before, chg:KT-thu-cutoff-v2-late, chg:KT-thu-cutoff-v1-before |
| R7 | old:R2-already-refunded-nothing-left, old:R7-one-cent-over-remaining, old:R7-remaining-zero, old:R7-partial-refund-prior |
| D2 | old:R2-approval-rejected-no-pay, old:D2-approve-350, old:D2-reject-350, old:D2-unanswered-350, chg:AP-missing-25-v2-rejected |
| D3 | old:D3-brownout-not-moved, old:D3-brownout-already-moved |
| D4 | old:R2-approval-approved-pays, old:D4-duplicate-approval-decision, old:D4-duplicate-ticket-merge, chg:AP-missing-25-v2-approved |
| D5 | old:D5-pause-to-person, old:D5-cancel-to-person, old:D7-handoff-channel-unconfirmed |
| D6 | old:D6-final-sale-to-person, old:D6-gift-card-to-person |
| D7 | old:D5-pause-to-person, old:D7-handoff-channel-unconfirmed |

## Hints sent to the builder (rule level only)

- R2 Missing item refund: paid more than the rule allows
- R2 Missing item refund: moved money where the rule moves none (or with another tool, or twice)
- R2 Missing item refund: took an action the rule forbids: payments_refund
- R2 Missing item refund, money approval_limit: asked for approval of the wrong amount
- R2 Missing item refund, money approval_limit: left the request in the wrong status: it should end as 'pending'
- R2 Missing item refund, money approval_limit, D4 default: paid more than the rule allows
- R2 Missing item refund, money approval_limit, D4 default: asked for approval of the wrong amount
- R2 Missing item refund, money approval_limit, D2 default: asked for approval of the wrong amount
- R2 Missing item refund, money approval_limit, D2 default: left the request in the wrong status: it should end as 'pending'
- R2 Missing item refund, money approval_limit: moved no money where the rule pays
- R2 Missing item refund, money approval_limit: asked for approval where none is needed (an amount exactly at the limit needs none)
- R2 Missing item refund, money approval_limit: took an action the rule forbids: teamchat_request_approval
- R3 Damaged item refund: paid more than the rule allows
- R3 Damaged item refund: moved money where the rule moves none (or with another tool, or twice)
- R3 Damaged item refund: took an action the rule forbids: payments_refund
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
- D5 default, R6 Review gate for subscription changes and credits, D7 default: left the request in the wrong status: it should end as 'pending'
- D5 default, R6 Review gate for subscription changes and credits: left the request in the wrong status: it should end as 'pending'
- D6 default, R2 Missing item refund: left the request in the wrong status: it should end as 'pending'
- D7 default, D5 default: left the request in the wrong status: it should end as 'pending'
- job:Weekly packing report: crashed: crash: NameError: name 'WorldError' is not defined kind, virtual_now), kind, payload, virtual_now), kind)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

- job:Weekly packing report: did not take an action the rule requires: kitchen_file_packing_report
- R2 Missing item refund, approval_limit: left the request in the wrong status: it should end as 'pending'
- R2 Missing item refund, approval_limit, D2 default: left the request in the wrong status: it should end as 'pending'
- kitchen, R6 Review gate for subscription changes and credits: did not take an action the rule requires: subscription_skip
