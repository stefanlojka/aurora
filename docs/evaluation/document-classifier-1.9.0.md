# Evaluation report: document-classifier 1.9.0

* Algorithm: `receipt check, then tfidf(word1-2+char3-5) + logistic-regression + sigmoid-calibration`
* Extractor: `rules-1.25.0`
* Dataset: `synthetic-1.1.0-s42-ac3c4a39eb-receipts-bd7bba1966`
* Created: 2026-12-23T06:26:39.399710+00:00
* Environment: Python 3.14.11, scikit-learn 1.9.1

> All numbers below were measured by `ml/training/train_classifier.py` on a **synthetic** corpus (see `ml/datasets/synthetic.py`). They show that the pipeline, calibration and routing work as designed; they are **not** an estimate of accuracy on real documents.

## Dataset

| split | n | invoice | contract | application | medical_certificate | correspondence |
|---|---|---|---|---|---|---|
| train | 1800 | 523 | 277 | 373 | 219 | 408 |
| validation | 600 | 166 | 95 | 123 | 85 | 131 |
| test | 800 | 243 | 119 | 164 | 91 | 183 |

Test split: 225 documents use held-out templates never seen in training, 204 have simulated OCR noise, 124 are cross-class confusers. Leakage check: 0 identical texts across splits.

## Quality gates

| gate | op | required | actual | passed |
|---|---|---|---|---|
| test_macro_f1 | >= | 0.9 | 1.0 | yes |
| test_min_class_recall | >= | 0.8 | 1.0 | yes |
| test_overconfidence_error | <= | 0.03 | 0.0 | yes |
| test_ece | <= | 0.1 | 0.0671 | yes |
| test_accepted_accuracy_at_threshold | >= | 0.97 | 1.0 | yes |
| test_extraction_micro_f1 | >= | 0.8 | 0.9657 | yes |
| test_holdout_template_accuracy | >= | 0.8 | 1.0 | yes |
| left_out_layouts_auto_accepted_wrong | <= | 0 | 0 | yes |
| receipt_check_test_false_alarms | <= | 0 | 0 | yes |
| receipt_check_test_recall | >= | 0.8 | 0.7455 | **no** |
| receipt_check_left_out_layouts_false_alarms | <= | 0 | 0 | yes |

**Overall: FAILED**

### Synthetic training layouts left out in turn (training data only)

Each layout is left out of train and validation, the model is trained without it, and the layout's documents are classified at that model's threshold. A wrong type must not be auto-accepted (`layout_gates`).

| layout | type | n | correct | predicted | median confidence | threshold | auto-accepted | auto-accepted and wrong |
|---|---|---|---|---|---|---|---|---|
| application_a | application | 163 | 163 | application: 163 | 0.9609 | 0.971 | 10 | 0 |
| application_b | application | 176 | 0 | correspondence: 9, medical_certificate: 167 | 0.5752 | 0.97 | 0 | 0 |
| application_d | application | 157 | 157 | application: 157 | 0.9374 | 0.97 | 0 | 0 |
| contract_a | contract | 131 | 131 | contract: 131 | 0.7124 | 0.969 | 0 | 0 |
| contract_b | contract | 123 | 123 | contract: 123 | 0.886 | 0.97 | 0 | 0 |
| contract_d | contract | 118 | 117 | contract: 117, invoice: 1 | 0.4788 | 0.969 | 0 | 0 |
| letter_a | correspondence | 274 | 257 | correspondence: 257, invoice: 17 | 0.5411 | 0.967 | 0 | 0 |
| letter_b | correspondence | 265 | 98 | application: 84, contract: 2, correspondence: 98, invoice: 81 | 0.6627 | 0.975 | 0 | 0 |
| invoice_a | invoice | 339 | 45 | correspondence: 294, invoice: 45 | 0.4938 | 0.976 | 0 | 0 |
| invoice_b | invoice | 350 | 1 | contract: 3, correspondence: 346, invoice: 1 | 0.6779 | 0.975 | 0 | 0 |
| medical_a | medical_certificate | 151 | 31 | application: 120, medical_certificate: 31 | 0.4517 | 0.969 | 0 | 0 |
| medical_b | medical_certificate | 153 | 0 | application: 153 | 0.6774 | 0.971 | 0 | 0 |

### Receipt check

A second model decides first whether a document is a receipt (score ≥ 0.95). Every other document gets the type and confidence reported below, as without the check. On the test split it calls 0 of 800 documents of other types a receipt, and recognises 82 of 110 made-up receipts:

| receipt layout | in training | n | recognised |
|---|---|---|---|
| receipt_card_slip | no | 17 | 6 |
| receipt_cash_bill | yes | 7 | 7 |
| receipt_fuel | yes | 8 | 8 |
| receipt_parking | yes | 13 | 13 |
| receipt_restaurant | yes | 11 | 11 |
| receipt_rounded | yes | 9 | 9 |
| receipt_supermarket | yes | 11 | 11 |
| receipt_tax_invoice | yes | 10 | 10 |
| receipt_taxi | no | 24 | 7 |

