# Tesseract and PaddleOCR compared

An experiment for [ADR 0004](../adr/0004-ocr-engine.md), which chose Tesseract without a measured comparison. The plan and the criterion below were written down on 2026-12-17, before PaddleOCR read any page. Results go in a section of their own; nothing above it changes after the first reading.

## Plan (pre-registered 2026-12-17)

**The question.** Would PaddleOCR serve AURORA's documents better than the Tesseract it uses now?

**The engines.**

- *Tesseract*: production's, the OCR worker image's Tesseract 5.5.0 with `eng+swe` (tessdata_fast), as `make external-ocr` runs it.
- *PaddleOCR 3.8.0* with PaddlePaddle 3.3.1 on the CPU, in an environment of its own outside the project (it has no wheel for Python 3.14 or for Linux on ARM). Its default models, `PP-OCRv6_medium_det` and `PP-OCRv6_medium_rec`. Its own page turning, unwarping and text-line turning are off, because AURORA turns pages itself.

**Only the engine changes.** Everything around it is AURORA's code at the same commit: PDF rendering, the text layer, enlarging small pages, the noise filter, and turning pages. Only the function that reads a prepared image (`ml.preprocessing.ocr._tesseract`) is replaced by one that asks PaddleOCR. Tesseract's orientation check (`_looks_turned`) stays, and neither side makes the second reading with Swedish only.

**PaddleOCR's lines as AURORA's words.** PaddleOCR gives lines, each with a box and a score. Each line is split into words at spaces. A word's box is the share of its line's box that its characters take, and its confidence is its line's score. Two variants are reported:

- *A, the primary one*: PaddleOCR's lines, in its order, one line each.
- *B*: the words grouped into rows by their boxes, as Tesseract's lines are, and read left to right.

Both variants come from the same reading, so the page decisions above (enlarging, filtering, turning) are the same in both.

**Data: development data only.** No test split, synthetic held-out layout, or reserve is read (ADR 0011).

- The training splits that the language comparison used: the filled US application and medical forms (360 and 400 documents), FATURA's training sample (800 invoices) and VRDU's development documents (counts only).
- Tesseract reads them again for this, in the worker image, with the code of the same commit. The stored readings predate the noise filter and the page turning.
- The synthetic pages of the language comparison: 150 documents, seed 2024, `clean`, `good`, `fair` and `poor`, read on this Mac by both engines (Tesseract 5.5.5 from Homebrew there). `severe` is reported, not judged.

**Measures.** The same as the language comparison (`ml/evaluation/language_comparison.py`):

- per set, the values right and the values wrong without a warning (field threshold of model 1.1.17, extractor `rules-1.19.0`);
- the document type, right and accepted wrongly (model 1.1.17);
- on the synthetic pages, wrong characters (CER), the share of plain words found, and the share of words with a letter outside ASCII found.
- Reported, not judged: seconds per synthetic page on this Mac for each engine.

**Bias, stated in advance.** The extraction rules were developed on these training splits, read by Tesseract. A different engine's spacing and punctuation can break a rule written for Tesseract's, so the comparison favours Tesseract.

## Criterion (pre-registered 2026-12-17)

PaddleOCR (variant A) is worth considering for production only if all of these hold against Tesseract:

1. **No set gets worse:**
   - values right fall by at most 1%;
   - values wrong without a warning rise by at most 0.5% of the set's documents;
   - types right fall by at most 1% of the documents;
   - no more documents are accepted with the wrong type.
2. **Something gets better:** over the four sets together, more values are right, or fewer are wrong without a warning, beyond the margins in 1.
3. **On the synthetic pages,** at every quality from `clean` to `poor`:
   - wrong characters rise by at most 0.1 percentage points;
   - plain words found fall by at most 0.5 percentage points;
   - fewer words with a letter outside ASCII are found nowhere.

Variant B is judged by the same criterion and reported beside A. If only B passes, that is a result about how the lines are put together, to be checked separately before anything is built.

