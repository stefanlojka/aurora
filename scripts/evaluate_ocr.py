#!/usr/bin/env python
"""Measure OCR accuracy (CER/WER) on rendered, degraded synthetic pages.

    python scripts/evaluate_ocr.py                       # full run, writes docs/evaluation/
    python scripts/evaluate_ocr.py --quick --out-dir /tmp/ocr   # small run for smoke tests

Needs the `tesseract` binary with its English and Swedish language data (Debian:
`tesseract-ocr-eng tesseract-ocr-swe`; Homebrew: `tesseract-lang`, or point TESSDATA_PREFIX
at a directory holding both) and the `dev` or `train` extra (Pillow, reportlab, scipy).
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import PIL  # noqa: E402

from ml.datasets.synthetic import GENERATOR_VERSION  # noqa: E402
from ml.evaluation import ocr_eval as E  # noqa: E402
from ml.evaluation import ocr_report  # noqa: E402
from ml.extraction.extractor import EXTRACTOR_VERSION  # noqa: E402
from ml.preprocessing import ocr  # noqa: E402

DEFAULT_DOCUMENTS = 60
DEFAULT_SEED = 2024


def languages(comparison: bool) -> str:
    """Every Tesseract language the run uses, as "eng+swe"."""
    used = ocr.DEFAULT_LANGUAGE.split("+")
    for kwargs in E.CONFIGURATIONS.values() if comparison else ():
        langs = kwargs.get("language", ocr.DEFAULT_LANGUAGE).split("+")
        used += [lang for lang in langs if lang not in used]
    return "+".join(used)


def build(documents: int, seed: int, workers: int, *, sweeps: bool, comparison: bool) -> dict:
    # One Tesseract thread per process: the harness parallelizes across pages instead.
    os.environ.setdefault("OMP_THREAD_LIMIT", "1")
    docs = E.sample_documents(documents, seed)
    font_file = E.font_path()
    font = E.load_font(font_file)
    pages = sum(len(d.pages) for d in docs)

    conditions = [E.run_condition(docs, deg, font, seed=seed, workers=workers) for deg in E.PRESETS]
    presets = {}
    for cond in conditions:
        s = E.summarize(cond.results)
        s["empty_pages"] = sum(1 for r in cond.results if not r.hypothesis)
        s["word_recall"] = E.word_recall_by_class(cond.results)
        presets[cond.degradation.name] = s

    return {
        "setup": {
            "engine": ocr.tesseract_version(),
            "language": ocr.DEFAULT_LANGUAGE,
            # The SHA-256 of each language file a configuration uses.
            "language_data": ocr.language_data(languages(comparison)),
            "psm": ocr.DEFAULT_PSM,
            "preprocessing": "grayscale and EXIF orientation (no contrast stretching); images "
                             "under 1600 px also read upscaled by a whole factor, noisy ones also "
                             "through a 3 x 3 median filter, keeping the more confident reading; "
                             "pages tilted by 2 degrees or more read straightened",
            "pillow": PIL.__version__,
            "python": platform.python_version(),
            "font": E.font_fingerprint(font, font_file),
            "render": {"font_px": E.FONT_SIZE, "page_px": list(E.PAGE_SIZE)},
            "corpus": {"generator_version": GENERATOR_VERSION, "seed": seed,
                       "documents": len(docs), "pages": pages,
                       "characters": sum(len(E.normalize(p)) for d in docs for p in d.pages)},
            "presets": [{"name": d.name, "parameters": d.parameters()} for d in E.PRESETS],
        },
        "presets": presets,
        "configurations": E.run_comparison(docs, font, seed=seed, workers=workers)
        if comparison else {},
        "sweeps": E.run_sweeps(docs, font, seed=seed, workers=workers) if sweeps else {},
        "confidence": E.confidence_analysis([r for c in conditions for r in c.results]),
        "extraction": {"extractor_version": EXTRACTOR_VERSION,
                       **E.extraction_impact(docs, conditions)},
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--documents", type=int, default=DEFAULT_DOCUMENTS)
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED)
    ap.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 1))
    ap.add_argument("--out-dir", type=Path, default=ROOT / "docs" / "evaluation")
    ap.add_argument("--quick", action="store_true",
                    help="12 documents, no sweeps or configuration comparison (smoke test)")
    args = ap.parse_args()
    if ocr.tesseract_version() == "tesseract-unavailable":
        print("tesseract binary not found", file=sys.stderr)
        return 2

    quick = args.quick
    missing = [lang for lang, digest in ocr.language_data(languages(not quick)).items() if digest is None]
    if missing:
        print(f"tesseract has no language data for {', '.join(missing)} (see --help)", file=sys.stderr)
        return 2
    report = build(12 if quick else args.documents, args.seed, args.workers,
                   sweeps=not quick, comparison=not quick)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "ocr-tesseract.json").write_text(json.dumps(report, indent=2) + "\n")
    if not quick:
        (args.out_dir / "ocr-tesseract.md").write_text(ocr_report.render(report))
    p = report["presets"]
    print("preset  CER      WER      mean conf")
    for name, s in p.items():
        print(f"{name:7s} {s['cer'] * 100:6.2f}%  {s['wer'] * 100:6.2f}%  {s['mean_confidence']}")
    print(f"wrote {args.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
