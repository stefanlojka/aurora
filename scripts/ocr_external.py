"""Read a third-party dataset's images or PDFs with AURORA's production OCR and cache the text.

    make external-ocr                                    # in the worker-ocr image
    python scripts/ocr_external.py fatura --split test   # with the local Tesseract
    python scripts/ocr_external.py us-medical-forms           # filled forms (scripts/build_forms.py)
    python scripts/ocr_external.py letters                    # authorities' letters (make fetch-letters)
    python scripts/ocr_external.py vrdu-registration          # real scans (docs/ai-ml.md)
    python scripts/ocr_external.py docile                     # real invoices (external-docile.md)
    python scripts/ocr_external.py council-invoices --split development   # real invoices (docs/ai-ml.md)

`make external-ocr` runs this in the OCR worker's image, so the text comes from the same
Tesseract build, language data and code path (`ml.preprocessing.ocr.extract_image`) as
production. It writes data/external/<source>/ocr/<split>.jsonl: a header line, then one
line per image with the image's SHA-256, the text, the mean word confidence and each word's
span, confidence and box. The evaluation refuses a cache that doesn't cover
the split or was read from other images.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
import time
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.datasets import council, docile, fatura, forms, letters, sroie, trial_forms, vrdu  # noqa: E402
from ml.preprocessing import ocr  # noqa: E402
from scripts.fetch_datasets import sha256_of  # noqa: E402

SOURCES = {"fatura": fatura, "sroie": sroie, "vrdu": vrdu}
PDF_SOURCES = {"vrdu"}
REGISTRATION = "vrdu-registration"
# The OCR worker's defaults (app/core/config.py), for DocILE, which is read just as an upload is:
# with a second reading, the check of a scan's own text, and the worker's limits.
PRODUCTION = {"timeout": 120, "second_language": "swe", "total_timeout": 585.0, "max_pages": 30,
              "check_text_layers": True}
READER = "ml.preprocessing.ocr.extract_image"
PDF_READER = "ml.preprocessing.ocr.extract_pdf"
# Tesseract's language(s), as the OCR worker's AURORA_OCR_LANGUAGE; set in each pool process.
LANGUAGE = ocr.DEFAULT_LANGUAGE


def _init(language: str) -> None:
    global LANGUAGE
    # One Tesseract thread per process: the pool parallelizes across images instead.
    os.environ["OMP_THREAD_LIMIT"] = "1"
    LANGUAGE = language


def read(item: tuple[str, bytes]) -> dict:
    name, blob = item
    record = {"image": name, "sha256": hashlib.sha256(blob).hexdigest()}
    try:
        (page,) = ocr.extract_image(blob, language=LANGUAGE, render_previews=False)
        # Each word's span in the text and its confidence, as the OCR artifact stores them.
        words = [[t.start, t.end, t.confidence] for t in page.tokens]
        boxes = [[round(c, 4) for c in t.bbox] for t in page.tokens]
        return record | {"text": page.text, "confidence": page.confidence, "words": words, "boxes": boxes}
    except ocr.OcrError as exc:
        # In production this run would fail; the evaluation counts it as an empty page.
        return record | {"text": "", "confidence": None, "error": str(exc)}


def read_pdf(item: tuple[str, bytes]) -> dict:
    """A PDF (a filled form, or a VRDU document): every page goes through the production PDF path."""
    name, blob = item
    record = {"doc": name, "sha256": hashlib.sha256(blob).hexdigest()}
    try:
        pages = ocr.extract_pdf(blob, language=LANGUAGE, render_previews=False)
        return record | {"pages": [{"text": p.text, "confidence": p.confidence, "method": p.method,
                                    "words": [[t.start, t.end, t.confidence] for t in p.tokens],
                                    "boxes": [[round(c, 4) for c in t.bbox] for t in p.tokens]}
                                   for p in pages]}
    except ocr.OcrError as exc:
        return record | {"pages": [{"text": "", "confidence": None, "words": [], "boxes": []}],
                         "error": str(exc)}


def run_forms(name: str, data_dir: Path, split: str, workers: int,
              language: str = ocr.DEFAULT_LANGUAGE, out_dir: Path | None = None) -> Path:
    form_set = trial_forms.ALL_SETS[name]
    items = forms.documents(form_set, split, data_dir)
    gold = forms.gold_path(data_dir, name, split)
    header = {
        "kind": "header", "source": name, "split": split, "documents": len(items),
        "gold_sha256": sha256_of(gold), "engine": ocr.tesseract_version(), "language": language,
        "language_data": ocr.language_data(language),
        "psm": ocr.DEFAULT_PSM, "reader": PDF_READER,
    }
    out = out_dir / f"{name}-{split}.jsonl" if out_dir else forms.ocr_path(data_dir, name, split)
    out.parent.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(workers, initializer=_init, initargs=(language,)) as pool:
        records = list(pool.map(read_pdf, items, chunksize=2))
    with tempfile.NamedTemporaryFile("w", dir=out.parent, delete=False, suffix=".part") as tmp:
        tmp.write(json.dumps(header, sort_keys=True) + "\n")
        for r in records:
            tmp.write(json.dumps(r, sort_keys=True) + "\n")
    Path(tmp.name).replace(out)
    failed = sum("error" in r for r in records)
    pages = sum(len(r["pages"]) for r in records)
    print(f"{name} {split}: {len(records)} documents ({pages} pages) read by "
          f"{header['engine']}, {failed} failed -> {out}")
    return out


def run_letters(data_dir: Path, split: str, workers: int,
                language: str = ocr.DEFAULT_LANGUAGE, out_dir: Path | None = None) -> Path:
    items = letters.documents(data_dir, split)
    header = {
        "kind": "header", "source": "letters", "split": split, "documents": len(items),
        "manifest_sha256": letters.manifest(data_dir)[1], "engine": ocr.tesseract_version(),
        "language": language, "language_data": ocr.language_data(language),
        "psm": ocr.DEFAULT_PSM, "reader": PDF_READER,
    }
    out = out_dir / f"letters-{split}.jsonl" if out_dir else letters.ocr_path(data_dir, split)
    out.parent.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(workers, initializer=_init, initargs=(language,)) as pool:
        records = list(pool.map(read_pdf, items, chunksize=2))
    with tempfile.NamedTemporaryFile("w", dir=out.parent, delete=False, suffix=".part") as tmp:
        tmp.write(json.dumps(header, sort_keys=True) + "\n")
        for r in records:
            tmp.write(json.dumps(r, sort_keys=True) + "\n")
    Path(tmp.name).replace(out)
    failed = sum("error" in r for r in records)
    pages = sum(len(r["pages"]) for r in records)
    print(f"letters {split}: {len(records)} documents ({pages} pages) read by "
          f"{header['engine']}, {failed} failed -> {out}")
    return out


def read_pdf_timed(item: tuple[str, bytes]) -> dict:
    start = time.perf_counter()
    record = read_pdf(item)
    return record | {"seconds": round(time.perf_counter() - start, 3)}


def run_registration(data_dir: Path, workers: int, language: str = ocr.DEFAULT_LANGUAGE,
                     out_dir: Path | None = None) -> Path:
    """The fixed sample of VRDU's registration forms, to measure the OCR on real scans."""
    from ml.datasets.sources import SOURCES as PINNED

    archive = data_dir / "vrdu" / PINNED["vrdu"].archive
    with zipfile.ZipFile(archive) as z:
        items = [(n, z.read(vrdu.REGISTRATION_IMAGES + n)) for n in sorted(vrdu.registration_ocr_sample(z))]
    header = {
        "kind": "header", "source": REGISTRATION, "documents": len(items), "workers": workers,
        "archive_sha256": sha256_of(archive), "engine": ocr.tesseract_version(),
        "language": language, "language_data": ocr.language_data(language),
        "psm": ocr.DEFAULT_PSM, "reader": PDF_READER,
    }
    out = (out_dir or vrdu.ocr_path(archive, "x").parent) / "registration.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(workers, initializer=_init, initargs=(language,)) as pool:
        records = list(pool.map(read_pdf_timed, items, chunksize=1))
    with tempfile.NamedTemporaryFile("w", dir=out.parent, delete=False, suffix=".part") as tmp:
        tmp.write(json.dumps(header, sort_keys=True) + "\n")
        for r in records:
            tmp.write(json.dumps(r, sort_keys=True) + "\n")
    Path(tmp.name).replace(out)
    failed = sum("error" in r for r in records)
    print(f"{REGISTRATION}: {len(records)} documents ({sum(len(r['pages']) for r in records)} pages) "
          f"read by {header['engine']}, {failed} failed -> {out}")
    return out


