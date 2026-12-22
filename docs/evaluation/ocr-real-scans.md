# OCR on real scans (VRDU's registration forms)

**Status: planned (2026-12-18), measured once on 2026-12-22 ([result](#result-2026-12-22)): AURORA's OCR reads 365 of 508 labelled values (71.9%), and most of what it misses is handwriting. On scans that bring a text layer of their own, only 903 of 1,647 values are in that layer (54.8%), and AURORA doesn't read those pages itself.** Written before any of these forms went through AURORA's OCR. Using them to measure OCR, not only to train, was agreed by the project owner on 2026-12-18.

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

### Details fixed on 2026-12-22, before any of the 450 was read

Settled from the format of the 300 training documents only:

- Each document has at most one labelled mention per field, with its page and box. That mention is the value.
- **Failed documents:** a document AURORA can't read counts all its values as not read.
- **Words at a label (measure 5):** AURORA's words with at least half of their area inside the label's box. Values with no such word are reported apart: nothing was read there, so no word can warn.
- **Lenient (measure 2):** after decomposing accents, only letters and digits are kept, without spaces.
- **Page text (measure 3):** edit distance divided by the length of VRDU's text. Pages where VRDU has no text are left out and counted. The two engines may order blocks differently, and that counts as disagreement.
- **Time (measure 4):** measured with 4 documents read at once on the Mac that also runs the deployment, as a document's seconds divided by its OCR pages, for documents with at least one. Text-layer pages in the same document add a little to it. It is not production's time per page.
- **Text-layer pages** are reported per field, too. A trial of the code on 12 of the training documents found only 18 of 40 labelled values on such pages, so they need a look of their own.
- **The image:** `aurora/worker-ocr:local` as it runs in the deployment, not rebuilt. Its OCR code is identical to the repository's.

## Error audit

40 values from measure 1 that weren't read, drawn with `random.Random(43)`. For each, I look at the page image where the value is and record one of: Tesseract misread it; VRDU's OCR misread it (Tesseract is right); both differ from the page; the label is wrong; unreadable (for example handwriting or a stamp over it). Counts only; nothing about a value is written down.

## Result (2026-12-22)

450 documents, 885 pages, none failed. Counts only: [`ocr-real-scans.json`](ocr-real-scans.json).

**Fewer pages were measured than expected.** Only 250 of the 885 pages go through AURORA's OCR. The other 635 bring a text layer and are read from it. So the main figure rests on 508 values, mostly dates, signers and titles.

| Values read | n | Read | Share (95% interval) | Lenient |
|---|---|---|---|---|
| **All** | 508 | 365 | **71.9%** (66.9 to 76.7) | 73.8% |
| File date | 206 | 124 | 60.2% (53.4 to 66.5) | 60.7% |
| Signer name | 161 | 124 | 77.0% (70.8 to 83.2) | 79.5% |
| Signer title | 123 | 101 | 82.1% (75.6 to 88.6) | 86.2% |
| Registrant, registration number, foreign principal | 18 | 16 | too few | |

By layout: Dissemination Report 293 of 344 (85.2%), Short-Form 35 of 78, Amendment 37 of 86. The last two are signed and dated by hand more often.

- **Page text:** the median page differs from VRDU's text in 16.4% of the characters (quartiles 5.8% and 24.8%). That includes blocks read in another order.
- **Time:** median 1.9 seconds per OCR page (quartiles 1.7 and 2.7), 4 documents at once.
- **Confidence warns of most misses.** Of the 143 values not read, 86 have a word below 0.6 at the label, and at 28 nothing was read at all. The other 29 (20%) give no sign. Of the 365 read, 9 have a word below 0.6.

### Error audit: 40 of the 143 values not read

| Cause | Values |
|---|---|
| Handwritten, wholly (29) or partly (3) | 32 |
| Printed, with a signature written across it | 4 |
| Printed, touching a line of the table | 2 |
| Printed and read correctly, with another spacing or word order | 2 |
| Plain printed text misread | 0 |

The plan's category "unreadable" holds the first two rows. The next row is Tesseract's error, and the last is a difference in form. In at least 7 of the handwritten values, VRDU's label is wrong or incomplete as well, so a commercial OCR also fails on part of them.

**So the 71.9% mostly measures handwriting, which AURORA doesn't claim to read.** Nothing in the audit is plain printed text that Tesseract got wrong. With 40 values, that doesn't prove there is none.

### Pages with a text layer: the larger finding

These pages aren't in the main figure, but there are more of them, and production reads them this way:

| Values on text-layer pages | n | In the layer |
|---|---|---|
| **All** | 1,647 | **903 (54.8%)** |
| Registration number | 444 | 419 |
| Registrant name | 440 | 280 |
| Foreign principal name | 276 | 71 |
| File date | 234 | 16 |
| Signer name | 197 | 112 |
| Signer title | 56 | 5 |

**Cause, looked for on 120 of the training documents only:** all of these pages are scans, and the layer is the output of whatever OCR the sender's software used. AURORA takes such a layer as the page's text, except when the page is turned ([ADR 0004](../adr/0004-ocr-engine.md)). Reading the same pages with AURORA's OCR:

| 419 values on training pages | Read | Lenient |
|---|---|---|
| The page's own layer (today) | 233 (55.6%) | 289 (69.0%) |
| AURORA's OCR | 328 (78.3%) | 345 (82.3%) |
| At least one of the two | 347 (82.8%) | |

- A layer isn't always worse: for registration numbers it has 109 of 120, AURORA's OCR 106.
- **A layer's words carry no confidence,** so nothing warns that they may be misread.
- It concerns any scan that a scanner or an archive has already run through OCR, which is common in practice. Born-digital PDFs aren't affected.

### What follows

1. The share read is below 80%, so the plan asks for a look at the main cause first. It is handwriting. Tesseract isn't made for it, and [ADR 0004](../adr/0004-ocr-engine.md) names handwriting as a reason to look at the engine again. That is a product decision.
2. **Scans with a text layer** should be next: read them with AURORA's OCR and choose between the two readings by a rule fixed beforehand. Planned and tried the same day: [neither rule passed](scans-with-text-layer.md#result-2026-12-22-neither-rule-passes) on the training documents, because the Swedish authorities' layers are better than Tesseract's reading.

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
