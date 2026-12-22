"""The left-out-sender gate for the letters from Swedish authorities: training data only.

Planned on 2026-12-20 in phase 2 of docs/evaluation/external-letters.md, before any model was
trained on the letters. The left-out-layout gate (`ml/training/left_out_layouts.py`), applied to
senders: the training authorities are divided into `FOLDS` folds with a fixed seed, each fold's
letters are left out of train and validation in turn, the classifier is trained exactly as a
release is (`ml/training/fitting.py`, everything else unchanged), and the left-out letters are
classified at the threshold selected on that model's validation split. A letter from a sender the
model hasn't seen may go to review, but it must not be auto-accepted as another type.

Why: the test letters are from senders in no other split. This asks the same of the training
senders, before any test letter is read.

    python -m ml.training.left_out_senders --external letters

The folds are drawn from every training sender, including those that `combined.py` holds out for
validation, so each training letter is left out exactly once.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter
from pathlib import Path

import numpy as np

from ml.classification.baseline import CALIBRATION_METHODS
from ml.datasets.build import Dataset, build
from ml.datasets.combined import (
    LETTERS,
    TRAINING_SOURCES,
    _load_training_split,
    combine,
    source_of,
)
from ml.datasets.synthetic import TEMPLATE_SETS
from ml.training.fitting import CALIBRATIONS, fit, select_classification_threshold

GATE = "left_out_senders_auto_accepted_wrong"
APPLIES_TO = (LETTERS,)  # must match the gates file's sender_sources
FOLDS = 5
SEED = 46


def folds(dataset: Dataset) -> list[list[str]]:
    """The senders of every training letter, divided into FOLDS folds of nearly equal size."""
    senders = sorted({d.group for d in dataset.train + dataset.validation
                      if source_of(d) in APPLIES_TO})
    if len(senders) < FOLDS:
        raise ValueError(f"{len(senders)} senders can't be divided into {FOLDS} folds")
    random.Random(SEED).shuffle(senders)
    return [sorted(senders[i::FOLDS]) for i in range(FOLDS)]


def run(dataset: Dataset, seed: int = 13, calibrate_on: str = "validation",
        method: str = "sigmoid", letters: list | None = None) -> list[dict]:
    """One model per fold, trained without its senders: its predictions on their letters at the
    threshold selected on its validation split. `letters`: every training letter, when the dataset
    holds only some of each sender's; the left-out senders' letters are taken from them."""
    runs = []
    for fold in folds(dataset):
        left = set(fold)

        def kept(d, left=left):
            return source_of(d) not in APPLIES_TO or d.group not in left

        left_out = [d for d in letters or dataset.train + dataset.validation if not kept(d)]
        validation = [d for d in dataset.validation if kept(d)]
        clf, _, _ = fit([d for d in dataset.train if kept(d)], validation, seed, calibrate_on,
                        method)
        threshold, _, _ = select_classification_threshold(clf, validation)
        proba = clf.predict_proba([d.text for d in left_out])
        runs.append({"senders": len(fold), "labels": [d.label for d in left_out],
                     "pred": [clf.labels[i] for i in proba.argmax(1)],
                     "conf": proba.max(1), "threshold": threshold["threshold"]})
    return runs


def summarize(runs: list[dict]) -> dict:
    """The gate, as counts per fold; no sender is named."""
    out = {}
    for i, r in enumerate(runs, 1):
        wrong = np.array([p != t for p, t in zip(r["pred"], r["labels"], strict=True)])
        accepted = r["conf"] >= r["threshold"]
        out[str(i)] = {
            "senders": r["senders"], "n": len(r["pred"]),
            "threshold": round(float(r["threshold"]), 4), "correct": int((~wrong).sum()),
            "predicted": dict(sorted(Counter(r["pred"]).items())),
            "auto_accepted": int(accepted.sum()),
            "auto_accepted_wrong": int((accepted & wrong).sum()),
            "median_confidence": round(float(np.median(r["conf"])), 4),
        }
    return {"threshold_policy": "validation", "fold_seed": SEED, "folds": out,
            "auto_accepted_wrong": sum(x["auto_accepted_wrong"] for x in out.values())}


def evaluate(dataset: Dataset, seed: int = 13, calibrate_on: str = "validation",
             method: str = "sigmoid", letters: list | None = None) -> dict:
    return {**summarize(run(dataset, seed, calibrate_on, method, letters)),
            "calibrated_on": calibrate_on, "calibration_method": method}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--external", default=LETTERS,
                        help=f"comma-separated, with {LETTERS}: {TRAINING_SOURCES}")
    parser.add_argument("--seed", type=int, default=42, help="dataset seed")
    parser.add_argument("--template-set", choices=list(TEMPLATE_SETS), default="v2")
    parser.add_argument("--data-dir", type=Path, default=Path("data/external"))
    parser.add_argument("--calibrate-on", choices=CALIBRATIONS, default="validation")
    parser.add_argument("--calibration", choices=CALIBRATION_METHODS, default="sigmoid")
    parser.add_argument("--letters-per-sender", type=int, default=None)
    args = parser.parse_args(argv)
    external = tuple(s for s in args.external.split(",") if s)
    if not set(external) & set(APPLIES_TO):
        parser.error(f"--external has no letters: {', '.join(APPLIES_TO)}")
    dataset = combine(build(seed=args.seed, template_set=args.template_set), external,
                      args.data_dir, args.seed, args.letters_per_sender)
    result = evaluate(dataset, calibrate_on=args.calibrate_on, method=args.calibration,
                      letters=_load_training_split(LETTERS, args.data_dir)[0])
    print(json.dumps(result, indent=2))
    print(f"{GATE}: {result['auto_accepted_wrong']} "
          f"({'passes' if result['auto_accepted_wrong'] <= 0 else 'fails'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
