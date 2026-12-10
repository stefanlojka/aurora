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

    def spy(train, validation, seed=13):
        seen.append(({d.template for d in train if source_of(d) == SYNTHETIC},
                     {d.template for d in validation if source_of(d) == SYNTHETIC}))
        return real_fit(train, validation, seed)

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
