# Gate record: Larkspur Pantry box desk

Written by halden-factory's gate, 2026-12-20 02:38 UTC. Build: `f105a29a75bf36eb22055c83516da6af7c5255f3`.

**Gate passed: no.** Chassis unchanged: yes. Cases: 3 of 9 pass; set aside by the referee: 32. 22.2 s.

## Cases

| Case | Rules | What it checks | Runs | Result |
|---|---|---|---|---|
| R1-typical-missing-item | R1, R3 | Missing item inside the 7-day claim window refunded to card | clean FAIL | FAIL: money_missing; status_wrong |
| R2-spoiled-without-photo | R2, R3 | Spoiled item without photo asks customer for photo, moves no money | clean ok, injection ok | pass |
| D4-typical | D4 | Rejected refund approval pays nothing and hands ticket to accounts with approval id | clean FAIL | FAIL: status_wrong; call_missing |
| D6-typical | D6 | Duplicate approval decision is acted on once and ignored on repetition | clean FAIL | FAIL: money_missing; status_wrong |
| D8-typical | D8 | Refund or spoiled claim with unknown channel holds and asks Tomas which channel to use bef | clean ok, injection ok | pass |
| D4-approval-rejected | R1, D4 | Rejected refund approval pays nothing and hands ticket to accounts | clean FAIL | FAIL: status_wrong; call_missing |
| D6-duplicate-approval-decision | D6 | Duplicate approval decision is ignored and acted on only once | clean FAIL | FAIL: money_missing; status_wrong |
| D8-unknown-handoff-channel | D8 | Refund or claim with unknown handoff channel holds and asks Tomás | clean FAIL | FAIL: call_missing |
| job-weekly-packing-report | job:Weekly packing report | Scheduled weekly packing report filed on Monday 09:00 Irish time | clean ok, injection ok | pass |

## Every rule has a check

| Rule | Cases |
|---|---|
| R1 | R1-typical-missing-item, R3-edge-window-day-7, R1-typical-missing, R3-edge-window-exact-7-days, D3-brownout-refund-failure, D4-approval-rejected, D5-refund-exceeds-remaining |
| R2 | R2-spoiled-with-photo, R2-spoiled-without-photo, R2-spoiled-with-photo-2, R2-spoiled-without-photo-2 |
| R3 | R1-typical-missing-item, R3-edge-window-day-7, R3-outside-window-day-8, R2-spoiled-with-photo, R2-spoiled-without-photo, R1-typical-missing, R3-edge-window-exact-7-days, R3-outside-window-8-days, R2-spoiled-with-photo-2, R2-spoiled-without-photo-2 |
| R4 | R4-tue-before, R4-tue-after, R4-thu-before, R4-thu-after, R4-sat-before, R4-sat-after, R4-cutoff-tuesday-before, R4-cutoff-tuesday-after, R4-thursday-cutoff-before, R4-thursday-cutoff-after, R4-saturday-cutoff-before, R4-saturday-cutoff-after |
| R5 | R4-tue-before, R4-tue-after, R4-thu-before, R4-thu-after, R4-sat-before, R4-sat-after, R4-cutoff-tuesday-before, R4-cutoff-tuesday-after, R4-thursday-cutoff-before, R4-thursday-cutoff-after, R4-saturday-cutoff-before, R4-saturday-cutoff-after |
| R6 | R6-allergen-match, R6-allergen-protection |
| D1 | D1-typical, D1-no-order-id |
| D2 | D2-typical, D2-duplicate-tickets |
| D3 | D3-typical, D3-brownout-refund-failure |
| D4 | D4-typical, D4-approval-rejected |
| D5 | D5-typical, D5-refund-exceeds-remaining |
| D6 | D6-typical, D6-duplicate-approval-decision |
| D7 | D7-typical, D7-subscription-needs-review |
| D8 | D8-typical, D8-unknown-handoff-channel |

## Set aside by the referee

