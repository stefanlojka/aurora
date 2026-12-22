#!/usr/bin/env python
"""Compare a scan's hidden text layer with AURORA's own reading of the page.

    make hidden-layers        # reads the training documents in the OCR worker's image
    python scripts/evaluate_hidden_layers.py compare

The development step of docs/evaluation/scans-with-text-layer.md, on training documents only.
Neither candidate rule passed, so production reads such pages from their layer, as before, and
the rules live here. `read` keeps production's text and our own reading of each such page under
data/external/hidden-layers/ (git-ignored); `compare` applies the rules and writes counts only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import zipfile
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.datasets import letters, vrdu  # noqa: E402
from ml.datasets.sources import SOURCES  # noqa: E402
from ml.preprocessing import ocr  # noqa: E402

SETS = ("registration", "letters", "ad-buy")
SEED = 44
DRAWS = 2000
GAIN = 0.10  # the share of values read must rise by this much
WORSE = 0.05  # and no field may fall by more
_LONG_WORD = re.compile(r"[^\W\d_]{4,}")


# --- reading (in the worker's image, without numpy) ---------------------------------------


def documents(name: str, data_dir: Path) -> list[tuple[str, bytes]]:
    if name == "letters":
        return letters.documents(data_dir, "train")
    with zipfile.ZipFile(data_dir / "vrdu" / SOURCES["vrdu"].archive) as z:
        if name == "ad-buy":
            return [(n, z.read(vrdu.IMAGES + n)) for n in vrdu.split_images(z, "train")]
        return [(n, z.read(vrdu.REGISTRATION_IMAGES + n)) for n in sorted(vrdu.registration_sample(z))]


def _init() -> None:
    os.environ["OMP_THREAD_LIMIT"] = "1"


def has_hidden_text(page) -> bool:
    """Whether a pdfium page is a scan with usable text, all of it drawn invisibly, as OCR
    software adds it."""
    import pypdfium2.raw as pdfium_c

    if not ocr._is_scan(page):
        return False
    modes = {pdfium_c.FPDFTextObj_GetTextRenderMode(text.raw)
             for text in page.get_objects(filter=(pdfium_c.FPDF_PAGEOBJ_TEXT,))}
    return (modes == {pdfium_c.FPDF_TEXTRENDERMODE_INVISIBLE}
            and len(ocr._pdf_text_layer(page)[0].strip()) >= ocr.MIN_TEXT_LAYER_CHARS)


def _page(text: str, confidence: float | None, method: str, tokens: list) -> dict:
    return {"text": text, "confidence": confidence, "method": method,
            "words": [[t.start, t.end, t.confidence] for t in tokens],
            "boxes": [[round(c, 4) for c in t.bbox] for t in tokens]}


def read_both(item: tuple[str, bytes]) -> dict | None:
    """The document as production reads it, and our own reading of each page with hidden text;
    None when no page has any."""
    import pypdfium2 as pdfium

    name, blob = item
    pdf = pdfium.PdfDocument(blob)
    try:
        hidden = [i for i in range(len(pdf)) if has_hidden_text(pdf[i])]
        if not hidden:
            return None
        start = time.perf_counter()
        today = [_page(p.text, p.confidence, p.method, p.tokens)
                 for p in ocr.extract_pdf(blob, language=ocr.DEFAULT_LANGUAGE, render_previews=False)]
        seconds, own = [time.perf_counter() - start], {}
        for i in hidden:
            scale = ocr._render_dpi(pdf[i], 200, ocr.MAX_PAGE_PIXELS) / 72
            start = time.perf_counter()
            try:
                r = ocr.read_image(pdf[i].render(scale=scale).to_pil().copy(), language=ocr.DEFAULT_LANGUAGE)
                own[str(i)] = _page(r.text, r.confidence, "ocr", r.tokens)
            except ocr.OcrError as exc:
                own[str(i)] = {"error": str(exc)}
            seconds.append(time.perf_counter() - start)
    finally:
        pdf.close()
    return {"doc": name, "sha256": hashlib.sha256(blob).hexdigest(), "pages": today, "own": own,
            "seconds": round(seconds[0], 3), "own_seconds": round(sum(seconds[1:]), 3)}


def read_set(name: str, data_dir: Path, workers: int) -> Path:
    items = documents(name, data_dir)
    with ProcessPoolExecutor(workers, initializer=_init) as pool:
        records = [r for r in pool.map(read_both, items, chunksize=1) if r]
    header = {"kind": "header", "set": name, "documents": len(items), "with_hidden_layer": len(records),
              "engine": ocr.tesseract_version(), "language": ocr.DEFAULT_LANGUAGE, "workers": workers}
    out = data_dir / "hidden-layers" / f"{name}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(json.dumps(r, sort_keys=True) for r in [header, *records]) + "\n")
    print(f"{name}: {len(records)} of {len(items)} documents have a hidden layer -> {out}")
    return out


# --- the two candidates ---------------------------------------------------------------------


def dictionary_share(text: str) -> float:
    """The share of words of 4 letters or more that the review hints' word list has."""
    from ml.extraction.spelling import _known

    words = _LONG_WORD.findall(text)
    return sum(map(_known, words)) / len(words) if words else 0.0


