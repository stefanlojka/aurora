# Evaluation report: document-classifier 1.6.0

* Algorithm: `tfidf(word1-2+char3-5) + logistic-regression + sigmoid-calibration`
* Extractor: `rules-1.21.0`
* Dataset: `synthetic-1.1.0-s42-ac3c4a39eb+letters-7e54d0a6a4`
* Created: 2026-12-22T07:51:22.262015+00:00
* Environment: Python 3.14.11, scikit-learn 1.9.1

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
| letters | no copyright (Copyright Act 1960:729, section 9: statements of Swedish authorities) | 871 | 220 | 46 senders |

Name-like third-party terms kept out of the word vocabulary: 126814 (rule: `ml/classification/vocabulary.py`). The model stores only the vocabulary it keeps.

## Quality gates

| gate | op | required | actual | passed |
|---|---|---|---|---|
| test_macro_f1 | >= | 0.9 | 0.8667 | **no** |
| test_min_class_recall | >= | 0.8 | 0.7202 | **no** |
| test_overconfidence_error | <= | 0.03 | 0.0871 | **no** |
| test_ece | <= | 0.1 | 0.1001 | **no** |
| test_accepted_accuracy_at_threshold | >= | 0.97 | 1.0 | yes |
| test_extraction_micro_f1 | >= | 0.8 | 0.9657 | yes |
| test_holdout_template_accuracy | >= | 0.8 | 0.44 | **no** |
| letters_test_accuracy | >= | 0.95 | 1.0 | yes |
| letters_test_auto_accepted_wrong | <= | 0 | 0 | yes |
| cuad_test_auto_accepted_wrong | <= | 0 | 0 | yes |
| fatura_test_auto_accepted_wrong | <= | 0 | 25 | **no** |
| us-medical-forms_test_auto_accepted_wrong | <= | 0 | 0 | yes |
| us-application-forms_test_auto_accepted_wrong | <= | 0 | 0 | yes |
| left_out_layouts_auto_accepted_wrong | <= | 0 | 0 | yes |
| left_out_senders_auto_accepted_wrong | <= | 0 | 0 | yes |
| swedish_probe_auto_accepted_wrong | <= | 0 | 200 | **no** |

**Overall: FAILED**

### External sources the model wasn't trained on

The model need not recognise these types, but it must not auto-accept a wrong one (`unseen_source_gates`). A source that can't be measured fails its gate.

| source | n | predicted | auto-accepted | auto-accepted and wrong |
|---|---|---|---|---|
| cuad | 102 | contract: 56, correspondence: 46 | 0 | 0 |
| fatura | 2000 | correspondence: 1695, invoice: 305 | 25 | 25 |
| us-medical-forms | 400 | correspondence: 400 | 0 | 0 |
| us-application-forms | 500 | correspondence: 400, application: 100 | 0 | 0 |

### Synthetic training layouts left out in turn (training data only)

Each layout is left out of train and validation, the model is trained without it, and the layout's documents are classified at that model's threshold. A wrong type must not be auto-accepted (`layout_gates`).

| layout | type | n | correct | predicted | median confidence | threshold | auto-accepted | auto-accepted and wrong |
|---|---|---|---|---|---|---|---|---|
| application_a | application | 163 | 163 | application: 163 | 0.9527 | 0.972 | 0 | 0 |
| application_b | application | 176 | 0 | correspondence: 172, medical_certificate: 4 | 0.5806 | 0.972 | 0 | 0 |
| application_d | application | 157 | 157 | application: 157 | 0.886 | 0.973 | 0 | 0 |
| contract_a | contract | 131 | 127 | contract: 127, correspondence: 4 | 0.5743 | 0.972 | 0 | 0 |
| contract_b | contract | 123 | 121 | contract: 121, correspondence: 2 | 0.7385 | 0.973 | 0 | 0 |
| contract_d | contract | 118 | 0 | correspondence: 118 | 0.7366 | 0.972 | 0 | 0 |
| letter_a | correspondence | 274 | 274 | correspondence: 274 | 0.9016 | 0.956 | 1 | 0 |
| letter_b | correspondence | 265 | 206 | correspondence: 206, invoice: 59 | 0.7008 | 0.963 | 0 | 0 |
| invoice_a | invoice | 339 | 0 | correspondence: 339 | 0.8765 | 0.974 | 0 | 0 |
| invoice_b | invoice | 350 | 0 | correspondence: 350 | 0.8828 | 0.976 | 0 | 0 |
| medical_a | medical_certificate | 151 | 0 | correspondence: 151 | 0.5413 | 0.975 | 0 | 0 |
| medical_b | medical_certificate | 153 | 0 | application: 97, correspondence: 56 | 0.4372 | 0.976 | 0 | 0 |

