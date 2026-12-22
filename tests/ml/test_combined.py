"""Third-party training data added to the synthetic dataset (ADR 0011, slice 4)."""

import pytest

from ml.datasets import combined, forms, letters
from ml.datasets.build import build
from ml.datasets.cuad import ExternalDocument, ExternalSplit


def _doc(i, source="fatura", label="invoice", group=None):
    return ExternalDocument(f"{source}-{i}", source, label, [f"text {source} {i}"], {},
                            group=group, page_words=[[(0, 4, 0.9)]])


def test_whole_groups_go_to_validation():
    docs = [_doc(i, group=f"template-{i % 10}") for i in range(100)]
    parts = combined.split_by_group(docs, seed=1)
    assert len(parts.validation_groups) == 2  # 20% of 10 templates
    val_groups = {d.group for d in parts.validation}
    assert val_groups == set(parts.validation_groups)
    assert not val_groups & {d.group for d in parts.train}
    assert len(parts.train) + len(parts.validation) == 100


def test_the_group_split_is_fixed_by_the_seed():
    docs = [_doc(i) for i in range(30)]  # no group: each document is its own
    a, b = combined.split_by_group(docs, seed=7), combined.split_by_group(docs, seed=7)
    assert a.validation_groups == b.validation_groups and len(a.validation) == 6


@pytest.fixture
def synthetic():
    return build(seed=3, n_train=50, n_val=20, n_test=20)


def test_external_training_data_joins_train_and_validation_never_test(synthetic, monkeypatch):
    sources = {
        "fatura": [_doc(i, group=f"template-{i % 5}") for i in range(50)],
        "cuad": [_doc(i, "cuad", "contract") for i in range(10)],
    }
    monkeypatch.setattr(combined, "_load_training_split",
                        lambda name, data_dir: (sources[name], None, {"archive_sha256": name}))
    ds = combined.combine(synthetic, ("cuad", "fatura"), data_dir=None, seed=3)
    assert ds.test == synthetic.test  # the test split of the gates is synthetic only
    assert len(ds.train) + len(ds.validation) == 50 + 20 + 60
    by = ds.manifest["combined"]
    assert by["train"]["by_source"]["synthetic"] == synthetic.manifest["splits"]["train"]["labels"]
    assert set(by["validation"]["by_source"]) == {"synthetic", "cuad", "fatura"}
    assert ds.version.startswith(synthetic.version + "+cuad+fatura-")
    held_out = ds.manifest["external"]["fatura"]["validation"]["groups"]
    assert len(held_out) == 1  # one of five templates
    assert not any(getattr(d, "group", None) in held_out for d in ds.train)
    # OCR word spans are evaluation data; training reads the text.
    assert all(d.page_words is None for d in ds.train if combined.source_of(d) != "synthetic")


def test_a_missing_source_archive_is_reported(tmp_path):
    with pytest.raises(FileNotFoundError, match="make fetch-data"):
        combined._load_training_split("fatura", tmp_path)


SYNTHETIC_GATES = {"test_macro_f1": 1.0, "test_min_class_recall": 1.0, "test_ece": 0.05,
                   "test_overconfidence_error": 0.0, "test_accepted_accuracy_at_threshold": 1.0,
                   "test_extraction_micro_f1": 0.95, "test_holdout_template_accuracy": 1.0}


def test_a_model_trained_on_a_source_must_pass_that_source_gates():
    from ml.training.train_classifier import check_gates

    assert check_gates(SYNTHETIC_GATES)["passed"]
    ok = SYNTHETIC_GATES | {"fatura_test_accuracy": 0.99, "fatura_test_auto_accepted_wrong": 0}
    assert check_gates(ok, ("fatura",))["passed"]
    one_wrong = ok | {"fatura_test_auto_accepted_wrong": 1}
    assert check_gates(one_wrong, ("fatura",))["failed"] == ["fatura_test_auto_accepted_wrong"]
    # A source the model was trained on can't skip its gates by not being measured.
    assert check_gates(SYNTHETIC_GATES, ("cuad",))["failed"] == [
        "cuad_test_accuracy", "cuad_test_auto_accepted_wrong"]


def test_a_model_must_not_auto_accept_a_wrong_type_on_a_source_it_wasnt_trained_on():
    from ml.training.train_classifier import check_gates

    trained = SYNTHETIC_GATES | {"cuad_test_accuracy": 1.0, "cuad_test_auto_accepted_wrong": 0}
    clean = trained | {"us-application-forms_test_auto_accepted_wrong": 0}
    assert check_gates(clean, ("cuad",), ("us-application-forms",))["passed"]
    # 1.2.1 on SSA-16: every form auto-accepted as a contract.
    shortcut = trained | {"us-application-forms_test_auto_accepted_wrong": 100}
    assert check_gates(shortcut, ("cuad",), ("us-application-forms",))["failed"] == [
        "us-application-forms_test_auto_accepted_wrong"]
    # Recognising an unseen source's type isn't required: it has no accuracy gate.
    assert not any(g["name"] == "us-application-forms_test_accuracy"
                   for g in check_gates(clean, ("cuad",), ("us-application-forms",))["results"])
    # A source that wasn't measured fails.
    assert check_gates(trained, ("cuad",), ("us-application-forms",))["failed"] == [
        "us-application-forms_test_auto_accepted_wrong"]