def confident(today: dict, own: dict) -> bool:
    """Candidate 1: our own reading, if its mean word confidence is at least 0.6."""
    return bool(own["text"].strip()) and (own["confidence"] or 0.0) >= ocr.TURN_BELOW


def more_words(today: dict, own: dict) -> bool:
    """Candidate 2: the reading with the larger share of dictionary words; ours on a tie."""
    return bool(own["text"].strip()) and dictionary_share(own["text"]) >= dictionary_share(today["text"])


CANDIDATES = {"1: our own reading, if confident": confident, "2: more dictionary words": more_words}


def apply(record: dict, rule: Callable[[dict, dict], bool]) -> dict:
    """The record with `after`: its pages under the rule. A failed reading leaves the layer."""
    after = [own if (own := record["own"].get(str(i))) and "error" not in own and rule(page, own) else page
             for i, page in enumerate(record["pages"])]
    return {**record, "before": record["pages"], "after": after}


# --- comparing ------------------------------------------------------------------------------


def load(name: str, data_dir: Path) -> tuple[dict, list[dict]]:
    header, *records = map(json.loads,
                           (data_dir / "hidden-layers" / f"{name}.jsonl").read_text().splitlines())
    return header, records


def outcomes(records: list[dict]) -> dict:
    """What became of the pages with a hidden layer, and what reading them costs."""
    import numpy as np

    replaced = sum(r["before"][int(i)] is not r["after"][int(i)] for r in records for i in r["own"])
    pages = sum(len(r["own"]) for r in records)
    today = [r["seconds"] for r in records]
    more = [r["own_seconds"] for r in records]
    return {"documents": len(records), "pages_with_hidden_layer": pages, "replaced": replaced,
            "failed_readings": sum("error" in p for r in records for p in r["own"].values()),
            "seconds_per_document": {
                name: {"median": round(float(np.median(s)), 2), "most": round(max(s), 1)}
                for name, s in (("today", today), ("reading_the_pages", more))}}


def registration_values(records: list[dict], rows: dict[str, dict]) -> list[dict]:
    """Each labelled value on a page with a hidden layer: is it in the text before and after?"""
    from scripts.evaluate_ocr_real import normalize

    out = []
    for r in records:
        for v in vrdu.registration_values(rows[r["doc"]]):
            if v["split"] or str(v["page"]) not in r["own"]:
                continue
            text = normalize(v["text"])
            out.append({"doc": r["doc"], "field": v["field"],
                        **{w: text in normalize(r[w][v["page"]]["text"]) for w in ("before", "after")}})
    return out


def difference(values: list[dict]) -> dict:
    """Shares before and after, and their difference with a 95% interval over documents."""
    import numpy as np

    docs: dict[str, list[int]] = {}
    for v in values:
        n = docs.setdefault(v["doc"], [0, 0, 0])
        n[0] += 1
        n[1] += v["before"]
        n[2] += v["after"]
    counts = np.array(list(docs.values()), dtype=float)
    draws = counts[np.random.default_rng(SEED).integers(0, len(counts), (DRAWS, len(counts)))].sum(1)
    low, high = np.percentile((draws[:, 2] - draws[:, 1]) / draws[:, 0], [2.5, 97.5])
    n, before, after = counts.sum(0)
    fields = {}
    for f in sorted({v["field"] for v in values}):
        of = [v for v in values if v["field"] == f]
        fields[f] = {"n": len(of), **{w: sum(v[w] for v in of) for w in ("before", "after")}}
    return {"n": int(n), "before": int(before), "after": int(after),
            "gain": round(float((after - before) / n), 4),
            "gain_interval": [round(float(low), 4), round(float(high), 4)],
            "by_field": fields}


def verdict(result: dict) -> dict:
    worse = [f for f, x in result["by_field"].items()
             if (x["before"] - x["after"]) / x["n"] > WORSE]
    return {"gain_at_least_10_points": result["gain"] >= GAIN,
            "interval_above_0": result["gain_interval"][0] > 0,
            "fields_more_than_5_points_worse": worse,
            "passes": result["gain"] >= GAIN and result["gain_interval"][0] > 0 and not worse}


