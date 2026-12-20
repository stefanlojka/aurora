"""The Swedish shortcut probe: fixed, fictional, never trained on, and gated."""

import json
import re
from collections import Counter
from pathlib import Path

import numpy as np
import pytest

from ml.datasets import swedish_probe
from ml.datasets.build import build
from ml.datasets.synthetic import LABELS
from ml.training.train_classifier import GATES_FILE, check_gates, evaluate_swedish_probe


def test_the_probe_matches_its_pin():
    docs = swedish_probe.load()
    assert swedish_probe.fingerprint(swedish_probe.generate()) == swedish_probe.PROBE_SHA256
    assert len(docs) == 200


def test_fifty_of_each_type_that_isnt_a_letter_in_two_layouts():
    docs = swedish_probe.load()
    assert Counter(d.label for d in docs) == {label: 50 for label in LABELS
                                              if label != "correspondence"}
    assert Counter(d.template for d in docs) == {
        name: swedish_probe.PER_LAYOUT for layouts in swedish_probe.LAYOUTS.values()
        for name, _ in layouts}
    assert len({d.doc_id for d in docs}) == 200
    assert all(d.holdout_template and not d.noisy for d in docs)


def test_every_document_is_swedish():
    english = re.compile(r"\b(the|and|of|Invoice|Date|Total|Patient name|Applicant)\b")
    for d in swedish_probe.load():
        assert re.search(r"[åäöÅÄÖ]", d.text) and not english.search(d.text), d.doc_id


def test_no_full_personal_identity_number():
    docs = swedish_probe.load()
    assert not any(re.search(r"\b(19|20)\d{6}-\d{4}\b", d.text) for d in docs)
    assert sum("Personnummer: " in d.text for d in docs) == 75
    assert all(re.search(r"Personnummer: \d{8}-XXXX\n", d.text) for d in docs
               if "Personnummer" in d.text)


def test_a_changed_probe_isnt_measured(monkeypatch):
    monkeypatch.setattr(swedish_probe, "PROBE_SHA256", "0" * 64)
    with pytest.raises(ValueError):
        swedish_probe.load()
    assert evaluate_swedish_probe(object(), 0.9)["measured"] is False


def test_no_dataset_reads_the_probe():
    for module in ("build.py", "combined.py", "synthetic.py"):
        assert "swedish_probe" not in Path("ml/datasets", module).read_text()
    dataset = build(seed=42, n_train=200, n_val=50, n_test=50)
    templates = {d.template for split in (dataset.train, dataset.validation, dataset.test)
                 for d in split}
    assert not any(t.startswith("probe_") for t in templates)


class Always:
    """A classifier that gives every document the same label with the same confidence."""

    labels = list(LABELS)

    def __init__(self, label: str, confidence: float) -> None:
        self.label, self.confidence = label, confidence

    def predict_proba(self, texts):
        proba = np.full((len(texts), len(self.labels)),
                        (1 - self.confidence) / (len(self.labels) - 1))
        proba[:, self.labels.index(self.label)] = self.confidence
        return proba


def test_letters_accepted_with_confidence_count_against_the_gate():
    result = evaluate_swedish_probe(Always("correspondence", 0.99), 0.971)
    assert result["measured"] and result["sha256"] == swedish_probe.PROBE_SHA256
    assert result["auto_accepted_wrong"] == 200
    assert result["by_type"]["invoice"]["auto_accepted_wrong"] == 50


def test_documents_sent_to_review_dont_count():
    result = evaluate_swedish_probe(Always("correspondence", 0.6), 0.971)
    assert result["auto_accepted"] == result["auto_accepted_wrong"] == 0


def test_the_probe_gate_is_checked_only_when_it_was_run():
    assert swedish_probe.GATE not in [g["name"] for g in check_gates({})["results"]]
    assert swedish_probe.GATE in check_gates({swedish_probe.GATE: 1}, probe=True)["failed"]
    assert swedish_probe.GATE not in check_gates({swedish_probe.GATE: 0}, probe=True)["failed"]
    assert swedish_probe.GATE in check_gates({}, probe=True)["failed"]  # not measured


def test_the_gates_file_names_the_probe_and_its_sources():
    spec = json.loads(GATES_FILE.read_text())
    assert spec["swedish_probe_sources"] == list(swedish_probe.APPLIES_TO)
    assert [g["name"] for g in spec["swedish_probe_gates"]] == [swedish_probe.GATE]


def test_the_report_shows_the_probe():
    from ml.evaluation.report import _swedish_probe

    assert _swedish_probe({}) == []
    result = evaluate_swedish_probe(Always("invoice", 0.99), 0.971)
    text = "\n".join(_swedish_probe({"swedish_probe": result}))
    assert "Swedish shortcut probe" in text and "| invoice | 50 | 50 |" in text
    assert "Not measured" in "\n".join(_swedish_probe({"swedish_probe": {"measured": False}}))
