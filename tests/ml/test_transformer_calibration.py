"""The calibration follow-up's routing logic, on made-up logits (no torch, no download)."""

import numpy as np

from ml.training import transformer_calibration as C


def _logits(margins, predicted):
    z = np.zeros((len(margins), 3))
    z[np.arange(len(margins)), predicted] = margins
    return z


def _run(layout, out_margins, out_correct, val_margin=4.0):
    n = len(out_margins)
    return {"layout": layout, "label": "a", "labels": np.array(["a", "b", "c"]),
            "val_logits": _logits(np.linspace(val_margin - 1, val_margin, 40), [0] * 40), "val_y": np.zeros(40, dtype=int),
            "out_logits": _logits(out_margins, [0 if ok else 1 for ok in out_correct]),
            "out_y": np.zeros(n, dtype=int)}


def test_errors_in_the_evidence_keep_the_temperature_from_collapsing():
    runs = [_run("x", [1.0] * 30, [True] * 30), _run("y", [2.0] * 30, [False] * 30)]
    temperature, threshold = C.decide(runs, 0, "evidence")
    assert temperature > 0.5
    # y's errors are less sure than validation: the threshold lies above them.
    assert threshold > C.scored(runs[1]["out_logits"], runs[1]["out_y"], temperature)[0].max()


def test_a_layouts_own_documents_never_set_its_threshold():
    clean = [_run("x", [1.0] * 30, [True] * 30), _run("y", [2.0] * 30, [False] * 30)]
    changed = [_run("x", [9.0] * 30, [False] * 30), clean[1]]
    for variant in C.VARIANTS:
        assert C.decide(clean, 0, variant) == C.decide(changed, 0, variant)


def test_nothing_is_accepted_when_no_threshold_meets_the_target():
    conf, correct = np.full(50, 0.99), np.array([0.0] * 25 + [1.0] * 25)
    assert C.threshold(conf, correct, 0.99) == float("inf")
    r = C.row(conf, correct, conf, float("inf"))
    assert r["auto_accepted_wrong"] == r["auto_accepted_correct"] == 0
    assert r["validation_reviewed"] == 50 and r["threshold"] is None


def test_confident_errors_are_counted():
    runs = [_run("x", [9.0] * 30, [False] * 30), _run("y", [1.0] * 30, [True] * 30)]
    assert C.evaluate(runs, "raw")["auto_accepted_wrong"] == 30


def test_success_needs_no_error_and_less_review_than_the_baseline():
    base = {"validation_review_rate": 0.3}
    assert C.success({"auto_accepted_wrong": 0, "validation_review_rate": 0.1}, base)["met"]
    assert not C.success({"auto_accepted_wrong": 1, "validation_review_rate": 0.1}, base)["met"]
    assert not C.success({"auto_accepted_wrong": 0, "validation_review_rate": 1.0}, base)["met"]


def test_hindsight_counts_correct_documents_above_the_surest_error():
    assert C.best_with_hindsight(np.array([0.9, 0.8, 0.7, 0.95]), np.array([1, 0, 1, 1])) == 2
    assert C.best_with_hindsight(np.array([0.9, 0.8]), np.array([1, 1])) == 2
