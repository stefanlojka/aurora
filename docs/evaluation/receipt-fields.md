# Reading a receipt's shop, date, total and currency (rules-1.25.0)

Step 2 of the [plan for receipts](../architecture/receipts.md). The rules (`ml/extraction/receipts.py`) were written from 530 of SROIE's receipts (CC BY 4.0, [license and handling](receipt-totals.md#the-data)) and nothing else, by an assistant that worked in a separate copy of the project. Every number here is a count; no receipt is quoted.

## Result on closed receipts (2026-12-22): every limit holds

The rules were frozen and then counted once on the 96 receipts of 49 other shops that nobody had read ([counts](receipt-fields.json)):

| Field | Right | Right, flagged | Wrong without a flag | Wrong, flagged | Missing |
|---|---|---|---|---|---|
| Total (96) | 51 | 12 | **0** | 13 | 20 |
| Date (95) | 34 | 43 | **2** | 4 | 12 |
| Shop (96) | 18 | 50 | **2** | 18 | 8 |

| Limit | Result | |
|---|---|---|
| Total right, flagged or not: at least 60% | 63 of 96 (66%) | holds |
| Total right without a flag: at least 45% | 51 of 96 (53%) | holds |
| Total wrong without a flag: at most 6% | 0 of 96 | holds |
| Date wrong without a flag: at most 10% | 2 of 95 (2%) | holds |
| Shop wrong without a flag: at most 10% | 2 of 96 (2%) | holds |

- **0 of 96 doesn't mean never.** With so few receipts, a true share of up to about 4% could give the same result. The estimate below, about 3%, isn't refuted.
- **These receipts had been counted once before,** with the earlier rules for totals, which left 8 wrong without a flag. Only the counts were known, and they are why the new rules ask for a confirmation. 22 of the 96 come from one chain.
- **Every other document type is read as before:** 3,445 synthetic, FATURA and VRDU documents give the same values, places, hints and confidences as with `rules-1.22.0`.

Two changes were made in review, before the rules were frozen: the hint for a space between thousands, and a date in the future is left to AURORA's validation, so the rules don't depend on the day they run.

## How each field is read

- **Total:** each line's label says what its amount is: a total, a sum before tax, tax, rounding, payment or change. Totals of items, points, tax or discount, and those in the table of tax rates, don't count. If the payment (cash less change, or the same amount paid) agrees with a total, that one is taken, otherwise the last. **It has no hint only if something else confirms it:** the payment, the sum before tax plus the tax, or the same sum printed again. If a total can't be read, the cash less the change is used where that amount is also printed, or else the payment, with a hint.
- **Date:** the first date on the receipt. A date that could also be month first gets the existing hint. A date in the future is flagged by the validation when the document is processed, not by the rules.
- **Shop:** the first of the top five lines that ends like a company's name ("SDN BHD", "ENTERPRISE", "TRADING"), without its registration number. Otherwise the line above the address, always with a hint. Since `rules-1.26.0`, a Swedish postcode ("211 34") also marks an address; no value on the 530 receipts changes. The review compares the name with [approved ones](../architecture/receipt-shop-names.md).
- **Currency:** a supported code or "kr" beside an amount, or "€" or "£" before the total and another amount. "$" is never read: many countries use it, and one shop here prints it for ringgit.

New hints: `total_not_confirmed` and `shop_uncertain`. The hint for low OCR confidence comes earlier than for other types: below 0.9 for a word of the shop's name and 0.8 for the date (elsewhere 0.6), because nothing else on the receipt confirms them.

## Counts

`scripts/evaluate_receipt_fields.py`. All 530 have been read, so none of this is blind.

| Part | Field | Right | Right, flagged | Wrong without a flag | Wrong, flagged | Missing |
|---|---|---|---|---|---|---|
| `development`: 277 receipts, 111 shops | Total | 159 | 27 | 1 | 38 | 52 |
| | Date | 106 | 88 | 5 | 16 | 61 |
| | Shop | 54 | 104 | 5 | 78 | 36 |
| `opened`: 253 receipts, 57 shops | Total | 145 | 43 | 0 | 18 | 44 |
| | Date | 137 | 69 | 2 | 8 | 35 |
| | Shop | 57 | 77 | 1 | 106 | 12 |

