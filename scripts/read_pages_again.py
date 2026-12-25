"""Read single pages of filled forms again with Swedish only, as the OCR worker does.

`scripts/evaluate_language_model.py` starts this in the worker-ocr image, for the pages on which
the language model found a person's name. It reads `jobs.json` in the work folder, a list of
[set, split, document, page], and adds each page's words to `second-readings.jsonl` there. Pages
already in the file aren't read again.
"""

from __future__ import annotations

import io
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.preprocessing import ocr  # noqa: E402


def one_page(blob: bytes, number: int) -> bytes:
    import pypdfium2 as pdfium

    source, target, out = pdfium.PdfDocument(blob), pdfium.PdfDocument.new(), io.BytesIO()
    target.import_pages(source, [number - 1])
    target.save(out)
    return out.getvalue()


def read(item: tuple[Path, tuple[str, str, str, int]]) -> dict:
    work, job = item
    form_set, split, document, number = job
    blob = one_page((work / "filled" / form_set / split / f"{document}.pdf").read_bytes(), number)
    (page,) = ocr.extract_pdf(blob, render_previews=False, second_language="swe")
    words = [t.text for t in page.second.tokens] if page.second and not page.second.error else None
    return {"job": list(job), "text": page.text, "second": words}


def _single_thread() -> None:
    os.environ["OMP_THREAD_LIMIT"] = "1"


def main(work: Path, workers: int) -> int:
    out = work / "second-readings.jsonl"
    rows = out.read_text().splitlines() if out.exists() else []
    done = {tuple(json.loads(line)["job"]) for line in rows}
    jobs = [j for j in map(tuple, json.loads((work / "jobs.json").read_text())) if j not in done]
    print(f"{ocr.tesseract_version()}: {len(jobs)} pages to read", flush=True)
    with ProcessPoolExecutor(workers, initializer=_single_thread) as pool, out.open("a") as f:
        for i, record in enumerate(pool.map(read, [(work, j) for j in jobs]), 1):
            f.write(json.dumps(record) + "\n")
            f.flush()
            if i % 50 == 0:
                print(f"{i} pages read", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), int(sys.argv[2])))
