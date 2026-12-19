# A learned extractor for unseen form layouts

An experiment for [ADR 0005](../adr/0005-classification-and-extraction-baselines.md). The plan and the criterion below were written on 2026-12-18, before any code for it existed and before any of its data was read with word boxes. Results go in sections of their own; nothing in the plan changes after the first measurement on the validation families.

## Plan (pre-registered 2026-12-18)

**The problem.** The rules find names and dates on the US forms they were written for, and almost nothing on forms they haven't seen:

- **Validation families:** with `rules-1.4.0`, 16 correct values (physician names) and 1 wrong and unflagged value.
- **Test forms:** 67 of 2,100 scored values correct.

A missing value goes to a person, so this costs work, not safety. A rule is tied to one form's wording. A model that learns where a value sits relative to its label (to the right of `Name of patient`, under `Date signed`) might transfer to forms it hasn't seen.

**The change: a learned fallback, `ml/extraction/layout.py`.** It runs only for a field the rules leave empty, on a page with word boxes (scans and PDFs), so everything the rules find stays as it is.

1. *Candidates:* each date the date parser reads, and each run of 2 to 4 capitalised words on one line, the way the name rules read them.
2. *Features of a candidate:*
   - the words left of it on its line and the words above it, with their direction and distance;
   - its place on the page, and which page of how many;
   - its own shape: number of words, capitals, date format.
3. *Model:* a scikit-learn classifier scores each candidate for each field of the document's type, or "none". Gradient boosting, or logistic regression on hashed features, is chosen in development. No new runtime dependency.
4. *Output:* the best candidate per field, if its score reaches a threshold.
   - Below the threshold, nothing is proposed.
   - The value carries the hint `layout_learned`. Whether routing treats that hint as a reason to review is chosen in development and fixed before the check.
   - Confidence is the score times the OCR confidence, as for the rules.
5. *Fields:* `patient_name`, `physician_name`, `issue_date`, `incapacity_from` and `incapacity_to` (medical certificates), and `applicant_name` and `application_date` (applications). Invoices, contracts and letters are untouched.

**Labels.** A candidate is positive for a field when its normalised value equals the field's gold value. Each form also carries values the extractor must not take: an employer's date, a date of birth, an employee's name. These are negatives.

**Data.**

- *Training and development:* the forms' training splits, 760 documents of 19 forms in 10 families. They are read again with word boxes in the worker image; the stored readings have none.
  - The design is chosen by leaving one family out at a time (10 folds), so every development score comes from a family the model didn't see.
  - The synthetic documents have no word boxes, so they aren't used.
- *The check, once:* the validation families, 240 documents of 6 forms from 6 agencies in no other split. They have been scored once before, with `rules-1.4.0`, and never used to develop anything.
- *Test forms (900, 9 forms):* not read until a model is released, then measured once.

**Criterion.** On the validation families, with the true document type, rules plus fallback against `rules-1.19.0` alone. Scored values: 600 (360 on medical certificates, 240 on applications).

1. **Useful:** at least 120 more values right and unflagged, which is 20% of the scored values.
2. **Safe:** at most 6 more values wrong and unflagged (1%).
3. **Training forms unchanged where the rules found a value.** In the leave-one-family-out runs, the fallback adds at most 1% wrong and unflagged values.
4. **Nothing else changes:**
   - Invoices, contracts and letters get the same values as before.
   - Every synthetic quality gate passes; those documents have no boxes, so the fallback doesn't run on them.
   - The sample documents give the same values or more.

If 1 or 2 fails, the fallback isn't released and the result is recorded here. The next step is then [LiLT](https://huggingface.co/docs/transformers/model_doc/lilt), with the same labels ([todo](../todo.md#not-built)).

**If it passes:**

- The model is trained into the next model package, with its own file and its training data's SHA-256.
- The extractor loads it next to the rules, and the inference worker passes it on.
- The release is measured once on the test forms. If more than 1% of their scored values are wrong and unflagged, the release isn't activated without the product owner's decision.

**Reported, not judged:** right values the fallback proposes with a hint, time per document, and the model file's size.

