#!/usr/bin/env python
"""Measure the production OCR on real scans: 450 of VRDU's registration forms.

    make external-registration-ocr    # reads them in the OCR worker's image
    python scripts/evaluate_ocr_real.py [--audit DIR]

Compares AURORA's reading with the values people labelled on VRDU's own OCR, as planned in
docs/evaluation/ocr-real-scans.md, and writes ocr-real-scans.json with counts only. The forms
hold real people's names: nothing read from them is printed or written to the report.
`--audit DIR` writes the 40 drawn values that weren't read, with a picture of each, for the
error audit by hand. Keep DIR outside the repository.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
import unicodedata
import zipfile
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.datasets import vrdu  # noqa: E402
from ml.datasets.sources import SOURCES  # noqa: E402
from ml.evaluation.ocr_eval import edit_distance  # noqa: E402
from ml.extraction.extractor import LOW_WORD_CONFIDENCE  # noqa: E402

SEED = 43
DRAWS = 2000
AUDIT = 40


def normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def lenient(text: str) -> str:
    """Letters and digits only, without accents or spaces."""
    return re.sub(r"[\W_]", "", unicodedata.normalize("NFKD", normalize(text)))


def words_at(page: dict, box: list[float]) -> list[float]:
    """Confidence of each word with at least half of its area inside the box."""
    x0, y0, x1, y1 = box
    out = []
    for (_, _, confidence), (a, b, c, d) in zip(page["words"], page["boxes"], strict=True):
        area = (c - a) * (d - b)
        inside = max(0.0, min(c, x1) - max(a, x0)) * max(0.0, min(d, y1) - max(b, y0))
        if area > 0 and inside >= area / 2:
            out.append(confidence)
    return out


def compare(name: str, layout: str, row: dict, record: dict) -> tuple[list[dict], list[dict], Counter]:
    """(values, OCR pages, counts) of one document."""
    failed, pages = "error" in record, record["pages"]
    reference, counts, values, measured = vrdu.page_texts(row), Counter(), [], []
    counts["page_count_differs"] += not failed and len(pages) != len(reference)
    for v in vrdu.registration_values(row):
        page = pages[v["page"]] if not failed and v["page"] < len(pages) else None
        if v["split"]:
            counts["values_on_two_pages"] += 1
            continue
        if page is not None and page["method"] == "text_layer":
            counts["values_on_text_layer_pages"] += 1
            counts[f"text_layer_{v['field']}"] += 1
            if normalize(v["text"]) in normalize(page["text"]):
                counts["text_layer_values_read"] += 1
                counts[f"text_layer_{v['field']}_read"] += 1
            continue
        text = page["text"] if page else ""
        confidences = words_at(page, v["box"]) if page else []
        values.append({"doc": name, "layout": layout, "field": v["field"], "page": v["page"],
                       "box": v["box"], "text": v["text"],
                       "read": normalize(v["text"]) in normalize(text),
                       "lenient": lenient(v["text"]) in lenient(text),
                       "lowest": min(confidences) if confidences else None})
    for i, page in enumerate(pages if not failed else []):
        counts[f"pages_{page['method']}"] += 1
        if page["method"] != "ocr":
            continue
        ref = normalize(reference[i]) if i < len(reference) else ""
        if ref:
            measured.append({"cer": edit_distance(ref, normalize(page["text"])) / len(ref),
                             "confidence": page["confidence"]})
        else:
            counts["pages_without_reference_text"] += 1
    return values, measured, counts


def share(values: list[dict], key: str = "read") -> dict:
    """The share read, with a 95% interval by bootstrap over documents."""
    if not values:
        return {"n": 0}
    docs: dict[str, list[int]] = {}
    for v in values:
        docs.setdefault(v["doc"], []).append(v[key])
    hits = np.array([sum(x) for x in docs.values()], dtype=float)
    sizes = np.array([len(x) for x in docs.values()], dtype=float)
    draws = np.random.default_rng(SEED).integers(0, len(hits), (DRAWS, len(hits)))
    rates = hits[draws].sum(1) / sizes[draws].sum(1)
    low, high = np.percentile(rates, [2.5, 97.5])
    return {"n": len(values), "read": int(hits.sum()), "share": round(hits.sum() / sizes.sum(), 4),
            "interval": [round(float(low), 4), round(float(high), 4)]}


def quartiles(numbers: list[float]) -> dict:
    if not numbers:
        return {"n": 0}
    q = np.percentile(numbers, [25, 50, 75])
    return {"n": len(numbers), **{k: round(float(x), 4) for k, x in
                                  zip(("lower_quartile", "median", "upper_quartile"), q, strict=True)}}


def warned(values: list[dict]) -> dict:
    with_words = [v["lowest"] for v in values if v["lowest"] is not None]
    return {"n": len(values), "no_word_there": len(values) - len(with_words),
            "below_threshold": sum(c < LOW_WORD_CONFIDENCE for c in with_words),
            "lowest_confidence": quartiles(with_words)}


def summarize(values: list[dict], pages: list[dict], counts: Counter, records: list[dict]) -> dict:
    read = [(r["seconds"], sum(p["method"] == "ocr" for p in r["pages"]))
            for r in records if "error" not in r]
    seconds = [s / n for s, n in read if n]
    fields, layouts = sorted({v["field"] for v in values}), sorted({v["layout"] for v in values})
    return {
        "documents": len(records), "failed_documents": sum("error" in r for r in records),
        "counts": dict(sorted(counts.items())),
        "values_read": {"all": share(values),
                        "by_field": {f: share([v for v in values if v["field"] == f]) for f in fields},
                        "by_layout": {x: share([v for v in values if v["layout"] == x]) for x in layouts}},
        "values_read_lenient": {
            "all": share(values, "lenient"),
            "by_field": {f: share([v for v in values if v["field"] == f], "lenient") for f in fields}},
        "page_text_disagreement": quartiles([p["cer"] for p in pages]),
        "seconds_per_ocr_page": quartiles(seconds),
        "confidence": {"threshold": LOW_WORD_CONFIDENCE,
                       "read": warned([v for v in values if v["read"]]),
                       "not_read": warned([v for v in values if not v["read"]]),
                       "not_read_lenient": warned([v for v in values if not v["lenient"]])},
    }


def draw_audit(values: list[dict]) -> list[dict]:
    unread = sorted((v for v in values if not v["read"]), key=lambda v: (v["doc"], v["field"]))
    return random.Random(SEED).sample(unread, min(AUDIT, len(unread)))


def write_audit(z: zipfile.ZipFile, drawn: list[dict], texts: dict[str, list[str]], out: Path) -> None:
    import pypdfium2 as pdfium

    out.mkdir(parents=True, exist_ok=True)
    listing = []
    for i, v in enumerate(drawn, 1):
        pdf = pdfium.PdfDocument(z.read(vrdu.REGISTRATION_IMAGES + v["doc"]))
        image = pdf[v["page"]].render(scale=200 / 72).to_pil().convert("RGB")
        w, h = image.size
        x0, y0, x1, y1 = v["box"]
        image.crop((max(0, int(x0 * w) - 120), max(0, int(y0 * h) - 45),
                    min(w, int(x1 * w) + 120), min(h, int(y1 * h) + 45))).save(out / f"{i:02d}.png")
        pages = texts.get(v["doc"], [])
        listing.append({"n": i, "field": v["field"], "label": v["text"], "box": v["box"],
                        "aurora_page": pages[v["page"]] if v["page"] < len(pages) else ""})
    (out / "audit.json").write_text(json.dumps(listing, indent=1, ensure_ascii=False))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data" / "external")
    parser.add_argument("--out", type=Path, default=ROOT / "docs" / "evaluation" / "ocr-real-scans.json")
    parser.add_argument("--audit", type=Path, default=None, help="write the audit's 40 values there")
    args = parser.parse_args(argv)
    archive = args.data_dir / "vrdu" / SOURCES["vrdu"].archive
    cache = vrdu.ocr_path(archive, "registration")
    if not cache.exists():
        print(f"{cache} is missing: run `make external-registration-ocr`", file=sys.stderr)
        return 2
    if args.audit and args.audit.resolve().is_relative_to(ROOT):
        parser.error("the audit shows real names: write it outside the repository")
    header, *records = map(json.loads, cache.read_text().splitlines())
    values, pages, counts = [], [], Counter()
    with zipfile.ZipFile(archive) as z:
        sample, rows = vrdu.registration_ocr_sample(z), vrdu.registration_rows(z)
        if sorted(sample) != [r["doc"] for r in records]:
            raise ValueError(f"{cache} doesn't cover the sample: read the forms again")
        for r in records:
            if hashlib.sha256(z.read(vrdu.REGISTRATION_IMAGES + r["doc"])).hexdigest() != r["sha256"]:
                raise ValueError(f"{cache}: a form was read from a different file")
            v, p, c = compare(r["doc"], sample[r["doc"]], rows[r["doc"]], r)
            values, pages, counts = values + v, pages + p, counts + c
        if args.audit:
            write_audit(z, draw_audit(values),
                        {r["doc"]: [p["text"] for p in r["pages"]] for r in records}, args.audit)
    report = {"sample": {"per_layout": vrdu.REGISTRATION_OCR_SAMPLE, "seed": vrdu.REGISTRATION_OCR_SEED},
              "ocr": {k: header[k] for k in ("engine", "language", "language_data", "psm", "reader",
                                             "workers", "archive_sha256")},
              **summarize(values, pages, counts, records)}
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
