# Plan: learn from approved documents, and catch misread names

Status: planned on 2026-12-14. Part A is built and passes ([result](#result-2026-12-14)); step 1 of part B passes ([result](#result-of-step-1-2026-12-14)), and step 2 is built and passes ([result](#result-of-step-2-2026-12-15-built-and-the-checks-pass)), released as model 1.1.8 on 2026-12-15. Two independent parts. Each is built, checked and committed on its own.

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

### Result of step 1 (2026-12-14)

**Passes.** Reading the page again at the same size with Swedish only, instead of English and Swedish, shows most misread names. Enlarging doesn't help. Full counts: [second-reading.json](second-reading.json).

| Swedish only | First half (choice) | Second half (judged once) | Limit |
|---|---|---|---|
| Wrong names that get a warning | 14 of 15 | **56 of 62 (90.3%)** | at least 50% |
| of those, only an accent wrong | 11 of 11 | 55 of 61 | |
| Right names that get a warning | 2 of 329 | **1 of 584 (0.2%)** | at most 5% |
| Wrong names that the second reading has right | 14 of 15 | 48 of 62 | |

The other variants on the first half:

| Variant | Right names warned | Wrong names caught |
|---|---|---|
| 2 times as large, both languages | 71 of 329 | 5 of 15 |
| 3 times as large, both languages | 72 of 329 | 4 of 15 |
| 2 times as large, Swedish only | 41 of 329 | 13 of 15 |
| 3 times as large, Swedish only | 40 of 329 | 14 of 15 |

- **The comparison was corrected after the first half was seen, and before the second was.** It also took the printed label above a name whose parts are on different lines. The control, the same reading compared with itself, differed on 40 of 329 right names, all on one form. As first written, no variant was within the limit, and part B would have stopped. The correction doesn't depend on the variant, and the limits are unchanged.
- **The control isn't perfect:** on the second half it differs on 1 of the 62 wrong names, so one of the 56 may come from the comparison. Without it the share is 88.7%.
- **Time:** a median of 3.8 seconds per page, after 2.8 for the first reading (five pages at a time on the development machine). So the OCR time is more than doubled.
- **Nearly all of it is `Ö` read as `O`.** There are only 5 names wrong in another way (4 of them caught), too few to say anything about other misreadings.
- **The names are invented and largely Swedish, and the forms are filled by a program.** On real scans, and on names from other languages, both numbers can be worse.

### Before step 2: could Swedish only replace today's reading?

If it could, no second reading would be needed. Written down on 2026-12-14, before any page was read for it.

**What is read** with Swedish only, by the production OCR, and compared with today's reading:

| Documents | Number |
|---|---|
| US application and medical forms, training splits | 360 and 400 |
| FATURA, training sample (English invoices) | 800 |
| VRDU, training split (US broadcasters; only its 49 scanned pages can change) | 300 |
| Synthetic pages with known text, rendered clean, good, fair and poor | 150 documents |

**It replaces today's reading only if all four hold:**

1. **Names** on the US forms: the wrong ones without a warning fall by at least half, and no fewer are right.
2. **Other fields**, in each data set: at most 1% fewer are right, and the wrong ones without a warning rise by at most 0.5% of the documents. A value where nothing is annotated counts as wrong.
3. **Document type**, in each data set, with model 1.1.7: accuracy falls by at most 1 percentage point, and no more documents are accepted automatically with the wrong type.
4. **Known text**, in each condition: at most 0.1 percentage points more characters are wrong, and at most 0.5 points fewer words without a Swedish letter are found.

Otherwise production keeps both languages, and step 2 stays the way to catch misread names.

- **The comparison favours today's reading.** The extraction rules were developed on these same documents, read with both languages.
- **What is known already:** step 1 read the pages with names on the US forms with Swedish only. Criterion 1 is therefore likely to hold. The others are open.
- No test split is read. The stored readings are from before a later change to the OCR, so a sample is read again with both languages first. Where it differs, that data set is read again completely. (Done: the text is the same on 38 forms and 40 invoices, and differs on 6 of 20 scanned VRDU documents, which the OCR now turns upright. VRDU is read again with both.)

#### Result (2026-12-15)

**Swedish only can't replace today's reading.** It breaks criteria 2 and 4 and keeps 1 and 3. Full counts: [ocr-language.json](ocr-language.json).

| Training documents | Both languages | Swedish only |
|---|---|---|
| US forms, names right | 953 of 1,160 | 965 |
| US forms, names wrong without a warning | 77 | **7** |
| FATURA, invoice numbers right | 680 of 720 | **438** |
| FATURA, other fields right | 3,353 | 3,057 |
| FATURA, wrong without a warning | 138 | 170 |
| Type right, US forms, FATURA, VRDU | 426, 799, 95 | 426, 798, 95 |

On the synthetic pages, Swedish only reads nearly every word with `å`, `ä` or `ö` (97 to 100% against 10 to 22% on clean, good and fair pages). But on fair and poor pages it finds fewer of the other words (93.7% against 94.6%, and 80.9% against 82.6%), and more characters are wrong (1.46% against 1.35%, and 5.90% against 5.67%).

- **English invoice numbers are what Swedish only reads worst.** Of 720, 242 fewer are right, and 10 more are wrong without a warning.
- On VRDU only 49 pages are scanned, and nothing changes beyond a few values.
- With both languages, Tesseract reads only 10 to 22% of the words with a Swedish letter right on clean and good synthetic pages. That is about what [ADR 0004](../adr/0004-ocr-engine.md) measured on 60 documents (11.5 to 23%), and it is why a second reading finds so much.

So step 2 is the way to catch misread names.

### Step 2: the warning on the review screen (planned 2026-12-15)

A scanned page is read a second time with Swedish only. Where a name reads differently, the name gets a warning that shows the second reading. The value itself isn't replaced, because the second reading is often wrong in other ways ([result](#result-2026-12-15)).

**Two decisions for the project owner**, with a recommendation. Both were decided as recommended on 2026-12-15 ("build step 2"):

| Question | Recommended | Why |
|---|---|---|
| On by default? | **Yes** (`AURORA_OCR_SECOND_LANGUAGE=swe`; empty turns it off) | Misread Swedish names are approved unnoticed today. The cost is time, not reviews: 1 in 500 right names warned |
| Which fields? | **Names of people only** (applicant, patient, physician) | Only these were measured. Company names and other fields stay as they are |

#### 2a. The OCR worker reads scanned pages twice

- **Only pages that the OCR reads** (scans and photos). PDFs with their own text aren't read again.
- **The same image as the kept reading:** turned and enlarged the same way. `Reading` records the enlargement as it records the turn, so the second reading doesn't choose again.
- **The OCR artifact keeps the second reading's words and their places** for each such page. The comparison happens later, where the names are known.
- **If the second reading fails or runs out of time, the page keeps its first reading**, and the artifact records the failure. The document isn't failed or delayed further, and its names get no warning, as today. A counter in the metrics shows how often it happens.
- The engine name records it: `pdfium-text-layer+tesseract 5.5.0 (eng+swe, second reading swe)`.
- The OCR task's time limit (600 s for all pages) is checked against the measured time and raised if needed.

#### 2b. The extractor warns, and the review screen shows it

- **The comparison of step 1 moves into the product unchanged:** the place of the name's words, the slack of a quarter of their height, and what counts as a difference. It moves from `ml/evaluation/second_reading.py` to `ml/extraction`, and the experiment uses it from there.
- A name whose place reads differently gets the hint `ocr_readings_differ`. The field also carries the second reading's text (`second_reading`, optional in `FieldOutput`).
- The reason on the review screen names it: "A second reading of the page has 'Öberg'. Check the name against the page."
- Like any extraction hint, it sends the document to review ([ADR 0007](../adr/0007-human-review-and-confidence-routing.md)).
- Results from before this change have no second reading, and get no warning.
- **The extractor changes,** so it is part of `rules-1.10.0`, together with the [start date rule](date-formats.md#after-117-contracts-that-are-valid-from), and needs a new model version (1.1.8).

#### 2c. Checks

**Passes if:**

1. Tests cover each rule above. An integration test sends a scanned image through the OCR and inference workers: a name read differently gets the warning, and a PDF with its own text isn't read twice. A failure test makes the second reading time out: the document is processed as today.
2. **The product gives what the experiment measured.** On the US forms' training splits, read through the OCR function and the extractor, at least 85% of the wrong names without another warning get it, and at most 1% of the right names do. These forms were used in step 1, so this checks the code, not how well it works.
3. **Time:** measured per scanned page in the worker's image. If the second reading takes more than 1.5 times as long as the first, it is reported before going on.
4. On synthetic validation, which has no images, the review load doesn't change.

**Not done:** no test split is read, nothing is downloaded, and no service is added.

#### 2d. The release

Model 1.1.8 with `rules-1.10.0`, as [before](date-formats.md#the-release): its gates, its report, and the review load. The deployment is updated only when the project owner asks.

### Result of step 2 (2026-12-15): built, and the checks pass

On the US forms' training splits, all 4,080 pages were read twice in the worker's image (`scripts/check_second_reading.py`; [numbers](second-reading-warning.json)):

| Check | Limit | Measured |
|---|---|---|
| Wrong names without another warning that get it | at least 85% | **70 of 77 (90.9%)** |
| Right names that get it | at most 1% | **3 of 953 (0.3%)**; 2 of them had no other warning |
| Time of the second reading against the first | at most 1.5 times | **1.36 times** (median 4.83 s against 3.39 s per page, five pages at a time) |
| Second readings that failed | | 0 of 4,080 |

- **The code gives what the experiment measured.** The wrong names are step 1's 70 of 77, both halves together. Step 1 counted 913 right names and this check 953, because they are selected differently; both warn on 3.
- **The OCR task's time limit stays at 600 s.** A scan has at most 30 pages, and both readings take about 8.2 s per page, so about 250 s.
- **The review load on synthetic validation can't change:** its documents have no images, so the extractor gets no second reading, which a unit test checks. The release measures it again (`make review-load` for 1.1.8).

**Changed while building, before any check was judged:**

- **The reason's wording** follows the other reasons: `A second reading of the page has "Tomas Öberg" here; check the name against the page`. When the second reading has nothing at that place, the reason says so.
- **Found by reviewing the code:** a scan with a text layer that looks turned is read by the OCR to check the layer. That reading did the second reading too, which was thrown away when the layer was kept. Now the second reading is only made when the reading replaces the layer.
- **An alert, `AuroraSecondReadingsFailing`.** A wrong `AURORA_OCR_SECOND_LANGUAGE` fails every second reading without stopping any document, so without an alert nobody would notice that the warnings had stopped.

### Limits

- The forms are filled by a program and contain no handwriting. Real scans will behave differently.
- The simulated errors in the synthetic text documents, such as `Linnca` for `Linnea`, can't be tested this way, because there is no image to read again.

## For both parts

- No test split is read, neither synthetic nor third-party.
- Nothing is downloaded.
- Each part updates the to-do list and the affected decision records ([ADR 0004](../adr/0004-ocr-engine.md) and [ADR 0007](../adr/0007-human-review-and-confidence-routing.md) for B, [ADR 0006](../adr/0006-model-registry-and-reproducible-evaluation.md) for A).

## Order

A first, because it is small and certain to be useful. Then step 1 of B, whose result decides about step 2.
