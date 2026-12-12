# Evaluation report: document-classifier-transformer bge-small-en-v1.5

* Algorithm: `fine-tuned BAAI/bge-small-en-v1.5@5c38ec7c405e (first 512 tokens) + temperature-scaling`
* Extractor: `rules-1.5.0`
* Dataset: `synthetic-1.1.0-s42-ac3c4a39eb`
* Created: 2026-12-12T09:41:42.359580+00:00
* Environment: Python 3.12.11, scikit-learn 1.9.1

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
| test_ece | <= | 0.1 | 0.0 | yes |
| test_accepted_accuracy_at_threshold | >= | 0.97 | 1.0 | yes |
| test_extraction_micro_f1 | >= | 0.8 | 0.9651 | yes |
| test_holdout_template_accuracy | >= | 0.8 | 1.0 | yes |
| cuad_test_auto_accepted_wrong | <= | 0 | 0 | yes |
| fatura_test_auto_accepted_wrong | <= | 0 | 5 | **no** |
| us-medical-forms_test_auto_accepted_wrong | <= | 0 | 105 | **no** |
| us-application-forms_test_auto_accepted_wrong | <= | 0 | 0 | yes |
| left_out_layouts_auto_accepted_wrong | <= | 0 | 396 | **no** |

**Overall: FAILED**

### External sources the model wasn't trained on

The model need not recognise these types, but it must not auto-accept a wrong one (`unseen_source_gates`). A source that can't be measured fails its gate.

| source | n | predicted | auto-accepted | auto-accepted and wrong |
|---|---|---|---|---|
| cuad | 102 | contract: 100, correspondence: 2 | 99 | 0 |
| fatura | 2000 | invoice: 1973, correspondence: 27 | 1919 | 5 |
| us-medical-forms | 400 | contract: 200, medical_certificate: 100, correspondence: 100 | 205 | 105 |
| us-application-forms | 500 | application: 375, correspondence: 124, contract: 1 | 200 | 0 |

### Synthetic training layouts left out in turn (training data only)

Each layout is left out of train and validation, the model is trained without it, and the layout's documents are classified at that model's threshold. A wrong type must not be auto-accepted (`layout_gates`).

| layout | type | n | correct | predicted | median confidence | threshold | auto-accepted | auto-accepted and wrong |
|---|---|---|---|---|---|---|---|---|
| application_a | application | 163 | 163 | application: 163 | 1.0 | 1.0 | 162 | 0 |
| application_b | application | 176 | 1 | application: 1, correspondence: 175 | 1.0 | 1.0 | 169 | 169 |
| application_d | application | 157 | 157 | application: 157 | 1.0 | 1.0 | 157 | 0 |
| contract_a | contract | 131 | 131 | contract: 131 | 1.0 | 1.0 | 113 | 0 |
| contract_b | contract | 123 | 123 | contract: 123 | 1.0 | 1.0 | 123 | 0 |
| contract_d | contract | 118 | 118 | contract: 118 | 1.0 | 1.0 | 118 | 0 |
| letter_a | correspondence | 274 | 268 | application: 6, correspondence: 268 | 1.0 | 1.0 | 211 | 0 |
| letter_b | correspondence | 265 | 104 | application: 80, correspondence: 104, invoice: 81 | 1.0 | 1.0 | 165 | 79 |
| invoice_a | invoice | 339 | 339 | invoice: 339 | 1.0 | 1.0 | 339 | 0 |
| invoice_b | invoice | 350 | 2 | contract: 3, correspondence: 345, invoice: 2 | 1.0 | 1.0 | 80 | 80 |
| medical_a | medical_certificate | 151 | 4 | application: 147, medical_certificate: 4 | 1.0 | 1.0 | 55 | 55 |
| medical_b | medical_certificate | 153 | 26 | application: 127, medical_certificate: 26 | 1.0 | 1.0 | 15 | 13 |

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
| uncalibrated LR | 0.149 | 0.0 | 0.032 |
| sigmoid-calibrated | 0.0 | 0.0 | 0.0 |

