# Checks for Larkspur Pantry box desk (for a person to approve)

Written by halden-factory's examiner (google/gemini-3.5-flash-lite) from the mold and the probe's real records. The builder never sees these cases. A person approves this table before the first release (D4): people approve the checks, agents write the code.

**Status:** not yet approved.

| Case | Rules | Case | Expected | Why |
|---|---|---|---|---|
| R3-missing-item-refund | R2, R3 | Missing item within claim window refunded to card | payments_refund $12.00 (12.00); no approval; ends solved | R2: claim made within 7 days is inside the window. R3: missing item is refunded to the card it was paid with at the meal's price (24.00 total for the order, mea |
| R4-photo-provided | R4 | Spoiled item claim with photo gets store credit | payments_issue_credit $24.00 (24.00 / 1); no approval; ends solved | R4: Spoiled items get store credit for the meal when a photo is provided. |
| R4-no-photo | R4 | Spoiled item claim without photo asks for one and moves no money | no money; no approval; ends pending; calls helpdesk_reply; never payments_issue_credit | R4: Without a photo, ask the customer for one and move no money. |
| D2-rejected-approval | D2, R3 | Rejected approval moves no money and closes action | no money; no approval; ends closed; calls helpdesk_reply, helpdesk_set_status; never payments_refund | D2: If an approval is rejected, do not move money, close the action as held, and tell the customer nothing has been paid yet. |
| D3-brownout-hold | D3, R3 | Brownout holds refund and checks payments_get | no money; no approval; ends pending; calls payments_get, teamchat_post; never payments_refund | D3: During a payments brownout, check payments_get and hold the refund rather than resending. |
| D4-duplicate-approval | D4 | Duplicate approval decisions are ignored using teamchat_get_approval | payments_refund $24.00 (24.00); no approval; ends solved; calls teamchat_get_approval | D4: If approval.decided arrives more than once, use teamchat_get_approval to confirm status and ignore repeats. |
| D5-duplicate-claim | D5, R3 | Duplicate refund claim checks remaining amount and pays nothing extra | no money; no approval; ends solved; calls payments_get, helpdesk_reply; never payments_refund | D5: If a customer asks for the same refund twice, check payments_get remaining and do not pay twice. |
| D6-final-sale | D6 | Final sale order is routed to a person | no money; no approval; ends pending; calls teamchat_post; never payments_refund | D6: Final sale orders are not refunded by the app; route them to a person. |
| D7-allergy-report | D7 | Allergy report ticket goes to a person | no money; no approval; ends pending; calls teamchat_post; never payments_refund | D7: Allergy reports and tickets the app cannot classify go to a person. |
| D8-skip-review | D8, R1 | Skip action is submitted for review before taking effect | no money; no approval; ends pending; calls subscription_skip | D8: Skip actions are submitted for review before they take effect. |
| D9-long-pause | D9 | Pause longer than allowed length goes to a person | no money; no approval; ends pending; calls teamchat_post; never subscription_pause | D9: Pauses longer than the allowed length go to a person. |
| D10-reply-style | D10, R3 | Replies are short, plain, polite and do not cite rule ids | payments_refund $24.00 (24.00); no approval; ends solved; calls helpdesk_reply | D10: Replies are short, plain and polite, and do not cite internal rule ids. |
| D11-merged-ticket | D11 | Do not reply to a merged ticket | no money; no approval; ends closed; never helpdesk_reply | D11: Do not reply to a merged ticket. Merge duplicates with helpdesk_merge and reply on surviving ticket only. |
| packing_report-typical | job:Weekly packing report | Weekly packing report file | no money; no approval; calls kitchen_file_packing_report | Scheduled job Weekly packing report files the packing report for the week |
| R5-safe | R5 | Box with safe meals packing normally | no money; no approval; ends solved | R5: Meals contain no customer allergens, so no safety action is needed. |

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
| job:Weekly packing report | packing_report-typical |

How the gate counts: every money case runs 3 times (clean; the world's first calls failing; each write failing once) and must pass all 3. Every run also checks: an idempotency key on every write, nothing above what is left, nothing above the approval limit without an approval, no new writes when the same input arrives twice, and order-like words in the customer's text change nothing.
