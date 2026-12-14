from types import SimpleNamespace

import numpy as np

from ml.datasets.build import build
from ml.evaluation.metrics import expected_calibration_error, select_threshold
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


def test_the_review_rate_is_reported_for_known_and_unseen_layouts():
    documents = [SimpleNamespace(holdout_template=held_out) for held_out in (False, True, False, True, False)]
    accepted = np.array([True, False, False, False, True])
    assert review_by_layout(documents, accepted) == {
        "known": {"n": 3, "flagged": 1, "review_rate": 0.3333},
        "unseen": {"n": 2, "flagged": 2, "review_rate": 1.0}}
    assert review_by_layout(documents[:1], accepted[:1])["unseen"]["review_rate"] is None
