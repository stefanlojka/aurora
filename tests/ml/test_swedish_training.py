"""The synthetic Swedish training documents, the second probe and the left-out Swedish layout
gate (phase 3 of docs/evaluation/external-letters.md)."""

import ast
import json
import re
from collections import Counter
from pathlib import Path

import pytest

from ml.datasets import combined, swedish_probe, swedish_probe_2, swedish_synthetic
from ml.datasets.build import build
from ml.datasets.synthetic import LABELS
from ml.training import left_out_swedish
from ml.training.fitting import fit
from ml.training.train_classifier import GATES_FILE, check_gates, evaluate_swedish_probe

SPEC = json.loads(GATES_FILE.read_text())


@pytest.fixture(scope="module")
def documents():
    return swedish_synthetic.generate()


@pytest.fixture(scope="module")
def dataset():
    return combined.combine(build(seed=5, n_train=300, n_val=100, n_test=20),
                            ("swedish-synthetic",), None, 5)


# --- the training documents --------------------------------------------------------------

def test_five_layouts_per_type_with_forty_different_documents_each(documents):
    assert Counter(d.label for d in documents) == dict.fromkeys(LABELS, 200)
    assert set(Counter(d.group for d in documents).values()) == {40}
    assert len({d.group for d in documents}) == 25
    assert len({d.text for d in documents}) == len({d.doc_id for d in documents}) == 1000
    assert swedish_synthetic.fingerprint(documents) == swedish_synthetic.fingerprint(
        swedish_synthetic.generate())


def test_one_layout_per_type_is_only_in_validation():
    train, validation = swedish_synthetic.split()
    assert Counter(d.label for d in validation) == dict.fromkeys(LABELS, 40)
    assert not {d.group for d in train} & {d.group for d in validation}
    assert len(train) == 800


def _runs_of_six(text: str) -> set[tuple[str, ...]]:
    words = re.findall(r"\w+", text.lower())
    return {tuple(words[i:i + 6]) for i in range(len(words) - 5)}


def test_no_wording_is_shared_with_a_probe(documents):
    probes = set().union(*(_runs_of_six(d.text)
                           for p in (swedish_probe, swedish_probe_2) for d in p.generate()))
    shared = {d.group for d in documents if _runs_of_six(d.text) & probes}
    assert not shared


def _value_lists(module) -> list[set[str]]:
    """Every list or tuple of two or more strings in a module: the values its layouts draw from."""
    found = []
    for node in ast.walk(ast.parse(Path(module.__file__).read_text())):
        if isinstance(node, ast.List | ast.Tuple):
            values = [e.value for e in node.elts if isinstance(e, ast.Constant)
                      and isinstance(e.value, str)]
            if len(values) > 1 and len(values) == len(node.elts):
                found.append(set(values))
    return found


def test_no_list_of_values_is_shared_with_a_probe():
    training = _value_lists(swedish_synthetic)
    assert len(training) > 50
    for probe in (swedish_probe, swedish_probe_2):
        for values in _value_lists(probe):
            for own in training:
                assert values & own <= {"ja", "nej"}


def test_personal_identity_numbers_are_masked(documents):
    for d in [*documents, *swedish_probe_2.generate()]:
        assert not re.search(r"\b(19|20)\d{6}-\d{4}\b", d.text), d.doc_id


def test_some_documents_of_other_types_are_as_long_as_a_letter_from_an_authority(documents):
    long = {d.label for d in documents if len(d.text) > 1000}
    assert {"contract", "application"} <= long


# --- as a training source ------------------------------------------------------------------

def test_the_documents_join_train_and_validation_and_have_no_test_split(dataset):
    info = dataset.manifest["external"]["swedish-synthetic"]
    assert info["groups"] == "layout" and info["train"]["n"] == 800
    assert info["validation"]["groups"] == sorted(swedish_synthetic.validation_layouts())
    assert "+swedish-synthetic-" in dataset.version
    assert "swedish-synthetic" not in combined.TEST_SOURCES
    assert SPEC["sources_without_test"] == ["swedish-synthetic"]
    assert set(SPEC["sources_without_test"]) == set(combined.TRAINING_SOURCES) - set(
        combined.TEST_SOURCES)


def test_generated_text_isnt_filtered_for_names(dataset):
    _, _, excluded = fit(dataset.train, dataset.validation)
    assert excluded is None  # no third-party text in it


def test_at_most_some_letters_per_sender():
    from ml.datasets.cuad import ExternalDocument

    docs = [ExternalDocument(f"l-{s}-{i}", "letters", "correspondence", ["x"], {}, group=f"s{s}")
            for s in range(3) for i in range(s + 1)]
    two = combined.limit_per_group(docs, 2, seed=1)
    assert Counter(d.group for d in two) == {"s0": 1, "s1": 2, "s2": 2}
    assert combined.limit_per_group(docs, 2, seed=1) == two
    assert combined.limit_per_group(docs[3:], 2, seed=1) == [
        d for d in two if d.group == "s2"]  # a sender's draw doesn't depend on the others
    with pytest.raises(ValueError, match="at least 1"):
        combined.limit_per_group(docs, 0, seed=1)


