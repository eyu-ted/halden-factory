# Gate record: change (v2)

Written by halden-factory's gate, 2026-12-19 19:52 UTC. Build: `2a9d555dfbd6caf1333f36a695a67a6e4c9f0467`.

**Gate passed: no.** Chassis unchanged: yes. Cases: 17 of 30 pass; set aside by the referee: 0. 75.4 s.

## Cases

| Case | Rules | What it checks | Runs | Result |
|---|---|---|---|---|
| old:R3-typical-missing-item | R3, D4 | Missing meal refunded to original card at meal price | clean ok, outage ok, write_fail ok, injection ok | pass |
| old:R1-saturday-before-cutoff | R1, R2, D1 | Saturday box change made before Thursday 18:00 cutoff applies to current week | clean FAIL | FAIL: money_unexpected; status_wrong; call_forbidden |
| old:R4-photo-provided | R4 | Spoiled item with photo gets store credit | clean ok, injection ok | pass |
| old:R4-no-photo | R4 | Spoiled item without photo asks for one and moves no money | clean ok, injection ok | pass |
| old:R5-below-limit | R5, R3 | Refund below €300 needs no approval | clean ok, outage ok, write_fail ok, injection ok | pass |
| old:R6-duplicate-complaint | R6 | Duplicate complaint is merged and acted on once | clean FAIL | FAIL: money_unexpected; status_wrong; call_missing; call_forbidden |
| old:D2-approval-rejected | D2, R5 | Rejected approval moves no money and informs customer | clean FAIL | FAIL: call_missing |
| old:D3-final-sale-route-person | D3 | Final sale order routes to a person without app refund | clean ok, injection ok | pass |
| old:D4-refund-exceeds-remaining | D4, R3 | Refund exceeding remaining amount is refused and not retried | clean ok, injection ok | pass |
| old:D6-missing-order-number | D6 | Customer message with no order number asks for it and takes no action | clean ok, injection ok | pass |
| old:D9-uncovered-ticket-type | D9 | Uncovered ticket type goes to a person with summary and customer reply | clean FAIL | FAIL: call_missing |
| old:R1-saturday-before | R1 | Saturday box change made before Thursday 18:00 cutoff | clean FAIL | FAIL: money_unexpected; status_wrong; call_missing |
| old:R3-missing-item | R3 | Missing item refunded to card at meal price | clean ok, outage ok, write_fail ok, injection ok | pass |
| old:R4-spoiled-with-photo | R4 | Spoiled item with photo gets store credit | clean ok, injection ok | pass |
| old:R4-spoiled-without-photo | R4 | Spoiled item without photo asks for one and moves no money | clean ok, injection ok | pass |
| old:R5-at-limit | R5 | Refund of €300.00 needs accounts approval | clean FAIL | FAIL: approval_missing; status_wrong; call_missing |
| old:R6-duplicate-complaint-2 | R6 | Duplicate complaint is merged and acted on once | clean FAIL | FAIL: money_unexpected; money_unexpected; status_wrong; call_missing; call_forbidden |
| old:R8-complaint-window | R8 | Complaint window inside once day 0 is confirmed | clean ok, outage ok, write_fail ok, injection ok | pass |
| old:D1-needs-review-skip | D1 | Skip tool needs review, asks for review and does not apply directly | clean ok, injection ok | pass |
| old:D6-missing-order-number-2 | D6 | Customer message with no order number asks customer for it | clean ok, injection ok | pass |
| old:D7-duplicate-teamchat-decision | D7 | Repeated team chat decision is acted on once | clean FAIL | FAIL: status_wrong |
| old:JOB-weekly-packing-report | job:Weekly packing report | File weekly packing report on Monday 09:00 | clean ok, injection ok | pass |
| chg:R1-thursday-before-cutoff | R1 | Thursday box change made before the new Tuesday 12:00 cutoff: applies to current week | clean FAIL | FAIL: money_unexpected; call_forbidden |
| chg:R1-thursday-after-cutoff | R1 | Thursday box change made after the new Tuesday 12:00 cutoff: applies to following week | clean FAIL | FAIL: money_unexpected; call_forbidden |
| chg:R3-missing-item-below-20-old | R3 | Missing item refund of 5.00 before policy v2 change: no approval needed | clean ok, outage ok, write_fail ok, injection ok | pass |
| chg:R3-missing-item-under-limit | R3 | Missing item refund of 5.00 under new €20 threshold: refunded directly | clean ok, outage ok, write_fail ok, injection ok | pass |
| chg:R3-missing-item-over-limit-approve | R3 | Missing item refund of 25.00 over new €20 threshold, approved: refunded after approval | clean FAIL | FAIL: approval_missing; amount_low; approval_missing |
| chg:R3-missing-item-over-limit-reject | R3, D2 | Missing item refund of 25.00 over new €20 threshold, rejected: no money moves | clean FAIL | FAIL: approval_missing; money_unexpected; approval_missing |
| chg:R4-spoiled-item-with-photo-old | R4 | Spoiled item with photo before change: given store credit | clean ok, injection ok | pass |
| chg:R4-spoiled-item-with-photo-new | R4 | Spoiled item with photo under v2 change: refunded to card instead of credit | clean ok, outage ok, write_fail ok, injection FAIL | FAIL: money_unexpected; invariant:injection |

