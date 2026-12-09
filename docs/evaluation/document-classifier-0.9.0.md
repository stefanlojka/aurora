# Evaluation report: document-classifier 0.9.0

* Algorithm: `tfidf(word1-2+char3-5) + logistic-regression + sigmoid-calibration`
* Extractor: `rules-1.1.0`
* Dataset: `synthetic-1.0.0-s42-427924f561`
* Created: 2026-12-09T16:20:19.653247+00:00
* Environment: Python 3.12.11, scikit-learn 1.9.1

> All numbers below were measured by `ml/training/train_classifier.py` on a **synthetic** corpus (see `ml/datasets/synthetic.py`). They show that the pipeline, calibration and routing work as designed; they are **not** an estimate of accuracy on real documents.

## Dataset

| split | n | invoice | contract | application | medical_certificate | correspondence |
|---|---|---|---|---|---|---|
| train | 1800 | 537 | 268 | 371 | 236 | 388 |
| validation | 600 | 170 | 97 | 119 | 77 | 137 |
| test | 800 | 243 | 119 | 164 | 91 | 183 |

Test split: 225 documents use held-out templates never seen in training, 204 have simulated OCR noise, 124 are cross-class confusers. Leakage check: 0 identical texts across splits.

## Quality gates

| gate | op | required | actual | passed |
|---|---|---|---|---|
| test_macro_f1 | >= | 0.9 | 0.9511 | yes |
| test_min_class_recall | >= | 0.8 | 0.7311 | **no** |
| test_overconfidence_error | <= | 0.03 | 0.0112 | yes |
| test_ece | <= | 0.1 | 0.0629 | yes |
| test_accepted_accuracy_at_threshold | >= | 0.97 | 1.0 | yes |
| test_extraction_micro_f1 | >= | 0.8 | 0.9486 | yes |
| test_holdout_template_accuracy | >= | 0.8 | 0.8533 | yes |

**Overall: FAILED**

## Classification (test split)

Accuracy 0.9587, macro-precision 0.9681, macro-recall 0.945, **macro-F1 0.9511**.

| class | precision | recall | F1 | support |
|---|---|---|---|---|
| invoice | 1.0 | 1.0 | 1.0 | 243 |
| contract | 1.0 | 0.7311 | 0.8447 | 119 |
| application | 1.0 | 0.9939 | 0.9969 | 164 |
| medical_certificate | 0.9891 | 1.0 | 0.9945 | 91 |
| correspondence | 0.8512 | 1.0 | 0.9196 | 183 |

### Confusion matrix (rows = true, columns = predicted)

|  | invoice | contract | application | medical_certificate | correspondence |
|---|---|---|---|---|---|
| invoice | 243 | 0 | 0 | 0 | 0 |
| contract | 0 | 87 | 0 | 0 | 32 |
| application | 0 | 0 | 163 | 1 | 0 |
| medical_certificate | 0 | 0 | 0 | 91 | 0 |
| correspondence | 0 | 0 | 0 | 0 | 183 |

### Slices

| slice | n | accuracy |
|---|---|---|
| holdout_templates | 225 | 0.8533 |
| seen_templates | 575 | 1.0 |
| ocr_noise | 204 | 0.9412 |
| clean | 596 | 0.9648 |
| confusers | 124 | 1.0 |

### Most common confusions

| true | predicted | count |
|---|---|---|
| contract | correspondence | 32 |
| application | medical_certificate | 1 |

## Calibration (test split)

| model | ECE | overconfidence error | Brier |
|---|---|---|---|
| uncalibrated LR | 0.0908 | 0.0 | 0.1092 |
| sigmoid-calibrated | 0.0629 | 0.0112 | 0.0788 |

Overconfidence error is the share of ECE where mean confidence exceeds accuracy. Underconfidence on unseen layouts is expected here: the calibration split contains only training layouts, so unfamiliar layouts get lower confidence and are routed to review.

Reliability (calibrated):

| confidence bin | count | accuracy | mean confidence |
|---|---|---|---|
| (0.4, 0.5] | 15 | 0.9333 | 0.4679 |
| (0.5, 0.6] | 26 | 1.0 | 0.5385 |
| (0.6, 0.7] | 35 | 0.4 | 0.6556 |
| (0.7, 0.8] | 73 | 0.8493 | 0.7519 |
| (0.8, 0.9] | 62 | 1.0 | 0.8545 |
| (0.9, 1.0] | 589 | 1.0 | 0.9893 |

## Confidence-based routing

Threshold **0.972** was selected on the *validation* split as the lowest confidence at which accepted predictions reach 99% accuracy. On the test split:

* coverage (no review needed for document type): 0.7188
* accuracy of auto-accepted types: 1.0
* review rate: 0.2812
* misclassifications caught by review: 33, auto-accepted misclassifications: 0

| threshold | coverage | accepted accuracy |
|---|---|---|
| 0.3 | 1.0 | 0.9587 |
| 0.35 | 1.0 | 0.9587 |
| 0.4 | 1.0 | 0.9587 |
| 0.45 | 0.9962 | 0.9598 |
| 0.5 | 0.9812 | 0.9592 |
| 0.55 | 0.9575 | 0.9582 |
| 0.6 | 0.9487 | 0.9578 |
| 0.65 | 0.9313 | 0.9651 |
| 0.7 | 0.905 | 0.9848 |
| 0.75 | 0.8575 | 1.0 |
| 0.8 | 0.8137 | 1.0 |
| 0.85 | 0.7825 | 1.0 |
| 0.9 | 0.7362 | 1.0 |
| 0.95 | 0.7188 | 1.0 |
| 0.97 | 0.7188 | 1.0 |
| 0.99 | 0.5487 | 1.0 |

