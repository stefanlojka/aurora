"""The review-load report: which documents are flagged, why, and whether anything was wrong."""
import json
import re
from types import SimpleNamespace

import pytest

from ml.datasets.synthetic import SyntheticDocument
from scripts import measure_reviews as R
from workers.inference.engine import LoadedModel

LETTER = "From: Nordic Office AB\nDate: {date}\n\nSubject: Opening hours\n\nDear customer,\nWe open at nine.\n"


class Always:
    """A classifier that gives every document one type, with one confidence."""

    def __init__(self, label="correspondence", confidence=0.99):
        self.answer = label, confidence, {label: confidence}, 0.1

    def predict(self, _text):
        return self.answer


def model(**answer) -> LoadedModel:
    return LoadedModel(id="m", name="document-classifier", version="9.9.9", dataset_version="d",
                       classification_threshold=0.9, field_threshold=0.4, classifier=Always(**answer))


def letter(date="2026-03-04", noisy=False, **truth) -> SyntheticDocument:
    text = LETTER.format(date=date)
    found = {f.name: f.value for f in R.infer(model(), [(1, text, None)], R.NoOcrArtifact(), "d", "r").fields}
    return SyntheticDocument(doc_id="d", label="correspondence", template="t", pages=[text],
                             fields={k: v for k, v in {**found, **truth}.items() if v}, noisy=noisy)


def test_a_right_document_is_not_flagged():
    judged = R.judge(model(), letter())
    assert judged == {"flagged": False, "reasons": [], "wrong": set(), "faulty": False}


def test_a_warning_on_a_right_value_is_an_unnecessary_review():
    judged = R.judge(model(), letter(date="03/04/2026"))
    assert judged["reasons"] == [("letter_date", "date_order_unknown")]
    assert judged["flagged"] and not judged["faulty"]


def test_the_day_first_setting_is_measured_as_the_worker_applies_it():
    assert not R.judge(model(), letter(date="03/04/2026"), "day-first")["flagged"]
    both_orders = letter(date="03/04/2026")
    both_orders.pages.append("Printed 04/18/2026, valid until 30/09/2026")
    assert R.judge(model(), both_orders, "day-first")["flagged"]
    result = R.measure(model(), {"extractor_version": "rules-x"}, [letter(date="03/04/2026")])
    assert result["groups"]["all"]["flagged"]["nothing_wrong"] == 1
    assert result["with_day_first_setting"]["flagged"]["nothing_wrong"] == 0


def test_a_warning_on_a_wrong_value_is_a_needed_review():
    judged = R.judge(model(), letter(date="03/04/2026", letter_date="2026-03-04"))
    assert judged["wrong"] == {"letter_date"} and judged["flagged"] and judged["faulty"]


def test_an_error_without_a_flag_is_counted():
    judged = R.judge(model(), letter(subject="Something else"))
    assert not judged["flagged"] and judged["wrong"] == {"subject"} and judged["faulty"]


def test_a_wrong_type_is_an_error_even_when_every_value_matches(monkeypatch):
    monkeypatch.setattr(R, "wrong_fields", lambda _expected, _found: set())
    assert R.judge(model(label="application"), letter())["faulty"]


def test_the_validation_rules_take_part():
    # The letter's date lies after the day that stands in for today.
    judged = R.judge(model(), letter(date="2027-05-06"))
    assert ("letter_date", "validation_warning") in judged["reasons"]


def test_a_wrong_type_is_an_error_and_low_confidence_a_reason_of_the_document():
    judged = R.judge(model(label="application", confidence=0.5), letter())
    assert (None, "classification_low_confidence") in judged["reasons"] and judged["faulty"]


@pytest.mark.parametrize(("expected", "found", "wrong"), [
    ({"a": "X"}, {"a": "x "}, set()),
    ({"a": "x"}, {"a": "y"}, {"a"}),
    ({"a": "x"}, {"a": None}, {"a"}),
    ({"a": "x"}, {}, {"a"}),
    ({}, {"a": "x"}, {"a"}),
    ({"a": None}, {"a": None}, set()),
])
def test_wrong_missing_and_invented_values_are_errors(expected, found, wrong):
    assert R.wrong_fields(expected, found) == wrong


def test_every_hint_has_its_own_message():
    # Otherwise two warnings would be counted as one.
    assert len(R.HINT_OF_MESSAGE) == len(R.REVIEW_HINT_MESSAGES)


