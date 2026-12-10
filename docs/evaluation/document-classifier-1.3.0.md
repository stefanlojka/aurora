# Evaluation report: document-classifier 1.3.0

* Algorithm: `tfidf(word1-2+char3-5) + logistic-regression + sigmoid-calibration`
* Extractor: `rules-1.3.0`
* Dataset: `synthetic-1.1.0-s42-ac3c4a39eb+cuad+fatura+us-medical-forms+us-application-forms-a2ed528231`
* Created: 2026-12-10T14:14:58.942318+00:00
* Environment: Python 3.12.11, scikit-learn 1.9.1

> All numbers below were measured by `ml/training/train_classifier.py` on a **synthetic** corpus (see `ml/datasets/synthetic.py`), except the validation results by source and the third-party test splits, which are named as such. Only those are measured on real documents, and only on the document types and layouts those sources contain.

## Dataset

| split | n | invoice | contract | application | medical_certificate | correspondence |
|---|---|---|---|---|---|---|
| train | 1800 | 523 | 277 | 373 | 219 | 408 |
| validation | 600 | 166 | 95 | 123 | 85 | 131 |
| test | 800 | 243 | 119 | 164 | 91 | 183 |

Test split: 225 documents use held-out templates never seen in training, 204 have simulated OCR noise, 124 are cross-class confusers. Leakage check: 0 identical texts across splits.

### Third-party training data (ADR 0011)

Added to train and validation only, divided by group so that validation measures groups the model hasn't seen. The test split above is the synthetic one; each source's own test split is measured for the source gates (below).

| source | license | train | validation | held out for validation |
|---|---|---|---|---|
| cuad | CC BY 4.0 | 326 | 82 | 82 contracts |
| fatura | CC BY 4.0 | 640 | 160 | 8 templates |
| us-medical-forms | Public domain (work of the US government, 17 U.S.C. § 105) | 240 | 40 | 1 forms |
| us-application-forms | Public domain (work of the US government, 17 U.S.C. § 105) | 80 | 40 | 1 forms |

Name-like third-party terms kept out of the word vocabulary: 152710 (rule: `ml/classification/vocabulary.py`). The model stores only the vocabulary it keeps.

## Quality gates

| gate | op | required | actual | passed |
|---|---|---|---|---|
| test_macro_f1 | >= | 0.9 | 1.0 | yes |
| test_min_class_recall | >= | 0.8 | 1.0 | yes |
| test_overconfidence_error | <= | 0.03 | 0.0 | yes |
| test_ece | <= | 0.1 | 0.0599 | yes |
| test_accepted_accuracy_at_threshold | >= | 0.97 | 1.0 | yes |
| test_extraction_micro_f1 | >= | 0.8 | 0.9651 | yes |
| test_holdout_template_accuracy | >= | 0.8 | 1.0 | yes |
| cuad_test_accuracy | >= | 0.95 | 0.9902 | yes |
| cuad_test_auto_accepted_wrong | <= | 0 | 0 | yes |
| fatura_test_accuracy | >= | 0.95 | 1.0 | yes |
| fatura_test_auto_accepted_wrong | <= | 0 | 0 | yes |
| us-medical-forms_test_accuracy | >= | 0.95 | 1.0 | yes |
| us-medical-forms_test_auto_accepted_wrong | <= | 0 | 0 | yes |
| us-application-forms_test_accuracy | >= | 0.95 | 0.0 | **no** |
| us-application-forms_test_auto_accepted_wrong | <= | 0 | 0 | yes |

**Overall: FAILED**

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
| uncalibrated LR | 0.1234 | 0.0 | 0.0681 |
| sigmoid-calibrated | 0.0599 | 0.0 | 0.0257 |

Overconfidence error is the share of ECE where mean confidence exceeds accuracy. Underconfidence on unseen layouts is expected here: the calibration split contains only training layouts, so unfamiliar layouts get lower confidence and are routed to review.

Reliability (calibrated):

| confidence bin | count | accuracy | mean confidence |
|---|---|---|---|
| (0.4, 0.5] | 8 | 1.0 | 0.4786 |
| (0.5, 0.6] | 25 | 1.0 | 0.5521 |
| (0.6, 0.7] | 21 | 1.0 | 0.6423 |
| (0.7, 0.8] | 56 | 1.0 | 0.7556 |
| (0.8, 0.9] | 28 | 1.0 | 0.8338 |
| (0.9, 1.0] | 662 | 1.0 | 0.9898 |

## Confidence-based routing

Threshold **0.922** was selected on the *validation* split as the lowest confidence at which accepted predictions reach 99% accuracy. On the test split:

* coverage (no review needed for document type): 0.8275
* accuracy of auto-accepted types: 1.0
* review rate: 0.1725
* misclassifications caught by review: 0, auto-accepted misclassifications: 0

| threshold | coverage | accepted accuracy |
|---|---|---|
| 0.3 | 1.0 | 1.0 |
| 0.35 | 1.0 | 1.0 |
| 0.4 | 1.0 | 1.0 |
| 0.45 | 0.9988 | 1.0 |
| 0.5 | 0.99 | 1.0 |
| 0.55 | 0.9738 | 1.0 |
| 0.6 | 0.9587 | 1.0 |
| 0.65 | 0.94 | 1.0 |
| 0.7 | 0.9325 | 1.0 |
| 0.75 | 0.9 | 1.0 |
| 0.8 | 0.8625 | 1.0 |
| 0.85 | 0.8375 | 1.0 |
| 0.9 | 0.8275 | 1.0 |
| 0.95 | 0.795 | 1.0 |
| 0.97 | 0.7212 | 1.0 |
| 0.99 | 0.6713 | 1.0 |