## Development (2026-12-18): stopped before the check

The training forms were read again with word boxes in the worker image; the text of all 4,080 pages is identical to the stored readings. Each design was then scored with one family left out at a time (10 folds), so every number below comes from forms the model hadn't seen. The validation families weren't read.

**Candidates are not the problem.** For most forms, a candidate has the gold value for 33 to 40 of their 40 copies. The exceptions are SBA-5C's applicant names (0 of 40), VA-21-2680's issue date (0 of 40) and its patient names (21 of 40). A document has a median of 67 candidates.

**Choosing among them is.** The fallback alone, on every scored field (1,840 values), at the score a value would need:

| Model | Score ≥ 0.9: right / wrong | Score ≥ 0.98: right / wrong |
|---|---|---|
| Logistic regression, label words | 113 / 253 | 15 / 118 |
| Logistic regression, plus kinds of label word | 65 / 284 | 1 / 148 |
| Gradient boosting, plus kinds of label word | 287 / 453 | 190 / 387 |

- **The wrong values are confident and systematic.** On a family it hasn't seen, the model takes the same wrong place on every copy of a form, so its errors come 40 at a time. Two examples: the printed edition date of the VA questionnaires as their issue date, and a heading ("Disability Benefits") as the patient's name. No threshold separates them from the right values. The criterion allows at most 1% wrong and unflagged; here wrong values outnumber right ones at every threshold.
- **Where the rules are empty on the training forms**, the best model adds 34 right and 21–40 wrong values (thresholds 0.95–0.9).
- **The likely reason:** 19 forms in 10 families are too few examples of how forms name their fields. A form says "Date signed", "Signature date" or "Date of this report", and a model that has seen 9 families can't learn which is which.
- **Kept out of the features on purpose:** the size and font of the typed values. They would separate values from the printed form on these generated scans, but that is an artifact of the generator, and it would make the check look better than real forms would.

**Conclusion.** Criterion 2 can't be met with this approach and this data, so the check on the validation families wasn't run, and they stay unused. Nothing is released. `ml/extraction/layout.py` isn't committed. The training forms' readings with word boxes stay in the git-ignored `data/external/forms/ocr-boxes/` for a next attempt.

## Step 2: LiLT (plan pre-registered 2026-12-18)

Written after step 1 stopped, before any LiLT code, download or training run. The validation families are still unused.

**Why it might do better.** Step 1 failed because 19 forms in 10 families are too few to learn how forms name their fields from scratch. LiLT is a layout transformer, pretrained on millions of document pages. It reads each word with its box, so it already knows that `Date signed` and `Signature date` say similar things. Whether that is enough with this data is the question.

**The model.** [`SCUT-DLVCLab/lilt-roberta-en-base`](https://huggingface.co/SCUT-DLVCLab/lilt-roberta-en-base), revision `96328faae824`, MIT licence, 523 MB. The forms are English. The multilingual checkpoints are twice the size, and Swedish documents have no word boxes here anyway.

**The task.** Each OCR word gets a tag: the first or a later word of one of the step's 7 fields, or none (BIO tagging, as in LiLT's own form benchmarks).

- *Labels* come from step 1's matching: the words of a candidate whose value equals the gold value are tagged. Values the extractor must not take (an employer's date, a date of birth) stay untagged.
- *Input:* one page at a time, 512 tokens with an overlap of 128, the boxes scaled to 0–1000.
- *Output:* for each field, the span with the highest mean probability, read with the same date and name rules as step 1. Its score is that probability.
- *Training:* fixed before the first run and not tuned on held-out families: AdamW, learning rate 5e-5, batch 8, 4 epochs, seed 42, on this Mac's GPU (MPS).

**How it runs, if released:** as step 1's fallback, only for a field the rules leave empty, on a page with word boxes, with the hint `layout_learned`.

**Development (training forms only).** The 10 training families, sorted by name, form 5 fixed pairs. Each pair is held out once, so every development number comes from families the model hadn't seen.

