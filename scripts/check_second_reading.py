"""Check the warning for names a second reading reads differently, through the product's code, on
the US forms' training splits (docs/evaluation/approved-documents-and-names.md, part B step 2).

    # in the worker-ocr image: production's Tesseract reads each form as the OCR worker does
    docker run --rm -v "$PWD:/src:ro" -v "$PWD/data/ocr-language:/src/data/ocr-language" -w /src \\
        --entrypoint python aurora/worker-ocr:local -I scripts/check_second_reading.py read
    python scripts/check_second_reading.py judge   # writes docs/evaluation/second-reading-warning.json

These forms were used to choose the comparison in step 1, so this checks the code, not the rule.
The readings go to the git-ignored data/ocr-language/second-reading.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from ml.datasets import forms  # noqa: E402
from ml.preprocessing import ocr  # noqa: E402

DATA = ROOT / "data" / "external"
OUT = ROOT / "data" / "ocr-language" / "second-reading"
SETS = ("us-application-forms", "us-medical-forms")
FIRST, SECOND = ocr.DEFAULT_LANGUAGE, "swe"
PACKAGE = ROOT / "artifacts" / "models" / "document-classifier" / "1.1.7"
MIN_CAUGHT, MAX_RIGHT_WARNED, MAX_TIME = 0.85, 0.01, 1.5

_SECONDS: dict[str, float] = {}


def _init() -> None:
    """One Tesseract thread per process, and the time of each language's calls."""
    os.environ["OMP_THREAD_LIMIT"] = "1"
    tesseract = ocr._tesseract

    def timed(exe, prepared, *, language, **kwargs):
        started = time.perf_counter()
        try:
            return tesseract(exe, prepared, language=language, **kwargs)
        finally:
            _SECONDS[language] = _SECONDS.get(language, 0.0) + time.perf_counter() - started

    ocr._tesseract = timed


def read_pdf(item: tuple[str, bytes]) -> dict:
    name, blob = item
    _SECONDS.clear()
    pages = ocr.extract_pdf(blob, language=FIRST, second_language=SECOND, render_previews=False)
    return {"doc": name, "sha256": hashlib.sha256(blob).hexdigest(),
            "seconds": {FIRST: _SECONDS.get(FIRST, 0.0), SECOND: _SECONDS.get(SECOND, 0.0)},
            "pages": [{"text": p.text, "confidence": p.confidence, "method": p.method,
                       "words": [[t.start, t.end, t.confidence] for t in p.tokens],
                       "boxes": [[round(c, 4) for c in t.bbox] for t in p.tokens],
                       **({"second": p.second.to_artifact()} if p.second else {})}
                      for p in pages]}


def read(workers: int) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name in SETS:
        items = forms.documents(forms.FORM_SETS[name], "train", DATA)
        header = {"kind": "header", "source": name, "split": "train", "documents": len(items),
                  "engine": ocr.tesseract_version(), "language": FIRST, "second_language": SECOND,
                  "language_data": ocr.language_data(f"{FIRST}+{SECOND}"), "psm": ocr.DEFAULT_PSM,
                  "reader": "ml.preprocessing.ocr.extract_pdf", "workers": workers}
        with ProcessPoolExecutor(workers, initializer=_init) as pool:
            records = list(pool.map(read_pdf, items, chunksize=2))
        out = OUT / f"{name}-train.jsonl"
        with tempfile.NamedTemporaryFile("w", dir=OUT, delete=False, suffix=".part") as tmp:
            for r in (header, *records):
                tmp.write(json.dumps(r, sort_keys=True) + "\n")
        Path(tmp.name).replace(out)
        print(f"{name}: {len(records)} documents -> {out}")