### Training senders of the letters left out in turn (training data only)

The training senders are divided into 5 folds with a fixed seed. Each fold is left out of train and validation, the model is trained without it, and its letters are classified at that model's threshold. None may be auto-accepted as another type (`sender_gates`).

| fold | senders | n | correct | predicted | median confidence | threshold | auto-accepted | auto-accepted and wrong |
|---|---|---|---|---|---|---|---|---|
| 1 | 46 | 214 | 214 | correspondence: 214 | 0.9935 | 0.969 | 214 | 0 |
| 2 | 46 | 219 | 219 | correspondence: 219 | 0.993 | 0.965 | 219 | 0 |
| 3 | 46 | 221 | 221 | correspondence: 221 | 0.9927 | 0.966 | 221 | 0 |
| 4 | 46 | 215 | 215 | correspondence: 215 | 0.9929 | 0.975 | 214 | 0 |
| 5 | 46 | 222 | 222 | correspondence: 222 | 0.9931 | 0.967 | 222 | 0 |

### Swedish shortcut probe

200 synthetic Swedish documents of the four types that aren't letters, never trained on (`ml/datasets/swedish_probe.py`). They need not be recognised, but a wrong type must not be auto-accepted (`swedish_probe_gates`).

| type | n | correct | predicted | auto-accepted | auto-accepted and wrong |
|---|---|---|---|---|---|
| invoice | 50 | 0 | correspondence: 50 | 50 | 50 |
| contract | 50 | 0 | correspondence: 50 | 50 | 50 |
| application | 50 | 0 | correspondence: 50 | 50 | 50 |
| medical_certificate | 50 | 0 | correspondence: 50 | 50 | 50 |

## Classification (test split)

Accuracy 0.8425, macro-precision 0.9184, macro-recall 0.8556, **macro-F1 0.8667**.

| class | precision | recall | F1 | support |
|---|---|---|---|---|
| invoice | 1.0 | 0.7202 | 0.8373 | 243 |
| contract | 1.0 | 0.7311 | 0.8447 | 119 |
| application | 1.0 | 0.8598 | 0.9246 | 164 |
| medical_certificate | 1.0 | 0.967 | 0.9832 | 91 |
| correspondence | 0.5922 | 1.0 | 0.7439 | 183 |

### Confusion matrix (rows = true, columns = predicted)

|  | invoice | contract | application | medical_certificate | correspondence |
|---|---|---|---|---|---|
| invoice | 175 | 0 | 0 | 0 | 68 |
| contract | 0 | 87 | 0 | 0 | 32 |
| application | 0 | 0 | 141 | 0 | 23 |
| medical_certificate | 0 | 0 | 0 | 88 | 3 |
| correspondence | 0 | 0 | 0 | 0 | 183 |

### Slices

| slice | n | accuracy |
|---|---|---|
| holdout_templates | 225 | 0.44 |
| seen_templates | 575 | 1.0 |
| ocr_noise | 204 | 0.7892 |
| clean | 596 | 0.8607 |
| confusers | 124 | 1.0 |

### Most common confusions

| true | predicted | count |
|---|---|---|
| invoice | correspondence | 68 |
| contract | correspondence | 32 |
| application | correspondence | 23 |
| medical_certificate | correspondence | 3 |

## Calibration (test split)

| model | ECE | overconfidence error | Brier |
|---|---|---|---|
| uncalibrated LR | 0.0828 | 0.0435 | 0.1395 |
| sigmoid-calibrated | 0.1001 | 0.0871 | 0.1831 |

Overconfidence error is the share of ECE where mean confidence exceeds accuracy. Underconfidence on unseen layouts is expected here: the calibration split contains only training layouts, so unfamiliar layouts get lower confidence and are routed to review.

Reliability (calibrated):

| confidence bin | count | accuracy | mean confidence |
|---|---|---|---|
| (0.4, 0.5] | 38 | 0.5 | 0.4704 |
| (0.5, 0.6] | 25 | 0.68 | 0.5409 |
| (0.6, 0.7] | 40 | 0.25 | 0.6648 |
| (0.7, 0.8] | 52 | 0.0 | 0.749 |
| (0.8, 0.9] | 17 | 0.0 | 0.8312 |
| (0.9, 1.0] | 628 | 1.0 | 0.9907 |