- *First, time one epoch.* If one fold takes more than 2 hours, the run stops and the time is recorded.
- *The threshold* is chosen on these held-out predictions, then fixed.
- *Gate to the check:* at that threshold, LiLT alone on the held-out families gets at least 20% of the 1,840 scored values right (368) and at most 1% wrong (18). It's the check's criterion moved to development. If it's not met, the check isn't run and the validation families stay unused.
- *Criterion 3 of step 1* is measured here too: as a fallback behind the rules, at most 1% more wrong and unflagged values.

**The check, once:** the validation families, read with word boxes in the worker image only then. The criterion is step 1's, items 1 to 4, against `rules-1.20.0`, the current rules, which have the same values as `rules-1.19.0`.

**If it passes,** it isn't released yet: that needs a decision first. PyTorch and the model would add about 1 GB to the inference worker image, which today has no PyTorch. The image size and the time per page on the CPU are measured and reported for that decision, and an ADR records it. The test forms are measured once only after a release.

**Where it runs.** Development uses its own git-ignored environment (`.venv-layout`), so the project's dependencies and lock files don't change.

## Step 2, development (2026-12-18): the time limit

One fold was timed before any training run finished, so no held-out prediction exists and nothing was scored.

- **The data:** the first fold trains on 3,920 pages, which make 6,705 chunks of 512 tokens, or 3,356 steps over 4 epochs.
- **The pace on this Mac (M1 Pro, 16 GB, PyTorch 2.16 on the GPU):**
  - 4.2 seconds per step with nothing else running, so about 1 hour per epoch and 4 hours per fold.
  - 43.7 seconds per step with the Docker VM running, which takes 8 GB; the Mac then swaps.
- **The plan's limit is 2 hours per fold,** so the run stopped, as pre-registered.

**Amended the same day, before any result** (decided by the product owner): training runs in half precision on the GPU (automatic mixed precision, with loss scaling). Nothing else changes: the model, data, labels, learning rate, epochs, folds, gate and criterion are as planned.

- **Why this is fair:** only the pace had been measured; no held-out prediction existed.
- **The pace:** 1.4 seconds per step, so about 80 minutes for the largest fold, under the 2-hour limit. The Docker VM is stopped while training runs.
- **Second change, also before any result** (decided by the product owner): about 62% of the training pages hold no field, and they made a full run about 7 hours. Training now keeps every page with a field and a fixed 20% sample of the others (seed 42), so a run takes about 3¾ hours. The held-out documents are still read in full, every page.
  - **The risk:** the model sees fewer pages without a field, so it may find values on such pages more readily. Leaving them out completely was rejected for that reason.
  - **No result was seen:** the full run was stopped after about 10 minutes of its first fold, before any prediction.

## Step 2, development (2026-12-18): stopped before the check

The five folds ran with the amendments above: 54, 44, 44, 45 and 47 minutes, 1.5 to 1.8 seconds per step. Every number below comes from the two families each fold held out. The validation families weren't read.

**LiLT alone, on the 1,840 scored values:**

| Threshold | Right | Wrong |
|---|---|---|
| 0.5 | 367 | 235 |
| 0.7 | 299 | 196 |
| 0.8 | 255 | 148 |
| 0.9 | 212 | 106 |
| 0.95 | 171 | 38 |
| 0.98 | 123 | 8 |
| 0.99 | 60 | 3 |

The gate needs 368 right and at most 18 wrong at one threshold. No threshold meets both: where it is safe enough (0.98), it gets 7% right; where it gets close to 20% (0.5), 13% are wrong. The gate isn't met, so the check isn't run, and the validation families stay unused.

