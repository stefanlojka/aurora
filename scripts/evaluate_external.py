"""Evaluate a packaged model on a third-party dataset's frozen test split (ADR 0011).

    python scripts/fetch_datasets.py cuad
    python scripts/evaluate_external.py cuad
    python scripts/evaluate_external.py fatura      # after `make external-ocr`
    python scripts/evaluate_external.py us-medical-forms # after `make external-forms`
    python scripts/evaluate_external.py letters --model-dir <1.1.18>  # make external-letters-eval

Writes docs/evaluation/external-<source>-<version>.json and .md from the test split (the files
without a version are 1.1.3's, the last model before versions were added to the name). For rule
development, `--split train --out-dir <dir>` evaluates the training split instead; its
results never go to docs/evaluation.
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

from ml.datasets import cuad, fatura, forms, letters  # noqa: E402
from ml.datasets.sources import SOURCES  # noqa: E402
from ml.evaluation import external_eval, external_report  # noqa: E402
from ml.extraction.extractor import EXTRACTOR_VERSION, RuleBasedExtractor  # noqa: E402


def _archive(data_dir: Path, name: str) -> Path:
    path = data_dir / name / SOURCES[name].archive
    if not path.exists():
        raise FileNotFoundError(f"{path} is missing: run `python scripts/fetch_datasets.py {name}`")
    return path


def _forms_description(form_set: forms.FormSet, split: str) -> str:
    keys = [f.key for f in form_set.split_forms(split)]
    families = sorted({f.family for f in form_set.split_forms(split)})
    return (f"{' and '.join(keys)} ({', '.join(families)}), {forms.INSTANCES[split]} instances "
            f"of each filled with synthetic values, scanned at {forms.DPI} dpi and read by the "
            "production OCR; forms are held out by family")


LOADERS = {
    "cuad": {
        "source": SOURCES["cuad"],
        "load": lambda data_dir, split: cuad.load(_archive(data_dir, "cuad")),
        "description": {"test": "CUAD's own test split (`test.json`)",
                        "train": "CUAD's training split (all contracts not in `test.json`)"},
        "fields": tuple(cuad.DATE_FIELDS),
        "party_fields": external_eval.PARTY_FIELDS,
    },
    "fatura": {
        "source": SOURCES["fatura"],
        "load": lambda data_dir, split: fatura.load(_archive(data_dir, "fatura"), (split,)),
        "description": {
            "test": "FATURA's held-out templates (strategy 2 split): 10 layouts, 200 images "
                    "each, read by the production OCR",
            "train": f"a sample of {fatura.TRAIN_SAMPLE_PER_TEMPLATE} images from each of "
                     "FATURA's 40 training templates, read by the production OCR",
        },
        "fields": fatura.FIELDS,
        "party_fields": (),
    },
    **{
        name: {
            "source": fs.source,
            "load": lambda data_dir, split, fs=fs: forms.load(fs, data_dir, (split,)),
            "description": {s: _forms_description(fs, s) for s in ("test", "train")},
            "fields": fs.fields,
            "party_fields": (),
        }
        for name, fs in forms.FORM_SETS.items()
    },
    "letters": {
        "source": letters.source,  # needs the data: the manifest's SHA-256 pins every letter
        "load": lambda data_dir, split: letters.load(data_dir, (split,)),
        "description": {
            "test": "the letters of the held-out authorities (a quarter of them, drawn by name "
                    "before any letter was fetched), each file once, read by the production OCR",
            "train": "the letters of the other authorities, each file once, read by the "
                     "production OCR",
        },
        # The last three are hand-labelled on the test letters only.
        "fields": ("sender", *letters.GOLD_FIELDS),
        "party_fields": (),
        "group_intervals": True,
    },
}
DEFAULT_MODEL = ROOT / "artifacts" / "models" / "document-classifier" / "1.1.7"


def synthetic_reference(model_dir: Path, label: str) -> dict:
    """The same model's numbers on its synthetic test set (from its package), for
    side-by-side reading."""
    path = model_dir / "evaluation.json"
    if not path.exists():
        return {}
    ev = json.loads(path.read_text())
    per_class = ev["classification"].get("per_class", {}).get(label, {})
    fields = ev["extraction"]["oracle_type"]["per_field"]
    return {
        "class_recall": per_class.get("recall"),
        "fields": {k: v["f1"] for k, v in fields.items()},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", choices=sorted(LOADERS))
    parser.add_argument("--model-dir", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data" / "external")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "docs" / "evaluation")
    parser.add_argument("--split", choices=("test", "train"), default="test")
    args = parser.parse_args(argv)
    if args.split == "train" and args.out_dir.resolve() == (ROOT / "docs" / "evaluation"):
        print("training-split results are for rule development: pass --out-dir outside "
              "docs/evaluation", file=sys.stderr)
        return 2

    cfg = LOADERS[args.source]
    source = cfg["source"]
    if not (args.model_dir / "model.joblib").exists():
        print(f"no model package in {args.model_dir}: train one first (see README)",
              file=sys.stderr)
        return 2

    try:
        split = cfg["load"](args.data_dir, args.split)
        if callable(source):
            source = source(args.data_dir)
    except FileNotFoundError as exc:
        print(exc, file=sys.stderr)
        return 2
    docs = split.test if args.split == "test" else split.train
    description = cfg["description"][args.split]
    meta = json.loads((args.model_dir / "metadata.json").read_text())
    classifier = joblib.load(args.model_dir / "model.joblib")
    results = external_eval.evaluate(docs, classifier, RuleBasedExtractor(),
                                     meta["thresholds"], cfg["fields"], cfg["party_fields"],
                                     cfg.get("group_intervals", False))
    label = docs[0].label
    report = {
        "source": asdict(source),
        "split": {"description": description, "name": args.split, "n": len(docs),
                  "excluded": split.manifest[args.split]["excluded"],
                  "manifest": split.manifest},
        "model": {"name": meta["name"], "version": meta["version"],
                  "dataset_version": meta["dataset_version"],
                  "training_sources": meta.get("training_sources", ["synthetic"]),
                  "extractor_version": EXTRACTOR_VERSION, "thresholds": meta["thresholds"]},
        "label": label,
        "synthetic_reference": synthetic_reference(args.model_dir, label),
        "results": results,
    }
    args.out_dir.mkdir(parents=True, exist_ok=True)
    # Not with_suffix: the version's last number would be taken for one.
    out = args.out_dir / f"external-{source.name}-{meta['version']}"
    Path(f"{out}.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    Path(f"{out}.md").write_text(external_report.render(report))
    print(f"wrote {out}.json and {out}.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