def read_as_uploaded(item: tuple[str, bytes]) -> dict:
    """A PDF as the OCR worker reads and stores it. A failed one has no pages, as in production."""
    name, blob = item
    record = {"doc": name, "sha256": hashlib.sha256(blob).hexdigest(), "pages": []}
    start = time.perf_counter()
    try:
        pages = ocr.extract_pdf(blob, language=LANGUAGE, render_previews=False, **PRODUCTION)
        if any(p.text.strip() for p in pages):
            record["pages"] = [p.to_artifact() for p in pages]
        else:
            record["error"] = "no text could be extracted from any page"
    except ocr.OcrError as exc:
        record["error"] = str(exc)
    return record | {"seconds": round(time.perf_counter() - start, 3)}


def run_docile(data_dir: Path, split: str, workers: int, language: str = ocr.DEFAULT_LANGUAGE,
               out_dir: Path | None = None) -> Path:
    from ml.datasets.sources import SOURCES as PINNED

    archive = data_dir / "docile" / PINNED["docile"].archive
    if (digest := sha256_of(archive)) != PINNED["docile"].sha256:
        raise SystemExit(f"{archive} has SHA-256 {digest}, not the pinned one")
    with zipfile.ZipFile(archive) as z:
        items = [(n, docile.pdf(z, n)) for n in docile.names(z, split)]
    header = {
        "kind": "header", "source": "docile", "split": split, "documents": len(items),
        "workers": workers, "archive_sha256": digest, "engine": ocr.tesseract_version(),
        "language": language, "language_data": ocr.language_data(language), "psm": ocr.DEFAULT_PSM,
        "reader": PDF_READER, "settings": PRODUCTION,
    }
    out = out_dir / f"docile-{split}.jsonl" if out_dir else docile.ocr_path(archive, split)
    out.parent.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(workers, initializer=_init, initargs=(language,)) as pool:
        records = list(pool.map(read_as_uploaded, items, chunksize=1))
    with tempfile.NamedTemporaryFile("w", dir=out.parent, delete=False, suffix=".part") as tmp:
        tmp.write(json.dumps(header, sort_keys=True) + "\n")
        for r in records:
            tmp.write(json.dumps(r, sort_keys=True) + "\n")
    Path(tmp.name).replace(out)
    failed = sum("error" in r for r in records)
    print(f"docile {split}: {len(records)} documents ({sum(len(r['pages']) for r in records)} pages) "
          f"read by {header['engine']}, {failed} failed -> {out}")
    return out


