# Plan: learn from approved documents, and catch misread names

Status: planned on 2026-12-14. Part A is built and passes ([result](#result-2026-12-14)); part B hasn't started. Two independent parts. Each is built, checked and committed on its own.

| Part | What | Why |
|---|---|---|
| A | Train on approved documents without storing names, and measure whether it helped | About 20 approved documents teach a synthetic layout ([measurement](unnecessary-reviews.md#step-4-how-many-examples-a-new-layout-needs-experiment-done-2026-12-14)), but the training wasn't safe for real documents |
| B | Warn when a name was probably misread | 77 wrong names on the US training forms have no warning |

## Part A: learn from approved documents

### The problem

`train_classifier --feedback` adds approved documents to the training data. Two things are missing:

- **Names can end up in the model.** The classifier stores words and word pairs from its training texts, readable by anyone who opens the model file. A filter keeps names from third-party data out (`ml/classification/vocabulary.py`), but approved documents don't go through it.
- **Nothing shows whether it helped.** The quality gates use only synthetic documents.

### What changes

1. **The name filter covers approved documents.** In addition, their approved name fields (patient, physician, applicant, supplier, contract parties, sender) are excluded: the whole name, and each of its words that isn't an ordinary word of the synthetic training text.
2. **The training report gets a section on approved documents.** They are split into five groups, and each group is judged by a model trained without it. The report compares this with a model trained on no approved documents, per document type: how many go to review because of their type, and how many wrong types would be accepted. The released model still trains on all of them.
3. **The report holds counts only**, no text, names or file names.

### Checks

- A test trains on invented documents with invented names and finds none of them in the stored words.
- The layout experiment is repeated with the filter on. With 20 documents, at most 15% may go to review (8.5% without the filter).
- Without `--feedback`, the model stays exactly the same, so no new model version is needed.

### Limits

- The classifier also stores pieces of 3 to 5 letters. They can contain parts of names, or a whole short one, and the filter doesn't cover them. A model trained on real documents must therefore still be treated as confidential.
- AURORA doesn't recognise layouts, so the report is per document type.
- Copies of nearly the same document in two groups make the result look better than it is.
- It can only be tried on synthetic documents here.

### Result (2026-12-14)

**It passes.** The layout experiment, repeated with the filter ([every number](new-layouts-name-filter.json)):

| Documents of the layout in training | Flagged because of the type, without the filter | With the filter |
|---|---|---|
| 0 | 99.6% | 99.6% |
| 5 | 63.3% | 63.4% |
| 20 | 8.5% | **9.5%** (at most 15% allowed) |
| 50 | 3.1% | 4.2% |

- No wrong type was accepted in any run.
- The filter costs most on the layout that was already the hardest: the letter `letter_b` goes from 60% to 65% with 20 documents, and from 23% to 32% with 50.
- In the test with invented documents, no word of an approved name is among the model's words, although the documents also write the names in lower case.
- Without approved documents, the rebuilt 1.1.7 matches its published report, and the filter for CUAD and FATURA excludes exactly the same terms as before.

**Added while building:**

- `scripts/build_model_release.py` refuses to pack a model trained on approved documents.
- The export command had no test. One now checks that the training can read its file, that only approved documents are in it, and that the corrected name is the one kept out.
- `--feedback` can't be combined with `--threshold-on left-out-layouts`, an option no released model uses, because the report would select its thresholds differently from the model.

## Part B: catch misread names

### The problem

Counted on the training splits of the filled US forms, read by the production OCR, with the rules of 1.1.7:

| Names without a warning | Number |
|---|---|
| right | 913 |
| wrong only in an accent, mostly `Ö` read as `O` | 72 |
| wrong in another way | 5 |

The OCR's confidence doesn't show these errors.

### Step 1: an experiment, without changing the product

Read the same pages a second time, enlarged, and compare the names. Variants: two and three times the size, and Swedish only instead of English and Swedish. Everything needed is already installed.

The variant is chosen on half of the training forms and judged once on the other half. Forms are kept whole, so no form is in both halves.

**It passes if** a warning on every difference catches at least half of the wrong names and hits at most 5% of the right ones. Otherwise part B stops here.

**It may well fail:** the same OCR engine can make the same mistake twice. The alternative would be a second engine such as PaddleOCR. That is a separate decision and a download that needs approval.

### Step 2: only if step 1 passes

- The OCR worker does the second reading of scanned pages and stores which words differ. The worker that finds the names has no OCR, so the whole page is read again, not only the area around a name. No new service is needed.
- A name with such a word gets a warning that shows both readings. The value itself isn't replaced.
- PDFs with their own text aren't read a second time.
- It costs time: up to about twice the OCR time per scanned page. Step 1 measures it.
- It needs a new model version only if the extractor changes; otherwise it is an ordinary update.

### Limits

- The forms are filled by a program and contain no handwriting. Real scans will behave differently.
- The simulated errors in the synthetic text documents, such as `Linnca` for `Linnea`, can't be tested this way, because there is no image to read again.

## For both parts

- No test split is read, neither synthetic nor third-party.
- Nothing is downloaded.
- Each part updates the to-do list and the affected decision records ([ADR 0004](../adr/0004-ocr-engine.md) and [ADR 0007](../adr/0007-human-review-and-confidence-routing.md) for B, [ADR 0006](../adr/0006-model-registry-and-reproducible-evaluation.md) for A).

## Order

A first, because it is small and certain to be useful. Then step 1 of B, whose result decides about step 2.
