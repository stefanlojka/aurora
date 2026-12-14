# Fewer unnecessary reviews (planned)

**Status:** planned on 2026-12-14, nothing built. Recalibrating the classifier was named as the next improvement in several places. The measurements below show that it's the wrong remedy, so this plan replaces it.

A review is *unnecessary* here when a document is flagged although its type and every field are right. By default a person approves every document anyway (`AURORA_AUTO_APPROVE_STRAIGHT_THROUGH=false`). What can be saved is confirming flagged fields that are right, not opening the document.

## What causes the reviews

Measured on 2026-12-14 with model 1.1.6 on the 600 synthetic **validation** documents, with the real routing and validation rules. No test split was read. These documents use layouts the model was trained on.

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

The 28.1% are 225 of 800 test documents, and 225 test documents use layouts the model never saw. The report doesn't say whether they are the same documents; step 1 makes it say so. The evidence from training data points the same way:

| | Flagged because of the type |
|---|---|
| Known layouts (validation) | 1 of 600 |
| Unseen layouts (each of the 12 training layouts left out in turn) | 2,390 of 2,400 |

On those unseen layouts **the predicted type is right for only 1,123 of 2,400 documents (47%)**. Sending them to a person is what should happen. The most confident wrong type has a confidence of 0.893, and half of the right ones are below 0.691, so right and wrong overlap. Even a threshold chosen with hindsight would accept only 344 of the 2,400 without an error ([earlier result](README.md#follow-up-a-calibration-that-cant-collapse-bge-small-training-data-only)), with no margin for the next new layout. Earlier attempts to change the calibration [failed the same gate](README.md#training-on-third-party-data-slice-4).

The threshold and the calibration therefore stay as they are. What helps with a new layout is learning it (step 4).

## Steps

Each step is a separate change, with tests, and is committed only after approval.

### Step 1: measure the whole review load

- A script, `scripts/measure_reviews.py`, runs a model package through extraction, validation and routing and writes `review-load-<version>.md` and `.json`: the two tables above, for all documents, clean ones and noisy ones. It lives in `scripts/` because `ml` may not import the application.
- It reads the validation split. The training report gets one new number for the test split, the review rate for known and unseen layouts, filled in at the next release's regular measurement.
- Correct the sentences that name recalibration as the next step: `README.md`, `docs/todo.md`, this folder's README and ADR 0007.

### Step 2: dates with full stops are day first (`rules-1.9.0`, model 1.1.7)

`03.04.2026` is a day-first notation, so it needs no warning. `03/04/2026` can be either and keeps it. A document that shows month-first order elsewhere still wins.

- **Check first, on training splits only** (US forms, FATURA, CUAD, VRDU): does any date with full stops have its month first? An OCR that reads `/` as `.` would produce one. If one is found, the rule isn't built this way.
- **Passes if,** on validation, unnecessary reviews fall from 123 to at most 89 (the number a simulation gave), unflagged errors stay at 30 and no extracted value changes.
- **Release:** all existing gates, with the synthetic test split measured once as for every version. Third-party test splits aren't read.

### Step 3: suppliers a person has already confirmed

The vendor warning is right to exist: on VRDU's real invoices, unlabelled names were mostly label words, the customer or its agency. But it asks again for the same supplier every time.

- **Rule:** no `vendor_unlabelled` flag when people have approved at least two earlier invoices with the same vendor name **and** the same valid IBAN. Automatic approvals don't count. A known name with a new IBAN keeps the warning, which is also the typical sign of invoice fraud.
- The document page says why there is no warning ("Known supplier: confirmed on 2 earlier invoices"), and the routing record stores it.
- **Security:** the inference worker can't read approved results today and shouldn't get all of them. It gets one database function that takes a name and an IBAN and returns a count. ADR 0007 and the role tests are updated.
- **Passes if** tests cover: first and second invoice, new IBAN, invalid IBAN, corrected vendor, automatic approval, withdrawn and deleted results.
- **Its benefit can't be measured here.** Synthetic suppliers are random, so none repeats in a realistic way. At most, steps 2 and 3 together bring the 123 down to 37.
- **Its cost:** in the simulation with every vendor warning gone, unflagged errors rise from 30 to 36. Those six documents have an error in another field, which a reviewer might have noticed while checking the vendor.

### Step 4: how many examples a new layout needs (experiment)

Approved documents can already be used for training (`--feedback`). How many it takes before a new layout stops going to review isn't known.

- Leave out each of the 12 training layouts, add back 5, 20 or 50 of its documents, and measure the rest: how many are flagged because of the type, and how many wrong types are accepted.
- Training data only, no release. The result goes into the runbook as advice on when to retrain. If any wrong type is accepted, the advice says so.

## Open decision: dates with slashes

After steps 2 and 3, the 37 that remain are the invalid IBAN and 36 documents with slash dates. An operator who knows that every document comes from day-first countries could say so in a setting, `AURORA_DATE_ORDER=day-first`, which would end that warning. The risk is a wrong date without a flag when an American document does arrive. It isn't part of the steps. If it's wanted, it would be off by default.

## Limits

- Everything here is synthetic. The share of each reason on real documents will differ.
- The steps were designed after seeing these validation results, so the validation numbers afterwards confirm that the rules work, not how much they help elsewhere.
