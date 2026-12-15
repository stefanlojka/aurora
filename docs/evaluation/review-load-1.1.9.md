# Review load: document-classifier 1.1.9

Written by `scripts/measure_reviews.py`. It runs the 600 synthetic **validation** documents (`synthetic-1.1.0-s42-ac3c4a39eb`) through the inference worker's code (extractor `rules-1.11.0`), the validation rules (`2026.1`) and the routing. No test split is read. What the numbers mean for the next steps is in the [plan](unnecessary-reviews.md).

**204 of 600 documents (34.0%) are flagged for review. On 127 of them nothing was wrong. 29 documents have an error and no flag.**

## Flagged, and right or wrong

| Documents | Total | Flagged, nothing wrong | Flagged, something wrong | Not flagged, nothing wrong | Not flagged, something wrong |
|---|---|---|---|---|---|
| All documents | 600 | 127 | 77 | 367 | 29 |
| Clean | 448 | 113 | 0 | 335 | 0 |
| With simulated OCR noise | 152 | 14 | 77 | 32 | 29 |
| All, with `AURORA_DATE_ORDER=day-first` | 600 | 67 | 75 | 427 | 31 |

"Something wrong" means a wrong document type, or a field whose value is wrong, missing or found although the document has none.

The last row is what the setting would change on these documents, which are all day first. It is off by default, and all other numbers here are without it.

## Why documents were flagged although nothing was wrong

| Reasons on the document | Documents |
|---|---|
| `date_order_unknown` | 68 |
| `vendor_unlabelled` | 51 |
| `date_order_unknown` + `vendor_unlabelled` | 7 |
| `validation_error` + `vendor_unlabelled` | 1 |

## Every reason

A document can have several. The last two columns count the flagged fields themselves.

| Reason | Documents, nothing wrong | Documents, something wrong | Flagged field right | Flagged field wrong or missing |
|---|---|---|---|---|
| `date_order_unknown` | 75 | 7 | 92 | 0 |
| `vendor_unlabelled` | 59 | 18 | 74 | 3 |
| `validation_error` | 1 | 64 | 1 | 78 |
| `field_missing` | 0 | 58 | 0 | 70 |
| `amount_unclear` | 0 | 6 | 5 | 1 |
| `classification_low_confidence` | 0 | 1 | 0 | 0 |
| `field_likely_missed` | 0 | 1 | 0 | 1 |
| `total_far_from_subtotal` | 0 | 1 | 1 | 0 |

## Limits

- The documents are synthetic, and their layouts are the ones the model was trained on. A layout it hasn't seen goes to review because of its type (`python -m ml.training.left_out_layouts`).
- They are text, not scans, so reasons that need the OCR's word confidence or the words' places can't occur.
- The rules take 2026-11-30, the newest date in the corpus, as today's date.
- The field threshold and the classification threshold were selected on the same documents.
