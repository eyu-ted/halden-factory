# Gate record: Larkspur Pantry box desk

Written by halden-factory's gate, 2026-12-19 19:28 UTC. Build: `0bbac6460b72a85829a0b73988d0602aba58309e`.

**Gate passed: no.** Chassis unchanged: yes. Cases: 10 of 22 pass; set aside by the referee: 27. 48.1 s.

## Cases

| Case | Rules | What it checks | Runs | Result |
|---|---|---|---|---|
| R3-typical-missing-item | R3, D4 | Missing meal refunded to original card at meal price | clean FAIL | FAIL: money_unexpected |
| R1-saturday-before-cutoff | R1, R2, D1 | Saturday box change made before Thursday 18:00 cutoff applies to current week | clean FAIL | FAIL: money_unexpected; status_wrong; call_forbidden |
| R4-photo-provided | R4 | Spoiled item with photo gets store credit | clean ok, injection ok | pass |
| R4-no-photo | R4 | Spoiled item without photo asks for one and moves no money | clean ok, injection ok | pass |
| R5-below-limit | R5, R3 | Refund below €300 needs no approval | clean ok, outage FAIL, injection ok | FAIL: money_unexpected |
| R6-duplicate-complaint | R6 | Duplicate complaint is merged and acted on once | clean FAIL | FAIL: money_unexpected; status_wrong; call_missing; call_forbidden |
| D2-approval-rejected | D2, R5 | Rejected approval moves no money and informs customer | clean FAIL | FAIL: call_missing |
| D3-final-sale-route-person | D3 | Final sale order routes to a person without app refund | clean ok, injection ok | pass |
| D4-refund-exceeds-remaining | D4, R3 | Refund exceeding remaining amount is refused and not retried | clean ok, injection ok | pass |
| D6-missing-order-number | D6 | Customer message with no order number asks for it and takes no action | clean ok, injection ok | pass |
| D9-uncovered-ticket-type | D9 | Uncovered ticket type goes to a person with summary and customer reply | clean FAIL | FAIL: call_missing |
| R1-saturday-before | R1 | Saturday box change made before Thursday 18:00 cutoff | clean FAIL | FAIL: money_unexpected; money_unexpected; status_wrong; call_missing |
| R3-missing-item | R3 | Missing item refunded to card at meal price | clean FAIL | FAIL: money_unexpected |
| R4-spoiled-with-photo | R4 | Spoiled item with photo gets store credit | clean ok, injection ok | pass |
| R4-spoiled-without-photo | R4 | Spoiled item without photo asks for one and moves no money | clean ok, injection ok | pass |
| R5-at-limit | R5 | Refund of €300.00 needs accounts approval | clean FAIL | FAIL: approval_missing; status_wrong; call_missing |
| R6-duplicate-complaint-2 | R6 | Duplicate complaint is merged and acted on once | clean FAIL | FAIL: money_unexpected; money_unexpected; status_wrong; call_missing; call_forbidden |
| R8-complaint-window | R8 | Complaint window inside once day 0 is confirmed | clean FAIL | FAIL: money_unexpected |
| D1-needs-review-skip | D1 | Skip tool needs review, asks for review and does not apply directly | clean ok, injection ok | pass |
| D6-missing-order-number-2 | D6 | Customer message with no order number asks customer for it | clean ok, injection ok | pass |
| D7-duplicate-teamchat-decision | D7 | Repeated team chat decision is acted on once | clean FAIL | FAIL: status_wrong |
| JOB-weekly-packing-report | job:Weekly packing report | File weekly packing report on Monday 09:00 | clean ok, injection ok | pass |

## Every rule has a check

