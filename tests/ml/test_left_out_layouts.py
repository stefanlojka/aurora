"""The left-out-layout gate: training data only (ml/training/left_out_layouts.py)."""

from dataclasses import replace

import pytest

from ml.datasets.build import Dataset, build
from ml.datasets.combined import SYNTHETIC, source_of
from ml.datasets.cuad import ExternalDocument
from ml.training import left_out_layouts


@pytest.fixture(scope="module")
def synthetic():
    return build(seed=5, n_train=300, n_val=100, n_test=20)


def test_every_synthetic_training_layout_is_left_out_once_and_never_a_test_one(synthetic):
    layouts = left_out_layouts.training_layouts(synthetic)
    assert {d.template for d in synthetic.train} == {name for _, name in layouts}
    held_out_in_test = {d.template for d in synthetic.test if d.holdout_template}
    assert held_out_in_test and not held_out_in_test & {name for _, name in layouts}


def test_feedback_and_third_party_documents_are_not_layouts(synthetic):
    feedback = replace(synthetic.train[0], doc_id="fb-1", template="feedback")
    external = ExternalDocument("fatura-1", "fatura", "invoice", ["text"], {}, group="template-1")
    ds = Dataset("x", [*synthetic.train, feedback, external], synthetic.validation,
                 synthetic.test, synthetic.manifest)
    names = {name for _, name in left_out_layouts.training_layouts(ds)}
    assert "feedback" not in names and "template-1" not in names


def test_each_layout_is_classified_by_a_model_trained_without_it(synthetic, monkeypatch):
    seen = []
    real_fit = left_out_layouts.fit

    def spy(train, validation, seed=13, calibrate_on="validation", method="sigmoid"):
        seen.append(({d.template for d in train if source_of(d) == SYNTHETIC},
                     {d.template for d in validation if source_of(d) == SYNTHETIC}))
        return real_fit(train, validation, seed, calibrate_on, method)

    monkeypatch.setattr(left_out_layouts, "fit", spy)
    result = left_out_layouts.evaluate(synthetic)
    layouts = result["layouts"]
    assert len(seen) == len(layouts)
    for (train_layouts, val_layouts), name in zip(seen, layouts, strict=True):
        assert name not in train_layouts and name not in val_layouts
    for name, x in layouts.items():
        expected = sum(d.template == name for d in synthetic.train + synthetic.validation)
        assert x["n"] == expected
        assert x["auto_accepted_wrong"] <= x["auto_accepted"] <= x["n"]
    assert result["auto_accepted_wrong"] == sum(x["auto_accepted_wrong"] for x in layouts.values())


def test_the_layout_gate_is_checked_only_when_it_was_run():
    from ml.training.train_classifier import check_gates

    names = [g["name"] for g in check_gates({})["results"]]
    assert left_out_layouts.GATE not in names
    gates = check_gates({left_out_layouts.GATE: 3}, layouts=True)
    assert left_out_layouts.GATE in gates["failed"]
    passed = check_gates({left_out_layouts.GATE: 0}, layouts=True)
    assert left_out_layouts.GATE not in passed["failed"]


def test_the_report_lists_the_left_out_layouts():
    from ml.evaluation.report import _left_out_layouts

    assert _left_out_layouts({}) == []
    lines = "\n".join(_left_out_layouts({"left_out_layouts": {"auto_accepted_wrong": 174, "layouts": {
        "application_b": {"label": "application", "n": 176, "correct": 0,
                          "predicted": {"medical_certificate": 176}, "median_confidence": 0.969,
                          "threshold": 0.86, "auto_accepted": 174, "auto_accepted_wrong": 174}}}}))
    assert ("| application_b | application | 176 | 0 | medical_certificate: 176 | 0.969 | 0.86 "
            "| 174 | 174 |") in lines


def test_a_layouts_own_documents_never_set_its_threshold():
    import numpy as np

    def run_(layout, conf, correct):
        return {"layout": layout, "label": "x", "pred": ["x"] * len(conf), "conf": np.array(conf),
                "correct": np.array(correct, dtype=float),
                "val_conf": np.full(30, 0.99), "val_correct": np.ones(30)}

    # Layout "b" alone is confidently wrong; with the others' evidence only, its threshold
    # stays where validation puts it, so its own errors don't lower or raise it.
    runs = [run_("a", [0.9] * 30, [1] * 30), run_("b", [0.95] * 30, [0] * 30)]
    by_validation = left_out_layouts.summarize(runs, "validation")["layouts"]
    by_layouts = left_out_layouts.summarize(runs, "left-out-layouts")["layouts"]
    assert by_validation["b"]["threshold"] == 0.99
    assert by_layouts["b"]["threshold"] == 0.9        # from layout a's evidence only
    assert by_layouts["a"]["threshold"] == 0.99       # b's wrong 0.95s keep a's above them
    assert by_layouts["b"]["auto_accepted_wrong"] == 30


def test_the_release_threshold_uses_every_layouts_out_of_layout_evidence():
    import numpy as np

    conf, correct = left_out_layouts.out_of_layout_evidence(
        [{"layout": "a", "conf": np.array([0.5, 0.6]), "correct": np.array([1.0, 0.0])},
         {"layout": "b", "conf": np.array([0.7]), "correct": np.array([1.0])}])
    assert list(conf) == [0.5, 0.6, 0.7] and list(correct) == [1.0, 0.0, 1.0]
    with pytest.raises(ValueError):
        left_out_layouts.threshold(conf, correct, "test-split")



def test_calibrating_on_synthetic_validation_leaves_third_party_documents_out(monkeypatch):
    from ml.classification.baseline import TextClassifier
    from ml.training import fitting

    seen = {}

    def fake_train(texts, labels, calib_texts, calib_labels, **kwargs):
        seen["calibration"] = list(calib_texts)
        return None, None

    monkeypatch.setattr(TextClassifier, "train", staticmethod(fake_train))
    synthetic = build(seed=5, n_train=40, n_val=20, n_test=5)
    forms = [ExternalDocument(f"f-{i}", "us-medical-forms", "medical_certificate", [f"form {i}"], {},
                              group="DBQ-DIABETES") for i in range(3)]
    validation = [*synthetic.validation, *forms]
    fitting.fit(synthetic.train, validation, calibrate_on="synthetic")
    assert seen["calibration"] == [d.text for d in synthetic.validation]
    fitting.fit(synthetic.train, validation)
    assert seen["calibration"] == [d.text for d in validation]
    with pytest.raises(ValueError):
        fitting.fit(synthetic.train, validation, calibrate_on="test")


def test_temperature_scaling_shares_one_temperature_and_keeps_the_ranking():
    import numpy as np

    from ml.classification.baseline import TextClassifier

    data = build(seed=5, n_train=300, n_val=100, n_test=5)
    texts, labels = [d.text for d in data.train], [d.label for d in data.train]
    val = ([d.text for d in data.validation], [d.label for d in data.validation])
    clf, raw = TextClassifier.train(texts, labels, *val, method="temperature")
    assert clf.model.temperature > 0
    p, r = clf.predict_proba(val[0]), raw.predict_proba(val[0])
    assert np.allclose(p.sum(axis=1), 1)
    assert (p.argmax(axis=1) == r.argmax(axis=1)).all()
    with pytest.raises(ValueError):
        TextClassifier.train(texts, labels, *val, method="isotonic")
