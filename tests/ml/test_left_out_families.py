"""The left-out-family gate: training data only (ml/training/left_out_families.py)."""

import pytest

from ml.datasets.build import Dataset, build
from ml.datasets.combined import source_of
from ml.datasets.cuad import ExternalDocument
from ml.training import left_out_families

MEDICAL, APPLICATION = "us-medical-forms", "us-application-forms"


def _form_doc(i, source, label, form, family, words):
    return ExternalDocument(f"{source}-{form}-{i:03d}", source, label, [f"{words} {i}"], {},
                            group=family)


@pytest.fixture(scope="module")
def dataset():
    synthetic = build(seed=5, n_train=300, n_val=100, n_test=20)
    train = [
        *(_form_doc(i, MEDICAL, "medical_certificate", "WH-380-E", "DOL WHD FMLA",
                    "certification of health care provider patient condition") for i in range(6)),
        *(_form_doc(i, MEDICAL, "medical_certificate", "OF-178", "OPM",
                    "certificate of medical examination physician") for i in range(6)),
        *(_form_doc(i, APPLICATION, "application", "SS-5", "SSA SS-5",
                    "application for a social security card applicant") for i in range(6)),
        ExternalDocument("fatura-1", "fatura", "invoice", ["invoice total"], {}, group="t-1"),
    ]
    validation = [_form_doc(i, MEDICAL, "medical_certificate", "NRC-396", "NRC",
                            "certification of medical examination licensee") for i in range(4)]
    return Dataset("x", [*synthetic.train, *train], [*synthetic.validation, *validation],
                   synthetic.test, synthetic.manifest)


def test_only_the_form_sets_training_families_are_left_out(dataset):
    assert left_out_families.training_families(dataset) == [
        (APPLICATION, "application", "SSA SS-5"),
        (MEDICAL, "medical_certificate", "DOL WHD FMLA"),
        (MEDICAL, "medical_certificate", "OPM"),
    ]  # not FATURA's templates, nor the validation family NRC


def test_each_family_is_classified_by_a_model_trained_without_it(dataset, monkeypatch):
    seen = []
    real_fit = left_out_families.fit

    def spy(train, validation, seed=13, calibrate_on="validation", method="sigmoid"):
        seen.append(({(source_of(d), getattr(d, "group", None)) for d in train},
                     {(source_of(d), getattr(d, "group", None)) for d in validation}))
        return real_fit(train, validation, seed, calibrate_on, method)

    monkeypatch.setattr(left_out_families, "fit", spy)
    result = left_out_families.evaluate(dataset)
    families = result["families"]
    assert list(families) == [f"{s}: {f}" for s, _, f in
                              left_out_families.training_families(dataset)]
    for (train, validation), (source, _, family) in zip(
            seen, left_out_families.training_families(dataset), strict=True):
        assert (source, family) not in train
        assert (MEDICAL, "NRC") in validation  # validation is unchanged
    assert families[f"{MEDICAL}: OPM"]["forms"] == ["OF-178"]
    assert families[f"{MEDICAL}: OPM"]["n"] == 6
    for x in families.values():
        assert x["auto_accepted_wrong"] <= x["auto_accepted"] <= x["n"]
    assert result["auto_accepted_wrong"] == sum(x["auto_accepted_wrong"]
                                                for x in families.values())
    assert result["threshold_policy"] == "validation"


def test_the_family_gate_is_checked_only_when_it_was_run():
    from ml.training.train_classifier import check_gates

    names = [g["name"] for g in check_gates({})["results"]]
    assert left_out_families.GATE not in names
    assert left_out_families.GATE in check_gates({left_out_families.GATE: 1},
                                                 families=True)["failed"]
    assert left_out_families.GATE not in check_gates({left_out_families.GATE: 0},
                                                     families=True)["failed"]


def test_the_report_lists_the_left_out_families():
    from ml.evaluation.report import _left_out_families

    assert _left_out_families({}) == []
    lines = "\n".join(_left_out_families({"left_out_families": {"auto_accepted_wrong": 40,
                                                                "families": {
        f"{MEDICAL}: CMS CMN": {"label": "medical_certificate", "forms": ["CMS-484", "CMS-847"],
                                "n": 80, "correct": 40,
                                "predicted": {"application": 40, "medical_certificate": 40},
                                "median_confidence": 0.9, "threshold": 0.8,
                                "auto_accepted": 70, "auto_accepted_wrong": 40}}}}))
    assert (f"| {MEDICAL}: CMS CMN | CMS-484, CMS-847 | medical_certificate | 80 | 40 | "
            "application: 40, medical_certificate: 40 | 0.9 | 0.8 | 70 | 40 |") in lines


def test_the_command_needs_a_form_set():
    with pytest.raises(SystemExit):
        left_out_families.main(["--external", "cuad,fatura"])
