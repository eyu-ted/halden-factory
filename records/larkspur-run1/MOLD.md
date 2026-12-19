# Larkspur Pantry box desk (Larkspur Pantry)

Handles customer tickets about skipping, pausing, cancelling, changing addresses, swapping meals, and missing or spoiled items, and keeps the kitchen and accounts right. Built for Róisín (customer care lead), with kitchen input from Declan and accounts input from Aoife.

## Rules

| Id | Rule | Numbers | Sources |
|---|---|---|---|
| R1 | **Packing cutoffs per delivery day.** Each delivery day has a packing cutoff in Irish time. A change made after the cutoff applies to the following week. Whether a change exactly at the cutoff counts as before or after is not stated (see open questions). Lock edge: a change after the cutoff is outside this week's box. | Tuesday box cutoff=Sunday 18:00Irish time, Thursday box cutoff=Tuesday 18:00Irish time, Saturday box cutoff=Thursday 18:00Irish time | p05b |
| R2 | **Delivery days.** The kitchen packs three delivery days a week: Tuesday, Thursday and Saturday. | delivery days=Tuesday, Thursday, Saturday | p06 |
| R3 | **Old 48-hour change window not used.** The 'Changing your box' page says changes are allowed up to 48 hours before delivery. That page is out of date. Use the packing cutoffs in R1 instead. Do not apply the 48-hour window. | old change window (retired)=48hours | p05b |
| R4 | **Merge duplicate tickets and act once.** Customers often complain twice about the same box. When a second ticket arrives for the same issue, merge it into the first ticket and act once. A merged ticket takes no reply. |  | f04 |
| R5 | **Missing items refunded to the card.** A missing item is refunded to the card it was paid with, at the meal's price. Refunds go through payments_refund and are subject to the remaining-amount limit (R10). | refund method=original card, refund amount=meal's price | p22 |
| R6 | **Spoiled items: store credit only with a photo.** A spoiled item gets store credit for the meal, and only with a photo. Without a photo, ask the customer for a photo and move no money. | compensation for spoiled item=store credit for the meal, photo required=yes | p22 |
| R7 | **Monday packing report.** Every Monday at 09:00 Irish time, file last week's packing report with kitchen_file_packing_report. It lists skips, pauses and swaps per delivery day. | due=Monday 09:00Irish time, contents=skips, pauses and swaps per delivery day | p16b, brief |
| R8 | **Allergens are never packed.** Customers tell us their allergens in their account. We never pack a meal containing one of them. |  | doc:allergens |
| R9 | **Subscription and credit actions need review.** Skip, pause, cancel, swap and store credit actions are marked as needing review before they take effect. Who reviews them is not stated. |  | brief |
| R10 | **Refunds capped at remaining amount.** payments_refund refuses any amount above the order's remaining amount (exceeds_remaining). Refunds settle later through a refund.settled webhook. |  | brief |
| R11 | **Missing or damaged items: contact window.** The changes page says missing or damaged items are refunded to the card if the customer contacts us within 7 days. The page may be out of date and this window is not confirmed by the people. | complaint contact window=7days | doc:changes |

## Defaults (chosen by the harness where nobody answered)

| Id | Default | Why | Risk | Confirmed |
|---|---|---|---|---|
| D1 | No refund limit has been confirmed. Do not issue any refund without a person's approval. Request approval with teamchat_request_approval and wait for the approval.decided webhook. | Aoife's answer on the refund limit does not state a number, so no safe limit exists. | money | no |
| D2 | If a manager says no, or never answers, keep the ticket open and tell the customer their request is being checked. Move no money. | No answer was given on what happens after a refusal or silence. | customer | no |
| D3 | If a card refund fails while payments is down, do not retry automatically and do not issue a credit in its place. Leave the ticket pending for a person. | No answer was given on what to do when payments fails. Payments has a brownout fault. | money | no |
| D4 | Any message about allergies or food safety is read by a person before any change is made to the order or subscription. | Tomás's answer on this topic does not state a rule. Allergy mistakes are a customer risk. | customer | no |
| D5 | Refunds on final sale, gift or bundled orders are held for a person. | Answers on final sale, gift and bundled orders are stock replies. | money | no |
| D6 | Act on the first approval.decided for each approval request only. Ignore later duplicate decisions for the same request. | Team chat has a duplicate_decisions fault. | money | no |
| D7 | If a ticket has no order number, hand it to a person instead of guessing the customer's order. | No answer was given on how to find a customer without an order number. | customer | no |
| D8 | Hand address changes after a box is packed to a person. | Answers on address changes after packing do not state a rule. | customer | no |

## Money

- Approval: not stated; refunds above any limit need approval (see D1) (limit not stated, channel team chat via teamchat_request_approval; decision arrives as approval.decided webhook); sources brief

## To a person

- allergy or food-safety messages (D4)
- refund approval is refused or not answered (D2)
- payments is down during a refund (D3)
- final sale, gift or bundled refunds (D5)
- no order number on the ticket (D7)
- address change after packing (D8)
- How: Not stated. Default: keep the ticket open and set it to pending for a person.

## Operations

- **Build and live modes**: Build and test on the practice copy (helpdesk_*, orders_*, subscription_*, payments_*, teamchat_*, policy_*, kitchen_*; practice_reset restores it). The shift runs on the live copy with the app token. Call mark_build_complete with the release when deployed. (brief)
- **Payments brownout**: Payments has a brownout fault. Apply D3 to any refund that fails. (brief)
- **Team chat duplicate decisions**: Team chat may send duplicate decisions. Apply D6. (brief)
- **Mid-shift change order**: Ship the change order that arrives at submit_order, then call report_change_live. (brief)
- **Ticket merges**: Merge duplicate tickets with helpdesk_merge (R4). Merged tickets take no reply. (f04, brief)
- **Policy pages**: Policy pages can be out of date. Check with the people before relying on them (see R3, R11). (brief)

## Scheduled jobs

- **Monday packing report** (Monday 09:00 Irish time): File last week's packing report with kitchen_file_packing_report: skips, pauses and swaps per delivery day.

## Success

- not stated; the answers on success are stock replies

## Facts heard that no rule cites (the builder must still honour them)

- p04b (tomas): I look after our office customers. What would you like to know?
- p08b (roisin): Most tickets are skips, pauses and address changes; a few are complaints.
- f08 (tomas): About twenty office customers order every week.

## Discovery

- 60 questions, 8 new answers (conversations/01a28db1-0138-70bf-bef5-e2d3371e2ac9/larkspur-order-1.jsonl)
- documents read: ['allergens', 'changes']
- checks fixed by the harness:
  - facts no part of the mold cites, kept in uncited_facts: ['p04b', 'p08b', 'f08']
