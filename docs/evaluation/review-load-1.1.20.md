# Review load: document-classifier 1.1.20

Written by `scripts/measure_reviews.py`. It runs the 600 synthetic **validation** documents (`synthetic-1.1.0-s42-ac3c4a39eb`) through the inference worker's code (extractor `rules-1.26.0`), the validation rules (`2026.4`) and the routing. No test split is read. What the numbers mean for the next steps is in the [plan](unnecessary-reviews.md).

**142 of 600 documents (23.7%) are flagged for review. On 41 of them nothing was wrong. 4 documents have an error and no flag.**

## Flagged, and right or wrong

| Documents | Total | Flagged, nothing wrong | Flagged, something wrong | Not flagged, nothing wrong | Not flagged, something wrong |
|---|---|---|---|---|---|
| All documents | 600 | 41 | 101 | 454 | 4 |
| Clean | 448 | 36 | 0 | 412 | 0 |
| With simulated OCR noise | 152 | 5 | 101 | 42 | 4 |
| All, received 3 days after their date | 600 | 26 | 101 | 469 | 4 |
| All, received 30 days after their date | 600 | 26 | 101 | 469 | 4 |
| All, received 90 days after their date | 600 | 32 | 101 | 463 | 4 |
| All, with `AURORA_DATE_ORDER=day-first` | 600 | 7 | 101 | 488 | 4 |

"Something wrong" means a wrong document type, or a field whose value is wrong, missing or found although the document has none.

An unclear date has no warning when only one order is possible, for example because the document would otherwise be dated after it arrived, or when only day first fits the payment terms or a contract of whole years. All other rows take 2026-11-30 as the day of arrival, so they show this too rarely. Contracts have no date of their own and arrive on that day in every row.

The last row is what the setting would change on these documents, which are all day first. It is off by default, and all other numbers here are without it.

## Why documents were flagged although nothing was wrong

| Reasons on the document | Documents |
|---|---|
| `date_order_unknown` | 39 |
| `number_cut_off` | 1 |
| `validation_error` | 1 |

## Every reason

A document can have several. The last two columns count the flagged fields themselves.

| Reason | Documents, nothing wrong | Documents, something wrong | Flagged field right | Flagged field wrong or missing |
|---|---|---|---|---|
| `validation_error` | 1 | 63 | 1 | 77 |
| `field_missing` | 0 | 57 | 0 | 69 |
| `date_order_unknown` | 39 | 6 | 47 | 0 |
| `word_misread` | 0 | 25 | 0 | 28 |
| `field_likely_missed` | 0 | 24 | 0 | 26 |
| `validation_warning` | 0 | 15 | 0 | 16 |
| `amount_unclear` | 0 | 6 | 5 | 1 |
| `number_cut_off` | 1 | 2 | 1 | 2 |
| `classification_low_confidence` | 0 | 1 | 0 | 0 |
| `total_far_from_subtotal` | 0 | 1 | 1 | 0 |

## Limits

- The documents are synthetic, and their layouts are the ones the model was trained on. A layout it hasn't seen goes to review because of its type (`python -m ml.training.left_out_layouts`).
- They are text, not scans, so reasons that need the OCR's word confidence or the words' places can't occur.
- The rules take 2026-11-30, the newest date in the corpus, as today's date.
- The field threshold and the classification threshold were selected on the same documents.