Two of the five wrong dates in `development` lie in the future, so the validation flags them.

Currency: read on none of the 530. They are in ringgit, which isn't supported. An earlier version read "$" as US dollars on 33 receipts of one shop, all wrong. How well a printed, supported currency is read is therefore unknown.

## Estimate for new shops, made before the result above

Before reading any receipt I split the 530 by a hash of the shop's name: A (303 receipts, 85 shops) to work on, B (156, 48) and C (71, 35) closed. Each closed part was counted once with a frozen version, then opened. These are the only blind counts:

| Wrong without a flag | B | C |
|---|---|---|
| Total | 2 of 154 | 3 of 71 |
| Date | 3 of 155 | 6 of 70 |
| Shop | 28 of 156 (before the limit of 0.9) | 2 of 71 |

A few chains have most of the 530 receipts, but the rehearsal has 96 receipts of 49 shops. So I drew samples of that shape from the blind counts. Mean, and the range of 90% of the draws:

| Share of the receipts | Right, flagged or not | Right without a flag | Wrong without a flag | From |
|---|---|---|---|---|
| Total | 68% (56–79) | 60% (47–73) | 2.2% (0–5.3) | B and C |
| Total, C alone | 65% (54–75) | 60% (49–70) | 4.3% (0–9.0) | C |
| Date | 77% (66–87) | 54% (41–70) | 4.6% (1.1–8.9) | B and C |
| Shop | 68% (56–80) | 21% (12–32) | 3.2% (0–6.4) | C |

**My estimate for wrong without a flag:** total about 3% (3 of 96), date 3–5%, shop 3–5%. Right, flagged or not: total 65–68%, date about 75%, shop 55–70%.

What is not blind about it:

- After C, four things changed: a total far below a sum above it gets a hint, a date needs an OCR confidence of 0.8, a place in brackets can belong to the shop's name, and rules without evidence were dropped. No blind count shows their effect.
- For totals, some label patterns come from the earlier [saved rules](receipt-totals.md), which were written on all 530. B and C are blind for the choice of rules, not for those patterns.
- Earlier estimates for totals were half of what the check then showed (3.4% became 7.2%, about 4% became 8.3%).

**Most at risk: "total right at least 60%".** About one draw in seven misses it. Of the 96 totals that aren't read, 72 aren't in the OCR's text as a readable amount, so no rule can read them. "Wrong without a flag at most 6%" missed in 4% of the draws from B and C, but in 26% of those from C alone.

## Evidence per rule

Each rule switched off alone, on all 530 (`right` means flagged or not). **Corrects:** wrong or missing without the rule, right with it. **Flags:** wrong without a flag before, now flagged or empty. **Clears:** right, and loses its flag. **Harms:** right, and now flagged or no longer right, or newly wrong without a flag. Rules overlap, so the numbers don't add up.