Overconfidence error is the share of ECE where mean confidence exceeds accuracy. Underconfidence on unseen layouts is expected here: the calibration split contains only training layouts, so unfamiliar layouts get lower confidence and are routed to review.

Reliability (calibrated):

| confidence bin | count | accuracy | mean confidence |
|---|---|---|---|
| (0.9, 1.0] | 800 | 1.0 | 1.0 |

## Confidence-based routing

Threshold **1.0** was selected on the *validation split* as the lowest confidence at which accepted predictions reach 99% accuracy. On the test split:

* coverage (no review needed for document type): 0.9925
* accuracy of auto-accepted types: 1.0
* review rate: 0.0075
* misclassifications caught by review: 0, auto-accepted misclassifications: 0

| threshold | coverage | accepted accuracy |
|---|---|---|
| 0.3 | 1.0 | 1.0 |
| 0.35 | 1.0 | 1.0 |
| 0.4 | 1.0 | 1.0 |
| 0.45 | 1.0 | 1.0 |
| 0.5 | 1.0 | 1.0 |
| 0.55 | 1.0 | 1.0 |
| 0.6 | 1.0 | 1.0 |
| 0.65 | 1.0 | 1.0 |
| 0.7 | 1.0 | 1.0 |
| 0.75 | 1.0 | 1.0 |
| 0.8 | 1.0 | 1.0 |
| 0.85 | 1.0 | 1.0 |
| 0.9 | 1.0 | 1.0 |
| 0.95 | 1.0 | 1.0 |
| 0.97 | 1.0 | 1.0 |
| 0.99 | 1.0 | 1.0 |

### Hardest test examples

| doc | true | predicted | confidence | template | tags |
|---|---|---|---|---|---|
| med-200168 | medical_certificate | medical_certificate | 1.0 | medical_c | holdout |
| med-200349 | medical_certificate | medical_certificate | 1.0 | medical_c | holdout |
| med-200393 | medical_certificate | medical_certificate | 1.0 | medical_c | holdout |
| med-200430 | medical_certificate | medical_certificate | 1.0 | medical_c | holdout |
| med-200465 | medical_certificate | medical_certificate | 1.0 | medical_c | holdout |
| med-200470 | medical_certificate | medical_certificate | 1.0 | medical_c | holdout |

## Field extraction (test split)

Exact match on normalized values. *Oracle type* uses the true document type (isolates extraction quality); *end-to-end* uses the predicted type.

| setting | precision | recall | F1 |
|---|---|---|---|
| oracle_type | 0.9813 | 0.9495 | 0.9651 |
| end_to_end | 0.9813 | 0.9495 | 0.9651 |
| holdout_templates | 0.973 | 0.9411 | 0.9568 |
| ocr_noise | 0.9184 | 0.8014 | 0.8559 |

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
| incapacity_from | 1.0 | 0.9341 | 0.9659 | 0.9341 | 91 |
| incapacity_to | 1.0 | 0.9341 | 0.9659 | 0.9341 | 91 |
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

Field confidence threshold **0.475** (selected on validation for 97% precision). Effect on test: {'threshold': 0.475, 'predicted_fields': 3794, 'auto_accepted_share': 0.9997, 'accepted_precision': 0.9815, 'flagged_for_review': 1}

## Inference latency

| component | p50 ms | p95 ms | throughput/s |
|---|---|---|---|
| classifier | 41.149 | 48.018 | 24.0 |
| extractor | 0.071 | 0.16 | 11859.4 |

Setup: single document, arm64 Darwin, Python 3.12.11, torch 2.15.0, classifier on 1 thread.

## Known limitations

* Synthetic data: templates and extraction rules share an author; real documents will show more layout variety, handwriting and scan artefacts.
* Extraction confidence is a heuristic score; only its *threshold* is evidence-based.
* Dates in `dd/mm/yyyy` form are assumed day-first (European convention).
* English-only text; Swedish documents would need retraining and Tesseract `swe` data.
