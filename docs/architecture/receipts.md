# Plan: receipts as a sixth document type

**Status: approved by the product owner on 2026-12-22, with at most 6% of the totals wrong without a flag instead of the 10% proposed. Steps 1 and 2 are built: on 96 closed receipts, every limit for the fields holds ([result](../evaluation/receipt-fields.md)).** Written on 2026-12-22, after two failed attempts to improve invoice totals with [rules from receipts](../evaluation/receipt-totals.md).

## Why

The [product requirements](../01-product-requirements.md) name no receipts, and AURORA has no type for them. The product owner wants it to read them (2026-12-22). They arrive in the same offices as invoices, with an expense claim or as proof of a payment.

**Today a receipt is taken for something else.** Of 530 real receipts, 1.1.20 calls 493 an invoice, 35 correspondence and 2 an application. None is accepted without review. A reviewer then gets fields a receipt doesn't have, such as a due date and an IBAN.

## What it will be

| Field | Required | Labelled in SROIE |
|---|---|---|
| Shop (`vendor_name`) | yes | yes |
| Date (`receipt_date`) | yes | yes |
| Total paid (`total_amount`) | yes | yes |
| Currency (`currency`) | no: many receipts print none | no, so it isn't measured |

- **VAT and receipt number are left out for now.** SROIE has no labels for them, so nothing would show how well they are read.
- **Every receipt goes to a person,** whatever the confidence, with its own reason ("receipts are always checked"). This also holds with `AURORA_AUTO_APPROVE_STRAIGHT_THROUGH`. Changing that needs a new decision, based on measurements.
- **Invoices don't change.** The new rules for totals apply to receipts only.
- **One receipt per document.** Several receipts on one page aren't separated.

## Data

- **SROIE** ([license and handling](../evaluation/receipt-totals.md#the-data), CC BY 4.0): 530 of the 626 training receipts are for development. The other 96 are the rehearsal part: the rules for totals were counted on them once, but nobody has read them. They stay unread until step 2 ends.
- **The 347 test receipts** haven't been downloaded. When the [receipt rules were closed](../evaluation/receipt-totals.md#rehearsal-2026-12-22-fails), they were to stay closed. Approving this plan reopens that decision for one use, in step 5. Only shops that aren't among the 626 count.
- **Made-up receipts** train the classifier, as for the other types: at least three layouts, one of them held out, in English and Swedish. The model stays synthetic-only, so CI and a new installation can still build it. SROIE's texts don't go into it.
- **No real Swedish receipts.** Reading them can't be measured until there are some that may be used.

## Limits, fixed now

**These limits are looser than those the rules failed, and they were set after seeing those results.** The rules gave 7.2% and 8.3% wrong totals without a flag on unseen shops, where 5% and 4% were allowed. This plan allows 6%. The reason for accepting more is that a person checks every receipt, so a flag only shows where to look. Whoever reads the result should know this.

On the test receipts of new shops (step 5), all must hold:

| | Limit |
|---|---|
| Recognised as a receipt | at least 90% |
| Total right, flagged or not | at least 60% |
| Total right without a flag | at least 45% |
| Total wrong without a flag | at most 6% |
| Date right, flagged or not | at least 65% (approved on 2026-12-23, after step 2 gave 81%) |
| Shop right, flagged or not | at least 55% (approved on 2026-12-23, after step 2 gave 71%) |
| Date and shop, wrong without a flag | at most 10% each |

**Right without a flag** was added when the limit became 6%: without it, rules that flag every total would pass. The saved rules had 54 of 96 (56%) in the rehearsal.

**What counts as right** (`scripts/evaluate_receipt_fields.py`, written before the rules): the total to the cent and the date to the day. The labels' dates are read day first, unless only month first is possible. A shop's name needs every letter and digit, but not the same case, spaces or punctuation, and not the registration number in brackets. Any hint to the reviewer counts as a flag. Of the 626 receipts, 623 have a clear total, 622 a clear date and all a shop.

For everything that isn't a receipt, before step 5:

- The model passes every quality gate, now with six types.
- No document of another type that was right and accepted without review is lost to "receipt": none on the synthetic validation split.
- On FATURA's training sample and VRDU's development documents, at most 1% are called a receipt, and none of them is accepted as one.
- Invoice fields come out exactly as today on the synthetic, FATURA and VRDU documents above.

## Steps

Each step ends with tests, and nothing reaches the production model before step 6.

1. **The type itself.** Fields and required values (`backend/app/workflows/schemas.py`, the schema version becomes 1.1), checks (`validation.py`), the reason that always asks for a person (`processing/routing.py`), labels in the web app and the API documentation. A reviewer can then set the type by hand, as for any other. Connected systems get a type they don't know yet, so the API documentation says so.
2. **Reading the fields.** The [rules for totals from the second attempt](../evaluation/receipt-totals.md#rehearsal-2026-12-22-fails), kept outside the repository, and new rules for shop and date, together as `rules-1.25.0`. They are written on the 530 receipts by an assistant that hasn't seen DocILE, as before. Then all fields are counted once on the 96. **The rules for totals must become more careful first:** in the rehearsal they left 8 of the 96 wrong without a flag, and 6% allows 5. Which 8 isn't looked at. **Stop here** if a limit for the total is missed: the 96 are used once. **Done (2026-12-22):** 63 of 96 totals are right and none is wrong without a flag.
3. **Recognising them.** Made-up receipts in the generator (a new template set, so that older versions can still be rebuilt) and a model with six types, 1.8.0 (1.7.0 was planned for the letters and never trained). **Stop here** if a gate fails or a limit for the other types doesn't hold. The held-out layout of invoices resembles a receipt, so a confusion there is the likeliest failure.
4. **Try it on all 626 receipts:** type and fields together, through OCR, routing and review as an upload would go.
5. **Check once** on the test receipts. The product owner downloads their labels, which need a sign-in. If fewer than 100 receipts or 30 shops are new, the check isn't run. If a limit fails, receipts aren't released, and there are no unseen receipts for another attempt.
6. **Release 1.8.0** as the production model, with its reports, sample receipts for the demo, an ADR, and the changed product requirements.

Commits, pushes and the upgrade of the deployment are asked for separately.

## What it won't show

- **How well it reads Swedish receipts,** or photos taken with a phone. SROIE's receipts are scans, mostly in English. The rules know no Swedish words, so most Swedish totals will be empty or flagged until they get rules of their own.
- **How sure "at most 6%" is.** With 150 receipts that is 9 totals, and one or two shops can decide.
- **Currencies.** AURORA knows seven. Another one is left empty.
