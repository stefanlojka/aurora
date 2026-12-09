# Evaluation evidence

Every number in this directory was **measured** by the training pipeline (`ml/training/train_classifier.py`) and exported unchanged with `scripts/export_evaluation.py`. CI retrains the release configuration (1.1.0) and fails if any documented value differs from the re-measured one (`scripts/check_evaluation.py`; tolerance 0.005; timings excluded). The 1.0.0 report is kept exactly as released: it used extractor `rules-1.1.0`, which the current code no longer contains, so it is not re-checked.

| File | Content |
|---|---|
| `document-classifier-<v>.md` | Human-readable report: classification, calibration, thresholds, routing, slices, confusions, extraction |
| `document-classifier-<v>.json` | Model package metadata (dataset manifest with split hashes, thresholds, gate results, environment) and the full evaluation |
| `external-cuad.md` / `.json` | The production model and its extractor on CUAD's 102 test contracts (third-party, CC BY 4.0): classification, routing, extraction of the fields that can be scored, and what could not be scored ([ADR 0011](../adr/0011-external-data-sources.md)) |
| `ocr-tesseract.md` / `.json` | OCR accuracy (character and word error rate) on rendered, degraded synthetic pages: scan-quality presets, configuration comparison, one-factor sweeps, confidence versus errors, and the effect on field extraction |

Reproduce:

```bash
python -m ml.training.train_classifier --version 0.9.0 --template-set v1 --out artifacts/models
python -m ml.training.train_classifier --version 1.1.0 --template-set v2 --out artifacts/models
python scripts/export_evaluation.py artifacts/models/document-classifier/1.1.0   # writes here
make ocr-eval                                                                    # OCR report; needs the tesseract binary, about 10 minutes
make fetch-data external-eval                                                    # CUAD report; downloads 18 MB once, under a minute
```

The OCR report is deterministic for a given Tesseract and Pillow version (both are recorded in it), but it is not checked in CI, which would need an exact version match. Its regression tests run in CI instead (`tests/ml/test_ocr_eval.py`).

## Third-party data (contracts)

