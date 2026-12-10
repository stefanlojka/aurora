# ADR 0004: Text layer first, Tesseract as the OCR engine

- **Status:** accepted (2026-12-09); revised the same day after the first OCR measurement, which found two defects in the original image handling (see Evidence). The comparison with PaddleOCR asked for in the specification **has not been run**.

## Context

Inputs are born-digital PDFs (with an embedded text layer), scanned PDFs and images (PNG, JPEG, TIFF). Extraction needs text with **character offsets and word bounding boxes**, so values can be highlighted on the page and traced to their source. The deployment is CPU-only, and there are no outbound network calls.

## Decision

1. **PDF text layer via PDFium** (`pypdfium2`) whenever a page has at least a minimal amount of text. It is exact, takes milliseconds, and gives a box for every character.
2. **Otherwise, Tesseract 5** (`tesseract-ocr-eng` Debian package) in TSV mode with automatic page segmentation (`--psm 3`), after converting the image to grayscale and applying its EXIF orientation. There is no contrast stretching and no denoising; both were evaluated (see Evidence). An image whose longer side is under 1,600 px is read twice, as it is and upscaled by a whole factor (at most 4, Lanczos), and the reading with the higher mean word confidence is kept. The second reading is tried only if the first found text, so an unreadable page still fails. This gives word boxes and word confidences. The mean word confidence is stored per page and lowers field confidence.
3. Each page records which method produced it (`text_layer` or `ocr`). Pages are rendered to PNG for the review UI.
4. OCR runs only in the OCR worker, in Celery's prefork pool ([ADR 0002](0002-asynchronous-processing-and-job-lifecycle.md)): one process per task, with an enforced time budget. Tesseract runs as a subprocess with a per-page timeout. PDFium isn't thread-safe, so its calls are also serialized by a lock within a process.

## Alternatives considered

| Option | Why not (now) |
|---|---|
| PaddleOCR | Often more accurate on complex layouts. But it needs PaddlePaddle (a large dependency and image), and its CPU latency is higher. **No measured comparison was made** on these documents. |
| docTR, EasyOCR (PyTorch) | Same trade-off: a heavy runtime for an unmeasured gain |
| Cloud OCR (Textract, Azure Document Intelligence) | Sends personal and medical documents to a third party; excluded by the self-hosting stance ([ADR 0009](0009-self-hosted-inference.md)) |
| Always OCR (ignore text layers) | Slower and strictly less accurate for born-digital PDFs |

## Evidence (measured)

`scripts/evaluate_ocr.py` (`make ocr-eval`, [full report](../evaluation/ocr-tesseract.md)) renders the synthetic generator's text to page images, degrades them in controlled ways, reads them with the production OCR function and compares the output with the known text. It uses 66 pages from 60 documents and Tesseract 5.5.5. The text is machine-rendered in one typeface, with no tables, stamps or handwriting, and the degradations are simulated. The numbers are a lower bound on real-scan error and are useful for comparing configurations, not as accuracy claims.