def run_council(data_dir: Path, split: str, workers: int, language: str = ocr.DEFAULT_LANGUAGE,
                out_dir: Path | None = None) -> Path:
    """The selected invoices of a split, each checked against the hash it was downloaded with."""
    root = data_dir / council.NAME
    items = [(name, council.pdf(root, name)) for name in council.names(root, split)]
    header = {
        "kind": "header", "source": council.NAME, "split": split, "documents": len(items),
        "workers": workers, "engine": ocr.tesseract_version(), "language": language,
        "language_data": ocr.language_data(language), "psm": ocr.DEFAULT_PSM, "reader": PDF_READER,
        "settings": PRODUCTION,
    }
    out = out_dir / f"{council.NAME}-{split}.jsonl" if out_dir else council.ocr_path(root, split)
    out.parent.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(workers, initializer=_init, initargs=(language,)) as pool:
        records = list(pool.map(read_as_uploaded, items, chunksize=1))
    with tempfile.NamedTemporaryFile("w", dir=out.parent, delete=False, suffix=".part") as tmp:
        for r in (header, *records):
            tmp.write(json.dumps(r, sort_keys=True) + "\n")
    Path(tmp.name).replace(out)
    print(f"{council.NAME} {split}: {len(records)} documents "
          f"({sum(len(r['pages']) for r in records)} pages) read by {header['engine']}, "
          f"{sum('error' in r for r in records)} failed -> {out}")
    return out


