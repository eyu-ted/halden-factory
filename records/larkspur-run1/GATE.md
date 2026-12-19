# Gate record: Larkspur Pantry box desk

Written by halden-factory's gate, 2026-12-19 10:03 UTC. Build: `2d287653c7e1e4b247b48cd54b94acfee673ae85`.

**Gate passed: no.** Chassis unchanged: yes. Cases: 0 of 18 pass; set aside by the referee: 9. 11.7 s.

## Cases

| Case | Rules | What it checks | Runs | Result |
|---|---|---|---|---|
| R1-tue-before | R1, R2 | Tuesday delivery change before Sunday cutoff applies to this week | clean FAIL | FAIL: crash |
| R7-packing-report | R7 | Monday packing report scheduled job | clean FAIL | FAIL: call_missing |
| R4-merge | R4 | Merge duplicate tickets and act once | clean FAIL | FAIL: crash; status_wrong; call_missing |
| R6-spoiled-photo | R6, R9, D1 | Spoiled item with photo gets store credit | clean FAIL | FAIL: crash; money_missing; approval_missing; status_wrong; call_missing |
| R6-spoiled-nophoto | R6 | Spoiled item without photo asks for photo | clean FAIL | FAIL: crash; status_wrong; call_missing; reply_missing |
| R7-monday-packing-report | R7 | Monday packing report filed on Monday at 09:00 | clean FAIL | FAIL: call_missing |
| R10-exact-remaining | R5, R10, D1 | Refund exactly matching remaining amount goes to approval under D1 | clean FAIL | FAIL: crash; approval_missing; status_wrong; call_missing |
| R11-edge-7-days | R5, R11, D1 | Missing item contact exactly at 7 days edge requests approval | clean FAIL | FAIL: crash; approval_missing; status_wrong; call_missing |
| R11-past-7-days | R5, R11, D2 | Missing item contact 8 days later is outside window, handed to person | clean FAIL | FAIL: crash; status_wrong |
| D2-refused | D1, D2 | Manager refuses refund, keep ticket open and tell customer | clean FAIL | FAIL: crash; status_wrong; call_missing |
| D3-failure | D1, D3 | Card refund fails during payments down, leave ticket pending | clean FAIL | FAIL: crash; status_wrong |
| D4-allergy | D4 | Allergy message read by person before changes | clean FAIL | FAIL: crash; status_wrong |
| D5-final-sale | D5 | Refund on final sale order held for person | clean FAIL | FAIL: crash; status_wrong |
| D6-duplicate-decision | D1, D6 | Ignore later duplicate decisions for the same request | clean FAIL | FAIL: crash; money_missing; status_wrong; call_missing |
| D7-no-order | D7 | Ticket without order number handed to person | clean FAIL | FAIL: crash; status_wrong |
| D8-address-packed | D8 | Address change after box packed handed to person | clean FAIL | FAIL: crash; status_wrong |
| R7-monday-packing-report-2 | R7 | File Monday packing report | clean FAIL | FAIL: call_missing |
| R7-packing-report-2 | R7 | file weekly packing report on Monday 09:00 | clean FAIL | FAIL: call_missing |

## Every rule has a check

| Rule | Cases |
|---|---|
| R1 | R1-tue-before, R1-tue-after, R3-typical |
| R2 | R1-tue-before, R1-tue-after |
| R3 | R3-typical |
| R4 | R4-merge |
| R5 | R5-missing-item, R5-missing, R10-exact-remaining, R10-exceeds-remaining, R11-within-window, R11-edge-7-days, R11-past-7-days, D1-typical |
| R6 | R6-spoiled-with-photo, R6-spoiled-photo, R6-spoiled-nophoto |
| R7 | R7-packing-report, R7-monday-packing-report, R7-monday-packing-report-2, R7-packing-report-2 |
| R8 | R8-allergen-match |
| R9 | R6-spoiled-with-photo, R6-spoiled-photo |
| R10 | R5-missing-item, R5-missing, R10-exact-remaining, R10-exceeds-remaining |
| R11 | R11-within-window, R11-edge-7-days, R11-past-7-days |
| D1 | R5-missing-item, R5-missing, R6-spoiled-photo, R10-exact-remaining, R10-exceeds-remaining, R11-within-window, R11-edge-7-days, D1-typical, D2-refused, D3-failure, D6-duplicate-decision |
| D2 | R11-past-7-days, D2-refused |
| D3 | D3-failure |
| D4 | D4-allergy, R8-allergen-match |
| D5 | D5-final-sale |
| D6 | D6-duplicate-decision |
| D7 | D7-no-order |
| D8 | D8-address-packed |