class _AlwaysContract:
    labels = ["application", "contract"]

    def __init__(self, confidence):
        self.confidence = confidence

    def predict_proba(self, texts):
        import numpy as np

        return np.array([[1 - self.confidence, self.confidence] for _ in texts])


def test_unseen_sources_are_measured_and_missing_ones_are_recorded(monkeypatch, tmp_path):
    from ml.training import train_classifier

    def load(name, data_dir):
        if name == "fatura":
            raise FileNotFoundError("fatura is missing")
        if name == "us-application-forms":
            raise ValueError("the OCR doesn't cover the test documents")
        return [_doc(i, source=name, label="application") for i in range(3)]

    monkeypatch.setattr(train_classifier, "load_test_split", load)
    sure = train_classifier.evaluate_unseen_sources(
        _AlwaysContract(0.99), 0.95, ("us-medical-forms", "fatura", "us-application-forms"), tmp_path)
    assert sure["us-medical-forms"]["measured"]
    assert sure["us-medical-forms"]["auto_accepted_wrong"] == 3
    assert sure["fatura"] == {"measured": False, "reason": "fatura is missing"}
    assert not sure["us-application-forms"]["measured"]
    unsure = train_classifier.evaluate_unseen_sources(
        _AlwaysContract(0.6), 0.95, ("us-medical-forms",), tmp_path)
    assert unsure["us-medical-forms"]["auto_accepted_wrong"] == 0
    assert unsure["us-medical-forms"]["sent_to_review"] == 3


def test_the_report_lists_the_unseen_sources():
    from ml.evaluation.report import _unseen_source_tests

    assert _unseen_source_tests({}) == []
    lines = "\n".join(_unseen_source_tests({"unseen_source_tests": {
        "us-application-forms": {"measured": True, "n": 100, "predicted": {"contract": 100},
                             "auto_accepted": 100, "auto_accepted_wrong": 100},
        "fatura": {"measured": False, "reason": "missing"}}}))
    assert "| us-application-forms | 100 | contract: 100 | 100 | 100 |" in lines
    assert "| fatura | not measured |" in lines


def test_a_form_sets_own_validation_families_are_its_validation(synthetic, monkeypatch):
    train = [_doc(i, "us-medical-forms", "medical_certificate", group=family)
             for i, family in enumerate(["DOL WHD FMLA", "VA VBA", "OPM", "CMS CMN"] * 3)]
    own = [_doc(100 + i, "us-medical-forms", "medical_certificate", group=family)
           for i, family in enumerate(["NRC", "USCIS", "GSA SF 88"] * 2)]
    monkeypatch.setattr(combined, "_load_training_split",
                        lambda name, data_dir: (train, own, {"forms_sha256": "x"}))
    ds = combined.combine(synthetic, ("us-medical-forms",), data_dir=None, seed=3)
    info = ds.manifest["external"]["us-medical-forms"]
    assert info["groups"] == "family"
    assert info["validation"]["groups"] == ["GSA SF 88", "NRC", "USCIS"]
    external = [d for d in ds.validation if combined.source_of(d) != "synthetic"]
    assert [d.doc_id for d in external] == [d.doc_id for d in own]  # all of it, nothing else
    assert len([d for d in ds.train if combined.source_of(d) != "synthetic"]) == len(train)
    assert all(d.page_words is None for d in external)


def test_the_filled_forms_without_validation_forms_are_divided_by_form(synthetic, monkeypatch):
    docs = [_doc(i, "us-medical-forms", "medical_certificate", group=form)
            for i, form in enumerate(["WH-380-E", "WH-385", "DBQ-HAND"] * 4)]
    monkeypatch.setattr(combined, "_load_training_split",
                        lambda name, data_dir: (docs, None, {"forms_sha256": "x"}))
    ds = combined.combine(synthetic, ("us-medical-forms",), data_dir=None, seed=3)
    info = ds.manifest["external"]["us-medical-forms"]
    assert len(info["validation"]["groups"]) == 1  # one whole form of three
    held_out = info["validation"]["groups"][0]
    assert all(d.group != held_out for d in ds.train if combined.source_of(d) != "synthetic")
    assert {d.group for d in ds.validation if combined.source_of(d) != "synthetic"} == {held_out}


