import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from ml.classification.baseline import TemperatureScaled, TextClassifier
from ml.datasets.build import build
from ml.evaluation.metrics import expected_calibration_error, select_threshold
from ml.training import train_classifier
from ml.training.train_classifier import review_by_layout


def test_dataset_is_deterministic_and_leak_free():
    a = build(seed=5, n_train=120, n_val=40, n_test=60)
    b = build(seed=5, n_train=120, n_val=40, n_test=60)
    assert a.version == b.version
    train_texts = {d.text for d in a.train}
    assert not train_texts & {d.text for d in a.test}
    assert not any(d.holdout_template for d in a.train + a.validation)
    assert any(d.holdout_template for d in a.test)


def test_test_split_is_identical_across_template_sets():
    v1 = build(seed=5, n_train=60, n_val=20, n_test=60, template_set="v1")
    v2 = build(seed=5, n_train=60, n_val=20, n_test=60, template_set="v2")
    v3 = build(seed=5, n_train=60, n_val=20, n_test=60, template_set="v3")
    assert [d.text for d in v1.test] == [d.text for d in v2.test] == [d.text for d in v3.test]
    assert len({v1.version, v2.version, v3.version}) == 3


def test_adding_a_template_set_leaves_the_earlier_sets_unchanged():
    # The documented evaluation evidence of 1.1.1, 1.1.2 and 1.1.3 was built from this dataset version.
    assert build(seed=42, template_set="v2").version == "synthetic-1.1.0-s42-ac3c4a39eb"


def test_v3_layouts_train_only_and_give_their_types_fields():
    import random

    from ml.datasets.synthetic import ADDED_IN, TEMPLATES, Values

    v3 = build(seed=7, n_train=1500, n_val=200, n_test=300, template_set="v3")
    added = {name for name, s in ADDED_IN.items() if s == "v3"}
    assert added <= {d.template for d in v3.train}
    assert not added & {d.template for d in v3.test}
    for layouts in TEMPLATES.values():
        known = set().union(*(fn(Values(random.Random(1)))[1] for name, fn, _ in layouts
                              if name not in added))
        for name, fn, holdout in layouts:
            if name in added:
                assert not holdout
                fields = fn(Values(random.Random(2)))[1]
                assert fields and set(fields) <= known, (name, set(fields) - known)


def test_ece_and_overconfidence():
    conf = np.array([0.95] * 100)
    correct = np.array([1] * 80 + [0] * 20)
    cal = expected_calibration_error(conf, correct)
    assert abs(cal["ece"] - 0.15) < 1e-6
    assert abs(cal["overconfidence_error"] - 0.15) < 1e-6
    under = expected_calibration_error(np.array([0.6] * 100), np.array([1] * 100))
    assert under["overconfidence_error"] == 0 and under["ece"] > 0.3


def test_threshold_selection_meets_target_on_given_data():
    rng = np.random.default_rng(0)
    conf = rng.uniform(0.3, 1.0, 2000)
    correct = (rng.uniform(0, 1, 2000) < conf).astype(int)
    result = select_threshold(conf, correct, target=0.95)
    accepted = conf >= result["threshold"]
    assert correct[accepted].mean() >= 0.95


def test_threshold_selection_handles_high_precision_and_fails_closed():
    # High-confidence values in (0.9995, 1.0) must not round to 1.0 and fall back to 0.95.
    conf = np.array([0.96] * 50 + [0.9994] + [0.9997] * 50)
    correct = np.array([0] * 50 + [0] + [1] * 50)
    result = select_threshold(conf, correct, target=0.99)
    assert result["fallback"] is False
    assert 0.9994 < result["threshold"] <= 0.9997

    # When no threshold reaches target, fail closed (> 1.0) so nothing is auto-accepted.
    impossible = select_threshold(np.array([0.99] * 30), np.array([0] * 30), target=0.99)
    assert impossible["fallback"] is True and impossible["threshold"] > 1.0