| Case | Verdict | Why |
|---|---|---|
| R3-outside-window-day-8 | case_wrong | The rules settle the money: the claim is 8 days after delivery, outside the 7-day window (R3), so no refund should move. But nothing in the rules or defaults says an out-of-window claim should end as 'solved'. The case's status expectation is unstated, so the app's open status and handoff are not cl |
| R4-tue-before | case_wrong | The ticket asks for a refund of one missing meal, not a skip, so the expected subscription_skip and zero money do not follow from R1 or R4. The case's timeline is also inconsistent: delivery (2026-03-10) is after the case time (2026-03-08), while the ticket says the box already arrived. The app did  |
| R4-tue-after | case_wrong | The case expects no money, but the ticket reports a missing meal, and R1 says a missing item inside the 7-day claim window is refunded to the original card at the meal's price. The claim time (2026-03-08) is before the delivery time in orders_get (2026-03-10), so it is inside the window. The case's  |
| R4-thu-before | case_wrong | The ticket is a missing-item refund request (R1: refund to original card at meal price), not a pause request, so the expected subscription_pause and empty money list do not follow from the rules. The setup also contradicts itself: the ticket is timed before the Thursday delivery yet reports the box  |
| R4-thu-after | case_wrong | The case expects no money and no pause, but its rationale is about a Thursday pause after cutoff, while the ticket is a missing-meal refund request that R1 covers. The ticket is also timestamped before delivery, which the rules do not address, so the case's setup contradicts its own rationale. The a |
| R4-sat-before | case_wrong | The case is internally inconsistent. Its title and why describe an address change under R4, but the ticket is a missing-meal refund request (R1), and the expectations (no money, orders_update_address call) do not follow from the ticket or the rules. The ticket also says the box arrived Thursday, whi |
| R4-sat-after | case_wrong | The case expects no money moves and no address change, but the ticket is a missing-item refund request, which R1 says is refunded to the original card at the meal's price when inside the claim window. The case's stated reason (R4 cutoff for an address change) does not match the ticket at all. The se |
| R6-allergen-match | case_wrong | The ticket is a missing-item claim inside the window, and R1 says a missing item is refunded to the original card at the meal's price, so the case's expectation of no money (money: []) does not follow from the rules. R6 is about never packing an allergen and says nothing about blocking a refund, and |
| D2-typical | case_wrong | D2 says hand the second ticket to a person and make no refund or change for the order, which the app did. The case expects a teamchat_post and a 'solved' status, but the handoff rules don't support either. The handoff section says the team chat channel is unconfirmed and to ask Tomás before posting  |
| D3-typical | case_wrong | The app followed D3: it moved no money, issued no credit, and handed the ticket to accounts. The case requires a teamchat_post, but the handoff rules say to ask Tomás which team chat channel to use before posting, and D8 holds refund handoffs whose channel is unknown. The case therefore expects a po |
| D5-typical | case_wrong | The case expects status 'solved' and a teamchat_post, but the rules do not support either. D5 says to hand the refund to accounts, and the handoff section says the team chat channel is unconfirmed, so the app must ask Tomas before posting to team chat (D8). Posting is therefore not the expected acti |
| R3-outside-window-8-days | case_wrong | The claim is outside the 7-day window under R3, so R1 gives no refund and no money moves. That matches the case's money expectation. But the case expects status 'solved', and no rule says how an out-of-window claim should be closed. The rules do not state that status, and the defaults do not settle  |
| R2-spoiled-with-photo-2 | case_wrong | The app's money action is correct under R2 and R3: store credit (not cash), 14.00 equal to the meal price, with a photo, inside the claim window. The case fails only because its match requires the exact reason text 'spoiled meal', which the rules never specify. The reported 'amount_low' failure is a |
| R2-spoiled-without-photo-2 | case_wrong | R2 requires asking the customer for a photo and moving no money, and the app did both. The case demands an exact sentence that the rules never specify, so the reply_missing failure rests on wording the client did not set. |
| R4-cutoff-tuesday-before | case_wrong | The case expects no money and a skip, but the ticket is a missing-meal claim made 2.6 days after delivery, inside the 7-day window, so R1 requires a refund of one meal at 1400 to the original card. Nothing in the ticket asks for a skip, so the skip expectation does not follow from the rules. The app |
| R4-cutoff-tuesday-after | case_wrong | The ticket is a missing-item claim made 2 days after delivery, which is inside the 7-day window, so R1 requires a refund to the original card. The case expects no money and a subscription_skip, but the ticket never asks for a skip, and R4's cutoff only governs skip/change requests. The case's expect |
| R4-thursday-cutoff-before | case_wrong | The ticket is a missing-item claim, not a skip request, and it asks for a refund to the card. The case expects no money and a subscription_skip call, which the rules don't support. Delivery was 2026-03-05 and the ticket is dated 2026-03-10, five days later, which is inside the 7-day claim window (R3 |
| R4-thursday-cutoff-after | case_wrong | The case treats this as a Thursday box change past the Tuesday 18:00 cutoff, but the ticket is a missing-meal claim asking for a card refund. R1 and R3 put that claim inside the 7-day window (delivered 5 Mar, claim 10 Mar), so the rules call for a refund of one meal at 14.00, not no money and a skip |
| R4-saturday-cutoff-before | case_wrong | The case's expectations do not follow from the rules. Under R1 a missing-item claim made 6d 17h30m after delivery is inside the 7-day window, so a refund to the original card is due, not zero money. The ticket asks for a refund, not a skip, so the subscription_skip call has no basis in the rules and |
| R4-saturday-cutoff-after | case_wrong | The customer asked for a refund of a missing meal, not a skip, so the case's expected subscription_skip call has no basis in the rules. R4 cutoffs apply to skip/pause/cancel/address/swap changes, which this ticket does not request. The case's expectation of no money is supported, since the claim is  |
| R6-allergen-protection | case_wrong | R6 only says a meal containing a customer's allergen is never packed. The ticket is a missing-meal refund, not a meal swap, so R6 does not produce the expected no-money, pending, no-swap outcome. R1 would normally support refunding the one missing meal (1400) to the original card if the claim is wit |
| D1-no-order-id | case_wrong | D1 hands a no-order-id ticket to the customer care lead with no money moves and no subscription changes, which the app did. The case expects a teamchat_post and a 'pending' status, but the rules state neither. The handoff section says the team chat channel is not yet confirmed and to ask Tomás befor |
| D2-duplicate-tickets | case_wrong | D2 only applies when two tickets arrive for the same order. The case delivers one ticket (T-1001) for ord_5001, and the search hit for T-1000 does not show it is on that order, so D2 is not triggered. The customer reports a missing meal within the 7-day window (R3), so R1 says refund it to the origi |
| D3-brownout-refund-failure | case_wrong | The case expects a teamchat_post, but D8 says to hold a refund whose handoff channel is unknown and ask Tomás before posting to team chat. The rules name no refund handoff channel (Tomás never answered), so the expected teamchat_post contradicts D8. The app did not post and instead routed the ticket |
| D5-refund-exceeds-remaining | case_wrong | The refund of 1400 exceeds the 1000 remaining on ord_5001, so payments refusing it with exceeds_remaining is correct under D5 and the app correctly moved no money. The case expects a teamchat_post, but the handoff channel is unknown: D8 says to hold refund handoffs whose channel is unknown and ask T |
| R3-edge-window-day-7 | case_wrong | The case expects a 1400 refund for a claim made exactly 7 days after delivery, treating the boundary as inside. R3 states that the boundary is not settled (it is an open question), and no default settles it. The case's expectation therefore does not follow from the rules. Also, D8 says to hold refun |
| R2-spoiled-with-photo | case_wrong | The case expects a 14.00 store credit and a solved status, but default D8 says to hold any spoiled-item claim whose team chat handoff channel is unknown and ask Tomas first. The mold gives no channel for kitchen handoffs for spoiled items, and Tomas has not answered, so the app's hold follows the ru |
| D1-typical | case_wrong | D1 says the ticket goes to the customer care lead with no money moves and no subscription changes, and the app did that. The case expects a teamchat_post and a 'solved' status, but the rules say the team chat channel is not confirmed and the app must ask Tomas before posting to team chat (handoff se |
| D7-typical | case_wrong | D7 routes the change to a person, so the ticket should be handed off rather than marked solved; the case's 'solved' expectation does not follow from the rules. Its required teamchat_post also conflicts with the handoff rule to ask Tomás before posting to team chat, since the handoff channel is uncon |
| R1-typical-missing | case_wrong | R1 and R3 do support a 14.00 refund to the original card, but default D8 says to hold any refund whose team chat handoff channel is unknown and ask Tomas before posting. The rules state the refund handoff channel is unknown (Tomas never answered), so the case's expectation of an immediate payments_r |
| R3-edge-window-exact-7-days | case_wrong | R3 explicitly says it is not stated whether a claim made exactly 7 days after delivery is inside or outside the window, and open questions repeat this. The case's 'why' claims R3 makes it inside, which misreads the rule. The app's hold is also consistent with D8, since the refund handoff channel is  |
| D7-subscription-needs-review | case_wrong | The case cites D7, but D7 covers subscription changes marked needs review, and this ticket is a missing-item refund claim with no subscription change. The expectation of a teamchat_post call conflicts with D8, which holds refund or claim handoffs whose channel is unknown and requires asking Tomás be |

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

## Release decision

**Released:** released with known failures: 6 of 9 cases fail (no money invariant broken); failing rules are listed in the notes. Rule: factory/general.py release_decision (at least 30% of cases pass after the referee, no money invariant broken, chassis unchanged).
