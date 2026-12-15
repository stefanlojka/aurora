# Plan: rules 1.9.0, more dates and US form labels

Status: planned on 2026-12-14. Parts A and B are built and pass. Of part C, the dates on five forms pass; the name on the W-7 fails and is left out. Released as model 1.1.7. Extended the same day from two date formats to three parts, which are released together as model 1.1.7. A later rule for contracts that are ["valid from"](#after-117-contracts-that-are-valid-from) a date is built and not released.

| Part | What | Where it was found |
|---|---|---|
| A | two more date formats, and a warning for an empty due date | short invented documents |
| B | sick-leave dates read one at a time | a demo sample and synthetic validation |
| C | dates in separate boxes and one name on six US forms | the forms' training splits |

Each part is built, checked and committed on its own. A part that fails its check is left out, and the others go on.

## Part A: two more date formats

### The problem

Tried on short invented documents with the rules of model 1.1.6:

| Printed | Now | Planned |
|---|---|---|
| `2024-07-26`, `07/26/2024`, `July 26, 2024` | read | unchanged |
| `2024/07/26` | not read; **an empty due date gets no warning** | read as 26 July |
| `07-26-2024`, `26-07-2024` | not read; an empty due date gets a warning | read as 26 July |
| `07-04-2024` | not read; an empty due date gets a warning | read like `07/04/2024`: in the document's own order, otherwise as 7 April with the warning `date_order_unknown` |
| `2024.07.26` | not read, no warning | still not read, but an empty due date or end date gets the warning |
| `07/26/24` | read only in contract periods; an empty due date gets a warning | unchanged |

A required date that isn't read already sends the document to review. Only the optional dates, `due_date` and `end_date`, can stay empty unnoticed.

### How often it matters

Counted in the training splits of the third-party data (2,168 documents) and in synthetic validation (600). No test split was read.

| Format | Documents |
|---|---|
| `2024/07/26` | 0 |
| `2024.07.26` | 2 |
| `07-26-2024`, `26-07-2024` or `07-04-2024` | at most 8 |

Two of the labelled dates that the rules miss are in documents with such a format. **The benefit on this data is therefore close to zero and can't be measured.** The reason to do it is that a missing due date goes unnoticed, and that the change is small.

### The rules

- `ml/extraction/parsers.py`: year first with slashes, and day, month and four-digit year with dashes. With the year first, the month always comes second: `2024/26/07` stays unread.
- `ml/extraction/extractor.py`: dates with dashes count as evidence of the document's date order, as those with slashes do.
- `ml/extraction/missed.py`: year first with dots counts as a date, for the warning only. It can also be a version number, so it isn't read.
- **The main risk is a number that only looks like a date**, such as part of a phone, invoice or contract number (`INV-12-05-2024`). A date must not touch another digit, or a letter and a hyphen.

**Passes if**

1. Tests cover every row of the table above, date ranges, and numbers that only look like dates.
2. On the training splits and synthetic validation, no value that was right becomes wrong or is lost, and no new wrong value is without a warning. Every changed value on the training splits is looked at.
3. The unnecessary reviews on synthetic validation don't increase ([report](review-load-1.1.6.md)).

If 2 fails for dates with dashes, only the year-first format and the warnings are kept.

### Result (2026-12-14)

**Passes**, so dates with dashes are kept.

1. The tests cover every row of the table, ranges in both formats, and ten look-alikes. `INV-12-05-2024` isn't read. After a due date's label it still gives the warning, as before.
2. Of 15,563 fields on the training splits and synthetic validation, **no value and no warning changed**. So there is no measured gain either, as expected above.
3. The review load on synthetic validation is the same in every count.

A mistake in this part was found while testing part B and fixed the same day: `2024/07/2O`, where the text recognition read a letter for the last digit, became 2 July without a warning. Such a date isn't read now.

## Part B: sick-leave dates one at a time

The rule takes `from … to …` as a pair, so one misread character loses both dates. In synthetic validation, 11 of 85 medical certificates have neither date. In 8 of the 11, one of the two is readable. In the other 3 both are, and the words around them are misread (`Pcriod of incapacity`). (Corrected when building: the plan first said 6 and 5. In two certificates a date and the word `from` are both misread.)

- Each date is read on its own when the other can't be. The unread one stays empty. Both are required, so the document still goes to review, and the reviewer has one date less to type.
- A single date is only taken beside the wording of a sick-leave period, never from a `from` or `to` elsewhere on the page.

**Passes if**, on synthetic validation and the medical forms' training split, at least 5 of the 6 single dates are found, no date is put in the wrong field, and no value that was right changes.

### Result (2026-12-14)

**Passes.** All 20 changed values were empty before and are right now. Nothing else changed.

| Documents | Before | Now |
|---|---|---|
| Synthetic validation, one date readable | 0 of 8 found | 8 of 8 |
| Synthetic validation, both readable | 0 of 3 pairs found | 3 of 3 |
| FMLA forms (training split), only the start date readable | 0 of 6 found | 6 of 6 |

- The wording of a sick-leave period is also recognised with common misreadings (`Pcriod`, `frorn`, missing spaces). A readable pair always goes before a single date.
- A date isn't taken when it touches another letter or digit, when the wording is in an earlier sentence, or when it follows a second `to`, `until` or `and`.
- Unnecessary reviews on synthetic validation stay the same, and 14 fewer required values are missing.
- **Its limit:** the rule was written after looking at these same certificates, and the misreadings in the synthetic ones are simulated. The numbers show that it works, not how often it helps on real scans.

## Part C: dates in boxes and a name on US forms

On the training splits, the rules find none of these values:

| Form | Field | Missing | Digits or name present in the recognised text |
|---|---|---|---|
| CMS-484 | `issue_date` | 40 of 40 | 40 |
| CMS-847 | `issue_date` | 40 of 40 | at least 38 |
| VA 21-2680 | `issue_date` | 40 of 40 | 40 |
| SBA-5C | `application_date` | 40 of 40 | 40 |
| CMS-40B | `application_date` | 40 of 40 | at least 21 |
| W-7 | `applicant_name` | 40 of 40 | 34 |

The dates are split up, for example `03 /21 _ / 2023`. A date in separate parts is only read directly after its label, and only month first, because these forms print that order.

- **Each form's label must lead to the right date.** VA 21-2680 has `DATE SIGNED` twice, for the veteran and for the examiner, and CMS-40B has one for the applicant and one for a witness.
- **Passes if**, for each form, at least 80% of the values present in the text are right, and at most 1 of 40 is wrong without a warning. No other value on any form gets worse. A form that fails is left out.
- All six are required fields, so these documents go to review today. The gain is less typing, not fewer reviews.
- **What it doesn't show:** whether this helps on other forms. Earlier rules for US forms barely transferred to unseen ones.

### Result (2026-12-14)

**The dates on all five forms pass. The name on the W-7 fails** and is left out. Measured on the 40 training documents of each form:

| Form | Field | Readable in the text | Right | Wrong without a warning |
|---|---|---|---|---|
| CMS-484 | `issue_date` | 40 | 40 | 0 |
| CMS-847 | `issue_date` | 40 | 40 | 0 |
| VA 21-2680 | `issue_date` | 40 | 40 | 0 |
| SBA-5C | `application_date` | 40 | 40 | 0 |
| CMS-40B | `application_date` | 21 | 21 | 0 |
| W-7 | `applicant_name` | 34 | 32 | **7** |

No other value changed on any form or in synthetic validation.

- **W-7:** the text recognition turns `Ström` into `Strom` in four names and splits three others (`Sj oberg`). No warning catches that, and the limit was 1 of 40. The other 32 names would save typing, so a rule that always warns could be worth it. That is a new decision, not part of this plan.
- **CMS-40B:** in 19 documents a digit is misread (`|o5)`, `oe`). Such a date stays empty.
- A date is read only with the form's own label, and only when all three parts are digits. `25 - 04 — 2026` is never turned into day first. The physician's date on the two CMS certificates also needs the sentence printed under it, because the label alone doesn't say the order.
- **SBA-5C** has one line for two signers. If only the joint applicant had dated the form, that date would be taken for the applicant's. No training document shows this.
- **Not measured:** how often the warning for a low word confidence appears on these dates. The marks between the boxes count as words, and the training text has no word confidences.

## The release

The new extractor is `rules-1.9.0`. It needs a new model version (1.1.7). The classifier doesn't change. The third-party test splits aren't measured for this: CUAD's and FATURA's were already used for 1.1.6, and the rules of part C are made for single forms, so the test forms would say nothing about them.

Documents that were processed earlier keep their values until they are reprocessed.

**The experiment on new layouts** ([step 4](unnecessary-reviews.md#step-4-how-many-examples-a-new-layout-needs-experiment-done-2026-12-14)) ran at the same time. It concerns the document type, not the values, and isn't part of this release. It suggests no other way to train.

### Result (2026-12-14)

1.1.7 **passes every quality gate** ([report](document-classifier-1.1.7.md)). No probability of the classifier differs from 1.1.6's on synthetic validation, and both thresholds are the same.

- **Extraction on the synthetic test split:** micro-F1 0.9657 (1.1.6: 0.9651). Four sick-leave dates more are found, all right. Nothing else changed.
- **Reviews on synthetic validation** ([report](review-load-1.1.7.md)): 215 of 600 documents are flagged (217 before). On 123 of them nothing is wrong, as before.
- **One document more has an error and no flag (31, before 30).** The error isn't new: the simulated OCR noise turned the patient's name `Linnea` into `Linnca`. The document went to review only because both sick-leave dates were missing, and now they are read. Misread names get no warning ([not planned](#not-planned)).
- **Known and unseen layouts on the test split:** of the 225 documents flagged because of their type, all have a layout the model never saw. None of the 575 with a known layout is flagged.

## After 1.1.7: contracts that are "valid from"

Found on 2026-12-14: 17 of the 87 required fields missing on synthetic validation are the start date on clean contracts. In the training split, one layout causes all such cases. It writes `Valid from 23/06/2024 until 23/06/2026.`, and the rules read only the end date. They miss the start date in all 100 training contracts with this layout, 72 of them clean.

**The change:** `valid from` followed by a date gives the contract's start date. The labels read so far (`start date`, `effective from` and others) go first.

**Passes if**, set before the change:

1. In the training split, the start date is right on all 72 clean contracts with this layout, and no start date is wrong without a warning.
2. On the training splits of CUAD and VRDU and on synthetic training and validation, no value that was right changes, and no new wrong value is without a warning.
3. On synthetic validation, unnecessary reviews don't increase.

### Result (2026-12-14)

**The rule works, but criterion 3 fails as it was written.** It is built as `rules-1.10.0`, released as model 1.1.8 ([below](#release-as-118-2026-12-15)).

- **Changed during the check:** the first version, `valid from` and a date, broke criterion 2. On one CUAD training contract it took the date of an attached quality document. The rule now needs both dates, `valid from … until …`, with the two dates in that order. The numbers below are for this version.
- **Criterion 1 passes:** all 72 clean training contracts are right, and 20 of the 28 with simulated OCR noise. None is wrong.
- **Criterion 2 passes:** 92 start dates more in synthetic training and 17 in synthetic validation, all right. No other value changed, and nothing changed on CUAD's 408 and VRDU's 78 training contracts.
- **Criterion 3 fails:** documents flagged although nothing is wrong go from 123 to 127. The criterion was badly chosen: those four were in review before too, for the missing start date **and** an unclear date order. Now only the date order is left. No document is newly flagged.

| Synthetic validation, 600 documents | 1.1.7 | With this rule |
|---|---|---|
| Flagged for review | 215 | 202 |
| of those, nothing wrong | 123 | 127 |
| Error and no flag | 31 | 31 |
| Missing required fields | 87 | 70 |

- **Its limit:** the wording comes from one synthetic layout, which is also in the validation documents. No contract in CUAD's or VRDU's training splits uses it, so this says nothing about real contracts.

### Release as 1.1.8 (2026-12-15)

`rules-1.10.0` holds this rule and the [warning for names a second reading reads differently](approved-documents-and-names.md#result-of-step-2-2026-12-15-built-and-the-checks-pass). 1.1.8 **passes every quality gate** ([report](document-classifier-1.1.8.md)). The classifier and both thresholds are 1.1.7's.

- **Reviews on synthetic validation** ([report](review-load-1.1.8.md)): the numbers measured for the rule above. 202 of 600 documents are flagged (215 before), on 127 of them nothing is wrong (123), 31 have an error and no flag (31), and 70 required fields are missing (87). The name warning changes nothing here, because synthetic documents have no page images.
- **The synthetic test split gives exactly 1.1.7's numbers.** That follows from the code, not from looking at the test documents: the layout with `Valid from … until …` came with template set v2, and the test split uses only v1's layouts.
- **No third-party test split was measured,** as for 1.1.7. The name warning was checked on the US forms' training splits only.

## Not planned

- **Short years in more places** (`07/26/24`). Two digits at the end are too often something else. The warning already covers an empty due date.
- **A month-first setting.** AURORA reads American dates correctly when the document shows the order, and asks otherwise.
- **Misread names.** On the forms' training splits, 77 names are wrong without a warning. A known cause is the text recognition, which often reads a capital `Ö` as `O`; rules can't fix that. Since `rules-1.10.0` a second reading of the page warns on most of them ([result](approved-documents-and-names.md#result-of-step-2-2026-12-15-built-and-the-checks-pass)).