- **It's safer than step 1, but finds too little.** It proposes a value for only 621 of the 1,840, and for none of the 640 fields a document leaves empty. Step 1's best model had 387 wrong at 0.98; LiLT has 8.
- **By field:** applicant names do best (62 right and none wrong at 0.98, 179 right and 25 wrong at 0.5). Issue dates fail completely: none of 400 right, and all 42 it proposes are wrong. Of those, 40 are OF-178's, the same wrong place on every copy, as in step 1.
- **Families where it finds nothing right at 0.98:** DOL WHD FMLA, Education, OPM retirement and VA VBA, 1,080 of the 1,840 values.
- **The 8 wrong at 0.98:** 4 patient names on VA-21-2680 and 4 physician names on CMS-847 and OF-178, each with a score of 0.98 to 0.99.
- **Criterion 3, as a fallback behind the rules:** at 0.98 it adds 11 right and none wrong (at 0.9: 21 right, 7 wrong). The rules alone get 1,570 of the 1,840 right on these forms, so there is little left for a fallback here; the validation families are where the rules find almost nothing.
- **The likely reason is the same as in step 1.** Pretraining helps it stay silent when unsure, but 10 families are still too few to learn which label holds which field on a new form.

**Conclusion.** Nothing is released. The training and scoring scripts and `.venv-layout` aren't committed, and the 4 hours of training ran on this Mac only. Both steps point at the data rather than the model: a next attempt would need more form families with labelled values.

## Step 3: more form families for LiLT (plan pre-registered 2026-12-18)

Written after step 2 stopped, before any of the new forms was filled, read or trained on. The validation families are still unused.

**Why.** Both steps stopped for the same reason: 10 families are too few to learn which label holds which field on a form not seen before. Step 3 changes only the data. The model, labels, settings and gate are step 2's (with its amendments), so the result answers one question: do more families help?

**New training data.** None of it is scored in development, and none of it goes into the document classifier's training data or a model release.

