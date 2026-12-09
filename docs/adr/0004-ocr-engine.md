# ADR 0004: Text layer first, Tesseract as the OCR engine

- **Status:** accepted (2026-12-09). The comparison with PaddleOCR asked for in the specification **has not been run**; see Consequences.

## Context

Inputs are born-digital PDFs (with an embedded text layer), scanned PDFs and images (PNG, JPEG, TIFF). Extraction needs text with **character offsets and word bounding boxes**, so values can be highlighted on the page and traced to their source. The deployment is CPU-only, and there are no outbound network calls.

## Decision

1. **PDF text layer via PDFium** (`pypdfium2`) whenever a page has at least a minimal amount of text. It is exact, takes milliseconds, and gives a box for every character.
2. **Otherwise, Tesseract 5** (`tesseract-ocr-eng` Debian package) in TSV mode with automatic page segmentation (`--psm 3`), after converting the image to grayscale and applying its EXIF orientation. There is no contrast stretching (a percentile stretch turned background noise into speckle on pages with little text), and modes 4 and 6 are not used (they assume one column and failed on two-column and skewed pages). This gives word boxes and word confidences. The mean word confidence is stored per page and lowers field confidence.
3. Each page records which method produced it (`text_layer` or `ocr`). Pages are rendered to PNG for the review UI.
4. OCR runs only in the OCR worker, in Celery's prefork pool ([ADR 0002](0002-asynchronous-processing-and-job-lifecycle.md)): one process per task, with an enforced time budget. Tesseract runs as a subprocess with a per-page timeout. PDFium isn't thread-safe, so its calls are also serialized by a lock within a process.

## Alternatives considered

| Option | Why not (now) |
|---|---|
| PaddleOCR | Often more accurate on complex layouts. But it needs PaddlePaddle (a large dependency and image), and its CPU latency is higher. **No measured comparison was made** on these documents. |
| docTR, EasyOCR (PyTorch) | Same trade-off: a heavy runtime for an unmeasured gain |
| Cloud OCR (Textract, Azure Document Intelligence) | Sends personal and medical documents to a third party; excluded by the self-hosting stance ([ADR 0009](0009-self-hosted-inference.md)) |
| Always OCR (ignore text layers) | Slower and strictly less accurate for born-digital PDFs |

## Consequences

- Born-digital documents, most of the demo, have essentially perfect text. Scans depend on Tesseract quality, and the poor-scan sample shows realistic errors (`Wikstrailm` for `Wikström`). Low OCR confidence lowers field confidence, and invalid values fail validation, so such errors reach review.
- **Not yet measured:**
  - OCR character and word error rate against ground truth.
  - A Tesseract-versus-PaddleOCR comparison.

  The next step is a small labeled scan set, rendered from the synthetic generator with known text, together with `ml/evaluation` scripts to compute CER/WER for both engines. This ADR would then be revisited with numbers.
- Only English language data is installed. Swedish diacritics in names are often misread. Adding `tesseract-ocr-swe` and setting `AURORA_OCR_LANGUAGE=eng+swe` is a configuration change, but it has not been evaluated.