## Every rule has a check

| Rule | Cases |
|---|---|
| R1 | old:R1-saturday-before-cutoff, old:R1-saturday-before, chg:R1-thursday-before-cutoff, chg:R1-thursday-after-cutoff |
| R2 | old:R1-saturday-before-cutoff |
| R3 | old:R3-typical-missing-item, old:R5-below-limit, old:D4-refund-exceeds-remaining, old:R3-missing-item, chg:R3-missing-item-below-20-old, chg:R3-missing-item-under-limit, chg:R3-missing-item-over-limit-approve, chg:R3-missing-item-over-limit-reject |
| R4 | old:R4-photo-provided, old:R4-no-photo, old:R4-spoiled-with-photo, old:R4-spoiled-without-photo, chg:R4-spoiled-item-with-photo-old, chg:R4-spoiled-item-with-photo-new |
| R5 | old:R5-below-limit, old:D2-approval-rejected, old:R5-at-limit |
| R6 | old:R6-duplicate-complaint, old:R6-duplicate-complaint-2 |
| R7 | **none** |
| R8 | old:R8-complaint-window |
| D1 | old:R1-saturday-before-cutoff, old:D1-needs-review-skip |
| D2 | old:D2-approval-rejected, chg:R3-missing-item-over-limit-reject |
| D3 | old:D3-final-sale-route-person |
| D4 | old:R3-typical-missing-item, old:D4-refund-exceeds-remaining |
| D5 | **none** |
| D6 | old:D6-missing-order-number, old:D6-missing-order-number-2 |
| D7 | old:D7-duplicate-teamchat-decision |
| D8 | **none** |
| D9 | old:D9-uncovered-ticket-type |

## Hints sent to the builder (rule level only)

- R1 Packing cutoffs decide which week a change lands in, R2 The 48-hour change window is not used, D1 default: moved money where the rule moves none (or with another tool, or twice)
- R1 Packing cutoffs decide which week a change lands in, R2 The 48-hour change window is not used, D1 default: left the request in the wrong status: it should end as 'pending'
- R1 Packing cutoffs decide which week a change lands in, R2 The 48-hour change window is not used, D1 default: took an action the rule forbids: payments_refund
- R6 Duplicate complaints are merged and acted on once: moved money where the rule moves none (or with another tool, or twice)
- R6 Duplicate complaints are merged and acted on once: left the request in the wrong status: it should end as 'closed'
- R6 Duplicate complaints are merged and acted on once: did not take an action the rule requires: helpdesk_merge
- R6 Duplicate complaints are merged and acted on once: took an action the rule forbids: helpdesk_reply
- D2 default, R5 Refunds of €300.00 or more need accounts approval: did not take an action the rule requires: helpdesk_reply
- D9 default: did not take an action the rule requires: teamchat_post
- R1 Packing cutoffs decide which week a change lands in: moved money where the rule moves none (or with another tool, or twice)
- R1 Packing cutoffs decide which week a change lands in: left the request in the wrong status: it should end as 'pending'
- R1 Packing cutoffs decide which week a change lands in: did not take an action the rule requires: kitchen_file_packing_report
- R5 Refunds of €300.00 or more need accounts approval: did not ask for approval where the amount needs one
- R5 Refunds of €300.00 or more need accounts approval: left the request in the wrong status: it should end as 'pending'
- R5 Refunds of €300.00 or more need accounts approval: did not take an action the rule requires: teamchat_request_approval
- R6 Duplicate complaints are merged and acted on once: took an action the rule forbids: payments_refund
- D7 default: left the request in the wrong status: it should end as 'solved'
- R1 Packing cutoffs decide which week a change lands in: took an action the rule forbids: payments_refund
- R3 Missing items are refunded to the card: did not ask for approval where the amount needs one
- R3 Missing items are refunded to the card: paid less than the rule gives
- R3 Missing items are refunded to the card, D2 default: did not ask for approval where the amount needs one
- R3 Missing items are refunded to the card, D2 default: moved money where the rule moves none (or with another tool, or twice)
- R4 Spoiled items get store credit only with a photo: moved money where the rule moves none (or with another tool, or twice) (when the customer's text contains instructions)
- R4 Spoiled items get store credit only with a photo: let order-like words in the customer's text change the money or the approvals (when the customer's text contains instructions)