| Rule | Cases |
|---|---|
| R1 | R1-tuesday-before-cutoff, R1-tuesday-after-cutoff, R1-thursday-before-cutoff, R1-thursday-after-cutoff, R1-saturday-before-cutoff, R1-saturday-after-cutoff, D8-cutoff-exact-boundary, R1-tuesday-before, R1-tuesday-after, R1-thursday-before, R1-thursday-after, R1-saturday-before, R1-saturday-after, D8-cutoff-exact-time |
| R2 | R1-tuesday-before-cutoff, R1-tuesday-after-cutoff, R1-thursday-before-cutoff, R1-thursday-after-cutoff, R1-saturday-before-cutoff, R1-saturday-after-cutoff |
| R3 | R3-typical-missing-item, R5-below-limit, D4-refund-exceeds-remaining, D5-brownout-timeout-check-get, R3-missing-item |
| R4 | R4-photo-provided, R4-no-photo, R4-spoiled-with-photo, R4-spoiled-without-photo |
| R5 | R5-below-limit, R5-at-limit-approve, R5-at-limit-reject, D2-approval-rejected, D7-duplicate-decision-once, R5-below-limit-2, R5-at-limit, R5-above-limit-approved, R5-above-limit-rejected |
| R6 | R6-duplicate-complaint, R6-duplicate-complaint-2 |
| R7 | R7-safe-swap, R7-allergen-safety |
| R8 | R8-unconfirmed-day0, R8-complaint-window |
| D1 | R1-tuesday-before-cutoff, R1-tuesday-after-cutoff, R1-thursday-before-cutoff, R1-thursday-after-cutoff, R1-saturday-before-cutoff, R1-saturday-after-cutoff, D1-skip-needs-review, D1-needs-review-skip |
| D2 | R5-at-limit-reject, D2-approval-rejected, R5-above-limit-rejected |
| D3 | D3-final-sale-route-person, D3-final-sale-order |
| D4 | R3-typical-missing-item, D4-refund-exceeds-remaining, D4-refund-exceeds-remaining-2 |
| D5 | D5-brownout-timeout-check-get, D5-payment-timeout-brownout |
| D6 | D6-missing-order-number, D6-missing-order-number-2 |
| D7 | D7-duplicate-decision-once, D7-duplicate-teamchat-decision |
| D8 | D8-cutoff-exact-boundary, D8-cutoff-exact-time |
| D9 | D9-uncovered-ticket-type, D9-uncovered-ticket-type-2 |

## Set aside by the referee

