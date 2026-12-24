# Plan: read Swedish receipts

**Status: approved and built on 2026-12-24 as `rules-1.27.0`. The first check [failed one of six limits](#result-2026-12-24-one-limit-fails); the second, on new receipts, [holds them all](#result-of-the-second-attempt-2026-12-24-every-limit-holds). How well AURORA reads real Swedish receipts is still unmeasured.**

## Why

The [receipt rules](../evaluation/receipt-fields.md) were written on 530 Malaysian receipts, and know no Swedish words. The offices AURORA is meant for get Swedish ones. Today's rules on invented examples, written for this plan:

| What the receipt prints | What AURORA reads (`rules-1.26.0`) |
|---|---|
| Nine short receipts with "Summa", "Totalt" or "Att betala" | a total on 1 of 9, with a warning; none on the other 8 |
| `Total 12 995,00` | 995.00, with a warning |
| `Total 45:-`, `Total 412 kr` | nothing |
| `2026-03-14`, `14 mars 2026`, `14/3-26` | the right date |
| **`26-03-14`** | **26 March 2014, without a warning.** It means 14 March 2026 |
| `20260314` | nothing |
| A shop above its street and postcode | the right name, with a warning |

A missing total costs typing. **The short date is worse, because nobody is told that it's wrong.**

## What a Swedish receipt shows

The tax agency's rules for cash registers say what a receipt must contain at least ([SKVFS 2014:9, chapter 7, as amended by 2021:17](https://lagen.nu/skvfs/2021:17)):

- the company's name and organisation number, and the address of the sale
- date and time, a running number and the register's name
- the goods or services with their amounts, and the total the customer pays
- the VAT, also for each rate, and the means of payment

They don't say which words to print, how to write the date, or how to round. So the words below come from general knowledge of Swedish receipts, not from a source that lists them. Copies must say "kopia", and a bill that isn't a receipt "ej kvitto".

## The proposal

Everything applies to the type `receipt` only. It becomes `rules-1.27.0`.

1. **Dates with the year first.** `26-03-14` and `260314` are read year first if the receipt shows that it is Swedish ("moms", "org.nr", "kvitto", "kr" or a Swedish postcode). They keep a warning, unless a date with four digits for the year confirms them. `20260314` is read too.
2. **Words for the total:** "Summa", "Totalt", "Total", "Att betala". Not "Delsumma", "Totalt 12 varor", "Total rabatt" or "Varav moms".
3. **Words that confirm it:** payment ("Kontant", "Kort", "Kontokort", "Bankkort", "Betalkort", "Swish", "Betalt", "Mottaget"), change ("Växel", "Tillbaka"), VAT ("Moms", "Varav moms") and the net amount ("Netto"). A total has no warning only if something else on the receipt agrees with it, exactly as today.
4. **Rounding of cash.** Sweden has no coins under one krona, so "Öresavrundning" can be up to 0.50. Today's rules allow 0.05. The larger step counts only on a line that says it is rounding.
5. **Amounts:** a space between thousands (`12 995,00`), `45:-`, `45,-` and whole kronor with "kr" or "SEK". A space can also separate a number of items from a price, so such a total has no warning only if the payment shows the same amount.
6. **Letters the scan loses.** "Vaxel" and "Oresavrundning" count as "Växel" and "Öresavrundning".
7. **Currency:** SEK also where only "moms" and a Swedish organisation number show it, with a warning.
8. **The shop keeps its warning,** also when the name ends in "AB". Nothing here shows how often that name is right. [Names from approved receipts](receipt-shop-names.md) work as they do now.
9. **Returns** ("Retur", "Återbetalat") and bills that say **"ej kvitto"** get a warning on the total. AURORA can't store a negative amount.

**What stays:** a person checks every receipt and sets its type by hand. The model, the database and the API don't change.

## How it can be tested

**There are no Swedish receipts to measure on.** I found none with an open licence. A [master's thesis from KTH](https://www.diva-portal.org/smash/get/diva2:1896705/FULLTEXT01.pdf) collected 299, and names no place to get them. So there are three sources, each with its limits:

| | What | What it can show |
|---|---|---|
| **A. To write the rules on** | 200 made-up receipts in 8 layouts: supermarket, restaurant, fuel, pharmacy, parking, taxi, card slip, building supplies | that the rules do what they should |
| **B. For one check** | 200 made-up receipts in 8 other layouts, **written by another assistant** that gets the list above, and neither the rules nor A. Whoever writes the rules doesn't open them before the check | whether the rules fit receipts written without them in mind |
| **C. Real use** | the product owner's own receipts, reviewed in their own AURORA. A script counts how often each field was confirmed or corrected, with and without a warning. It shows no values | how well it works, for this office |

All made-up receipts are turned into images with scan noise and read by the OCR, as an upload would be.

**B is a weak check.** Both assistants learned about receipts from similar texts, and may share the same wrong ideas. Real receipts have logos, folds and faded print. **Only C says anything about real receipts,** and until then the documents say that Swedish receipts are unmeasured.

## Limits, fixed before building

| On B, counted once | Limit |
|---|---|
| Total right, with or without a warning | at least 80% |
| Total wrong without a warning | at most 2% |
| Date right, with or without a warning | at least 90% |
| Date wrong without a warning | at most 2% |
| Shop or currency wrong without a warning | none |

| On what is known | Limit |
|---|---|
| The 530 opened receipts: values, places, warnings | no change |
| Documents of the other types: the same | no change |
| Time per document | at most 10 ms more |

- **B is also counted with today's rules,** so that the gain is visible.
- **If a limit on B fails,** the rules aren't released, apart from the dates (step 1), and B is used up. Another attempt needs a new decision and new check receipts.
- **SROIE's 96 rehearsal receipts and 347 test receipts** stay closed.
- **C has no limit.** With 20 receipts, one more error is 5 percentage points. The counts are reported as they are, if the product owner agrees.

## Steps

1. **The dates,** first and on their own, because that error is silent today. It can be released without the rest.
2. **The receipts:** A, then B by another assistant, sealed with a checksum. **Starting that assistant needs the product owner's yes.**
3. **The rules,** on A only, with tests.
4. **The counts** on what is known, then the one check on B.
5. **The script for C,** the documents, and a Swedish sample receipt for the demo.

Commits, pushes, the demo's publication and the upgrade of the deployment are asked for separately.

## Result (2026-12-24): one limit fails

Counted once on the 200 check receipts (B), after the rules were fixed. Their checksum begins `8d94b7d0` and was recorded before the count ([all numbers](../evaluation/swedish-receipts.json)).

| On B | `rules-1.26.0` | `rules-1.27.0` | Limit | |
|---|---|---|---|---|
| Total right | 10 (5%) | 170 (85%) | at least 80% | holds |
| Total wrong without a warning | 0 | 1 (0.5%) | at most 2% | holds |
| Date right | 172 (86%) | 191 (95.5%) | at least 90% | holds |
| **Date wrong without a warning** | 21 (10.5%) | **5 (2.5%)** | at most 2% | **fails** |
| Shop wrong without a warning | 0 | 0 | none | holds |
| Currency wrong without a warning | 0 | 0 | none | holds |

What is known: the 530 opened receipts and 3,500 documents of other types come out exactly as before, and a receipt takes 0.2 ms longer.

**By the plan, the rules for totals aren't released, and B is used up.** It was opened after the count, to find the causes:

- **All 5 wrong dates have one cause: another date stands above the day of purchase.** On 4 it is the day something was handed in for repair, on 1 a return journey. The rules leave out lines with certain words, and these words were missing. A list of words will always miss some. The receipt often shows the right day in another way: the time stands beside it, or a word such as "köpt" or "betald".
- **The wrong total:** the scan lost the "1" of "1 218,00" in the total and in the payment, so both agreed on 218.00.
- **The shop is fully right on only 63 of 200.** The scan often loses the marks above å, ä and ö. Every shop has a warning.

On the practice receipts (A) the same rules had no silent error, and read 190 totals and 195 dates right. So A was easier than B, as expected.

**What the author of B was told:** the list above, and in general terms what to vary, such as discounts, cash rounding and a last day to return the goods. That author saw neither the rules nor A.

## Second attempt, fixed before a rule was changed (approved 2026-12-24)

- **Dates:** the day of purchase is the one with a time beside it, or on a line that says "köpt", "betald" or "datum". If the receipt shows several days and nothing tells which one is right, the date gets a warning.
- **Everything else** may be improved on A and on B, which counts as opened now.
- **D, 200 new check receipts,** in 8 kinds of business that are neither in A nor in B, by a third assistant that sees neither the rules, nor A, B or this result.
- **The limits are the same,** and D is counted once. The 530 opened receipts and the documents of other types must stay as they are.
- **If a limit fails again,** only the dates are released, and there is no third attempt without real receipts.

## Result of the second attempt (2026-12-24): every limit holds

Counted once on D. Its checksum begins `1bff9caa` and was recorded before the count, and the rules weren't changed between the seal and the count ([all numbers](../evaluation/swedish-receipts-2.json)).

| On D, 200 receipts | `rules-1.26.0` | `rules-1.27.0` | Limit |
|---|---|---|---|
| Total right | 10 (5%) | 190 (95%), 43 of them with a warning | at least 80% |
| Total wrong without a warning | 0 | 2 (1%) | at most 2% |
| Date right | 159 (79.5%) | 193 (96.5%), 68 of them with a warning | at least 90% |
| Date wrong without a warning | 30 (15%) | 0 | at most 2% |
| Shop wrong without a warning | 0 | 0 | none |
| Currency wrong without a warning | 0 | 0 | none |
| Shop right | 39 (19.5%) | 45 (22.5%), always with a warning | – |

The 530 opened receipts and 3,500 documents of other types come out exactly as before. A receipt takes 0.2 ms longer.

**What changed after the first check:**

- **Dates** as described above.
- **Amounts with a colon** ("174:00") were read as 0.00, once without a warning. They are read now, but only on a line that names an amount.
- **"Pris"** names the total on a ticket, always with a warning.
- **A larger amount** elsewhere on the receipt gives the total a warning, unless a discount explains it.

**What stays wrong:**

- **Both wrong totals lost their first digit in the scan:** "4 785,00" became 785,00 in the total and in the payment. The arithmetic doesn't show it.
- **The shop's name** is the weakest field, because the scan loses the marks above å, ä and ö. `rules-1.28.0` [brings most of them back](#shop-names-2026-12-24-the-second-reading-brings-the-marks-back).

**One change after the count:** an English receipt from a Swedish address got more warnings with the Swedish words, so the words for totals are used only if the receipt prints some. All 600 made-up receipts, scanned and as exact text, come out identical with and without this change, so the count stands.

**Counting real use:** `python -m app.cli review-outcomes --type receipt` in the API's container counts how often people kept or changed each field on the receipts they approved (until 2026-12-24 `receipt-outcomes`, for receipts only). It prints no values ([runbook](../operations/runbook.md)).

## Shop names (2026-12-24): the second reading brings the marks back

The OCR worker reads every scanned page a second time with Swedish only, so far to warn about people's names ([ADR 0004](../adr/0004-ocr-engine.md)). That reading keeps most of the marks above å, ä and ö.

**The rule (`rules-1.28.0`):** on a Swedish receipt, the shop gets the marks of å, ä, ö and é that only the second reading has. If any other letter or digit differs, the name stays as it was. The name always has a warning, and the page's own reading is kept beside it.

| Shop right, always with a warning | `rules-1.27.0` | `rules-1.28.0` |
|---|---|---|
| Practice receipts (200) | 65 (32.5%) | 178 (89%) |
| First check's receipts, by another author (200) | 63 (31.5%) | 100 (50%) |

It corrects 151 names and spoils one ("Surdegsmakarna" became "Surdegsmåkarna"). No other field changes.

- **These receipts were opened before,** and I chose the rule after seeing the numbers. So they don't show how well it does on new ones. The receipts of the second check weren't counted again.
- **Taking the whole second reading** would correct 164 names and spoil 3. The rule leaves the other letters alone, because the Swedish data reads some of them worse.
- **What stays wrong:** the first check's shops often stand under a legal name with "AB", which is read instead, and stray dots stay in the name.

## Considered

- **Ask the product owner for their receipts.** They would show the most, but they carry names, card digits and places. C gives the counts without anyone else seeing them.
- **Train a model on receipts.** There is nothing Swedish to train on, and [made-up receipts haven't been enough](receipts.md#result-of-the-second-attempt-2026-12-23-fails-and-recognition-is-closed) to recognise layouts a model hasn't seen.
- **Swedish words for invoices too.** Invoices without a warning can be published without a person, so that needs its own plan and limits.
- **Danish and Norwegian receipts.** They share words such as "moms" and "kr" with Swedish ones, and "kr" is already read as Swedish kronor. Nothing here covers them.
