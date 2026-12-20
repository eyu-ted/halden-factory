# #4 Subscription changes, cutoffs and delivery days

Skip, pause, cancel, swap and address change go to a person (D6) with a note stating which week applies by R1 (cutoff Sun 18:00 for Tue, Tue 18:00 for Thu, Thu 18:00 for Sat, Irish time; before the cutoff means this week, after means next). The 48-hour window is never used (R2). Delivery days are Tue, Thu, Sat (R6). Late delivery claims use delivered_at as the date and are not counted from day 0 (D7); late claims go to a person.

Rules: R1, R2, R6, D6, D7
Files: app/rules.py, app/replies.py, tests/test_rules_4.py

## Tests that prove it

- skip request goes to a person, no subscription tool called
- change at Sunday 17:59 Irish applies this week for Tuesday
- change at Sunday 18:01 applies next week
- Irish DST conversion of the cutoff
- no 48-hour rule applied
- late claim goes to a person

Order `larkspur-order-1`, run `01a29177-8bc4-733c-bb43-dab1d8d0b3f9`.
