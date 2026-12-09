import numpy as np

from ml.datasets.build import build
from ml.evaluation.metrics import expected_calibration_error, select_threshold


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
    assert [d.text for d in v1.test] == [d.text for d in v2.test]
    assert v1.version != v2.version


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
