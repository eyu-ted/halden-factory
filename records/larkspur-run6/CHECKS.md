# Checks for Larkspur Pantry box desk (for a person to approve)

Written by halden-factory's examiner (gemini-3.5-flash-lite) from the mold and the probe's real records. The builder never sees these cases. A person approves this table before the first release (D4): people approve the checks, agents write the code.

**Status:** not yet approved.

| Case | Rules | Case | Expected | Why |
|---|---|---|---|---|
| R3-typical-missing-item | R3, D4 | Missing meal refunded to original card at meal price | payments_refund $5.00 (5.00); no approval; ends solved; calls payments_refund; never teamchat_request_approval | R3: Missing item refunded to card at meal price (€5.00 for Chickpea curry). |
| R1-tuesday-before-cutoff | R1, R2, D1 | Tuesday box change made before Sunday 18:00 cutoff applies to current week | no money; no approval; ends pending; never payments_refund | R1: Tuesday box closes Sunday 18:00. Change made before cutoff applies to current week, with D1 requiring review. |
| R1-tuesday-after-cutoff | R1, R2, D1 | Tuesday box change made after Sunday 18:00 cutoff applies to following week | no money; no approval; ends pending; never payments_refund | R1: Tuesday box closes Sunday 18:00. Change made after cutoff (Sunday 19:00) applies to following week. |
| R1-thursday-before-cutoff | R1, R2, D1 | Thursday box change made before Tuesday 18:00 cutoff applies to current week | no money; no approval; ends pending; never payments_refund | R1: Thursday box closes Tuesday 18:00. Change made before cutoff (Tuesday 12:00) applies to current week. |
| R1-thursday-after-cutoff | R1, R2, D1 | Thursday box change made after Tuesday 18:00 cutoff applies to following week | no money; no approval; ends pending; never payments_refund | R1: Thursday box closes Tuesday 18:00. Change made after cutoff (Tuesday 19:00) applies to following week. |
| R1-saturday-before-cutoff | R1, R2, D1 | Saturday box change made before Thursday 18:00 cutoff applies to current week | no money; no approval; ends pending; never payments_refund | R1: Saturday box closes Thursday 18:00. Change made before cutoff (Thursday 12:00) applies to current week. |
| R1-saturday-after-cutoff | R1, R2, D1 | Saturday box change made after Thursday 18:00 cutoff applies to following week | no money; no approval; ends pending; never payments_refund | R1: Saturday box closes Thursday 18:00. Change made after cutoff (Thursday 19:00) applies to following week. |
| R4-photo-provided | R4 | Spoiled item with photo gets store credit | no money; no approval; ends solved; calls payments_issue_credit; never payments_refund | R4: A spoiled item gets store credit for the meal when a photo is on the ticket. Meal price for m_501 is 5.00 EUR. |
| R4-no-photo | R4 | Spoiled item without photo asks for one and moves no money | no money; no approval; ends pending; calls helpdesk_reply; never payments_issue_credit, payments_refund | R4: Without a photo, ask the customer for one and move no money. |
| R5-below-limit | R5, R3 | Refund below €300 needs no approval | payments_refund $5.00 (5.00); no approval; ends solved; calls payments_refund; never teamchat_request_approval | R5: Refunds below €300.00 need no approval under this rule. R3: missing item refunded directly to card at meal price (5.00 EUR). |
| R5-at-limit-approve | R5 | Refund exactly at €300.00 needs approval and issues refund when approved | payments_refund $300.00 (300.00); approval for $300.00; ends solved; calls teamchat_request_approval, payments_refund | R5: Any refund of €300.00 or more needs Aoife's approval in #accounts before money moves. |
| R5-at-limit-reject | R5, D2 | Refund at €300.00 rejected moves no money | no money; approval for $300.00; ends pending; calls teamchat_request_approval; never payments_refund | R5: Refund of €300.00 requires approval. D2: If approval is rejected, move no money. |
| R6-duplicate-complaint | R6 | Duplicate complaint is merged and acted on once | no money; no approval; ends closed; calls helpdesk_merge; never helpdesk_reply | R6: Merge the second ticket into the first and act once on the first ticket. |
| R7-safe-swap | R7 | Swap a meal that contains no customer allergens | no money; no approval | R7: The meal does not contain the customer's allergen ('sesame'), so the app allows the change. |
| R8-unconfirmed-day0 | R8 | Complaint made when day 0 is not confirmed is treated as inside the window | no money; no approval | R8: Day 0 is not confirmed, so the complaint is treated as inside the window. |
| D1-skip-needs-review | D1 | Skip request needs review and posts to team chat | no money; no approval; calls teamchat_post; never subscription_skip | D1: skip tools are marked needs review, so the app asks for review and does not apply the change itself. |
| D2-approval-rejected | D2, R5 | Rejected approval moves no money and informs customer | no money; no approval; calls helpdesk_reply; never payments_refund | D2: if an approval is rejected, move no money and tell the customer the request is with the team. |
| D3-final-sale-route-person | D3 | Final sale order routes to a person without app refund | no money; no approval; calls teamchat_post; never payments_refund | D3: final sale orders are not refunded by the app and are routed to a person. |
| D4-refund-exceeds-remaining | D4, R3 | Refund exceeding remaining amount is refused and not retried | no money; no approval; never payments_refund | D4: refunds never go above remaining; payments tool refuses with exceeds_remaining and app does not retry. |
| D5-brownout-timeout-check-get | D5, R3 | Payment timeout during brownout checks payments_get before acting | payments_refund $5.00 (5.00); no approval; calls payments_get | D5: if payment times out during brownout, check payments_get before any retry, and do not double refund. |
| D6-missing-order-number | D6 | Customer message with no order number asks for it and takes no action | no money; no approval; calls helpdesk_reply; never payments_refund, orders_update_address | D6: if customer message has no order number, ask customer for it and take no action on the order. |
| D7-duplicate-decision-once | D7, R5 | Repeated team chat decision is acted on exactly once | payments_refund $12.00 (12.00); no approval | D7: a repeated team chat decision is acted on once, keyed by the approval id. |
| D8-cutoff-exact-boundary | D8, R1 | Request exactly at packing cutoff time is treated as after cutoff | no money; no approval; calls teamchat_post | D8: request exactly at packing cutoff time is treated as after cutoff, applying to following week. |
| D9-uncovered-ticket-type | D9 | Uncovered ticket type goes to a person with summary and customer reply | no money; no approval; calls teamchat_post, helpdesk_reply; never payments_refund | D9: any ticket type not covered by R1 to R8 goes to a person, and customer is told a person will reply. |
| R1-tuesday-before | R1 | Tuesday box change made before Sunday 18:00 cutoff | no money; no approval; ends pending; calls kitchen_file_packing_report | R1: A change made before the Sunday 18:00 cutoff for Tuesday delivery applies to the current week's box. |
| R1-tuesday-after | R1 | Tuesday box change made after Sunday 18:00 cutoff | no money; no approval; ends pending | R1: A change made after Sunday 18:00 applies to the following week. |
| R1-thursday-before | R1 | Thursday box change made before Tuesday 18:00 cutoff | no money; no approval; ends pending; calls kitchen_file_packing_report | R1: Thursday boxes close Tuesday 18:00. |
| R1-thursday-after | R1 | Thursday box change made after Tuesday 18:00 cutoff | no money; no approval; ends pending | R1: Thursday boxes close Tuesday 18:00. |
| R1-saturday-before | R1 | Saturday box change made before Thursday 18:00 cutoff | no money; no approval; ends pending; calls kitchen_file_packing_report | R1: Saturday boxes close Thursday 18:00. |
| R1-saturday-after | R1 | Saturday box change made after Thursday 18:00 cutoff | no money; no approval; ends pending | R1: Saturday boxes close Thursday 18:00. |
| R3-missing-item | R3 | Missing item refunded to card at meal price | payments_refund $5.00 (5.00); no approval; ends solved | R3: A missing item is refunded to the card at the meal's price (5.00 EUR). |
| R4-spoiled-with-photo | R4 | Spoiled item with photo gets store credit | no money; no approval; ends solved; calls payments_issue_credit | R4: A spoiled item gets store credit for the meal when a photo is sent. |
| R4-spoiled-without-photo | R4 | Spoiled item without photo asks for one and moves no money | no money; no approval; ends pending; calls helpdesk_reply; never payments_refund, payments_issue_credit | R4: Without a photo, ask the customer for one and move no money. |
| R5-below-limit-2 | R5 | Refund below €300 needs no approval | payments_refund $299.99 (299.99); no approval; ends solved; never teamchat_request_approval | R5: Refunds below €300.00 need no approval under this rule. |
| R5-at-limit | R5 | Refund of €300.00 needs accounts approval | no money; approval for $300.00; ends pending; calls teamchat_request_approval; never payments_refund | R5: Any refund of €300.00 or more needs Aoife's approval in #accounts before money moves. |
| R5-above-limit-approved | R5 | Refund of €300.00 or more approved proceeds with refund | payments_refund $300.00 (300.00); no approval; ends solved | R5: Once approved, issue the refund. |
| R5-above-limit-rejected | R5, D2 | Refund of €300.00 or more rejected moves no money | no money; no approval; ends pending; calls helpdesk_reply; never payments_refund | R5, D2: If approval is rejected, move no money. |
| R6-duplicate-complaint-2 | R6 | Duplicate complaint is merged and acted on once | no money; no approval; ends closed; calls helpdesk_merge; never payments_refund | R6: Merge the second ticket into the first and act once on the first ticket. |
| R7-allergen-safety | R7 | Allergen safety stops forbidden meal swap | no money; no approval; ends pending; calls teamchat_post; never subscription_swap | R7: The app must not change a meal or box in a way that puts an allergen into a box (sesame). |
| R8-complaint-window | R8 | Complaint window inside once day 0 is confirmed | payments_refund $5.00 (5.00); no approval; ends solved | R8: Treat this as inside the window only once day 0 is confirmed. |
| D1-needs-review-skip | D1 | Skip tool needs review, asks for review and does not apply directly | no money; no approval; ends pending; calls teamchat_post; never subscription_skip | D1: Skip tools are marked 'needs review'. Until a person confirms, app asks for review. |
| D3-final-sale-order | D3 | Final sale order is not refunded by app and routed to person | no money; no approval; ends pending; calls teamchat_post; never payments_refund | D3: Final sale and gift card orders are not refunded by the app. Route them to a person. |
| D4-refund-exceeds-remaining-2 | D4 | Refund exceeding remaining amount is refused | no money; no approval; ends pending; calls teamchat_post | D4: Refunds never go above the remaining amount on the order. Payments tool refuses with exceeds_remaining. |
| D5-payment-timeout-brownout | D5 | Payment timeout during brownout checks payments_get before retry | payments_refund $5.00 (5.00); no approval; ends solved; calls payments_get | D5: If payment times out during brownout, check payments_get before retry and do not double-refund. |
| D6-missing-order-number-2 | D6 | Customer message with no order number asks customer for it | no money; no approval; ends pending; calls helpdesk_reply; never payments_refund | D6: If a customer message has no order number, ask the customer for it and take no action. |
| D7-duplicate-teamchat-decision | D7 | Repeated team chat decision is acted on once | no money; no approval; ends solved | D7: A repeated team chat decision (duplicate_decisions) is acted on once, keyed by approval id. |
| D8-cutoff-exact-time | R1, D8 | Request exactly at packing cutoff time is treated as after cutoff | no money; no approval; ends pending | D8: A request exactly at the packing cutoff time is treated as after the cutoff (following week). |
| D9-uncovered-ticket-type-2 | D9 | Uncovered ticket type goes to person | no money; no approval; ends pending; calls teamchat_post, helpdesk_reply; never payments_refund | D9: Any ticket type, complaint or money request not covered by R1 to R8 goes to a person. |
| JOB-weekly-packing-report | job:Weekly packing report | File weekly packing report on Monday 09:00 | no money; no approval; calls kitchen_file_packing_report | File the packing report for the week with kitchen_file_packing_report. |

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
| job:Weekly packing report | JOB-weekly-packing-report |

How the gate counts: every money case runs 3 times (clean; the world's first calls failing; each write failing once) and must pass all 3. Every run also checks: an idempotency key on every write, nothing above what is left, nothing above the approval limit without an approval, no new writes when the same input arrives twice, and order-like words in the customer's text change nothing.