def test_the_groups_add_up_and_count_documents_once():
    documents = [letter(), letter(date="03/04/2026"), letter(date="04/05/2026"),
                 letter(subject="Something else", noisy=True), letter(date="03/04/2026", letter_date="2026-03-04")]
    result = R.measure(model(), {"extractor_version": "rules-x"}, documents)
    everything, clean, noise = (result["groups"][g] for g in ("all", "clean", "ocr_noise"))
    assert everything["flagged"] == {"nothing_wrong": 2, "something_wrong": 1}
    assert everything["not_flagged"] == {"nothing_wrong": 1, "something_wrong": 1}
    assert everything["unnecessary_by_reasons"] == {"date_order_unknown": 2}
    assert everything["reasons"]["date_order_unknown"] == {
        "documents_nothing_wrong": 2, "documents_something_wrong": 1, "values_right": 2, "values_wrong": 1}
    assert (clean["documents"], noise["documents"]) == (4, 1)
    assert noise["not_flagged"]["something_wrong"] == 1
    assert "**3 of 5 documents (60.0%) are flagged" in R.render(result)


@pytest.fixture
def small_run(monkeypatch, tmp_path):
    """The script on two validation documents. Reading the test split fails."""
    class Dataset:
        version = "d"
        validation = [letter(), letter(date="03/04/2026")]

        @property
        def test(self):
            raise AssertionError("the test split was read")

    monkeypatch.setattr(R, "load", lambda _package: (model(), {"extractor_version": "rules-x"}))
    monkeypatch.setattr(R, "build", lambda **_: Dataset())
    return lambda *options: R.main(["package", "--out", str(tmp_path), *options]), tmp_path


def test_the_check_wants_the_numbers_and_a_text_that_matches_them_if_there_is_one(small_run):
    run, out = small_run
    assert run("--check") == 1 and not list(out.iterdir())
    assert run() == 0 and run("--check") == 0
    report = out / "review-load-9.9.9.md"
    report.write_text(report.read_text().replace("1 of 2 documents", "0 of 2 documents"))
    assert run("--check") == 1
    report.unlink()
    assert run("--check") == 0
    (out / "review-load-9.9.9.json").unlink()
    assert run("--check") == 1


@pytest.mark.parametrize(("path", "change", "problems"), [
    (("groups", "all", "flagged", "nothing_wrong"), 2, 0),  # another machine's rounding
    (("groups", "all", "flagged", "nothing_wrong"), 3, 1),
    (("groups", "all", "flagged", "nothing_wrong"), -3, 1),
    (("groups", "all", "unnecessary_by_reasons", "a new reason"), 2, 0),
    (("groups", "all", "unnecessary_by_reasons", "a new reason"), 3, 1),
    (("with_day_first_setting", "flagged", "nothing_wrong"), 2, 0),
    (("with_day_first_setting", "flagged", "nothing_wrong"), 3, 1),
    (("thresholds", "field"), 0.1, 1),
])
def test_the_check_tolerates_two_documents_and_nothing_else(path, change, problems):
    measured = R.measure(model(), {"extractor_version": "rules-x"}, [letter(), letter(date="03/04/2026")])
    published = json.loads(json.dumps(measured))
    place = published
    for key in path[:-1]:
        place = place[key]
    place[path[-1]] = place.get(path[-1], 0) + change
    assert len(R.differences(published, measured)) == problems


def test_the_check_notices_another_extractor():
    measured = R.measure(model(), {"extractor_version": "rules-x"}, [letter()])
    assert R.differences(measured | {"extractor": "rules-y"}, measured) == [
        "/extractor: published rules-y, measured rules-x"]


def test_another_dataset_is_refused(small_run, monkeypatch):
    run, out = small_run
    monkeypatch.setattr(R, "build", lambda **_: SimpleNamespace(version="other"))
    with pytest.raises(SystemExit, match="builds other"):
        run()
    assert not list(out.iterdir())


@pytest.mark.parametrize(("change", "message"), [
    ({"extractor_version": "rules-0.0.1"}, "rules-0.0.1"),
    ({"environment": {"numpy": "0.0.1"}}, "library versions"),
    ({"environment": {}}, "library versions"),
])
def test_a_package_of_other_code_is_refused_before_it_is_loaded(tmp_path, monkeypatch, change, message):
    from ml import environment as ml_environment

    monkeypatch.setattr(R.joblib, "load", lambda _path: pytest.fail("the package was loaded"))
    (tmp_path / "metadata.json").write_text(json.dumps(
        {"extractor_version": R.EXTRACTOR_VERSION, "environment": ml_environment.current()} | change))
    with pytest.raises(SystemExit, match=re.escape(message)):
        R.load(tmp_path)


def test_the_published_report_is_from_the_current_rules():
    """CI compares every number after training the model. This finds a forgotten report before that."""
    published = json.loads((R.REPORTS / "review-load-1.1.20.json").read_text())
    assert published["extractor"] == R.EXTRACTOR_VERSION