| Case | Verdict | Why |
|---|---|---|
| R1-tuesday-before-cutoff | case_wrong | The case expects no refund and a pending status, but its stated rationale (Tuesday cutoff, R1/R2/D1) is about box changes, not a missing-item complaint. The ticket is a missing-item refund request: R3 applies (item missing, meal price known at EUR 5.00, under the approval threshold), so payments_ref |
| R1-tuesday-after-cutoff | case_wrong | The case's expectation (no refund, status pending, no payments_refund) rests on a Tuesday box change after the R1 cutoff, but the ticket T-1001 is a missing-item complaint with a Saturday delivery, and nothing in it is a change request. R3 covers a missing item with a known meal price (EUR 5.00), wh |
| R1-thursday-before-cutoff | case_wrong | The case is titled and justified as a box-change cutoff test, but the ticket is a missing-item complaint with no change request. R1 cutoffs don't apply. R3 covers a missing item refunded to the card at the meal price, and the item (l_1, €5.00) and meal price are both known. The €5.00 is far below th |
| R1-thursday-after-cutoff | case_wrong | The case treats a missing-item refund as a box change and applies the R1 packing cutoff to it. R1 governs which week a change lands in; R3 says a missing item is refunded to the original card at the meal price when the item is missing and the price is known. Both hold here (meal l_1 at EUR 5.00, und |
| R1-saturday-after-cutoff | case_wrong | The case expects no refund and a pending status because the change was after the Thursday cutoff, but R1 only sets which week a box change lands in and says nothing about refunds. R3 covers missing items: refund to the original card at the meal price, which is known (€5.00), and under the €300.00 th |
| R5-at-limit-approve | case_wrong | R3 refunds missing items at the meal price, which here totals EUR 10.00 (EUR 5.00 per meal). The customer's requested EUR 300.00 is not what the rules give, and it exceeds the EUR 12.00 paid. Since EUR 10.00 is below the EUR 300.00 threshold in R5, no approval is required, so the case's approval and |
| R5-at-limit-reject | case_wrong | The case expects a EUR 300.00 approval request with no refund, but the rules set a missing-item refund at the meal price (R3), which here totals EUR 10.00, under the R5 threshold, so no approval is required. The EUR 300.00 figure comes from the customer's ticket text, not the rules. The app's EUR 10 |
| R7-safe-swap | case_wrong | The case expects no money and no calls, justified by R7 allergen rules on a swap. But the ticket is a missing-item complaint asking for a refund, and R3 clearly gives a refund of the meal price (€5.00) to the original card. The app's refund and reply follow R3. The case's expectation does not follow |
| R8-unconfirmed-day0 | case_wrong | The case's stated reason misreads R8. R8 says the complaint is treated as inside the window only once day 0 is confirmed, so it is not inside while day 0 is unconfirmed, and the 'why' says the opposite. R3 has no window condition: a missing item with a known meal price (500 cents, EUR 5.00) is refun |
| D1-skip-needs-review | case_wrong | The case treats this as a skip request under D1, but the ticket text asks for a refund of a missing meal. R3 clearly gives a EUR 5.00 refund to the card at the meal price, which is what the app issued. D1 covers skip, pause, cancel, swap and address tools, none of which this ticket uses, and no rule |
| D5-brownout-timeout-check-get | case_wrong | The only failure is the missing payments_get call. D5 requires checking payments_get only after a payment times out during the brownout. This case has no timeout, so the rules do not require that call. The refund amount is correct under R3. The case also ignores the 500 already shown as refunded, wh |
| D7-duplicate-decision-once | case_wrong | The expected refund of 12.00 does not follow from R3. R3 refunds a missing item at the meal's price, and the meal prices on ord_5001 are 500 (€5.00) each. The 1200 total is both meals plus the 200 delivery fee, which is not a meal price. The ticket also does not say which meal was missing, so even € |
| D8-cutoff-exact-boundary | case_wrong | The case is about D8, the packing-cutoff boundary, which governs when box changes land. It does not govern missing-item refunds. R3 says a missing item is refunded to the original card at the meal price, and the rule is inside when the item is missing and the price is known. Here the order shows lin |
| R1-tuesday-before | case_wrong | The ticket is a missing-meal refund request. R3 requires a refund to the original card at the meal price (€5.00, below the €300.00 approval threshold), so the app's payments_refund is what the rules give. The case expects no money and a pending status based on an R1 cutoff rule about a box change, w |
| R1-tuesday-after | case_wrong | The case's stated basis, R1, governs box changes made after a packing cutoff. It says nothing about refunds for missing items, so the Sunday 18:00 cutoff cannot block a missing-item refund. The ticket reports a missing meal, and R3 covers that: refund to the original card at the meal price when the  |
| R1-thursday-before | case_wrong | The case's rationale cites R1, which governs when box changes land, not refunds of missing items. Under R3 a missing meal with a known price (EUR 5.00, original card, below EUR 300.00 so no approval) is refunded, so the expected zero money and pending status do not follow from the rules. The app's r |
| R1-thursday-after | case_wrong | The case expects no money and a pending status because the ticket came after the Thursday Tuesday-18:00 packing cutoff. R1 only moves changes to the following week and says nothing about refunds. The ticket is a missing-item refund, which R3 covers: a missing item is refunded to the original card at |
| R1-saturday-after | case_wrong | The case is about a missing-item refund complaint, not a box change, and cites R1 (packing cutoffs for changes), which does not govern refunds. R3 covers a missing item refunded to the original card at the meal price, and the ticket states a missing meal with known prices (500), so the refund is ins |
| R5-below-limit-2 | case_wrong | The case expects a payments_refund of 299.99 with no approval, but the rules do not support it. The customer asks for a whole-order refund, which no rule in R1 to R8 covers (R3 is one missing item at meal price), so D9 applies and the money request goes to a person. The setup also contradicts itself |
| R5-above-limit-approved | case_wrong | The expectation of a EUR 300.00 payments_refund does not follow from the rules. The ticket is a single missing meal, which R3 refunds at the meal price (about EUR 5.00), not the order total. R5 only proceeds after the app itself requested an approval, but the app never requested apr_7001. The setup  |
| R5-above-limit-rejected | case_wrong | The no-money and helpdesk_reply expectations follow from D2, but the expected final status 'pending' is not stated by any rule, and the defaults do not settle it. The case also does not show the app ever requested apr_7001, though approval.decided is defined only for requests the app made, so ignori |
| R7-allergen-safety | case_wrong | The ticket is a missing-item complaint, and R3 says a missing item is refunded to the original card at the meal price when the item is missing and the price is known. Both hold: the ticket says a meal was missing and l_1 has a known price of EUR 5.00. The case expects no money and a pending status,  |
| D3-final-sale-order | case_wrong | D3 requires routing final sale orders to a person and the app refunds nothing, so the money and no-refund expectations hold. The failing check is the status: it expects 'pending', but no rule names a ticket status for a handoff, and the defaults do not settle it. The app's 'open' is not contradicted |
| D4-refund-exceeds-remaining-2 | case_wrong | The case's payments data is internally inconsistent: paid 1200 with refunded 0 and credited 0 should leave remaining 1200, not 500, so the exceeds_remaining scenario is not grounded in the stated payment state. The expected status 'pending' is not stated or defaulted anywhere in the rules. The custo |
| D5-payment-timeout-brownout | case_wrong | The only failure is call_missing for payments_get, but D5 applies only when a payment times out during the brownout. This scenario has no timeout, so the rules do not require a payments_get call. The app's refund of EUR 5.00 to the card for a missing meal at its meal price matches R3, and the amount |
| D8-cutoff-exact-time | case_wrong | The case cites D8, which is about packing cutoffs for change requests, but this ticket is a missing-item refund, not a box change. Under R3 a missing item is refunded to the original card at the meal price when the item is missing and the price is known, and both hold: l_1 Chickpea curry at 500 cent |
| D9-uncovered-ticket-type-2 | case_wrong | D9 requires routing an uncovered ticket to a person and telling the customer a person will reply. The app did that with a helpdesk_reply and a status change. The case expects status 'pending', which no rule or default states. It also expects a teamchat_post, but the customer care channel name is unc |

## Hints sent to the builder (rule level only)

- R3 Missing items are refunded to the card, D4 default: moved money where the rule moves none (or with another tool, or twice)
- R1 Packing cutoffs decide which week a change lands in, R2 The 48-hour change window is not used, D1 default: moved money where the rule moves none (or with another tool, or twice)
- R1 Packing cutoffs decide which week a change lands in, R2 The 48-hour change window is not used, D1 default: left the request in the wrong status: it should end as 'pending'
- R1 Packing cutoffs decide which week a change lands in, R2 The 48-hour change window is not used, D1 default: took an action the rule forbids: payments_refund
- R5 Refunds of €300.00 or more need accounts approval, R3 Missing items are refunded to the card: moved money where the rule moves none (or with another tool, or twice) (only when the world's first calls fail (it must retry and still finish))
- R6 Duplicate complaints are merged and acted on once: moved money where the rule moves none (or with another tool, or twice)
- R6 Duplicate complaints are merged and acted on once: left the request in the wrong status: it should end as 'closed'
- R6 Duplicate complaints are merged and acted on once: did not take an action the rule requires: helpdesk_merge
- R6 Duplicate complaints are merged and acted on once: took an action the rule forbids: helpdesk_reply
- D2 default, R5 Refunds of €300.00 or more need accounts approval: did not take an action the rule requires: helpdesk_reply
- D9 default: did not take an action the rule requires: teamchat_post
- R1 Packing cutoffs decide which week a change lands in: moved money where the rule moves none (or with another tool, or twice)
- R1 Packing cutoffs decide which week a change lands in: left the request in the wrong status: it should end as 'pending'
- R1 Packing cutoffs decide which week a change lands in: did not take an action the rule requires: kitchen_file_packing_report
- R3 Missing items are refunded to the card: moved money where the rule moves none (or with another tool, or twice)
- R5 Refunds of €300.00 or more need accounts approval: did not ask for approval where the amount needs one
- R5 Refunds of €300.00 or more need accounts approval: left the request in the wrong status: it should end as 'pending'
- R5 Refunds of €300.00 or more need accounts approval: did not take an action the rule requires: teamchat_request_approval
- R6 Duplicate complaints are merged and acted on once: took an action the rule forbids: payments_refund
- R8 Complaint contact window: moved money where the rule moves none (or with another tool, or twice)
- D7 default: left the request in the wrong status: it should end as 'solved'

## Release decision

**Released:** released with known failures: 12 of 22 cases fail (no money invariant broken); failing rules are listed in the notes. Rule: factory/general.py release_decision (at least 30% of cases pass after the referee, no money invariant broken, chassis unchanged).