def _form(key, family, split):
    return forms.Form(key, f"{key}.pdf", key * 8, key, "agency", "2026", "https://example.org",
                      (1,), family, split, lambda v: ({}, {}, {}, {}))


def test_a_form_set_is_divided_by_family_with_enough_families_or_its_own_validation():
    # Dividing by form within a family the model trains on hid 1.3.0's failure.
    assert combined.form_grouping(forms.FORM_SETS["us-application-forms"]) == "family"
    assert combined.form_grouping(forms.FORM_SETS["us-medical-forms"]) == "family"
    two = forms.FormSet("t", "invoice", "t", "https://example.org", (),
                        (_form("A", "a", "train"), _form("B", "b", "train")))
    assert combined.form_grouping(two) == "form"
    own = forms.FormSet("t", "invoice", "t", "https://example.org", (),
                        (*two.forms, _form("C", "c", "validation")))
    assert combined.form_grouping(own) == "family"


def test_the_forms_validation_families_are_loaded_with_training_grouped_by_family(
        monkeypatch):
    form_set = forms.FORM_SETS["us-application-forms"]
    train_forms = form_set.split_forms("train")
    docs = [_doc(i, form_set.name, "application", group=f.key)
            for i, f in enumerate(train_forms * 3)]
    val_forms = form_set.split_forms("validation")
    val_docs = [_doc(100 + i, form_set.name, "application", group=f.key)
                for i, f in enumerate(val_forms * 2)]
    asked = []

    def load(fs, data_dir, splits):
        asked.append(splits)
        return ExternalSplit(fs.name, docs, [], {"train": {"n": len(docs)},
                                                 "validation": {"n": len(val_docs)}}, val_docs)

    monkeypatch.setattr(forms, "load", load)
    loaded, own, info = combined._load_training_split(form_set.name, None)
    assert asked == [("train", "validation")]  # never the test split
    family = {f.key: f.family for f in form_set.forms}
    assert [d.group for d in loaded] == [family[d.group] for d in docs]
    assert [d.group for d in own] == [family[d.group] for d in val_docs]
    assert info["validation_split"] == {"n": len(val_docs)}
    assert not {d.group for d in own} & {d.group for d in loaded}


def test_every_form_set_is_a_training_source(tmp_path):
    assert {"us-medical-forms", "us-application-forms"} <= set(combined.EXTERNAL_SOURCES)
    with pytest.raises(FileNotFoundError, match="build_forms"):
        combined._load_training_split("us-medical-forms", tmp_path)


def _letters(monkeypatch, asked):
    docs = {"train": [_doc(i, "letters", "correspondence", group=f"myndighet {i % 10}")
                      for i in range(40)],
            "test": [_doc(100 + i, "letters", "correspondence", group="annan myndighet")
                     for i in range(4)]}

    def load(data_dir, splits=("test",)):
        asked.append(splits)
        return ExternalSplit("letters", docs["train"] if "train" in splits else [],
                             docs["test"] if "test" in splits else [],
                             {"manifest_sha256": "m", **{s: {"n": len(docs[s])} for s in splits}})

    monkeypatch.setattr(letters, "load", load)
    return docs


def test_the_letters_are_divided_by_sender_and_the_test_letters_never_read(synthetic, monkeypatch):
    asked = []
    docs = _letters(monkeypatch, asked)
    ds = combined.combine(synthetic, ("letters",), data_dir=None, seed=3)
    assert asked == [("train",)]
    train, validation = ([d for d in split if combined.source_of(d) == "letters"]
                         for split in (ds.train, ds.validation))
    assert len({d.group for d in validation}) == 2  # 20% of 10 senders
    assert not {d.group for d in train} & {d.group for d in validation}
    assert sorted(d.doc_id for d in train + validation) == sorted(d.doc_id for d in docs["train"])
    assert ds.version.startswith(synthetic.version + "+letters-")
    info = ds.manifest["external"]["letters"]
    assert info["groups"] == "sender" and info["manifest_sha256"] == "m"
    # The manifest is published with the evaluation: it counts senders and doesn't name them.
    assert len(info["validation"]["groups"]) == 2
    assert not any("myndighet" in g for g in info["validation"]["groups"])


def test_the_letters_test_split_is_the_test_letters_only(monkeypatch):
    asked = []
    docs = _letters(monkeypatch, asked)
    assert combined.load_test_split("letters", None) == docs["test"]
    assert asked == [("test",)]


def test_missing_letters_are_reported(tmp_path):
    for load in (combined._load_training_split, combined.load_test_split):
        with pytest.raises(FileNotFoundError, match="make fetch-letters"):
            load("letters", tmp_path)


def test_a_source_named_twice_is_refused(synthetic, tmp_path):
    with pytest.raises(ValueError, match="named twice"):
        combined.combine(synthetic, ("cuad", "cuad"), tmp_path, 1)
