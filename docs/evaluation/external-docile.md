# Plan: real invoices from DocILE

**Status: phase 1 measured once on 2026-12-22 ([result](#result-2026-12-22-measured-once)); training isn't planned.** Later that day its training documents were read for development and the test documents were measured a second time. That work is withdrawn, because DocILE's terms leave open whether its results may be MIT-licensed. Nothing written from DocILE is in AURORA, and the result below is today's. The plan below was written on 2026-12-19, before any DocILE file is on this machine, so that the splits, the gold values and the measures are fixed before anyone sees a document. The use of non-commercial data was agreed by the product owner on 2026-12-19 ([ADR 0011](../adr/0011-external-data-sources.md)).

## Why

All invoice evidence so far is synthetic (AURORA's generator, FATURA's 50 layouts) or comes from one narrow source (VRDU's ad-buy documents of US TV stations). The layout extractor's [learning curve](layout-extractor.md#step-4-development-2026-12-19-the-curve-is-nearly-flat) put the number of form families needed for its gate at roughly 150 to 1,300. Hand-made families can't get there; DocILE's labelled set has 1,152 invoice layouts.

## The data

[DocILE](https://github.com/rossumai/docile) (Šimsa et al., ICDAR 2023), as its paper describes it:

- **Labelled:** 6,680 business documents, 8,715 pages, in English: invoices, orders, receipts, credit notes, utility bills and similar ("invoice-like"). Train 5,180, validation 500, test 1,000. 1,152 layout clusters. 55 field classes, and line items.
- **Sources:** 46.3% from the UCSF Industry Documents Library (tobacco-industry documents), 53.7% from the US FCC's public inspection files of TV and radio stations (political advertising).
- **Splits:** the validation and test splits each hold 25% of documents whose layout isn't in training, 25% with at most 3 training documents, and 50% with more. The test labels are secret, scored only by the competition's website.

Only the labelled part is used (`annotated-trainval`, which holds train and validation). The 100,000 synthetic documents, the unlabelled ones and the test split are not downloaded.

**Personal data.** Many UCSF documents name real people (employees, signatories, customers). As with VRDU's registration forms: the files stay in the git-ignored `data/external/docile/`, and nothing read from them is committed or quoted. Reports give counts only. Error audits record a category, never a value.

**Licence.** Non-commercial research purposes only. The terms are in the access form on `docile.rossum.ai`. In our words: the documents aren't passed on or opened to third parties, nobody in them is identified again, the GDPR is followed, and the data is deleted when the permission ends, which Rossum can withdraw. The terms don't mention software, rules, models or results. The product owner confirmed the non-commercial use on 2026-12-19, under that day's decision to accept such data; the full terms were read on 2026-12-22. A model trained on DocILE is not published: no GitHub release, no Hugging Face demo.

## Getting it

1. (Done 2026-12-22.) The product owner signs up at `docile.rossum.ai` and receives a token. The token is a secret: it isn't written into the repository, the chat or a script.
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

### Settled when the archive arrived (2026-12-22)

Decided from the archive's structure and the **training** labels, before any test document was read:

- **The archive** has 5,180 training and 500 validation documents, as described, and all class names used above exist. The two sources are called `ucsf` (tobacco papers) and `pif` (public inspection files). Its SHA-256 is in `ml/datasets/sources.py`.
- **Two-digit years:** 00 to 29 are 2000 to 2029, and 30 to 99 are 1930 to 1999. VRDU's rule, named above, makes every one 20xx, which would be wrong here: about 1,000 training documents are from the 1990s. A month written as a word may also stand after the day.
- **Two different totals:** on 1,115 of the 5,180 training documents, the labels for the amount due and the gross total give more than one value. As planned, these aren't scored. The report counts which of the two AURORA takes, because leaving them out hides much of the total's risk.
- **Reading:** production now also reads scans a second time and checks a scan's own text against its picture (since rules 1.22.0), so the measurement does too, with the worker's limits.
- **Two kinds of flags.** The headline counts the extractor's flags, as for every other source. The report also gives the figure after the application's validation rules and routing, which add flags and settle some.
- **Overlap with VRDU's development documents,** on which the invoice rules were written, is checked now and not only before training. If test documents match, the results are also given without them.
- **A trial** on 40 training documents (seed 43) tested the code. Nothing was tuned on it.

## Phase 1: how today's AURORA does (evaluation only, measured once)

The production model at the time of measuring (now 1.1.20, extractor `rules-1.22.0`), on the 500 test documents, read as production reads an upload: `extract_pdf` in the OCR worker's image (`eng+swe`, straightening, noise filter), text layer where the PDF has one.

1. **Type:** recognised as an invoice, auto-accepted as an invoice, and any other type auto-accepted (the safety figure). Orders, receipts and credit notes count as invoices here; reported per DocILE document type if its metadata gives one.
2. **Fields, per field and overall:** correct; **wrong and unflagged** (the headline, as for every source); correct but flagged; missing. With 95% intervals by bootstrap over documents (2,000 draws, seed 43).
3. **By source:** UCSF and FCC apart, because their documents differ in age and kind.
4. **Unnecessary reviews:** documents flagged although type and every gold field are right.
5. **OCR:** pages read by text layer or Tesseract, failures, seconds per page.
6. **Error audit:** 40 wrong-and-unflagged or missing values drawn with `random.Random(43)` from the test results, each given one cause (OCR misread, label not found, wrong label taken, layout unlike any rule, gold wrong). Categories only.

No pass or fail: it is the first measurement of AURORA on many real invoice layouts. It goes into the evaluation index and ADR 0011's evidence.

### Result (2026-12-22), measured once

Model 1.1.20 with `rules-1.22.0` on the 500 test documents, 204 layouts ([report](external-docile-1.1.20.md)). None of them is among VRDU's documents, as a file or by the text of its first page.

**On invoices like these, AURORA is no help yet, and it isn't always honest about it.**

- **Values:** 522 of 1,923 labelled values are right (27.2%, 95% interval 24.8 to 29.5%). 1,181 are missing (61.4%).
- **Wrong and unflagged: 89 (4.6%, 3.6 to 5.6%).** 59 of them are totals: 16.0% of the labelled totals are wrong and carry no mark. With the application's own rules and routing on top it is 97, because a company name at the top of the page settles the doubt about an unlabelled vendor, and here that is sometimes the wrong company.
- **Every document goes to review,** 493 of them because the type is uncertain, so no wrong value gets through without a person. But the person sees no mark on those 89 values.
- **Type:** 386 of 500 are recognised as invoices (77.2%): 312 of 338 invoices proper, 52 of 107 orders. No other type is auto-accepted; 7 invoices are.
- **Unnecessary reviews:** on 4 of the 500, everything labelled was right.
- **Two different totals** (94 documents, not scored): 65 are taken without a flag, 40 times the amount due, 14 times the gross total and 11 times neither.
- **Reading:** 635 pages, none failed, 1.77 s per page with four documents at once. 440 pages bring their own text, and 162 of those are scans whose text was checked against the picture. 1,603 of the 1,923 values (83.4%) are in the text as printed, so most misses are the rules', not the OCR's. No IBAN is labelled in these documents.

**Error audit.** 40 of the 1,270 missing or wrong-and-unflagged values, drawn as planned and each given one cause by hand (by the AI assistant that wrote the code, not checked by a second reader):

| Cause | Values |
|---|---|
| Layout unlike any rule: no label by the value, or it stands apart from it | 19 |
| The text that came with the scan is misread | 7 |
| A label or wording the rules don't know, such as a heading directly followed by the number | 6 |
| DocILE's label is doubtful for AURORA's field | 3 |
| A date format the rules don't read: month letters joined to the day (cause added during the audit) | 2 |
| Wrong label taken: another number after a word for "total" | 2 |
| Misread by AURORA's OCR | 1 |

Only 2 of the 40 are wrong-and-unflagged values, so the audit says little about why totals go wrong silently. That can be studied on DocILE's training documents; the test documents are not looked at for it.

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
- `scripts/evaluate_docile.py` and `ml/evaluation/docile_eval.py` (planned in `scripts/evaluate_external.py`, which doesn't run the application's rules and routing): the measures above, writing `docs/evaluation/external-docile-1.1.20.json` and `.md` with counts only; `make external-docile-eval`.
- The OCR of the 635 pages took 4 min 52 s.
