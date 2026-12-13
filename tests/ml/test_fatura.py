"""FATURA: split, gold derivation, OCR cache and evaluation.

All inputs are synthetic: the archive, images and annotations here are made up, and no
third-party data is stored in the repository.
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

from ml.datasets import fatura
from ml.datasets.cuad import ExternalDocument
from ml.datasets.sources import SOURCES
from ml.evaluation import external_eval, external_report
from ml.extraction.extractor import RuleBasedExtractor
from ml.preprocessing import ocr
from scripts import ocr_external

SPLIT = "train_inds = [1, 3]\ndev_inds = [2]\ntest_inds = dev_inds\n"

# --- split ------------------------------------------------------------------------------


def test_the_published_split_format_is_read_without_evaluating_it():
    assert fatura.template_split(SPLIT) == {"train": [1, 3], "test": [2]}
    assert fatura.template_split("train_inds = [4]\ntest_inds = [5, 6]\n")["test"] == [5, 6]


def test_overlapping_or_missing_test_templates_are_refused():
    with pytest.raises(ValueError, match="overlap"):
        fatura.template_split("train_inds = [1, 2]\ntest_inds = [2]\n")
    with pytest.raises(ValueError, match="no test templates"):
        fatura.template_split("train_inds = [1]\ntest_inds = __import__('os')\n")


def test_the_training_sample_is_fixed_and_per_template():
    names = [f"Template{t}_Instance{i}.jpg" for t in (1, 2, 3) for i in range(30)]
    sample = fatura.train_sample(names, [1, 3])
    assert sample == fatura.train_sample(list(reversed(names)), [1, 3])
    per_template = {t: sum(fatura.parse_name(n).template == t for n in sample) for t in (1, 2, 3)}
    assert per_template == {1: fatura.TRAIN_SAMPLE_PER_TEMPLATE, 2: 0,
                            3: fatura.TRAIN_SAMPLE_PER_TEMPLATE}


# --- gold derivation ----------------------------------------------------------------------


@pytest.mark.parametrize(("text", "expected"), [
    ("Invoice Date: 14-Apr-2022", ("2022-04-14", None)),
    ("Date: 03-Mar-2002", ("2002-03-03", None)),
    ("Due Date : 19-Mar-2002", ("2002-03-19", None)),
    ("Due Date : 31-Feb-2002", (None, "invalid_date")),
    ("Due Date : 19-Foo-2002", (None, "not_a_date")),
    ("Payable by 19-Mar-2002", (None, "unrecognised_label")),
])
def test_gold_dates(text, expected):
    assert fatura.gold_date(text) == expected


@pytest.mark.parametrize(("text", "expected"), [
    ("INVOICE # INV/78-64/532", ("INV/78-64/532", None)),
    ("INVOICE ID 5Y3M7d-590", ("5Y3M7d-590", None)),
    ("Invoice number 3125-883", ("3125-883", None)),
    ("Order 3125-883", (None, "unrecognised_label")),
    ("INVOICE # INV 78", (None, "unrecognised_label")),  # two tokens: not one number
])
def test_gold_invoice_numbers(text, expected):
    assert fatura.gold_number(text) == expected


@pytest.mark.parametrize(("text", "expected"), [
    ("TOTAL : 870.74 USD", ("870.74", "USD", None)),
    ("BALANCE DUE : 1,148.28 EUR", ("1148.28", "EUR", None)),
    ("TOTAL : 1377.77 $", ("1377.77", None, "dollar_sign_only")),
    ("TOTAL : 12.00", ("12.00", None, "no_currency")),
    ("DUE_AMOUNT : 240.38 $", (None, None, "unrecognised_label")),
])
def test_gold_totals_and_currencies(text, expected):
    assert fatura.gold_total(text) == expected


def _annotation(**classes):
    return {k: {"bbox": [[0, 0], [1, 1]], "text": v} for k, v in classes.items()} | {
        "OTHER": {"text": "stale text of the original template"}, "TABLE": [], "LOGO": {}}


def test_gold_values_their_printed_form_and_exclusions():
    fields, printed, excluded = fatura.gold(_annotation(
        NUMBER="INVOICE # INV/78-64/532", DATE="Invoice Date: 14-Apr-2022",
        SELLER_NAME="Berg, Ward and Wright", TOTAL="TOTAL : 870.74 $"))
    assert fields == {"invoice_number": "INV/78-64/532", "invoice_date": "2022-04-14",
                      "vendor_name": "Berg, Ward and Wright", "total_amount": "870.74"}
    assert printed["invoice_date"] == "14-Apr-2022"
    assert excluded == {"due_date": "no_annotation", "currency": "dollar_sign_only"}


def test_a_seller_name_over_several_lines_is_not_scored():
    _, _, excluded = fatura.gold(_annotation(SELLER_NAME="Berg, Ward\nand Wright"))
    assert excluded["vendor_name"] == "not_a_single_line"


# --- archive, OCR cache and loading ----------------------------------------------------


def _archive(tmp_path, templates=(1, 2, 3), per_template=2):
    path = tmp_path / "fatura" / "FATURA2.zip"
    path.parent.mkdir()
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(fatura.SPLIT_FILE, SPLIT)
        for t in templates:
            for i in range(per_template):
                name = f"Template{t}_Instance{i}"
                z.writestr(f"{fatura.IMAGES}{name}.jpg", f"image {t}/{i}".encode())
                z.writestr(f"{fatura.ANNOTATIONS}{name}.json", json.dumps(_annotation(
                    NUMBER=f"INVOICE # INV-{t}{i}00", TOTAL=f"TOTAL : {t}{i}.50 EUR")))
    return path


def _write_cache(archive, split, records, **header):
    path = fatura.ocr_path(archive, split)
    path.parent.mkdir(exist_ok=True)
    head = {"kind": "header", "archive_sha256": "x", "engine": "tesseract 0", "language": "eng",
            "psm": 3, "reader": "test"} | header
    path.write_text("\n".join(json.dumps(r) for r in [head, *records]) + "\n")


def _records(archive, split, text=lambda name: f"Invoice number INV-{name}"):
    with zipfile.ZipFile(archive) as z:
        return [{"image": n, "sha256": hashlib.sha256(z.read(fatura.IMAGES + n)).hexdigest(),
                 "text": text(n), "confidence": 0.9} for n in fatura.split_images(z, split)]


def test_load_joins_gold_values_with_the_cached_ocr_text(tmp_path):
    archive = _archive(tmp_path)
    _write_cache(archive, "test", _records(archive, "test"))
    split = fatura.load(archive)
    assert [d.doc_id for d in split.test] == ["fatura-t2-i0", "fatura-t2-i1"]
    doc = split.test[0]
    assert doc.fields == {"invoice_number": "INV-2000", "total_amount": "20.50", "currency": "EUR"}
    assert doc.page_confidences == [0.9] and doc.group == "template-2"
    assert doc.text == "Invoice number INV-Template2_Instance0.jpg"  # OCR text, not OTHER
    assert split.manifest["test"]["templates"] == [2]
    assert split.manifest["test"]["gold"]["currency"] == 2


def test_load_refuses_a_missing_incomplete_or_stale_ocr_cache(tmp_path):
    archive = _archive(tmp_path)
    with pytest.raises(FileNotFoundError, match="external-ocr"):
        fatura.load(archive)
    records = _records(archive, "test")
    _write_cache(archive, "test", records[:1])
    with pytest.raises(ValueError, match="doesn't cover"):
        fatura.load(archive)
    _write_cache(archive, "test", [records[0], records[1] | {"sha256": "0" * 64}])
    with pytest.raises(ValueError, match="different image"):
        fatura.load(archive)


def test_the_ocr_script_writes_a_cache_the_loader_accepts(tmp_path, monkeypatch):
    archive = _archive(tmp_path)
    read = []

    def fake_extract(data, *, language="", render_previews=True):
        read.append((data, language))
        assert render_previews is False
        tokens = [ocr.Token("text", 0, 4, (0, 0, 0.1, 0.1), 0.42)]
        return [ocr.Page(1, f"text of {data.decode()}", "ocr", 10, 10, tokens, 0.8)]

    # Threads instead of processes, so the patched OCR is the one used.
    monkeypatch.setattr(ocr_external, "ProcessPoolExecutor", ThreadPoolExecutor)
    monkeypatch.setattr(ocr.subprocess, "run", None)  # nothing may call Tesseract here
    monkeypatch.setattr(ocr_external.ocr, "extract_image", fake_extract)
    monkeypatch.setattr(ocr_external.ocr, "tesseract_version", lambda: "tesseract test")
    monkeypatch.setattr(ocr_external.ocr, "language_data", lambda language: {"eng": "e", "swe": "s"})
    monkeypatch.setattr(ocr_external, "LANGUAGE", "eng")  # the pool's initializer sets it; restored after
    out = ocr_external.run("fatura", archive, "test", workers=2, language="eng+swe")
    header, records = fatura.read_ocr(out)
    assert sorted(records) == ["Template2_Instance0.jpg", "Template2_Instance1.jpg"]
    assert header["engine"] == "tesseract test" and header["images"] == 2
    assert header["language"] == "eng+swe" and [lang for _, lang in read] == ["eng+swe"] * 2
    assert header["language_data"] == {"eng": "e", "swe": "s"}
    doc = fatura.load(archive).test[0]
    assert doc.text == "text of image 2/0"
    assert doc.page_words == [[(0, 4, 0.42)]]  # each word's span and confidence, for the hints
    assert doc.page_boxes == [[(0, 4, (0, 0, 0.1, 0.1))]]  # and its place on the page


def test_an_image_ocr_cannot_open_is_recorded_as_an_empty_page():
    record = ocr_external.read(("Template1_Instance0.jpg", b"not an image"))
    assert record["text"] == "" and record["confidence"] is None
    assert "cannot open image" in record["error"]


# --- evaluation and report ----------------------------------------------------------------


INVOICE = "INVOICE\nInvoice number {number}\nTOTAL : {total} EUR\n"


def _doc(number, total, gold, group="template-2", printed=None):
    return ExternalDocument(f"d-{number}", "fatura", "invoice",
                            [INVOICE.format(number=number, total=total)], gold, [], {},
                            page_confidences=[0.95], printed=printed or {}, group=group)


class FakeClassifier:
    labels = ["invoice", "correspondence"]

    def predict_proba(self, texts):
        return np.array([[0.99, 0.01]] + [[0.6, 0.4]] * (len(texts) - 1))


def test_fields_other_than_dates_are_scored_and_ocr_misreads_are_visible():
    docs = [
        _doc("INV-100", "10.50", {"invoice_number": "INV-100", "total_amount": "10.50"},
             printed={"invoice_number": "INV-100"}),
        # The OCR read O for 0: the printed value isn't in the text, so no rule could find it.
        _doc("INV-1O1", "11.50", {"invoice_number": "INV-101", "total_amount": "11.50"},
             printed={"invoice_number": "INV-101"}),
    ]
    out = external_eval.extract(docs, RuleBasedExtractor(), 0.5,
                                ["invoice_number", "total_amount", "iban"])["fields"]
    number = out["invoice_number"]
    assert number["scores"]["recall"] == 0.5 and number["wrong_unflagged"] == 1
    assert number["correct_flagged"] == 0
    assert number["wrong_day_month_swapped"] is None  # only dates can be swapped
    assert number["printed_value_in_text"] == {"docs": 2, "found": 1, "rate": 0.5}
    assert out["total_amount"]["scores"]["f1"] == 1.0
    assert out["iban"]["gold"] == 0 and out["iban"]["predicted_on_docs_without_gold"] == 0


def test_results_are_reported_per_layout_and_rendered():
    docs = [_doc("INV-100", "10.50", {"invoice_number": "INV-100"}, group="template-2"),
            _doc("INV-200", "20.50", {"invoice_number": "INV-999"}, group="template-10")]
    results = external_eval.evaluate(docs, FakeClassifier(), RuleBasedExtractor(),
                                     {"classification": 0.95, "field": 0.5},
                                     ["invoice_number", "iban"])
    groups = results["by_group"]
    assert list(groups) == ["template-2", "template-10"]  # numeric order, not text order
    assert groups["template-2"] == {"n": 1, "classified_correctly": 1, "auto_accepted": 1,
                                    "fields_correct": {"invoice_number": [1, 1]}}
    assert groups["template-10"]["fields_correct"] == {"invoice_number": [0, 1]}
    results["extraction_given_type"]["fields"]["iban"]["predicted_on_docs_without_gold"] = 3
    source = SOURCES["fatura"]
    md = external_report.render({
        "source": {k: getattr(source, k) for k in
                   ("name", "title", "homepage", "license", "license_url", "sha256", "citation")},
        "label": "invoice",
        "model": {"name": "m", "version": "1", "dataset_version": "synthetic",
                  "extractor_version": "rules-9.9.9"},
        "split": {"description": "held-out templates", "name": "test", "n": 2, "excluded": {},
                  "manifest": {"test": {"ocr": {"reader": "r", "engine": "tesseract 9",
                                                "language": "eng", "psm": 3}}}},
        "synthetic_reference": {"class_recall": 1.0, "fields": {}},
        "results": results,
    })
    for text in ("an invoice", "### Fields", "## Results per layout", "tesseract 9",
                 "`iban` on 3 documents", "FATURA has no IBANs", "10 layouts"):
        assert text in md
    assert "### Parties" not in md


def test_correct_values_the_ocr_was_unsure_of_count_as_flagged():
    doc = _doc("INV-100", "10.50", {"invoice_number": "INV-100"})
    text = doc.pages[0]
    start = text.index("INV-100")
    doc.page_words = [[(start, start + 7, 0.3)]]
    number = external_eval.extract([doc], RuleBasedExtractor(), 0.5,
                                   ["invoice_number"])["fields"]["invoice_number"]
    assert number["scores"]["recall"] == 1.0 and number["correct_flagged"] == 1