def _letters(records: list[dict], when: str, data_dir: Path) -> list:
    from ml.datasets.cuad import ExternalDocument

    gold = {}
    path = letters.letters_dir(data_dir) / "gold" / "train-samples.jsonl"
    for line in path.read_text().splitlines():
        rec = json.loads(line)
        gold[rec["doc"]] = rec
    known = {letters.doc_name(x): x for x in letters.split_letters(data_dir, "train")[0]}
    docs = []
    for r in records:
        labels = gold.get(r["doc"], {"fields": {}, "excluded": {}})
        fields = {"sender": known[r["doc"]]["link_text"], **labels["fields"]} if r["doc"] in gold else {}
        docs.append(ExternalDocument(
            r["doc"], "letters", letters.LABEL, [p["text"] for p in r[when]], fields, [],
            dict(labels["excluded"]), page_confidences=[p["confidence"] for p in r[when]],
            page_words=[[tuple(w) for w in p["words"]] for p in r[when]],
            page_boxes=[[(w[0], w[1], tuple(b)) for w, b in zip(p["words"], p["boxes"], strict=True)]
                        for p in r[when]]))
    return docs


def extraction(docs: list, extractor, threshold: float) -> dict:
    """Per labelled field: correct values, and wrong ones without a flag."""
    from ml.evaluation.external_eval import _found, _unflagged
    from ml.evaluation.metrics import _eq

    out: dict[str, Counter] = {}
    for d, found in zip(docs, _found(docs, extractor), strict=True):
        for name, truth in d.fields.items():
            e, c = found.get(name), out.setdefault(name, Counter())
            c["labelled"] += 1
            if e is not None and e.value is not None:
                right = _eq(truth, e.value)
                c["correct"] += right
                c["wrong_unflagged"] += not right and _unflagged(e, threshold)
    return {f: {k: c[k] for k in ("labelled", "correct", "wrong_unflagged")} for f, c in sorted(out.items())}


def compare(data_dir: Path, model_dir: Path) -> dict:
    import joblib

    from ml.evaluation.external_eval import classify
    from ml.extraction.extractor import RuleBasedExtractor

    meta = json.loads((model_dir / "metadata.json").read_text())
    limits = meta["thresholds"]
    classifier, extractor = joblib.load(model_dir / "model.joblib"), RuleBasedExtractor()
    with zipfile.ZipFile(data_dir / "vrdu" / SOURCES["vrdu"].archive) as z:
        forms, ads = vrdu.registration_rows(z), vrdu._rows(z)
    read = {name: load(name, data_dir) for name in SETS}
    report: dict = {"model": meta["version"], "candidates": {},
                    "read": {name: header for name, (header, _) in read.items()}}
    for rule_name, rule in CANDIDATES.items():
        result = report["candidates"][rule_name] = {}
        records = [apply(r, rule) for r in read["registration"][1]]
        values = difference(registration_values(records, forms))
        result["registration"] = {**outcomes(records), "values": values, "verdict": verdict(values)}
        for name in ("letters", "ad-buy"):
            records = [apply(r, rule) for r in read[name][1]]
            result[name] = outcomes(records)
            for when in ("before", "after"):
                docs = (_letters(records, when, data_dir) if name == "letters" else
                        [vrdu.to_document(r["doc"], ads[r["doc"]], {"pages": r[when]}) for r in records])
                typed = classify([d for d in docs if d.label in classifier.labels], classifier,
                                 limits["classification"])
                fields = extraction([d for d in docs if d.fields], extractor, limits["field"])
                result[name][when] = {
                    "type": {k: typed[k] for k in ("n", "auto_accepted", "auto_accepted_wrong")},
                    "fields": fields,
                    **{k: sum(f[k] for f in fields.values()) for k in ("correct", "wrong_unflagged")}}
            before, after = result[name]["before"], result[name]["after"]
            checks = {"no_fewer_correct": after["correct"] >= before["correct"],
                      "no_more_wrong_unflagged": after["wrong_unflagged"] <= before["wrong_unflagged"],
                      "no_wrong_type_accepted": after["type"]["auto_accepted_wrong"] == 0}
            result[name]["verdict"] = {**checks, "passes": all(checks.values())}
        result["passes"] = all(result[name]["verdict"]["passes"] for name in SETS)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("what", choices=("read", "compare"))
    parser.add_argument("sets", nargs="*", help=f"for read: some of {', '.join(SETS)} (default: all)")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data" / "external")
    parser.add_argument("--model-dir", type=Path,
                        default=ROOT / "artifacts" / "models" / "document-classifier" / "1.1.19")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--out", type=Path,
                        default=ROOT / "docs" / "evaluation" / "scans-with-text-layer.json")
    args = parser.parse_args(argv)
    if set(args.sets) - set(SETS):
        parser.error(f"unknown set; there are {', '.join(SETS)}")
    if args.what == "read":
        for name in args.sets or SETS:
            read_set(name, args.data_dir, args.workers)
        return 0
    text = json.dumps(compare(args.data_dir, args.model_dir), indent=2)
    args.out.write_text(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
