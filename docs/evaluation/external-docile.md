# Plan: real invoices from DocILE

**Status: planned (2026-12-19). Nothing has been downloaded or read.** Written before any DocILE file is on this machine, so that the splits, the gold values and the measures are fixed before anyone sees a document. The use of non-commercial data was agreed by the product owner on 2026-12-19 ([ADR 0011](../adr/0011-external-data-sources.md)).

## Why

All invoice evidence so far is synthetic (AURORA's generator, FATURA's 50 layouts) or comes from one narrow source (VRDU's ad-buy documents of US TV stations). The layout extractor's [learning curve](layout-extractor.md#step-4-development-2026-12-19-the-curve-is-nearly-flat) put the number of form families needed for its gate at roughly 150 to 1,300. Hand-made families can't get there; DocILE's labelled set has 1,152 invoice layouts.

## The data

[DocILE](https://github.com/rossumai/docile) (Šimsa et al., ICDAR 2023), as its paper describes it:

- **Labelled:** 6,680 business documents, 8,715 pages, in English: invoices, orders, receipts, credit notes, utility bills and similar ("invoice-like"). Train 5,180, validation 500, test 1,000. 1,152 layout clusters. 55 field classes, and line items.
- **Sources:** 46.3% from the UCSF Industry Documents Library (tobacco-industry documents), 53.7% from the US FCC's public inspection files of TV and radio stations (political advertising).
- **Splits:** the validation and test splits each hold 25% of documents whose layout isn't in training, 25% with at most 3 training documents, and 50% with more. The test labels are secret, scored only by the competition's website.

Only the labelled part is used (`annotated-trainval`, which holds train and validation). The 100,000 synthetic documents, the unlabelled ones and the test split are not downloaded.

**Personal data.** Many UCSF documents name real people (employees, signatories, customers). As with VRDU's registration forms: the files stay in the git-ignored `data/external/docile/`, and nothing read from them is committed or quoted. Reports give counts only. Error audits record a category, never a value.

**Licence.** Non-commercial use only. The terms are on `docile.rossum.ai`, which couldn't be read from here; the product owner read them and confirmed this on 2026-12-19. They are covered by that day's decision to accept non-commercial data, and are recorded in `ml/datasets/sources.py` when the archive arrives. A model trained on DocILE is not published: no GitHub release, no Hugging Face demo.

## Getting it

1. The product owner signs up at `docile.rossum.ai` and receives a token. The token is a secret: it isn't written into the repository, the chat or a script.
2. The product owner downloads `annotated-trainval` without unzipping, so the archive can be pinned: `./download_dataset.sh TOKEN annotated-trainval data/external/docile` (the script is a `curl` of one zip file). The download URL contains the token, so `sources.py` records the archive's SHA-256 and "by request from docile.rossum.ai" instead of a URL, as for the forms downloaded by hand.
3. AURORA reads the zip archive directly, without unpacking it, as it does VRDU's; Python that reads it runs with `-I`.

## Splits, fixed now

- **Test:** DocILE's validation split, all 500 documents. Never inspected to develop rules, features or thresholds; each measurement on it is recorded.
- **Development and training:** DocILE's train split (5,180). When something is developed on it, it is divided by layout cluster, never by document.
- **Overlap with VRDU.** Both contain FCC political files. Before anything is trained on DocILE, every DocILE PDF is compared with VRDU's ad-buy PDFs by SHA-256 of the file and of its normalized first-page text. Only the number of matches is reported, and a match leaves the VRDU measurements of any model trained on DocILE.

## Gold values, fixed now

DocILE labels spans of text with a field class; AURORA scores normalized values. The mapping below uses the field names in DocILE's documentation. It is checked against the annotation schema when the archive arrives, by reading the schema and not the values; if a name differs, only the name is corrected here, with the date.

| AURORA field | DocILE class | Gold value |
|---|---|---|
| `invoice_number` | `document_id` | upper-cased, inner spaces removed; must contain a digit |
| `invoice_date` | `date_issue` | month first, as the documents are American (VRDU's `gold_date` rule); `None` unless a complete date |
| `due_date` | `date_due` | as `invoice_date` |
| `vendor_name` | `vendor_name` | whitespace collapsed; compared case-insensitively |
| `total_amount` | `amount_due`, else `amount_total_gross` | a plain amount with two decimals; if both are labelled and differ, the field is excluded |
| `currency` | `currency_code_amount_due` | an ISO 4217 code, or `USD` for a lone `$` |
| `iban` | `iban` | spaces removed, upper-cased; kept only if the IBAN checksum holds |

A field is gold only if exactly one value results; a field with conflicting labels, or a label the parser can't read, is excluded and counted per field. The parsers are written separately from the extractor (`ml/datasets/docile.py`), as for the other sources.

## Phase 1: how today's AURORA does (evaluation only, measured once)

The production model at the time of measuring (now 1.1.18, extractor `rules-1.20.0`), on the 500 test documents, read as production reads an upload: `extract_pdf` in the OCR worker's image (`eng+swe`, straightening, noise filter), text layer where the PDF has one.

1. **Type:** recognised as an invoice, auto-accepted as an invoice, and any other type auto-accepted (the safety figure). Orders, receipts and credit notes count as invoices here; reported per DocILE document type if its metadata gives one.
2. **Fields, per field and overall:** correct; **wrong and unflagged** (the headline, as for every source); correct but flagged; missing. With 95% intervals by bootstrap over documents (2,000 draws, seed 43).
3. **By source:** UCSF and FCC apart, because their documents differ in age and kind.
4. **Unnecessary reviews:** documents flagged although type and every gold field are right.
5. **OCR:** pages read by text layer or Tesseract, failures, seconds per page.
6. **Error audit:** 40 wrong-and-unflagged or missing values drawn with `random.Random(43)` from the test results, each given one cause (OCR misread, label not found, wrong label taken, layout unlike any rule, gold wrong). Categories only.

No pass or fail: it is the first measurement of AURORA on many real invoice layouts. It goes into the evaluation index and ADR 0011's evidence.

## Phase 2: training (not planned yet)

Whether to train on DocILE, and what, is decided after phase 1, in its own plan written before any training run: the classifier (with source gates, ADR 0011 point 6), and the light layout extractor on invoice fields, with a learning curve over layout clusters. Phase 1's test split stays the test split.

## What it doesn't show

- **English, American, mostly older documents.** No Swedish, few IBANs, US date order. Swedish invoices stay unmeasured.
- **Two archives:** tobacco-industry paperwork and broadcasters' political-ad files, not a company's incoming mail.
- **Gold values from DocILE's labels,** with the mapping above. Its annotators labelled for their own field definitions, not AURORA's.

## Work

- `ml/datasets/sources.py`: the DocILE entry (SHA-256, terms, citation), filled in when the archive arrives.
- `ml/datasets/docile.py`: reading the archive, the splits, the gold values, the overlap check with VRDU. Tests with a made-up archive.
- `scripts/ocr_external.py`: a `docile` source; `make external-docile-ocr` (OCR worker image, so Colima has to run).
- `scripts/evaluate_external.py`: the measures above, writing `docs/evaluation/external-docile-1.1.18.json` and `.md` with counts only.
- About a day of work. The OCR of about 650 pages is estimated at under an hour; it is timed, not assumed.