- **Production configuration.** Character error rate (CER) is 0.58% on clean pages (95% interval 0.39% to 0.83%), 0.61% on `good`, 1.33% on `fair` and 6.64% on `poor`. On `severe` (heavy noise on dim ink) Tesseract returned no text for 65 of 66 pages. Field extraction micro-F1 (extractor `rules-1.3.0`) drops from 1.0 on exact text to 0.892 on clean OCR text, 0.854 on `fair` and 0.685 on `poor`.
- **Two defects in the original configuration, found by this measurement and fixed:**
  1. *Contrast stretch.* `autocontrast(cutoff=1)` treats the text of a page where ink covers under about 1% of the area as an outlier and turns background noise into black-and-white speckle. In a diagnostic run, 9 such noisy pages had a mean CER of 0.66, against about 0.003 for the same pages read without the stretch. On the presets, `good` went from 12.77% to 0.61% and `poor` from 26.51% to 6.64%. Clean synthetic scans hid the problem because their background is uniform. The stretch was removed.
  2. *Page-segmentation mode.* `--psm 4` (one column) read two-column pages straight across (CER 65.7%) and failed on pages skewed by 2 degrees (14.2%). `--psm 6` fails the same way on two columns. `--psm 3` (Tesseract's default) gives 12.0% on two columns and 0.67% at 2 degrees, and is no worse on clean pages. Both single-column and two-column pages are in the comparison so that single-column synthetic text would not decide the mode. Changed to 3.
- **Median filter: a candidate, not adopted.** Denoising is the obvious remedy for the noise cliff below: it takes `severe` from 100% to 12.49%, `poor` from 6.64% to 2.14% and `fair` from 1.33% to 0.85%. But at half resolution it raises CER from 1.21% to 11.00%, presumably by erasing thin strokes. Applying it only when noise is detected might give both; that has not been tried.
- **Low resolution: read upscaled as well, keep the more confident reading.** FATURA's invoices ([ADR 0011](0011-external-data-sources.md)) are about 72 dpi, and on its training sample the OCR misread characters of invoice numbers (`/` as `I`, `0` as `O`). Upscaling before OCR was developed on that sample and on synthetic pages:
  - Upscaling every small image took the resolution sweep from 1.21% to 1.00% at 0.5 x 200 dpi, 1.28% to 0.70% at 0.4 and 4.95% to 0.87% at 0.3, but `poor` from 6.64% to 25.25%: its speckle noise was enlarged with the text. A 3 x 3 median filter before upscaling didn't fix `poor`, and a 5 x 5 one destroyed FATURA's small text.
  - Keeping the reading with the higher mean word confidence gives the sweep's gains with the presets unchanged (clean 0.58%, good 0.61%, fair 1.33%, poor 6.64%). On FATURA's training sample the upscaled reading was kept for 781 of 800 images. On FATURA's test split, the share of printed invoice numbers found intact in the OCR text rose from 64.5% to 87.4%.
  - The first version of this tried the upscaled reading even when the first one was empty, and returned gibberish for 10 `severe` pages that had failed loudly. The upscaled reading is now tried only after a reading with text; `severe` is back to 65 of 66 pages without text.
  - The cost is a second, larger Tesseract run for small images only: reading FATURA's 2,800 images (`make external-ocr`) now takes about 7 minutes instead of about 3. Large images are read once, as before.
- **Cliffs, not slopes.** Sensor noise of sigma 20 gives 0.61%, sigma 40 gives 99.78%. Skew gives 0.64% at 2 degrees, 6.33% at 3 and 16.51% at 5. Resolution gave 4.95% at 0.3 x 200 dpi before the upscaled reading (now 0.87%). JPEG quality (down to 10) and text gray level (down to 210) changed CER by less than 0.1 percentage points, and blur mattered only at radius 2.0 (2.52%).
- **Confidence tracks errors on average, but not for text that was never recognized.** The Spearman correlation between page confidence and page CER is -0.859. Of 188 pages with confidence of at least 0.90, 3 had a CER above 10%. In the one such page inspected by hand, a whole sentence was missing from the output: the confidence averages over the words that were recognized.
- **Swedish letters are lost with English data.** None of the 52 words containing `ä`, `ö`, `Å` or `Ö` was read correctly, even on clean pages: Tesseract drops the diacritic (`Västerholm` became `Vasterholm`). Name fields are the weakest in field extraction on clean OCR text (F1: `party_a` 0.33, `sender` 0.57, `vendor_name` 0.63, `patient_name` 0.73, `physician_name` 0.73). The report does not attribute those failures to the diacritics, and a run with `eng+swe` data has not been done.
- **An unreadable scan fails loudly.** A page with no recognizable text becomes a `FAILED` document with the permanent error "no text could be extracted from any page" and is not retried. Checked on the running stack with a `severe` page.
- **A defect in the sample scans, not in Tesseract.** PIL's built-in font has no glyphs for Swedish letters, so the sample generator draws an empty box where `ä` or `ö` belongs: `application-poor-scan.png` shows `Wikstr▯m`. The `Wikstrailm` that this ADR once cited as a realistic OCR error came from that. The harness uses a font that has the glyphs, and a test guards that every character the generator emits can be rendered. The samples have not been regenerated.

## Consequences

- Born-digital documents, most of the demo, have essentially perfect text. Scans depend on Tesseract; the Evidence section says what was measured. Low OCR confidence lowers field confidence, and invalid values fail validation, so words that are recognized wrongly tend to reach review. Text that Tesseract does not recognize at all, and dropped diacritics, do not lower the confidence.
- **Not measured:**
  - A Tesseract-versus-PaddleOCR comparison. The harness takes any OCR function, but PaddleOCR is not installed.
  - Accuracy on real scans. CLAUDE.md forbids real personal data, so this needs a licensed public document set.
- Only English language data is installed. With it, Swedish letters are not read (see Evidence). Adding `tesseract-ocr-swe` and setting `AURORA_OCR_LANGUAGE=eng+swe` is a configuration change, but its effect has not been measured.