def judge(out: Path) -> int:
    from ml.evaluation import metrics as M
    from ml.evaluation.external_eval import _unflagged
    from ml.evaluation.language_comparison import NAME_FIELDS
    from ml.extraction.extractor import EXTRACTOR_VERSION, OCR_READINGS_DIFFER, RuleBasedExtractor

    threshold = json.loads((PACKAGE / "metadata.json").read_text())["thresholds"]["field"]
    extractor = RuleBasedExtractor()
    counts = {"right": 0, "right_warned": 0, "right_warned_alone": 0,
              "wrong_unflagged": 0, "wrong_caught": 0, "wrong_flagged_otherwise": 0,
              "pages_read_twice": 0, "second_readings_failed": 0}
    first_seconds, second_seconds, per_page = 0.0, 0.0, []
    for name in SETS:
        reading = OUT / f"{name}-train.jsonl"
        lines = reading.read_text().splitlines()
        header, records = json.loads(lines[0]), {r["doc"]: r for r in map(json.loads, lines[1:])}
        assert header["language"] == FIRST and header["second_language"] == SECOND, reading
        original = forms.ocr_path
        forms.ocr_path = lambda *_, path=reading: path
        try:
            docs = forms.load(forms.FORM_SETS[name], DATA, ("train",)).train
        finally:
            forms.ocr_path = original
        for d in docs:
            record = records[f"{d.doc_id.removeprefix(name + '-')}.pdf"]
            pages = record["pages"]
            ocr_pages = [p for p in pages if p["method"] == "ocr"]
            counts["pages_read_twice"] += sum("second" in p for p in pages)
            counts["second_readings_failed"] += sum("error" in p.get("second", {}) for p in pages)
            if ocr_pages:
                first_seconds += record["seconds"][FIRST]
                second_seconds += record["seconds"][SECOND]
                per_page.append((record["seconds"][FIRST] / len(ocr_pages),
                                 record["seconds"][SECOND] / len(ocr_pages)))
            boxes = [[(s, e, tuple(b)) for (s, e, _), b in zip(p["words"], p["boxes"], strict=True)]
                     for p in pages]
            seconds = [[(t["t"], tuple(t["b"])) for t in p["second"]["tokens"]]
                       if "tokens" in p.get("second", {}) else None for p in pages]
            for e in extractor.extract(d.label, d.pages, d.page_confidences, d.page_words, boxes,
                                       seconds):
                if e.name not in NAME_FIELDS:
                    continue
                if d.excluded.get(e.name, "no_annotation") != "no_annotation":
                    continue
                gold = d.fields.get(e.name)
                right = gold is not None and e.value is not None and M._eq(gold, e.value)
                warned = OCR_READINGS_DIFFER in e.review_hints
                others = replace(e, review_hints=tuple(h for h in e.review_hints
                                                       if h != OCR_READINGS_DIFFER))
                if right:
                    counts["right"] += 1
                    counts["right_warned"] += warned
                    counts["right_warned_alone"] += warned and _unflagged(others, threshold)
                elif e.value:
                    if _unflagged(others, threshold):
                        counts["wrong_unflagged"] += 1
                        counts["wrong_caught"] += warned
                    else:
                        counts["wrong_flagged_otherwise"] += 1
    caught = counts["wrong_caught"] / max(counts["wrong_unflagged"], 1)
    right_warned = counts["right_warned"] / max(counts["right"], 1)
    time_ratio = second_seconds / first_seconds if first_seconds else None
    result = {
        "extractor": EXTRACTOR_VERSION, "model_thresholds": PACKAGE.name, "sets": list(SETS),
        "split": "train", "languages": {"first": FIRST, "second": SECOND}, "counts": counts,
        "wrong_names_caught": round(caught, 4), "right_names_warned": round(right_warned, 4),
        "seconds_per_ocr_page": {
            "first_median": round(statistics.median(f for f, _ in per_page), 2),
            "second_median": round(statistics.median(s for _, s in per_page), 2),
            "second_over_first_total": round(time_ratio, 3) if time_ratio else None,
            "workers": json.loads((OUT / f"{SETS[0]}-train.jsonl").open().readline())["workers"]},
        "limits": {"min_wrong_names_caught": MIN_CAUGHT, "max_right_names_warned": MAX_RIGHT_WARNED,
                   "max_time_second_over_first": MAX_TIME},
    }
    result["limits_broken"] = [what for what, broken in (
        ("wrong names caught", caught < MIN_CAUGHT),
        ("right names warned", right_warned > MAX_RIGHT_WARNED),
        ("time of the second reading", time_ratio is None or time_ratio > MAX_TIME)) if broken]
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 1 if result["limits_broken"] else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("step", choices=("read", "judge"))
    parser.add_argument("--workers", type=int, default=5)
    parser.add_argument("--out", type=Path,
                        default=ROOT / "docs" / "evaluation" / "second-reading-warning.json")
    args = parser.parse_args()
    if args.step == "read":
        read(args.workers)
        return 0
    return judge(args.out)


if __name__ == "__main__":
    raise SystemExit(main())
