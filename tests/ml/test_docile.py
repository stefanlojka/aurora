"""DocILE: gold values, split, stored reading, counting and the way through the application.

All inputs are invented: no third-party data is stored in the repository.
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from types import SimpleNamespace

import pytest

from ml.datasets import docile
from ml.datasets.sources import SOURCES
from ml.evaluation import docile_eval as E
from scripts import evaluate_docile, fetch_datasets, ocr_external
from workers.inference.engine import LoadedModel

# --- gold values ------------------------------------------------------------------------


@pytest.mark.parametrize(("text", "expected"), [
    ("03/04/97", "1997-03-04"), ("3-4-2016", "2016-03-04"), ("03/04/29", "2029-03-04"),
    ("03/04/30", "1930-03-04"), ("Dec 19, 1997", "1997-12-19"), ("DEC19/97", "1997-12-19"),
    ("Sept. 7th, 2001", "2001-09-07"), ("12-Dec-97", "1997-12-12"), ("7 March 1999.", "1999-03-07"),
    ("2020-02-29", "2020-02-29"), ("June 5 '98", "1998-06-05"),
    ("25/12/1997", None), ("02/30/1997", None), ("March 1997", None), ("03/04", None), ("3/4/9999", None),
    ("03/04-97", None), ("Net 30", None),
])
def test_dates_are_month_first_and_complete_or_not_scored(text, expected):
    assert docile.gold_date(text) == expected


@pytest.mark.parametrize(("text", "expected"), [
    ("$1,234.50", "1234.50"), ("$ 12.00", "12.00"), ("USD 12.00", "12.00"), ("12.00 $", "12.00"),
    ("$\u03011,200", "1200.00"), ("US$7.25", "7.25"), ("950", "950.00"),
    ("1234.5", None), ("$-9.00", None), ("12,34", None), ("99.999.99", None), ("9.00CR", None), ("", None),
])
def test_amounts_are_exact_or_not_scored(text, expected):
    assert docile.gold_amount(text) == expected


@pytest.mark.parametrize(("text", "expected"), [
    ("$", "USD"), ("$\u0301", "USD"), ("usd", "USD"), ("GBP", "GBP"), ("DOLLARS", None), ("$9.99", None)])
def test_currencies_are_codes_or_a_lone_dollar_sign(text, expected):
    assert docile.gold_currency(text) == expected


def test_numbers_and_ibans():
    assert docile.gold_number("inv 12-a") == "INV12-A" and docile.gold_number("NONE") is None
    assert docile.gold_iban("de89 3704 0044 0532 0130 00") == "DE89370400440532013000"
    assert docile.gold_iban("DE88 3704 0044 0532 0130 00") is None and docile.gold_iban("12") is None


def test_a_field_is_scored_only_with_exactly_one_value():
    fields, printed, excluded = docile.gold([
        ("document_id", "A 1"), ("document_id", "a1"), ("vendor_name", "Acme  Inc"),
        ("vendor_name", "Other Inc"), ("amount_due", "$5.00"), ("amount_total_gross", "5.00"),
        ("date_issue", "soon"), ("order_id", "77")])
    assert fields == {"invoice_number": "A1", "total_amount": "5.00"}
    assert printed == {"invoice_number": "A 1", "total_amount": "$5.00"}
    assert excluded == {"vendor_name": "conflicting_values", "invoice_date": "unparsed",
                        "due_date": "no_label", "currency": "no_label", "iban": "no_label"}


def test_an_amount_due_that_differs_from_the_total_is_not_scored():
    assert docile.gold([("amount_due", "85.00"), ("amount_total_gross", "100.00")])[2][
        "total_amount"] == "conflicting_values"


# --- archive and stored reading -----------------------------------------------------------


def _archive(path, test=("t1", "t2"), train=("d1",)):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("val.json", json.dumps(test))
        z.writestr("train.json", json.dumps(train))
        for name in {*test, *train}:
            z.writestr(f"pdfs/{name}.pdf", f"pdf of {name}")
            z.writestr(f"annotations/{name}.json", json.dumps({
                "field_extractions": [
                    {"fieldtype": "amount_due", "text": "$85.00", "page": 0, "bbox": [0, 0, 1, 1]},
                    {"fieldtype": "amount_total_gross", "text": "$100.00", "page": 0, "bbox": [0, 0, 1, 1]},
                    {"fieldtype": "document_id", "text": "A-1", "page": 0, "bbox": [0, 0, 1, 1]}],
                "metadata": {"source": "pif", "document_type": "tax_invoice", "cluster_id": 3}}))
    return path


def _reading(path, names=("t1", "t2"), blob="pdf of {}"):
    page = {"page_number": 1, "method": "ocr", "text": "Invoice A-1", "confidence": 0.9, "tokens": []}
    records = [{"doc": n, "sha256": hashlib.sha256(blob.format(n).encode()).hexdigest(), "pages": [page],
                "seconds": 1.5} for n in names]
    path.parent.mkdir(exist_ok=True)
    path.write_text("\n".join(map(json.dumps, [{"kind": "header", "source": "docile", "split": "test",
                                                "workers": 4, "engine": "x"}, *records])) + "\n")


def test_doc_iles_validation_split_is_the_test_split(tmp_path):
    archive = _archive(tmp_path / "a.zip")
    _reading(docile.ocr_path(archive, "test"))
    docs, manifest = docile.load(archive)
    assert [d.doc_id for d in docs] == [docile.doc_id("t1"), docile.doc_id("t2")]
    assert docs[0].fields == {"invoice_number": "A-1"} and docs[0].cluster == 3
    assert manifest["n"] == 2 and manifest["layouts"] == 1 and manifest["gold"]["invoice_number"] == 2
    assert manifest["excluded"]["total_amount:conflicting_values"] == 2
    assert manifest["ocr"] == {"workers": 4, "engine": "x"}
    assert docile.totals(archive, "test")[docs[0].doc_id] == ({"85.00"}, {"100.00"})


def test_a_reading_of_other_documents_or_files_is_refused(tmp_path):
    archive = _archive(tmp_path / "a.zip")
    path = docile.ocr_path(archive, "test")
    with pytest.raises(FileNotFoundError, match="external-docile-ocr"):
        docile.load(archive)
    _reading(path, names=("t1",))
    with pytest.raises(ValueError, match="doesn't cover"):
        docile.load(archive)
    _reading(path, blob="another {}")
    with pytest.raises(ValueError, match="different file"):
        docile.load(archive)


def test_overlapping_splits_are_refused_and_the_trial_uses_training_documents(tmp_path, monkeypatch):
    with zipfile.ZipFile(_archive(tmp_path / "bad.zip", train=("t1",))) as z, pytest.raises(ValueError):
        docile.names(z, "test")
    monkeypatch.setattr(docile, "TRIAL", 2)
    with zipfile.ZipFile(_archive(tmp_path / "a.zip", train=("d1", "d2", "d3"))) as z:
        assert len(docile.names(z, "trial")) == 2 and set(docile.names(z, "trial")) <= {"d1", "d2", "d3"}


def test_the_archive_is_pinned_but_never_downloaded(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="only https"):
        fetch_datasets.fetch(SOURCES["docile"], tmp_path)
    (tmp_path / "docile").mkdir()
    _archive(tmp_path / "docile" / SOURCES["docile"].archive)
    with pytest.raises(SystemExit, match="not the pinned one"):
        ocr_external.run_docile(tmp_path, "test", 1)


def test_the_reading_uses_the_workers_settings():
    from app.core.config import Settings

    defaults = {k: f.default for k, f in Settings.model_fields.items()}
    assert {
        "timeout": defaults["ocr_timeout_seconds"], "second_language": defaults["ocr_second_language"],
        "total_timeout": defaults["ocr_task_timeout_seconds"] - 15.0, "max_pages": defaults["max_pdf_pages"],
        "check_text_layers": defaults["ocr_check_text_layers"]} == ocr_external.PRODUCTION


def test_a_document_that_cannot_be_read_is_kept_as_failed():
    record = ocr_external.read_as_uploaded(("x", b"not a pdf"))
    assert record["pages"] == [] and "cannot open PDF" in record["error"] and record["seconds"] >= 0


def test_overlap_is_the_same_file_or_the_same_first_page():
    page = "Order for WXYZ television, spots in week " * 5
    docs = [("a", "h1", "x"), ("b", "h2", page.upper()), ("c", "h3", "short"), ("d", "h4", page + "1")]
    assert docile.overlaps(docs, [("h1", "y"), ("h9", page), ("h8", "short")]) == {"a", "b"}


# --- counting ---------------------------------------------------------------------------


def _record(**kwargs):
    return {"doc_id": "x", "source": "pif", "document_type": "tax_invoice", "seconds": 2.0, "error": None,
            "pages": [{"method": "ocr", "picture": None}], "in_text": {}, "label": "invoice",
            "accepted": True, "review": False, "reasons": [], "fields": {}, "routed": {},
            "two_totals": None} | kwargs


def test_outcomes():
    assert E.outcome("invoice_number", "A1", "a 1", False) == "correct_unflagged"
    assert E.outcome("vendor_name", "Acme Inc", "Acme", False) == "wrong_unflagged"
    assert E.outcome("vendor_name", "Acme Inc", "Acme", True) == "wrong_flagged"
    assert E.outcome("vendor_name", "Acme Inc", None, True) == "missing"


def test_the_summary_counts_types_fields_and_reviews():
    right = {"invoice_number": "correct_unflagged"}
    r = E.summarize([
        _record(fields=right, routed=right),
        _record(fields=right, routed=right, review=True, reasons=["due_date: field_likely_missed"]),
        _record(fields={"invoice_number": "wrong_unflagged"}, routed={"invoice_number": "wrong_flagged"},
                label="contract", source="ucsf", two_totals="gross_unflagged"),
        _record(fields={"invoice_number": "missing"}, routed={"invoice_number": "missing"}, label=None,
                accepted=False, review=True, reasons=["failed"], error="broken", pages=[]),
    ])
    assert r["type"]["failed"] == 1 and r["type"]["accepted_as_another_type"]["count"] == 1
    assert r["type"]["recognised"]["rate"] == 0.5
    number = r["fields"]["invoice_number"]
    assert number["labelled"] == 4 and number["correct"]["count"] == 2
    assert number["wrong_unflagged"]["count"] == 1 and number["outcomes"]["missing"] == 1
    assert r["fields_with_all_flags"]["all"]["wrong_unflagged"]["count"] == 0
    reviews = r["reviews"]
    assert reviews["unnecessary"]["count"] == 1 and reviews["sent_to_review"]["count"] == 2
    assert reviews["without_review"] == 2 and reviews["without_review_and_something_labelled_wrong"] == 1
    assert r["two_different_totals"] == {"gross_unflagged": 1}
    assert r["by_source"]["ucsf"]["type"]["documents"] == 1
    assert r["reading"]["failed_documents"] == {"broken": 1}


def test_a_share_without_hits_has_no_interval():
    assert E.share([_record()] * 5, lambda _: (0, 1))["ci95"] is None
    assert E.share([_record(seconds=i) for i in range(20)], lambda r: (r["seconds"] % 2, 1))["ci95"]


def test_the_audit_draws_the_same_errors_every_time():
    records = [_record(doc_id=f"d{i}", fields={"iban": "missing", "currency": "correct_flagged",
                                               "vendor_name": "wrong_unflagged"}) for i in range(60)]
    drawn = E.audit_sample(records)
    assert len(drawn) == E.AUDIT and drawn == E.audit_sample(records[::-1])
    assert {v for _, _, v in drawn} == {"missing", "wrong_unflagged"}


# --- the way through the application ----------------------------------------------------


TEXT = """Acme Printing Inc
INVOICE
Invoice Number: INV-2041
Invoice Date: 2016-03-14
Total Due: USD 1,200.00
"""


def _document(**kwargs):
    fields, printed, excluded = docile.gold([
        ("document_id", "INV-2041"), ("date_issue", "March 14, 2016"), ("amount_due", "$1,200.00")])
    page = {"page_number": 1, "method": "ocr", "text": TEXT, "confidence": 0.95, "tokens": []}
    return docile.DocileDocument(**{
        "doc_id": "x", "source": "pif", "document_type": "order", "cluster": 1, "fields": fields,
        "printed": printed, "excluded": excluded, "pages": [page], "seconds": 1.0} | kwargs)


def _model(label, confidence):
    classifier = SimpleNamespace(predict=lambda _t: (label, confidence, {label: confidence}, 0.1))
    return LoadedModel("m", "document-classifier", "x", "y", 0.97, 0.475, classifier)


def test_fields_are_measured_with_the_type_given_and_reviews_with_the_predicted_one():
    r = evaluate_docile.judge(_model("contract", 0.99), _document(), (set(), set()))
    assert r["label"] == "contract" and r["accepted"]
    assert set(r["fields"]) == {"invoice_number", "invoice_date", "total_amount"}
    assert all(v.startswith("correct") for v in r["fields"].values())
    assert "contract_number: field_missing" in r["reasons"] and r["review"]
    assert r["in_text"] == {"invoice_number": True, "invoice_date": False, "total_amount": False}


def test_which_of_two_totals_was_taken():
    doc = _document(excluded={"total_amount": "conflicting_values"})
    model = _model("invoice", 0.99)
    assert evaluate_docile.judge(model, doc, ({"1200.00"}, {"1400.00"}))["two_totals"].startswith("amount_due")
    assert evaluate_docile.judge(model, doc, ({"1.00"}, {"1200.00"}))["two_totals"].startswith("gross")
    assert evaluate_docile.judge(model, doc, ({"1.00"}, {"2.00"}))["two_totals"].startswith("neither")


def test_a_failed_document_counts_as_missing_everything_and_needs_a_person():
    r = evaluate_docile.judge(_model("invoice", 0.99), _document(pages=[], error="broken"), (set(), set()))
    assert r["label"] is None and r["review"] and set(r["fields"].values()) == {"missing"}


def test_the_report_quotes_nothing_from_a_document(tmp_path):
    record = evaluate_docile.judge(_model("invoice", 0.99), _document(), (set(), set()))
    report = {"results": E.summarize([record]), "model": {"version": "x", "extractor_version": "rules"},
              "split": {"n": 1, "layouts": 1, "ocr": {"workers": 4}}}
    text = evaluate_docile.render(report) + json.dumps(report)
    assert "INV-2041" not in text and "Acme" not in text and "1200" not in text
    with pytest.raises(SystemExit):
        evaluate_docile.main(["--split", "trial"])
