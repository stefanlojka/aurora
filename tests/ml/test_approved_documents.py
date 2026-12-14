"""Training on approved documents: no names in the model, and an honest report (invented data)."""

import io
import json
import re

import joblib
import pytest

from ml.datasets.build import build
from ml.datasets.combined import APPROVED, SYNTHETIC, source_of
from ml.evaluation.report import render_report
from ml.training import approved_documents, train_classifier
from ml.training.fitting import fit

SIZES = {"n_train": 300, "n_val": 100, "n_test": 60}
NAMES = ["Wrenna Quillfeather", "Tobrik Zandermoot", "Yselda Vornhagen", "Pellam Druxberry",
         "Corvina Jaskelund", "Hadrik Mosswhistle"]


def _page(i: int, name: str, physician: str) -> str:
    return (f"OCCUPATIONAL HEALTH NOTE {i}\n"
            f"Employee concerned: {name}\n"
            f"Seen at the clinic by {physician}, who wrote this note.\n"
            f"The employee {name.lower()} should rest at home for {i + 3} days and may then return "
            "to work without any restriction.")


@pytest.fixture(scope="module")
def export(tmp_path_factory):
    """Twelve approved certificates of one new layout, as `app.cli export-feedback` writes them.
    Every name is on several pages, also in lower case."""
    path = tmp_path_factory.mktemp("feedback") / "feedback.jsonl"
    with path.open("w") as fh:
        for i in range(12):
            name, physician = NAMES[i % 4], NAMES[4 + i % 2]
            fh.write(json.dumps({
                "document_id": f"{i:08d}-aaaa", "label": "medical_certificate",
                "fields": {"patient_name": name, "physician_name": physician, "issue_date": None},
                "pages": [_page(i, name, physician)]}) + "\n")
        fh.write(json.dumps({"document_id": "99999999-aaaa", "label": "memo",
                             "pages": ["x" * 80]}) + "\n")
    return path


@pytest.fixture(scope="module")
def dataset(export):
    return build(seed=5, feedback=export, **SIZES)


def test_no_approved_name_is_among_the_words_of_the_model(dataset):
    clf, raw, exclude = fit(dataset.train, dataset.validation)
    words = {w for term in raw.model.steps[0][1].transformer_list[0][1].vocabulary_
             for w in term.split()}
    tokens = {t.lower() for name in NAMES for t in name.split()}
    assert tokens <= exclude and not tokens & words
    assert "clinic" in words  # the layout's ordinary words are learned
    buffer = io.BytesIO()
    joblib.dump(clf, buffer)
    assert not [t for t in tokens if t.encode() in buffer.getvalue()]


def test_without_approved_documents_nothing_is_filtered_or_reported():
    plain = build(seed=5, **SIZES)
    assert {source_of(d) for d in plain.train} == {SYNTHETIC}
    assert fit(plain.train, plain.validation)[2] is None
    assert approved_documents.evaluate(plain) is None


def test_every_approved_document_is_judged_once_by_a_model_that_has_not_seen_it(dataset,
                                                                                monkeypatch):
    fitted, judged = [], []
    approved = {d.doc_id for d in dataset.train if source_of(d) == APPROVED}

    def fake_fit(train, validation, **options):
        assert validation is dataset.validation and options == {"calibrate_on": "synthetic",
                                                                "method": "temperature"}
        fitted.append({d.doc_id for d in train})
        return len(fitted) - 1, None, None

    def fake_measure(model, threshold, documents, label):
        judged.append((model, [d.doc_id for d in documents]))
        assert label == "medical_certificate" and threshold == 0.9
        return {"documents": len(documents), "flagged": 1, "right": 1, "accepted_wrong": 0}

    monkeypatch.setattr(approved_documents, "fit", fake_fit)
    monkeypatch.setattr(approved_documents, "measure", fake_measure)
    monkeypatch.setattr(approved_documents, "select_classification_threshold",
                        lambda _clf, _validation: ({"threshold": 0.9}, None, None))
    result = approved_documents.evaluate(dataset, calibrate_on="synthetic", method="temperature")

    assert len(fitted) == 1 + 5 and not fitted[0] & approved
    for model, ids in judged:
        assert not fitted[model] & set(ids)
        # The rest of the training data is the same.
        assert fitted[model] - approved == fitted[0]
        assert model == 0 or fitted[model] & approved == approved - set(ids)
    for chosen in ([ids for m, ids in judged if m == 0], [ids for m, ids in judged if m]):
        assert sorted(i for ids in chosen for i in ids) == sorted(approved)
    assert result == {"documents": 12, "groups": 5, "types": {"medical_certificate": {
        "documents": 12, "without": {"flagged": 5, "right": 5, "accepted_wrong": 0},
        "with": {"flagged": 5, "right": 5, "accepted_wrong": 0}}}}


def test_the_groups_do_not_depend_on_the_order_of_the_export(dataset):
    approved = [d for d in dataset.train if source_of(d) == APPROVED]
    ids = [[d.doc_id for d in g] for g in approved_documents.deal(approved)]
    assert ids == [[d.doc_id for d in g] for g in approved_documents.deal(approved[::-1])]
    assert sorted(len(g) for g in ids) == [2, 2, 2, 3, 3]
    assert len(approved_documents.deal(approved[:2])) == 2  # no empty groups


def test_the_package_reports_counts_and_no_names(export, tmp_path, capsys):
    sizes = ["--n-train", "300", "--n-val", "100", "--n-test", "60"]
    assert train_classifier.main(["--version", "9.9.9", "--seed", "5", "--out", str(tmp_path),
                                  "--feedback", str(export), *sizes]) == 0
    package = tmp_path / "document-classifier" / "9.9.9"
    evaluation = json.loads((package / "evaluation.json").read_text())
    metadata = json.loads((package / "metadata.json").read_text())
    types = evaluation["approved_documents"]["types"]
    assert types["medical_certificate"]["documents"] == 12
    assert metadata["training_sources"] == ["synthetic", "approved"]
    report = (package / "evaluation_report.md").read_text()
    assert "12 of 13 exported documents" in report and "unknown_label: 1" in report
    assert "Treat this model as confidential" in report
    printed = capsys.readouterr().out
    assert "approved documents: 12 of 13 used" in printed
    texts = [printed, *(p.read_text() for p in package.iterdir() if p.suffix != ".joblib")]
    names = re.compile("|".join(w for name in NAMES for w in name.split()), re.IGNORECASE)
    assert len(texts) == 4 and not [t for t in texts if names.search(t)]


def test_a_threshold_from_left_out_layouts_is_refused(export, capsys):
    with pytest.raises(SystemExit):
        train_classifier.main(["--feedback", str(export), "--threshold-on", "left-out-layouts"])
    assert "--threshold-on validation" in capsys.readouterr().err


def test_the_report_of_a_model_without_approved_documents_has_no_such_section(tmp_path):
    train_classifier.main(["--version", "9.9.8", "--seed", "5", "--out", str(tmp_path),
                           "--n-train", "300", "--n-val", "100", "--n-test", "60"])
    package = tmp_path / "document-classifier" / "9.9.8"
    evaluation = json.loads((package / "evaluation.json").read_text())
    metadata = json.loads((package / "metadata.json").read_text())
    assert not {"approved_documents", "vocabulary_filter"} & set(evaluation)
    assert "pproved documents" not in render_report(metadata, evaluation, metadata["quality_gates"])
