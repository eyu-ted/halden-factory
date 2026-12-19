# Larkspur Pantry box desk (Larkspur Pantry)

A box desk that takes customer tickets about skips, pauses, cancels, address changes, meal swaps and missing or spoiled items, acts on them in the helpdesk, orders, subscription and payments systems, routes money and review decisions through team approval, and keeps the kitchen informed. Only the rules and facts below are stated by the client; everything else is a flagged default or an open question.

## Rules

| Id | Rule | Numbers | Sources |
|---|---|---|---|
| R1 | **Box change cutoffs by delivery day.** Each delivery day has a packing cutoff in Irish time. Tuesday boxes close Sunday 18:00; Thursday boxes close Tuesday 18:00; Saturday boxes close Thursday 18:00. A change made before the cutoff applies to that delivery. A change made after the cutoff applies to the following week. Edge: the exact cutoff minute is inside or outside is not stated (see open questions). | Tuesday box cutoff=Sunday 18:00Irish time, Thursday box cutoff=Tuesday 18:00Irish time, Saturday box cutoff=Thursday 18:00Irish time, Change after cutoff=applies to following week | p08 |
| R2 | **Missing or damaged item claim window.** Customers can claim missing or damaged items by contacting us within 7 days. Edge: a claim made within 7 days is inside the window. Day 0 and the exact 7-day edge are not stated. | Claim window=7days | doc:changes |
| R3 | **Missing items are refunded to the card.** A missing item is refunded to the card it was paid with, at the meal's price. The refund goes through an approval before money moves (see money). | Refund destination=card the order was paid with, Refund amount=meal's price | p10c |
| R4 | **Spoiled items get store credit, only with a photo.** A spoiled item gets store credit for the meal, and only when the customer sends a photo. Without a photo, ask the customer for one and move no money. Store credit is never cash. | Credit for spoiled meal=store credit for the meal, Photo required=yes | p10c |
| R5 | **Allergen safety.** We never pack a meal containing one of the customer's allergens. Customers record their allergens in their account. |  | doc:allergens |

## Defaults (chosen by the harness where nobody answered)

| Id | Default | Why | Risk | Confirmed |
|---|---|---|---|---|
| D2 | If an approval is rejected or never comes back, do not move money. Close the action as held and tell the customer nothing has been paid yet. | The answer about rejected or missing approvals was a repeat, so no rule is stated. | money | no |
| D3 | During a payments brownout, do not resend a failed payments_refund. Check payments_get for the paid, refunded and remaining amounts, then hold the refund and queue it for a person. | The brownout answer was a repeat. Resending could pay twice. | money | no |
| D4 | Act once per approval id. If approval.decided arrives more than once, use teamchat_get_approval to confirm status and ignore repeats. | Team chat has a duplicate_decisions fault and no answer says how to handle it. | money | no |
| D5 | If a customer asks for the same refund or credit twice, check payments_get remaining and existing credits first. Do not pay the same claim twice. | The repeat-request answer was a repeat. Use the remaining-amount check as the safe guard. | money | no |
| D6 | Final sale orders and gift card orders are not refunded by the app; route them to a person. | Final sale and gift card answers were unclear or stock replies. | money | no |
| D7 | Legal threats, allergy reports and any ticket the app cannot classify go to a person. | No answer states which tickets go to a person. Safest choice is human review. | customer | no |
| D8 | Skip, pause, cancel and meal swap actions are submitted for review before they take effect. | The subscription tools are marked as needing review in the tool list. | customer | no |
| D9 | Pauses longer than the allowed length, and pauses requested before any stated notice, go to a person. | The pause length and notice rules were not stated. | customer | no |
| D10 | Replies are short, plain and polite. They do not promise anything beyond the rules above, and they do not cite internal rule ids. | No reply style was stated. | customer | no |
| D11 | Do not reply to a merged ticket. Merge duplicates with helpdesk_merge and reply on the surviving ticket only. | The helpdesk tools say a merged ticket takes no reply. | low | no |

## Money

- Approval: Refunds of €300.00 or more need my approval in #accounts before money moves. (limit 299.99, channel team chat via teamchat_request_approval; the approver and channel are not stated); sources p10c, brief, c02

## To a person

- Legal threats (default D7)
- Allergy reports (default D7)
- Final sale and gift card orders (default D6)
- Money or review cases where approval is rejected or not returned (default D2)
- Payments brownout refunds (default D3)
- How: Post to the team chat channel. The channel for each handoff type was not stated, so this is an open question.

## Operations

- **Modes and copies**: Build and test on the practice copy (helpdesk_*, orders_*, subscription_*, payments_*, teamchat_*, policy_*, kitchen_*). practice_reset restores it. In phase 2, act on the live copy with the app token. When deployed, call mark_build_complete with the release. (brief)
- **Clock and first cutoff**: The virtual clock starts Sunday 18:00 Irish time. That is exactly the Tuesday box cutoff (R1), so the first decisions happen at the cutoff boundary. (brief, p08)
- **Payments brownout**: Payments has a brownout fault. Follow default D3: check payments_get and hold refunds rather than resending. (brief)
- **Team chat duplicate decisions**: Team chat has a duplicate_decisions fault. Follow default D4: act once per approval id and confirm with teamchat_get_approval. (brief)
- **Refund limits and settlement**: payments_refund is refused above the remaining amount (exceeds_remaining). It settles later with a refund.settled webhook, so do not mark a refund done until that webhook arrives. (brief)
- **Merged tickets**: A merged duplicate is closed and takes no reply (ticket_merged). Reply only on the surviving ticket. (brief)
- **Change orders**: A change order arrives mid-shift at submit_order. Ship it and then call report_change_live. (brief)
- **Outdated policy page**: The Changing your box page says 48 hours before delivery to skip, pause or change. This is out of date. Use the cutoffs in R1 instead. (p08, doc:changes)

## Scheduled jobs

- **Weekly packing report** (Monday 09:00 Irish time): File the weekly packing report with the kitchen (kitchen_file_packing_report).

## Success

- Not stated. The only target offered, that every customer is sorted the same day, came from stock replies and is not a source.

## Facts heard that no rule cites (the builder must still honour them)

- p03b (tomas): I look after our office customers. What would you like to know?
- p04 (roisin): Most tickets are skips, pauses and address changes; a few are complaints.
- p05b (declan): We pack three delivery days a week: Tuesday, Thursday and Saturday.
- p12c (tomas): About twenty office customers order every week.

## Discovery

- 60 questions, 7 new answers (conversations/01a28eff-b010-775f-a268-828ff166a627/larkspur-order-1.jsonl)
- documents read: ['allergens', 'changes']
- checks fixed by the harness:
  - facts no part of the mold cites, kept in uncited_facts: ['p03b', 'p04', 'p05b', 'p12c']