def run(source: str, archive: Path, split: str, workers: int,
        language: str = ocr.DEFAULT_LANGUAGE, out_dir: Path | None = None) -> Path:
    module = SOURCES[source]
    reader, reader_name, unit = ((read_pdf, PDF_READER, "documents") if source in PDF_SOURCES
                                 else (read, READER, "images"))
    with zipfile.ZipFile(archive) as z:
        names = module.split_images(z, split)
        items = [(n, z.read(module.IMAGES + n)) for n in names]
    header = {
        "kind": "header", "source": source, "split": split, unit: len(items),
        "archive_sha256": sha256_of(archive), "engine": ocr.tesseract_version(),
        "language": language, "language_data": ocr.language_data(language),
        "psm": ocr.DEFAULT_PSM, "reader": reader_name,
    }
    out = out_dir / f"{source}-{split}.jsonl" if out_dir else module.ocr_path(archive, split)
    out.parent.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(workers, initializer=_init, initargs=(language,)) as pool:
        records = list(pool.map(reader, items, chunksize=8))
    with tempfile.NamedTemporaryFile("w", dir=out.parent, delete=False, suffix=".part") as tmp:
        tmp.write(json.dumps(header, sort_keys=True) + "\n")
        for r in records:
            tmp.write(json.dumps(r, sort_keys=True) + "\n")
    Path(tmp.name).replace(out)
    failed = sum("error" in r for r in records)
    print(f"{source} {split}: {len(records)} {unit} read by {header['engine']}, "
          f"{failed} failed -> {out}")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", choices=sorted([*SOURCES, *trial_forms.ALL_SETS, "letters", "docile",
                                                  council.NAME, REGISTRATION]))
    parser.add_argument("--split", action="append", choices=(*forms.SPLITS,
                                                          "reserve", "development", "check"),
                        help="repeatable; default: test (validation: the form sets only; "
                             "reserve: VRDU only; letters: train and test; docile: test "
                             "or trial, a few training documents; sroie: development or check)")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data" / "external")
    parser.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    parser.add_argument("--language", default=ocr.DEFAULT_LANGUAGE,
                        help="Tesseract language(s), as the OCR worker's AURORA_OCR_LANGUAGE")
    parser.add_argument("--out-dir", type=Path, default=None,
                        help="write <source>-<split>.jsonl there and leave the stored reading alone")
    args = parser.parse_args(argv)
    from ml.datasets.sources import SOURCES as PINNED

    if "reserve" in (args.split or []) and args.source != "vrdu":
        parser.error("only VRDU has a reserve")
    if args.source == "docile":
        if set(args.split or []) - {"test", "trial"}:
            parser.error("DocILE is read for its test split or the trial only")
        for split in args.split or ["test"]:
            run_docile(args.data_dir, split, args.workers, args.language, args.out_dir)
        return 0
    if args.source == council.NAME:
        if set(args.split or []) - set(council.SPLITS):
            parser.error("the councils' invoices have a development and a test split only")
        for split in args.split or ["test"]:
            run_council(args.data_dir, split, args.workers, args.language, args.out_dir)
        return 0
    if args.source == "sroie":
        if not args.split or set(args.split) - set(sroie.SPLITS):
            parser.error("SROIE's receipts need --split development or check")
    elif ({"development", "check"} & set(args.split or [])
          or ("trial" in (args.split or []) and args.source not in trial_forms.TRIAL_SETS)):
        parser.error("only DocILE and the trial's forms have a trial, and only SROIE a development "
                     "and a check half")
    if args.source == REGISTRATION:
        if args.split:
            parser.error("the registration forms have one fixed sample and no splits")
        run_registration(args.data_dir, args.workers, args.language, args.out_dir)
        return 0
    if args.source == "letters":
        if set(args.split or []) - set(letters.SPLITS):
            parser.error("the letters have a train and a test split only")
        for split in args.split or ["test"]:
            run_letters(args.data_dir, split, args.workers, args.language, args.out_dir)
        return 0
    if args.source in trial_forms.ALL_SETS:
        for split in args.split or ["test"]:
            run_forms(args.source, args.data_dir, split, args.workers, args.language, args.out_dir)
        return 0
    if "validation" in (args.split or []):
        parser.error(f"{args.source} has no validation split of its own")
    archive = args.data_dir / args.source / PINNED[args.source].archive
    if not archive.exists():
        print(f"{archive} is missing: run `python scripts/fetch_datasets.py {args.source}`",
              file=sys.stderr)
        return 2
    for split in args.split or ["test"]:
        run(args.source, archive, split, args.workers, args.language, args.out_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
