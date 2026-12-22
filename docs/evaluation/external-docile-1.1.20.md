# DocILE's real invoices: model 1.1.20

Written by `scripts/evaluate_docile.py`; the plan and the reading of these figures are in [external-docile.md](external-docile.md). 500 documents in 204 layouts, extractor `rules-1.22.0`. Counts only: nothing read from a document is quoted. Brackets: 95% intervals, resampling documents.

## Type and reviews

| | All | UCSF | PIF |
|---|---|---|---|
| Recognised as an invoice | 386 of 500 = 77.2% (73.4% to 80.8%) | 213 of 225 = 94.7% (91.6% to 97.3%) | 173 of 275 = 62.9% (57.5% to 68.7%) |
| Type accepted as an invoice | 7 of 500 = 1.4% (0.4% to 2.4%) | 3 of 225 = 1.3% (0.0% to 3.1%) | 4 of 275 = 1.5% (0.4% to 2.9%) |
| **Type accepted as something else** | 0 of 500 = 0.0% | 0 of 225 = 0.0% | 0 of 275 = 0.0% |
| Sent to review | 500 of 500 = 100.0% | 225 of 225 = 100.0% | 275 of 275 = 100.0% |
| Sent to review with every labelled value right | 4 of 500 = 0.8% (0.2% to 1.6%) | 1 of 225 = 0.4% (0.0% to 1.3%) | 3 of 275 = 1.1% (0.0% to 2.5%) |

Without any review: 0 documents; on 0 of them the type or a labelled value is wrong or missing.

## Fields, with the type given

| Field | Labelled | Correct | **Wrong and unflagged** | Wrong, flagged | Correct, flagged | Missing | Printed value in the text |
|---|---|---|---|---|---|---|---|
| **All** | 1923 | 522 of 1923 = 27.2% (24.8% to 29.5%) | 89 of 1923 = 4.6% (3.6% to 5.6%) | 131 | 103 | 1181 | 1603 |
| `invoice_number` | 375 | 90 of 375 = 24.0% (19.7% to 28.1%) | 7 of 375 = 1.9% (0.5% to 3.5%) | 10 | 14 | 268 | 312 |
| `invoice_date` | 416 | 77 of 416 = 18.5% (15.0% to 22.2%) | 8 of 416 = 1.9% (0.7% to 3.3%) | 10 | 14 | 321 | 354 |
| `due_date` | 62 | 8 of 62 = 12.9% (5.3% to 22.0%) | 0 of 62 = 0.0% | 1 | 0 | 53 | 50 |
| `vendor_name` | 375 | 27 of 375 = 7.2% (4.7% to 10.1%) | 15 of 375 = 4.0% (2.1% to 6.0%) | 75 | 18 | 258 | 299 |
| `total_amount` | 368 | 140 of 368 = 38.0% (33.2% to 43.0%) | 59 of 368 = 16.0% (12.5% to 19.8%) | 34 | 36 | 135 | 281 |
| `currency` | 327 | 180 of 327 = 55.0% (49.7% to 60.7%) | 0 of 327 = 0.0% | 1 | 21 | 146 | 307 |
| `iban` | 0 | – | – | 0 | 0 | 0 | 0 |

With the application's validation rules and routing on top, wrong and unflagged: 97 of 1923 = 5.0% (4.1% to 6.0%).

| By source | Correct | Wrong and unflagged |
|---|---|---|
| All | 522 of 1923 = 27.2% (24.8% to 29.5%) | 89 of 1923 = 4.6% (3.6% to 5.6%) |
| UCSF | 215 of 947 = 22.7% (19.5% to 26.0%) | 42 of 947 = 4.4% (3.1% to 5.9%) |
| PIF | 307 of 976 = 31.4% (28.4% to 34.8%) | 47 of 976 = 4.8% (3.4% to 6.2%) |

Amount due and gross total both labelled and different (not scored), by what was taken: amount_due_unflagged 40, missing 18, gross_unflagged 14, neither_unflagged 11, amount_due 5, neither 4, gross 2.

## Reading

635 pages: text_layer 440, ocr 195. Text checked against the picture on 162 pages, failed on 0. 0 documents failed. 1.77 s per page with 4 at once.

## By DocILE's document type

| Type | Documents | Predicted | Accepted without a check |
|---|---|---|---|
| credit_note | 1 | invoice 1 | – |
| order | 107 | invoice 52, correspondence 36, contract 16, application 3 | – |
| proforma | 1 | invoice 1 | – |
| purchase_order | 11 | invoice 6, correspondence 5 | – |
| receipt | 21 | invoice 12, correspondence 9 | – |
| sales_order | 21 | contract 19, invoice 2 | – |
| tax_invoice | 338 | invoice 312, correspondence 23, contract 3 | invoice 7 |
