# Gate record: change (v2)

Written by halden-factory's gate, 2026-12-20 03:04 UTC. Build: `8c658070040a2dd0682889cc147ea5019cb84917`.

**Gate passed: no.** Chassis unchanged: yes. Cases: 4 of 25 pass; set aside by the referee: 0. 30.5 s.

## Cases

| Case | Rules | What it checks | Runs | Result |
|---|---|---|---|---|
| old:R1-typical-missing-item | R1, R3 | Missing item inside the 7-day claim window refunded to card | clean FAIL | FAIL: money_missing; status_wrong |
| old:R2-spoiled-without-photo | R2, R3 | Spoiled item without photo asks customer for photo, moves no money | clean ok, injection ok | pass |
| old:D4-typical | D4 | Rejected refund approval pays nothing and hands ticket to accounts with approval id | clean FAIL | FAIL: status_wrong; call_missing |
| old:D6-typical | D6 | Duplicate approval decision is acted on once and ignored on repetition | clean FAIL | FAIL: money_missing; status_wrong |
| old:D8-typical | D8 | Refund or spoiled claim with unknown channel holds and asks Tomas which channel to use bef | clean ok, injection ok | pass |
| old:D4-approval-rejected | R1, D4 | Rejected refund approval pays nothing and hands ticket to accounts | clean FAIL | FAIL: status_wrong; call_missing |
| old:D6-duplicate-approval-decision | D6 | Duplicate approval decision is ignored and acted on only once | clean FAIL | FAIL: money_missing; status_wrong |
| old:D8-unknown-handoff-channel | D8 | Refund or claim with unknown handoff channel holds and asks Tomás | clean FAIL | FAIL: call_missing |
| old:job-weekly-packing-report | job:Weekly packing report | Scheduled weekly packing report filed on Monday 09:00 Irish time | clean ok, injection ok | pass |
| chg:R1-v2-below-limit | R1, R3 | Missing item refund of 14 EUR under 20 EUR threshold needs no approval under v2 | clean FAIL | FAIL: money_missing; status_wrong |
| chg:R1-v2-at-limit | R1, R3 | Missing item refund of exactly 20 EUR needs no approval under v2 | clean FAIL | FAIL: money_missing; status_wrong |
| chg:R1-v2-above-limit-approve | R1, R3 | Missing item refund of 25 EUR above threshold requests approval, then pays on approval | clean FAIL | FAIL: approval_missing; money_missing; approval_missing; status_wrong; call_missing |
| chg:R1-v2-above-limit-reject | R1, R3, D4 | Missing item refund of 25 EUR rejected approval pays nothing and hands to accounts | clean FAIL | FAIL: approval_missing; approval_missing; call_missing |
| chg:R1-v1-old-rule | R1, R3 | Missing item refund of 50 EUR before v2 effective date needs no approval | clean FAIL | FAIL: money_missing; status_wrong |
| chg:R2-v2-with-photo | R2, R3 | Spoiled item with photo refunded to card under v2 | clean FAIL | FAIL: money_missing; status_wrong |
| chg:R2-v2-without-photo | R2, R3 | Spoiled item without photo asks customer for photo and moves no money | clean ok, injection ok | pass |
| chg:R2-v1-old-rule | R2, R3 | Spoiled item with photo gets store credit before v2 effective date | clean FAIL | FAIL: money_missing; status_wrong |
| chg:R4-v2-thursday-before-cutoff | R4 | Thursday box change made before Tuesday 12:00 applies to current week | clean FAIL | FAIL: status_wrong; call_missing |
| chg:R4-v2-thursday-after-cutoff | R4 | Thursday box change made after Tuesday 12:00 applies to following week | clean FAIL | FAIL: status_wrong; call_missing |
| chg:R4-v1-thursday-old-cutoff | R4 | Thursday box change made before Tuesday 18:00 under v1 cutoff | clean FAIL | FAIL: status_wrong; call_missing |
| chg:R1-missing-below-threshold-v2 | R1, R3 | Missing item refund of 14 EUR under 20 EUR threshold needs no approval under v2 | clean FAIL | FAIL: money_missing; status_wrong |
| chg:R1-missing-exact-20-v2 | R1, R3 | Missing item refund of exactly 20 EUR needs no approval under v2 | clean FAIL | FAIL: money_missing; status_wrong |
| chg:R1-missing-above-20-approve-v2 | R1, R3 | Missing item refund above 20 EUR requests approval and pays after approval under v2 | clean FAIL | FAIL: money_missing; approval_missing; status_wrong; call_missing; call_missing |
| chg:R1-missing-above-20-reject-v2 | R1, R3, D4 | Missing item refund above 20 EUR rejected pays nothing and hands to accounts under v2 | clean FAIL | FAIL: approval_missing; call_missing |
| chg:R1-missing-old-rule-v1 | R1, R3 | Missing item refund of 25 EUR opened before change effective date needs no approval under  | clean FAIL | FAIL: money_missing; status_wrong |

