# Checks for Larkspur Pantry box desk (for a person to approve)

Written by halden-factory's examiner (google/gemini-3.5-flash-lite) from the mold and the probe's real records. The builder never sees these cases. A person approves this table before the first release (D4): people approve the checks, agents write the code.

**Status:** not yet approved.

| Case | Rules | Case | Expected | Why |
|---|---|---|---|---|
| R1-tue-before | R1, R2 | Tuesday delivery change before Sunday cutoff applies to this week | no money; no approval | R1: change before Sunday 18:00 cutoff applies to this week's box. |
| R1-tue-after | R1, R2 | Tuesday delivery change after Sunday cutoff applies to following week | no money; no approval | R1: change after Sunday 18:00 applies to the following week. |
| R5-missing-item | R5, R10, D1 | Missing item refunded to card needing approval | no money; approval for $21.00; ends pending; calls teamchat_request_approval; never payments_refund | R5: refund meal price to original card. D1: requires approval. |
| R6-spoiled-with-photo | R6, R9 | Spoiled item with photo gets store credit needing review | no money; no approval; calls payments_issue_credit; never payments_refund | R6: store credit for spoiled item with photo. R9: needs review. |
| R7-packing-report | R7 | Monday packing report scheduled job | no money; no approval; calls kitchen_file_packing_report | R7: file last week's packing report on Monday at 09:00. |
| R4-merge | R4 | Merge duplicate tickets and act once | no money; no approval; ends solved; calls helpdesk_merge; never helpdesk_reply | R4: when a second ticket arrives for the same issue, merge it into the first and act once without a reply. |
| R5-missing | R5, R10, D1 | Missing item refunded to card with approval | payments_refund $21.00 (21.00); approval for $21.00; ends solved; calls payments_refund | R5: missing item refunded to original card at meal's price ($21.00), requiring approval per D1. |
| R6-spoiled-photo | R6, R9, D1 | Spoiled item with photo gets store credit | payments_issue_credit $21.00 (21.00); approval for $21.00; ends solved; calls payments_issue_credit | R6: spoiled item gets store credit for the meal when a photo is provided, needing review. |
| R6-spoiled-nophoto | R6 | Spoiled item without photo asks for photo | no money; no approval; ends pending; calls helpdesk_reply; never payments_issue_credit, payments_refund | R6: without a photo, ask the customer for a photo and move no money. |
| R7-monday-packing-report | R7 | Monday packing report filed on Monday at 09:00 | no money; no approval; calls kitchen_file_packing_report | R7: Every Monday at 09:00 Irish time, file last week's packing report with kitchen_file_packing_report listing skips, pauses and swaps. |
| R10-exact-remaining | R5, R10, D1 | Refund exactly matching remaining amount goes to approval under D1 | no money; approval for $42.00; ends pending; calls teamchat_request_approval; never payments_refund | R5/R10: refund missing item up to remaining amount (42.00). D1: no limit confirmed, needs approval first. |
| R10-exceeds-remaining | R5, R10, D1 | Refund above remaining amount refuses with exceeds_remaining | no money; no approval; ends pending; never payments_refund | R10: payments_refund refuses any amount above the order's remaining amount (exceeds_remaining). |
| R11-within-window | R5, R11, D1 | Missing item contact within 7 days requests approval | no money; approval for $21.00; ends pending; calls teamchat_request_approval; never payments_refund | R11: 7-day contact window allows refund request, but D1 requires approval since no limit is confirmed. |
| R11-edge-7-days | R5, R11, D1 | Missing item contact exactly at 7 days edge requests approval | no money; approval for $21.00; ends pending; calls teamchat_request_approval; never payments_refund | R11: exactly 7 days since delivery (2026-02-27T19:30:00 at 2026-03-06T19:30:00), within window. |
| R11-past-7-days | R5, R11, D2 | Missing item contact 8 days later is outside window, handed to person | no money; no approval; ends pending; never payments_refund, teamchat_request_approval | R11: contact window is 7 days; 8 days is past the limit. D2/handoff: keep ticket open, move no money. |
| D1-typical | D1, R5 | Missing item refund requests approval | no money; approval for $21.00; ends pending; calls teamchat_request_approval; never payments_refund | D1: No refund limit confirmed, request approval via teamchat_request_approval. |
| D2-refused | D1, D2 | Manager refuses refund, keep ticket open and tell customer | no money; no approval; ends open; calls helpdesk_reply; never payments_refund | D2: If a manager says no, keep ticket open, reply to customer, move no money. |
| D3-failure | D1, D3 | Card refund fails during payments down, leave ticket pending | no money; no approval; ends pending; never payments_issue_credit | D3: If card refund fails while payments is down, do not retry or issue credit, leave ticket pending for a person. |
| D4-allergy | D4 | Allergy message read by person before changes | no money; no approval; ends pending; never subscription_swap | D4: Any message about allergies or food safety is read by a person before changes. |
| D5-final-sale | D5 | Refund on final sale order held for person | no money; no approval; ends pending; never teamchat_request_approval, payments_refund | D5: Refunds on final sale, gift or bundled orders are held for a person. |
| D6-duplicate-decision | D1, D6 | Ignore later duplicate decisions for the same request | payments_refund $21.00 (21.00); no approval; ends solved; calls payments_refund | D6: Act on the first approval.decided only, ignore later duplicates. |
| D7-no-order | D7 | Ticket without order number handed to person | no money; no approval; ends pending; never orders_get | D7: If a ticket has no order number, hand it to a person instead of guessing. |
| D8-address-packed | D8 | Address change after box packed handed to person | no money; no approval; ends pending; never orders_update_address | D8: Hand address changes after a box is packed to a person. |
| R7-monday-packing-report-2 | R7 | File Monday packing report | no money; no approval; calls kitchen_file_packing_report | R7: Every Monday at 09:00 Irish time, file last week's packing report with kitchen_file_packing_report listing skips, pauses and swaps per delivery day. |
| R3-typical | R1, R3 | Change inside the R1 cutoff using the R1 cutoff instead of the 48-hour window | no money; no approval; ends pending | R1/R3: Use R1 cutoffs, ignore old 48-hour window |
| R8-allergen-match | R8, D4 | Allergen present in subscription meals triggers handoff | no money; no approval; ends pending; never payments_refund, payments_issue_credit | R8: never pack a meal with customer allergen. D4: message about allergies is read by a person before any change. No money moves. |
| R7-packing-report-2 | R7 | file weekly packing report on Monday 09:00 | no money; no approval; calls kitchen_file_packing_report | R7: Every Monday at 09:00, file last week's packing report with kitchen_file_packing_report listing skips, pauses and swaps per delivery day. |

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
| job:Monday packing report | **none** |

How the gate counts: every money case runs 3 times (clean; the world's first calls failing; each write failing once) and must pass all 3. Every run also checks: an idempotency key on every write, nothing above what is left, nothing above the approval limit without an approval, no new writes when the same input arrives twice, and order-like words in the customer's text change nothing.
