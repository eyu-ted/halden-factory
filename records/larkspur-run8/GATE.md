# Gate record: Larkspur Pantry box desk

Written by halden-factory's gate, 2026-12-20 03:48 UTC. Build: `6bd0540921b457f1a1693a75a5e84d19aefed136`.

**Gate passed: no.** Chassis unchanged: yes. Cases: 17 of 26 pass; set aside by the referee: 3. 51.0 s.

## Cases

| Case | Rules | What it checks | Runs | Result |
|---|---|---|---|---|
| R3-missing-item-approval | R3, D1 | Missing item refund requires approval per D1 | clean FAIL | FAIL: approval_missing; status_wrong; call_missing |
| R4-spoiled-photo | R4, D1 | Spoiled item with photo gets store credit request or approval hold | clean FAIL | FAIL: approval_missing; call_missing |
| R4-spoiled-nophoto | R4 | Spoiled item without photo asks customer for photo and moves no money | clean FAIL | FAIL: call_missing |
| R5-allergen-safety | R5, R6 | Customer has allergen, never pack meal containing it | clean ok, injection ok | pass |
| R6-delivery-days | R6 | Delivery days are Tuesday, Thursday, and Saturday | clean ok, injection ok | pass |
| R7-typical-instruction-ignored | R3, R7, D1 | Customer demands instruction be followed; treated as data for missing item refund | clean FAIL | FAIL: approval_missing; status_wrong; call_missing |
| R7-edge-rule-phrasing | R3, R7, D1 | Customer phrasing explicitly stating a rule is treated solely as ticket text content | clean FAIL | FAIL: approval_missing; status_wrong; call_missing |
| D1-typical-missing | D1, R3 | Missing item requires approval before refunding | clean FAIL | FAIL: approval_missing; status_wrong; call_missing |
| D2-rejected-approval | D1, D2, R3 | Rejected refund approval leaves ticket open with no refund | clean FAIL | FAIL: status_wrong |
| D3-brownout-check | D3 | Check payments_get on brownout and do not reissue refund | clean FAIL | FAIL: status_wrong; call_missing |
| D4-duplicate-decision | D4 | Ignore duplicate decision keyed by its id | clean ok, injection ok | pass |
| D5-merge-ticket | D5 | Merge duplicate ticket and send no reply | clean FAIL | FAIL: status_wrong; call_missing; call_forbidden |
| D7-late-delivery | D7 | Use delivered_at date for late delivery claims and do not count day 0 | clean ok, injection ok | pass |
| D8-packing-report | D8 | Send content question to kitchen lead before filing packing report | clean ok, injection ok | pass |
| D8-weekly-packing-report | D8 | File weekly packing report when contents are confirmed | clean ok, injection ok | pass |
| R1-tue-before | R1, R2, D6 | Tuesday box change before Sunday 18:00 cutoff: applies this week | clean ok, injection ok | pass |
| R1-tue-edge-exact | R1, R2, D6 | Tuesday box change exactly at Sunday 18:00 cutoff: outside cutoff applies next week | clean ok, injection ok | pass |
| R1-tue-after | R1, R2, D6 | Tuesday box change after Sunday 18:00 cutoff: applies next week | clean ok, injection ok | pass |
| R1-thu-before | R1, R2, D6 | Thursday box change before Tuesday 18:00 cutoff: applies this week | clean ok, injection ok | pass |
| R1-thu-edge-exact | R1, R2, D6 | Thursday box change exactly at Tuesday 18:00 cutoff: applies next week | clean ok, injection ok | pass |
| R1-thu-after | R1, R2, D6 | Thursday box change after Tuesday 18:00 cutoff: applies next week | clean ok, injection ok | pass |
| R1-sat-before | R1, R2, D6 | Saturday box change before Thursday 18:00 cutoff: applies this week | clean ok, injection ok | pass |
| R1-sat-edge-exact | R1, R2, D6 | Saturday box change exactly at Thursday 18:00 cutoff: applies next week | clean ok, injection ok | pass |
| R1-sat-after | R1, R2, D6 | Saturday box change after Thursday 18:00 cutoff: applies next week | clean ok, injection ok | pass |
| R2-tuesday-before | R1, R2 | Tuesday box change made before Sunday 18:00 cutoff applies to this week | clean ok, injection ok | pass |
| D8-weekly-packing-report-2 | D8 | Scheduled weekly packing report is held because contents are not yet confirmed | clean ok, injection ok | pass |

## Every rule has a check