| Rule | Corrects | Flags | Clears | Harms | Shops |
|---|---|---|---|---|---|
| **Total** | | | | | |
| Names for the amount to pay | 2 | 0 | 1 | 0 | 3 |
| "Total" with misread letters | 1 | 0 | 1 | 0 | 2 |
| Not: items, points, tax, discount | 6 | 0 | 8 | 0 | 9 |
| Not: sums before tax | 4 | 1 | 0 | 5 | 9 |
| Not: the table of tax rates | 15 | 0 | 2 | 4 | 12 |
| Space beside the decimal mark | 15 | 0 | 11 | 0 | 13 |
| Decimal mark lost at the end of the line | 4 | 0 | 0 | 0 | 2 |
| Not a percentage (one wrong, flagged value fewer) | 0 | 0 | 0 | 0 | 1 |
| Rounding line that holds the total | 7 | 0 | 0 | 0 | 2 |
| The last total, not the first | 44 | 0 | 3 | 1 | 12 |
| The payment chooses the total | 3 | 0 | 0 | 0 | 3 |
| Rounded total printed only as payment | 3 | 0 | 0 | 0 | 3 |
| **Confirmed by the payment or by sums** | 3 | 0 | 281 | 1 | 98 |
| – cash less change | 7 | 0 | 41 | 0 | 22 |
| – same amount paid | 4 | 0 | 7 | 0 | 10 |
| – same sum as another total or before tax | 0 | 0 | 13 | 0 | 12 |
| – total before the rounding | 0 | 0 | 4 | 0 | 4 |
| – printed again below | 0 | 0 | 8 | 0 | 7 |
| – sum and tax | 0 | 0 | 3 | 0 | 3 |
| – row of the tax table | 0 | 0 | 10 | 0 | 8 |
| – with the rounding | 0 | 0 | 7 | 0 | 6 |
| Hint: a line below can change it | 0 | 6 | 0 | 7 | 7 |
| Hint: a sum above is higher | 0 | 2 | 0 | 5 | 6 |
| Hint: another amount is named as the one to pay | 1 | 0 | 0 | 0 | 1 |
| Hint: under two thirds of a sum above | 0 | 2 | 0 | 1 | 1 |
| No total read: cash less change | 6 | 0 | 2 | 1 | 9 |
| No total read: the payment, flagged | 5 | 0 | 0 | 0 | 5 |
| **Date** | | | | | |
| Month as a name | 51 | 0 | 0 | 0 | 8 |
| Space behind a dash | 8 | 0 | 0 | 0 | 2 |
| Zero read as the letter O | 2 | 0 | 0 | 0 | 2 |
| Day and month unclear | 0 | 2 | 0 | 84 | 46 |
| OCR confidence 0.8 instead of 0.6 | 0 | 10 | 0 | 30 | 25 |
| **Shop** | | | | | |
| A company's ending goes first | 15 | 1 | 0 | 2 | 16 |
| Line above the address | 80 | 0 | 0 | 0 | 31 |
| – with a hint | 0 | 28 | 0 | 54 | 27 |
| – only in the first two lines (24 wrong, flagged values fewer) | 0 | 0 | 0 | 2 | 2 |
| Only the top five lines | 6 | 29 | 0 | 2 | 5 |
| Name on two lines | 17 | 1 | 0 | 0 | 7 |
| – the line above ends in "&" | 2 | 0 | 0 | 0 | 1 |
| Nothing behind "SDN BHD" | 4 | 0 | 0 | 0 | 4 |
| Registration number removed | 25 | 0 | 0 | 0 | 6 |
| "SON BHD" is "SDN BHD" | 12 | 0 | 0 | 0 | 10 |
| OCR confidence 0.9 instead of 0.6 | 0 | 50 | 0 | 89 | 49 |

The table was made before the two changes in review. Four rules have no evidence for what they do here:

- **The hint for a minus sign or brackets** (`amount_unclear`) flags one right total and no wrong one. It's the check every amount in AURORA gets. Without it, a refund is read as a purchase.
- **The hint for a space between thousands** ("1 234,50") flags one right total. It's there for Swedish amounts, which SROIE doesn't have.
- **The currency** can't have any (see above).
- **The limit of two thirds** rests on one chain with vouchers, seen in C.

## What stays wrong

- **Shops:** nearly half are wrong or missing (238 of 530 receipts), because logos and large letters are misread. Only 111 are right without a hint.
- **Dates:** a misread digit that still gives a possible date can't be noticed if the OCR was sure of it.
- **Totals:** the one wrong value without a hint is the amount before rounding, where the receipt also names the rounded amount to pay.
- **A space between thousands is not read:** a total printed "1 234,50" becomes 234,50, always with a hint. Swedish labels for total, payment and tax are missing, because none of the 530 prints them. So most Swedish totals will be empty or flagged. **Swedish receipts need rules of their own.**

## Tried and dropped

- Any amount printed twice as confirmation (it also confirmed 12 wrong totals), and the sum of the items (too few).
- The largest amount where no total can be read: 17 right, 58 wrong.
- A hint when the payment disagrees with sums that add up: there the payment was misread.
- The shop from further down or by its place alone: 4 more right, about 33 more wrong.
- An OCR limit of 0.85 for the shop: more wrong without a hint.
- Preferring the date behind the word "date", skipping due and expiry dates, month before day ("May 3"), and words that can't be a shop's name: no receipt changed for the better.
- Swedish and other words that none of the 530 prints.
