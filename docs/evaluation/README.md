# Evaluation evidence

Every number in this directory was **measured** by the training pipeline (`ml/training/train_classifier.py`) and exported unchanged with `scripts/export_evaluation.py`. CI retrains the synthetic-only release configuration (1.1.20) and fails if any documented value differs from the re-measured one (`scripts/check_evaluation.py`; tolerance 0.005; timings excluded). 1.2.1 is also trained on third-party data, which never reaches CI, so it is checked by hand with `make evaluation-check-external` after `make fetch-data external-ocr`. 1.2.1's report was measured with extractor `rules-1.3.0`; since `rules-1.4.0` (2026-12-11) a rebuild runs the new rules, so that check can no longer reproduce its extraction numbers (it hasn't been re-run). The original build is unchanged (its pretrained package was removed on 2026-12-20). The 1.0.0, 1.1.0 to 1.1.6 and 1.2.0 reports are kept exactly as released and are not re-checked: 1.0.0 and 1.1.0 to 1.1.6 used extractors the current code no longer contains, and 1.2.0 was trained without the vocabulary filter (see [Training on third-party data](#training-on-third-party-data-slice-4)).

| File | Content |
|---|---|
| `document-classifier-<v>.md` | Human-readable report: classification, calibration, thresholds, routing, slices, confusions, extraction |
| `document-classifier-<v>.json` | Model package metadata (dataset manifest with split hashes, thresholds, gate results, environment) and the full evaluation. For a model trained on third-party data, also the validation split by source and the classification of each source's test split (the source gates) |
| `external-cuad.md` / `.json` | The synthetic-only model (1.1.3) and its extractor on CUAD's 102 test contracts (third-party, CC BY 4.0): classification, routing, extraction of the fields that can be scored, and what could not be scored ([ADR 0011](../adr/0011-external-data-sources.md)) |
| `external-fatura.md` / `.json` | The synthetic-only model (1.1.3) and its extractor on FATURA's 2,000 held-out-layout invoice images (third-party, CC BY 4.0), read by the production OCR: the same sections, plus how often the OCR text contains each printed value, and results per layout |
| `external-vrdu.md` / `.json` | 1.1.3 and 1.2.1, each with its own extractor, on 157 real contracts, invoices and orders of US TV stations (third-party, CC BY 4.0): types recognised and auto-accepted, and contract fields, as [pre-registered](#real-broadcast-documents-vrdu-pre-registered) |
| `external-vrdu-1.1.4.md` / `.json` | The second use of the same 157 documents: 1.1.4 with the contract rules written because of the first ([result](#model-114-the-test-splits)) |
| `external-vrdu-reserve.md` / `.json` | 1.1.15 on VRDU's 181 reserve documents, measured once, and 1.2.1's type: contract fields against labels, invoice values checked indirectly ([result](#vrdus-reserve-result)) |
| `external-letters-1.1.18.md` / `.json` | The production model of the time, 1.1.18, on 349 real letters from 77 Swedish authorities (no copyright), measured once on 2026-12-20: type, auto-accepted, sender, pages ([result](external-letters.md#step-1-result-measured-once-on-2026-12-20)); date, reference number and subject against hand labels ([result](external-letters.md#step-2-result-measured-once-on-2026-12-20)) |
| `external-letters-1.1.19.md` / `.json` | 1.1.19 on the same 349 letters, measured once on 2026-12-20, after Swedish letter rules were developed on training letters and checked on 50 more ([result](external-letters.md#test-2026-12-20-model-1119)) |
| `receipt-totals.json` | The one check of new rules for totals on 349 receipts (SROIE, CC BY 4.0), counts only: it fails, so the rules aren't shipped ([plan and result](receipt-totals.md)) |
| `receipt-rehearsal.json` | The one rehearsal of a second attempt on 96 other receipts, counts only: it fails too ([result](receipt-totals.md#rehearsal-2026-12-22-fails)) |
| `receipt-fields.json` | `rules-1.25.0` for the type "receipt": shop, date and total on 96 receipts nobody had read, counted once, counts only: every limit holds ([rules and result](receipt-fields.md)) |
| `receipt-shops.json` | A receipt's shop compared with the shops approved before it, on the same 96 receipts, counted once on 2026-12-24, counts only: every limit holds ([plan and result](../architecture/receipt-shop-names.md#result-2026-12-24)) |
| `swedish-receipts.json`, `swedish-receipts-2.json` | `rules-1.27.0` on 200 made-up Swedish receipts by another author, read by the OCR: the first check on 2026-12-24 failed one of six limits, the second, on 200 new ones, holds all. Not real receipts ([plan and results](../architecture/swedish-receipts.md)) |
| `external-docile-1.1.20.md` / `.json` | The production model 1.1.20 on 500 real invoice-like documents in 204 layouts (DocILE, non-commercial terms), measured once on 2026-12-22: 27.2% of the labelled values right, 4.6% wrong without a flag, every document sent to review ([result](external-docile.md#result-2026-12-22-measured-once)) |
| `document-classifier-1.6.0.md` / `.json` | Trained on synthetic data and 1,091 letters from Swedish authorities, measured once on 2026-12-22. **Fails, not released:** it auto-accepts all 200 Swedish probe documents as letters ([result](external-letters.md#result-2026-12-22-fails)) |
| `document-classifier-1.8.0.md` / `.json` | 1.1.20's classifier with a receipt check in front of it, measured once on 2026-12-23. **Fails, not released:** no false alarm, but 82 of 110 made-up test receipts recognised where 80% were required ([result](../architecture/receipts.md#result-2026-12-23-one-gate-fails-so-180-isnt-released)) |
| `document-classifier-1.9.0.md` / `.json` | The second attempt, with parking tickets in training and two new held-out layouts, measured once on 2026-12-23. **Fails, not released:** again 82 of 110 ([result](../architecture/receipts.md#result-of-the-second-attempt-2026-12-23-fails-and-recognition-is-closed)) |
| `external-cuad-1.1.4.md` / `.json` | 1.1.4 on CUAD's 102 test contracts: the same numbers as 1.1.3's |
| `external-cuad-1.1.6.md`, `external-fatura-1.1.6.md` / `.json` | 1.1.6 on the test splits of CUAD and FATURA, with the [warnings about likely missed values](#warn-about-likely-misses-planned) |
| `transformer-<model>.md` / `.json` | The [transformer comparison](#transformer-comparison-pre-registered): two fine-tuned models on 1.1.3's data and gates, written by `ml/training/train_transformer.py`. An experiment; not re-checked in CI |
| `transformer-calibration-<model>.md` / `.json` | The [calibration follow-up](#follow-up-a-calibration-that-cant-collapse-bge-small-training-data-only) to that comparison, on training data only, written by `ml/training/transformer_calibration.py`. Not re-checked in CI |
| `vendor-model-left-out.json` | The [vendor model experiment](#step-2-result-run-once-on-2026-12-13-it-fails-and-no-model-is-released) on left-out layouts, counts only, written by `ml/training/train_vendor.py`. Not re-checked in CI |
| `review-load-1.1.20.md` / `.json` | Every reason for a review on the synthetic validation split, and whether anything was wrong, written by `scripts/measure_reviews.py` (`make review-load`) and checked in CI. What follows from it: [plan](unnecessary-reviews.md) |
| `review-load-1.1.19.md` / `.json` | The same for 1.1.19, with the same numbers. No longer checked |
| `review-load-1.1.18.md` / `.json` | The same for 1.1.18, with the same numbers. No longer checked |
| `review-load-1.1.17.md` / `.json` | The same for 1.1.17. No longer checked |
| `review-load-1.1.16.md` / `.json` | The same for 1.1.16. No longer checked |
| `review-load-1.1.15.md` / `.json` | The same for 1.1.15. No longer checked |
| `review-load-1.1.14.md` / `.json` | The same for 1.1.14. No longer checked |
| `review-load-1.1.13.md` / `.json` | The same for 1.1.13. No longer checked |
| `review-load-1.1.12.md` / `.json` | The same for 1.1.12. No longer checked |
| `review-load-1.1.11.md` / `.json` | The same for 1.1.11. No longer checked |
| `review-load-1.1.10.md` / `.json` | The same for 1.1.10. No longer checked |
| `review-load-1.1.9.md` / `.json` | The same for 1.1.9. No longer checked |
| `review-load-1.1.8.md` / `.json` | The same for 1.1.8. No longer checked |
| `review-load-1.1.7.md` / `.json` | The same for 1.1.7. No longer checked |
| `review-load-1.1.6.md` / `.json` | The same for 1.1.6, on which the plan was based. No longer checked |
| `new-layouts.json` | How many documents of a new layout the training needs before its type stops going to review, written by `ml/training/new_layouts.py`. [Result](unnecessary-reviews.md#step-4-how-many-examples-a-new-layout-needs-experiment-done-2026-12-14) |
| `new-layouts-name-filter.json` | The same experiment with names kept out of the model, as training on approved documents does since 2026-12-14. [Result](approved-documents-and-names.md#result-2026-12-14) |
| `ocr-language.json` | Swedish only against English and Swedish as the OCR's language, on training splits and synthetic pages (`scripts/compare_languages.py`). [Result](approved-documents-and-names.md#result-2026-12-15) |
| `second-reading.json` | Whether a second OCR reading shows which names were misread, on the US forms' training splits (`scripts/second_reading.py`). [Result](approved-documents-and-names.md#result-of-step-1-2026-12-14) |
| `second-reading-warning.json` | The warning built from it, through the OCR function and the extractor, on the same forms, with the time of the second reading (`scripts/check_second_reading.py`). [Result](approved-documents-and-names.md#result-of-step-2-2026-12-15-built-and-the-checks-pass) |
| `ocr-tesseract.md` / `.json` | OCR accuracy (character and word error rate) on rendered, degraded synthetic pages: scan-quality presets, configuration comparison, one-factor sweeps, confidence versus errors, and the effect on field extraction |

Reproduce:

```bash
python -m ml.training.train_classifier --version 0.9.0 --template-set v1 --out artifacts/models
python -m ml.training.train_classifier --version 1.1.20 --template-set v2 --out artifacts/models
python scripts/export_evaluation.py artifacts/models/document-classifier/1.1.20   # writes here
make ocr-eval                                                                    # OCR report; needs tesseract with English and Swedish data, about 12 minutes
make fetch-data external-ocr external-eval                                       # CUAD and FATURA reports; downloads about 710 MB once, OCR takes about 7 minutes
make train-external                                                              # 1.2.1, after fetch-data and external-ocr
make external-vrdu-ocr external-vrdu-eval                                        # VRDU report of 1.1.4; after fetch-data, with the 1.1.4 package kept from before 1.1.5
python scripts/export_evaluation.py artifacts/models/document-classifier/1.2.1
```

The OCR report is deterministic for a given Tesseract and Pillow version (both are recorded in it), but it is not checked in CI, which would need an exact version match. Its regression tests run in CI instead (`tests/ml/test_ocr_eval.py`).

## Third-party data (contracts)

[ADR 0011](../adr/0011-external-data-sources.md) adds licensed third-party data. The first source is [CUAD](https://www.atticusprojectai.org/cuad) (Hendrycks et al., NeurIPS 2021; CC BY 4.0): commercial contracts filed with the SEC. It is downloaded by checksum into the git-ignored `data/external/`, never committed. Its own test split (102 contracts) is used for measurement only; since slice 4, its training split also trains model 1.2.1.

Results for model 1.1.1, trained on synthetic data only ([full report](external-cuad.md)). Its classifier is the same as 1.0.0's and 1.1.0's; only the extractor differs. The last column is 1.2.1, which is also trained on CUAD's and FATURA's training splits (see [Training on third-party data](#training-on-third-party-data-slice-4)):

| | CUAD test (102 contracts) | Synthetic test | CUAD test, 1.2.1 |
|---|---|---|---|
| Contracts classified as contracts | 97.1% (95% CI 93.1–100%) | 100% | 100% |
| Auto-accepted at the classification threshold (0.971; 1.2.1: 0.967) | 0 (median confidence 0.879) | 71.9% of all documents | 99 of 102, none wrong |
| `start_date` recall / precision | 12.1% / 100% (33 scorable) | F1 0.9561 | same extractor |
| `party_a` correct / wrong and unflagged | 75 / 8 of 102 (1.0.0: 38 / 45) | F1 0.9664 | same extractor |
| `party_b` correct / wrong and unflagged | 53 / 5 of 102 (1.0.0: 6 / 59) | F1 0.958 | same extractor |

The synthetic numbers do not carry over to real contracts. Classification holds up but loses all its confidence. Dates are rarely found. The first measurement (1.0.0, extractor `rules-1.1.0`) found mostly wrong party names with high confidence, which are shown to a reviewer without a flag. Extractor `rules-1.2.0`, released in 1.1.0, reads parties from the preamble only (see [Extraction](#extraction)). It was developed on CUAD's 408 training contracts and measured once on the test split, with the result above. `end_date`, `contract_number` and `contract_value` cannot be scored on CUAD (its annotations are clauses, not values; the report lists every exclusion).

## Third-party data (invoices)

The second source is [FATURA](https://zenodo.org/records/10371464) (Limam et al., 2023; CC BY 4.0): 10,000 invoice images generated by other authors from 50 layouts. Its own split holds out 10 layouts (2,000 images), which are read by the production OCR and used for measurement only ([full report](external-fatura.md)). A fixed sample of 800 images from its 40 training layouts is used for rule development and, since slice 4, to train 1.2.1:

| | FATURA test (2,000 invoices, 10 unseen layouts), 1.1.1 | Synthetic test | FATURA test, 1.2.1 |
|---|---|---|---|
| Invoices classified as invoices | 98.8% (95% CI 98.2–99.2%; 1.1.0 on the earlier OCR: 98.0%) | 100% | 100% |
| Auto-accepted at the classification threshold (0.971; 1.2.1: 0.967) | 0 (median confidence 0.865) | 71.9% of all documents | 2,000, none wrong |

| Field: correct / wrong and unflagged / correct but flagged | `rules-1.2.0`, earlier OCR | `rules-1.3.0`, current OCR | Printed value in the OCR text (earlier → current OCR) | Synthetic test F1 (`rules-1.3.0`) |
|---|---|---|---|---|
| `invoice_number` (1,600) | 43.8% / 228 / – | 86.4% / 9 / 43 | 64.5% → 87.4% | 0.9538 |
| `invoice_date` (2,000) | 0% / 0 / – | 90.6% / 0 / 3 | 87.5% → 91.5% | 0.9875 |
| `due_date` (1,400) | 0% / 0 / – | 99.1% / 9 / 0 | 93.6% → 99.1% | 0.9736 |
| `vendor_name` (1,800) | 0% / 0 / – | 47.2% / 1 / 0 | 91.0% → 94.9% | 0.9221 |
| `total_amount` (1,800) | 76.6% / 175 / – | 99.8% / 0 / 11 | 95.0% → 99.8% | 0.977 |
| `currency` (1,191 scorable) | 97.0% / 36 / – | 100% / 0 / 0 | – | 0.9917 |

With `rules-1.2.0`, dates and vendor names were never found: the parser didn't read `14-Apr-2022`, and the vendor rules expected a label or a Nordic, UK or German company suffix. Wrong invoice numbers came mostly from OCR misreading characters in these low-resolution images, and wrong totals from the rules.

Two things changed between the columns, both developed on FATURA's 800-image training sample only ([ADR 0011](../adr/0011-external-data-sources.md)):

- **Extractor `rules-1.3.0`**: the date formats, vendor names by legal form or letterhead, total labels, currency codes over symbols, and review hints for a word read with low OCR confidence, a total with both a symbol and a code (`$22.34 EUR`, where `$` was a `5`), and a total far from the subtotal.
- **OCR of small images** ([ADR 0004](../adr/0004-ocr-engine.md)): FATURA's images are about 72 dpi. An image under 1,600 px is now also read upscaled, and the more confident reading is kept. Most remaining invoice-number errors had been characters the OCR misread; the share of printed invoice numbers found intact in the OCR text rose from 64.5% to 87.4%.

The test split has been measured five times for extraction: with `rules-1.2.0`, with an earlier state of `rules-1.3.0` on the earlier OCR (ADR 0011 records it), with the result above, again with 1.1.2 (`rules-1.4.0`, the same numbers), and with 1.1.3 on English and Swedish OCR (below). `vendor_name` is still found in under half of the documents: on four of the ten test layouts the rules find 0, 0, 16 and 50 of 200 (the report lists each layout). Missing values are flagged. FATURA is generated, not scanned, so this is evidence about unseen layouts, not about real invoices.

**Fifth measurement: model 1.1.3, extractor `rules-1.5.0`, OCR with English and Swedish data (2026-12-11).** The test images were read again with `eng+swe` ([ADR 0004](../adr/0004-ocr-engine.md)) and measured once ([full report](external-fatura.md)). Classification hardly moves: 98.7% invoices (98.75% before; one more called correspondence), none auto-accepted. Extraction, given the type (correct / wrong and unflagged / correct but flagged):

| Field | English OCR, `rules-1.4.0` (1.1.2) | English + Swedish OCR, `rules-1.5.0` (1.1.3) |
|---|---|---|
| `invoice_number` (1,600) | 86.4% / 9 / 43 | 86.3% / 17 / 37 |
| `invoice_date` (2,000) | 90.6% / 0 / 3 | 90.6% / 1 / 3 |
| `due_date` (1,400) | 99.1% / 9 / 0 | 98.8% / 8 / 0 |
| `vendor_name` (1,800) | 47.2% / 1 / 0 | 47.3% / 1 / 0 |
| `total_amount` (1,800) | 99.8% / 0 / 11 | 99.2% / 12 / 20 |
| `currency` (1,191 scorable) | 100% / 0 / 0 | 100% / 0 / 0 |

This is the price of reading Swedish, and it is larger on the test layouts than on the training sample (`total_amount` 3 wrong and unflagged there, invoice numbers 13 against 6). The 12 wrong totals are on four layouts (template-25 and template-50 five each, template-7 and template-12 one each). A total is now also found on 59 of the 200 template-39 invoices, whose gold data has no total (before: 0); whether they print one wasn't checked, since that would mean reading test documents. The rules weren't changed after this measurement.

## Third-party data (medical certificates and applications, slice 3)

US federal blank forms filled with synthetic values (`ml/datasets/forms.py`, [ADR 0011](../adr/0011-external-data-sources.md)), public domain, downloaded by hand where the agency refuses scripts and pinned by SHA-256. Each form is filled with synthetic names and dates plus values the extractor must not take (an employer's date, a date of birth, a next of kin's or a parent's name, a certificate's expiry date), rendered as a clean 200 dpi scan of the pages someone would submit, and read by the production OCR in the worker image (`make external-forms`). Forms are held out by family, decided before any measurement; test forms have 100 instances, training forms 40:

| | Training | Test |
|---|---|---|
| Medical certificates (`us-medical-forms`) | DOL FMLA certifications WH-380-E, WH-380-F, WH-385; VA 21-2680 and three Disability Benefits Questionnaires (back, diabetes, hand) | DOL workers' compensation CA-17, CA-20; DOT commercial-driver MCSA-5875 (examination report), MCSA-5876 (certificate) |
| Applications (`us-application-forms`) | SSA SS-5; IRS SS-4, W-7 | SSA SSA-16; VA 10-10EZ, 21-526EZ |

The VA's forms are medical certificates in training and applications in test: no model has been trained on them yet, but a model that is will show whether it learned the agency or the type.

**Fourth measurement (model 1.1.3, extractor `rules-1.5.0`, OCR with English and Swedish data, 2026-12-11).** The test forms were read again with `eng+swe` and measured once. Classification is as in the third measurement: none of the 900 forms auto-accepted, 80% of the applications and 7 of 400 medical forms recognised (9 more medical forms called correspondence instead of applications). Extraction: `physician_name` 50 correct (46 before), 2 wrong and unflagged (3), precision 94.3% (86.8%); every other field as below. `patient_name` and `applicant_name` stay at 0 correct and 0 wrong and unflagged on the test layouts. The Swedish model's gain is on the layouts the rules know ([rules-1.5.0](#rules-150-english-and-swedish-ocr-model-113)).

**Third measurement (model 1.1.2, extractor `rules-1.4.0`, 2026-12-11).** Measured once on the test forms, now with all nine test families (reports since replaced by the fourth measurement's: [medical](external-us-medical-forms.md), [applications](external-us-application-forms.md)); see [rules-1.4.0](#rules-140-us-forms-model-112) for how the rules were made. 1.1.2 has 1.1.1's classifier, so its classification of the seven earlier test forms is the table below; it also recognises all 100 SF-424 and all 100 FSA-2001 and auto-accepts none of the 900 test forms. Extraction, given the correct type:

| Field (test forms) | Correct | Wrong, unflagged | `rules-1.3.0` (second measurement) |
|---|---|---|---|
| `patient_name` (400) | 0 | **0** | 0 correct, 96 wrong unflagged |
| `physician_name` (300) | 46 (CA-20 20, MCSA-5876 26), precision 86.8% | 3 | 0 |
| `issue_date` (400), `incapacity_from` (100) | 0 | 0 | 0 |
| `applicant_name` (400; SF-424 not scored) | 0 | **0** | 0 correct, 178 wrong unflagged of 300 |
| `application_date` (500) | 21 (all FSA-2001), precision 100% | 0 | 0 |

The rules were written for the training forms' layouts and barely transfer to the held-out ones. What they do change is safety: on the 900 test forms 3 names or dates are wrong without a flag, all physician names, where `rules-1.3.0` had 274 on the 700 forms measured then.

**Second measurement (generator `forms-2`, 2026-12-10).** Measured once on the test forms with both released models (reports with 1.1.1, since replaced by the third measurement's: [medical](external-us-medical-forms.md), [applications](external-us-application-forms.md); 1.2.1's numbers are recorded here):

| Test form (100 each) | 1.1.1 recognised | 1.1.1 auto-accepted | 1.2.1 predicted | 1.2.1 auto-accepted |
|---|---|---|---|---|
| CA-17 | 0 | 0 | contract | 0 |
| CA-20 | 7 | 0 | contract | 0 |
| MCSA-5875 | 0 | 0 | contract | **100, all wrong** |
| MCSA-5876 | 0 | 0 | contract | 0 |
| SSA-16 | 0 | 0 | contract | **100, all wrong** |
| VA 10-10EZ | 100 | 0 | contract | **100, all wrong** |
| VA 21-526EZ | 100 | 0 | contract | **100, all wrong** |

- 1.1.1 calls the medical forms applications (342 of 400) or correspondence (51), median confidence 0.50, and recognises both VA applications but sends them to review (median confidence 0.597 over the application forms, threshold 0.971). It auto-accepts nothing.
- **1.2.1 calls every one of the 700 test forms a contract and auto-accepts 400 of them, all wrong**: every application (all above its threshold of 0.967; 10th to 90th percentile 0.970–0.972) and every MCSA-5875. It fails the [unseen-source gate](#training-on-third-party-data-slice-4) on both sets.

**First measurement (generator `forms-1`, three test forms, 2026-12-10).** CA-17 and CA-20 (200) and SSA-16 (100), filled with other synthetic values ([medical](external-dol-medical.md), [applications](external-ssa-applications.md)): 1.1.1 recognised 4 of 200 medical forms and no SSA-16, auto-accepting none (highest confidence 0.632 and 0.60); 1.2.1 called all 300 contracts and auto-accepted the 100 SSA-16 forms (0.9708–0.9711), the medical forms staying below its threshold (highest 0.957). On the FMLA training forms, used for development only, 1.2.1 auto-accepted all 120 as contracts; 1.1.1 recognised WH-380-E and WH-380-F (80 of 80) but not WH-385, and auto-accepted none.

**1.2.1 auto-accepts US government forms as contracts.** This is the source shortcut that slice 4's test splits couldn't rule out: CUAD is 1.2.1's only US-English text, and it learned "US legal and administrative English" as much as "contract". The second measurement shows it on four agencies' forms (DOL, DOT, SSA, VA). The forms' training split is there for a model trained on these types.

**Extraction in the second measurement (`rules-1.3.0`, the same rules for both models, given the correct type):** nothing correct on any test form. Dates are in the OCR text (100% on the medical forms, 58% on the applications, where several are typed into separate month, day and year boxes) but written mm/dd/yyyy after US labels the rules don't know, so they are missing and flagged, none wrong. Names are the exception: **`patient_name` is wrong and unflagged on 96 of 400 medical forms and `applicant_name` on 178 of 300 applications** (80 of 100 SSA-16 forms in the first measurement). The cause has to be found on the training forms, not on these.

Limits: seven test forms from four families, so the classification evidence is about seven forms, not 700 independent documents. Typed values on clean scans: no handwriting, skew, stamps or ticked checkboxes.

## Training on third-party data (slice 4)

Model 1.2.1 has 1.1.1's algorithm and synthetic data, plus CUAD's and FATURA's training splits (`ml/datasets/combined.py`, [report](document-classifier-1.2.1.md)). Each source's documents are divided by group, contract or template, into train and validation, so validation measures groups the model hasn't seen; the test splits are untouched. The synthetic test split is still the test split of the quality gates.

| | 1.1.1 (synthetic only) | 1.2.1 (plus CUAD and FATURA training splits) |
|---|---|---|
| Training / validation documents | 1,800 / 600 | 2,766 / 842 (CUAD 326 / 82 contracts, FATURA 640 / 160 from 8 held-out templates) |
| Classification threshold (selected on validation) | 0.971 | 0.967 |
| Synthetic test: macro-F1, review rate, ECE | 1.0, 28.1%, 0.0671 | 1.0, 28.1%, 0.0764 |
| CUAD test: recognised, auto-accepted | 97.1%, 0 of 102 | 100%, 99 of 102 |
| FATURA test: recognised, auto-accepted | 98.8%, 0 of 2,000 | 100%, 2,000 of 2,000 |
| FATURA template 49: recognised | 176 of 200 | 200 of 200 |
| Auto-accepted and wrong, on any test split | 0 | 0 |

Read these with three limits in mind:

- **Each source contains one document type.** All of FATURA is invoices and all of CUAD is contracts, so 100% on their test splits can't tell a model that recognises an invoice from one that recognises FATURA's generator. As a check, 100 synthetic documents of all five types were rendered, read by the production OCR at four scan qualities and classified by 1.1.1, 1.2.0 and 1.2.1: no document changed its type or its auto-acceptance (a development check, not a test split).
- **The test layouts are new, the sources aren't.** FATURA's test templates come from the same generator as its training templates, and CUAD's test contracts from the same SEC filings, so these are in-source results. Real invoices and contracts from other sources haven't been measured.
- **Application, medical certificate and correspondence** have no third-party data, so 1.2.1 is still synthetic-only for them.

1.2.1 can't be rebuilt by CI or by a fresh install, because the third-party data is never committed. The bootstrap therefore still trains the synthetic-only 1.1.1, and a deployment upgrades to 1.2.1 by hand ([runbook](../operations/runbook.md#model-operations)).

**Names in the vocabulary: 1.2.0 withdrawn.** A model's word vocabulary (words and word pairs from its training text) can be read by anyone who opens the model file. 1.2.0's held real people's names from CUAD's signature blocks: of the 873 names that signature-style patterns find in CUAD's training text, 5 were in the vocabulary as first and last name (counted without printing them; an earlier count of 8 included 3 ordinary phrases that the contracts also write in lower case). 1.2.0 therefore must not be distributed; its report is kept as the record. 1.2.1 keeps name-like third-party terms out of the vocabulary (`ml/classification/vocabulary.py`): any term containing a word that the third-party text doesn't write as a plain lower-case word at least 3 times, or a word from an email or web address, unless the synthetic text has the term. This excluded 149,627 terms before the 40,000 most frequent were chosen. The same check then finds no person's name: the 17 first-and-last pairs that remain are job titles ("chief executive") and two ordinary phrases the contracts also write in lower case, and the 53 single name words are ordinary words (written in lower case at least 3 times, most of them dozens of times). Limits: the check finds names by their position in signature blocks, notices and salutations, so it is a strong check of the filter, not a proof; character n-grams (3–5 letters inside a word) can still hold a whole name of up to 5 letters, but not a first and last name together. 1.2.1 was trained twice, with a first and a final version of the rule; both measured 100% on each source's test split and auto-accepted 99 of 102 contracts and all 2,000 invoices.

**Pretrained package.** 1.2.1 was built as a release archive and pinned by SHA-256 in `ml/releases.py`, so a deployment could fetch it instead of building it. The release was removed on 2026-12-20 ([ADR 0006](../adr/0006-model-registry-and-reproducible-evaluation.md)); 1.2.1 is now built with `make train-external`. `scripts/build_model_release.py` builds the archive only from a package that passed its gates, matches its published evidence and passes the name check (`names_in_vocabulary`, which refuses the unfiltered 1.2.0 with 5 names). The archive includes a NOTICE crediting CUAD and FATURA under CC BY 4.0 and is byte-reproducible from the package; the model file itself is not reproducible from training, so the pin identifies this build.

**Source gates.** The synthetic gates say little about a model trained on a source's training split, so a model trained on third-party data must also pass, on each source's own test split: class accuracy ≥ 0.95 and no auto-accepted wrong type (`source_gates` in `ml/training/quality_gates.json`; promotion is refused otherwise). The values were chosen after 1.2.0's test results had been seen, as a floor that a future model must not fall below, and are recorded here for that reason. A source that a model was trained on but which wasn't measured fails its gates. Classification only: extraction is the same rules for every model, and its results per source are in the reports above.

**Unseen-source gate (added 2026-12-10, after slice 3).** A model trained on third-party data must also auto-accept no wrong type on the test split of every external source it was *not* trained on (`unseen_source_gates`): today the filled US forms for a model trained on CUAD and FATURA. It need not recognise those types, only send them to review. A source whose data is missing or doesn't match its pins fails the gate. The training run records the results in the package's `metadata.json` (`unseen_source_tests`) and in its report, not in `evaluation.json`, so 1.2.1's published evidence still reproduces. The gate was added because of 1.2.1's measured result on SSA-16 (100 of 100 auto-accepted as contracts), and 1.2.1 fails it: rebuilt with `make train-external`, it can no longer be registered. The original 1.2.1 build was gated before this gate existed and its metadata still says it passed. Since 2026-12-11 the registry re-checks the recorded results against the current gates file and counts a missing result as failed, so the original build can still be registered but not promoted ([ADR 0006](../adr/0006-model-registry-and-reproducible-evaluation.md), [runbook](../operations/runbook.md)). Synthetic-only models such as 1.1.1 are trained in CI without third-party data and aren't gated this way; their results on every source are in the reports above, and 1.1.1 auto-accepts no wrong type on any of them.

**1.3.0: trained on the filled forms too. It failed its gates and is not released (2026-12-10).** It has 1.2.1's configuration, plus the forms' training splits divided by form (`make train-forms`, [report](document-classifier-1.3.0.md)): medical certificates 240 training / 40 validation documents (VA 21-2680 held out), applications 80 / 40 (W-7 held out). It was trained once and measured once on every external test split:

| Test split | Predicted | Auto-accepted | Auto-accepted and wrong |
|---|---|---|---|
| CUAD (102) | contract 101, invoice 1 | 100 | 0 |
| FATURA (2,000) | invoice 2,000 | 2,000 | 0 |
| Medical forms: CA-17, CA-20, MCSA-5875, MCSA-5876 (400) | medical_certificate 400 | 280 | 0 |
| Application forms: SSA-16, VA 10-10EZ, VA 21-526EZ (300) | **medical_certificate 300** | 0 | 0 |

- **It fails `us-application-forms_test_accuracy`** (0.0 against 0.95), so `register-model` refuses it. Every other gate passes, and it auto-accepts no wrong type anywhere.
- **It recognises every held-out medical form**, from two families it never saw (DOL workers' compensation, DOT commercial drivers), and **no held-out application**: all 300 are called medical certificates, with low confidence (median 0.565, threshold 0.922), so none is auto-accepted.
- **The shortcut moved instead of going away.** 1.2.1 read US federal forms as contracts; 1.3.0, trained on three times as many medical-certificate forms as application forms (240 and 80), reads them as medical certificates. The VA's applications show it as the split was designed to: the model saw VA forms only as medical certificates. SSA-16 shows it too.
- **Validation didn't catch it.** Its held-out application form, W-7, is an IRS form like SS-4 in training, and was recognised 100%. Holding out by form within a family is weaker evidence than the test split's whole families.
- Its classification threshold, selected on validation, is 0.922 (1.2.1: 0.967), and its synthetic review rate is 17.3% (28.1%).

Anything changed now (more application forms, balancing the types, holding out by family in validation) is designed after seeing these test results. A model measured on the same test forms afterwards must say so, as the [gate change before 1.0.0](#how-100-came-about-read-this-before-quoting-its-numbers) does; adding application forms held out before measuring keeps a clean test.

**1.4.0: more application forms, validation by family. It passes every external gate and fails a synthetic one, so it is not released either (2026-12-10).** Designed after 1.3.0's test results, as disclosed above. Five application forms from three agencies no model had seen were added for training: OPM's two retirement applications (SF 3107, SF 2801), SBA's disaster home loan application (Form 5C) and borrower information form (Form 1919), and CMS's Medicare Part B application (CMS-40B). Two new test families were held out before any model was measured on them: the FAA's edition of the SF-424 (application for federal assistance) and USDA's FSA-2001 (request for direct loan assistance). Validation now holds out a whole application family, since there are five (`MIN_FAMILIES` in `ml/datasets/combined.py`): it drew SSA's SS-5. The medical certificates have two training families and stay divided by form. Training documents: applications 280 + 40 validation (1.3.0: 80 + 40), medical certificates 240 + 40. Trained once and measured once (`make train-forms`, [report](document-classifier-1.4.0.md)):

| Test split | Predicted | Auto-accepted | Auto-accepted and wrong |
|---|---|---|---|
| CUAD (102) | contract 102 | 101 | 0 |
| FATURA (2,000) | invoice 2,000 | 2,000 | 0 |
| Medical forms (400) | medical_certificate 400 | 300 (MCSA-5876: 0 of 100) | 0 |
| Application forms (500) | application 500 | 300 | 0 |
| of which SF-424, new (100) | application 100 | 100 | 0 |
| of which FSA-2001, new (100) | application 100 | 0 | 0 |
| of which SSA-16 and the VA applications (300) | application 300 | 200 (VA 21-526EZ: 0 of 100) | 0 |
| Synthetic (800) | 36 of 164 applications called medical certificates | 86.8% (review rate 13.3%) | 0 |

- **It fails `test_min_class_recall`** on the synthetic test split: application recall 0.7805 against 0.8. All 36 misclassified applications are in synthetic layouts held out from training (held-out-layout accuracy 0.84; seen layouts 1.0), and none is auto-accepted (accepted accuracy 1.0). Synthetic validation has no held-out layouts, so it showed nothing; the cause isn't established.
- **Every external gate passes.** All 900 held-out US forms get their type, including both new families, which no earlier design decision had seen: SF-424 100 of 100 (all auto-accepted), FSA-2001 100 of 100 (none auto-accepted). SSA-16 and the VA's applications, on which 1.3.0's failure was observed, are recognised too, but they no longer count as a clean test.
- **Extraction is unchanged** (`rules-1.3.0`): nothing correct on the forms. `applicant_name` is wrong and unflagged on 278 of 400 applications, and `application_date` on 5 of 500, all five with day and month swapped.
- Its classification threshold is 0.847 (1.3.0: 0.922). Its synthetic ECE is 0.0391, overconfidence error 0.0092, macro-F1 0.9423, end-to-end extraction micro-F1 0.9467.

1.3.0 can't be rebuilt from the current code: its application training split had three forms, and the set now has eight. The reports of 1.1.1 on the forms ([external-us-application-forms.md](external-us-application-forms.md)) cover the three earlier application test forms; the set now has five, and 1.1.1 and 1.2.1 haven't been measured on SF-424 or FSA-2001.

**Left-out-layout gate (added 2026-12-10, after 1.4.0).** Diagnosing 1.4.0's failure without its test split: each synthetic *training* layout is left out of train and validation in turn, the model is trained without it exactly as a release is, and the layout's documents are classified at that model's threshold (`ml/training/left_out_layouts.py`; the test split and its held-out layouts aren't used). A model trained on third-party data must auto-accept no wrong type on any left-out layout (`layout_gates`); a synthetic-only model runs it with `--left-out-layouts`. Measured on three training configurations:

| Configuration | Left-out documents auto-accepted and wrong | Gate |
|---|---|---|
| 1.1.1 (synthetic only) | 0 | passes |
| 1.2.1 (plus CUAD and FATURA) | 0 | passes |
| 1.4.0 (plus CUAD, FATURA and both form sets) | 255: application layout b, 174 of 176 as medical certificates; letter layout b, 81 of 265 as contracts | **fails** |

- **Unseen synthetic layouts are often misread in every configuration.** With layout b left out, the applications for health-related services (sickness benefit, disability support, home care) are called medical certificates by all of them. 1.1.1 and 1.2.1 are unsure of these (median confidence 0.58 and 0.62, thresholds 0.97 and 0.965) and send them all to review.
- **1.4.0's configuration is sure of them.** Median confidence 0.969 against a threshold of 0.86. The threshold is selected on validation, which holds only layouts the model trained on, and its thresholds fall as easy third-party documents are added (0.97 synthetic only, 0.922 for 1.3.0, 0.847 for 1.4.0). The same layout left out with CUAD and FATURA only, or with the form sets only, isn't auto-accepted. That the low threshold is the cause is a reading of these numbers, not yet a measurement.
- **The forms help recognition.** With all four sources, every left-out medical-certificate layout is recognised (synthetic only: 31 of 304); the failure is in auto-accepting what it gets wrong.
- 1.4.0's synthetic test errors (36 applications in layout c, held out for test) weren't auto-accepted; this gate shows that its configuration can auto-accept a whole layout it hasn't seen. The published 1.1.1 and 1.2.1 packages were gated before this gate existed and pass it.

**After 1.4.0: diagnosis and attempted fixes (2026-12-10; training data only; nothing released).** Everything here was designed after 1.4.0's test results and measured on the training and validation splits only: no test split was read and no model was trained for release. Every configuration below has all four sources in training unless it says otherwise.

*The cause: calibration.* Application layout b left out of train and validation, by training data:

| Training data | Median confidence on application b | Auto-accepted and wrong (of 176) |
|---|---|---|
| synthetic only | 0.575 | 0 |
| all four sources | 0.969 | 174 |
| all four except the medical forms | 0.555 | 0 |
| all four except the application forms | 0.945 | 159 |
| both form sets only | 0.939 | 174 |
| the medical forms only | 0.861 | 0 (threshold 0.967) |

- The same terms push these applications toward medical certificate in every configuration ("incapacity for work", "physician", "medical certificate", "period of"), and the uncalibrated model is never sure of them (median top probability 0.40–0.59).
- The per-class sigmoid is fitted on validation, whose only third-party medical certificates are 40 fills of one form (DBQ-DIABETES). They all score 1.49–1.56 for medical certificate (synthetic certificates: 4.4–5.6), and no other validation document scores above −0.21. The fitted sigmoid puts its midpoint at 0.69 (2.6 without the medical forms), so application b, at about 1.25, gets 0.86 for that class, then 0.97 after the classes are normalised.

*Attempted fixes*, by the left-out-layout gate (auto-accepted and wrong; 0 passes), with the threshold selected on validation, or on validation plus every other layout's left-out documents (`--threshold-on left-out-layouts`, so a layout never sets its own threshold):

| Template set | Calibration | Threshold on validation | On validation and left-out layouts | Failing layout (second) |
|---|---|---|---|---|
| v2 (1.4.0) | sigmoid, all of validation | 255 | 174 | application b |
| v2 | sigmoid, each validation group weighing 1 | 748 | 165 | letter b |
| v2 | sigmoid, group weights scaled to the document count | 341 | 163 | application b |
| v2 | sigmoid, synthetic validation only | 326 | 81 | letter b |
| v2 | temperature, all of validation | 305 | 81 | letter b |
| v3 | sigmoid, all of validation | 89 | 60 | application b (59) |
| v3 | sigmoid, synthetic validation only | 293 | 105 | letter f |
| v3 | temperature, all of validation | 259 | 93 | letter f (91) |

- **Group weights** made each form or layout count once in calibration. Platt scaling smooths its targets by each class's total weight, so weights of 1 per group capped every probability near the middle and changed the predicted type: recognition of letter layout a fell from 134 of 274 to 0. Scaled to the document count, the gap between the single form and everything else stayed empty. Removed from the code.
- **Template set v3** adds two training layouts per type (`ml/datasets/synthetic.py`) that spread the confusions found here over several layouts and types: health vocabulary in an application form, an invoice, a contract and a letter, an application written as a letter, and an e-mail about other document types. The test split is unchanged, and v2's documents are drawn exactly as before (dataset version unchanged). It helps most, from 255 to 89, but doesn't pass.
- In every configuration, one layout fails the second policy: the model trained without it is confidently wrong on it, and no other layout's left-out documents raise its threshold. Which layout depends on the data and the calibration. The synthetic-only configurations pass because the model is unsure of every unseen layout and their thresholds are about 0.97; with the forms in training, some layout is always more confidently wrong than any other layout's left-out documents.

*A novelty guard*: a document goes to review when its highest cosine similarity to any training document (the classifier's own TF-IDF features) is below the 1st percentile of validation documents' similarity, over all documents or per predicted type. Fixed before any result was seen; v2 unless stated:

| | Without | One cut-off | Per type |
|---|---|---|---|
| Left-out-layout gate, 1.1.1's data / 1.2.1's | 0 / 0 | 0 / 0 | 0 / 0 |
| Left-out-layout gate, 1.4.0's data | 255 | 45 | 24 |
| Left-out-layout gate, v3 with all four sources | 89 | 55 | 34 |
| 1.2.1's data, the medical forms' training split (280, unseen source) | 240 | 0 | 27 |
| 1.2.1's data, the application forms' training split (320, unseen source) | 120 | 80 | 80 |
| Validation documents no longer auto-accepted | – | about 1% | about 1% |

Synthetic-only, the cut-off is high (0.57) and unseen layouts score well below it (about 0.30–0.36). Third-party validation documents are themselves unseen contracts and forms, so the cut-off falls to about 0.35: on this measure, a new layout of a known type looks like a new document from a known source. A higher cut-off would be set against the gate it is meant to pass; there are no real documents to set it with.

*Outcome.* No 1.5.0 is trained, and no test split was measured for any of this. The threshold policy, `--calibrate-on synthetic`, `--calibration temperature` and template set v3 stay as options that no released model uses; `python -m ml.training.left_out_layouts --external cuad,fatura,us-medical-forms,us-application-forms` with `--template-set`, `--calibrate-on`, `--calibration` and `--threshold-on` reproduces each row of the second table. The source ablations, the calibrator inspection and the novelty guard were scratch scripts and are not in the repository. Of the released models, only 1.1.1 passes every current gate, and the deployment this project runs on was switched back to it from 1.2.1 ([runbook](../operations/runbook.md)).

**Pre-registration: more form families (1.5.0). Written on 2026-12-10, before any fill code was written and before any model was trained or measured on these forms.** It is itself designed after 1.3.0's and 1.4.0's test results; what it fixes in advance is everything from here on.

*Why.* The diagnosis above found the failure in calibration and threshold selection, which are fitted on validation, and validation's third-party part was fills of one or two forms. Fills of one form are one piece of evidence, so the remedy tried here is more distinct form families: validation gets whole families of both types, from agencies that appear in no other split.

*Forms.* Fifteen new public-domain US federal forms were downloaded on 2026-12-10, some by hand through a browser where the agency refuses scripts. Each has fillable fields and no copyright, licence or trademark notice. Ten are used:

- **Medical certificates:** CMS's certificates of medical necessity CMS-484 and CMS-847; GSA's SF 88 (report of medical examination); OPM's OF 178 (certificate of medical examination); USCIS's I-693 (report of immigration medical examination); NRC Form 396 (certification of medical examination).
- **Applications:** USCIS's I-90 (application to replace a permanent resident card); NRC Form 398 (personal qualification statement, an operator licence application); FWS Form 3-200-60 (wildlife permit application); the Department of Education's total and permanent disability discharge application, applicant pages only (its physician's certification section is left out).
- **Decided:** a certificate of medical necessity counts as a medical certificate (the product owner's decision, 2026-12-10). It certifies a need for equipment rather than incapacity, so its incapacity fields are excluded from extraction scoring.
- **Not used:** DOL's CM-911 (an application from OWCP, whose medical forms are a test family) and SSA-4814 (a medical report from SSA, whose SSA-16 is a test application family). Training on them would change what those test families measure. Also not used: OWCP-5c (a test family's agency), DD 2808 and USPTO's application data sheet (XFA-only, so they can't be filled), CMS-846, CMS-848, HUD-52515 and FEMA's flood insurance application (no form fields), and SF 93 (a medical history the patient fills in, not a certificate).
- **Dropped while the fill code was written, before any form was filled or measured:** CMS-849 and SF 3112C, which this pre-registration first listed. CMS-849 has no field for the patient's or the physician's name. In SF 3112C only the applicant's identifying section can be filled; the physician answers on separate pages. The split and the criterion are otherwise as first written.

*Split, by agency.* No agency is in two of the new splits. The existing test families are unchanged.

| Split | Medical certificates | Applications |
|---|---|---|
| Train | DOL WHD FMLA forms, VA examination forms (both as before); OPM (OF 178); CMS certificates of medical necessity (CMS-484, CMS-847) | SS-5, IRS, OPM retirement, SBA, CMS-40B (all as before); Department of Education |
| Validation (new) | NRC 396, USCIS I-693, SF 88 | NRC 398, USCIS I-90, FWS 3-200-60 |
| Test (unchanged) | DOL OWCP FECA, DOT FMCSA | SSA-16, VA, SF-424, USDA FSA-2001 |

USCIS and NRC each have one form of each type in validation, so calibration and the threshold see the same agency's forms under different labels. Each training and validation form is filled 40 times and each test form 100 times, as before. The forms' validation families replace the seeded division of their training split.

*New gate: left-out families.* The left-out-layout gate, applied to the forms: each training family of each form set is left out of train and validation in turn, a model is trained without it exactly as a release is, and its documents are classified at that model's threshold. A model trained on the forms must auto-accept no wrong type on any of them (`family_gates`). Training data only.

*Configuration.* Training starts from the released defaults: template set v2, sigmoid calibration on all of validation, threshold selected on validation. It may be changed only on evidence from the training and validation splits (the gates that use them), and every configuration tried is recorded here with its gate results, whether or not it passes.

*Success criterion*, fixed now:

1. **The training-data gates pass first:** the synthetic gates, `layout_gates` and the new `family_gates`. Until a configuration passes them, no test split is read.
2. **Then trained once and measured once** on every test split. 1.5.0 counts as better than 1.1.1 only if all of the following hold:
   - it passes every gate in `quality_gates.json`, including the source gates (accuracy ≥ 0.95 on each form set's test split) and the unseen-source gates;
   - it auto-accepts no wrong type on any test split;
   - it auto-accepts at least one held-out test form, where 1.1.1 auto-accepts none.
3. **If it fails,** the result is recorded here and nothing is released, as with 1.3.0 and 1.4.0.

*Limits, stated in advance:*
- **The test families aren't fresh.** 1.3.0 and 1.4.0 were measured on them, and SSA-16 and the VA applications shaped 1.4.0's design, so a pass is weaker evidence than a first measurement would be. This is reported next to the result.
- **Synthetic fills of real forms aren't real documents.** A pass says nothing about real scans, handwriting or other countries' forms.

*Configurations tried (stage 1, training data only; no test split was read):*

| # | Configuration | Synthetic gates | `layout_gates` (wrong auto-accepted) | `family_gates` (wrong auto-accepted) | Result |
|---|---|---|---|---|---|
| 1 | Released defaults: CUAD, FATURA and both form sets; template set v2; sigmoid calibration on all of validation; threshold on validation (0.698) | pass | 287 | 0 | **fails** |

Configuration 1, measured on 2026-12-11:
- **Families:** every left-out training family is recognised, all of its documents correct, and nothing wrong is auto-accepted. This covers CMS-40B, the Education application, IRS, OPM retirement, SBA and SS-5 among the applications, and the CMS certificates of medical necessity, the FMLA forms, OF 178 and the VA forms among the medical certificates. The new validation families are all classified correctly (240 of 240).
- **Layouts:** the left-out synthetic layouts fail as they did for 1.4.0, at lower thresholds (about 0.70, against about 0.85 for 1.4.0):
  - the health-related application layout: 174 of 176 called medical certificates, 175 auto-accepted wrong;
  - one letter layout: 189 of 265 wrong (invoice 81, application 77, contract 31), 110 auto-accepted wrong;
  - another letter layout: 2 auto-accepted wrong.
- **Reading:** more validation families made the third-party forms easy to recognise even when left out, but did not fix the calibration's overconfidence on synthetic layouts the model hasn't seen. A richer validation split lets the selected threshold fall, so more of those errors are auto-accepted. Reproduce with the three gates on the defaults (`python -m ml.training.left_out_layouts --external cuad,fatura,us-medical-forms,us-application-forms`, and `python -m ml.training.left_out_families` with the same sources).

*Outcome.* 1.5.0 was closed on 2026-12-11 after configuration 1, by the product owner's decision. No other configuration was tried, no 1.5.0 was trained, and no test split was read. The configurations that remained were the options already tried after 1.4.0, none of which had brought the left-out-layout gate below 24. Kept in the code: the ten forms, the forms' own validation families and `family_gates`. Every later model trained on the forms is held to the family gate, and the validation families stay out of every test. 1.1.1 remains the production model.

**Pre-registration: 1.2.1 with a novelty guard in an embedding space (1.2.2). Written on 2026-12-11, before any embedding model was downloaded or any document embedded** ([ADR 0012](../adr/0012-embedding-novelty-guard.md), proposed). It is designed after 1.2.1's test results on the forms and after the TF-IDF novelty guard's training-data results above; what it fixes in advance is everything from here on.

*Why.* 1.2.1 auto-accepts contracts and invoices that 1.1.1 sends to review, but also auto-accepts US federal forms as contracts. The TF-IDF guard stopped the medical forms but not the applications (80 of 320 still auto-accepted). This measures the same guard rule with only the feature space changed.

*Fixed now:*
- **Classifier:** the published 1.2.1 package, unchanged, at its threshold of 0.967. Its dataset is rebuilt by the current code, and the version must equal 1.2.1's (`synthetic-1.1.0-s42-ac3c4a39eb+cuad+fatura-5c7d255252`), or the experiment stops.
- **Embedding model:** `BAAI/bge-small-en-v1.5` (MIT), revision `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`, `model.safetensors` SHA-256 `3c9f31665447c8911517620762200d2245a2518d6e7208acc78cd9db317e21ad`. Run on CPU with no network.
- **A document's embedding:** its text is split into chunks of at most 510 tokens, and the first 8 chunks are kept. Each chunk gives its normalised first-token (CLS) vector, the model's own pooling. The document vector is their mean, normalised.
- **The guard:** the reference set is 1.2.1's training documents, and the cut-off is the 1st percentile of 1.2.1's validation documents' scores. A document is auto-accepted only if 1.2.1's confidence is at least its threshold and the guard passes it. There are two variants, as for the TF-IDF guard:
  - **primary:** one cut-off on the highest cosine similarity to any reference document;
  - **reported:** the same, among reference documents of the predicted type, with a cut-off per type.
- **Nothing is fitted on the forms.** The cut-off comes from 1.2.1's own data only.

*Stages and success criterion:*

1. **Training data** (the forms' training splits, an unseen source for 1.2.1, as in the TF-IDF guard's table). Passes if a variant auto-accepts no wrong type on both form sets, the primary if both do; that variant is carried forward. The share of 1.2.1's validation documents sent to review is reported. The left-out-layout gate can't get worse, since the guard only sends documents to review, and isn't rerun.
2. **The forms' validation families** (GSA, USCIS, NRC, FWS; never measured with any model), measured once with the carried variant. Passes if no wrong type is auto-accepted.
3. **Only if both pass:** a 1.2.2 package (1.2.1, the guard and the pinned embedding model) is built through the release pipeline and measured once on every test split. It counts as better than 1.1.1 only if:
   - it passes every gate in `quality_gates.json`, including the unseen-source gates;
   - it auto-accepts no wrong type on any test split;
   - it auto-accepts more of CUAD's and FATURA's test documents than 1.1.1, which auto-accepts none.
4. **If a stage fails,** the result is recorded here and the guard isn't tuned further; 1.1.1 stays in production.

*Limits, stated in advance:*
- **The test forms aren't fresh for 1.2.1.** It was measured on them, and they motivated this guard. The validation families are the clean check.
- **Packaging needs a privacy decision first** (ADR 0012): the reference embeddings include CUAD contracts.
- **Synthetic fills aren't real documents.** A pass shows the guard separates these sources, not that it catches every unseen type.

*Result, stage 1 (measured on 2026-12-11; training data only, no validation family or test split read). **Fails**; 1.2.2 is closed.* Reproduce with `python -m ml.training.novelty_guard --stage training` (needs the `transformer` extra and the pinned model files).

The rebuilt dataset equals 1.2.1's, with 2,766 reference documents and 842 validation documents. The cut-offs are 0.778 (one cut-off) and 0.77–0.91 (per type). Wrong types auto-accepted on the forms' training splits; 1.2.1 calls every one of them a contract:

| | Without guard | TF-IDF guard, one cut-off / per type (from the table above) | Embedding guard, one cut-off (primary) | Embedding guard, per type |
|---|---|---|---|---|
| Medical forms, the 7 families the TF-IDF guard was measured on (280) | 240 | 0 / 27 | 160 | 40 |
| Applications, the same 8 families (320) | 120 | 80 / 80 | 120 | 82 |
| All current training families (400 medical, 360 applications) | 400 | not measured | 320 | 122 |
| 1.2.1's auto-accepted validation documents sent to review by the guard | – | about 1% | 9 of 841 (all FATURA) | 11 of 841 |

- **The "without" column reproduces the TF-IDF guard's** (240 and 120): same classifier, same forms.
- **The embedding space doesn't separate these sources.** The unseen forms score 0.74–0.85 against the training documents, the same range as 1.2.1's own validation documents (cut-off 0.778). The primary variant is worse than the TF-IDF guard on both sets. Per type, it still auto-accepts all of WH-385 and SBA-1919, nearly all of CMS-40B, and 3 SBA-5C.
- **Outcome, as pre-registered:** no variant passes, so stage 2 isn't run. The validation families stay unmeasured by any model, and the guard isn't tuned further. No 1.2.2 is packaged; 1.1.1 stays in production. The experiment's code stays (`ml/classification/embedding_guard.py`, `ml/training/novelty_guard.py`) so the numbers reproduce. No released model uses it.

## Transformer comparison (pre-registered)

**Written on 2026-12-12, before either transformer was fine-tuned, before the multilingual model was downloaded, and before any document was classified by a transformer.** It answers step 3 of [docs/03-ai-ml.md](../03-ai-ml.md#2-capability-a-document-classification) and the open alternative in [ADR 0005](../adr/0005-classification-and-extraction-baselines.md). It is an experiment: nothing is packaged for the registry or deployed, whatever the result.

*Why, and what it can show.* 1.1.3 is perfect on the synthetic test split, so accuracy there can't separate the models. What can differ is how sure each one is: how many correct documents go to review (1.1.3: 28.12%), whether a layout it hasn't seen is auto-accepted as a wrong type, and how it treats the third-party sources, none of which it was trained on.

*Fixed now:*
- **Models.** Each gets its architecture's standard classification head (`AutoModelForSequenceClassification`), and all weights are fine-tuned. For BERT (bge-small) the head is the checkpoint's own pooler, a dense layer with tanh on the first token, then a new linear layer to the five types. For DistilBERT both of its head layers are new: a dense layer with ReLU on the first token, then the linear layer. New layers are initialised from the seed.
  - `BAAI/bge-small-en-v1.5` (MIT; 33M parameters; English, uncased), revision `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`, `model.safetensors` SHA-256 `3c9f31665447c8911517620762200d2245a2518d6e7208acc78cd9db317e21ad`. Already downloaded for [ADR 0012](../adr/0012-embedding-novelty-guard.md), which used it for embeddings only.
  - `distilbert/distilbert-base-multilingual-cased` (Apache 2.0; 135M parameters; 104 languages, Swedish included), revision `45c032ab32cc946ad88a166f7cb282f58c753c2e`, `model.safetensors` SHA-256 `fcf002be901b9ad708e0df430b8d18deaa4b3fe3519e24e9017a5ee17ca2c228`.
- **Data.** 1.1.3's dataset, rebuilt by the current code: `synthetic-1.1.0-s42-ac3c4a39eb` (1,800 train, 600 validation, 800 test). If the version differs, the experiment stops.
- **Input.** The document's text with whitespace runs collapsed, cut to its first 512 tokens (special tokens included). No other preprocessing: the TF-IDF model's lower-casing and digit masking aren't applied.
- **Training.** AdamW, learning rate 3e-5, weight decay 0.01, batch size 16, 3 epochs, linear decay after a 10% warm-up, gradient norm clipped at 1.0, seed 13. CPU, float32, deterministic algorithms. The epochs are fixed: validation isn't used to stop early or to choose a checkpoint.
- **Calibration and threshold.** One temperature fitted on the validation split by log loss (the same method as `--calibration temperature`). The threshold is selected by the released rule: the lowest with at least 99% accuracy among accepted validation documents. Uncalibrated results are reported too.
- **Left-out layouts.** The same gate as for the TF-IDF models: each of the 12 synthetic training layouts is left out of train and validation in turn, the model is fine-tuned without it exactly as above, and the layout's documents are classified at the threshold selected on that run's validation.
- **Measured once per model:** the synthetic test split, with every synthetic gate in `quality_gates.json`, and the four external test splits (CUAD 102, FATURA 2,000, US medical forms 400, US application forms 500), as unseen sources. Also p50 latency per document (CPU, one thread), weight size and training time.

*Success criterion*, fixed now. A transformer is better than 1.1.3 for routing only if all of these hold:
1. it passes every synthetic gate in `quality_gates.json`;
2. it auto-accepts no wrong type on any left-out training layout (1.1.3's configuration: none);
3. it auto-accepts no wrong type on any of the four external test splits (1.1.3: none);
4. and either it sends fewer synthetic test documents to review than 1.1.3 (28.12%), or it auto-accepts correct documents on at least one external test split (1.1.3: none on any).

Otherwise the result is recorded here and the transformer isn't better. If it is better, using it in production is a separate decision. It would add PyTorch to the inference image and change the latency, and it would update ADRs 0005 and 0009.

*Rules for the runs.* A run that stops for a technical reason (a crash, running out of memory) before it prints any result is rerun unchanged, and the rerun is noted. Any change to the configuration after a result has been seen is disclosed, and its result doesn't count as the pre-registered one.

*Limits, stated in advance:*
- **The test splits aren't fresh for the project.** TF-IDF models have been measured on all of them, several times, and this comparison was planned knowing that 1.1.3 is perfect on the synthetic one. No transformer has seen any of them.
- **One seed per model,** so the variation between fine-tuning runs isn't measured.
- **Reproducible on the same machine.** CPU fine-tuning with deterministic algorithms repeats on one machine. Another CPU or library version may differ in the last digits.
- **Synthetic and English.** The documents are English with Swedish names, so the multilingual model's Swedish isn't tested. Nothing here says how either model does on real scans.

### Result (measured on 2026-12-12, once per model): neither transformer is better than 1.1.3

Reports: [bge-small](transformer-bge-small-en-v1.5.md), [multilingual DistilBERT](transformer-distilbert-base-multilingual-cased.md). Both fail conditions 2 and 3, so by the criterion neither is better. Nothing is packaged or deployed.

| | 1.1.3 (TF-IDF) | bge-small-en-v1.5 | distilbert-base-multilingual-cased |
|---|---|---|---|
| 1. Synthetic gates | pass | pass | pass |
| Synthetic test: macro-F1 | 1.0 | 1.0 | 1.0 |
| 2. Left-out layouts: wrong auto-accepted, of 2,400 documents | 0 | **396** | **725** |
| Left-out layouts: correct type | 1,123 | 1,436 | 1,142 |
| 3. External tests: wrong auto-accepted | 0 | **110** (FATURA 5, medical forms 105) | **26** (CUAD 2, medical forms 24) |
| 4. Synthetic test: sent to review | 28.12% | 0.75% | 0% |
| CUAD: recognised / auto-accepted correctly, of 102 | 97.1% / 0 | 98.0% / 99 | 89.2% / 69 |
| FATURA: the same, of 2,000 | 98.7% / 0 | 98.7% / 1,914 | 100.0% (1,999) / 1,998 |
| US medical forms: the same, of 400 | 1.8% / 0 | 25.0% / 100 | 0% / 0 |
| US application forms: the same, of 500 | 80.0% / 0 | 75.0% / 200 | 40.4% / 200 |
| Temperature / threshold | sigmoid / 0.971 | 0.029 / 1.0 | 0.071 / 1.0 |
| p50 latency per document, CPU | 1.3 ms | 41 ms (1 thread) | 37 ms (1 thread) |
| Base weights | – | 133 MB | 542 MB |
| Fine-tuning on the training split | – | 16 min | 11 min |

1.1.3's left-out-layout row was measured again on the same day with the same code. Fine-tuning times come from a laptop in normal use.

**The pre-registered calibration collapsed, so this result is about the whole configuration, not about transformers in general.** Both models classify all 600 validation documents correctly. The log loss then keeps falling as the temperature goes to zero, and nothing in the method stops it. Every validation confidence rounds to exactly 1.0 and so does the selected threshold, which leaves the confidence unable to rank documents. Fitting a temperature on a validation split without a single error was a design mistake, and it may have caused some of the failures of conditions 2 and 3. The reported ECE of 0.0 is an effect of the same collapse on an error-free test split, not evidence of good calibration.

*Checked after the result, on validation only:* with temperature 1, the released rule would select a threshold of 0.788 for bge-small and 0.994 for DistilBERT. How many wrong types those would auto-accept isn't known: the left-out-layout runs kept only the collapsed confidences. No test split was read again. (The [follow-up](#follow-up-a-calibration-that-cant-collapse-bge-small-training-data-only) has since measured it for bge-small on left-out layouts.)

What doesn't depend on the calibration is the predicted type, since a temperature never changes it:
- bge-small recognises more left-out-layout documents than TF-IDF (1,436 against 1,123); DistilBERT about as many (1,142).
- All three miss nearly every document of the same two layouts: the health-related application (`application_b`: 0, 1 and 0 correct of 176) and `invoice_b` (1, 2 and 0 of 350).
- On the external sources neither transformer is consistently ahead. bge-small is better on medical forms and worse on applications; DistilBERT is worse on contracts, medical forms and applications.

*Any follow-up* (for example raw confidences, or a temperature fitted on left-out-layout predictions) is designed after these results. It must be developed on training data only, and its test results would count as a second measurement.

Reproduce (about 2.5 hours per model): `python -m ml.training.train_transformer --model bge-small-en-v1.5`, and the same with `distilbert-base-multilingual-cased`. It needs the `transformer` extra and the pinned files in `data/models/<model>`. CI doesn't run it.

### Follow-up: a calibration that can't collapse (bge-small, training data only)

**Written on 2026-12-12, after the result above and before any follow-up run.** It is designed knowing that result, including bge-small's per-layout errors and its raw validation confidences (temperature 1: lowest 0.788, median 0.862). Raw confidences on left-out layouts have not been seen.

*Question.* Can bge-small's confidence separate its right answers from its wrong ones on a layout it hasn't seen, once the calibration has errors to learn from?

*Fixed now:*
- **Runs.** The same 12 left-out-layout fine-tunings, with the same checkpoint, data, settings and seed. The raw scores (logits) of each run's validation and left-out documents are saved, and every variant is computed from them. The predicted types should equal the published ones; any difference is reported.
- **Variants.** For each left-out layout, the *evidence* is its run's validation documents plus the other 11 layouts' left-out predictions, never the layout's own:
  - **primary, `evidence`:** one temperature fitted on the evidence, and the released threshold rule (lowest with at least 99% accuracy among accepted) applied to the same evidence;
  - **reported, `evidence-strict`:** the same temperature, with a threshold that accepts no error in the evidence (100%);
  - **reported, `raw`:** temperature 1, with the released rule on validation only.
- If no threshold meets a rule's target, nothing is auto-accepted. (The released code falls back to 0.95, which has no meaning for another confidence scale.)
- **Compared with** 1.1.3's configuration, rerun through the same 12 layouts with its released calibration and threshold rule.
- **Diagnostic, not a variant:** the most correct left-out documents that any single raw-confidence threshold could accept without a wrong one, chosen with hindsight over all layouts. If that is near zero, choosing a better threshold can't help.

*Success criterion.* The primary variant succeeds only if:
1. it auto-accepts no wrong type on any left-out layout;
2. and it sends a smaller share of the runs' validation documents to review than 1.1.3's configuration does, so that accepting nothing doesn't count as a success.

The reported variants can't make the follow-up a success; one that meets both conditions is only a lead.

*What follows.* No test split is read, whatever the result. A success would allow a proposal for a second test measurement, as a separate decision. A failure closes the transformer comparison for this data.

*Limits, stated in advance:* 12 synthetic layouts are few, and one layout's documents are near-copies, so the evidence is closer to 12 observations than to 2,400. The models that supply a layout's evidence were themselves trained on that layout, as in the existing `left-out-layouts` policy.

*Result (measured on 2026-12-12; training data only, no test split read).* **Fails both conditions; the transformer comparison is closed for this data.** Report: [transformer-calibration-bge-small-en-v1.5.md](transformer-calibration-bge-small-en-v1.5.md). The predicted types equal the published ones on every layout.

| | Auto-accepted, correct (of 2,400) | Auto-accepted, wrong | Validation sent to review |
|---|---|---|---|
| 1.1.3's configuration | 10 | 0 | 0.06% |
| **`evidence` (primary)** | 0 | **22** | **28.6%** |
| `evidence-strict` | 0 | 0 | 38.4% |
| `raw` | 407 | 84 | 0.3% |

- **The collapse is fixed, the problem isn't.** The temperatures now lie between 0.71 and 0.82, yet the primary variant accepts 22 left-out documents and all 22 are wrong (19 of them `application_b`).
- **No threshold would help.** Even with hindsight, no single threshold on the raw confidence accepts a correct left-out document without a wrong one: the most confident prediction of all 2,400 is an error. For 1.1.3's configuration, such a threshold would accept 344.
- `evidence-strict` accepts nothing wrong only because it accepts nothing at all. It isn't a lead.

*What this doesn't show:* DistilBERT wasn't rerun, and 12 synthetic layouts are few. A different loss, more varied training data or a separate novelty signal weren't tried.

Reproduce (about 1 h 45 min on a laptop in normal use, for 12 fine-tunings): `python -m ml.training.transformer_calibration --report-dir docs/evaluation`, with the same requirements as the comparison.

## Real broadcast documents: VRDU (pre-registered)

**The plan was written on 2026-12-12, before any AURORA model, extractor or OCR was run on a VRDU document.** The test split was measured once, the same day: see [the result](#vrdu-result).

*Source.* The ad-buy forms of [VRDU](https://github.com/google-research-datasets/vrdu) (Google Research, CC BY 4.0): 641 real PDFs from the US broadcast regulator's public files, with fields labelled by people. They are invoices, contracts and orders between TV stations and political advertisers. Pinned in `ml/datasets/sources.py`. Its other half, the registration forms, isn't used: they match none of AURORA's types.

*Why.* It is the first source with real, filled-in invoices, and the first where invoices and contracts come from the same senders, in similar layouts. A model that recognises the source instead of the type, as 1.2.1 did with the US forms, should show it here. It also labels contract numbers, end dates and values, which CUAD can't score.

*Questions.*
1. Does a model auto-accept a wrong type on these documents?
2. How much do the extraction rules find on real contracts with a table-like layout, and how much of it is wrong without a flag?
3. Is a layout-aware extraction model worth trying?

*What was looked at first.* The 300 development documents: their text, labels and a few rendered pages. They decided the type rule and the field mapping below. Over all 641 documents, only counts were taken by script: pages, byte-identical files and shared contract numbers.

*Fixed now:*
- **Split.** VRDU's own unseen-layout split, `unk_template-train_200-test_159-valid_100-SD_0`: its 200 training and 100 validation documents are for development, its 159 test documents are the test split, with layouts the 200 training documents don't have. Test documents that share a contract number with a development document are dropped (2 of the test split's 153 distinct numbers do). The split doesn't cover the other 182 documents. They are kept in reserve and not opened.
- **Text.** The production reading path (`ml.preprocessing.ocr`, in the OCR worker's image), not the OCR text that comes with VRDU.
- **Type.** VRDU doesn't label it, so it is derived from a heading: a line of its own within the first 2,500 characters of VRDU's text. In development (300):

  | Rule, in this order | Type | Documents |
  |---|---|---|
  | heading `INVOICE` and an invoice-number label | invoice | 84 |
  | heading `CONTRACT`, no heading `INVOICE` | contract | 116 |
  | heading `ORDER`, neither of the others | none of AURORA's types | 45 |
  | anything else | unclear, not scored | 55 |

- **Fields, contracts only, given the right type:** `contract_number` = `contract_num`, `start_date` = `flight_from`, `end_date` = `flight_to`, `contract_value` = `gross_amount`. Dates are month first. Labels that aren't a complete date or amount aren't scored and are counted. Parties aren't scored: a station contracts with an advertiser or with its agency, and the labels don't say which.
- **Invoices: one check only.** VRDU's number is the *order's*, so an extracted `invoice_number` equal to it is certainly wrong, and is counted. `total_amount` isn't scored, because nearly every invoice states a net amount or an agency commission besides the labelled gross amount. Invoice numbers, dates and due dates have no labels.
- **Models.** 1.1.3 (production) and 1.2.1 (trained on CUAD and FATURA), with the extractor each was released with. No training, no threshold change and no rule change before the test measurement. The development run may only correct the loader.
- **The test split is measured once**, with both models in the same run.

*Reported:* for each type, the share recognised and auto-accepted, and the wrong types auto-accepted; what orders and unclear documents are predicted and accepted as; per field: correct, wrong and flagged, **wrong and unflagged**, missing, and how often the labelled value is in the text AURORA read; 95% intervals.

*What follows, fixed now:*
- **Safety.** One invoice or contract auto-accepted with a wrong type is a finding about that model. It is recorded in ADR 0011 and, for 1.1.3, brought to the product owner, because 1.1.3 is in production. An auto-accepted order is reported separately: no type fits it, and AURORA has no "none of these" answer.
- **Layout-aware model.** An experiment is worth proposing only if, on the test split, at least two of the four contract fields are correct in fewer than half of the documents that label them, although the labelled value is in the text AURORA read in at least 90%. Otherwise the cause is reading or already covered by rules, and the idea is closed for this data. A proposed model would have to beat rules improved on the same development documents, not today's rules.

*Limits, stated in advance.*
- One industry, US English, and mostly one year: 271 of the 300 development documents are from 2020. At least 141 of them name the same billing software, so there are far fewer independent layouts than documents.
- The split separates layouts by VRDU's own grouping, which the repository doesn't list.
- The test split will have roughly 45 invoices and 60 contracts if it resembles development. No wrong acceptance among about 105 would still allow a true rate of about 3%.
- The type comes from our rule, not from VRDU's annotators.

*Added after the development run, before the test split was read (2026-12-12).* The loader gives the counts in the type table above and needed no change to the plan. The 95% intervals are Wilson intervals, because a bootstrap gives 0 to 0% when nothing is correct. On the 116 development contracts both extractors found none of the four fields. That isn't a loader error: with the same values behind labels the rules know, they read all 116. The contracts use other words: `Contract / Revision` stands directly before the number in at least 64 of them, and none says "contract number" or "contract value". This shows a weakness in the layout criterion: it is also met when the rules only lack the wording. The criterion stays as it is, but if it is met, the rules get that wording first, and a layout-aware model is proposed only for what they still miss.

*Personal data.* The documents are public filings, but they name candidates, donors' committees and station staff, some in a political context. They stay in the git-ignored `data/external/`. Reports hold counts only, test fixtures are invented, and no example from a document is quoted.

### VRDU: result

Measured once, on 2026-12-12 ([full report](external-vrdu.md)). The test split has 157 documents: 48 contracts, 56 invoices, 24 orders and 29 unclear.

| | 1.1.3 (`rules-1.5.0`) | 1.2.1 (`rules-1.3.0`) |
|---|---|---|
| contracts recognised | 36 of 48 (61–85%) | 41 of 48 (73–93%) |
| invoices recognised | 43 of 56 (64–86%) | 39 of 56 (57–80%) |
| invoices called contracts | 2 | 17 |
| contracts and invoices auto-accepted | 0 | 20 contracts |
| **auto-accepted with a wrong type** | **0** | **0** |
| orders and unclear documents auto-accepted | 0 of 53 | 0 of 53 |
| contract fields found, of 160 labelled values | 0 | 0 |

1. **Safety: no wrong type was auto-accepted**, by either model. With 104 contracts and invoices, the true rate could still be about 3%. 1.1.3 sends everything to review, so its zero says little about its judgement. 1.2.1's zero means more, because it accepted 20 contracts, but it also calls 17 of 56 invoices contracts. All 17 stayed below its threshold.
2. **Extraction: the rules find nothing on these contracts.** The values are in the text in 96 to 100% of the documents. Nothing found is also nothing wrong: there are no wrong values, flagged or not. A missing number or start date is flagged. A missing end date or contract value isn't, because AURORA doesn't require them, so a reviewer gets no hint that the document states one.
3. **Layout-aware model: the criterion is met by all four fields, but this doesn't show that layout is the problem.** Development showed the simpler cause: the rules don't know these contracts' wording. So the next step is to add it to the rules, on the 300 development documents. A layout-aware model is proposed only if those rules still miss values that are in the text. Measuring new rules on this test split would be its second use, and has to be reported as that. The 182 documents in reserve are unread.

The invoice check found nothing wrong: the rules never took the order's number for the invoice's. An order is always called an invoice (24 of 24, both models), and none was auto-accepted.

### Contract rules for VRDU's layouts (`rules-1.6.0`, planned)

**Written on 2026-12-12, before any rule was changed.** It follows from [the VRDU result](#vrdu-result): the rules found none of the labelled contract values.

*What development showed.* A throwaway prototype of six patterns was run on the 78 contracts from VRDU's training part, on text only. Correct values, by what the contract prints:

| | contracts | number | value | start date | end date |
|---|---|---|---|---|---|
| `Contract / Revision` | 52 | 47 of 52 | 47 of 52 | 46 of 49 | 47 of 49 |
| `Contract #` | 19 | 1 of 19 | 4 of 19 | not labelled | not labelled |
| neither in the text | 7 | 0 of 7 | 1 of 7 | 0 of 1 | 0 of 1 |

- For two thirds of the contracts, wording was the problem. The date rules also don't read two-digit years (`05/28/20`), so wording alone wouldn't have found a date.
- For `Contract #`, **layout is the problem**: the PDF's text lists the labels first and the values later, so the number doesn't follow its label. All 19 numbers are in the text.
- At least two of the 78 are scanned upside down, and their text is noise. This is a reading problem that could affect any document type, so it was fixed separately on 2026-12-13 ([ADR 0004](../adr/0004-ocr-engine.md)); the results in this file were measured before that.
- The prototype matches nothing in CUAD's 408 training contracts. It read one start date as 2042, from an OCR error in the year.

*Step 1, wording, text only:*
- `contract_number` after `Contract / Revision` and `Contract #`; `start_date` and `end_date` from the range after `Contract Dates`, `Schedule Dates` or `Flight`; `contract_value` from `Totals` and `Grand Total` (the gross amount, as VRDU labels it).
- Two-digit years are read as 20yy, in these new rules only. A range that ends before it starts is discarded.
- No change to the other document types, the classifier or the required fields.

*Step 2, position, only if step 1 passes and `Contract #` is still missed:* look for the value beside or below its label, using the word boxes the OCR worker already stores. This is still a rule, not a model. It gets its own short plan. A layout-aware model is proposed only if that fails too.

*Data.* Rules are developed on those 78 contracts, CUAD's training split and the synthetic training split. The 38 contracts from VRDU's validation part are the check, scored once when the rules are fixed. They aren't fully unseen: the plan and the result above used counts and short contexts from all 116.

*Step 1 passes if all of these hold:*
1. On the 38 check contracts, each of the four fields is correct in at least half of the documents that label it.
2. On the same 38, at most one value in total is wrong and unflagged.
3. On CUAD's training split, no field has fewer correct values or more wrong and unflagged ones than with `rules-1.5.0`.
4. On synthetic data, every quality gate passes, and no field's F1 drops.

If it fails, the rules aren't released, and the result is recorded here.

*Release and test split.* If it passes, it becomes `rules-1.6.0` and model 1.1.4, with 1.1.3's classifier. VRDU's and CUAD's test splits are then measured once more, after step 2 is decided, so they aren't used twice for one change. For VRDU that is the **second use**, and it is reported as that: these rules exist because of the first. Its layouts are unseen, so the result may be well below the check's. The 182 documents in reserve stay unread.

*Step 1: result (2026-12-12). It passes.* The rules were fixed on the 78 contracts and then scored once on the 38 (`scripts/evaluate_vrdu.py --split validation --rules rules-1.6.0`). `rules-1.5.0` finds none of these values.

| correct | development (78) | check (38) |
|---|---|---|
| `contract_number` | 51 of 78 | 21 of 38 (55%) |
| `start_date` | 46 of 50 | 20 of 22 |
| `end_date` | 46 of 50 | 20 of 22 |
| `contract_value` | 71 of 78 | 34 of 37 |
| wrong and unflagged, all fields | 0 | 1 |

1. Each field is correct in at least half of the check documents. The number only just is, at 55%.
2. One value is wrong and unflagged, which is the most the plan allows: a house number on the line after `Contract / Revision` was taken for the contract number. It was looked at after the check, and the rules weren't changed for it. A fix can't be confirmed on these 38 contracts any more, only on the test split.
3. On CUAD's 408 training contracts, every value, confidence and flag is the same as with `rules-1.5.0`.
4. On synthetic data, all gates pass, and the results and thresholds are the same as 1.1.3's.

All other values the rules don't get right are missing, not wrong. Of the 43 missing numbers, 27 are on contracts that print `Contract #`, where the text separates the label from the number. That is the case for step 2. `rules-1.6.0` isn't released as a model yet, and neither test split was measured with it.

### Step 2: the position of words (planned)

**Written on 2026-12-12, before any of it was built.** It covers the contract numbers step 1 misses, and the house number it got wrong.

*What development showed.* The 78 development contracts were read again with word boxes, by the production OCR image, and a throwaway prototype was run on them. The 38 check contracts and the test split weren't used.

| contract prints | contracts | step 1 | with the prototype |
|---|---|---|---|
| `Contract / Revision` | 52 | 50 | 50 |
| `Contract #` | 19 | 1 | 19 |
| only `Contract` or `Contract:` | 7 | 0 | 4 |
| all | 78 | 51 | **73** |

- **The number stands directly to the right of `Contract #`**, on the same line, at most 3% of the page width away. Only the order of the PDF's text separates the two. The prototype reads no number wrong.
- **An existing bug blocks this on some pages.** For a PDF page with a rotation setting, `_pdf_text_layer` stores boxes in the unrotated page's coordinates. All 19 such text-layer pages in these contracts have wrong boxes, and without a fix the prototype finds 11 of the 19 numbers. The bug isn't about contracts: on such a page the review screen highlights the wrong place, for any document type. Text and values aren't affected.
- **The house number needs no boxes.** It is followed by a word on the same line, and a number after `Contract / Revision` never is in the development contracts (99 matches).
- Of the 5 numbers still missing, 3 aren't in the text AURORA read.

*The limit, stated in advance.* 18 of the 19 `Contract #` contracts have the same page layout, so they are closer to one example than to 19. The test split's layouts are unseen. If none of them separates label and number this way, step 2 gains nothing there.

*What is built, in this order:*
1. **The rotation fix**, in `ml/preprocessing/ocr.py`, as its own commit. A test draws a page at 0, 90, 180 and 270 degrees, and with a crop box that doesn't start at the page's corner, and compares each word's box with where the word is in the rendered page. Documents processed earlier keep their wrong boxes until they are processed again.
2. **The house number**: a number after `Contract / Revision` isn't taken when a word follows it on the line. The `I` or `l` that OCR reads for a `/` doesn't count as a word.
3. **Boxes for the extractor.** The inference worker already loads them with the word confidences, and passes them on as one more optional argument. Without boxes the extractor works as in step 1. `scripts/ocr_external.py` stores them too.
4. **Two position rules**, `contract_number` only, and only when no text rule found a number: the 4 to 12 digits directly to the right of `Contract #`, and, weaker, the 5 to 12 digits directly to the right of `Contract` or `Contract:`, so that a year in a heading isn't taken. Different numbers found by one rule give no value, and the field goes to review as missing.

There is no new dependency, service or model, and the classifier and required fields stay the same. It stays `rules-1.6.0`, which was never released.

*Check.* Once, on the same 38 contracts, when the rules are fixed. This is their **second use**, and the house number was found on them, so they can't confirm that fix. Step 2 passes if all of these hold:
1. `contract_number` is correct in at least 27 of the 38 (step 1: 21; 9 of the misses print `Contract #`), and no other field has fewer correct values than in step 1.
2. No value is wrong and unflagged.
3. On CUAD's training split, values and flags are the same as with `rules-1.5.0`. CUAD is read as text here, without boxes, so this covers item 2 and not the position rules.
4. On synthetic data, every quality gate passes and no field's F1 drops, and the sample PDFs and scans give the same values with and without boxes.

If it fails, the position rules are dropped and the result is recorded here. The rotation fix and the house number fix stay, and step 1 goes to release without step 2.

*Release and test splits.* The result becomes model 1.1.4, with 1.1.3's classifier. VRDU's and CUAD's test splits are then each measured once more. VRDU's has to be read again to get the boxes, and its text must be identical to the first reading. What follows is fixed now:
- **Safety.** If 2 or more of VRDU's 160 labelled contract values are wrong and unflagged, or CUAD has more wrong and unflagged values than with 1.1.3, 1.1.4 isn't activated without the product owner's decision.
- **Layout-aware model.** An experiment is proposed only if `contract_number` is correct in fewer than half of VRDU's 48 test contracts although it is in the text in at least 90% of them. Otherwise the idea is closed for this data.
- The rules aren't changed after the test measurement. The 182 documents in reserve stay unread.

*Step 2: result (2026-12-12). It passes.* The rules were fixed on the 78 contracts, then scored once on the 38, with the development PDFs read again to get the boxes (the text of all 300 is identical to the first reading). `contract_number`, by what the contract prints:

| correct | development: step 1 | step 2 | check: step 1 | step 2 |
|---|---|---|---|---|
| `Contract / Revision` | 50 of 52 | 50 of 52 | 18 of 20 | 18 of 20 |
| `Contract #` | 1 of 19 | 19 of 19 | 3 of 12 | 12 of 12 |
| only `Contract` or `Contract:` | 0 of 7 | 4 of 7 | 0 of 6 | 4 of 6 |
| all | 51 of 78 | **73 of 78** | 21 of 38 | **34 of 38** (76–96%) |

1. The number is correct in 34 of the 38 (at least 27 needed). The other fields are as in step 1: value 34 of 37, start and end date 20 of 22 each.
2. No value is wrong, flagged or not, in either group. Everything the rules don't get right is missing. The house number is now one of the missing numbers, but it was found on these 38, so that confirms nothing.
3. On CUAD's 408 training contracts, every value, confidence and flag is the same as with `rules-1.5.0`.
4. On synthetic data, all gates pass, and the results and thresholds are the same as 1.1.3's. The 9 readable sample files give the same values with and without boxes.

The check contracts come from the same year and mostly the same software as the development ones, so this says little about other layouts. The test split will. Neither test split was measured with these rules, and 1.1.4 isn't released yet.

### Model 1.1.4: the test splits

Measured on 2026-12-12, once per test split, with the rules unchanged since their check. 1.1.4 is 1.1.3's classifier with extractor `rules-1.6.0`. Its synthetic results are 1.1.3's ([report](document-classifier-1.1.4.md)).

**VRDU, second use** ([full report](external-vrdu-1.1.4.md)). The 157 documents were read again for the word boxes, and their text is identical to the first reading.

| correct | 1.1.3 (`rules-1.5.0`) | 1.1.4 (`rules-1.6.0`) | wrong and unflagged | missing |
|---|---|---|---|---|
| `contract_number` | 0 of 48 | 40 of 48 (70–91%) | 1 | 7 |
| `start_date` | 0 of 32 | 32 of 32 (89–100%) | 0 | 0 |
| `end_date` | 0 of 32 | 31 of 32 (84–99%) | 1 | 0 |
| `contract_value` | 0 of 48 | 42 of 48 (75–94%) | 0 | 6 |
| all | 0 of 160 | **145 of 160** | **2** | 13 |

**CUAD** ([full report](external-cuad-1.1.4.md)). Every number is the same as [with 1.1.3](external-cuad.md), including the 13 party names that are wrong and unflagged.

What follows, as fixed beforehand:
1. **Safety: the product owner decides.** 2 of VRDU's 160 values are wrong and unflagged, which is exactly the number from which 1.1.4 isn't activated without that decision. With 1.1.3 the same contracts had no values at all: a missing number was flagged, a missing end date wasn't. 1.1.4 auto-accepts none of these documents, so a reviewer sees both values, but without a warning. **Decision (2026-12-12): accepted.** 1.1.4 is the default version.
2. **Layout-aware model: no experiment.** `contract_number` is correct in 83% of the contracts, so the idea is closed for this data.
3. The two wrong values and the 13 missing ones weren't looked at, and the rules don't change because of them. The 182 documents in reserve are unread.

The rules hold on layouts they weren't written for, about as well as on the check contracts. These are still one industry and one country, and this was the second look at these documents. FATURA and the filled forms weren't measured again: only contract rules changed.

### Vendor names: a fix, then a model that chooses (planned)

**Written on 2026-12-13, before any of it was built.** The idea was a small model that chooses a field's value among candidates, instead of rules that each know one layout. Development showed which field it could work for, and a fault in the current rules that has to be fixed first.

*What development showed.* Only training and validation splits were used. A throwaway prototype listed every possible name in a document and scored each with a logistic regression, on the words around it, its place in the text and its form. It was always scored on layouts left out of its training.

| Field | left-out documents | best candidate is right | found with at most 2% wrong |
|---|---|---|---|
| `vendor_name` (FATURA) | 500 | **474** | **474** |
| `patient_name` (US forms) | 400 | 315 | 249 |
| `physician_name` (US forms) | 400 | 278 | 109 |
| `applicant_name` (US forms) | 360 | 239 | 96 |
| one party (CUAD) | 407 | 333 | 138 |
| a second party (CUAD) | 407 | 305 | 54 |

- **Only `vendor_name` is worth a model.** The limit of 2% was set on the same documents, so the last column is optimistic. On the forms' validation families the prototype finds none of 360 names with at most 5% wrong. In 254 of them the whole name isn't in the text as one piece, so no choice among candidates could find it. For the parties, the prototype's best guess is right more often than the rules (333 and 305 against 323 and 230), but with far more wrong names, and no threshold separates them. On the invoices, dates, amounts and numbers have little left to gain. The forms' dates weren't tried.
- **500 invoices are 25 examples.** FATURA's training sample has 25 vendor names, one per layout. With a threshold set inside the training layouts, the prototype gets 408 right and 6 wrong. Without the words of the name itself as features, it gets 212 right and 15 wrong.
- **The rules' own result on these layouts says nothing.** They find 456 of the 500, because they were written for them. On the test split's unseen layouts they find 47%.
- **On real invoices the current rules are wrong nearly every time, without a flag.** VRDU's plan left `vendor_name` out, because VRDU doesn't label it. On the 62 invoices of its training part, `rules-1.6.0` returns a vendor on 60, all unflagged. 38 of them aren't names but label words: `Billing` from "Billing Address:", `Alt Order` from "Alt Order #", and two more. Of the other 22, read by hand, 3 are the station's company, 6 are the right company with "REMIT TO" in front, and 13 are the customer or its agency. The unlabelled vendor rules came with `rules-1.3.0`, so every model since 1.1.1 is probably affected; only 1.1.4's rules were run. None of the 62 reaches the type threshold, so every one goes to a reviewer, but nothing points at the vendor.

*Definition.* The vendor is the company that issued the invoice, as printed in the letterhead or after "Remit to". If both are printed and differ, either counts. The customer and its agency are wrong.

*Labels.* FATURA has them. For VRDU's invoices they are made by hand, kept in the git-ignored `data/` and never quoted: the 62 development invoices during development; the 22 invoices of the validation part and the 56 of the test part by the product owner, from the page image, without seeing any extracted value.

#### Step 1: stop the wrong names (rules only)

It only removes or flags values. It adds none.
- Label words are never a vendor, and neither is a name that the document gives to the customer.
- A label in front of a name ("Remit to") isn't part of it. A value that changes this way gets a flag.
- **If that isn't enough** for the second criterion below, every vendor read without a label (`Vendor:`, `Supplier:`, `Seller:`) is flagged.

*Step 1 passes if all of these hold:*
1. At most 2 of the 62 development invoices have a wrong vendor without a flag.
2. Scored once on the 22 check invoices: at most 1.
3. On FATURA's training sample, at least 433 of the 456 correct vendors stay correct, flagged or not.
4. On synthetic data every quality gate passes, and no other field changes on any training split.

It becomes `rules-1.7.0` and model 1.1.5, with the same classifier, and doesn't wait for step 2. Because it can only remove or flag values, it needs no test split.

#### Step 1: result (measured on 2026-12-13): all four criteria pass, with the fallback

| Criterion | Limit | Result |
|---|---|---|
| 1. Wrong vendors without a flag, 62 development invoices | at most 2 | **0** (`rules-1.6.0`: 57) |
| 2. The same on the 22 check invoices, run once | at most 1 | **0** |
| 3. FATURA's correct vendors that stay correct | at least 433 of 456 | **456** |
| 4. Quality gates pass; other fields that change on a training split | pass; none | **pass; none** |

- **The fallback was needed.** Without it, 12 wrong names stay unflagged: customers and agencies, which the text's order puts far from their labels. So every vendor read without a label is now flagged (`vendor_unlabelled`).
- **On the 62:** the 39 removed values were all wrong. 21 remain, all flagged: 9 right, 12 wrong. `rules-1.6.0` gave 3 right, and 6 more with "REMIT TO" in front.
- **No weaker candidate replaces a removed value.** In a first version one did, such as "This" from "This invoice", and that would have added values.
- **The check needed no labels.** 7 of the 22 invoices get a vendor and all 7 are flagged, so none can be wrong without a flag. Only these counts were printed. How many of the 7 are right isn't known.
- **The labels of the 62** were made during development from the text AURORA read, not from the page images.

*What it costs.* The plan didn't state this. On the 166 synthetic validation invoices:

| | `rules-1.6.0` | `rules-1.7.0` |
|---|---|---|
| no flag at all | 122 | 64 |
| of these, a wrong value in some field | 14 | 7 |
| flagged only for the vendor | 2 | 60 |

All 58 invoices that gained a flag have the layout that prints its vendor as a letterhead. By default a person approves every document, so the cost is one more confirmation per invoice. With `AURORA_AUTO_APPROVE_STRAIGHT_THROUGH` on, these invoices would no longer be approved automatically. Model 1.1.5 (the same classifier) passes its gates with the same results as 1.1.4: the published evaluation doesn't count flags. It became the default on 2026-12-13 without a measurement on third-party test splits, because its rules only remove or flag vendors. [1.1.6's measurement](#warn-about-likely-misses-planned) shows the cost on FATURA: all 851 correct vendors are flagged.

#### Step 2: the model

- **Candidates:** every run of capitalised words on a page, and its beginnings and ends, since OCR joins neighbouring columns.
- **Features:** the words around it from a fixed list of label words, its place on the page from the word boxes, its form (legal form, number of words, capitals), OCR confidence, how often it occurs and how many rivals it has. **Never the words of the name itself:** they identify the 25 vendors, and 1.2.0 was withdrawn for storing names.
- **Model:** logistic regression, one configuration. Only the regularisation is chosen, inside the training layouts.
- **Training data:** FATURA's training sample, the 62 VRDU invoices and the synthetic training split, weighted so that each layout or station counts the same. FATURA's sample is read again for the word boxes, and its text must stay identical.
- **Use:** a labelled vendor still comes from the rules. Otherwise the model decides, and replaces the unlabelled rules. At or above its threshold the value has no flag, below it the value is shown with a flag, and a very weak one isn't shown. Both limits are set inside the training layouts.
- **Delivery:** the weights are a reviewed JSON file in the repository, loaded without pickle, with the data sources' attribution. A script rebuilds it by hand, because CI has no third-party data. CI checks its hash and its results on synthetic documents. No new service or dependency.

*Details the plan left open, fixed on 2026-12-13 before any score was computed* (`ml/training/vendor_candidates.py`, `ml/training/train_vendor.py`). Until then only one thing was checked: the right name is among the candidates in 489 of FATURA's 500 invoices, 61 of VRDU's 62 and 507 of the 523 synthetic ones.
- Candidates come from the first page, with at most 8 words. A name's size on the page, from its box, is a feature too. Synthetic text has no boxes, so its lines stand in for them.
- 10 outer folds of whole layouts and stations, and 5 inner folds in each. The inner folds choose the regularisation (C of 0.01, 0.1, 1 or 10) by the share of right first choices, with each layout and station counting the same, and then set both limits.
- **No flag:** from the lowest score at which at most 1% of the documents of each source are wrong in the inner folds. Documents whose vendor the OCR misread aren't counted there, because no limit can help them. They do count in the results.
- **Not shown:** below the highest score under which fewer than 20% of the first choices are right.
- A name with a word of OCR confidence below 0.6 is flagged, as for every field.

*Step 2 passes if all of these hold,* with every document scored by a model that hasn't seen its layout or station:
1. FATURA: at least 90% of the documents are correct without a flag in at least 15 of the 25 layouts, and at most 5 of the 500 documents are wrong without a flag.
2. VRDU, the 62: at least 31 are correct, flagged or not, and at most 2 are wrong without a flag.
3. VRDU, the 22, scored once: more are correct than with step 1, and at most 1 is wrong without a flag.
4. Synthetic: every quality gate passes, `vendor_name`'s F1 doesn't drop below 0.922, and no other field changes.

The prototype without the names' own words would fail the first of these. Word boxes and the real invoices have to make up for that, and they may not. If step 2 fails, the model isn't released, step 1 stays, and the idea is closed for this data. There is no second configuration.

*Test splits, only if step 2 passes, once each:* FATURA's 1,800 invoices with a vendor (the sixth measurement of extraction there) and VRDU's 56 invoices (the third use of that split, the first for vendors). Fixed now:
- **Worth releasing** only if FATURA's vendor is correct in at least 60% (the rules: 47%), flagged or not.
- **Safety.** If more than 18 of FATURA's 1,800 or 2 or more of VRDU's 56 are wrong without a flag, it isn't activated without the product owner's decision.
- Nothing is changed after the measurement. VRDU's 182 documents in reserve stay unread.

*Limits, stated in advance.*
- FATURA's test split has only 9 layouts with a vendor, so 60% means about 5 or 6 of them.
- VRDU's invoices are from one industry and one country. The 62 come from 54 stations, but mostly from the same software.
- No real Swedish invoice is in any of this, so it supports no claim about them.

#### Step 2: result (run once, on 2026-12-13): it fails, and no model is released

| Criterion | Limit | Result |
|---|---|---|
| 1. FATURA layouts with at least 90% right and unflagged | at least 15 of 25 | **0: fails** |
| 1. FATURA invoices wrong without a flag | at most 5 of 500 | 0 |
| 2. VRDU's 62: right, flagged or not | at least 31 | 55 |
| 2. VRDU's 62: wrong without a flag | at most 2 | 0 |
| 3 and 4. The 22 check invoices; the synthetic gates | – | not run |

| Documents, each scored without its layout or station | right, no flag | right, flagged | wrong, flagged | wrong, no flag | missing |
|---|---|---|---|---|---|
| FATURA, 500 | 42 | 309 | 85 | 0 | 64 |
| VRDU, 62 | 49 | 6 | 7 | 0 | 0 |
| synthetic training, 523 | 405 | 80 | 26 | 9 | 3 |

- **The model often picks the right name, but its score doesn't say when.** In 15 of FATURA's 25 layouts every vendor is right, yet nearly all of them are flagged. Some wrong names score as high as right ones, so the limit for "no flag" ended at 0.998 or above in every fold.
- **On unseen layouts it is all or nothing.** In 4 layouts it gets no vendor right, and in 3 more at most 4 of 20.
- **VRDU's 55 of 62 looks better than it is.** A left-out station is new, but most stations print the same software's layout, which the model had seen at other stations.
- **What follows is what the plan says.** The model isn't released, `rules-1.7.0` stays, and the idea is closed for this data. FATURA's and VRDU's test splits weren't read, and neither were the 22 check invoices.
- The counts are in [`vendor-model-left-out.json`](vendor-model-left-out.json). The code stays in `ml/training` as the record; nothing in production uses it.

## Warn about likely misses (planned)

**Written on 2026-12-13, before any of it was built.** It follows from [the VRDU result](#vrdu-result): when AURORA doesn't find an end date, a contract value or a due date, the reviewer sees "not found" without a warning, because these fields are optional. Nothing tells them apart from a document that has no such date.

*The idea.* If an optional field is empty, but the document shows the field's label with a fitting value close behind it ("End Date" and then a date), the field gets a warning: "The document mentions an end date, but no value could be read. Enter it, or reject the field if the document has none." AURORA doesn't propose the value: if the rules could read it reliably, they would have.

*What it changes for the reviewer.* Like every other warning, it has to be resolved before approval, with a corrected value or one click on "Reject (field not present)". A document with such a warning is never approved automatically.

*Fields:* `due_date`, `end_date` and `contract_value`. Required fields are flagged already when they are missing. `iban`, `reference_number` and `subject` stay as they are: only synthetic documents have known values for them, so a warning couldn't be judged.

*What development showed.* A throwaway prototype was run on training documents only. `rules-1.5.0` stands in for a layout nobody wrote rules for: it finds none of these values on VRDU's contracts. "Near" is a fitting value within 40 characters after the label.

| | missed values that get a warning | warned although no value is labelled |
|---|---|---|
| VRDU, 78 contracts, `rules-1.5.0`: `end_date` | 49 of 50 | 18 of 28, see below |
| VRDU, 78 contracts, `rules-1.5.0`: `contract_value` | 76 of 78 | – |
| the same, with general wording only: `end_date` | 43 of 50 | 3 of 28 |
| the same, with general wording only: `contract_value` | **19 of 78** | – |
| FATURA, 800 invoices, `rules-1.7.0`: `due_date` | 2 of 7 | 5 of 360 |
| CUAD, 408 contracts, `rules-1.7.0`: `end_date` | 1 of 1 | 6 of 387 |
| CUAD, 408 contracts, `rules-1.7.0`: `contract_value` | not labelled | 3 of 408 |

- **The label alone isn't enough.** It would warn on 91 of CUAD's 387 contracts and 56 of FATURA's 360 invoices. Many contracts describe the end in words ("five years after ..."), and there is no date to enter.
- **The wording decides.** The first two rows use words known from VRDU ("Flight", "Totals"). With general words only, end dates are still caught, but three quarters of the contract values aren't. On a new kind of document, expect the lower numbers.
- **On layouts AURORA knows, the gain is small.** `rules-1.7.0` misses 19 values in these documents, and 11 of them would get a warning. The warning is for the layouts still to come.
- VRDU's 28 contracts without a usable label aren't false alarms as such: for 20 of them the label is only incomplete or unreadable.

*Step 1, the rule.* In the extractor, for an empty optional field: one list of labels per field, and a fitting value (date or amount) after it. How far to look, between 40 and 120 characters, is chosen on the training documents. The place of the label is stored, so the review screen can highlight it. Nothing else changes: no value, confidence or other warning, and not the classifier. It becomes `rules-1.8.0`.

*Data.* Developed on VRDU's 78 contracts, CUAD's and FATURA's training documents and the synthetic training split. The check is VRDU's 38 validation contracts, with `rules-1.5.0`'s values, scored once when the rule is fixed. They have been a check before, and they use the same kind of wording as the 78, so they show that the rule is stable, not that it works on new wording.

*Step 1 passes if all of these hold:*
1. On the 38 check contracts, at least 80% of the end dates and of the contract values that `rules-1.5.0` misses get a warning. With general wording only, it is at least 60% of the end dates. The general result for contract values is reported without a limit, because development shows it is low.
2. On CUAD's and FATURA's training documents, at most 3% of the documents without a labelled value get a warning, for each field.
3. On every training document and all synthetic data, all values, confidences and other warnings are the same as with `rules-1.7.0`.
4. On synthetic data, every quality gate passes, and no document whose optional values are all right, or rightly empty, gets the warning. So the share that needs no review doesn't drop.

If it fails, the rule isn't released, and the result is recorded here.

*Step 1: result (2026-12-13). It passes.* The rule (`ml/extraction/missed.py`) was fixed on the training documents and then scored once on the 38 check contracts.

| Criterion | Limit | Result |
|---|---|---|
| 1. Check contracts, missed `end_date` with a warning | at least 80% | **22 of 22** |
| 1. Check contracts, missed `contract_value` with a warning | at least 80% | **37 of 37** |
| 1. The same, general wording only: `end_date` | at least 60% | **22 of 22** |
| 1. The same, general wording only: `contract_value` | reported only | 11 of 37 (30%) |
| 2. CUAD training, no labelled value: `end_date` | at most 3% | 8 of 387 (2.1%) |
| 2. CUAD training, no labelled value: `contract_value` | at most 3% | 4 of 408 (1.0%) |
| 2. FATURA training, no labelled value: `due_date` | at most 3% | 0 of 360 |
| 3. Values, confidences and other warnings that differ from `rules-1.7.0` | none | none (1,286 training and 15,600 synthetic documents) |
| 4. Quality gates on synthetic data | all pass | all pass, and 1.1.5's published numbers are reproduced |
| 4. Warnings on synthetic fields that are rightly empty | none | none |

- **The distance is 80 characters.** 40 missed two due dates and one end date that 80 finds. Longer distances only added false alarms.
- **Two limits came out of development.** A value that another field was read from doesn't count ("payment due in 14 days. Date: 3 May 2026" is the invoice date). And the search ends at a blank line, because something else begins there. The general wording also got more phrases than the prototype had, such as "valid until" and "order total".
- **Amounts stay the weak point on new wording,** as the plan expected: with general words only, 11 of 37 are caught.
- **Most of CUAD's eight end-date warnings show a real date** after "Expiration Date" or "Termination Date", which the annotation doesn't count. They are counted as false alarms all the same.
- **Changed after the check (2026-12-13):** the rule skipped dates that touch a hyphen, so a range printed without spaces ("Flight 04/06/26-05/03/26") got no warning. Now it does. This is the case on 14 of the 78 development contracts. It was found there, by comparing with the prototype's numbers, and not from the check contracts. VRDU has no usable end date for these 14, so criterion 1 doesn't count them.
  - The 38 contracts were **not scored again**: the table's first four rows are from before this change. It only accepts more dates, so it can't take a warning away.
  - Criteria 2 to 4 were measured again on the training and synthetic data, with the same results.

*Step 2, release and test splits.* If it passes, it becomes model 1.1.6, with 1.1.5's classifier, the message on the review screen and a screen test. CUAD's and FATURA's test splits are then measured once: how many missed values get the warning, and how many documents get it without a labelled value. These are new layouts, so this is the result that counts, and it is recorded whatever it is. VRDU's test split isn't used a third time, and the 182 documents in reserve stay unread.

*Step 2: result (2026-12-13).* Model 1.1.6 is 1.1.5's classifier (no probability differs) with `rules-1.8.0`, and the default version. Its synthetic results are the same as 1.1.5's ([report](document-classifier-1.1.6.md)). CUAD's and FATURA's test splits were measured once, after the rule, the routing and the counting were finished ([CUAD](external-cuad-1.1.6.md), [FATURA](external-fatura-1.1.6.md)).

| Test split, new layouts | missed values with a warning | warned although no value is annotated |
|---|---|---|
| FATURA, 2,000 invoices: `due_date` | 3 of 9 | 0 of 600 |
| CUAD, 102 contracts: `end_date` | no annotated value is missed | 2 of 95 (2.1%) |
| CUAD, 102 contracts: `contract_value` | not annotated | 3 of 102 (2.9%) |

- **The warning costs little:** 3 of 2,000 invoices and at most 5 of 102 contracts get one.
- **Its benefit is hardly shown here.** The rules already find 99% of FATURA's due dates, and none of CUAD's test contracts has an annotated end date that can be scored. 9 missed values are too few for a rate. The evidence that it catches values on a layout nobody wrote rules for is still VRDU's, whose wording was known to the rule.
- **Not planned, but measured along with it: what 1.1.5's vendor flag costs.** On FATURA's test split all 851 vendor names that are read correctly are now flagged. The one wrong name without a flag is now flagged too. All 2,000 invoices go to a reviewer anyway because of the classifier, so the cost is one more confirmation on each of these 851.
- **No other number changed:** classification, the other fields and the parties are the same as in the last measurements (1.1.4 on CUAD, 1.1.3 on FATURA).

*How it works for the reviewer.* The field says "not found" and has the reason `field_likely_missed`, with the message above. The screen opens the page and marks the label. The document can't be approved until a value is entered or the field is rejected. The approved result names no page or place for such a field, also when the reviewer entered a value, because AURORA didn't read one.

*What it can't do:* warn when the label isn't printed, is worded in a way the list doesn't know, or was misread (since 1.1.10 it [often can](#rules-1120-warnings-where-a-scan-damaged-the-label-or-the-value-model-1110)). The labels are English only. An empty field without a warning therefore still doesn't prove that the document has no such value.

## Data: synthetic, and what that means

The training data of 1.1.1 is synthetic; 1.2.1 adds third-party training splits for invoices and contracts (see above). There is no personal or medical data in the project (CLAUDE.md). The deterministic generator `ml/datasets/synthetic.py` produces five document types:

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

| | 0.9.0 | 1.0.0 (retired) | 1.1.0 (superseded) | 1.1.1 (superseded) | 1.1.2 (superseded) | 1.1.3 (superseded) | 1.1.4 (superseded) | 1.1.5 (superseded) | 1.1.6 (superseded) | 1.1.7 (superseded) | 1.1.8 (superseded) | 1.1.9 (superseded) | 1.1.10 (superseded) | 1.1.11 (superseded) | 1.1.12 (superseded) | 1.1.13 (superseded) | 1.1.14 (superseded) | 1.1.15 (superseded) | 1.1.16 (superseded) | 1.1.17 (superseded) | 1.1.18 (superseded) | 1.1.19 (superseded) | 1.1.20 (bootstrap production) | 1.2.1 (manual upgrade) | 1.3.0 (not released) | 1.4.0 (not released) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Dataset | `synthetic-1.0.0-s42-427924f561` (template set v1) | `synthetic-1.1.0-s42-ac3c4a39eb` (template set v2) | same as 1.0.0 | same as 1.0.0 | same as 1.0.0 | same as 1.0.0 | same as 1.0.0 | same as 1.0.0 | same as 1.0.0 | same as 1.0.0 | same as 1.0.0 | same as 1.0.0 | same as 1.0.0 | same as 1.0.0 | same as 1.0.0 | same as 1.0.0 | same as 1.0.0 | same as 1.0.0 | same as 1.0.0 | same as 1.0.0 | same as 1.0.0 | same as 1.0.0 | same as 1.0.0 | same, plus CUAD's and FATURA's training splits | same, plus CUAD's, FATURA's and the filled forms' training splits | same, with five more application forms |
| Extractor | `rules-1.2.0` (published report) | `rules-1.1.0` | `rules-1.2.0` | `rules-1.3.0` | `rules-1.4.0` | `rules-1.5.0` | `rules-1.6.0` | `rules-1.7.0` | `rules-1.8.0` | `rules-1.9.0` | `rules-1.10.0` | `rules-1.11.0` | `rules-1.12.0` | `rules-1.13.0` | `rules-1.14.0` | `rules-1.15.0` | `rules-1.16.0` | `rules-1.17.0` | `rules-1.18.0` | `rules-1.19.0` | `rules-1.20.0` | `rules-1.21.0` | `rules-1.22.0` | `rules-1.3.0` (published report) | `rules-1.3.0` | `rules-1.3.0` |
| Quality gates | **failed** (`test_min_class_recall`) | passed | passed | passed | passed | passed | passed | passed | passed | passed | passed | passed | passed | passed | passed | passed | passed | passed | passed | passed | passed | passed | passed | passed, including the source gates | **failed** (`us-application-forms_test_accuracy`) | **failed** (`test_min_class_recall`) |
| Macro-F1 / accuracy | 0.9511 / 0.9587 | 1.0 / 1.0 | 1.0 / 1.0 | 1.0 / 1.0 | 1.0 / 1.0 | 1.0 / 1.0 | 1.0 / 1.0 | 1.0 / 1.0 | 1.0 / 1.0 | 1.0 / 1.0 | 1.0 / 1.0 | 1.0 / 1.0 | 1.0 / 1.0 | 1.0 / 1.0 | 1.0 / 1.0 | 1.0 / 1.0 | 1.0 / 1.0 | 1.0 / 1.0 | 1.0 / 1.0 | 1.0 / 1.0 | 1.0 / 1.0 | 1.0 / 1.0 | 1.0 / 1.0 | 1.0 / 1.0 | 1.0 / 1.0 | 0.9423 / 0.955 |
| Min. class recall | 0.7311 (contract) | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 0.7805 (application) |
| Held-out-layout accuracy | 0.8533 | 1.0 (optimistic, see below) | 1.0 (optimistic) | 1.0 (optimistic) | 1.0 (optimistic) | 1.0 (optimistic) | 1.0 (optimistic) | 1.0 (optimistic) | 1.0 (optimistic) | 1.0 (optimistic) | 1.0 (optimistic) | 1.0 (optimistic) | 1.0 (optimistic) | 1.0 (optimistic) | 1.0 (optimistic) | 1.0 (optimistic) | 1.0 (optimistic) | 1.0 (optimistic) | 1.0 (optimistic) | 1.0 (optimistic) | 1.0 (optimistic) | 1.0 (optimistic) | 1.0 (optimistic) | 1.0 (optimistic) | 1.0 (optimistic) | 0.84 |
| ECE (calibrated / uncalibrated) | 0.0629 / 0.0908 | 0.0671 / 0.1228 | 0.0671 / 0.1228 | 0.0671 / 0.1228 | 0.0671 / 0.1228 | 0.0671 / 0.1228 | 0.0671 / 0.1228 | 0.0671 / 0.1228 | 0.0671 / 0.1228 | 0.0671 / 0.1228 | 0.0671 / 0.1228 | 0.0671 / 0.1228 | 0.0671 / 0.1228 | 0.0671 / 0.1228 | 0.0671 / 0.1228 | 0.0671 / 0.1228 | 0.0671 / 0.1228 | 0.0671 / 0.1228 | 0.0671 / 0.1228 | 0.0671 / 0.1228 | 0.0671 / 0.1228 | 0.0671 / 0.1228 | 0.0671 / 0.1228 | 0.0764 / 0.1304 | 0.0599 / 0.1234 | 0.0391 / 0.1211 |
| Overconfidence error | 0.0112 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0092 |
| Classification threshold / review rate | – / 0.2812 | 0.971 / 0.2812 | 0.971 / 0.2812 | 0.971 / 0.2812 | 0.971 / 0.2812 | 0.971 / 0.2812 | 0.971 / 0.2812 | 0.971 / 0.2812 | 0.971 / 0.2812 | 0.971 / 0.2812 | 0.971 / 0.2812 | 0.971 / 0.2812 | 0.971 / 0.2812 | 0.971 / 0.2812 | 0.971 / 0.2812 | 0.971 / 0.2812 | 0.971 / 0.2812 | 0.971 / 0.2812 | 0.971 / 0.2812 | 0.971 / 0.2812 | 0.971 / 0.2812 | 0.971 / 0.2812 | 0.971 / 0.2812 | 0.967 / 0.2812 | 0.922 / 0.1725 | 0.847 / 0.1325 |
| Field threshold | 0.475 | 0.539 | 0.475 | 0.475 | 0.475 | 0.475 | 0.475 | 0.475 | 0.475 | 0.475 | 0.475 | 0.475 | 0.475 | 0.475 | 0.475 | 0.475 | 0.475 | 0.475 | 0.475 | 0.475 | 0.475 | 0.475 | 0.475 | 0.475 | 0.475 | 0.475 |
| Extraction micro-F1 (true type / end-to-end) | 0.9646 / 0.9443 | 0.9486 / 0.9486 | 0.9646 / 0.9646 | 0.9651 / 0.9651 | 0.9651 / 0.9651 | 0.9651 / 0.9651 | 0.9651 / 0.9651 | 0.9651 / 0.9651 | 0.9651 / 0.9651 | 0.9657 / 0.9657 | 0.9657 / 0.9657 | 0.9657 / 0.9657 | 0.9657 / 0.9657 | 0.9657 / 0.9657 | 0.9657 / 0.9657 | 0.9657 / 0.9657 | 0.9657 / 0.9657 | 0.9657 / 0.9657 | 0.9657 / 0.9657 | 0.9657 / 0.9657 | 0.9657 / 0.9657 | 0.9657 / 0.9657 | 0.9657 / 0.9657 | 0.9651 / 0.9651 | 0.9651 / 0.9651 | 0.9651 / 0.9467 |
| Classifier p50 latency | ~1.3 ms per document (machine dependent) | ~1.4 ms | ~1.2 ms | ~1.3 ms | ~1.3 ms | ~1.3 ms | ~1.3 ms | ~1.3 ms | ~1.3 ms | ~1.3 ms | ~1.3 ms | ~1.4 ms | ~1.4 ms | ~1.4 ms | ~1.4 ms | ~1.4 ms | ~1.4 ms | ~1.4 ms | ~1.3 ms | ~1.5 ms | ~1.3 ms | ~1.3 ms | ~1.5 ms | ~1.3 ms | ~1.3 ms | ~1.3 ms |

All share the same algorithm: TF-IDF (word 1–2-grams + character 3–5-grams), then logistic regression, then sigmoid calibration on the validation split. All numbers in this table are on the synthetic test split.

- 0.9.0 and 1.0.0 differ only in their training layouts. The bootstrap retrains 0.9.0 with the current extractor, so a fresh deployment's 0.9.0 runs `rules-1.22.0`; its classification, and the gate it fails, don't depend on the extractor. The published report was exported with `rules-1.2.0` and isn't re-checked.
- 1.0.0 and 1.1.0 to 1.1.20 have the same classifier configuration and data, so every classification number is identical. The synthetic test numbers of 1.1.3 to 1.1.6 are also identical to 1.1.2's in extraction: `rules-1.5.0` and `rules-1.6.0` change nothing on the synthetic splits, and `rules-1.7.0` and `rules-1.8.0` only add review flags, which these numbers don't count. 1.1.7 finds four more sick-leave dates on the test split, all right, so its extraction is slightly better. 1.1.8's test numbers are 1.1.7's: its start date rule is for a contract layout of template set v2, which the test split doesn't use, and its name warning needs a page image, which synthetic documents don't have. 1.1.9's to 1.1.17's are the same too. They differ in the extractor, and therefore possibly in the field threshold, which is re-selected on validation for the extractor it will run with. A new extractor means a new model version even when the threshold doesn't move, because the package records the extractor it was evaluated with.
- 1.2.1 differs from 1.1.1 in its training data and in keeping name-like third-party terms out of its vocabulary. 1.2.0, the same without that filter, is withdrawn (see [Training on third-party data](#training-on-third-party-data-slice-4)); [its report](document-classifier-1.2.0.md) is kept.
- 1.3.0 adds the filled forms' training splits and fails a source gate: it calls every held-out application a medical certificate ([1.3.0](#training-on-third-party-data-slice-4)). Its report is kept; it isn't released, and it can't be rebuilt from the current code (the application training split has grown).
- 1.4.0 adds five application training forms and holds out an application family in validation. It passes every external gate and fails `test_min_class_recall` on synthetic applications in held-out layouts ([1.4.0](#training-on-third-party-data-slice-4)). Its report is kept; it isn't released.
- 1.0.0 and 1.1.0 to 1.1.8 can't be reproduced from the current code. Their reports are kept as released, as the record of what ran in production.
- The extractor runs from the code, not from the package: an inference worker built from the current code runs `rules-1.27.0` with any model (since 2026-12-24; for every type but the receipt, it reads the same as `rules-1.22.0`), while 1.1.19's report shows `rules-1.21.0`, 1.1.18's report shows `rules-1.20.0`, 1.1.17's report shows `rules-1.19.0`, 1.1.16's report shows `rules-1.18.0`, 1.1.15's report shows `rules-1.17.0`, 1.1.14's report shows `rules-1.16.0`, 1.1.13's report shows `rules-1.15.0`, 1.1.12's report shows `rules-1.14.0`, 1.1.11's report shows `rules-1.13.0`, 1.1.10's report shows `rules-1.12.0`, 1.1.9's report shows `rules-1.11.0`, 1.1.8's shows `rules-1.10.0`, 1.1.7's shows `rules-1.9.0`, 1.1.6's `rules-1.8.0`, 1.1.5's `rules-1.7.0`, 1.1.4's `rules-1.6.0` and 1.2.1's `rules-1.3.0`.

## How 1.0.0 came about: read this before quoting its numbers

Everything in this section applies to 1.1.0, 1.1.1, 1.1.2 and 1.1.3 as well, which have the same classifier.

1. **0.9.0 failed a gate.** Its training data had one contract layout, so it recalled only 73% of contracts. Most misses were the held-out memorandum-of-understanding layout. The gate `min_class_recall ≥ 0.8` blocked promotion, and the model registry refuses to promote it. 0.9.0 is kept in the registry as evidence that the gates work.
2. **Fix: more diverse training layouts** (template set v2 adds a framework-agreement contract layout and an e-service application layout). The test split is identical for v1 and v2; test-only layouts are never used for training.
3. **Bias disclosure.** The v2 layouts were designed *after* looking at 0.9.0's failures. 1.0.0's held-out-layout score of 1.0 is therefore **optimistically biased**: the held-out layouts are no longer independent of the development decisions. An unbiased estimate needs fresh held-out layouts that nobody looked at, which is the next evaluation step.
4. **Calibration gate changed after measurement.** The original gate was ECE ≤ 0.06. 1.0.0 has ECE 0.0671, and *all* of it is underconfidence: overconfidence error is 0.0. The gate now has two parts: overconfidence error ≤ 0.03 (strict) and ECE ≤ 0.1 (loose). The reasoning:
   - Overconfidence lets wrong predictions bypass review, which is a safety risk.
   - Underconfidence only sends correct predictions to review, which costs reviewer time.

   The change was made after seeing the number. It is recorded here and in `ml/training/quality_gates.json` so that a reader can judge it.

## Extraction

The extractor is rule-based (`ml/extraction`). Each field has anchored patterns with a strength, plus parsers that normalize dates, amounts, IBANs and names. Every value keeps its page, character span and word bounding boxes. Field confidence is pattern strength × parse quality × OCR confidence × agreement between candidates.

| Field F1 (1.1.3, test; the same as 1.1.2) | All docs (end-to-end) | Held-out layouts | OCR-noise slice |
|---|---|---|---|
| micro | 0.9651 | 0.9568 | 0.8559 |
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
| `rules-1.3.0` (released as models 1.1.1 and 1.2.1): invoices from FATURA's training sample. Abbreviated months and dates after a mid-line `Date:` label, `Invoice ID`, due-amount labels, vendor names by legal form, letterhead or title line, currency codes over symbols, and review hints for low OCR word confidence and implausible totals | vendor_name F1 0.9163 → 0.9221, invoice_date 0.9854 → 0.9875, micro-F1 0.9646 → 0.9651; on FATURA test, together with the OCR change, wrong unflagged values 228 → 9 (invoice numbers), 175 → 0 (totals), 36 → 0 (currency) |
| `rules-1.4.0` (released as model 1.1.2): US forms' names and dates, from the filled forms' training splits ([below](#rules-140-us-forms-model-112)) | physician_name 0.9551 → 0.9667, applicant_name 0.9908 → 0.9846, micro-F1 unchanged (0.9651); on the US test forms, names and dates wrong and unflagged 274 (700 forms) → 3 (900 forms) |
| `rules-1.5.0` (released as model 1.1.3): text read with English and Swedish data. A total is never a `SUB TOTAL`; one stray mark before an FMLA period's dates ([below](#rules-150-english-and-swedish-ocr-model-113)) | synthetic splits unchanged; on FATURA's training sample read with `eng+swe`, wrong unflagged totals 65 → 3 |

The `rules-1.2.0` rules were developed on CUAD's training split and the synthetic validation split. CUAD's test split was measured once, afterwards. The wrapped-name defect was a *silent* error found by processing the sample documents end to end: a truncated name was accepted with confidence 0.88. Two changes followed:

- Rules that might truncate a value now attach an explicit `possibly_truncated` hint.
- Routing turns that hint into a review reason, whatever the learned field threshold is.

### rules-1.4.0: US forms (model 1.1.2)

Names and dates on US federal forms, developed on the filled forms' training splits (19 families, 40 fills each) and checked on the synthetic validation split, FATURA's and CUAD's training splits:

- **Dates:** a document's numeric date order is read from the document itself: `mm/dd/yyyy` hints (also as OCR misreads them), "Month, Day, Year", and dates that are valid in only one order. A date that could be either, on a document that shows neither, keeps the day-first reading and gets the `date_order_unknown` review hint. Rules for US labels: signature dates, "Date signed", "Today's date", "Date (mm/dd/yyyy)" boxes, and the FMLA incapacity period.
- **Names:** a name is a run of capitalised words that stops at a form word ("Last", "Date", "Social Security", a job title) instead of running to the end of the line, so a label after the name on the same line is no longer taken with it. Rules for names under their labels, names written "Last, First", and first and last name in separate boxes. "Dr." and credentials (MD, DO, NP, PA-C, …) are dropped. Two review hints: `name_implausible` (one word, a digit, or a name that runs onto the next line) and `name_role_unclear` (a medical form that names only the employee, who may not be the patient). An implausible name ranks lower and no longer stops weaker rules from being tried.

Results, as measured ("correct" and "wrong" count unflagged values only):

| | `rules-1.3.0` | `rules-1.4.0` |
|---|---|---|
| Training forms (development), names: correct / wrong and unflagged | 64 / 218 (plus 7 wrong only in a diacritic) | 747 / 28 (plus 93 wrong only in a diacritic) |
| Training forms (development), dates: correct / wrong and unflagged | 0 / 17 | 483 / 5 |
| Validation families (6 families, 240 forms, measured once) | 0 correct, 80 names wrong and unflagged | 16 correct physician names, 1 wrong and unflagged (a diacritic) |
| Synthetic test, micro-F1 (end to end / held-out layouts) | 0.9651 / 0.9578 | 0.9651 / 0.9568 |
| US test forms (measured once each) | 0 correct, 274 wrong and unflagged (700 forms, second measurement) | 67 correct, 3 wrong and unflagged (900 forms) |

- **OCR loses diacritics, and no rule can restore them.** Tesseract with the English model reads "Ström" as "Strém" or "Str6m" and "Almqvist" as "Almavist". Most of the training forms' remaining wrong names are of this kind. Names with a digit get the `name_implausible` hint; the others don't.
- **The rules don't transfer to new layouts.** On the validation families and the test forms most fields are missing, which routing sends to review. The gain on unseen forms is in safety, not accuracy.
- **Disclosure: the synthetic test split was measured twice.** The first measurement, with an earlier state of `rules-1.4.0`, showed `applicant_name` recall 0.9878 → 0.9756 and `physician_name` precision 0.977 → 0.966 against 1.1.1. The test documents weren't inspected. The cause was looked for on 4,000 fresh noisy documents from the synthetic *training* layouts (seed 1000, in no split), which showed two defects: an OCR-misread letter cut a name short and that fragment hid a complete name further down, and "Dr," (OCR's comma for the full stop) was taken as a name. Both were fixed, as was a full stop ending a name, so these changes were designed after a test result. The second measurement is the one in the table: `physician_name` improved (F1 0.9551 → 0.9667), `applicant_name` still loses 2 of 164 documents (2 of 52 in held-out layouts, the same 2 in the noise slice). Those 2 aren't reproduced on training layouts and weren't chased further, since only the held-out layouts could show their cause.
- The validation families were scored once, with both extractors, after development had ended.

### rules-1.5.0: English and Swedish OCR (model 1.1.3)

Since 2026-12-11 the OCR reads with English and Swedish data (`eng+swe`, [ADR 0004](../adr/0004-ocr-engine.md)), so that `å`, `ä` and `ö` in names survive. The change was measured on the training splits first: the forms' names improved, but FATURA's training invoices got worse, mostly through the rules. `rules-1.5.0` fixes what the rules could, on the training splits read with `eng+swe` only:

- **Totals:** the invoices print `SUB_TOTAL`, which the combined model often reads as `SUB TOTAL`; the total rules then took the subtotal. A total is now never preceded by "sub " or "sub-".
- **FMLA incapacity period:** `to .06/17/2026`, a stray mark before the date, made the WH-380-F period rule miss both dates. One stray mark is now allowed before each date.

Results on the training splits, as measured ("correct" and "wrong" count unflagged values only):

| | English OCR, `rules-1.4.0` | English + Swedish OCR, `rules-1.4.0` | English + Swedish OCR, `rules-1.5.0` |
|---|---|---|---|
| Forms, names: correct / wrong (plus wrong only in a diacritic) | 747 / 28 (93) | 910 / 5 (72) | 910 / 5 (72) |
| Forms, dates: correct / wrong | 483 / 5 | 495 / 5 | 496 / 5 |
| Forms, incapacity dates missing | 15 | 22 | 14 |
| FATURA, `total_amount` wrong (620 values) | 0 | 65 | 3 |
| FATURA, `invoice_number` wrong (720 values) | 6 | 13 | 13 |
| FATURA, a total on an invoice without one | 41 | 68 | 42 |

- The synthetic training and validation splits, and 4,000 fresh noisy documents from the training layouts (seed 1000), give the same values with both rule sets. Model 1.1.3's synthetic test numbers are identical to 1.1.2's; the split was measured once more, as part of training 1.1.3.
- 1.1.2's classifier reads the `eng+swe` text as before on the training splits: none auto-accepted, accuracy 36.5% on the medical forms, 77.8% (76.7%) on the applications and 99.9% on FATURA.
- **What remains:** most diacritic errors are a capital `Ö` read as `O` ("Öberg" as "Oberg"). The invoice-number misreads (`/` as `I`, `d` as `4`, `5` as `S`) are the Swedish model's and no rule was written for them: one would have to guess FATURA's numbering.
- **Test splits, measured once each with 1.1.3:** FATURA loses some invoice numbers and totals ([fifth measurement](#third-party-data-invoices)). On the US test forms `physician_name` improves and nothing gets worse ([fourth measurement](#third-party-data-medical-certificates-and-applications-slice-3)). CUAD is text, not OCR, and is unchanged.

### rules-1.11.0: amounts printed in an unusual way (model 1.1.9)

A code review on 2026-12-15 found that amounts could be read wrongly without a warning: `100.5` became 1005.00 or 100.00, and `-500.00` became 500.00. `rules-1.11.0` changes:

- **Amounts.** One digit after the separator counts as a decimal (`100.5` is 100.50). An amount with a minus sign, in brackets or with unusual separators gets the hint `amount_unclear`, so a person checks it. AURORA doesn't store negative amounts; the value is shown without its sign. A lone `.,` is no amount any more.
- **Currency.** `KR` and `Kr` count as `kr`.
- **Contract periods.** `05/06/20 - 06/01/20` ends before it starts if the day comes first, so it is read month first.
- **Names from two boxes** (`FIRST NAME`, `LAST NAME`) are highlighted and checked box by box, without the labels between them.
- **Speed.** The patterns no longer take quadratic time on pages with many blank lines.

Compared on the training splits (CUAD, FATURA, the US forms, VRDU) and on synthetic training and validation:

| | Changed |
|---|---|
| CUAD, FATURA, US forms | nothing |
| VRDU | 8 dates of contract periods, read month first |
| Synthetic | 9 amounts have another value. All were wrong; 5 are right now, and the other 4 (digits misread) are flagged. 8 more only get the hint or include one more digit |

No right value became wrong. On synthetic validation, 29 documents have an error and no flag (31 before) and 204 of 600 go to review (202 before); on 127 of those nothing is wrong, as before. (Since 2026-12-16 the [report](review-load-1.1.9.md) shows 21, 202 and 117 with the same model: [fewer questions about dates](unnecessary-reviews.md#step-5-dates-that-can-only-be-day-first-built-2026-12-16), and [warnings for characters that look misread](unnecessary-reviews.md#the-other-side-errors-nobody-is-warned-about-built-2026-12-16).) 1.1.9 passes every gate. The classifier, both thresholds and the synthetic test numbers are 1.1.8's. No third-party test split was measured.

### rules-1.12.0: warnings where a scan damaged the label or the value (model 1.1.10)

An optional field that wasn't found gets the [likely-missed warning](#warn-about-likely-misses-planned) only when its label is printed correctly with a fitting value behind it. `rules-1.12.0` also warns when the label or the value is damaged, and covers a letter's reference number. No value is proposed.

**The first idea was misread letters in labels only** (`Payrnent due`). It looked good on the synthetic noise, whose letter mix-ups are the ones the rule knows. Tesseract on degraded pages showed something else: it damages punctuation and dates far more often (`Payment. due`, `Reference;`, `June 14. 2026`, `20.06 2026`). So the rule covers both.

Measured on synthetic training documents without noise, rendered as pages, degraded in four ways (`fair`, `poor`, `severe` and blurred) and read by Tesseract. The rule was designed on the first set. The second was scored once, when the rule was fixed:

| | Values missed | Warned before | Misread letters only | `rules-1.12.0` |
|---|---|---|---|---|
| 240 documents, for the design | 62 | 18 | 19 | 53 |
| 300 fresh documents | 65 | 14 | 17 | **53** |

Rightly empty fields on these pages got no warning. On the third-party training and development documents:

| | Rightly empty fields | Warned before | `rules-1.12.0` |
|---|---|---|---|
| CUAD (408 contracts) | 795 | 12 | 13 |
| FATURA (800 invoices) | 360 | 0 | 0 |
| VRDU (development documents) | 72 | 0 | 0 |

- **It finds nothing new on those real documents.** They have 18 missed values; 11 had a warning before, and the same 11 have one now. The gain is shown on simulated bad scans only.
- **Nothing else changed:** no value, confidence or other warning, on any training document, on synthetic validation or on the degraded pages.
- On synthetic validation, documents with an error and no flag fall from 21 to 15, and unnecessary reviews stay at 117 ([report](review-load-1.1.10.md)).
- 1.1.10 passes every gate, with 1.1.9's classifier, thresholds and synthetic test numbers. No third-party test split was measured.

### rules-1.13.0: the date of the agreement as a proposed start date (model 1.1.11)

`rules-1.12.0` misses the start date in 126 of the 167 CUAD training contracts whose effective date is known. In 124 of them the date is in the text, in 114 within the first 3,000 characters, mostly as `entered into as of March 1, 2019` or `this 1st day of March, 2019`. The rules only knew wordings such as `start date` and `effective as of`.

`rules-1.13.0` reads this date from the opening sentence, only where nothing states a start date. The day an agreement was made isn't always the day it starts, so the value **always goes to a person**, with the reason that it is the agreement's date. A contract without a start date went to review before too, so no review is added: the reviewer checks a date instead of searching for one.

Measured on CUAD's 408 training contracts:

| | `rules-1.12.0` | `rules-1.13.0` |
|---|---|---|
| Effective date known (167): right | 38 | **137** (99 of them flagged) |
| wrong, without a warning | 3 | 3 |
| wrong, with the warning | 0 | 9 |
| missed | 126 | 18 |
| No usable effective date (241): date proposed, with the warning | 0 | 97 |

- **These numbers are optimistic.** The wordings come from the same contracts, and there are no fresh real contracts to check them on. CUAD's test split was not measured again.
- **Many of the 97 can be wrong.** In 52 of them the labelled effective date isn't a plain date, for example the day of the last signature. This is why the warning never goes away by itself.
- **Nothing else changed:** no other value, confidence or warning, on any training document, on synthetic validation or on the degraded pages (6,968 documents and scans). On synthetic and VRDU contracts the rule never fires, so it doesn't help there.
- 1.1.11 passes every gate, with 1.1.10's classifier, thresholds, synthetic test numbers and [review load](review-load-1.1.11.md).
- `contract_value`, `due_date` and `reference_number` still aren't found on the synthetic held-out layouts. Rules for those can't be developed without reading the test layouts.

### rules-1.14.0: numbers the scan cut off (model 1.1.12)

On generated scans of the 302 clean training letters in four conditions (1,208 scans), 4 lost their reference number without a warning, but 35 had a **wrong** one that nobody was warned about. Two signs explain 31 of the 35:

- **Digits behind the number:** `REF2 7170` is read as `REF2`, and `REF-2024.63504` as `REF-2024`. `rules-1.14.0` gives such an invoice, contract, application or reference number the hint `number_cut_off`. Dates, amounts and words behind a number don't count. The rest isn't joined to the number, because what stands between them may have been a digit.
- **A letter for a digit:** `REFS8253` instead of `REF58253`. This is the validation rule `number_characters`, which knew only `O` in this place. Since ruleset `2026.3` it also knows `I`, `L`, `S`, `B` and `Z` behind `INV`, `REF`, `APP` or `CASE` and before three digits.

Both only ask a person. No value changes.

| | Before | After |
|---|---|---|
| The letters on which the signs were found (1,208 scans): wrong number, not reviewed | 35 | 4 |
| Right number, not reviewed | 815 | 815 |
| **Fresh scans** (1,920, of 480 training documents, 120 of each type; run once): wrong number, not reviewed | 27 | **12** |
| Right number, not reviewed | 902 | 901 |

- **The gain is almost only in letters:** on the fresh scans, 15 fall to 2. Contracts go from 6 to 5, applications from 4 to 3, and invoices stay at 2. The fresh scans have new noise, but the documents come from the same generator, and the letters among them are some of the same letters.
- **What remains:** a digit read as another digit (no sign shows that), several letters in a row (`APPOO1094`), and prefixes the rule doesn't know (`AGRO5374`, `CTRO57262`). The rule wasn't changed after this check.
- **The one extra review** is a speck read as ` 3` behind a right number.
- **On real documents it shows little.** Of the 753 numbers read right on FATURA's training and validation images and VRDU's development contracts, it questions none, but it also finds none of FATURA's 32 wrong numbers. On CUAD's training contracts it questions 3 numbers that have no label to compare with.
- **Nothing else changed:** no value, confidence or other hint on 6,968 documents and scans.
- 1.1.12 passes every gate, with 1.1.11's classifier, thresholds, synthetic test numbers and [review load](review-load-1.1.12.md). Synthetic validation is text with simulated noise, in which no number is cut off. No third-party test split was measured.

### rules-1.15.0: a number has at least one digit (model 1.1.13)

The rules took the word behind a label for the number, whatever it was. A heading `APPLICATION` above `Application number: APP-2023-550023` gave the number `APPLICATION`, and an empty `Invoice number:` above `Supplier: ...` gave `SUPPLIER`. Both had high confidence and no warning. Since `rules-1.15.0` an invoice, contract, application or reference number needs a digit.

Synthetic documents don't show the fault, but the real ones do. On the third-party training and validation data:

| | Documents | Number without a digit, before | After |
|---|---|---|---|
| VRDU invoices | 62 | 54 (all `INVOICE`) | 0 |
| CUAD contracts | 408 | 22 (`LATER` from `no later than`, `VEMBER` from `November`) | 0 |
| VRDU contracts | 78 | 0 | 0 |
| FATURA invoices | 800 | 0 | 0 |

- **The field is now empty, not right.** Of the 62 VRDU invoices, 5 have a number now. Invoice, contract and application numbers are required, so an empty one always goes to a person.
- **Three numbers gain confidence** (0.776 to 0.97), because the words that competed with them are gone. They have no label in these sources, so whether they're right isn't measured.
- **Some starts of real numbers are gone, too.** In CUAD, `DDCX` and `MBGCR` were the first part of a number with spaces in it. On the degraded synthetic scans it's `REFS` and `REF-`, once each; these letters now get the warning `likely_missed` instead of `number_cut_off`.
- **Nothing else changed** on 6,968 documents and scans.
- **An empty letter reference gets no warning**, because it's optional and nothing looks like a value.
- 1.1.13 passes every gate, with 1.1.12's classifier, thresholds, synthetic test numbers and [review load](review-load-1.1.13.md). No third-party test split was measured.

### rules-1.16.0: invoice numbers and dates beside their label (model 1.1.14)

The text of VRDU's invoices lists the labels first (`Invoice #`, `Invoice Date`, `Invoice Month`) and the values after them, so a rule that expects the value behind its label finds nothing. On the page, the value stands directly right of the label. `rules-1.16.0` looks there, as `rules-1.6.0` does for contract numbers, and only where the text gave no value. Different values on two pages give none.

Measured on VRDU's 62 development invoices:

| | `rules-1.15.0` | `rules-1.16.0` |
|---|---|---|
| Invoice number found | 5 | **57** |
| Invoice date found | 0 | **57** (1 flagged, because day and month could be swapped) |

VRDU has no labels for these two fields, so whether they're right was checked indirectly:

- **Numbers:** for 54 of the 56 numbers beside a label, the document's order number is known. 50 begin with it, as is usual on this form, and none is equal to it. The other four are numbered in another style. The 57th comes from the text rule and is wrong: it's part of an address.
- **Dates:** 56 documents also print the month of the invoice. 55 dates fall in it. The one that doesn't is the flagged one.

What it's worth:

- **No review is saved.** The model isn't sure of the type of any of the 62, so all go to a person. It takes 18 for another type, and those get the invoice's fields only once someone corrects the type. For the rest, the reviewer checks a number and a date instead of searching for them.
- **Shown for one layout only:** invoices of US TV stations, nearly all on the same form. The rule was written on the documents it was measured on.
- **Nothing else changed** on 6,968 training documents and scans, 800 FATURA invoices among them.
- 1.1.14 passes every gate, with 1.1.13's classifier, thresholds, synthetic test numbers and [review load](review-load-1.1.14.md). No third-party test split was measured.

### rules-1.17.0: whom an invoice is paid to (model 1.1.15)

VRDU's invoices name no vendor with a label. Until `rules-1.16.0`, 41 of the 62 development invoices got no vendor, and on 12 of the other 21 it was the customer or its agency, always with a warning. Whom the invoice is paid to stands on the page under `Remit To`, `Remit Address` or `Payment To:`, often only as the station's call sign. `rules-1.17.0` takes the name from there, beside the label or on the line under it in the same column, where no label named the vendor. Decided with the project's owner on 2026-12-17: a call sign counts as the vendor, with less confidence.

- **Confidence:** 0.85 for a company's name, 0.6 for a call sign or another single word, both lowered further for a poor scan. A `Vendor:` label gives 0.95.
- **Warnings:** a single word that is no call sign gets `name_implausible`. Different names on the pages give no vendor, so a person decides. A `DUPLICATE` stamp is passed over.
- **A company beats its station:** where both stand under such labels, the company's name is taken.
- **The text's order is no evidence here:** the PDF's text can put `Billing Address:` right before the name under `Remit To`, which made the customer check remove it.

Measured on VRDU's 62 development invoices. VRDU has no vendor labels, so the name was compared with the station printed in the invoice's own `Property` box:

| | `rules-1.16.0` | `rules-1.17.0` |
|---|---|---|
| Vendor found | 21 | **60** |
| The station in the `Property` box | 1 | **45** |
| The station's owner or its receivables company | – | 10 |
| The same station, read or branded differently | – | 2 |
| No `Property` box to compare with | – | 3 (one misread, flagged) |
| Confidence 0.6 or less (call sign or single word) | – | 46 |
| Flagged (`name_implausible`) | – | 3 |

The 2 without a vendor: one has no payment label, and one reads the call sign differently on its two pages.

What it's worth:

- **No review is saved.** All 62 still go to a person, because the model isn't sure of their type. The reviewer checks a name instead of looking for it, and no longer sees the customer offered as the vendor.
- **Two station codes are flagged although they look right:** they don't start with K or W, so they count as single words. That is the cautious side.
- **Shown for one layout only:** invoices of US TV stations. The rule was written on the documents it was measured on.
- **Nothing else changed** on 6,968 training documents and scans, 800 FATURA invoices among them: no synthetic or FATURA invoice has these labels.
- 1.1.15 passes every gate, with 1.1.14's classifier, thresholds, synthetic test numbers and [review load](review-load-1.1.15.md). No third-party test split was measured.

### rules-1.18.0: a review's corrections, checked on development data (model 1.1.16)

A code review on 2026-12-17 changed some extraction rules without a new version, so predictions said `rules-1.17.0` for rules that weren't. `rules-1.18.0` releases them, with two corrections made after measuring them on development data:

- **Norwegian IBANs**, the only ones with 15 characters, are read. The review allowed 15 characters for every country. On one poor synthetic scan that read a Swedish IBAN cut short by a misread character, unflagged, where `rules-1.17.0` found none; now only an IBAN starting with `NO` may have 15.
- **A minus sign or bracket set apart by spaces** (`- 500.00`, `( 500.00 )`) gets the hint on unclear amounts, like one written next to the number.
- **The subtotal a total is compared with** is the nearest one above it, where a page has several. The review ignored a subtotal below the total; a "total" above every subtotal is often no total at all, and on one FATURA training invoice the value taken from an item's description lost its hint. Without a subtotal above, the first below is used again.
- **Patterns on long lines can't slow down**, and a subject, sender or party name is read the same way as before.

Measured against `rules-1.17.0` on the 6,968 training documents and scans (synthetic training and validation, the training splits of CUAD, FATURA and the forms, VRDU's development documents, and the simulated scans): **one output differs.** A right total on a badly degraded scan gets the hint on unclear amounts, because the scan read `Total amount due- SEK …`. No value or confidence changed. The two corrections were designed on these documents, and no test split was measured.

1.1.16 passes every gate, with 1.1.15's classifier, thresholds, synthetic test numbers and [review load](review-load-1.1.16.md). VRDU's reserve was measured with 1.1.15 and `rules-1.17.0` as released, and stays so (`scripts/evaluate_vrdu.py` loads those rules from git).

### rules-1.19.0: dates whose comma a scan damaged (model 1.1.17)

A scan often reads the comma of a date such as `August 15, 2024` as a semicolon or a full stop: on the generated development scans, 57 of 573 dates written with a month name. No rule read them, so the value was missing; since `rules-1.12.0` an optional field then got the [warning on likely misses](#rules-1120-warnings-where-a-scan-damaged-the-label-or-the-value-model-1110). On the old sample certificate scan, the sick-leave end date was lost this way (`to August 15; 2024`). `rules-1.19.0` reads such a date, only with a year from 1900 to 2099 and no number right after it (`March 15. 1500.00` isn't one), at a lower quality (0.85 instead of 0.98), so its confidence is lower than a clean date's. A colon isn't read: it didn't occur on the scans.

Measured against `rules-1.18.0` on the same 6,968 training documents and scans as `rules-1.18.0`: **65 values change, all of them dates, nearly all on degraded scans.**

- 63 were missing and are now right; one was wrong and is now right.
- One CUAD training contract gets an end date that its labels don't have. Its text says it is "in effect until March 18. 2021", so the value is what the contract says; by the labels, it's a value where there should be none.
- No value that was right changes, and nothing else differs.
- The new values' confidences are 0.72 to 0.91, above the field threshold of 0.475, so they don't cause a review of their own.

1.1.17 passes every gate, with 1.1.16's classifier, thresholds and synthetic test numbers. On synthetic validation, an invoice date that was missing is now read: 136 documents instead of 137 are flagged, on 46 of them nothing is wrong, and 15 have an error and no flag, as before ([review load](review-load-1.1.17.md)). No test split was measured. VRDU's reserve stays measured with 1.1.15 and `rules-1.17.0`.

### rules-1.20.0: warnings for misread letters on noisy scans (model 1.1.18)

On synthetic validation, 15 documents with simulated OCR noise had an error that no warning pointed to, nearly all of them letters misread in a name, a company or a subject (`Lakeside County Adrninistrative Board`). `rules-1.20.0` adds review hints for them. No value or confidence changes. The plan, the development numbers and the criterion are in [Warnings for misread letters](misread-words.md); the criterion was written before validation was measured.

- **`word_misread`:** a word in a name, a company or a subject that the OCR's own English and Swedish dictionary doesn't know, but would know with one letter read as OCR typically misreads it (two in words of 8 letters or more), or two lower-case words run together.
- **`digit_misread`:** a number that ends in a letter that looks like a digit (`REF1200O`). A letter between two digits already gets the validation warning `number_characters`.
- **`number_cut_off`** also for an amount with digits and digit-like letters right behind it (`SEK 139 0S7,40` read as 139).
- **The warning on likely misses** also behind a damaged year (`2O23`), a damaged subject label (`Subjcct:`) and a damaged IBAN (`5E80 9528 …`).

On training data only: on 2,160 Tesseract readings of degraded synthetic pages, 36 wrong values that had no hint get one, 62 missed IBANs get the warning on likely misses, and none of 9,302 right values gets a new hint. On the third-party training splits (12,390 values), 13 values get a new hint: 10 wrong, 1 right, 2 without gold.

1.1.18 passes every gate, with 1.1.17's classifier, thresholds and synthetic test numbers. On synthetic validation, documents with an error and no flag fall from 15 to 4, and documents flagged although nothing is wrong rise from 46 to 47; the 448 clean documents are flagged exactly as before ([review load](review-load-1.1.18.md), [result](misread-words.md#result-2026-12-18-passes)). The word list adds about 40 MB to the inference worker's memory; extraction stays well under a millisecond per document. No test split was measured.

### rules-1.21.0: letters from Swedish authorities (model 1.1.19)

1.1.18 read none of the reference numbers, subjects or senders of real letters from Swedish authorities, and half their dates ([measurement](external-letters.md#step-2-result-measured-once-on-2026-12-20)). `rules-1.21.0` adds Swedish month names, the date by *Datum* and the letterhead's other places for it, the sender's own reference by *Dnr*, *Diarienummer* and the like, and a sender proposed for review from the names of Swedish public bodies. Subjects are read as before. The rules were developed on 100 hand-labelled training letters only. A first attempt, which also read subjects, failed its check on 50 more; this second attempt, designed after that and disclosed as such, passed a check on 50 other letters ([plan and results](external-letters.md#step-1-swedish-letter-rules-rules-1210-synthetic-only-model-1119)).

On synthetic training and validation, the degraded scans and the third-party training splits, no value, confidence or hint changes (6,968 documents). 1.1.19 passes every gate, with 1.1.18's classifier, thresholds, synthetic test numbers and review load. On the 349 test letters, measured once: dates found 51.0% → 92.7%, references 0% → 74.2% at 90.4% precision, with 19 wrong without a flag, and senders 0% → 47.6%, all of them for review ([report](external-letters-1.1.19.md)).

### rules-1.22.0: the text a scan brings, compared with its picture (model 1.1.20)

AURORA takes the values of such a scan from its text, which nobody sees. `rules-1.22.0` flags a value of any kind when AURORA's own reading of the picture has something else at its place. No value or confidence changes. On documents set aside for the check, all 149 replaced values are noticed, and 12 of 150 values that passed before are flagged (8.0%; 15% were allowed), on 5 of 9 invoices and 5 of 75 letters. The first development run failed because of a bug in the word boxes; the second, with the bug fixed and the same limits, passed ([plan and results](hidden-text-warning.md)). The built rule flags exactly the values the measuring script flags (287 values compared).

1.1.20 passes every gate, with 1.1.19's classifier, thresholds, synthetic test numbers and review load. Synthetic documents have no pictures, so the warning can't show in them.

## VRDU's reserve: the last real documents nothing was written on (pre-registered)

**The plan was written on 2026-12-17, before any of the 182 documents was opened or read by AURORA.** Only their number was counted, by script.

*Why.* Every rule for VRDU's layouts was written on its 300 development documents, and its test split has been looked at twice. The reserve is the only set of real documents that no rule, threshold or decision has seen. It answers one question: **do the rules for these forms, up to `rules-1.17.0`, hold on documents they weren't written on?** They can be measured once. After that, no untouched VRDU document is left.

*Fixed now:*
- **Documents.** The 182 of VRDU's 641 ad-buy forms that its unseen-layout split doesn't cover. Like the test split, documents that share a contract number with a development or test document are dropped, and their number is reported.
- **Text and type.** As for the test split: the production reading path in the OCR worker's image, with word boxes, and the heading rule for the type. Documents of unclear type aren't scored.
- **Model.** 1.1.15 (production, `rules-1.17.0`), and 1.2.1's classifier for the type only, in the same run. No training, no threshold or rule change before the measurement.
- **Contracts:** `contract_number`, `start_date`, `end_date` and `contract_value` against VRDU's labels, scored by the code that scored the test split.
- **Invoices.** VRDU labels no invoice number, date or vendor, so they are checked indirectly, by code that shares nothing with the extractor:

  | Field | Certainly wrong | Probably right | Not decided |
  |---|---|---|---|
  | `invoice_number` | equal to the labelled order number | begins with it | anything else |
  | `invoice_date` | outside the month printed beside `Invoice Month` | inside it | no month printed |
  | `vendor_name` | the labelled advertiser | the labelled station (`property`), compared by call sign | anything else, such as the station's owner |

  These checks are first run on the 62 development invoices and recorded here before the reserve is read. Only the checking code may be corrected then.
- **Reported:** per field, found, certainly wrong with and without a flag, probably right and not decided, with 95% Wilson intervals; for each type, recognised, auto-accepted, and auto-accepted with a wrong type. Counts only: no value from a document is quoted.

*What follows, fixed now:*
- **The rules hold** if, for each contract field, the share correct is within 15 percentage points of the test split's second use, and, for invoice numbers, dates and vendors, the share found is within 15 points of the development invoices'. Otherwise the overview and the case study say that the rules fit the documents they were written on.
- **Safety: the product owner decides** if 2 or more values are certainly wrong and unflagged, the same bar as for the test split, or if any document is auto-accepted with a wrong type. Until then, nothing changes in production.
- **Nothing is fixed because of the reserve.** A rule changed after it can't be measured on VRDU again, and that would be stated with the change.

*Limits, stated in advance.*
- **Not unseen layouts.** The reserve lies outside VRDU's split, so it can share layouts with the development documents. It shows whether the rules hold on more of the same forms, not on new ones.
- **Small.** If it resembles development, about 50 invoices and 70 contracts. No problem found among 50 would still allow a true rate of about 6%.
- **One industry, one country, mostly one year**, as before.
- **Invoice values are checked indirectly.** A number, date or vendor that is "not decided" may be right or wrong.
- **Personal data.** The documents stay in the git-ignored `data/external/`, and nothing from them is committed or quoted.

*Added after the development run, before the reserve was read (2026-12-17).* The checks were run on the 62 development invoices with `rules-1.17.0` (`scripts/evaluate_vrdu.py --report external-vrdu-reserve --split train --out-dir <dir>`):

| Field | found | probably right | certainly wrong | not decided | no reference |
|---|---|---|---|---|---|
| `invoice_number` | 57 | 50 | 0 | 5 | 2 |
| `invoice_date` | 57 | 56 | 1 (flagged) | 0 | 0 |
| `vendor_name` | 60 | 52 | 0 | 8, all the station's owner company | 0 |

Two corrections to the checking code came out of it, and none to the rules. VRDU often labels the station more than once, spelled differently, so every spelling is kept instead of none. A call sign counts wherever it stands in the name, since some vendors put a city first. Before them, 35 vendors matched the station. Where VRDU's annotators labelled a receivables company as the station, that company counts as the station, and a misread call sign that still contains the station's counts as matching it, though it is flagged. "Within 15 percentage points" means at most 15 points lower: a higher share isn't counted against the rules.

*Steps.* 1. This plan is committed. 2. The loader gets the reserve as a split, the evaluation script and the invoice checks are added and tested with invented documents, and the checks are run on the development invoices. 3. The reserve is read with the production OCR. 4. It is measured once, and the report and this README are updated with whatever comes out.

### VRDU's reserve: result

Measured once, on 2026-12-17 ([full report](external-vrdu-reserve.md)). The reserve has 181 documents: 76 contracts, 46 invoices, 20 orders and 39 unclear. One more was dropped because it shares a contract number with a development or test document.

| 1.1.15 (`rules-1.17.0`) | reference | reserve | wrong and unflagged |
|---|---|---|---|
| `contract_number` correct | 83% (test split) | 73 of 76 (96%) | 0 |
| `start_date` correct | 100% (test split) | 49 of 51 (96%) | 0 |
| `end_date` correct | 97% (test split) | 49 of 51 (96%) | 0 |
| `contract_value` correct | 88% (test split) | 69 of 76 (91%) | 0 |
| `invoice_number` found | 92% (development) | 45 of 46 (98%): 37 probably right, 8 not decided | 0 |
| `invoice_date` found | 92% (development) | 45 of 46 (98%): 44 probably right, 1 certainly wrong and flagged | 0 |
| `vendor_name` found | 97% (development) | 45 of 46 (98%): 38 the station, 7 not decided | 0 |

What follows, as fixed beforehand:

1. **The rules hold.** No share is more than 4 points below its reference, and most are above it. The rules for these forms weren't only fitted to the documents they were written on.
2. **No decision is needed.** No value is certainly wrong without a flag, and no invoice or contract is auto-accepted with a wrong type. 1.1.15 auto-accepts none of the 181. 1.2.1 auto-accepts 24 contracts, all of them contracts.
3. **No review is saved.** 1.1.15 is never sure of these documents' type, so each still goes to a person, who checks values instead of looking for them.
4. **Nothing changes because of it**, and VRDU has no untouched document left.

The reserve can share layouts with the development documents, so this shows the rules hold on more of the same forms, not on new ones. 1.1.15 calls 13 of the contracts and 7 of the invoices correspondence; none is accepted.

## Routing thresholds (selected on validation, reported on test)

| | Selection rule | 1.1.1 value | Test result |
|---|---|---|---|
| Classification | lowest threshold with ≥ 99% accuracy among accepted validation docs | 0.971 (1.2.1: 0.967) | coverage 71.9%, accepted accuracy 100%, **28.1% sent to review although all were correct** |
| Field | lowest threshold with ≥ 97% precision among accepted *synthetic* validation fields | 0.475 (1.0.0: 0.539) | 99.97% of predicted fields auto-accepted (1 of 3,794 flagged), accepted precision 98.2% |

For 1.2.1 the classification threshold is selected on the combined validation split. The field threshold is selected on synthetic validation only: third-party documents carry gold values for some fields only, so their unscored predictions would distort precision.

The 28% classification review rate is the cost of the underconfident calibration described above. A reviewer confirms these documents with one click, but it is avoidable work. Recalibrating (for example temperature scaling or isotonic regression on a larger validation set), measured against the same gates, was planned as the next improvement. **Measurements on 2026-12-14 point elsewhere:** on known layouts the document type causes almost no reviews, and unseen layouts should go to a person. The unnecessary reviews come from two field warnings ([plan](unnecessary-reviews.md)).

Field-level review also covers what thresholds can't: missing required fields, failed validation rules (date formats, date order such as due date after invoice date, positive amounts, IBAN checksum) and extractor hints.

## Not measured (so no claims are made)

- Anything on real medical certificates or applications, or on real Swedish invoices. Real invoices are measured in English only ([DocILE](external-docile.md#result-2026-12-22-measured-once), VRDU), and real correspondence on [Swedish authorities' letters](external-letters.md) ([ADR 0011](../adr/0011-external-data-sources.md) lists the planned sources).
- Any comparison between OCR engines, and Swedish text on real scans. [`ocr-tesseract.md`](ocr-tesseract.md) measures one engine on synthetic, machine-rendered pages; [`ocr-real-scans.md`](ocr-real-scans.md) measures it on 450 real US forms, against labelled values and not true text.
- A layout-aware model. Two fine-tuned text transformers were [compared](#transformer-comparison-pre-registered), and neither routes documents safely on unseen layouts. For bge-small that holds with a working calibration too; DistilBERT was only measured with one that collapsed.
- Throughput and latency of the full pipeline under load. The end-to-end demo processed 9 documents concurrently in about 2–3 s on a laptop. That is an observation, not a benchmark.