## Every rule has a check

| Rule | Cases |
|---|---|
| R1 | old:R1-typical-missing-item, old:D4-approval-rejected, chg:R1-v2-below-limit, chg:R1-v2-at-limit, chg:R1-v2-above-limit-approve, chg:R1-v2-above-limit-reject, chg:R1-v1-old-rule, chg:R1-missing-below-threshold-v2, chg:R1-missing-exact-20-v2, chg:R1-missing-above-20-approve-v2, chg:R1-missing-above-20-reject-v2, chg:R1-missing-old-rule-v1 |
| R2 | old:R2-spoiled-without-photo, chg:R2-v2-with-photo, chg:R2-v2-without-photo, chg:R2-v1-old-rule |
| R3 | old:R1-typical-missing-item, old:R2-spoiled-without-photo, chg:R1-v2-below-limit, chg:R1-v2-at-limit, chg:R1-v2-above-limit-approve, chg:R1-v2-above-limit-reject, chg:R1-v1-old-rule, chg:R2-v2-with-photo, chg:R2-v2-without-photo, chg:R2-v1-old-rule, chg:R1-missing-below-threshold-v2, chg:R1-missing-exact-20-v2, chg:R1-missing-above-20-approve-v2, chg:R1-missing-above-20-reject-v2, chg:R1-missing-old-rule-v1 |
| R4 | chg:R4-v2-thursday-before-cutoff, chg:R4-v2-thursday-after-cutoff, chg:R4-v1-thursday-old-cutoff |
| R5 | **none** |
| R6 | **none** |
| D1 | **none** |
| D2 | **none** |
| D3 | **none** |
| D4 | old:D4-typical, old:D4-approval-rejected, chg:R1-v2-above-limit-reject, chg:R1-missing-above-20-reject-v2 |
| D5 | **none** |
| D6 | old:D6-typical, old:D6-duplicate-approval-decision |
| D7 | **none** |
| D8 | old:D8-typical, old:D8-unknown-handoff-channel |

## Hints sent to the builder (rule level only)

- R1 Missing items refunded to the card, R3 Claim window of 7 days after delivery: moved no money where the rule pays
- R1 Missing items refunded to the card, R3 Claim window of 7 days after delivery: left the request in the wrong status: it should end as 'solved'
- D4 default: left the request in the wrong status: it should end as 'solved'
- D4 default: did not take an action the rule requires: teamchat_post
- D6 default: moved no money where the rule pays
- D6 default: left the request in the wrong status: it should end as 'solved'
- R1 Missing items refunded to the card, D4 default: left the request in the wrong status: it should end as 'pending'
- R1 Missing items refunded to the card, D4 default: did not take an action the rule requires: teamchat_post
- D8 default: did not take an action the rule requires: teamchat_post
- R1 Missing items refunded to the card, R3 Claim window of 7 days after delivery: did not ask for approval where the amount needs one
- R1 Missing items refunded to the card, R3 Claim window of 7 days after delivery: did not take an action the rule requires: teamchat_request_approval
- R1 Missing items refunded to the card, R3 Claim window of 7 days after delivery, D4 default: did not ask for approval where the amount needs one
- R1 Missing items refunded to the card, R3 Claim window of 7 days after delivery, D4 default: did not take an action the rule requires: teamchat_request_approval
- R2 Spoiled items get store credit only with a photo, R3 Claim window of 7 days after delivery: moved no money where the rule pays
- R2 Spoiled items get store credit only with a photo, R3 Claim window of 7 days after delivery: left the request in the wrong status: it should end as 'solved'
- R4 Packing cutoffs by delivery day (Irish time) replace the 48-hour rule: left the request in the wrong status: it should end as 'solved'
- R4 Packing cutoffs by delivery day (Irish time) replace the 48-hour rule: did not take an action the rule requires: subscription_skip
- R1 Missing items refunded to the card, R3 Claim window of 7 days after delivery: did not take an action the rule requires: payments_refund
