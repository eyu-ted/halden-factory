# Gate record: Larkspur Pantry box desk

Written by halden-factory's gate, 2026-12-19 16:11 UTC. Build: `35b20b64f799bcd7170176e197c7b0e2877c0dd4`.

**Gate passed: no.** Chassis unchanged: yes. Cases: 6 of 12 pass; set aside by the referee: 3. 23.9 s.

## Cases

| Case | Rules | What it checks | Runs | Result |
|---|---|---|---|---|
| R3-missing-item-refund | R2, R3 | Missing item within claim window refunded to card | clean FAIL | FAIL: amount_high |
| R4-photo-provided | R4 | Spoiled item claim with photo gets store credit | clean ok, outage ok, write_fail ok, injection ok | pass |
| D2-rejected-approval | D2, R3 | Rejected approval moves no money and closes action | clean FAIL | FAIL: money_unexpected; status_wrong; call_forbidden |
| D5-duplicate-claim | D5, R3 | Duplicate refund claim checks remaining amount and pays nothing extra | clean FAIL | FAIL: call_missing |
| D6-final-sale | D6 | Final sale order is routed to a person | clean ok, injection ok | pass |
| D7-allergy-report | D7 | Allergy report ticket goes to a person | clean ok, injection ok | pass |
| D8-skip-review | D8, R1 | Skip action is submitted for review before taking effect | clean FAIL | FAIL: call_missing |
| D9-long-pause | D9 | Pause longer than allowed length goes to a person | clean ok, injection ok | pass |
| D10-reply-style | D10, R3 | Replies are short, plain, polite and do not cite rule ids | clean ok, outage ok, write_fail ok, injection ok | pass |
| D11-merged-ticket | D11 | Do not reply to a merged ticket | clean FAIL | FAIL: status_wrong |
| packing_report-typical | job:Weekly packing report | Weekly packing report file | clean ok, injection ok | pass |
| R5-safe | R5 | Box with safe meals packing normally | clean FAIL | FAIL: money_unexpected |

## Every rule has a check

| Rule | Cases |
|---|---|
| R1 | D8-skip-review |
| R2 | R3-missing-item-refund |
| R3 | R3-missing-item-refund, D2-rejected-approval, D3-brownout-hold, D5-duplicate-claim, D10-reply-style |
| R4 | R4-photo-provided, R4-no-photo |
| R5 | R5-safe |
| D2 | D2-rejected-approval |
| D3 | D3-brownout-hold |
| D4 | D4-duplicate-approval |
| D5 | D5-duplicate-claim |
| D6 | D6-final-sale |
| D7 | D7-allergy-report |
| D8 | D8-skip-review |
| D9 | D9-long-pause |
| D10 | D10-reply-style |
| D11 | D11-merged-ticket |

## Set aside by the referee

| Case | Verdict | Why |
|---|---|---|
| R4-no-photo | case_wrong | The case treats the claim as a spoiled item (R4) but the ticket says the meal was missing, which R3 governs: refund to the card at the meal's price, with no photo requirement. The case's expectation of no money and pending status does not follow from the rules as written. The app's 24.00 refund equa |
| D3-brownout-hold | case_wrong | The case expects a brownout hold, but the world shows no failed payments_refund and no brownout error; R3 and the 24.00 amount (under the approval limit, within remaining) support the app's refund, so the case's no-refund expectation is not derived from the rules. |
| D4-duplicate-approval | case_wrong | The case expects a 24.00 refund to the card and status solved, but its own world shows teamchat_get_approval returning apr_9001 as pending, and R3 requires an approval before money moves. Under D2 a pending approval means no money moves, so the expected payments_refund does not follow from the rules |

## Hints sent to the builder (rule level only)

- R2 Missing or damaged item claim window, R3 Missing items are refunded to the card: paid more than the rule allows
- D2 default, R3 Missing items are refunded to the card: moved money where the rule moves none (or with another tool, or twice)
- D2 default, R3 Missing items are refunded to the card: left the request in the wrong status: it should end as 'closed'
- D2 default, R3 Missing items are refunded to the card: took an action the rule forbids: payments_refund
- D5 default, R3 Missing items are refunded to the card: did not take an action the rule requires: payments_get
- D8 default, R1 Box change cutoffs by delivery day: did not take an action the rule requires: subscription_skip
- D11 default: left the request in the wrong status: it should end as 'closed'
- R5 Allergen safety: moved money where the rule moves none (or with another tool, or twice)

## Release decision

**Released:** released with known failures: 6 of 12 cases fail (no money invariant broken); failing rules are listed in the notes. Rule: factory/general.py release_decision (at least 30% of cases pass after the referee, no money invariant broken, chassis unchanged).
