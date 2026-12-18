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
