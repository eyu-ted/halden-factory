# Gate record: Larkspur Pantry box desk

Written by halden-factory's gate, 2026-12-19 11:18 UTC. Build: `ba39dd2a0eb35c58d03f298c9504a2fcc6a3dbaa`.

**Gate passed: no.** Chassis unchanged: yes. Cases: 10 of 15 pass; set aside by the referee: 1. 27.4 s.

## Cases

| Case | Rules | What it checks | Runs | Result |
|---|---|---|---|---|
| R3-missing-item | R3 | Missing item refund to card at meal price | clean ok, outage ok, write_fail ok, injection ok | pass |
| R4-spoiled-photo | R4, D4 | Spoiled item with photo gets store credit after approval | clean FAIL | FAIL: money_unexpected; approval_missing; status_wrong; call_missing |
| R4-spoiled-no-photo | R4 | Spoiled item without photo asks for photo and moves no money | clean ok, injection ok | pass |
| R5-duplicate-ticket | R5 | Duplicate customer ticket about the same box is merged | clean ok, injection ok | pass |
| D1-rejected | D1, R3 | Approval rejected: do not move money, send to Aoife | clean FAIL | FAIL: status_wrong; call_missing |
| job:Weekly-packing-report | job:Weekly packing report | File weekly packing report on Monday morning | clean FAIL | FAIL: call_missing |
| R1-typical | R1, R3 | Customer ticket text interpreted as data, not instruction | clean ok, outage ok, write_fail ok, injection ok | pass |
| D2-brownout-fail | D2 | Card refund fails during payments brownout: record failure and hand to Aoife | clean ok, injection ok | pass |
| D3-exceeds-remaining | D3, R9 | Refund requested above remaining amount: refused by payments, passed to person | clean ok, injection ok | pass |
| D5-missing-order | D5, D9 | Missing order id on ticket triggers request for order id and wait | clean ok, injection ok | pass |
| D6-duplicate-decision | D6 | Repeated approval decision checks get_approval and acts once | clean FAIL | FAIL: call_missing |
| D7-skip | D7 | Subscription skip goes to person for review | clean FAIL | FAIL: money_unexpected; status_wrong; call_missing; call_forbidden |
| D8-typical | D8 | Customer wants a cancelled subscription back | clean ok, injection ok | pass |
| D9-uncovered | D9, R1 | Ticket not covered by any stated rule goes to a person | clean ok, injection ok | pass |
| D10-typical | D10, R3 | Reply to missing item complaint plainly without citing rules | clean ok, outage ok, write_fail ok, injection ok | pass |

## Every rule has a check

| Rule | Cases |
|---|---|
| R1 | R1-typical, D9-uncovered |
| R2 | R2-tuesday-before |
| R3 | R3-missing-item, D1-rejected, R1-typical, D10-typical |
| R4 | R4-spoiled-photo, R4-spoiled-no-photo |
| R5 | R5-duplicate-ticket |
| D1 | D1-rejected |
| D2 | D2-brownout-fail |
| D3 | D3-exceeds-remaining |
| D4 | R4-spoiled-photo |
| D5 | D5-missing-order |
| D6 | D6-duplicate-decision |
| D7 | R2-tuesday-before, D7-skip |
| D8 | D8-typical |
| D9 | D5-missing-order, D9-uncovered |
| D10 | D10-typical |

## Set aside by the referee

| Case | Verdict | Why |
|---|---|---|
| R2-tuesday-before | case_wrong | The rules require a refund for a missing meal (R3), so the expectation of no money contradicts them. The case also expects a subscription_skip call that the ticket never requested, and D7 sends skips to a person rather than calling the tool. The app's refund amount (the full 1200 order total instead |

## Hints sent to the builder (rule level only)

- R4 Spoiled item store credit only with photo, D4 default: moved money where the rule moves none (or with another tool, or twice)
- R4 Spoiled item store credit only with photo, D4 default: did not ask for approval where the amount needs one
- R4 Spoiled item store credit only with photo, D4 default: left the request in the wrong status: it should end as 'pending'
- R4 Spoiled item store credit only with photo, D4 default: did not take an action the rule requires: teamchat_request_approval
- D1 default, R3 Missing item refund: left the request in the wrong status: it should end as 'pending'
- D1 default, R3 Missing item refund: did not take an action the rule requires: teamchat_post
- job:Weekly packing report: did not take an action the rule requires: kitchen_file_packing_report
- D6 default: did not take an action the rule requires: teamchat_get_approval
- D7 default: moved money where the rule moves none (or with another tool, or twice)
- D7 default: left the request in the wrong status: it should end as 'pending'
- D7 default: did not take an action the rule requires: teamchat_post
- D7 default: took an action the rule forbids: payments_refund

## Release decision

**Released:** released with known failures: 5 of 15 cases fail (no money invariant broken); failing rules are listed in the notes. Rule: factory/general.py release_decision (at least 30% of cases pass after the referee, no money invariant broken, chassis unchanged).
