"""Compare OCR with Swedish only with today's English and Swedish, on training splits.

    # in the worker-ocr image, for each of SETS, into the git-ignored data/ocr-language/swe:
    python scripts/ocr_external.py <set> --split train --language swe --out-dir data/ocr-language/swe
    python scripts/compare_languages.py       # compares, and writes docs/evaluation/ocr-language.json

The limits are in `ml/evaluation/language_comparison.py`.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

import joblib  # noqa: E402

from ml.datasets import fatura, forms, vrdu  # noqa: E402
from ml.datasets.sources import SOURCES  # noqa: E402
from ml.evaluation import language_comparison as lc  # noqa: E402
from ml.evaluation import ocr_eval as E  # noqa: E402
from ml.extraction.extractor import EXTRACTOR_VERSION, RuleBasedExtractor  # noqa: E402
from ml.preprocessing import ocr  # noqa: E402

DATA, READINGS = ROOT / "data" / "external", ROOT / "data" / "ocr-language"
PACKAGE = ROOT / "artifacts" / "models" / "document-classifier" / "1.1.7"
TODAY, SWEDISH = ocr.DEFAULT_LANGUAGE, "swe"
SETS = ("us-application-forms", "us-medical-forms", "fatura", "vrdu")
PAGES, SEED = 150, 2024


def stored(source: str) -> Path:
    """Today's reading of a training split."""
    if source in forms.FORM_SETS:
        return forms.ocr_path(DATA, source, "train")
    return {"fatura": fatura, "vrdu": vrdu}[source].ocr_path(DATA / source / SOURCES[source].archive, "train")


def training_documents(source: str, reading: Path) -> list:
    """A training split with the text of one reading, checked as any stored reading is."""
    module = forms if source in forms.FORM_SETS else {"fatura": fatura, "vrdu": vrdu}[source]
    original = module.ocr_path
    module.ocr_path = lambda *_: reading
    try:
        if module is forms:
            return forms.load(forms.FORM_SETS[source], DATA, ("train",)).train
        return module.load(DATA / source / SOURCES[source].archive, ("train",)).train
    finally:
        module.ocr_path = original


def language(reading: Path) -> str:
    with reading.open() as fh:
        return json.loads(fh.readline())["language"]


def pages(lang: str, workers: int) -> dict:
    docs, font = E.sample_documents(PAGES, SEED), E.load_font(E.font_path())
    out = {}
    for deg in E.PRESETS[:4]:
        results = E.run_condition(docs, deg, font, seed=SEED, workers=workers,
                                  ocr=lambda image: ocr.ocr_image(image, language=lang)).results
        out[deg.name] = lc.text_counts(E.summarize(results), E.word_recall_by_class(results))
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--out", type=Path, default=ROOT / "docs" / "evaluation" / "ocr-language.json")
    args = parser.parse_args()
    metadata = json.loads((PACKAGE / "metadata.json").read_text())
    classifier, limits = joblib.load(PACKAGE / "model.joblib"), metadata["thresholds"]
    extractor, results = RuleBasedExtractor(), {}
    for lang in (TODAY, SWEDISH):
        sets = {}
        for source in SETS:
            again = READINGS / lang / f"{source}-train.jsonl"
            reading = again if again.exists() else stored(source)
            if language(reading) != lang:
                raise SystemExit(f"{source} hasn't been read with {lang}")
            docs = training_documents(source, reading)
            sets[source] = {"documents": len(docs),
                            "type": lc.type_counts(docs, classifier, limits["classification"]),
                            "fields": lc.field_counts(docs, extractor, limits["field"])}
        results[lang] = {"sets": sets, "pages": pages(lang, args.workers)}
    broken = lc.problems(results[TODAY], results[SWEDISH])
    args.out.write_text(json.dumps({
        "extractor": EXTRACTOR_VERSION, "model": metadata["version"],
        "pages": {"documents": PAGES, "seed": SEED, "engine": ocr.tesseract_version(),
                  "language_data": ocr.language_data(TODAY)},
        "readings": results, "limits_broken": broken}, indent=2) + "\n")
    print("\n".join(broken) or "every limit holds")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