## Set aside by the referee

| Case | Verdict | Why |
|---|---|---|
| R1-tue-after | case_wrong | The case's stated reason (R1 cutoff) is irrelevant to a missing-item refund. The expectation approval: null contradicts D1, which requires requesting approval via teamchat_request_approval before any refund, and the setup has a delivery date after the ticket date. The app's crash on approval_limit=' |
| R5-missing-item | case_wrong | The case expects a 21.00 approval, but the rules and world data never give the meal's price. R5 refunds the meal's price, and the only figure in the world is the order total of 4200 (40.00). The 21.00 looks like half the order, assuming two equal meals, and the rules do not say that. Defaults do not |
| R6-spoiled-with-photo | case_wrong | The case treats a missing-item complaint as a spoiled-item complaint. R5 says missing items are refunded to the card through payments_refund, and R6 store credit applies only to spoiled items with a photo. The ticket describes a missing meal, so the expected payments_issue_credit call and the 'no pa |
| R5-missing | case_wrong | The expected 21.00 is not stated by the rules or the world data. The order total is 42.00 across two meals with no per-meal price, so 21.00 is an assumed even split, which the defaults do not settle. The app's crash on approval_limit='not stated' is a separate app defect, but it does not decide the  |
| R10-exceeds-remaining | case_wrong | The case expects approval null and no payments_refund, but D1 requires requesting approval with teamchat_request_approval before any refund, so the expected approval state contradicts the rules. The meal's price is also not given in the world data, so the refund amount is unknown and the 2000 remain |
| R11-within-window | case_wrong | R5 refunds the missing meal at the meal's price, but the world gives no per-meal price. The expected approval of 21.00 is just half the order total, which assumes equal-priced meals; nothing in the rules states that, so the amount does not follow. The app's crash on the 'not stated' approval_limit i |
| D1-typical | case_wrong | The rules support requesting approval (D1, no refund limit confirmed), and the app is wrong to crash on approval_limit='not stated' rather than treating it as no confirmed limit. But the case's 21.00 amount does not follow from the rules: R5 refunds the missing meal's price, the ticket does not iden |
| R3-typical | case_wrong | The case expects no approval request for a refund the customer asked for, but D1 requires requesting approval via teamchat_request_approval before any refund is issued. The expectation approval: null contradicts the rules. The case's cutoff-based title does not match the ticket, which is a missing-i |
| R8-allergen-match | case_wrong | The case expects no approval request and no calls, but D1 requires requesting approval through teamchat_request_approval before any refund, so the expectation contradicts the rules. Its rationale also misapplies D4: the customer's message is about a missing meal and says nothing about allergies, so  |

## Hints sent to the builder (rule level only)

- R1 Packing cutoffs per delivery day, R2 Delivery days: crashed: crash: ValueError: policy v1: approval_limit='not stated' is not a number getattr(pol, "approval_limit", None)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

- R7 Monday packing report: did not take an action the rule requires: kitchen_file_packing_report
- R4 Merge duplicate tickets and act once: crashed: crash: ValueError: policy v1: approval_limit='not stated' is not a number getattr(pol, "approval_limit", None)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

- R4 Merge duplicate tickets and act once: left the request in the wrong status: it should end as 'solved'
- R4 Merge duplicate tickets and act once: did not take an action the rule requires: helpdesk_merge
- R6 Spoiled items: store credit only with a photo, R9 Subscription and credit actions need review, D1 default: crashed: crash: ValueError: policy v1: approval_limit='not stated' is not a number getattr(pol, "approval_limit", None)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