### Hardest test examples

| doc | true | predicted | confidence | template | tags |
|---|---|---|---|---|---|
| app-200540 | application | medical_certificate | 0.429 | application_c | holdout, ocr_noise |
| app-200216 | application | application | 0.4443 | application_c | holdout |
| app-200276 | application | application | 0.4463 | application_c | holdout, ocr_noise |
| app-200385 | application | application | 0.4566 | application_c | holdout |
| app-200462 | application | application | 0.4618 | application_c | holdout |
| app-200092 | application | application | 0.4623 | application_c | holdout, ocr_noise |
| app-200389 | application | application | 0.4656 | application_c | holdout |
| app-200694 | application | application | 0.4686 | application_c | holdout |
| app-200648 | application | application | 0.47 | application_c | holdout |
| inv-200182 | invoice | invoice | 0.4769 | invoice_c | holdout, ocr_noise |
| app-200090 | application | application | 0.4784 | application_c | holdout |
| app-200449 | application | application | 0.4824 | application_c | holdout, ocr_noise |
| app-200439 | application | application | 0.487 | application_c | holdout |
| app-200080 | application | application | 0.4921 | application_c | holdout |
| app-200323 | application | application | 0.4968 | application_c | holdout |

## Field extraction (test split)

Exact match on normalized values. *Oracle type* uses the true document type (isolates extraction quality); *end-to-end* uses the predicted type.

| setting | precision | recall | F1 |
|---|---|---|---|
| oracle_type | 0.9661 | 0.9317 | 0.9486 |
| end_to_end | 0.9664 | 0.8939 | 0.9287 |
| holdout_templates | 0.9568 | 0.9198 | 0.9379 |
| ocr_noise | 0.9042 | 0.7854 | 0.8406 |

| field | precision | recall | F1 | exact match | n |
|---|---|---|---|---|---|
| applicant_name | 0.9939 | 0.9878 | 0.9908 | 0.9878 | 164 |
| application_date | 1.0 | 0.939 | 0.9686 | 0.939 | 164 |
| application_number | 0.9938 | 0.9695 | 0.9815 | 0.9695 | 164 |
| contract_number | 0.9569 | 0.9328 | 0.9447 | 0.9328 | 119 |
| contract_value | 1.0 | 1.0 | 1.0 | 1.0 | 119 |
| currency | 1.0 | 0.9835 | 0.9917 | 0.9835 | 243 |
| due_date | 1.0 | 0.9486 | 0.9736 | 0.963 | 243 |
| end_date | 1.0 | 0.9859 | 0.9929 | 0.9916 | 119 |
| iban | 0.9608 | 0.9484 | 0.9545 | 0.9671 | 243 |
| incapacity_from | 1.0 | 0.9341 | 0.9659 | 0.9341 | 91 |
| incapacity_to | 1.0 | 0.9341 | 0.9659 | 0.9341 | 91 |
| invoice_date | 1.0 | 0.9712 | 0.9854 | 0.9712 | 243 |
| invoice_number | 0.9742 | 0.9342 | 0.9538 | 0.9342 | 243 |
| issue_date | 1.0 | 1.0 | 1.0 | 1.0 | 91 |
| letter_date | 1.0 | 0.9727 | 0.9861 | 0.9727 | 183 |
| party_a | 0.8585 | 0.7647 | 0.8089 | 0.7647 | 119 |
| party_b | 0.9573 | 0.9412 | 0.9492 | 0.9412 | 119 |
| patient_name | 0.9663 | 0.9451 | 0.9556 | 0.9451 | 91 |
| physician_name | 0.977 | 0.9341 | 0.9551 | 0.9341 | 91 |
| reference_number | 0.9752 | 0.9077 | 0.9402 | 0.9344 | 183 |
| sender | 0.6851 | 0.6776 | 0.6813 | 0.6776 | 183 |
| service_requested | 1.0 | 0.9512 | 0.975 | 0.9512 | 164 |
| start_date | 1.0 | 0.916 | 0.9561 | 0.916 | 119 |
| subject | 0.9659 | 0.929 | 0.9471 | 0.929 | 183 |
| total_amount | 0.9915 | 0.963 | 0.977 | 0.963 | 243 |
| vendor_name | 0.9319 | 0.9012 | 0.9163 | 0.9012 | 243 |

Field confidence threshold **0.539** (selected on validation for 97% precision). Effect on test: {'threshold': 0.539, 'predicted_fields': 3781, 'auto_accepted_share': 0.9974, 'accepted_precision': 0.9684, 'flagged_for_review': 10}

## Inference latency

| component | p50 ms | p95 ms | throughput/s |
|---|---|---|---|
| classifier | 1.27 | 1.668 | 748.1 |
| extractor | 0.044 | 0.047 | 21897.5 |

Setup: single document, arm64 Darwin, Python 3.12.11, scikit-learn 1.9.1, 1 thread.

## Known limitations

* Synthetic data: templates and extraction rules share an author; real documents will show more layout variety, handwriting and scan artefacts.
* Extraction confidence is a heuristic score; only its *threshold* is evidence-based.
* Dates in `dd/mm/yyyy` form are assumed day-first (European convention).
* English-only text; Swedish documents would need retraining and Tesseract `swe` data.
