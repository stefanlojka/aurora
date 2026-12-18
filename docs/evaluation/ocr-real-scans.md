# Plan: OCR on real scans (VRDU's registration forms)

**Status: planned (2026-12-18). Nothing has been read or run.** Written before any of these forms went through AURORA's OCR. Using them to measure OCR, not only to train, was agreed by the project owner on 2026-12-18.

## Why

Every OCR figure so far comes from generated pages ([`ocr-tesseract.md`](ocr-tesseract.md), [`straightened-pages.md`](straightened-pages.md)): one typeface, simulated blur, noise and skew. That report says real error rates will be higher, and the todo list keeps "OCR accuracy on real scans" open. This measures it once, on real documents, with the production OCR.

## The documents

[VRDU](https://github.com/google-research-datasets/vrdu)'s registration forms, in the archive already pinned (CC BY 4.0): filings under the US Foreign Agents Registration Act, many of them scanned. Counted before this plan, without reading any page:

- 1,915 documents, 3,890 pages. 1,600 of them belong to VRDU's three layouts (Amendment 600, Dissemination Report 400, Short-Form 600).
- Each document comes with VRDU's own OCR (a commercial engine) and six fields labelled by people on that OCR: registration number (1,910 values), registrant name (1,902), file date (1,877), signer name (1,469), foreign principal name (1,132) and signer title (550).
- 300 documents (100 per layout, seed 42) are already training data for the layout-aware extractor ([step 3](layout-extractor.md#step-3-more-form-families-for-lilt-plan-pre-registered-2026-12-18)). They are left out here.

**The sample:** 150 documents per layout from the 1,300 in a layout that aren't in that training sample, drawn with `random.Random(43)`, 450 documents in all (about 900 pages). The other 850 stay unread as a reserve, for example to measure a later OCR change.

The forms hold real people's names from public filings. As with the training use: git-ignored, and nothing read from them is committed or quoted. Reports give counts only.

## How they are read

Exactly as production reads an upload: `ml.preprocessing.ocr.extract_pdf` in the OCR worker's image (`aurora/worker-ocr:local`), with `eng+swe`, the straightening and the noise filter, through `scripts/ocr_external.py`. A page with a usable text layer is read from it (`text_layer`); a page without one, or covered by one image, goes through Tesseract (`ocr`).

**Measured pages:** those AURORA reads with OCR. Text-layer pages are counted and reported apart, for information.

## What is measured

The reference is VRDU's labelled values. They are spans of VRDU's OCR text that people chose, so they are a strong OCR's reading of the value, checked by a person for what it is, not for every character. The measurement is therefore **agreement with a commercial OCR on the values that matter**, not a true error rate. The error audit below says how much of the disagreement is Tesseract's.

1. **Values read (the main figure).** For each labelled value on a measured page: whether AURORA's text of that page contains it. Both are normalized the same way first: Unicode NFKC, case folded, every run of whitespace a single space. Reported overall and per field, with a 95% interval by bootstrap over documents (2,000 draws, seed 43).
2. **Values read, lenient.** As 1, also ignoring punctuation and accents. The gap between 1 and 2 shows how much of the disagreement is punctuation.
3. **Page text.** Character error rate of AURORA's page text against VRDU's page text (both normalized as in 1), median and quartiles over measured pages. Again agreement, not error.
4. **Failures and time:** pages that fail or time out, and seconds per page.
5. **Confidence.** Whether AURORA's confidence warns where the value isn't read: the lowest word confidence where the value should be (AURORA's words overlapping the label's box), and the share of read and unread values below 0.6, the extractor's `LOW_WORD_CONFIDENCE`, under which a value goes to review.

A value counts on the page VRDU's label puts it on. Values on text-layer pages, and values whose label spans two pages, are counted and left out.

## Error audit

40 values from measure 1 that weren't read, drawn with `random.Random(43)`. For each, I look at the page image where the value is and record one of: Tesseract misread it; VRDU's OCR misread it (Tesseract is right); both differ from the page; the label is wrong; unreadable (for example handwriting or a stamp over it). Counts only; nothing about a value is written down.

## What it doesn't show

- **US government forms, typed, in English.** No Swedish, little handwriting, few photographs or receipts. Swedish letters on real scans stay unmeasured.
- **Agreement, not truth,** except through the 40-value audit.
- **One collection, one source:** filings scanned by one agency's process.

## What would follow

No pass or fail: this is a measurement. It goes into ADR 0004's evidence and the evaluation index, and closes the todo item. If fewer than 80% of the values are read (measure 1), a follow-up item is added to look at the audit's main cause before anything else in OCR.

## Work

- `ml/datasets/vrdu.py`: the OCR sample (`registration_ocr_sample`, from the documents outside the training sample) and the labelled values per page.
- `scripts/ocr_external.py`: a `vrdu-registration` source, reading the sample's PDFs from the archive; `make external-registration-ocr`.
- `scripts/evaluate_ocr_real.py`: measures 1 to 5, writes `docs/evaluation/ocr-real-scans.json` with counts only and adds the result here; the audit's draw.
- Tests with a made-up archive, as for the training sample.
- About half a day; the OCR itself about 15 to 30 minutes in the worker image, so Colima has to run.
