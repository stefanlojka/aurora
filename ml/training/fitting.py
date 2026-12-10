"""Fitting the classifier and selecting its threshold: shared by training and by the
left-out-layout gate, so that the gate trains exactly as a release does."""

from __future__ import annotations

import numpy as np

from ml.classification.baseline import WORD_NGRAMS, TextClassifier
from ml.classification.vocabulary import excluded_terms
from ml.datasets.combined import SYNTHETIC, source_of
from ml.evaluation import metrics as M

CLASSIFICATION_TARGET_ACCURACY = 0.99
# Which validation documents the probabilities are calibrated on: all of them (every released
# model), or the synthetic ones only (added after 1.4.0, used by no released model); the
# threshold is still selected on all of them.
# 1.4.0's calibration learned from 40 fills of a single medical form, its only third-party
# medical certificates in validation, that a middling score means a sure medical certificate
# (docs/evaluation/README.md).
CALIBRATIONS = ("validation", "synthetic")


def fit(train: list, validation: list, seed: int = 13, calibrate_on: str = "validation",
        method: str = "sigmoid"):
    """(classifier, uncalibrated model, excluded terms or None): trained on `train`,
    calibrated on `validation` or on its synthetic documents, by `method`
    (`baseline.CALIBRATION_METHODS`). Name-like third-party terms are kept out of the vocabulary
    (ADR 0011)."""
    third_party = [d.text for d in train if source_of(d) != SYNTHETIC]
    exclude = excluded_terms(third_party, [d.text for d in train if source_of(d) == SYNTHETIC],
                             WORD_NGRAMS) if third_party else None
    if calibrate_on not in CALIBRATIONS:
        raise ValueError(f"unknown calibration set {calibrate_on}")
    calibration = (validation if calibrate_on == "validation"
                   else [d for d in validation if source_of(d) == SYNTHETIC])
    clf, raw = TextClassifier.train(
        [d.text for d in train], [d.label for d in train], [d.text for d in calibration],
        [d.label for d in calibration], seed=seed, exclude_terms=exclude, method=method,
    )
    return clf, raw, exclude


def select_classification_threshold(clf, validation: list) -> tuple[dict, np.ndarray, np.ndarray]:
    """(threshold selection, confidence, correct) on the validation split."""
    proba = clf.predict_proba([d.text for d in validation])
    pred = [clf.labels[i] for i in proba.argmax(1)]
    conf = proba.max(1)
    correct = np.array([p == d.label for p, d in zip(pred, validation, strict=True)], dtype=float)
    return M.select_threshold(conf, correct, CLASSIFICATION_TARGET_ACCURACY), conf, correct