Training data only, each layout of the other types left out in turn: 0 documents called a receipt (highest score 0.8726).

## Classification (test split)

Accuracy 1.0, macro-precision 1.0, macro-recall 1.0, **macro-F1 1.0**.

| class | precision | recall | F1 | support |
|---|---|---|---|---|
| invoice | 1.0 | 1.0 | 1.0 | 243 |
| contract | 1.0 | 1.0 | 1.0 | 119 |
| application | 1.0 | 1.0 | 1.0 | 164 |
| medical_certificate | 1.0 | 1.0 | 1.0 | 91 |
| correspondence | 1.0 | 1.0 | 1.0 | 183 |

### Confusion matrix (rows = true, columns = predicted)

|  | invoice | contract | application | medical_certificate | correspondence |
|---|---|---|---|---|---|
| invoice | 243 | 0 | 0 | 0 | 0 |
| contract | 0 | 119 | 0 | 0 | 0 |
| application | 0 | 0 | 164 | 0 | 0 |
| medical_certificate | 0 | 0 | 0 | 91 | 0 |
| correspondence | 0 | 0 | 0 | 0 | 183 |

### Slices

| slice | n | accuracy |
|---|---|---|
| holdout_templates | 225 | 1.0 |
| seen_templates | 575 | 1.0 |
| ocr_noise | 204 | 1.0 |
| clean | 596 | 1.0 |
| confusers | 124 | 1.0 |

### Most common confusions

| true | predicted | count |
|---|---|---|

## Calibration (test split)

| model | ECE | overconfidence error | Brier |
|---|---|---|---|
| uncalibrated LR | 0.1228 | 0.0 | 0.0675 |
| sigmoid-calibrated | 0.0671 | 0.0 | 0.0207 |

Overconfidence error is the share of ECE where mean confidence exceeds accuracy. Underconfidence on unseen layouts is expected here: the calibration split contains only training layouts, so unfamiliar layouts get lower confidence and are routed to review.

Reliability (calibrated):

| confidence bin | count | accuracy | mean confidence |
|---|---|---|---|
| (0.4, 0.5] | 1 | 1.0 | 0.4724 |
| (0.5, 0.6] | 2 | 1.0 | 0.5877 |
| (0.6, 0.7] | 13 | 1.0 | 0.669 |
| (0.7, 0.8] | 126 | 1.0 | 0.7516 |
| (0.8, 0.9] | 67 | 1.0 | 0.8479 |
| (0.9, 1.0] | 591 | 1.0 | 0.9889 |

## Confidence-based routing

Threshold **0.971** was selected on the *validation split* as the lowest confidence at which accepted predictions reach 99% accuracy. On the test split:

* coverage (no review needed for document type): 0.7188
* accuracy of auto-accepted types: 1.0
* review rate: 0.2812
  * layouts the model was trained on: 0 of 575 (0.0)
  * layouts the model wasn't trained on: 225 of 225 (1.0)
* misclassifications caught by review: 0, auto-accepted misclassifications: 0

| threshold | coverage | accepted accuracy |
|---|---|---|
| 0.3 | 1.0 | 1.0 |
| 0.35 | 1.0 | 1.0 |
| 0.4 | 1.0 | 1.0 |
| 0.45 | 1.0 | 1.0 |
| 0.5 | 0.9988 | 1.0 |
| 0.55 | 0.9988 | 1.0 |
| 0.6 | 0.9962 | 1.0 |
| 0.65 | 0.9912 | 1.0 |
| 0.7 | 0.98 | 1.0 |
| 0.75 | 0.9025 | 1.0 |
| 0.8 | 0.8225 | 1.0 |
| 0.85 | 0.78 | 1.0 |
| 0.9 | 0.7388 | 1.0 |
| 0.95 | 0.7188 | 1.0 |
| 0.97 | 0.7188 | 1.0 |
| 0.99 | 0.5212 | 1.0 |

### Hardest test examples

