# Plan: receipts as a sixth document type

**Status: approved by the product owner on 2026-12-22, with at most 6% of the totals wrong without a flag instead of the 10% proposed. Steps 1 and 2 are built: on 96 closed receipts, every limit for the fields holds ([result](../evaluation/receipt-fields.md)). Step 3 as planned failed, and and the [separate check](#a-separate-check-before-todays-model-approved-2026-12-23) that replaced it failed one gate [twice](#result-of-the-second-attempt-2026-12-23-fails-and-recognition-is-closed): it misses most receipts in layouts it hasn't seen. Recognising receipts is closed, so steps 4 to 6 aren't done, and a receipt stays a type that a reviewer sets by hand.** Written on 2026-12-22, after two failed attempts to improve invoice totals with [rules from receipts](../evaluation/receipt-totals.md).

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

## Step 3 in detail, fixed before a model was trained (2026-12-23)

**The trap.** The released model has seen English documents only. If receipts are its only Swedish training documents, it can take Swedish for the sign of a receipt, as model 1.6.0 took every Swedish document for a letter ([result](../evaluation/external-letters.md)). So there are two candidates:

- **A:** made-up receipts in English only.
- **B:** the same, and Swedish ones.

**What stays the same.** The documents of the other five types are exactly those of the released model (template set v2), in training, validation and test, and so are the algorithm and its settings. Receipts are added to each split. The threshold for fields is still selected without receipts, because a person checks those anyway.

**What must hold,** on data for development only:

| | Limit |
|---|---|
| Validation split: documents of the other types that 1.1.20 gets right and accepts, now called a receipt | none |
| Validation split: documents of the other types accepted without review | at most 1 percentage point fewer than with 1.1.20 |
| Each training layout left out in turn: accepted with a wrong type | none, as in the [left-out-layout gate](../evaluation/README.md) |
| FATURA's training sample and VRDU's development documents | at most 1% called a receipt, none accepted as one |
| The 1,000 made-up Swedish documents of the five other types | at most 5% called a receipt, none accepted as one |
| The 530 opened receipts | at least 90% called a receipt |

**The choice:** B if everything holds for it, otherwise A if everything holds for that. If neither passes, step 3 stops. The layouts may be changed on this data, and every round is recorded here. **Then** the chosen model is trained as 1.8.0, and its test split is measured once, with every quality gate. No layout is changed after that.

### Result (2026-12-23): neither candidate passes, so the model with six types stops

Development data only, 250 receipts in training and 80 in validation. "+" marks what would be accepted without review:

| | Limit | 1.1.20 | A: English | B: and Swedish |
|---|---|---|---|---|
| Other types lost to "receipt" on validation | 0 | – | 0 | 0 |
| Other types accepted on validation, of 600 | at least 593 | 599 | 599 | 599 |
| Layouts left out, accepted with a wrong type | 0 | 0 | 0 | 0 |
| FATURA, 800 invoices called a receipt | at most 1% | – | **691 (86%)** | **730 (91%)** |
| VRDU, 300 documents called a receipt | at most 1% | – | **248 (83%)** | **260 (87%)** |
| Swedish documents, 1,000, called a receipt | at most 5%, none accepted | – | **962 (96%)** | **1,000, 5 of them+** |
| Real receipts, 530, called a receipt | at least 90% | – | 530 | 530 |

Three more rounds, with less scan noise or none and with 100 or 50 receipts instead of 250, still called 61% to 90% of FATURA's invoices a receipt. **The cause is the method:** a model that must choose one of six types gives anything unfamiliar to the type with the most varied examples. 1.1.20 calls 799 of those 800 invoices an invoice, so reviewers would have lost by the change.

## A separate check before today's model (approved 2026-12-23)

**The idea.** The classifier of 1.1.20 stays as it is. A second, small model answers one question first: is this surely a receipt? Only then is the type "receipt". Every other document gets exactly the type, confidence and threshold it has today. A receipt that isn't recognised is treated as today: mostly as an invoice, and flagged.

**What development data shows** for the check trained as candidate A, with a cut-off of 0.95:

| | Called a receipt |
|---|---|
| Real receipts (SROIE, opened) | 503 of 530 (95%) |
| Synthetic documents of the five types, FATURA, VRDU, Swedish documents | 0 of 4,500 |
| US forms, CUAD, letters (training splits), looked at after the cut-off was chosen | 0 of 2,499 (highest score 0.86) |
| Three other random seeds | 501 to 503 of 530, 0 others |
| Without one of its six training layouts, each in turn | 492 to 501 of 530, 0 others |

- **The cut-off was chosen on the documents in the first two rows.** At 0.90, 7 of FATURA's invoices and 7 of VRDU's documents would be called receipts. The highest score of any other document there is 0.93.
- **Counting signal words** ("cash", "change", "cashier") did worse: with no false alarm, 324 of 530.
- **With Swedish receipts in training,** 102 of 1,000 other Swedish documents were called receipts at 0.95. So the check learns English receipts only, and Swedish ones stay unrecognised.

**Possibly flattering:** the made-up receipts include Malaysian company forms and currency, like many of SROIE's, because their author had seen SROIE's development receipts. No text was copied. Receipts from other countries may do worse.

**Limits, fixed before a test split was opened.** On the test receipts of new shops, at least 90% recognised (step 5). Before that, once:

| | Limit |
|---|---|
| Synthetic test split, 800 documents of the five types: called a receipt | none (gate) |
| 110 made-up test receipts, a third in a layout the check hasn't seen: recognised | at least 80%, as every other type (gate) |
| Training data, each layout of the other types left out in turn: called a receipt | none (gate) |
| Test splits of CUAD, FATURA and the two sets of US forms, and VRDU's test documents: called a receipt | at most 1% of each |

Only the number called a receipt is counted on the external splits; nothing else about the model changes there. The 349 Swedish test letters aren't used: they were declared [used up](../evaluation/external-letters.md), and none of the 1,091 training letters is called a receipt. The cut-off stays 0.95 and no layout is changed after this.

**What it changes.** The model package holds two models instead of one (`ml/classification/receipt_first.py`), and the inference worker needs no change. Three new gates cover the check, and the registry asks for them. The quality gates for the five types apply unchanged. Candidate B's Swedish layouts were removed from the generator, because nothing uses them.

### Result (2026-12-23): one gate fails, so 1.8.0 isn't released

Trained once as 1.8.0 and measured once ([report](../evaluation/document-classifier-1.8.0.md)):

| | Limit | Result |
|---|---|---|
| Synthetic test split, 800 documents of other types: called a receipt | none | 0 |
| Made-up test receipts recognised | at least 80% | **82 of 110 (74.5%)** |
| Training data, each layout of the other types left out: called a receipt | none | 0 (highest score 0.84) |
| External test splits | at most 1% of each | **not opened** |

- **It misses a layout it hasn't seen.** All 73 receipts in the six training layouts are recognised, but only 9 of the 37 parking tickets, which list no goods and share few words with the others.
- **Nothing else changed.** The five-type classifier inside 1.8.0 gives exactly the probabilities of 1.1.20 on all 3,200 synthetic documents, and every gate for the five types passes.
- **What a miss costs:** the parking ticket is handled as today, as another type. None of this makes a wrong type more certain than before.
- **The held-out layout is used now.** Whatever is done about parking tickets is designed after seeing this result, and needs a new held-out layout to be measured.

## A second attempt, fixed before training (approved 2026-12-23)

**Designed after seeing the failure above.** Parking tickets are common in expense claims, so the check should learn them. This is the last attempt: if it fails, receipts stay a type that a reviewer sets by hand.

- **Parking tickets move into training,** as the seventh layout. The sizes stay: 250 receipts for training, 80 for validation, 110 for the test.
- **Two new held-out layouts,** written before any model was trained for this attempt: a taxi receipt and a card terminal's slip. They aren't changed afterwards, and how the check does on them isn't looked at before the one measurement.
- **Every limit stays,** and so do the cut-off of 0.95, the algorithm and the documents of the other types.
- **First, on development data:** at least 90% of the 530 opened receipts recognised, at most 1% of FATURA's training sample and VRDU's development documents called a receipt, at most 5% of the 1,000 Swedish documents, none of the training documents of CUAD, the US forms and the letters, and none with a layout of the other types left out. If one fails, 1.9.0 isn't trained.
- **Then once:** 1.9.0 with every gate. Only if all pass, the external test splits are counted.

### Result of the second attempt (2026-12-23): fails, and recognition is closed

On development data every limit held: 506 of the 530 opened receipts recognised (504 to 506 with three other seeds), and none of 4,599 other documents called a receipt. The highest score of another document there was 0.937, and 0.945 with other seeds. With a layout of the other types left out, there was no false alarm either (highest 0.87). Then 1.9.0 was trained and measured once ([report](../evaluation/document-classifier-1.9.0.md)):

| | Limit | Result |
|---|---|---|
| Synthetic test split, 800 documents of other types: called a receipt | none | 0 |
| Made-up test receipts recognised | at least 80% | **82 of 110 (74.5%)** |
| Training data, each layout of the other types left out: called a receipt | none | 0 |
| External test splits | at most 1% of each | **not opened** |

- **The same count as 1.8.0 is a coincidence,** on other receipts. All 69 in the seven training layouts are recognised, parking tickets included, but only 7 of 24 taxi receipts and 6 of 17 card slips.
- **What it means:** the check learns the layouts it is shown. It recognises shop receipts like SROIE's (95%), because the made-up ones resemble them, and most other kinds of receipt stay unrecognised.
- **What stays:** the type, its fields and its rules (steps 1 and 2). The check, its gates and the made-up receipts stay in the repository as evidence, and no released model uses them.
- **The receipt rules don't run yet for any upload.** They run when the model says "receipt", and no released model does. When a reviewer changes the type, AURORA keeps the fields both types share, as the first type's rules read them, and leaves the others empty (`backend/app/workflows/review.py`). Reading the document again with the receipt rules at that moment would need its own small plan.
- **SROIE's 347 test receipts** were never downloaded and stay closed. Another attempt at recognising receipts needs a new decision, best with real receipts of other kinds.

## What it won't show

- **How well it reads Swedish receipts,** or photos taken with a phone. SROIE's receipts are scans, mostly in English. The rules know no Swedish words, so most Swedish totals will be empty or flagged until they get rules of their own.
- **How sure "at most 6%" is.** With 150 receipts that is 9 totals, and one or two shops can decide.
- **Currencies.** AURORA knows seven. Another one is left empty.
