"""The left-out Swedish layout gate: training data only.

Planned on 2026-12-22 in phase 3 of docs/evaluation/external-letters.md, after model 1.6.0 took
every Swedish document for a letter. Each layout of the synthetic Swedish documents
(`ml/datasets/swedish_synthetic.py`) is left out of train and validation in turn, the classifier
is trained exactly as a release is (`ml/training/fitting.py`, everything else unchanged), and the
left-out documents are classified at the threshold selected on that model's validation split.
They may go to review, but must not be auto-accepted as a wrong type. This shows a language
shortcut before any probe or test split is read.

    python -m ml.training.left_out_swedish --external letters,swedish-synthetic
    python -m ml.training.left_out_swedish --types   # all Swedish documents of a type left out

`--types` is reported only and has no gate: it shows what happens to a kind of Swedish document
that the training lacks altogether.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Callable
from pathlib import Path

import numpy as np

from ml.classification.baseline import CALIBRATION_METHODS
from ml.datasets.build import Dataset, build
from ml.datasets.combined import LETTERS, SWEDISH, TRAINING_SOURCES, combine, source_of
from ml.datasets.synthetic import TEMPLATE_SETS
from ml.training.fitting import CALIBRATIONS, fit, select_classification_threshold

GATE = "left_out_swedish_layouts_auto_accepted_wrong"
APPLIES_TO = (SWEDISH,)  # must match the gates file's swedish_layout_sources


def _layout(d) -> str:
    return d.group


def _type(d) -> str:
    return d.label


def run(dataset: Dataset, seed: int = 13, calibrate_on: str = "validation",
        method: str = "sigmoid", by: Callable = _layout) -> list[dict]:
    """One model per Swedish layout (or type), trained without it: its predictions on the
    left-out documents at the threshold selected on its validation split."""
    names = sorted({by(d) for d in dataset.train + dataset.validation if source_of(d) == SWEDISH})
    runs = []
    for name in names:
        def kept(d, name=name):
            return source_of(d) != SWEDISH or by(d) != name

        left_out = [d for d in dataset.train + dataset.validation if not kept(d)]
        validation = [d for d in dataset.validation if kept(d)]
        clf, _, _ = fit([d for d in dataset.train if kept(d)], validation, seed, calibrate_on,
                        method)
        threshold, _, _ = select_classification_threshold(clf, validation)
        proba = clf.predict_proba([d.text for d in left_out])
        runs.append({"name": name, "label": left_out[0].label, "conf": proba.max(1),
                     "pred": [clf.labels[i] for i in proba.argmax(1)],
                     "threshold": threshold["threshold"]})
    return runs


def summarize(runs: list[dict]) -> dict:
    layouts = {}
    for r in runs:
        wrong = np.array([p != r["label"] for p in r["pred"]])
        accepted = r["conf"] >= r["threshold"]
        layouts[r["name"]] = {
            "label": r["label"], "n": len(r["pred"]), "threshold": round(float(r["threshold"]), 4),
            "correct": int((~wrong).sum()), "predicted": dict(sorted(Counter(r["pred"]).items())),
            "auto_accepted": int(accepted.sum()),
            "auto_accepted_wrong": int((accepted & wrong).sum()),
            "median_confidence": round(float(np.median(r["conf"])), 4),
        }
    return {"threshold_policy": "validation", "layouts": layouts,
            "auto_accepted_wrong": sum(x["auto_accepted_wrong"] for x in layouts.values())}


def evaluate(dataset: Dataset, seed: int = 13, calibrate_on: str = "validation",
             method: str = "sigmoid") -> dict:
    return {**summarize(run(dataset, seed, calibrate_on, method)),
            "calibrated_on": calibrate_on, "calibration_method": method}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--external", default=f"{LETTERS},{SWEDISH}",
                        help=f"comma-separated, with {SWEDISH}: {TRAINING_SOURCES}")
    parser.add_argument("--letters-per-sender", type=int, default=None)
    parser.add_argument("--types", action="store_true",
                        help="leave out all Swedish documents of each type instead (no gate)")
    parser.add_argument("--seed", type=int, default=42, help="dataset seed")
    parser.add_argument("--template-set", choices=list(TEMPLATE_SETS), default="v2")
    parser.add_argument("--data-dir", type=Path, default=Path("data/external"))
    parser.add_argument("--calibrate-on", choices=CALIBRATIONS, default="validation")
    parser.add_argument("--calibration", choices=CALIBRATION_METHODS, default="sigmoid")
    args = parser.parse_args(argv)
    external = tuple(s for s in args.external.split(",") if s)
    if SWEDISH not in external:
        parser.error(f"--external has no {SWEDISH}")
    dataset = combine(build(seed=args.seed, template_set=args.template_set), external,
                      args.data_dir, args.seed, args.letters_per_sender)
    result = summarize(run(dataset, 13, args.calibrate_on, args.calibration,
                           _type if args.types else _layout))
    print(json.dumps(result, indent=2, ensure_ascii=False))
    wrong = result["auto_accepted_wrong"]
    print(f"left-out types, wrong type auto-accepted: {wrong} (no gate)" if args.types
          else f"{GATE}: {wrong} ({'passes' if wrong <= 0 else 'fails'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