### Validation split by source

The threshold was selected on all of these together. A model that recognised a source instead of a document type would show it here.

| source | n | accuracy | auto-accepted | accepted accuracy | errors auto-accepted |
|---|---|---|---|---|---|
| cuad | 82 | 1.0 | 1.0 | 1.0 | 0 |
| fatura | 160 | 1.0 | 1.0 | 1.0 | 0 |
| synthetic | 600 | 1.0 | 1.0 | 1.0 | 0 |
| us-application-forms | 40 | 1.0 | 1.0 | 1.0 | 0 |
| us-medical-forms | 40 | 1.0 | 1.0 | 1.0 | 0 |

### Each third-party source's own test split

Classification at the threshold above, for the source gates. Extraction doesn't depend on the classifier: see `docs/evaluation/external-<source>.md`.

| source | n | accuracy (95% CI) | auto-accepted | auto-accepted and wrong |
|---|---|---|---|---|
| cuad | 102 | 0.9902 (0.9706–1.0) | 100 | 0 |
| fatura | 2000 | 1.0 (1.0–1.0) | 2000 | 0 |
| us-medical-forms | 400 | 1.0 (1.0–1.0) | 280 | 0 |
| us-application-forms | 300 | 0.0 (0.0–0.0) | 0 | 0 |

### Hardest test examples

| doc | true | predicted | confidence | template | tags |
|---|---|---|---|---|---|
| cor-200579 | correspondence | correspondence | 0.4453 | letter_c | holdout, ocr_noise |
| cor-200361 | correspondence | correspondence | 0.468 | letter_c | holdout |
| cor-200303 | correspondence | correspondence | 0.4713 | letter_c | holdout |
| cor-200382 | correspondence | correspondence | 0.4768 | letter_c | holdout |
| cor-200667 | correspondence | correspondence | 0.4835 | letter_c | holdout |
| cor-200042 | correspondence | correspondence | 0.4897 | letter_c | holdout |
| cor-200370 | correspondence | correspondence | 0.4965 | letter_c | holdout |
| cor-200779 | correspondence | correspondence | 0.4976 | letter_c | holdout, ocr_noise |
| cor-200112 | correspondence | correspondence | 0.5004 | letter_c | holdout |
| cor-200153 | correspondence | correspondence | 0.505 | letter_c | holdout |
| cor-200746 | correspondence | correspondence | 0.5115 | letter_c | holdout |
| cor-200567 | correspondence | correspondence | 0.5131 | letter_c | holdout |
| cor-200352 | correspondence | correspondence | 0.5152 | letter_c | holdout |
| cor-200260 | correspondence | correspondence | 0.5208 | letter_c | holdout |
| cor-200665 | correspondence | correspondence | 0.5294 | letter_c | holdout |

## Field extraction (test split)

Exact match on normalized values. *Oracle type* uses the true document type (isolates extraction quality); *end-to-end* uses the predicted type.

| setting | precision | recall | F1 |
|---|---|---|---|
| oracle_type | 0.9813 | 0.9495 | 0.9651 |
| end_to_end | 0.9813 | 0.9495 | 0.9651 |
| holdout_templates | 0.9731 | 0.943 | 0.9578 |
| ocr_noise | 0.9184 | 0.8014 | 0.8559 |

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
| invoice_date | 1.0 | 0.9753 | 0.9875 | 0.9753 | 243 |
| invoice_number | 0.9742 | 0.9342 | 0.9538 | 0.9342 | 243 |
| issue_date | 1.0 | 1.0 | 1.0 | 1.0 | 91 |
| letter_date | 1.0 | 0.9727 | 0.9861 | 0.9727 | 183 |
| party_a | 0.9664 | 0.9664 | 0.9664 | 0.9664 | 119 |
| party_b | 0.958 | 0.958 | 0.958 | 0.958 | 119 |
| patient_name | 0.9663 | 0.9451 | 0.9556 | 0.9451 | 91 |
| physician_name | 0.977 | 0.9341 | 0.9551 | 0.9341 | 91 |
| reference_number | 0.9752 | 0.9077 | 0.9402 | 0.9344 | 183 |
| sender | 0.9227 | 0.9126 | 0.9176 | 0.9126 | 183 |
| service_requested | 1.0 | 0.9512 | 0.975 | 0.9512 | 164 |
| start_date | 1.0 | 0.916 | 0.9561 | 0.916 | 119 |
| subject | 0.9659 | 0.929 | 0.9471 | 0.929 | 183 |
| total_amount | 0.9915 | 0.963 | 0.977 | 0.963 | 243 |
| vendor_name | 0.944 | 0.9012 | 0.9221 | 0.9012 | 243 |

Field confidence threshold **0.475** (selected on validation for 97% precision). Effect on test: {'threshold': 0.475, 'predicted_fields': 3794, 'auto_accepted_share': 0.9997, 'accepted_precision': 0.9815, 'flagged_for_review': 1}

## Inference latency

| component | p50 ms | p95 ms | throughput/s |
|---|---|---|---|
| classifier | 1.313 | 1.763 | 724.1 |
| extractor | 0.047 | 0.048 | 20934.2 |

Setup: single document, arm64 Darwin, Python 3.12.11, scikit-learn 1.9.1, 1 thread.

## Known limitations

* Synthetic data: templates and extraction rules share an author; real documents will show more layout variety, handwriting and scan artefacts.
* Extraction confidence is a heuristic score; only its *threshold* is evidence-based.
* Dates in `dd/mm/yyyy` form are assumed day-first (European convention).
* English-only text; Swedish documents would need retraining and Tesseract `swe` data.
