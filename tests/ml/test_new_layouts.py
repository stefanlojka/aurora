"""The experiment on new layouts: training data only (ml/training/new_layouts.py)."""

from types import SimpleNamespace

import numpy as np
import pytest

from ml.datasets.build import build
from ml.datasets.combined import APPROVED, source_of
from ml.training import new_layouts


@pytest.fixture(scope="module")
def synthetic():
    return build(seed=5, n_train=300, n_val=100, n_test=20)


def test_the_added_documents_are_trained_on_and_never_measured(synthetic, monkeypatch):
    fitted, measured = [], []
    test_ids = {d.doc_id for d in synthetic.test}

    def fake_fit(train, validation):
        fitted.append((train, validation))
        return len(fitted) - 1, None, None

    def fake_measure(clf, _threshold, documents, _label):
        measured.append((clf, {d.doc_id for d in documents}))
        return {"documents": len(documents), "flagged": 0, "right": 0, "accepted_wrong": 0}

    monkeypatch.setattr(new_layouts, "fit", fake_fit)
    monkeypatch.setattr(new_layouts, "select_classification_threshold",
                        lambda _clf, _validation: ({"threshold": 0.9}, None, None))
    monkeypatch.setattr(new_layouts, "measure", fake_measure)
    rows = new_layouts.run(synthetic, sizes=(0, 2, 4), draws=2)

    layouts = {d.template for d in synthetic.train}
    assert len(rows) == len(measured) == len(layouts) * 2 * 3
    # One model without added documents serves both repetitions.
    assert len(fitted) == len(layouts) * (1 + 2 * 2)
    for row, (model, ids) in zip(rows, measured, strict=True):
        train, validation = fitted[model]
        # Trained on as approved documents, so that their names are filtered.
        assert sum(source_of(d) == APPROVED for d in train) == row["added"]
        assert not any(d.template == row["layout"] for d in train + validation)
        assert not ids & {d.doc_id for d in train + validation} and not ids & test_ids
    # The same documents at every size, others in the next repetition.
    for i in range(0, len(rows), 6):
        a, b = [ids for _, ids in measured[i:i + 3]], [ids for _, ids in measured[i + 3:i + 6]]
        assert a[0] == a[1] == a[2] and b[0] == b[1] == b[2] and a[0] != b[0]


def test_a_layout_without_documents_left_to_measure_is_refused(synthetic):
    with pytest.raises(ValueError, match="has only"):
        new_layouts.run(synthetic, sizes=(0, 400), draws=1)


def test_a_type_is_flagged_below_the_threshold_and_accepted_at_it():
    clf = SimpleNamespace(labels=["invoice", "contract"], predict_proba=lambda _texts: np.array(
        [[0.9, 0.1], [0.1, 0.9], [0.8, 0.2], [0.2, 0.8]]))
    documents = [SimpleNamespace(text="")] * 4
    assert new_layouts.measure(clf, 0.9, documents, "invoice") == {
        "documents": 4, "flagged": 2, "right": 2, "accepted_wrong": 1}


def test_the_summary_adds_up_the_runs():
    def row(layout, added, flagged, wrong=0):
        return {"layout": layout, "added": added, "documents": 10, "flagged": flagged,
                "right": 10 - wrong, "accepted_wrong": wrong}

    result = new_layouts.summarize([row("a", 0, 10), row("a", 5, 2), row("a", 5, 4, wrong=1),
                                    row("b", 0, 9), row("b", 5, 0)])
    assert result["all"]["5"] == {
        "documents": 30, "flagged": 6, "right": 29, "accepted_wrong": 1, "flagged_share": 0.2,
        "lowest_flagged_share": 0.0, "highest_flagged_share": 0.4, "runs_with_accepted_wrong": 1,
        "runs": 3}
    assert list(result["layouts"]) == ["a", "b"] and result["layouts"]["b"]["0"]["flagged"] == 9
