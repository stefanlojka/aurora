"""The left-out-layout gate: training data only, no test split.

Each synthetic training layout is left out in turn: its documents are removed from train and
validation, the classifier is trained exactly as a release is (`ml/training/fitting.py`,
third-party training data unchanged), and the left-out documents are classified at the
threshold selected on that validation split. A layout the model hasn't seen may go to review,
but a wrong type must not be auto-accepted.

Why: validation contains only layouts the model trained on, so it can't show how sure the
model is of a layout it hasn't seen, and the threshold is selected there. With 1.4.0's
training data, leaving out the synthetic application layout for health-related services
made the model call all 176 such applications medical certificates, 174 of them above its
threshold; with CUAD and FATURA alone, or the forms alone, it sent them all to review
(docs/evaluation/README.md).

    python -m ml.training.left_out_layouts --external cuad,fatura   # a training configuration
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

from ml.datasets.build import Dataset, build
from ml.datasets.combined import EXTERNAL_SOURCES, SYNTHETIC, combine, source_of
from ml.training.fitting import fit, select_classification_threshold

GATE = "left_out_layouts_auto_accepted_wrong"


def training_layouts(dataset: Dataset) -> list[tuple[str, str]]:
    """(label, layout) of every synthetic training layout; feedback documents aren't one."""
    return sorted({(d.label, d.template) for d in dataset.train
                   if source_of(d) == SYNTHETIC and d.template != "feedback"})


def evaluate(dataset: Dataset, seed: int = 13) -> dict:
    layouts = {}
    for label, layout in training_layouts(dataset):
        def kept(d, layout=layout):
            return source_of(d) != SYNTHETIC or d.template != layout

        left_out = [d for d in dataset.train + dataset.validation if not kept(d)]
        validation = [d for d in dataset.validation if kept(d)]
        clf, _, _ = fit([d for d in dataset.train if kept(d)], validation, seed)
        threshold = select_classification_threshold(clf, validation)[0]["threshold"]
        proba = clf.predict_proba([d.text for d in left_out])
        pred = [clf.labels[i] for i in proba.argmax(1)]
        conf = proba.max(1)
        wrong = np.array([p != label for p in pred])
        accepted = conf >= threshold
        layouts[layout] = {
            "label": label, "n": len(left_out), "threshold": round(float(threshold), 4),
            "correct": int((~wrong).sum()), "predicted": dict(sorted(Counter(pred).items())),
            "auto_accepted": int(accepted.sum()),
            "auto_accepted_wrong": int((accepted & wrong).sum()),
            "median_confidence": round(float(np.median(conf)), 4),
        }
    return {"layouts": layouts,
            "auto_accepted_wrong": sum(x["auto_accepted_wrong"] for x in layouts.values())}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--external", default="", help=f"comma-separated: {EXTERNAL_SOURCES}")
    parser.add_argument("--seed", type=int, default=42, help="dataset seed")
    parser.add_argument("--template-set", choices=["v1", "v2"], default="v2")
    parser.add_argument("--data-dir", type=Path, default=Path("data/external"))
    args = parser.parse_args(argv)
    dataset = build(seed=args.seed, template_set=args.template_set)
    external = tuple(s for s in args.external.split(",") if s)
    if external:
        dataset = combine(dataset, external, args.data_dir, args.seed)
    result = evaluate(dataset)
    print(json.dumps(result, indent=2))
    print(f"{GATE}: {result['auto_accepted_wrong']} "
          f"({'passes' if result['auto_accepted_wrong'] <= 0 else 'fails'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