Passing doesn't adopt PaddleOCR. Production would need its ONNX Runtime path, because PaddlePaddle has no wheel for Linux on ARM, and the OCR image would grow. That would be a decision of its own.

## Change to the plan: a sample of the forms (2026-12-18)

Written after measuring PaddleOCR's speed and before any accuracy was measured. At that point, two sets of readings existed and neither had been scored: PaddleOCR's of the VRDU documents, and Tesseract's of the application forms.

**Why.** PaddleOCR is much slower on this Mac than planned for:

- On a quiet machine it took 48 seconds per page on three application forms. That is one PaddleOCR reading per page, and the time was the same with 4 and 8 threads.
- Each PaddleOCR process takes 3–4 GB of memory, so at most three run side by side on 16 GB.
- The planned sets would have taken about a day with the machine at full load.

**The sample.**

- From each form set, every fourth document, in the order the set's loader returns them, starting with the first. That keeps 10 of each form's 40 copies:
  - application forms: 90 documents, 410 pages;
  - medical forms: 100 documents, 610 pages.
- FATURA's 800 invoices, VRDU's development documents and the synthetic pages stay whole.
- Tesseract is scored on the same documents as PaddleOCR. The application forms it already read in full are cut to the sample before scoring.

**What this does to the criterion.** The criterion stays as written. On the sampled forms, one document is about 1% of a set:

- values wrong without a warning may not rise at all;
- types right may fall by at most one document in the medical forms and by none in the application forms.

The forms' results are therefore coarser than planned, and they are reported with their counts.

**Reported, not judged.** PaddleOCR's 48 seconds per page is a result for ADR 0004 by itself: on this Mac it runs on about one CPU core.

## Stopped (2026-12-18): Tesseract stays

The project owner stopped the comparison before any accuracy was measured. No reading by either engine was scored, so this document says nothing about which engine reads AURORA's documents better.

**What was measured.**

- *Speed:* 48 seconds per page for PaddleOCR in the comparison's setup, on three application forms on a quiet machine (Apple M1 Pro, CPU only). The time was the same with 4 and 8 threads, so PaddlePaddle used about one core there. While the Mac was busy, the 52 VRDU pages without a text layer took 3,501 seconds with two PaddleOCR processes.
- *Memory:* 3 to 4 GB per PaddleOCR process.
- These numbers describe PaddlePaddle on macOS. They weren't measured on Linux or through ONNX Runtime, where it may well be faster.

**Why Tesseract stays.**

1. **Tesseract meets AURORA's needs as measured.** On synthetic pages from `clean` to `fair` it gets 0.5% to 1.1% of characters wrong. None of the 448 clean synthetic validation documents in the review-load measurement of model 1.1.17 has an error without a flag ([ADR 0004](../adr/0004-ocr-engine.md#evidence-measured), [review load](review-load-1.1.17.md)).
2. **Its known weak spots aren't known to be the engine's.** They are:
   - noisy scans (15 of 152 documents with simulated OCR noise have an error without a flag);
   - pages skewed by 3 degrees or more;
   - text that was skipped without lowering the confidence.

   Straightening pages before OCR and warning about skipped text address these more directly and more cheaply than a second engine.
3. **PaddleOCR would cost a lot to run in production.**
   - PaddlePaddle has no wheel for Linux on ARM, so production would need the ONNX Runtime path, which wasn't tried.
   - The OCR image would grow.
   - On this Mac PaddleOCR took about 48 seconds a page. In the demo recording of 2026-12-18, on the same Mac, the OCR stage with Tesseract took 1.8 to 3.8 seconds for each of the three one-page scans.
   - These are different pages, so the times aren't a like-for-like comparison.
4. **Finishing the measurement would have tied up the machine.** The full plan would have kept the development machine at full load for about a day, and the reduced sample for about 11 hours, for a gain that nothing measured so far points to.

**When to look again.**

- AURORA has to read handwriting, phone photos or complex tables. Tesseract was never measured on these.
- Or the ONNX Runtime path makes PaddleOCR cheap to run.

The plan and the criterion above would still apply then, with their dates.
