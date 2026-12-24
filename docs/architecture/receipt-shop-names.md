# Plan: better shop names on receipts

**Status: approved by the product owner on 2026-12-24, with the one count on the 96 unread receipts, and built the same day. Every limit holds ([result](#result-2026-12-24)).** The figures up to "Steps" are from the plan, before the code was written. They were counted on receipts whose content is known, so they show what is possible and measure nothing.

## Why

The shop is the field AURORA reads worst on a receipt. On the 530 opened receipts of [SROIE](../evaluation/receipt-totals.md#the-data) it is right on 292 (55%), and only 111 of those have no warning ([all counts](../evaluation/receipt-fields.md#counts)). Almost every wrong name has a warning (184 of 190), so the cost is typing, not wrong data.

**The rules aren't the problem, the reading is.** Where the shop's name stands in the OCR's text, compared with how the rules do:

| The labelled name | Receipts | Right | Wrong or missing |
|---|---|---|---|
| is in the first five lines, letter by letter | 294 | 278 | 16 |
| is there with one or two letters misread | 146 | 12 | **134** |
| is there with up to a quarter misread | 30 | 0 | 30 |
| stands further down | 6 | 0 | 6 |
| isn't in the first five lines, often a logo | 54 | 2 | 52 |

Perfect rules would correct about 20 of the 238. More than half of the failures are one or two misread letters.

## The proposal

**1. Compare with shop names that people have approved.** When a reviewer changes a document's type to receipt, AURORA compares the first lines with the shop names on receipts approved earlier. If one of them is there with at most a tenth of its letters different, that name is filled in.

- **Always with a warning** that says what happened: "Taken from an earlier approved receipt; this page reads …". The text as read stays stored beside it, as for any corrected value.
- **Only where the shop has a warning today, or is missing.** A name read without a warning isn't touched, nor one that a person has decided.
- **The tenth must also hold without the company's ending** ("SDN BHD", "TRADING"), so that a long ending doesn't make two shops look alike.
- **If two approved names fit** and one isn't part of the other, nothing is changed.
- **Only names from the same access group,** approved by a person and not withdrawn, as for [known suppliers](../adr/0007-human-review-and-confidence-routing.md).

**2. Recognise a Swedish address.** The demo's bakery receipt gets its address as the shop, because the rules know postcodes with five digits together, not "211 34". With that added, the bakery's name is found, and none of the 530 receipts changes. This is one made-up receipt, so it shows a gap and not how well Swedish receipts are read. It becomes `rules-1.26.0`.

## What it would bring

The 530 receipts in 20 random orders, each approved with its labelled name before the next arrives:

| Of 530, mean | Today | With step 1 |
|---|---|---|
| Right, without a warning | 111 | 111 |
| Right, with a warning | 181 | 257 |
| Wrong, without a warning | 6 | 6 |
| Wrong, with a warning | 184 | 114 |
| Missing | 48 | 42 |

- **Right rises from 55% to 69%.** 78 names are corrected, and 4 are changed to a wrong one, 2 of which were right before. All of them have a warning.
- **With every receipt of the same shop taken out of the approved names,** no name is changed.
- **This is flattering.** 353 of the 530 have a name that was approved before, because a few chains have most of these receipts. An office with other shops every time gains nothing, and the first receipt of a shop never does.
- **The tenth was chosen on these receipts.** 8%, 12% and 15% gave 63, 81 and 86 corrected names, with 3 to 5 changed to a wrong one.
- **It starts empty.** The first gain comes after a receipt of that shop is approved.

## How it would work

- **In the API, when the type is changed** (`backend/app/workflows/review.py`), and not in the worker. Receipts often arrive together, as one expense claim, and are then processed before the first is approved. Only a comparison at that moment can use the receipt decided a minute earlier. No released model says "receipt" by itself, so there is no other moment.
- **Nothing new is stored,** and the API needs no new right: it may already read the approved results and the page text. When a receipt is deleted or its result withdrawn, its shop's name is no longer used.
- **At most the 500 names approved last** are compared, so that a type change stays fast.
- **Exception to a rule:** so far, a type change gives exactly what the worker stored ([design](fields-after-a-type-change.md)). For this one field that is no longer so. ADR 0007 would say why.
- **The public demo** stays as it is, apart from the bakery's name.

## Risks

- **A mistake repeats itself.** If someone approves a misspelled name, it is offered again. The warning stays each time, and the next correction adds the right name too.
- **Two shops with nearly the same name.** The wrong one can be offered, with the warning and the text as read. That happened on about 4 of 530.
- **Names of people.** Some shops carry their owner's name. Colleagues in the same group could see it on a receipt of another shop with nearly the same name. They may already open the receipt it comes from.

## Limits, fixed before building

| | Limit |
|---|---|
| 530 opened receipts, 20 orders, with the finished code: names corrected | at least 70 on average |
| – changed to a wrong name | at most 6 on average |
| – wrong without a warning | no more than today (6) |
| – every receipt of the same shop taken out: names changed | none |
| Step 2: values of the other types on the development documents used before | no change |
| A type change with 500 approved names | at most 0.2 s longer |

**Then one count on receipts nobody has read:** the 96 of the rehearsal part, in 20 random orders, counts only.

| | Limit |
|---|---|
| Names corrected | at least 3 on average, and at least three times as many as are changed to a wrong one |
| Changed to a wrong name | at most 2 on average |
| Wrong without a warning | no more than today (2) |

- **These 96 have been counted twice before,** once for totals and once for all fields. Nobody has read them, and no rule was chosen by which receipts failed. The product owner agreed to this third count.
- **It is a weak check.** They come from 49 shops, so at most 47 can repeat one, and only 26 of the 96 names are wrong or missing today. It can show that the idea fails, but not how much it helps elsewhere.
- **If a limit fails,** step 1 isn't released, and there is no second attempt on these receipts.
- **SROIE's 347 test receipts** stay closed.

## Steps

1. The comparison, with unit tests, and integration tests with the real database roles: another access group, a withdrawn result, a deleted receipt, an automatic approval, a field already decided.
2. The Swedish address in the rules, and the check of the other types.
3. The counts on the 530, then the one count on the 96.
4. ADR 0007, the security notes, the runbook and the demo's recording.

Commits, pushes, the demo's publication and the upgrade of the deployment are asked for separately.

## Result (2026-12-24)

`scripts/evaluate_receipt_shops.py` runs the finished code (`backend/app/workflows/known_shops.py`, `rules-1.26.0`). Means of 20 random orders:

| | 530 opened receipts, today | with the comparison | 96 unread receipts, today | with the comparison |
|---|---|---|---|---|
| Right, without a warning | 111 | 111 | 18 | 18 |
| Right, with a warning | 181 | 260 | 50 | 54.5 |
| Wrong, without a warning | 6 | 6 | 2 | 2 |
| Wrong, with a warning | 184 | 112 | 18 | 15.8 |
| Missing | 48 | 41 | 8 | 5.8 |
| **Right in all** | 55% | **70%** | 71% | **75%** |

| Limit | 530 opened | 96 unread |
|---|---|---|
| Names corrected | 81 (at least 70) | 4.5 (at least 3) |
| Changed to a wrong name | 3.8 (at most 6), 2 of them right before | 0.55 (at most 2, and a third of the corrected), none right before |
| Wrong without a warning | 6, as today | 2, as today |
| Shop never approved: names changed | 0 | 0 (no limit was set) |

- **The 96 were counted once,** with the code frozen, and are [stored as counts](../evaluation/receipt-shops.json). Nobody has read them. Only 46 of them have a name that was approved before.
- **Other types are read as before:** 3,500 synthetic, FATURA and VRDU documents give the same values, places, hints and confidences as with `rules-1.25.0`, and so do the 530 receipts.
- **Time:** a type change takes 23 ms with 600 approved shops and 20 ms with none (median of 10, on the developer's Mac), where 0.2 s more was allowed. On the 530 receipts, comparing with 500 names takes 5 ms (median) and at most 18 ms. If all 500 names nearly fit, a made-up case, it takes 1.3 s.

Decided while building:

- **An approved name of fewer than eight letters isn't compared,** nor one with fewer than four before the company's ending. Short names are found by chance. So "ICA" or "Coop" alone is never filled in.
- **Swedish and other endings count as endings too** ("AB", "HB", "Ltd", "GmbH"), not only those on the 530 receipts. No receipt here has them.
- **The confidence is left empty** for a name taken from an earlier receipt. The extractor's was about what it had read.
- **The street on a line of its own** above the postcode is an address too. Without that, the new rule would have taken the street for the shop on such a receipt.
- **A document processed before migration 0017** has no reading for the receipt, and its shop isn't compared. Processing it again helps.
- **The bakery receipt** now gets "Lindgarden Bakery & Café". The scan loses the "å", so the name still has one wrong letter, and a warning. Once a receipt with the right name is approved, the next one gets it.

## Tried or considered

- **Reading the top of the receipt a second time.** Tried on every second opened receipt (265) in four ways, larger, smaller and as one block of text. The best way finds 34 of the 115 failed names, but loses 18 of the 150 that are right today. Where two of the new readings agree on a failed name, they are wrong more often than right. It would also slow down every upload, because the OCR runs before the type is known.
- **More rules for the shop.** At most about 20 of the 238 failures, and [earlier attempts](../evaluation/receipt-fields.md#tried-and-dropped) corrected few and broke many.
- **A public register of companies.** A new outside source with its own terms, and none that covers every country.
- **The same comparison for the vendor on invoices.** Possible later. There a name without a warning can be published without a person, so it needs its own limits.