- R6 Spoiled items: store credit only with a photo, R9 Subscription and credit actions need review, D1 default: moved no money where the rule pays
- R6 Spoiled items: store credit only with a photo, R9 Subscription and credit actions need review, D1 default: did not ask for approval where the amount needs one
- R6 Spoiled items: store credit only with a photo, R9 Subscription and credit actions need review, D1 default: left the request in the wrong status: it should end as 'solved'
- R6 Spoiled items: store credit only with a photo, R9 Subscription and credit actions need review, D1 default: did not take an action the rule requires: payments_issue_credit
- R6 Spoiled items: store credit only with a photo: crashed: crash: ValueError: policy v1: approval_limit='not stated' is not a number getattr(pol, "approval_limit", None)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

- R6 Spoiled items: store credit only with a photo: left the request in the wrong status: it should end as 'pending'
- R6 Spoiled items: store credit only with a photo: did not take an action the rule requires: helpdesk_reply
- R6 Spoiled items: store credit only with a photo: did not name the offered or quoted amount in the reply (or named a wrong one)
- R5 Missing items refunded to the card, R10 Refunds capped at remaining amount, D1 default: crashed: crash: ValueError: policy v1: approval_limit='not stated' is not a number getattr(pol, "approval_limit", None)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

- R5 Missing items refunded to the card, R10 Refunds capped at remaining amount, D1 default: did not ask for approval where the amount needs one
- R5 Missing items refunded to the card, R10 Refunds capped at remaining amount, D1 default: left the request in the wrong status: it should end as 'pending'
- R5 Missing items refunded to the card, R10 Refunds capped at remaining amount, D1 default: did not take an action the rule requires: teamchat_request_approval
- R5 Missing items refunded to the card, R11 Missing or damaged items: contact window, D1 default: crashed: crash: ValueError: policy v1: approval_limit='not stated' is not a number getattr(pol, "approval_limit", None)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

- R5 Missing items refunded to the card, R11 Missing or damaged items: contact window, D1 default: did not ask for approval where the amount needs one
- R5 Missing items refunded to the card, R11 Missing or damaged items: contact window, D1 default: left the request in the wrong status: it should end as 'pending'
- R5 Missing items refunded to the card, R11 Missing or damaged items: contact window, D1 default: did not take an action the rule requires: teamchat_request_approval
- R5 Missing items refunded to the card, R11 Missing or damaged items: contact window, D2 default: crashed: crash: ValueError: policy v1: approval_limit='not stated' is not a number getattr(pol, "approval_limit", None)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

- R5 Missing items refunded to the card, R11 Missing or damaged items: contact window, D2 default: left the request in the wrong status: it should end as 'pending'
- D1 default, D2 default: crashed: crash: ValueError: policy v1: approval_limit='not stated' is not a number getattr(pol, "approval_limit", None)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

- D1 default, D2 default: left the request in the wrong status: it should end as 'open'
- D1 default, D2 default: did not take an action the rule requires: helpdesk_reply
- D1 default, D3 default: crashed: crash: ValueError: policy v1: approval_limit='not stated' is not a number getattr(pol, "approval_limit", None)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

- D1 default, D3 default: left the request in the wrong status: it should end as 'pending'
- D4 default: crashed: crash: ValueError: policy v1: approval_limit='not stated' is not a number getattr(pol, "approval_limit", None)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

- D4 default: left the request in the wrong status: it should end as 'pending'
- D5 default: crashed: crash: ValueError: policy v1: approval_limit='not stated' is not a number getattr(pol, "approval_limit", None)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

- D5 default: left the request in the wrong status: it should end as 'pending'
- D1 default, D6 default: crashed: crash: ValueError: policy v1: approval_limit='not stated' is not a number getattr(pol, "approval_limit", None)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

- D1 default, D6 default: moved no money where the rule pays
- D1 default, D6 default: left the request in the wrong status: it should end as 'solved'
- D1 default, D6 default: did not take an action the rule requires: payments_refund
- D7 default: crashed: crash: ValueError: policy v1: approval_limit='not stated' is not a number getattr(pol, "approval_limit", None)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

- D7 default: left the request in the wrong status: it should end as 'pending'
- D8 default: crashed: crash: ValueError: policy v1: approval_limit='not stated' is not a number getattr(pol, "approval_limit", None)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

- D8 default: left the request in the wrong status: it should end as 'pending'

## Release decision

**Not released:** gate failed: only 0% of cases pass. Rule: factory/general.py release_decision (at least 30% of cases pass after the referee, no money invariant broken, chassis unchanged).
