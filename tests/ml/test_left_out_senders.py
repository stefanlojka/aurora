"""The left-out-sender gate for the letters: training data only (ml/training/left_out_senders.py)."""

import json

import numpy as np
import pytest

from ml.datasets.build import Dataset, build
from ml.datasets.combined import source_of
from ml.datasets.cuad import ExternalDocument
from ml.training import left_out_senders
from ml.training.train_classifier import GATES_FILE, check_gates

SENDERS = [f"myndighet {i:02d}" for i in range(12)]


def _letter(sender, i):
    return ExternalDocument(f"letters-{sender[-2:]}-{i}", "letters", "correspondence",
                            [f"Yttrande från {sender} om förslaget. Med vänlig hälsning {i}"], {},
                            group=sender)


@pytest.fixture(scope="module")
def dataset():
    synthetic = build(seed=5, n_train=300, n_val=100, n_test=20)
    contract = ExternalDocument("cuad-1", "cuad", "contract", ["agreement between parties"], {},
                                group="myndighet 00")  # another source's group of the same name
    return Dataset("x", [*synthetic.train, contract,
                         *(_letter(s, i) for s in SENDERS[:9] for i in range(3))],
                   [*synthetic.validation, *(_letter(s, i) for s in SENDERS[9:] for i in range(3))],
                   synthetic.test, synthetic.manifest)


def test_every_training_sender_is_in_exactly_one_fold(dataset):
    folds = left_out_senders.folds(dataset)
    assert len(folds) == left_out_senders.FOLDS == 5
    assert sorted(s for fold in folds for s in fold) == SENDERS  # validation senders too
    assert {len(fold) for fold in folds} == {2, 3}
    assert left_out_senders.folds(dataset) == folds


def test_too_few_senders_are_refused(dataset):
    few = Dataset("x", [d for d in dataset.train if source_of(d) != "letters"],
                  dataset.validation, dataset.test, dataset.manifest)
    with pytest.raises(ValueError, match="3 senders"):
        left_out_senders.folds(few)


def test_each_letter_is_classified_once_by_a_model_that_never_saw_its_sender(dataset, monkeypatch):
    seen = []
    real_fit = left_out_senders.fit

    def spy(train, validation, seed=13, calibrate_on="validation", method="sigmoid"):
        seen.append(([d for d in train + validation if source_of(d) == "letters"],
                     [d for d in train if source_of(d) != "letters"]))
        return real_fit(train, validation, seed, calibrate_on, method)

    monkeypatch.setattr(left_out_senders, "fit", spy)
    result = left_out_senders.evaluate(dataset)
    others = [d for d in dataset.train if source_of(d) != "letters"]
    for (letters, rest), fold in zip(seen, left_out_senders.folds(dataset), strict=True):
        assert not {d.group for d in letters} & set(fold)
        assert {d.group for d in letters} == set(SENDERS) - set(fold)
        assert rest == others  # everything else is unchanged
    assert sum(x["n"] for x in result["folds"].values()) == 36
    assert result["auto_accepted_wrong"] == sum(x["auto_accepted_wrong"]
                                                for x in result["folds"].values())
    assert "myndighet" not in json.dumps(result)  # counts only


def _run(pred, conf):
    return {"senders": 1, "labels": ["correspondence"] * len(pred), "pred": pred,
            "conf": np.array(conf), "threshold": 0.9}


def test_only_a_wrong_type_above_the_threshold_counts():
    result = left_out_senders.summarize([
        _run(["correspondence", "invoice", "invoice"], [0.95, 0.95, 0.5]),
        _run(["correspondence"], [0.2])])
    assert result["auto_accepted_wrong"] == 1
    assert result["folds"]["1"]["auto_accepted"] == 2 and result["folds"]["1"]["correct"] == 1
    assert result["folds"]["2"]["auto_accepted"] == 0


def test_the_sender_gate_is_checked_only_when_it_was_run():
    gate = left_out_senders.GATE
    assert gate not in [g["name"] for g in check_gates({})["results"]]
    assert gate in check_gates({gate: 1}, senders=True)["failed"]
    assert gate not in check_gates({gate: 0}, senders=True)["failed"]
    assert gate in check_gates({}, senders=True)["failed"]  # not measured


def test_the_gates_file_names_the_gate_and_its_sources():
    spec = json.loads(GATES_FILE.read_text())
    assert spec["sender_sources"] == list(left_out_senders.APPLIES_TO)
    assert [g["name"] for g in spec["sender_gates"]] == [left_out_senders.GATE]


def test_the_report_lists_the_folds():
    from ml.evaluation.report import _left_out_senders

    assert _left_out_senders({}) == []
    result = left_out_senders.summarize([_run(["correspondence", "invoice"], [0.95, 0.95])])
    text = "\n".join(_left_out_senders({"left_out_senders": result}))
    assert "| 1 | 1 | 2 | 1 | correspondence: 1, invoice: 1 | 0.95 | 0.9 | 2 | 1 |" in text


def test_the_command_needs_the_letters():
    with pytest.raises(SystemExit):
        left_out_senders.main(["--external", "cuad,fatura"])
