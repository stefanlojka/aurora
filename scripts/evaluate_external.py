"""Evaluate a packaged model on a third-party dataset's frozen test split (ADR 0011).

    python scripts/fetch_datasets.py cuad
    python scripts/evaluate_external.py cuad

Writes docs/evaluation/external-<source>.json and .md. Only the test split is evaluated;
the training split is reserved for training and rule development.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

import joblib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.datasets import cuad  # noqa: E402
from ml.datasets.sources import SOURCES  # noqa: E402
from ml.evaluation import external_eval, external_report  # noqa: E402
from ml.extraction.extractor import EXTRACTOR_VERSION, RuleBasedExtractor  # noqa: E402

LOADERS = {"cuad": (cuad.load, "CUAD's own test split (`test.json`)", tuple(cuad.DATE_FIELDS))}
DEFAULT_MODEL = ROOT / "artifacts" / "models" / "document-classifier" / "1.1.0"
SYNTHETIC_EVIDENCE = ROOT / "docs" / "evaluation" / "document-classifier-1.1.0.json"


def synthetic_reference(path: Path, label: str) -> dict:
    """The same model's numbers on its synthetic test set, for side-by-side reading."""
    if not path.exists():
        return {}
    ev = json.loads(path.read_text())["evaluation"]
    per_class = ev["classification"].get("per_class", {}).get(label, {})
    fields = ev["extraction"]["oracle_type"]["per_field"]
    return {
        "contract_recall": per_class.get("recall"),
        "fields": {k: v["f1"] for k, v in fields.items()},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", choices=sorted(LOADERS))
    parser.add_argument("--model-dir", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data" / "external")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "docs" / "evaluation")
    args = parser.parse_args(argv)

    source = SOURCES[args.source]
    archive = args.data_dir / source.name / source.archive
    if not archive.exists():
        print(f"{archive} is missing: run `python scripts/fetch_datasets.py {source.name}`",
              file=sys.stderr)
        return 2
    if not (args.model_dir / "model.joblib").exists():
        print(f"no model package in {args.model_dir}: train one first (see README)",
              file=sys.stderr)
        return 2

    load, description, date_fields = LOADERS[args.source]
    split = load(archive)
    meta = json.loads((args.model_dir / "metadata.json").read_text())
    classifier = joblib.load(args.model_dir / "model.joblib")
    results = external_eval.evaluate(split.test, classifier, RuleBasedExtractor(),
                                     meta["thresholds"], date_fields)
    label = split.test[0].label
    report = {
        "source": asdict(source),
        "split": {"description": description, "n": len(split.test),
                  "excluded": split.manifest["test"]["excluded"],
                  "manifest": split.manifest},
        "model": {"name": meta["name"], "version": meta["version"],
                  "dataset_version": meta["dataset_version"],
                  "extractor_version": EXTRACTOR_VERSION, "thresholds": meta["thresholds"]},
        "synthetic_reference": synthetic_reference(SYNTHETIC_EVIDENCE, label),
        "results": results,
    }
    args.out_dir.mkdir(parents=True, exist_ok=True)
    out = args.out_dir / f"external-{source.name}"
    out.with_suffix(".json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    out.with_suffix(".md").write_text(external_report.render(report))
    print(f"wrote {out}.json and {out}.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