[ADR 0011](../adr/0011-external-data-sources.md) adds licensed third-party data. The first source is [CUAD](https://www.atticusprojectai.org/cuad) (Hendrycks et al., NeurIPS 2021; CC BY 4.0): commercial contracts filed with the SEC. It is downloaded by checksum into the git-ignored `data/external/`, never committed. Its own test split (102 contracts) is used, and only for measurement.

Results for the production model 1.1.0, trained on synthetic data only ([full report](external-cuad.md)). Its classifier is the same as 1.0.0's; only the extractor differs:

| | CUAD test (102 contracts) | Synthetic test |
|---|---|---|
| Contracts classified as contracts | 97.1% (95% CI 93.1–100%) | 100% |
| Auto-accepted at the 0.971 threshold | 0 (median confidence 0.879) | 71.9% of all documents |
| `start_date` recall / precision | 12.1% / 100% (33 scorable) | F1 0.9561 |
| `party_a` correct / wrong and unflagged | 75 / 8 of 102 (1.0.0: 38 / 45) | F1 0.9664 |
| `party_b` correct / wrong and unflagged | 53 / 5 of 102 (1.0.0: 6 / 59) | F1 0.958 |

The synthetic numbers do not carry over to real contracts. Classification holds up but loses all its confidence. Dates are rarely found. The first measurement (1.0.0, extractor `rules-1.1.0`) found mostly wrong party names with high confidence, which are shown to a reviewer without a flag. Extractor `rules-1.2.0`, released in 1.1.0, reads parties from the preamble only (see [Extraction](#extraction)). It was developed on CUAD's 408 training contracts and measured once on the test split, with the result above. `end_date`, `contract_number` and `contract_value` cannot be scored on CUAD (its annotations are clauses, not values; the report lists every exclusion).

## Data: synthetic, and what that means

The training data is synthetic. Third-party data is used for measurement only so far (see above), and there is no personal or medical data in the project (CLAUDE.md). The deterministic generator `ml/datasets/synthetic.py` produces five document types:

- invoice
- contract
- application
- medical certificate
- correspondence

It also produces *confusers*: documents that mention another type's vocabulary.

Each document type has several layouts. Some layouts are **held out**: they appear only in the test split, to measure generalization to unseen layouts. Roughly a quarter of the documents get simulated OCR noise.

| Split | n | Purpose |
|---|---|---|
| train | 1800 | fit |
| validation | 600 | calibration, threshold selection |
| test | 800 | all reported metrics (incl. 225 held-out-layout docs) |

Dataset versions are content-addressed (`synthetic-<generator>-s<seed>-<hash>`), and each split's SHA-256 is recorded in the model metadata.

**Caveat:** synthetic text is far more regular than real scans and correspondence, so these numbers are an upper bound for this method. They demonstrate the *evaluation process* (held-out layouts, OCR-noise slices, calibration, threshold selection on validation, quality gates). They do not predict production accuracy.

## Model versions

| | 0.9.0 | 1.0.0 (retired) | 1.1.0 (production) |
|---|---|---|---|
| Dataset | `synthetic-1.0.0-s42-427924f561` (template set v1) | `synthetic-1.1.0-s42-ac3c4a39eb` (template set v2) | same as 1.0.0 |
| Extractor | `rules-1.2.0` | `rules-1.1.0` | `rules-1.2.0` |
| Quality gates | **failed** (`test_min_class_recall`) | passed | passed |
| Macro-F1 / accuracy | 0.9511 / 0.9587 | 1.0 / 1.0 | 1.0 / 1.0 |
| Min. class recall | 0.7311 (contract) | 1.0 | 1.0 |
| Held-out-layout accuracy | 0.8533 | 1.0 (optimistic, see below) | 1.0 (optimistic) |
| ECE (calibrated / uncalibrated) | 0.0629 / 0.0908 | 0.0671 / 0.1228 | 0.0671 / 0.1228 |
| Overconfidence error | 0.0112 | 0.0 | 0.0 |
| Review rate at threshold | 0.2812 | 0.2812 | 0.2812 |
| Field threshold | 0.475 | 0.539 | 0.475 |
| Extraction micro-F1 (true type / end-to-end) | 0.9646 / 0.9443 | 0.9486 / 0.9486 | 0.9646 / 0.9646 |
| Classifier p50 latency | ~1.3 ms per document (machine dependent) | ~1.4 ms | ~1.2 ms |

All three share the same algorithm: TF-IDF (word 1–2-grams + character 3–5-grams), then logistic regression, then sigmoid calibration on the validation split.

- 0.9.0 and 1.0.0 differ only in their training layouts. 0.9.0 is retrained by the bootstrap with the current extractor, so its report shows `rules-1.2.0`.
- 1.0.0 and 1.1.0 have the same classifier configuration and data, so every classification number is identical. They differ in the extractor, and therefore in the field threshold, which is re-selected on validation for the extractor it will run with.
- 1.0.0 can't be reproduced from the current code. [Its report](document-classifier-1.0.0.md) is kept as released, as the record of what ran in production.

## How 1.0.0 came about: read this before quoting its numbers

Everything in this section applies to 1.1.0 as well, which has the same classifier.

1. **0.9.0 failed a gate.** Its training data had one contract layout, so it recalled only 73% of contracts. Most misses were the held-out memorandum-of-understanding layout. The gate `min_class_recall ≥ 0.8` blocked promotion, and the model registry refuses to promote it. 0.9.0 is kept in the registry as evidence that the gates work.
2. **Fix: more diverse training layouts** (template set v2 adds a framework-agreement contract layout and an e-service application layout). The test split is identical for v1 and v2; test-only layouts are never used for training.
3. **Bias disclosure.** The v2 layouts were designed *after* looking at 0.9.0's failures. 1.0.0's held-out-layout score of 1.0 is therefore **optimistically biased**: the held-out layouts are no longer independent of the development decisions. An unbiased estimate needs fresh held-out layouts that nobody looked at, which is the next evaluation step.
4. **Calibration gate changed after measurement.** The original gate was ECE ≤ 0.06. 1.0.0 has ECE 0.0671, and *all* of it is underconfidence: overconfidence error is 0.0. The gate now has two parts: overconfidence error ≤ 0.03 (strict) and ECE ≤ 0.1 (loose). The reasoning:
   - Overconfidence lets wrong predictions bypass review, which is a safety risk.
   - Underconfidence only sends correct predictions to review, which costs reviewer time.

   The change was made after seeing the number. It is recorded here and in `ml/training/quality_gates.json` so that a reader can judge it.

## Extraction

The extractor is rule-based (`ml/extraction`). Each field has anchored patterns with a strength, plus parsers that normalize dates, amounts, IBANs and names. Every value keeps its page, character span and word bounding boxes. Field confidence is pattern strength × parse quality × OCR confidence × agreement between candidates.

| Field F1 (1.1.0, test) | All docs (end-to-end) | Held-out layouts | OCR-noise slice |
|---|---|---|---|
| micro | 0.9646 | 0.9578 | 0.8539 |
| total_amount | 0.977 | 0.9624 | 0.9091 |
| iban | 0.9545 | 0.9559 | 0.825 |
| party_a / party_b | 0.9664 / 0.958 | 0.9688 / 0.9375 | 0.8667 / 0.8333 |
| sender (correspondence) | 0.9176 | 0.9434 | 0.6739 |
| contract_value / due_date / reference_number | 1.0 / 0.9736 / 0.9402 | **0.0 / 0.0 / 0.0** | 1.0 / 0.88 / 0.7368 |

**Known weaknesses (measured):**

- On held-out layouts the rules find **nothing** for `contract_value`, `due_date` and `reference_number`, because those layouts phrase them differently. When a field is required, routing flags it as `field_missing` and a reviewer fills it in. The failure is visible rather than silent, but it is a real generalization limit of hand-written rules. That is the main argument for a learned or layout-aware extractor later ([ADR 0005](../adr/0005-classification-and-extraction-baselines.md)).
- `sender` is the weakest field shown. All 16 of its remaining test errors are on OCR-noisy pages.
- OCR noise costs about 11 F1 points.

**Defects found by testing and fixed (before/after, end-to-end micro-F1 of the release configuration):**

| Fix | Before → after |
|---|---|
| IBAN pattern crossed line breaks and lost its word boundary | IBAN F1 0.0128 → 0.9545 |
| Amount pattern matched `516` inside `51686.00` | total_amount F1 0.7474 → 0.977, contract_value 0.6923 → 1.0; micro-F1 0.9296 → 0.947 |
| Contract party names wrapped onto the next line were cut to the first word, with high confidence | party_a F1 0.7679 → 0.8089, micro-F1 0.947 → 0.9486 |
| Name cleaning dropped the closing bracket of names such as "Regional Social Insurance Office (Demo)" | part of the next row's change; `sender` F1 0.6813 → 0.9176 |
| `rules-1.2.0` (released as model 1.1.0): parties matched "between X and Y" anywhere, so real contracts returned boilerplate fragments ("the parties with respect to …") with high confidence. Parties now come from the preamble only, from `Party A:` labels or after an agreement word ("This Agreement is made by and between …"). A name ends where its description starts (", a Delaware corporation", "(the …)", " of <address>"), and a value that doesn't look like a name is dropped, which routing flags as missing | party_a F1 0.8089 → 0.9664, party_b 0.9492 → 0.958, micro-F1 0.9486 → 0.9646; on CUAD test, wrong unflagged party values 45 → 8 and 59 → 5 |

The `rules-1.2.0` rules were developed on CUAD's training split and the synthetic validation split. CUAD's test split was measured once, afterwards. The wrapped-name defect was a *silent* error found by processing the sample documents end to end: a truncated name was accepted with confidence 0.88. Two changes followed:

- Rules that might truncate a value now attach an explicit `possibly_truncated` hint.
- Routing turns that hint into a review reason, whatever the learned field threshold is.

## Routing thresholds (selected on validation, reported on test)

| | Selection rule | 1.1.0 value | Test result |
|---|---|---|---|
| Classification | lowest threshold with ≥ 99% accuracy among accepted validation docs | 0.971 | coverage 71.9%, accepted accuracy 100%, **28.1% sent to review although all were correct** |
| Field | lowest threshold with ≥ 97% precision among accepted validation fields | 0.475 (1.0.0: 0.539) | 99.97% of predicted fields auto-accepted (1 of 3,796 flagged), accepted precision 98.1% |

The 28% classification review rate is the cost of the underconfident calibration described above. A reviewer confirms these documents with one click, but it is avoidable work. Recalibrating (for example temperature scaling or isotonic regression on a larger validation set), measured against the same gates, is the next improvement.

Field-level review also covers what thresholds can't: missing required fields, failed validation rules (date formats, date order such as due date after invoice date, positive amounts, IBAN checksum) and extractor hints.

## Not measured (so no claims are made)

- Anything on real invoices, medical certificates, applications or correspondence (CUAD covers contracts only; see [ADR 0011](../adr/0011-external-data-sources.md) for the planned sources).
- OCR accuracy on real scans, and any comparison between OCR engines. [`ocr-tesseract.md`](ocr-tesseract.md) measures one engine on synthetic, machine-rendered pages only.
- A transformer or layout-aware model comparison. The `transformer` optional dependency exists, but no experiment has been run.
- Throughput and latency of the full pipeline under load. The end-to-end demo processed 9 documents concurrently in about 2–3 s on a laptop. That is an observation, not a benchmark.