- *Blank US federal forms, filled with synthetic values* the way the existing forms are (`ml/datasets/forms.py`: 40 copies each, values the extractor must not take included). All are from agencies in no other split, and their text has no copyright, licence or trademark notice (checked 2026-12-18; the word "license" appears only in questions about professional and driver's licences). Downloaded by hand in Chrome on 2026-12-18 and pinned by SHA-256 before use. Six families, 11 forms:

  | Family | Forms | Type |
  |---|---|---|
  | US Courts, district | AO 239, AO 240, CJA 23 | Application |
  | US Courts, bankruptcy | Official Forms 103A, 103B | Application |
  | DoD, medical | DD 689 (sick slip), DD 2697 (medical assessment) | Medical certificate |
  | DoD, claims | DD 2293, DD 2642 | Application |
  | Peace Corps | Medical officer application | Application |
  | Coast Guard | CG-719B | Application |

  - Fields are filled where the form has an unambiguous place for them, as before. A field a form lacks is left out.
  - Looked at and not used: DD 2808, DD 2656 and DD 2860 (their fields exist only in an XFA layer that pdfium can't read); RRB SI-7 (no form fields); the Coast Guard's CG-719K (now only an online application); a Peace Corps reimbursement form made for a private insurer.
- *VRDU's registration forms* (CC BY 4.0, already in the pinned archive): real filings under the Foreign Agents Registration Act in 3 layouts, with values labelled by people. A fixed sample of 300 (100 per layout, seed 42), read with VRDU's own OCR and word boxes. Their six fields are trained as tags of their own and never scored. They contain real people's names from public filings, so they stay git-ignored, and nothing from them is committed or quoted (decided by the product owner).

**Development.** The same 5 folds of the 10 original families, holding out the same pairs. The new families are in the training data of every fold. So the scored values are the same 1,840 as in step 2, and the numbers compare directly.

- *Reading:* the new forms are read with word boxes in the worker image, as the training forms were. This needs the Docker VM, which is stopped while training runs.
- *Training:* as in step 2: half precision, every page with a field plus a fixed 20% of the others (seed 42), 4 epochs, learning rate 5e-5, batch 8. The time limit is 3 hours per fold, since there is more data.
- *Gate to the check:* unchanged. At one threshold chosen on these predictions, LiLT alone gets at least 368 of the 1,840 values right and at most 18 wrong. Criterion 3 is also unchanged.

**The check, once,** as planned in step 2: the validation families, against step 1's criterion with `rules-1.20.0`. If the gate isn't met, the check isn't run, and the validation families stay unused.

**Affected files:** a module and script for the new forms next to `ml/datasets/forms.py` (fill code and pins), `ml/datasets/sources.py` (the registration forms), [ADR 0011](../adr/0011-external-data-sources.md), this document and the todo. The training and scoring scripts stay outside the repository, as in step 2.

**Filling done (2026-12-18).** `ml/datasets/layout_forms.py` holds the 11 forms, pinned, in two sets kept out of `forms.FORM_SETS`, so the document classifier and model releases can't take them; `make layout-forms` fills and reads them. The registration sample is drawn in `ml/datasets/vrdu.py`, since it comes from the archive that is already pinned, so `ml/datasets/sources.py` is unchanged. Choices made while filling, before any reading or training:

- Dates are written as each form asks: YYYYMMDD on DD 689, DD 2293 and DD 2642, YYMMDD on DD 2697, mm/dd/yyyy elsewhere. Names are written "Last, First" where the label asks for it.
- Values left out, each with its reason: DD 689's medical officer only signs, so it has no physician's name; neither DoD medical form gives a period of incapacity; court case numbers are docket numbers, not application numbers.
- CG-719B's boxes named for the e-mail address and the alternate phone number sit under each other's labels, so each value goes in the box under its label.

## Step 3a: the light extractor with the new forms (plan pre-registered 2026-12-18)

Added after the new forms were filled, before any of them was read with the OCR or trained on. It asks step 3's question of step 1's model, which trains in minutes on the CPU and would add no runtime dependency, before LiLT is trained again.

- *Model:* step 1's best design, unchanged: gradient boosting with the kinds of label word, the same features and settings.
- *Folds:* step 1's 10, each leaving one original family out. The 11 new forms are in every fold's training data. The scored values are the same 1,840, the fallback alone.
- *Not used:* VRDU's registration forms. Their fields aren't AURORA's, and this model only chooses among the dates and names of AURORA's fields. Dates written YYYYMMDD or YYMMDD aren't read by the date parser, so they aren't candidates.
- *Gate:* LiLT's. At one threshold, at least 368 of the 1,840 values right and at most 18 wrong. Criterion 3 is unchanged.

If the gate is met, LiLT's step 3 still runs in development, and the product owner chooses which of the two goes to the single check on the validation families. If it isn't, the result is recorded here and LiLT's step 3 follows as planned.

## Step 3a, development (2026-12-18): stopped before the check

The 11 new forms were read with word boxes in the worker image (440 documents, 1,040 pages, none failed). Step 1's script was first run again unchanged, and it gave step 1's numbers exactly. Then the same model was trained with the new forms in every fold. The fallback alone, on the 1,840 scored values:

| Score ≥ | Step 1: right / wrong | With the new forms: right / wrong |
|---|---|---|
| 0.5 | 346 / 556 | 346 / 482 |
| 0.7 | 334 / 507 | 260 / 390 |
| 0.9 | 287 / 453 | 217 / 309 |
| 0.95 | 263 / 409 | 187 / 255 |
| 0.98 | 190 / 387 | 178 / 247 |
| 0.99 | 183 / 301 | 152 / 164 |

- **The gate isn't met.** At no threshold are there at least 368 right and at most 18 wrong. The best is far from it.
- **The new forms take away wrong values, but not the systematic ones.** At 0.98, the wrong values fall from 387 to 247: on the OPM retirement forms from 50 to 0, SBA from 41 to 0, Education from 13 to 0, and the DOL FMLA certifications from 276 to 237. But 237 of the 247 are still on the three DOL FMLA certifications: the same wrong patient name, physician name or issue date on every copy of a form.
- **The right values move between fields.** At 0.98, application dates go from 32 to 70 and physician names from 0 to 34, while applicant names fall from 115 to 32.
- **Where the rules are empty on the training forms**, the fallback adds 15 right and 6 wrong values at 0.9 (step 1: 34 right, 40 wrong).
- **Candidates:** the new forms' names are candidates on 32 to 40 of their 40 copies. Their YYYYMMDD and YYMMDD dates are never candidates, as planned.

**Conclusion.** Six more families make this model's errors fewer but not rare, so the check on the validation families wasn't run, and they stay unused. Nothing is released. LiLT's step 3 follows as planned. Its training data is prepared: 858 of the 920 values on the new forms were found in their OCR text and tagged, and VRDU's 300 registration forms add 607 pages.

## Step 3b: one LiLT fold first (amendment, pre-registered 2026-12-18)

Added after step 3a's result and before any LiLT training with the new data. Step 3a found that the new forms take away the light model's wrong values without adding right ones, and LiLT's problem in step 2 was the right values: 123 at 0.98, where the gate needs 368. So one fold runs first, and the other four run only if it shows the new data helps LiLT find values.

- *The fold:* fold 1, which holds out DOL WHD FMLA and Education (440 of the 1,840 scored values). In step 2 it was LiLT's weakest: 0 right and 0 wrong at 0.98, 14 right and 7 wrong at 0.9. It was chosen from step 2's results per fold, which are development results; the validation families stay unread.
- *Settings:* step 3's, unchanged.
- *Continue to the other four folds only if:* at one threshold, fold 1 gets at least 44 of its 440 values right (10%) with at most 4 wrong (1%). That is half the gate's share of right values and its full share of wrong ones. A fold that misses it would leave the other four folds needing more than step 2 gave them in all.
- *If it doesn't:* step 3 stops, the result is recorded here, and the other folds aren't run.

## Step 3b, development (2026-12-18): stopped after one fold

Fold 1 trained on 2,913 pages, 1,340 of them new (the 20% sample of pages without a field applies to the new pages too), in 79 minutes at about 2 seconds per step. It was scored on its 440 values.

| Threshold | Step 2: right / wrong | Step 3: right / wrong |
|---|---|---|
| 0.5 | 75 / 69 | 37 / 40 |
| 0.9 | 14 / 7 | 33 / 3 |
| 0.98 | 0 / 0 | 33 / 3 |

- **The rule isn't met.** The best is 33 right and 3 wrong (from 0.9 to 0.99), where at least 44 right with at most 4 wrong was needed.
- **The new data helped, on one form.** All 33 right values are applicant names on Education's ED-TPD, up from 10 at 0.9, with 3 wrong instead of 5. On the three DOL certifications (360 of the fold's 440 values) LiLT proposes nothing at 0.9: no patient names, physician names or issue dates.
- **As a fallback behind the rules** it adds nothing on this fold; the rules get 377 of the 440 right.

**Conclusion.** Step 3 stops here, as pre-registered: the other four folds aren't run, the validation families stay unused, and nothing is released. With the light model (step 3a) and LiLT, more form families made the models more careful and a little better on forms like those they gained, but not able to find the medical fields on a form family they haven't seen. `.venv-layout` and the scripts stay out of git.

## Step 4: a learning curve, how many form families (plan pre-registered 2026-12-19)

Written after step 3 stopped, before any of this was run. The validation families are still unused. It answers the product owner's question of how much more data the extractor would need. Steps 1 to 3 suggest the number of form families matters, not the number of copies, but they measured only two points (10 and 16 families).

**The question.** Does the light model (step 3a) still get better with each family added at 16 families, or has it levelled off? If it still gets better, the curve suggests roughly how many families would be needed. If it has levelled off, more families of this kind won't help, and a different approach would be needed.

**Data and model.** Step 3a's, unchanged: the 10 original families and the 6 new ones (16 families, 1,200 documents), the readings with word boxes already on disk, and the same model, features and settings. No new data, download or reading, and no Docker. VRDU's registration forms aren't used, as in step 3a.

**Folds.** Step 1's 10, each scoring one original family it didn't train on, so the scored values are the same 1,840 as in steps 1 and 3a (the fallback alone, every scored field).

- *Training sizes:* each fold trains on k of the 15 other families, for k = 3, 6, 9, 12 and 15.
- *Which families:* for k below 15, 3 random draws per fold (seeds 0, 1 and 2), the same draws for every field. k = 15 is step 3a itself and has one draw; it must reproduce step 3a's numbers before anything else is read.
- *Kept the same at every k:* the scored family, the features, the model settings and the thresholds.

**Measures, for each k** (averaged over the draws, with the lowest and highest draw):

1. **Average precision:** the 1,840 best candidates ranked by score; a right value counts as a hit. One number that needs no threshold.
2. **Right and wrong values at 0.9 and 0.98**, as in the tables above.
3. **The gate:** whether one threshold gives at least 368 right with at most 18 wrong.

**Reading the curve, fixed now.** The answer is "still getting better" only if both hold:

- Average precision rises from k = 12 to k = 15 by more than the spread between draws at k = 12.
- Wrong values at 0.98 fall from k = 12 to k = 15.

Then a straight line is fitted to average precision against the logarithm of k (k = 6 to 15), and its estimate of where the gate's 1% error rate would be reached is reported, with the warning that it extrapolates beyond 15 families. Otherwise the answer is "levelled off", and no estimate is made.

**Limits.** The 6 new families are other agencies' forms and partly other kinds (court and claims applications), so they aren't a random sample of the families the extractor would meet. Families have different numbers of forms and scored values. The curve is about this model on these forms; it says nothing about LiLT or the document classifier.

**Nothing is released, and nothing goes into the repository but this document and the todo.** The script stays in the scratchpad, like steps 1 to 3. Estimated time: about 3 hours on this Mac's CPU.

## Step 4, development (2026-12-19): the curve is nearly flat

The run with all 15 families reproduced step 3a's predictions exactly. Then 12 runs with fewer families followed (3 draws each for k = 3, 6, 9 and 12). The 13 runs took 1 hour 45 minutes. Every number comes from the families each fold didn't train on, out of the same 1,840 scored values. The validation families weren't read.

| Families (k) | Average precision: mean (lowest–highest draw) | At 0.98: right / wrong (per draw) | Most right with at most 18 wrong |
|---|---|---|---|
| 3 | 0.072 (0.025–0.136) | 30/249, 70/52, 106/15 | 0, 11, 123 |
| 6 | 0.132 (0.105–0.154) | 36/184, 117/319, 161/373 | 4, 0, 0 |
| 9 | 0.153 (0.118–0.197) | 81/182, 170/285, 215/356 | 24, 0, 133 |
| 12 | 0.130 (0.124–0.139) | 149/322, 80/302, 150/283 | 0, 0, 0 |
| 15 | 0.158 (one draw) | 178/247 | 0 |

Average precision here: the best candidate for each scored value, ranked by score, with the precision at each right value summed and divided by 1,840.

**The fixed reading says "still getting better", but only just.** From k = 12 to 15, average precision rises by 0.028, more than the spread between draws at k = 12 (0.016), and wrong values at 0.98 fall from 302 (mean) to 247. Both conditions hold. But the rise comes after a dip: k = 9 was higher than k = 12. From k = 6 on, the curve is nearly flat, and which families are drawn matters more than how many.

**The estimate, as planned, and what it rests on.** A straight line in the logarithm of k, fitted from k = 6 to 15:

- on every draw: average precision = 0.118 + 0.010 ln k, which explains 2% of the variation;
- on the means per k: 0.103 + 0.017 ln k, which explains 23%.

The plan didn't say which average precision the gate corresponds to; this was chosen after seeing the results. The gate (368 right with at most 18 wrong) can't be met below an average precision of about 0.19, since its 368 right values alone would contribute that much. That bound is necessary, not sufficient: one draw at k = 9 reached 0.197 and still found only 133 right values with at most 18 wrong. The lines reach 0.19 at about 150 families (means) or about 1,300 (every draw). Both extrapolate far beyond the 15 families measured.

**Where the right and the wrong values are.** The errors are the same as in step 3a: at 0.98 with 15 families, 237 of the 247 wrong values are on the DOL FMLA certifications. The draws that look safe are quiet rather than right. The best at k = 3 (106 right, 15 wrong at 0.98) finds values on only five families, and none on the DOL, VA or SSA forms.

**Conclusion.** For this model, more form families of the kind available here aren't a practical way to the gate. By the optimistic fit, it would need about ten times as many families as there are, for a bound the gate needs but that doesn't guarantee it. Nothing is released, and the script and its results stay in the scratchpad.
