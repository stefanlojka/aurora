"""The left-out-family gate: training data only, no test split.

Pre-registered for 1.5.0 on 2026-12-10 (docs/evaluation/README.md). The left-out-layout gate
(`ml/training/left_out_layouts.py`), applied to the filled US federal forms: each training
family of each form set in the training data is left out in turn, the classifier is trained
exactly as a release is (`ml/training/fitting.py`, everything else unchanged), and the
left-out family's documents are classified at the threshold selected on that model's
validation split. A family the model hasn't seen may go to review, but a wrong type must
not be auto-accepted.

Why: the test splits hold out whole form families, and a model can be sure of a family it
hasn't seen for the wrong reason (1.3.0 called every held-out application a medical
certificate). This asks the same of the training families, before any test split is read.

    python -m ml.training.left_out_families --external cuad,fatura,us-medical-forms,us-application-forms

The threshold is selected on validation only, as the released models' is. Leaving out a family
removes it from train; with the forms' own validation families (`combined.py`), validation
holds no training family.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

from ml.classification.baseline import CALIBRATION_METHODS
from ml.datasets import forms
from ml.datasets.build import Dataset, build
from ml.datasets.combined import EXTERNAL_SOURCES, combine, source_of
from ml.datasets.synthetic import TEMPLATE_SETS
from ml.training.fitting import CALIBRATIONS, fit, select_classification_threshold

GATE = "left_out_families_auto_accepted_wrong"


def training_families(dataset: Dataset) -> list[tuple[str, str, str]]:
    """(form set, label, family) of every form family in train. A family's documents carry
    it as their group when the set is divided by family (`combined.form_grouping`)."""
    return sorted({(source_of(d), d.label, d.group) for d in dataset.train
                   if source_of(d) in forms.FORM_SETS})


def run(dataset: Dataset, seed: int = 13, calibrate_on: str = "validation",
        method: str = "sigmoid") -> list[dict]:
    """One model per training family, trained without it: its predictions on the left-out
    documents at the threshold selected on its validation split."""
    runs = []
    for source, label, family in training_families(dataset):
        def kept(d, source=source, family=family):
            return source_of(d) != source or d.group != family

        left_out = [d for d in dataset.train + dataset.validation if not kept(d)]
        validation = [d for d in dataset.validation if kept(d)]
        clf, _, _ = fit([d for d in dataset.train if kept(d)], validation, seed, calibrate_on,
                       method)
        threshold, _, _ = select_classification_threshold(clf, validation)
        proba = clf.predict_proba([d.text for d in left_out])
        pred = [clf.labels[i] for i in proba.argmax(1)]
        runs.append({"source": source, "family": family, "label": label, "pred": pred,
                     "conf": proba.max(1), "threshold": threshold["threshold"],
                     "forms": sorted({d.doc_id.rsplit("-", 1)[0].removeprefix(f"{source}-")
                                      for d in left_out})})
    return runs


def summarize(runs: list[dict]) -> dict:
    families = {}
    for r in runs:
        wrong = np.array([p != r["label"] for p in r["pred"]])
        accepted = r["conf"] >= r["threshold"]
        families[f"{r['source']}: {r['family']}"] = {
            "label": r["label"], "forms": r["forms"], "n": len(r["pred"]),
            "threshold": round(float(r["threshold"]), 4), "correct": int((~wrong).sum()),
            "predicted": dict(sorted(Counter(r["pred"]).items())),
            "auto_accepted": int(accepted.sum()),
            "auto_accepted_wrong": int((accepted & wrong).sum()),
            "median_confidence": round(float(np.median(r["conf"])), 4),
        }
    return {"threshold_policy": "validation", "families": families,
            "auto_accepted_wrong": sum(x["auto_accepted_wrong"] for x in families.values())}


def evaluate(dataset: Dataset, seed: int = 13, calibrate_on: str = "validation",
             method: str = "sigmoid") -> dict:
    return {**summarize(run(dataset, seed, calibrate_on, method)),
            "calibrated_on": calibrate_on, "calibration_method": method}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--external", required=True,
                        help=f"comma-separated, with at least one form set: {EXTERNAL_SOURCES}")
    parser.add_argument("--seed", type=int, default=42, help="dataset seed")
    parser.add_argument("--template-set", choices=list(TEMPLATE_SETS), default="v2")
    parser.add_argument("--data-dir", type=Path, default=Path("data/external"))
    parser.add_argument("--calibrate-on", choices=CALIBRATIONS, default="validation")
    parser.add_argument("--calibration", choices=CALIBRATION_METHODS, default="sigmoid")
    args = parser.parse_args(argv)
    external = tuple(s for s in args.external.split(",") if s)
    if not set(external) & set(forms.FORM_SETS):
        parser.error(f"no form set in --external: {', '.join(forms.FORM_SETS)}")
    dataset = combine(build(seed=args.seed, template_set=args.template_set), external,
                      args.data_dir, args.seed)
    result = evaluate(dataset, calibrate_on=args.calibrate_on, method=args.calibration)
    print(json.dumps(result, indent=2))
    print(f"{GATE}: {result['auto_accepted_wrong']} "
          f"({'passes' if result['auto_accepted_wrong'] <= 0 else 'fails'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
