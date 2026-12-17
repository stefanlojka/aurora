"""Evaluation metrics for classification, calibration, routing and extraction."""

from __future__ import annotations

import itertools
import statistics
import time
from collections import defaultdict
from collections.abc import Callable, Sequence

import numpy as np
from sklearn.metrics import confusion_matrix, precision_recall_fscore_support


def classification_metrics(y_true: Sequence[str], y_pred: Sequence[str], labels: list[str]) -> dict:
    if not len(y_true):
        raise ValueError("no documents to evaluate")
    p, r, f, s = precision_recall_fscore_support(y_true, y_pred, labels=labels, zero_division=0)
    mp, mr, mf, _ = precision_recall_fscore_support(
        y_true, y_pred, labels=labels, average="macro", zero_division=0
    )
    cm = confusion_matrix(y_true, y_pred, labels=labels)
    accuracy = float(np.mean(np.array(y_true) == np.array(y_pred)))
    return {
        "accuracy": round(accuracy, 4),
        "macro_precision": round(float(mp), 4),
        "macro_recall": round(float(mr), 4),
        "macro_f1": round(float(mf), 4),
        "per_class": {
            label: {"precision": round(float(p[i]), 4), "recall": round(float(r[i]), 4),
                    "f1": round(float(f[i]), 4), "support": int(s[i])}
            for i, label in enumerate(labels)
        },
        "confusion_matrix": {"labels": labels, "matrix": cm.tolist()},
    }


def expected_calibration_error(confidences: np.ndarray, correct: np.ndarray, bins: int = 10) -> dict:
    if (
        len(confidences) == 0
        or not np.isfinite(confidences).all()
        or bool((confidences < 0).any() or (confidences > 1).any())
    ):
        raise ValueError("calibration needs at least one confidence in [0, 1]")
    edges = np.linspace(0, 1, bins + 1)
    ece, over, table = 0.0, 0.0, []
    for lo, hi in itertools.pairwise(edges):
        mask = ((confidences > lo) | (lo == 0)) & (confidences <= hi)
        n = int(mask.sum())
        if n == 0:
            continue
        acc, conf = float(correct[mask].mean()), float(confidences[mask].mean())
        ece += (n / len(confidences)) * abs(acc - conf)
        over += (n / len(confidences)) * max(0.0, conf - acc)
        table.append({"bin": f"{'[' if lo == 0 else '('}{lo:.1f}, {hi:.1f}]", "count": n,
                      "accuracy": round(acc, 4), "mean_confidence": round(conf, 4)})
    # Overconfidence error: the part of ECE where confidence exceeds accuracy.
    # For routing this is the dangerous direction (errors bypass review).
    return {"ece": round(float(ece), 4), "overconfidence_error": round(float(over), 4),
            "bins": table, "brier": None}


def multiclass_brier(proba: np.ndarray, y_true: Sequence[str], labels: list[str]) -> float:
    if not len(y_true):
        raise ValueError("no documents to evaluate")
    onehot = np.zeros_like(proba)
    index = {label: i for i, label in enumerate(labels)}
    for row, label in enumerate(y_true):
        onehot[row, index[label]] = 1
    return round(float(np.mean(np.sum((proba - onehot) ** 2, axis=1))), 4)


def coverage_curve(confidences: np.ndarray, correct: np.ndarray,
                   thresholds: Sequence[float] | None = None) -> list[dict]:
    thresholds = thresholds or [round(t, 2) for t in np.arange(0.30, 1.0, 0.05)] + [0.97, 0.99]
    out = []
    for t in sorted(set(thresholds)):
        accepted = confidences >= t
        n = int(accepted.sum())
        out.append({
            "threshold": t,
            "coverage": round(n / len(confidences), 4),
            "accepted_accuracy": round(float(correct[accepted].mean()), 4) if n else None,
            "accepted": n,
        })
    return out


def select_threshold(confidences: np.ndarray, correct: np.ndarray, target: float,
                     default: float = 1.01) -> dict:
    """Lowest threshold whose accepted predictions reach `target` accuracy.

    Chosen on the validation split, then reported on the test split. Evaluates exact sorted
    unique confidences so high-confidence values in (0.9995, 1.0) are not rounded to 1.0,
    and fails closed (`default=1.01`, sending everything to review) when no cutoff qualifies.
    """
    candidates = np.unique(confidences)
    for t in sorted(candidates):
        accepted = confidences >= t
        if accepted.sum() >= 20 and correct[accepted].mean() >= target:
            rounded = round(float(t), 3)
            rounded_accepted = confidences >= rounded
            chosen = (
                rounded
                if rounded_accepted.sum() >= 20 and correct[rounded_accepted].mean() >= target
                else round(float(t), 6)
            )
            final_accepted = confidences >= chosen
            return {"threshold": float(chosen), "target_accuracy": target,
                    "validation_coverage": round(float(final_accepted.mean()), 4), "fallback": False}
    return {"threshold": default, "target_accuracy": target, "validation_coverage": None,
            "fallback": True}


def extraction_metrics(records: list[tuple[str, str | None, str | None, float | None]]) -> dict:
    """records: (field, truth, predicted, confidence). Exact match on normalized values."""
    per = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0, "exact": 0, "n": 0})
    for name, truth, pred, _conf in records:
        s = per[name]
        s["n"] += 1
        if truth is not None and pred is not None and _eq(truth, pred):
            s["tp"] += 1
            s["exact"] += 1
        else:
            if pred is not None:
                s["fp"] += 1
            if truth is not None:
                s["fn"] += 1
            if truth is None and pred is None:
                s["exact"] += 1

    def prf(s: dict) -> dict:
        prec = s["tp"] / (s["tp"] + s["fp"]) if s["tp"] + s["fp"] else 0.0
        rec = s["tp"] / (s["tp"] + s["fn"]) if s["tp"] + s["fn"] else 0.0
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
        return {"precision": round(prec, 4), "recall": round(rec, 4), "f1": round(f1, 4),
                "exact_match": round(s["exact"] / s["n"], 4) if s["n"] else 0.0, "support": s["n"]}

    total = {"tp": 0, "fp": 0, "fn": 0, "exact": 0, "n": 0}
    for s in per.values():
        for k in total:
            total[k] += s[k]
    return {"micro": prf(total), "per_field": {k: prf(v) for k, v in sorted(per.items())}}


def _eq(a: str, b: str) -> bool:
    return a.strip().casefold() == b.strip().casefold()


def latency(fn: Callable[[], object], repeats: int = 200, warmup: int = 10) -> dict:
    for _ in range(warmup):
        fn()
    samples = []
    for _ in range(repeats):
        t = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - t) * 1000)
    samples.sort()
    return {
        "repeats": repeats,
        "p50_ms": round(statistics.median(samples), 3),
        "p95_ms": round(samples[int(0.95 * len(samples)) - 1], 3),
        "mean_ms": round(statistics.fmean(samples), 3),
        "throughput_per_s": round(1000 / statistics.fmean(samples), 1),
    }


def bootstrap_ci(errors: np.ndarray, lengths: np.ndarray, *, n: int = 2000, seed: int = 0
                 ) -> tuple[float, float]:
    """95% interval of sum(errors) / sum(lengths), resampling whole documents."""
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(errors), (n, len(errors)))
    ratio = errors[idx].sum(axis=1) / np.maximum(lengths[idx].sum(axis=1), 1)
    lo, hi = np.percentile(ratio, [2.5, 97.5])
    return float(lo), float(hi)