def test_word_vocabulary_works_across_calibration_modes():
    texts = ["invoice total amount due payment"] * 10 + ["contract agreement parties clause"] * 10
    labels = ["invoice"] * 10 + ["contract"] * 10
    cal_sig, raw = TextClassifier.train(texts, labels, texts, labels, calibrate=True, method="sigmoid")
    cal_tmp, _ = TextClassifier.train(texts, labels, texts, labels, calibrate=True, method="temperature")
    assert raw.word_vocabulary() == cal_sig.word_vocabulary() == cal_tmp.word_vocabulary()
    assert "invoice" in raw.word_vocabulary()


def test_the_review_rate_is_reported_for_known_and_unseen_layouts():
    documents = [SimpleNamespace(holdout_template=held_out) for held_out in (False, True, False, True, False)]
    accepted = np.array([True, False, False, False, True])
    assert review_by_layout(documents, accepted) == {
        "known": {"n": 3, "flagged": 1, "review_rate": 0.3333},
        "unseen": {"n": 2, "flagged": 2, "review_rate": 1.0}}
    assert review_by_layout(documents[:1], accepted[:1])["unseen"]["review_rate"] is None


def test_a_confidence_of_zero_counts_in_the_calibration_error():
    out = expected_calibration_error(np.array([0.0, 0.0, 0.9]), np.array([1.0, 1.0, 1.0]))
    assert out["ece"] == pytest.approx(0.7) and sum(b["count"] for b in out["bins"]) == 3
    for bad in ([], [0.5, float("nan")]):
        with pytest.raises(ValueError, match="confidence"):
            expected_calibration_error(np.array(bad), np.ones(len(bad)))


def test_approved_documents_in_validation_do_not_train(tmp_path):
    validation = build(seed=5, n_train=20, n_val=20, n_test=20).validation
    path = tmp_path / "feedback.jsonl"
    path.write_text(json.dumps({"document_id": "d" * 36, "label": validation[0].label,
                                "pages": validation[0].pages}) + "\n")
    ds = build(seed=5, n_train=20, n_val=20, n_test=20, feedback=path)
    assert ds.manifest["feedback"]["rejected"] == {"overlaps_validation_set": 1}


def test_temperature_scaling_with_two_classes():
    texts, labels = ["red apple", "green pear"] * 20, ["a", "b"] * 20
    _, raw = TextClassifier.train(texts, labels, calibrate=False)
    scaled = TemperatureScaled.fit(raw.model, texts, labels)
    proba = scaled.predict_proba(["red apple", "green pear"])
    assert proba.shape == (2, 2) and proba.sum(1) == pytest.approx([1, 1])
    assert list(proba.argmax(1)) == [0, 1]


def test_a_gate_with_an_unknown_comparison_is_refused(tmp_path, monkeypatch):
    gates = tmp_path / "gates.json"
    gates.write_text(json.dumps({"gates": [{"name": "test_ece", "op": "<", "value": 0.1}]}))
    monkeypatch.setattr(train_classifier, "GATES_FILE", gates)
    with pytest.raises(ValueError, match="unknown comparison"):
        train_classifier.check_gates({"test_ece": 0.5})


def test_the_logged_package_has_its_metadata(tmp_path, monkeypatch):
    logged = {}

    class Run:
        info = SimpleNamespace(run_id="run-1")

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

    nothing = lambda *_a, **_k: None  # noqa: E731
    monkeypatch.setitem(sys.modules, "mlflow", SimpleNamespace(
        set_experiment=nothing, start_run=lambda **_: Run(), log_params=nothing, log_metrics=nothing,
        log_artifacts=lambda d: logged.update(json.loads((Path(d) / "metadata.json").read_text()))))
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "http://mlflow.test")
    meta = {"name": "m", "version": "1", "algorithm": "a", "dataset_version": "d", "seed": 1, "metrics": {}}
    assert train_classifier.log_mlflow(meta, {}, tmp_path) == "run-1"
    assert logged["version"] == "1" and logged["mlflow_run_id"] == "run-1"