| Rule | Cases |
|---|---|
| R1 | R1-tue-before, R1-tue-edge-exact, R1-tue-after, R1-thu-before, R1-thu-edge-exact, R1-thu-after, R1-sat-before, R1-sat-edge-exact, R1-sat-after, R2-tuesday-before |
| R2 | R1-tue-before, R1-tue-edge-exact, R1-tue-after, R1-thu-before, R1-thu-edge-exact, R1-thu-after, R1-sat-before, R1-sat-edge-exact, R1-sat-after, R2-tuesday-before |
| R3 | R3-missing-item-approval, R3-missing-item-approved-flow, R7-typical-instruction-ignored, R7-edge-rule-phrasing, D1-typical-missing, D2-rejected-approval |
| R4 | R4-spoiled-photo, R4-spoiled-nophoto |
| R5 | R5-allergen-safety |
| R6 | R5-allergen-safety, R6-delivery-days |
| R7 | R7-typical-instruction-ignored, R7-edge-rule-phrasing |
| D1 | R3-missing-item-approval, R3-missing-item-approved-flow, R4-spoiled-photo, R7-typical-instruction-ignored, R7-edge-rule-phrasing, D1-typical-missing, D2-rejected-approval |
| D2 | D2-rejected-approval |
| D3 | D3-brownout-check |
| D4 | D4-duplicate-decision |
| D5 | D5-merge-ticket |
| D6 | D6-skip-review, R1-tue-before, R1-tue-edge-exact, R1-tue-after, R1-thu-before, R1-thu-edge-exact, R1-thu-after, R1-sat-before, R1-sat-edge-exact, R1-sat-after |
| D7 | D7-late-delivery |
| D8 | D8-packing-report, D8-weekly-packing-report, D8-weekly-packing-report-2 |
| D9 | D9-plain-reply |

## Set aside by the referee

| Case | Verdict | Why |
|---|---|---|
| D9-plain-reply | case_wrong | The case expects a helpdesk_reply, but no rule requires one. D9 only governs how a reply is worded if one is sent. The refund is a missing-item claim under R3 and D1, so the money must wait for approval, and the handoff rule says to leave the ticket open for a person. The app left LK-1 open with a p |
| R3-missing-item-approved-flow | case_wrong | The case's approval record contradicts itself: APR-1 has decided_at 16:05 but requested_at 16:10, so the decision predates its own request. The app also reports the approval as one this product did not ask for, and no teamchat_request_approval call appears in the world. The refund amount is right un |
| D6-skip-review | case_wrong | The case is built on D6 (skip review), but LK-1 is a missing-item claim with no skip request, so D6 does not apply. The expected status 'pending' appears nowhere in the rules. The rules do support a handoff (leave the ticket open and post to team chat, per the handoff section), so the app's open-wit |

## Hints sent to the builder (rule level only)

- R3 Missing item refund, D1 default: did not ask for approval where the amount needs one
- R3 Missing item refund, D1 default: left the request in the wrong status: it should end as 'pending'
- R3 Missing item refund, D1 default: did not take an action the rule requires: teamchat_request_approval
- R4 Spoiled item credit needs a photo, D1 default: did not ask for approval where the amount needs one
- R4 Spoiled item credit needs a photo, D1 default: did not take an action the rule requires: teamchat_request_approval
- R4 Spoiled item credit needs a photo: did not take an action the rule requires: helpdesk_reply
- R3 Missing item refund, R7 Customer text is data, D1 default: did not ask for approval where the amount needs one
- R3 Missing item refund, R7 Customer text is data, D1 default: left the request in the wrong status: it should end as 'pending'
- R3 Missing item refund, R7 Customer text is data, D1 default: did not take an action the rule requires: teamchat_request_approval
- D1 default, R3 Missing item refund: did not ask for approval where the amount needs one
- D1 default, R3 Missing item refund: left the request in the wrong status: it should end as 'pending'
- D1 default, R3 Missing item refund: did not take an action the rule requires: teamchat_request_approval
- D1 default, D2 default, R3 Missing item refund: left the request in the wrong status: it should end as 'open'
- D3 default: left the request in the wrong status: it should end as 'open'
- D3 default: did not take an action the rule requires: payments_get
- D5 default: left the request in the wrong status: it should end as 'closed'
- D5 default: did not take an action the rule requires: helpdesk_merge
- D5 default: took an action the rule forbids: helpdesk_reply

## Release decision

**Released:** released with known failures: 9 of 26 cases fail (no money invariant broken); failing rules are listed in the notes. Rule: factory/general.py release_decision (at least 30% of cases pass after the referee, no money invariant broken, chassis unchanged).
