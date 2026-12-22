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
    python -m ml.training.left_out_layouts --external ... --threshold-on left-out-layouts

The same runs serve the threshold policy "left-out-layouts" (an option added after 1.4.0, used
by no released model): the threshold is selected on validation plus every layout's
out-of-layout predictions, so it reflects how sure the model is of a layout it hasn't seen. The
gate then gives each left-out layout the threshold selected without its own documents.
`--template-set`, `--calibrate-on` and `--calibration` reproduce the other configurations
measured after 1.4.0; none passed (docs/evaluation/README.md).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

from ml.classification.baseline import CALIBRATION_METHODS
from ml.datasets.build import Dataset, build
from ml.datasets.combined import SYNTHETIC, TRAINING_SOURCES, combine, source_of
from ml.datasets.synthetic import TEMPLATE_SETS
from ml.evaluation import metrics as M
from ml.training.fitting import (
    CALIBRATIONS,
    CLASSIFICATION_TARGET_ACCURACY,
    fit,
    select_classification_threshold,
)

GATE = "left_out_layouts_auto_accepted_wrong"


def training_layouts(dataset: Dataset) -> list[tuple[str, str]]:
    """(label, layout) of every synthetic training layout; feedback documents aren't one."""
    return sorted({(d.label, d.template) for d in dataset.train
                   if source_of(d) == SYNTHETIC and d.template != "feedback"})


def splits(dataset: Dataset):
    """(label, layout, train, validation, left-out documents) for each training layout."""
    for label, layout in training_layouts(dataset):
        def kept(d, layout=layout):
            return source_of(d) != SYNTHETIC or d.template != layout

        yield (label, layout, [d for d in dataset.train if kept(d)],
               [d for d in dataset.validation if kept(d)],
               [d for d in dataset.train + dataset.validation if not kept(d)])


THRESHOLD_POLICIES = ("validation", "left-out-layouts")


def run(dataset: Dataset, seed: int = 13, calibrate_on: str = "validation",
        method: str = "sigmoid", fitter=None) -> list[dict]:
    """One model per training layout, trained without it: its predictions on the left-out
    documents, and on its own validation split (for threshold selection). `fitter`: another
    classifier with `fit`'s signature (the transformer comparison)."""
    runs = []
    for label, layout, train, validation, left_out in splits(dataset):
        clf, _, _ = (fitter or fit)(train, validation, seed, calibrate_on, method)
        _, val_conf, val_correct = select_classification_threshold(clf, validation)
        proba = clf.predict_proba([d.text for d in left_out])
        pred = [clf.labels[i] for i in proba.argmax(1)]
        runs.append({"layout": layout, "label": label, "pred": pred, "conf": proba.max(1),
                     "correct": np.array([p == label for p in pred], dtype=float),
                     "val_conf": val_conf, "val_correct": val_correct})
    return runs


def out_of_layout_evidence(runs: list[dict], except_layout: str | None = None):
    """(confidence, correct) of every left-out layout's documents, each from the model that
    didn't see it: how a model does on a layout it hasn't seen."""
    chosen = [r for r in runs if r["layout"] != except_layout]
    if not chosen:
        return np.array([]), np.array([])
    return (np.concatenate([r["conf"] for r in chosen]),
            np.concatenate([r["correct"] for r in chosen]))


def threshold(val_conf, val_correct, policy: str, evidence=None) -> dict:
    """The classification threshold under a selection policy: on the validation split only
    (released models), or on validation plus out-of-layout predictions (an option added after
    1.4.0, used by no released model)."""
    if policy not in THRESHOLD_POLICIES:
        raise ValueError(f"unknown threshold policy {policy}")
    if policy == "left-out-layouts" and evidence is not None:
        val_conf = np.concatenate([val_conf, evidence[0]])
        val_correct = np.concatenate([val_correct, evidence[1]])
    return M.select_threshold(val_conf, val_correct, CLASSIFICATION_TARGET_ACCURACY)


def summarize(runs: list[dict], policy: str = "validation") -> dict:
    """The gate: each left-out layout at the threshold its model would have had under
    `policy`. Under "left-out-layouts" that threshold uses the other layouts' out-of-layout
    predictions, never the layout's own."""
    layouts = {}
    for r in runs:
        t = threshold(r["val_conf"], r["val_correct"], policy,
                      out_of_layout_evidence(runs, r["layout"]))["threshold"]
        wrong = r["correct"] == 0
        accepted = r["conf"] >= t
        layouts[r["layout"]] = {
            "label": r["label"], "n": len(r["pred"]), "threshold": round(float(t), 4),
            "correct": int((~wrong).sum()), "predicted": dict(sorted(Counter(r["pred"]).items())),
            "auto_accepted": int(accepted.sum()),
            "auto_accepted_wrong": int((accepted & wrong).sum()),
            "median_confidence": round(float(np.median(r["conf"])), 4),
        }
    return {"threshold_policy": policy, "layouts": layouts,
            "auto_accepted_wrong": sum(x["auto_accepted_wrong"] for x in layouts.values())}


def evaluate(dataset: Dataset, seed: int = 13, policy: str = "validation",
             calibrate_on: str = "validation", method: str = "sigmoid") -> dict:
    return {**summarize(run(dataset, seed, calibrate_on, method), policy),
            "calibrated_on": calibrate_on, "calibration_method": method}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--external", default="", help=f"comma-separated: {TRAINING_SOURCES}")
    parser.add_argument("--letters-per-sender", type=int, default=None)
    parser.add_argument("--seed", type=int, default=42, help="dataset seed")
    parser.add_argument("--template-set", choices=list(TEMPLATE_SETS), default="v2")
    parser.add_argument("--data-dir", type=Path, default=Path("data/external"))
    parser.add_argument("--threshold-on", choices=THRESHOLD_POLICIES, default="validation")
    parser.add_argument("--calibrate-on", choices=CALIBRATIONS, default="validation")
    parser.add_argument("--calibration", choices=CALIBRATION_METHODS, default="sigmoid")
    args = parser.parse_args(argv)
    dataset = build(seed=args.seed, template_set=args.template_set)
    external = tuple(s for s in args.external.split(",") if s)
    if external:
        dataset = combine(dataset, external, args.data_dir, args.seed, args.letters_per_sender)
    result = evaluate(dataset, policy=args.threshold_on, calibrate_on=args.calibrate_on,
                      method=args.calibration)
    print(json.dumps(result, indent=2))
    print(f"{GATE}: {result['auto_accepted_wrong']} "
          f"({'passes' if result['auto_accepted_wrong'] <= 0 else 'fails'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