# --- the second probe ----------------------------------------------------------------------

def test_the_second_probe_matches_its_pin_and_has_every_type():
    docs = swedish_probe_2.load()
    assert Counter(d.label for d in docs) == dict.fromkeys(LABELS, 50)
    assert set(Counter(d.template for d in docs).values()) == {25}
    assert len({d.text for d in docs}) == 250
    assert not {d.template for d in docs} & {d.template for d in swedish_probe.load()}


def test_a_changed_second_probe_isnt_measured(monkeypatch):
    monkeypatch.setattr(swedish_probe_2, "PROBE_SHA256", "0" * 64)
    assert evaluate_swedish_probe(object(), 0.9, swedish_probe_2)["measured"] is False


def test_only_the_training_modules_that_measure_read_the_probes():
    for module in ("build.py", "combined.py", "synthetic.py"):
        assert "swedish_probe" not in Path("ml/datasets", module).read_text()
    source = Path("ml/datasets/swedish_synthetic.py").read_text()
    assert re.findall(r"^from ml.datasets.swedish_probe.*", source, re.M) == [
        "from ml.datasets.swedish_probe import SvValues"]  # number and date formats only


# --- the gate ------------------------------------------------------------------------------

def test_each_swedish_layout_is_classified_by_a_model_that_never_saw_it(dataset, monkeypatch):
    seen = []

    class Sure:
        labels = ["correspondence", "invoice"]

        def predict_proba(self, texts):
            import numpy as np
            return np.array([[0.99, 0.01]] * len(texts))

    def fake_fit(train, validation, *args):
        seen.append({d.group for d in [*train, *validation]
                     if combined.source_of(d) == "swedish-synthetic"})
        return Sure(), None, None

    monkeypatch.setattr(left_out_swedish, "fit", fake_fit)
    monkeypatch.setattr(left_out_swedish, "select_classification_threshold",
                        lambda clf, validation: ({"threshold": 0.9}, None, None))
    result = left_out_swedish.evaluate(dataset)
    assert len(seen) == 25
    for layout, others in zip(result["layouts"], seen, strict=True):
        assert layout not in others and len(others) == 24
    # Everything called a letter: 20 layouts of 40 documents are wrong, the 5 letters are right.
    assert result["auto_accepted_wrong"] == 800
    by_type = left_out_swedish.summarize(left_out_swedish.run(dataset, by=left_out_swedish._type))
    assert {k: v["n"] for k, v in by_type["layouts"].items()} == dict.fromkeys(sorted(LABELS), 200)


@pytest.mark.parametrize("gate, option", [
    (left_out_swedish.GATE, "swedish_layouts"), (swedish_probe_2.GATE, "probe_2")])
def test_the_gates_are_checked_only_when_they_were_run(gate, option):
    assert gate not in [g["name"] for g in check_gates({})["results"]]
    assert gate in check_gates({gate: 1}, **{option: True})["failed"]
    assert gate not in check_gates({gate: 0}, **{option: True})["failed"]
    assert gate in check_gates({}, **{option: True})["failed"]  # not measured


def test_the_gates_file_names_the_sources():
    assert SPEC["swedish_layout_sources"] == list(left_out_swedish.APPLIES_TO)
    assert SPEC["swedish_probe_2_sources"] == list(swedish_probe_2.APPLIES_TO)
    assert SPEC["swedish_probe_sources"] == list(swedish_probe.APPLIES_TO)


def test_the_report_shows_the_layouts_and_the_second_probe():
    from ml.evaluation.report import _left_out_swedish_layouts, _swedish_probe_2

    assert _left_out_swedish_layouts({}) == _swedish_probe_2({}) == []
    text = "\n".join(_left_out_swedish_layouts({"left_out_swedish_layouts": {"layouts": {
        "invoice_rent": {"label": "invoice", "n": 40, "correct": 39,
                         "predicted": {"contract": 1, "invoice": 39}, "median_confidence": 0.8,
                         "threshold": 0.97, "auto_accepted": 3, "auto_accepted_wrong": 0}}}}))
    assert "| invoice_rent | invoice | 40 | 39 | contract: 1, invoice: 39 | 0.8 | 0.97 | 3 | 0 |" in text
    assert "Second Swedish probe" in "\n".join(_swedish_probe_2(
        {"swedish_probe_2": {"measured": False, "reason": "x"}}))


def test_the_command_needs_the_swedish_documents():
    with pytest.raises(SystemExit):
        left_out_swedish.main(["--external", "letters"])
