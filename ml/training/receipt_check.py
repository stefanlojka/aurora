"""Training and measuring the receipt check (`ml/classification/receipt_first.py`).

The check trains on the dataset's documents and on made-up receipts. The classifier behind it
never sees a receipt, so it stays the one it would be without the check. The cut-off was chosen on
development data and is fixed (docs/architecture/receipts.md, step 3).

    python -m ml.training.receipt_check     # training data only: the left-out-layout gate
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import dataclass, replace

from ml.classification.baseline import TextClassifier
from ml.classification.receipt_first import RECEIPT, ReceiptFirst
from ml.datasets import synthetic_receipts
from ml.datasets.build import Dataset, _digest, build
from ml.datasets.synthetic import SyntheticDocument
from ml.training.fitting import fit
from ml.training.left_out_layouts import splits

CUTOFF = 0.95
SIZES = {"train": 250, "validation": 80, "test": 110}
VERSION_MARK = "-receipts-"  # in the dataset version; the registry reads it (app/mlops/gates.py)
FALSE_ALARMS = "receipt_check_test_false_alarms"
RECALL = "receipt_check_test_recall"
LEFT_OUT = "receipt_check_left_out_layouts_false_alarms"


@dataclass
class Receipts:
    train: list[SyntheticDocument]
    validation: list[SyntheticDocument]
    test: list[SyntheticDocument]


def receipts(seed: int = 42, sizes: dict[str, int] = SIZES) -> Receipts:
    """Seeds and ids as in `build`: only the test split holds the held-out layout."""
    made = synthetic_receipts.generate
    return Receipts(made(sizes["train"], seed, allow_holdout=False),
                    made(sizes["validation"], seed + 1, allow_holdout=False, id_offset=100_000),
                    made(sizes["test"], seed + 2, allow_holdout=True, id_offset=200_000))


def described(dataset: Dataset, made: Receipts) -> Dataset:
    """The same documents, with the receipts in the version and the manifest."""
    parts = {name: getattr(made, name) for name in SIZES}
    content = "".join(_digest(docs) for docs in parts.values())
    version = f"{dataset.version}{VERSION_MARK}{hashlib.sha256(content.encode()).hexdigest()[:10]}"
    manifest = {**dataset.manifest, "version": version, "synthetic_version": dataset.version,
                "receipts": {name: {"n": len(docs), "sha256": _digest(docs)}
                             for name, docs in parts.items()}}
    return replace(dataset, version=version, manifest=manifest)


def train_check(train: list, validation: list, made: Receipts, **options) -> TextClassifier:
    return fit([*train, *made.train], [*validation, *made.validation], **options)[0]


def put_first(classifier: TextClassifier, dataset: Dataset, made: Receipts, **options) -> ReceiptFirst:
    check = train_check(dataset.train, dataset.validation, made, **options)
    return ReceiptFirst(classifier, check, CUTOFF)


def _called(model: ReceiptFirst, docs: list) -> int:
    return int((model.receipt_scores([d.text for d in docs]) >= model.cutoff).sum()) if docs else 0


def measure(model: ReceiptFirst, dataset: Dataset, made: Receipts) -> dict:
    """On the test splits: other documents called a receipt, and receipts recognised."""
    layouts = {}
    for name in sorted({d.template for d in made.test}):
        docs = [d for d in made.test if d.template == name]
        layouts[name] = {"n": len(docs), "recognised": _called(model, docs),
                         "held_out": docs[0].holdout_template}
    recognised = sum(x["recognised"] for x in layouts.values())
    return {"cutoff": model.cutoff,
            "other_documents": len(dataset.test), "false_alarms": _called(model, dataset.test),
            "receipts": len(made.test), "recognised": recognised,
            "recall": round(recognised / len(made.test), 4), "layouts": layouts}


def left_out_layouts(dataset: Dataset, made: Receipts, **options) -> dict:
    """Training data only: each layout of the other types is left out in turn, and the check
    trained without it must not call any of its documents a receipt."""
    layouts = {}
    for label, layout, train, validation, left_out in splits(dataset):
        check = train_check(train, validation, made, **options)
        scores = check.predict_proba([d.text for d in left_out])[:, check.labels.index(RECEIPT)]
        layouts[layout] = {"label": label, "n": len(left_out),
                           "false_alarms": int((scores >= CUTOFF).sum()),
                           "highest_score": round(float(scores.max()), 4)}
    return {"cutoff": CUTOFF, "layouts": layouts,
            "false_alarms": sum(x["false_alarms"] for x in layouts.values())}


def gate_values(measured: dict, left_out: dict) -> dict:
    return {FALSE_ALARMS: measured["false_alarms"], RECALL: measured["recall"],
            LEFT_OUT: left_out["false_alarms"]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=42, help="dataset seed")
    parser.add_argument("--template-set", default="v2")
    args = parser.parse_args(argv)
    result = left_out_layouts(build(seed=args.seed, template_set=args.template_set),
                              receipts(args.seed))
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