| doc | true | predicted | confidence | template | tags |
|---|---|---|---|---|---|
| inv-200182 | invoice | invoice | 0.4724 | invoice_c | holdout, ocr_noise |
| inv-200029 | invoice | invoice | 0.5798 | invoice_c | holdout, ocr_noise |
| inv-200359 | invoice | invoice | 0.5956 | invoice_c | holdout, ocr_noise |
| inv-200784 | invoice | invoice | 0.6058 | invoice_c | holdout, ocr_noise |
| inv-200659 | invoice | invoice | 0.633 | invoice_c | holdout, ocr_noise |
| inv-200256 | invoice | invoice | 0.645 | invoice_c | holdout, ocr_noise |
| app-200540 | application | application | 0.6499 | application_c | holdout, ocr_noise |
| con-200467 | contract | contract | 0.6576 | contract_c | holdout, ocr_noise |
| inv-200342 | invoice | invoice | 0.6593 | invoice_c | holdout |
| inv-200012 | invoice | invoice | 0.6777 | invoice_c | holdout, ocr_noise |
| inv-200793 | invoice | invoice | 0.6815 | invoice_c | holdout |
| con-200089 | contract | contract | 0.6935 | contract_c | holdout, ocr_noise |
| inv-200696 | invoice | invoice | 0.6978 | invoice_c | holdout |
| med-200470 | medical_certificate | medical_certificate | 0.698 | medical_c | holdout |
| inv-200200 | invoice | invoice | 0.6987 | invoice_c | holdout |

## Field extraction (test split)

Exact match on normalized values. *Oracle type* uses the true document type (isolates extraction quality); *end-to-end* uses the predicted type.

| setting | precision | recall | F1 |
|---|---|---|---|
| oracle_type | 0.9813 | 0.9505 | 0.9657 |
| end_to_end | 0.9813 | 0.9505 | 0.9657 |
| holdout_templates | 0.9731 | 0.942 | 0.9573 |
| ocr_noise | 0.9188 | 0.8054 | 0.8584 |

| field | precision | recall | F1 | exact match | n |
|---|---|---|---|---|---|
| applicant_name | 0.9938 | 0.9756 | 0.9846 | 0.9756 | 164 |
| application_date | 1.0 | 0.939 | 0.9686 | 0.939 | 164 |
| application_number | 0.9938 | 0.9695 | 0.9815 | 0.9695 | 164 |
| contract_number | 0.9569 | 0.9328 | 0.9447 | 0.9328 | 119 |
| contract_value | 1.0 | 1.0 | 1.0 | 1.0 | 119 |
| currency | 1.0 | 0.9835 | 0.9917 | 0.9835 | 243 |
| due_date | 1.0 | 0.9486 | 0.9736 | 0.963 | 243 |
| end_date | 1.0 | 0.9859 | 0.9929 | 0.9916 | 119 |
| iban | 0.9608 | 0.9484 | 0.9545 | 0.9671 | 243 |
| incapacity_from | 1.0 | 0.956 | 0.9775 | 0.956 | 91 |
| incapacity_to | 1.0 | 0.956 | 0.9775 | 0.956 | 91 |
| invoice_date | 1.0 | 0.9753 | 0.9875 | 0.9753 | 243 |
| invoice_number | 0.9742 | 0.9342 | 0.9538 | 0.9342 | 243 |
| issue_date | 1.0 | 1.0 | 1.0 | 1.0 | 91 |
| letter_date | 1.0 | 0.9727 | 0.9861 | 0.9727 | 183 |
| party_a | 0.9664 | 0.9664 | 0.9664 | 0.9664 | 119 |
| party_b | 0.958 | 0.958 | 0.958 | 0.958 | 119 |
| patient_name | 0.9663 | 0.9451 | 0.9556 | 0.9451 | 91 |
| physician_name | 0.9775 | 0.956 | 0.9667 | 0.956 | 91 |
| reference_number | 0.9752 | 0.9077 | 0.9402 | 0.9344 | 183 |
| sender | 0.9227 | 0.9126 | 0.9176 | 0.9126 | 183 |
| service_requested | 1.0 | 0.9512 | 0.975 | 0.9512 | 164 |
| start_date | 1.0 | 0.916 | 0.9561 | 0.916 | 119 |
| subject | 0.9659 | 0.929 | 0.9471 | 0.929 | 183 |
| total_amount | 0.9915 | 0.963 | 0.977 | 0.963 | 243 |
| vendor_name | 0.944 | 0.9012 | 0.9221 | 0.9012 | 243 |

Field confidence threshold **0.475** (selected on validation for 97% precision). Effect on test: {'threshold': 0.475, 'predicted_fields': 3798, 'auto_accepted_share': 0.9997, 'accepted_precision': 0.9816, 'flagged_for_review': 1}

## Inference latency

| component | p50 ms | p95 ms | throughput/s |
|---|---|---|---|
| classifier | 1.361 | 1.764 | 706.6 |
| extractor | 0.08 | 0.088 | 12299.4 |

Setup: single document, arm64 Darwin, Python 3.14.11, scikit-learn 1.9.1, 1 thread.

## Known limitations

* Synthetic data: templates and extraction rules share an author; real documents will show more layout variety, handwriting and scan artefacts.
* Extraction confidence is a heuristic score; only its *threshold* is evidence-based.
* Dates in `dd/mm/yyyy` form are assumed day-first (European convention).
* English-only text; Swedish documents would need retraining and Tesseract `swe` data.
