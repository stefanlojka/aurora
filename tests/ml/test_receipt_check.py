"""The receipt check in front of the classifier, its made-up receipts and its gates."""

import json
from datetime import date

import joblib
import numpy as np
import pytest

from ml.classification.receipt_first import RECEIPT, ReceiptFirst
from ml.datasets import synthetic_receipts
from ml.datasets.build import build
from ml.evaluation.report import render_report
from ml.training import receipt_check, train_classifier

SMALL = ["--n-train", "300", "--n-val", "100", "--n-test", "60"]


class Fixed:
    """A model with the same answer for every text."""

    def __init__(self, **proba):
        self.labels, self.row = list(proba), list(proba.values())

    def predict_proba(self, texts):
        return np.array([self.row] * len(texts))


def model(score: float) -> ReceiptFirst:
    return ReceiptFirst(Fixed(contract=0.3, invoice=0.7), Fixed(invoice=1 - score, receipt=score), 0.95)


def test_below_the_cut_off_a_document_is_typed_as_without_the_check():
    m = model(0.9499)
    label, confidence, probabilities, _ = m.predict("text")
    assert (label, confidence, probabilities) == ("invoice", 0.7, {"contract": 0.3, "invoice": 0.7})
    assert m.predict_proba(["text"]).tolist() == [[0.3, 0.7, 0.0]]


def test_from_the_cut_off_on_it_is_a_receipt():
    label, confidence, probabilities, _ = model(0.95).predict("text")
    assert (label, confidence) == (RECEIPT, 0.95)
    assert sum(probabilities.values()) == pytest.approx(1)
    assert probabilities["invoice"] == pytest.approx(0.035)


@pytest.fixture(scope="module")
def made():
    return receipt_check.receipts()


def test_the_receipts_are_reproducible_and_only_the_test_split_has_the_held_out_layout(made):
    again = receipt_check.receipts()
    held_out = {name for name, _, h in synthetic_receipts.LAYOUTS if h}
    for name, size in receipt_check.SIZES.items():
        docs = getattr(made, name)
        assert len(docs) == size
        assert [d.to_dict() for d in docs] == [d.to_dict() for d in getattr(again, name)]
        assert {d.label for d in docs} == {RECEIPT}
        assert bool(held_out & {d.template for d in docs}) == (name == "test")
    texts = [d.text for name in receipt_check.SIZES for d in getattr(made, name)]
    assert len(set(texts)) == len(texts)


def test_a_receipt_prints_the_values_it_is_labelled_with(made):
    for d in [*made.train, *made.test]:
        assert set(d.fields) - {"currency"} == {"vendor_name", "receipt_date", "total_amount"}
        date.fromisoformat(d.fields["receipt_date"])
        if not d.noisy:
            assert d.fields["vendor_name"] in d.text and d.fields["total_amount"] in d.text


def test_the_receipts_are_named_in_the_dataset_version_and_change_no_other_document(made):
    dataset = build(n_train=30, n_val=10, n_test=10)
    named = receipt_check.described(dataset, made)
    assert named.version.startswith(f"{dataset.version}{receipt_check.VERSION_MARK}")
    assert named.manifest["synthetic_version"] == dataset.version
    assert (named.train, named.validation, named.test) == (dataset.train, dataset.validation, dataset.test)
    assert named.manifest["splits"] == dataset.manifest["splits"]


def test_the_left_out_layout_gate_counts_from_the_cut_off_on(made, monkeypatch):
    dataset = build(n_train=60, n_val=30, n_test=10)
    monkeypatch.setattr(receipt_check, "train_check", lambda *a, **k: Fixed(invoice=0.05, receipt=0.95))
    result = receipt_check.left_out_layouts(dataset, made)
    assert result["false_alarms"] == sum(x["n"] for x in result["layouts"].values()) == 90
    monkeypatch.setattr(receipt_check, "train_check", lambda *a, **k: Fixed(invoice=0.06, receipt=0.94))
    assert receipt_check.left_out_layouts(dataset, made)["false_alarms"] == 0


def test_a_package_with_the_check_keeps_the_classifier_and_records_the_gates(tmp_path, capsys):
    for version, options in (("9.9.1", []), ("9.9.2", ["--receipts"])):
        assert train_classifier.main(["--version", version, "--seed", "5", "--out", str(tmp_path),
                                      *SMALL, *options]) == 0
    capsys.readouterr()
    (without, plain), (with_check, meta) = (
        (joblib.load(p / "model.joblib"), json.loads((p / "metadata.json").read_text()))
        for p in (tmp_path / "document-classifier" / v for v in ("9.9.1", "9.9.2")))
    texts = [d.text for d in build(seed=5, n_train=300, n_val=100, n_test=60).validation]
    assert (with_check.classifier.predict_proba(texts) == without.predict_proba(texts)).all()
    assert meta["labels"] == [*plain["labels"], RECEIPT] == with_check.labels
    thresholds = dict(meta["thresholds"])
    assert thresholds.pop("receipt") == receipt_check.CUTOFF
    assert thresholds == plain["thresholds"]

    gates = {g["name"] for g in json.loads(train_classifier.GATES_FILE.read_text())["receipt_gates"]}
    assert gates == {receipt_check.FALSE_ALARMS, receipt_check.RECALL, receipt_check.LEFT_OUT}
    recorded = {g["name"]: g["actual"] for g in meta["quality_gates"]["results"]}
    assert gates <= set(recorded) and None not in recorded.values()
    assert not gates & {g["name"] for g in plain["quality_gates"]["results"]}

    package = tmp_path / "document-classifier" / "9.9.2"
    evaluation = json.loads((package / "evaluation.json").read_text())
    assert "### Receipt check" in (package / "evaluation_report.md").read_text()
    evaluation.pop("receipt_check")
    assert "### Receipt check" not in render_report(meta, evaluation, meta["quality_gates"])
    assert with_check.word_vocabulary().keys() >= without.word_vocabulary().keys()


def test_the_check_is_refused_with_third_party_training_data(capsys):
    with pytest.raises(SystemExit):
        train_classifier.main(["--receipts", "--external", "cuad", *SMALL])
    assert "--receipts was only measured on synthetic" in capsys.readouterr().err


def test_the_external_count_has_a_limit_of_one_percent_and_runs_once(tmp_path, capsys):
    from types import SimpleNamespace

    from scripts import evaluate_receipt_check as script

    docs = [SimpleNamespace(text=str(i)) for i in range(200)]

    def scoring(high: int):
        return SimpleNamespace(cutoff=0.95, receipt_scores=lambda texts: np.array(
            [0.95 if int(t) < high else 0.94 for t in texts]))

    assert script.count(scoring(2), docs) == {"documents": 200, "called_receipt": 2,
                                              "highest_score": 0.95, "passed": True}
    assert not script.count(scoring(3), docs)["passed"]
    assert "letters" not in script.MEASURED
    (tmp_path / "done.json").write_text("{}")
    with pytest.raises(SystemExit):
        script.main([str(tmp_path), "--out", str(tmp_path / "done.json")])
    assert "measured once" in capsys.readouterr().err