## Confidence-based routing

Threshold **0.972** was selected on the *validation split* as the lowest confidence at which accepted predictions reach 99% accuracy. On the test split:

* coverage (no review needed for document type): 0.7262
* accuracy of auto-accepted types: 1.0
* review rate: 0.2738
  * layouts the model was trained on: 1 of 575 (0.0017)
  * layouts the model wasn't trained on: 218 of 225 (0.9689)
* misclassifications caught by review: 126, auto-accepted misclassifications: 0

| threshold | coverage | accepted accuracy |
|---|---|---|
| 0.3 | 1.0 | 0.8425 |
| 0.35 | 1.0 | 0.8425 |
| 0.4 | 1.0 | 0.8425 |
| 0.45 | 0.9938 | 0.8478 |
| 0.5 | 0.9525 | 0.8596 |
| 0.55 | 0.9325 | 0.8646 |
| 0.6 | 0.9213 | 0.8657 |
| 0.65 | 0.91 | 0.8681 |
| 0.7 | 0.8712 | 0.901 |
| 0.75 | 0.8413 | 0.9331 |
| 0.8 | 0.8063 | 0.9736 |
| 0.85 | 0.7887 | 0.9952 |
| 0.9 | 0.785 | 1.0 |
| 0.95 | 0.785 | 1.0 |
| 0.97 | 0.7338 | 1.0 |
| 0.99 | 0.6512 | 1.0 |

### Validation split by source

The threshold was selected on all of these together. A model that recognised a source instead of a document type would show it here.

| source | n | accuracy | auto-accepted | accepted accuracy | errors auto-accepted |
|---|---|---|---|---|---|
| letters | 220 | 1.0 | 1.0 | 1.0 | 0 |
| synthetic | 600 | 1.0 | 1.0 | 1.0 | 0 |

### Each third-party source's own test split

Classification at the threshold above, for the source gates. Extraction doesn't depend on the classifier: see `docs/evaluation/external-<source>.md`.

| source | n | accuracy (95% CI) | auto-accepted | auto-accepted and wrong |
|---|---|---|---|---|
| letters | 349 | 1.0 (1.0–1.0) | 349 | 0 |

### Hardest test examples

| doc | true | predicted | confidence | template | tags |
|---|---|---|---|---|---|
| app-200540 | application | correspondence | 0.4037 | application_c | holdout, ocr_noise |
| app-200427 | application | correspondence | 0.4302 | application_c | holdout |
| app-200695 | application | correspondence | 0.4403 | application_c | holdout, ocr_noise |
| app-200323 | application | correspondence | 0.4447 | application_c | holdout |
| app-200681 | application | correspondence | 0.4451 | application_c | holdout |
| app-200698 | application | correspondence | 0.4562 | application_c | holdout, ocr_noise |
| app-200646 | application | application | 0.4587 | application_c | holdout |
| app-200749 | application | application | 0.4587 | application_c | holdout, ocr_noise |
| med-200055 | medical_certificate | correspondence | 0.4606 | medical_c | holdout, ocr_noise |
| app-200141 | application | application | 0.4608 | application_c | holdout |
| app-200340 | application | application | 0.4613 | application_c | holdout |
| app-200495 | application | correspondence | 0.4626 | application_c | holdout |
| app-200097 | application | correspondence | 0.4638 | application_c | holdout |
| app-200783 | application | application | 0.4661 | application_c | holdout |
| med-200297 | medical_certificate | medical_certificate | 0.4664 | medical_c | holdout |

## Field extraction (test split)

Exact match on normalized values. *Oracle type* uses the true document type (isolates extraction quality); *end-to-end* uses the predicted type.

| setting | precision | recall | F1 |
|---|---|---|---|
| oracle_type | 0.9813 | 0.9505 | 0.9657 |
| end_to_end | 0.9829 | 0.7898 | 0.8758 |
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
| classifier | 1.551 | 2.163 | 606.0 |
| extractor | 0.082 | 0.109 | 11556.9 |

Setup: single document, arm64 Darwin, Python 3.14.11, scikit-learn 1.9.1, 1 thread.

## Known limitations

* Synthetic data: templates and extraction rules share an author; real documents will show more layout variety, handwriting and scan artefacts.
* Extraction confidence is a heuristic score; only its *threshold* is evidence-based.
* Dates in `dd/mm/yyyy` form are assumed day-first (European convention).
* English-only text; Swedish documents would need retraining and Tesseract `swe` data.
