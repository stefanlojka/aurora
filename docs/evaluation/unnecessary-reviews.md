# Fewer unnecessary reviews (planned)

**Status:** planned on 2026-12-14. Step 1 is done. Step 2 was stopped by its own first check, and a setting for the operator was built in its place. Step 3 is built. Step 4 is measured. Steps 5 and 6 were added and built on 2026-12-16, step 7 on 2026-12-19, and so was a warning for [errors nobody was warned about](#the-other-side-errors-nobody-is-warned-about-built-2026-12-16). Recalibrating the classifier was named as the next improvement in several places. The measurements below show that it's the wrong remedy, so this plan replaces it.

A review is *unnecessary* here when a document is flagged although its type and every field are right. By default a person approves every document anyway (`AURORA_AUTO_APPROVE_STRAIGHT_THROUGH=false`). What can be saved is confirming flagged fields that are right, not opening the document.

## What causes the reviews

Measured on 2026-12-14 with model 1.1.6 on the 600 synthetic **validation** documents, with the real routing and validation rules. No test split was read. The [report](review-load-1.1.6.md) has every number. These documents use layouts the model was trained on.

| 600 documents | Flagged for review | Not flagged |
|---|---|---|
| Everything right | **123** | 353 |
| Something wrong or missing | 94 | 30 |

The reasons behind the 123:

| Reason | Documents |
|---|---|
| Only `date_order_unknown`: the day and the month could be swapped | 64 |
| Only `vendor_unlabelled`: no "Vendor:" label beside the name | 51 |
| Both | 7 |
| An IBAN that is invalid on the document itself (a correct flag), with `vendor_unlabelled` | 1 |

- **Confidence in the document type isn't the cause.** It flagged 1 of the 600 documents, and something was wrong on that one.
- **The published review rate of 28.1% doesn't show this.** It counts the document type only. Counting every reason, 217 of these 600 documents (36%) are flagged.
- **All 30 unflagged errors are on documents with simulated OCR noise.** They matter more than the unnecessary reviews, so no step may add to them without saying so.

## Why not recalibrate

The 28.1% are 225 of 800 test documents, and 225 test documents use layouts the model never saw. **They are the same documents**: 1.1.7's [report](document-classifier-1.1.7.md) says that all 225 are flagged because of their type, and none of the 575 with a known layout (the classifier is the same). The evidence from training data points the same way:

| | Flagged because of the type |
|---|---|
| Known layouts (validation) | 1 of 600 |
| Unseen layouts (each of the 12 training layouts left out in turn) | 2,390 of 2,400 |

On those unseen layouts **the predicted type is right for only 1,123 of 2,400 documents (47%)**. Sending them to a person is what should happen. The most confident wrong type has a confidence of 0.893, and half of the right ones are below 0.691, so right and wrong overlap. Even a threshold chosen with hindsight would accept only 344 of the 2,400 without an error ([earlier result](README.md#follow-up-a-calibration-that-cant-collapse-bge-small-training-data-only)), with no margin for the next new layout. Earlier attempts to change the calibration, on models also trained on third-party documents, [failed the left-out-layout gate](README.md#training-on-third-party-data-slice-4).

The threshold and the calibration therefore stay as they are. What helps with a new layout is learning it (step 4).

## Steps

Each step is a separate change, with tests, and is committed only after approval.

### Step 1: measure the whole review load (done 2026-12-14)

- `scripts/measure_reviews.py` (`make review-load`) runs a model package through the inference worker's own code, the validation rules and the routing, and writes [`review-load-1.1.6.md`](review-load-1.1.6.md) and `.json`: the tables above, for all documents, clean ones and noisy ones, and how often each warning was right. Since the release of 1.1.7, CI checks [its report](review-load-1.1.7.md). It lives in `scripts/` because `ml` may not import the application.
- It reads the validation split only. CI runs it again after training and fails if the published report isn't what the code measures.
- The sentences that named recalibration as the next step are corrected.
- The review rate of known and unseen layouts on the test split came with the next model release, 1.1.7 ([above](#why-not-recalibrate)). CI compares the training report with the published one, so adding the number earlier would have meant measuring the test split outside a release.

### Step 2: dates with full stops are day first (stopped 2026-12-14, not built)

The idea was that `03.04.2026` is always a day-first notation and needs no warning. The plan required a check of the third-party training splits first, and ruled the rule out if any date with full stops had its month first.

**The check found some.** One of CUAD's 408 training contracts carries a footer stamp such as `04.18.2018` on 21 pages. On such a document, a date like `04.05.2018` could be read wrongly without a warning. FATURA's and the US forms' training splits have no dates with full stops, and VRDU's has two that could be either. No code was changed.

Other signs on the page don't help either:

- **A euro sign or `EUR`** also appears on month-first documents (2 CUAD contracts; 6 filled US forms, as the OCR read them).
- **A valid IBAN** appears on none of the third-party training documents, so there is no evidence about it. On validation it would save nothing.

### Step 2, now: a setting for the operator (built 2026-12-14)

`AURORA_DATE_ORDER=day-first` says that no month-first documents arrive at this installation. It's `unknown`, so off, by default.

- **It only ends the warning.** Unclear dates are read day first with or without it, so it needs no new model version. Other warnings on the same date stay.
- **The document comes first.** If it shows a month-first order and nothing else, its dates are read that way, as before. If it shows both orders, the warning stays. `March 4, 2026` counts as month first here.
- **It leaves a trace:** the routing record and the audit event `routing.decided` list the dates it settled.

Measured on validation, where every document is day first ([report](review-load-1.1.6.md)):

| | Off | On |
|---|---|---|
| Flagged, nothing wrong | 123 | **67** |
| Not flagged, something wrong | 30 | 32 |

In both extra documents another field is wrong, not the date. An earlier simulation gave 59 instead of 67: it didn't count `March 4, 2026` as a reason to keep the warning.

**The risk, measured on the third-party training splits.** On the US forms, 34 unclear dates have the warning, and all 34 are read wrongly. With the setting on, **27 of them would have no warning**, because nothing else on those forms shows the order. The setting is therefore only for operators who receive no American documents.

### Step 3: suppliers a person has already confirmed (built 2026-12-14)

The vendor warning is right to exist: on VRDU's real invoices, unlabelled names were mostly label words, the customer or its agency. But it asked again for the same supplier every time.

- **Rule:** no `vendor_unlabelled` flag when people have approved at least two other invoices with the same vendor name **and** the same IBAN, which is always valid on an approved invoice. Upper and lower case and extra spaces in the name don't matter. Automatic approvals and withdrawn or deleted results don't count. A known name with a new IBAN keeps the warning, which is also the typical sign of invoice fraud.
- **Only within the document's access group** (decided while building). Otherwise the note on the page would tell one department about another's suppliers.
- The review page and the document page say why there is no warning ("Known supplier: confirmed on 2 earlier invoices with this IBAN"), and the routing record and the audit event `routing.decided` store the number.
- **Security:** the inference worker still can't read approved results. It may call one database function, which takes the document, a name and an IBAN and returns a count. No other account may call it, also after a restore ([ADR 0013](../adr/0013-deployment-hardening-and-supply-chain.md)).
- **Tested:** first, second and third invoice, new IBAN, invalid and missing IBAN, another name, another group, corrected vendor, automatic approval, reclassified, withdrawn, deleted and expired results, and a reprocessed document, which doesn't count for itself.
- With 50,000 approved invoices the question takes about 20 ms.
- **Its benefit can't be measured here.** Synthetic suppliers are random, so none repeats in a realistic way. At most, this step alone brings the 123 down to 72, and together with the setting to 10.
- **Its cost:** in the simulation with every vendor warning gone, unflagged errors rise from 30 to 36. In five of the six another field is wrong, which a reviewer might have noticed while checking the vendor. In one the vendor itself is wrong. (Corrected on 2026-12-14: this said another field in all six.)
- **Its limit:** two wrong approvals teach it a wrong vendor. A supplier is forgotten when its approved invoices are deleted (365 days by default).

### Step 4: how many examples a new layout needs (experiment, done 2026-12-14)

Approved documents can already be used for training (`--feedback`). How many it takes before a new layout stops going to review isn't known.

- Leave out each of the 12 training layouts, add back 5, 20 or 50 of its documents, and measure the rest: how many are flagged because of the type, and how many wrong types are accepted.
- Training data only, no release. The result goes into the runbook as advice on when to retrain. If any wrong type is accepted, the advice says so.

**Result** (`python -m ml.training.new_layouts`, [every number](new-layouts.json); measured before names were kept out of the model, which makes it [slightly worse](approved-documents-and-names.md#result-2026-12-14)). Each case was repeated 10 times with different documents, always measuring the layout's other documents (68 to 300 of them; 18,000 classifications for each row):

| Documents of the layout in training | Flagged because of the type | Wrong types accepted |
|---|---|---|
| 0 | 99.6% | 0 |
| 5 | 63.3% | 0 |
| 20 | 8.5% | 0 |
| 50 | 3.1% | 0 |

- **About 20 approved documents are enough for most layouts.** With 20, 11 of the 12 layouts have at most 5.3% flagged. With 5, six layouts are already below that, and five still have about 90% or more.
- **One layout needs more:** a letter (`letter_b`) still has 60% flagged with 20 documents and 23% with 50. Between repetitions it varies from 38% to 91% with 20.
- With 5 documents the predicted type is already right almost everywhere. What is missing is confidence, so these documents go to review rather than being accepted wrongly.
- **Its limits:** synthetic documents of one layout resemble each other more than real ones do, so real layouts will probably need more. One layout was new at a time.

### Step 5: dates that can only be day first (built 2026-12-16)

`03/04/2026` can be 3 April or 4 March. Often one of them is impossible, because of another date on the document or the day the document arrived.

- **Rule:** no `date_order_unknown` warning when the day-first reading, which AURORA uses anyway, breaks no date rule, and the month-first reading breaks at least one. The rules are the existing validation rules: due before issued, a period that ends before it starts, or a document dated after its upload (with one day of tolerance). "More than a year of sick leave" is only unusual, so it proves nothing.
- **It only removes warnings.** No value changes, and it needs no new model version. If only month first is possible, the value is wrong and the warning stays. It also stays when anything on the document puts the month first.
- **The day of the upload counts, not today,** so processing a document again later gives the same answer.
- **It leaves a trace:** `dates_settled_by_elimination` in the routing record and in the audit event `routing.decided`.

Measured on validation with model 1.1.9 ([report](review-load-1.1.9.md)). How much it helps depends on how soon a document arrives:

| | Before | Received long after its date | 90 days after | 3 or 30 days after |
|---|---|---|---|---|
| Flagged, nothing wrong | 127 | **117** | **108** | **102** |
| Not flagged, something wrong | 29 | 29 | 29 | 30 |

In the extra document the sender is misread, not the date.

**The risk, measured on the third-party training and validation splits.** 32 US forms have 34 unclear dates, all read wrongly. Received on their date or up to 90 days later, **all 34 keep the warning**. An American document dated in the future can lose it: if all these forms arrived 30 days *before* their date, 9 of the 34 would have no warning. CUAD and FATURA have no unclear dates.

### Step 6: dates that fit the terms, and vendors at the top of the page (built 2026-12-16)

After step 5, the same two warnings were still behind 116 of the 117 unnecessary reviews. Two rules answer most of them. No value changes, so neither needs a new model version.

**Dates.** No `date_order_unknown` warning when the document's own terms fit day first, but not month first:

- an invoice is due exactly as many days after its date as it says ("45 days net"), or
- a contract ends on an anniversary of its start, or the day before, up to ten years later.

The day-first reading must also break no date rule. The routing record lists these dates as `dates_settled_by_terms`.

**Vendors.** No `vendor_unlabelled` warning when the name stands alone on one of the first three lines of the document, where an invoice names its sender. The warning stays:

- when people have approved invoices with this name in the same access group, but none with this IBAN. That is how invoice fraud looks. One approved invoice is enough for that, and an invoice without an IBAN counts as different too;
- when another unlabelled company has a line of its own, because that one could be the sender;
- when the name starts with a stray mark.

The review page says why there is no question, and the routing record stores `vendor_settled_by_letterhead`. For the IBAN, the inference worker may call a second database function, which answers only yes or no ([ADR 0013](../adr/0013-deployment-hardening-and-supply-chain.md)).

Measured with model 1.1.14 ([report](review-load-1.1.14.md)):

| | Before | Dates | Vendors | Both |
|---|---|---|---|---|
| Validation (600): flagged, nothing wrong | 117 | 104 | 63 | **46** |
| Validation: not flagged, something wrong | 15 | 15 | 15 | 15 |
| Training (1,800): flagged, nothing wrong | 398 | 375 | 209 | **165** |
| Training: not flagged, something wrong | 39 | 40 | 42 | **43** |

The two middle columns come from a simulation, the others from the finished code. On validation, 45 documents with an unclear date are left, 27 of them with no other date to compare it with, and one with an invalid IBAN (a correct flag).

**The risk, measured on the third-party training and validation splits:**

| | Warnings | Gone | Of these |
|---|---|---|---|
| Unclear dates: 32 US forms, all read wrongly | 32 documents | 0 | |
| Unclear dates: 277 synthetic documents rewritten with American dates, all read wrongly | 277 documents | 0 | |
| Vendors: FATURA (invoice images) | 470 | 264 | 261 right, 3 without a label to check them |
| Vendors: VRDU (real invoices) | 21 | 0 | 12 of the 21 are the customer or its agency |

**Limits:**

- The synthetic vendor savings come from one invoice layout.
- An invoice with the *customer's* address at the top and no label beside it would lose its warning, if the sender isn't found on a line of its own. None of the documents here look like that.
- A third rule was measured and not built: an unclear date that equals a clear one elsewhere on the page. It would have saved 6 more reviews, but on three of the American copies it removed a right warning.
- Allowing step 5's rule on documents that write `March 4, 2026` was also left out: it would have saved 2 reviews and removed the warning on 4 VRDU documents.

### Step 7: a usual payment term on invoices that state none (built 2026-12-19)

With model 1.1.18, 47 validation documents were still flagged although nothing was wrong, 45 of them only for an unclear date. They were looked at one by one. Most have a single unclear date and nothing to compare it with. Six are invoices without written payment terms whose due date is 30 days after the invoice date read day first, and months away read month first: `02/08/2023`, due `2023-09-01`, is 30 days or 205.

**The rule.** No `date_order_unknown` warning on an invoice that states no terms, when day first it is due a usual number of days after its date and month first it isn't. The usual terms were fixed before anything was measured: 7, 10, 14, 15, 20, 21, 28, 30, 45, 60 and 90 days. The day-first reading must break no date rule, and an invoice that states its terms is left to step 6. This is weaker than terms the invoice states, so the routing record lists these dates apart, as `dates_settled_by_usual_terms`. No value changes, so no new model version.

**Measured** with model 1.1.18 ([report](review-load-1.1.18.md)); the rule was first simulated, then measured with the finished code, with the same numbers:

| | Before | After |
|---|---|---|
| Validation (600): flagged, nothing wrong | 47 | **41** |
| Validation: the same, received 30 days after their date | 32 | 26 |
| Validation: not flagged, something wrong | 4 | 4 |
| Training (1,800): flagged, nothing wrong | 165 | **136** |
| Training: not flagged, something wrong | 7 | 7 |

**The risk**, measured as in step 6: on the 99 invoices with an unclear date among the synthetic documents rewritten with American dates, where every unclear date is read wrongly, the rule removed no warning. On the third-party training and validation splits, the one invoice with an unclear date (VRDU) kept its warning.

**Limits:**

- The six documents it helps all have 30-day terms and the same synthetic invoice layout, so the gain on real invoices isn't known.
- An American invoice whose due date happens to be a usual term from the wrong reading, and not from the right one, would lose its warning. None of the American copies here do.
- Most of the 39 validation documents still flagged only for an unclear date have no other date to compare with. Only the operator's setting, the day of arrival or a person can settle those.

## The other side: errors nobody is warned about (built 2026-12-16)

An unnecessary review costs a minute. An error without a warning can end up in approved data. On 29 of the 600 validation documents something was wrong and nothing was flagged, all with simulated OCR noise. Their causes:

| Cause | Example | Documents |
|---|---|---|
| A letter inside a number | `APP/2O23/30922` | 5 |
| A digit inside a name | `Si1verdal Cleaning 5ervices` | 3 |
| A misread label, so an optional field stays empty | `Payrnent due: 2026-02-09` | 7 |
| Other misread letters, lost spaces or lost lines | `Tornas Novak` | The rest |

One document has two of the first three causes, so together they cover 14.

**Built: a warning for the first two** (`number_characters` and `name_characters` in the validation rules, ruleset `2026.2`).

- **Numbers** (invoice, contract, application and reference number): O, I, L, S, B or Z between two digits, an O that starts a group of digits, or an O between `INV`, `REF`, `APP` or `CASE` and the digits.
- **Names** (vendor, contract parties, sender): 0, 1, 5 or 8 inside a word, 0, 1 or 5 at its end, and 0 or 5 at its start. `3M`, `G4S`, `Web2Print` and `7-Eleven` aren't questioned. Names of people have had such a warning before.
- **It only asks.** It never changes a value and never blocks the approval, because a real number can look like this. A person confirms or corrects it. It needs no new model version.

Measured on validation with model 1.1.9 ([report](review-load-1.1.9.md)):

| | Before | After |
|---|---|---|
| Not flagged, something wrong | 29 | **21** |
| Flagged, nothing wrong | 117 | 117 |

All 16 values with the new warning are wrong. On the 1,800 synthetic training documents, unflagged errors fall from 75 to 53, and it flags none of the true values.

**On real documents it helps less.** Measured on the third-party training and validation splits:

| | Values checked | Warnings |
|---|---|---|
| FATURA (800 invoice images) | 1,182 | 5, all on wrong invoice numbers. 2 of them had a warning already |
| CUAD (408 contracts) | 666 | 1, on `4998S60076`. Whether it's right isn't known |

Of the 13 wrong invoice numbers in FATURA without a warning, it finds 3 (`INVO7445110`). Eight of the other ten are written like `5Y4M2d-953`, where letters between digits are normal.

**Built next: a warning for damaged labels and values** (model 1.1.10, 2026-12-16). Misread letters in labels turned out to be rare on simulated bad scans, where damaged punctuation and dates are common, so the warning covers both ([measurement](README.md#rules-1120-warnings-where-a-scan-damaged-the-label-or-the-value-model-1110)). On validation, unflagged errors fall from 21 to **15**, with the same 117 unnecessary reviews ([report](review-load-1.1.10.md)). On the real documents measured, it catches nothing new.

**Then: a warning for numbers the scan cut off** (model 1.1.12, 2026-12-16), and more letters that stand for a digit (ruleset `2026.3`). On fresh generated scans, wrong numbers that nobody was warned about fall from 27 to 12 of 1,920 scans, with one more unnecessary review ([measurement](README.md#rules-1140-numbers-the-scan-cut-off-model-1112)). The validation split doesn't show it, because it has no scans.

**Receipts change nothing here** (`rules-1.25.0`, ruleset `2026.4`, 2026-12-23). The rules and checks added for receipts leave the other types as they were, and the validation split has no receipts: every number in the [report](review-load-1.1.20.md) is the same as with `rules-1.22.0`.

## Limits

- Everything here is synthetic. The share of each reason on real documents will differ.
- The steps and the warning for misread characters were designed after seeing these validation results, so the validation numbers afterwards confirm that the rules work, not how much they help elsewhere.
