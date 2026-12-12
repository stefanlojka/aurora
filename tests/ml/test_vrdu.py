"""VRDU: type rule, gold derivation, split, OCR cache and evaluation.

All inputs are invented: no third-party data is stored in the repository.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import zipfile

import numpy as np
import pytest

from ml.datasets import vrdu
from ml.datasets.cuad import ExternalDocument
from ml.evaluation import vrdu_eval
from ml.extraction.extractor import Extraction
from scripts import evaluate_vrdu, ocr_external

# --- type and gold values ---------------------------------------------------------------


@pytest.mark.parametrize(("text", "kind"), [
    ("Station WXYZ\nINVOICE\nInvoice # 12", "invoice"),
    ("ORDER\nINVOICE\nInvoice No. 12", "invoice"),
    ("INVOICE\nContract 12", "unclear"),              # no invoice number label
    ("CONTRACT\nINVOICE\nOrder 12", "unclear"),       # both headings
    ("Agreement between:\n CONTRACT \nAlt Order #", "contract"),
    ("ORDER\nCONTRACT", "contract"),
    ("Print date\nOrder\nOrder / Rev: 12", "order"),
    ("Contract # 12\nour contract terms", "unclear"),  # not a line of its own
    ("x" * vrdu.HEADING_CHARS + "\nCONTRACT", "unclear"),
])
def test_the_type_comes_from_a_heading_near_the_top(text, kind):
    assert vrdu.document_kind(text) == kind


@pytest.mark.parametrize(("text", "expected"), [
    ("03/04/20", "2020-03-04"), ("3/4/2020", "2020-03-04"), ("11-06-2012", "2012-11-06"),
    ("FEB13/20", "2020-02-13"), ("02/21/", None), ("/25/20", None), ("02/21/20-02", None),
    ("13/01/20", None), ("02/30/20", None), ("XYZ13/20", None),
])
def test_dates_are_month_first_and_complete_or_not_scored(text, expected):
    assert vrdu.gold_date(text) == expected


@pytest.mark.parametrize(("text", "expected"), [
    ("$9,200.00", "9200.00"), ("208,150.00", "208150.00"), ("$6,680", "6680.00"),
    ("USD 12.50", "12.50"), ("$155,00", None), ("1,2,3", None), ("", None),
])
def test_amounts_are_exact_or_not_scored(text, expected):
    assert vrdu.gold_amount(text) == expected


def _labels(**values):
    """VRDU's format: [label, mentions], then a nested line item."""
    box = [0, 0.1, 0.1, 0.2, 0.2]
    return [[k, [[v + "\n", box, [[0, 1]]] for v in vs]] for k, vs in values.items()] + [
        [["channel", "sub_amount"], [[["WXYZ", box, [[0, 1]]]]]]]


def test_gold_values_are_derived_only_from_labels_that_agree():
    found = vrdu.labels(_labels(contract_num=["ab12"], flight_from=["02/21/", "02/21/20"],
                                flight_to=["03/01/20", "03/02/20"]))
    assert "channel" not in found
    fields, printed, excluded = vrdu.gold(found)
    assert fields == {"contract_number": "AB12", "start_date": "2020-02-21"}
    assert printed["start_date"] == "02/21/20"
    assert excluded == {"end_date": "conflicting_values", "contract_value": "no_annotation"}


# --- split and loading --------------------------------------------------------------------

CONTRACT = "CONTRACT\nAlt Order"


def _archive(tmp_path, rows, train, valid, test):
    path = tmp_path / "vrdu" / "vrdu.zip"
    path.parent.mkdir()
    lines = [json.dumps({"filename": n, "ocr": {"text": text}, "annotations": ann})
             for n, (text, ann) in rows.items()]
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(vrdu.DATASET, gzip.compress("\n".join(lines).encode()))
        z.writestr(vrdu.SPLIT_FILE, json.dumps({"train": train, "valid": valid, "test": test}))
        for n in rows:
            z.writestr(vrdu.IMAGES + n, n.encode())
    return path


def _cache(archive, names, text="Contract Number: 900", **header):
    path = vrdu.ocr_path(archive, "test")
    path.parent.mkdir(exist_ok=True)
    head = {"archive_sha256": "x", "engine": "tesseract 0", "language": "eng", "psm": 3,
            "reader": "r"} | header
    page = {"text": text, "confidence": None, "method": "text_layer", "words": [[0, 8, None]],
            "boxes": [[0.1, 0.2, 0.3, 0.4]]}
    records = [{"doc": n, "sha256": hashlib.sha256(n.encode()).hexdigest(), "pages": [page]}
               for n in names]
    path.write_text("\n".join(json.dumps(r) for r in [head, *records]) + "\n")


ROWS = {
    "a.pdf": (CONTRACT, _labels(contract_num=["100"])),
    "b.pdf": ("INVOICE\nInvoice # 1", _labels(contract_num=["200"])),
    "c.pdf": (CONTRACT, _labels(contract_num=["200 /"])),     # the number of b.pdf
    "d.pdf": (CONTRACT, _labels(contract_num=["900"], gross_amount=["$5.00"])),
    "e.pdf": ("INVOICE\nInvoice # 1", _labels(contract_num=["901"])),
    "reserve.pdf": (CONTRACT, _labels(contract_num=["902"])),
}
SPLIT = {"train": ["a.pdf"], "valid": ["b.pdf"], "test": ["c.pdf", "d.pdf", "e.pdf"]}


def test_a_test_document_with_a_development_contract_number_is_dropped(tmp_path):
    archive = _archive(tmp_path, ROWS, **SPLIT)
    with zipfile.ZipFile(archive) as z:
        assert vrdu.split_images(z, "train") == ["a.pdf", "b.pdf"]
        assert vrdu.split_images(z, "test") == ["d.pdf", "e.pdf"]


def test_a_split_that_overlaps_is_refused(tmp_path):
    archive = _archive(tmp_path, ROWS, ["a.pdf"], ["b.pdf"], ["a.pdf"])
    with zipfile.ZipFile(archive) as z, pytest.raises(ValueError, match="overlaps"):
        vrdu.split_images(z, "test")


def test_load_joins_labels_with_the_text_aurora_read(tmp_path):
    archive = _archive(tmp_path, ROWS, **SPLIT)
    _cache(archive, ["d.pdf", "e.pdf"])
    split = vrdu.load(archive)
    contract, invoice = split.test
    assert contract.label == "contract" and contract.text == "Contract Number: 900"
    assert contract.fields == {"contract_number": "900", "contract_value": "5.00"}
    assert contract.page_boxes == [[(0, 8, (0.1, 0.2, 0.3, 0.4))]]
    assert invoice.label == "invoice" and not invoice.fields
    assert invoice.printed == {"order_number": "901"}
    assert split.manifest["dropped_from_test"] == 1
    assert split.manifest["test"]["kinds"] == {"contract": 1, "invoice": 1, "order": 0,
                                               "unclear": 0}


def test_development_documents_are_split_into_writing_and_checking_rules(tmp_path):
    archive = _archive(tmp_path, ROWS, **SPLIT)
    _cache(archive, ["a.pdf", "b.pdf"])
    vrdu.ocr_path(archive, "test").rename(vrdu.ocr_path(archive, "train"))
    split = vrdu.load(archive, ("train",))
    assert [d.doc_id for d in split.train] == [vrdu.doc_id("a.pdf")]
    assert [d.doc_id for d in split.validation] == [vrdu.doc_id("b.pdf")]
    assert split.manifest["train"]["n"] == split.manifest["validation"]["n"] == 1
    assert not split.test


def test_a_cache_that_is_missing_incomplete_or_of_other_files_is_refused(tmp_path):
    archive = _archive(tmp_path, ROWS, **SPLIT)
    with pytest.raises(FileNotFoundError, match="external-vrdu-ocr"):
        vrdu.load(archive)
    _cache(archive, ["d.pdf"])
    with pytest.raises(ValueError, match="doesn't cover"):
        vrdu.load(archive)
    _cache(archive, ["d.pdf", "e.pdf"])
    path = vrdu.ocr_path(archive, "test")
    path.write_text(path.read_text().replace(hashlib.sha256(b"d.pdf").hexdigest(), "0" * 64))
    with pytest.raises(ValueError, match="different file"):
        vrdu.load(archive)
    _cache(archive, ["d.pdf", "e.pdf"])
    path.write_text(path.read_text().replace('"boxes"', '"other"'))
    with pytest.raises(ValueError, match="no word boxes"):   # the place rules would be skipped
        vrdu.load(archive)


def test_vrdu_is_read_with_the_pdf_reader():
    assert ocr_external.SOURCES["vrdu"] is vrdu and "vrdu" in ocr_external.PDF_SOURCES


# --- evaluation ---------------------------------------------------------------------------


class Classifier:
    labels = ["contract", "invoice"]

    def predict_proba(self, texts):
        return np.array([[float(t.split()[0]), 1 - float(t.split()[0])] for t in texts])


class Extractor:
    """Returns the fields written in the text: "0.9 contract_number=900@0.9"."""

    def extract(self, doc_type, pages, confidences, words):
        out = []
        for part in pages[0].split()[1:]:
            if "=" in part:
                name, _, rest = part.partition("=")
                value, _, confidence = rest.partition("@")
                out.append(Extraction(name, value, value, float(confidence), 1, 0, 1))
        return out


def test_the_interval_of_no_hits_is_not_empty():
    assert vrdu_eval.wilson(0, 100) == [0.0, 0.037]
    assert vrdu_eval.wilson(50, 100) == [0.4038, 0.5962]
    assert vrdu_eval.wilson(0, 0) is None


def _doc(i, kind, text, fields=None, printed=None):
    return ExternalDocument(f"d{i}", "vrdu", kind, [text], fields or {}, printed=printed or {})


THRESHOLDS = {"classification": 0.9, "field": 0.5}


def test_word_boxes_reach_the_extractors_that_take_them():
    class Placing(Extractor):
        def extract(self, doc_type, pages, confidences, words, page_boxes=None):
            return [Extraction("contract_number", "1", page_boxes[0], 1.0, 1, 0, 1)]

    doc = _doc(1, "contract", "0.9 contract_number=900@0.9")
    doc.page_boxes = ["boxes"]
    assert vrdu_eval._found([doc], Placing())[0]["contract_number"].value == "boxes"
    assert vrdu_eval._found([doc], Extractor())[0]["contract_number"].value == "900"


def test_evaluate_counts_per_kind_and_separates_flagged_from_unflagged():
    gold = {"fields": {"contract_number": "900"}, "printed": {"contract_number": "900"}}
    docs = [
        _doc(1, "contract", "0.95 contract_number=900@0.9", **gold),
        _doc(2, "contract", "0.6 900 contract_number=901@0.9", **gold),   # wrong, unflagged
        _doc(3, "contract", "0.05 900 contract_number=901@0.2", **gold),  # accepted as invoice
        _doc(4, "contract", "0.6 nothing", **gold),                       # missing, not in text
        _doc(5, "contract", "0.6 contract_number=7@0.9"),                 # no label
        _doc(6, "invoice", "0.1 invoice_number=77@0.9", printed={"order_number": "77"}),
        _doc(7, "invoice", "0.1 invoice_number=78@0.9", printed={"order_number": "77"}),
        _doc(8, "order", "0.99 x"),
    ]
    res = vrdu_eval.evaluate(docs, Classifier(), Extractor(), THRESHOLDS)
    contract = res["classification"]["contract"]
    assert (contract["n"], contract["auto_accepted"], contract["auto_accepted_wrong"]) == (5, 2, 1)
    assert res["classification"]["order"]["auto_accepted_as"] == {"contract": 1}
    assert "unclear" not in res["classification"]
    number = res["contract_fields"]["contract_number"]
    assert {k: number[k] for k in ("labelled", "correct", "correct_unflagged", "wrong_unflagged",
                                   "wrong_flagged", "missing", "in_text", "found_without_label")
            } == {"labelled": 4, "correct": 1, "correct_unflagged": 1, "wrong_unflagged": 1,
                  "wrong_flagged": 1, "missing": 1, "in_text": 3, "found_without_label": 1}
    assert res["invoice_number_check"] == {
        "invoices_with_an_order_number": 2, "invoice_number_found": 2, "is_the_order_number": 1,
        "is_the_order_number_unflagged": 1}
    # An accepted order is no safety finding by itself; the contract accepted as invoice is.
    assert vrdu_eval.verdict(res)["wrong_types_auto_accepted"] == 1


@pytest.mark.parametrize(("rates", "worth"), [
    ([(0.1, 0.95), (0.49, 0.9), (0.9, 1.0), (0.9, 1.0)], True),
    ([(0.1, 0.95), (0.5, 0.95), (0.9, 1.0), (0.9, 1.0)], False),   # exactly half isn't fewer
    ([(0.1, 0.95), (0.1, 0.89), (0.9, 1.0), (0.9, 1.0)], False),   # the text is the problem
])
def test_the_layout_criterion_is_the_pre_registered_one(rates, worth):
    fields = {f: {"labelled": 10, "correct_rate": c, "in_text_rate": t}
              for f, (c, t) in zip(vrdu.FIELDS, rates, strict=True)}
    out = vrdu_eval.verdict({"classification": {}, "contract_fields": fields})
    assert out["layout_experiment_worth_proposing"] is worth and not out["safety_finding"]


@pytest.mark.parametrize(("wrong", "number", "decision", "worth"), [
    (1, (0.5, 0.95), False, False),    # one is tolerated, and exactly half isn't fewer
    (2, (0.49, 0.9), True, True),
    (0, (0.1, 0.89), False, False),    # the text is the problem
])
def test_the_criteria_of_the_second_use_are_the_planned_ones(wrong, number, decision, worth):
    fields = {f: {"labelled": 40, "correct_rate": 0.1, "in_text_rate": 1.0, "wrong_unflagged": 0}
              for f in vrdu.FIELDS}
    fields["contract_number"].update(correct_rate=number[0], in_text_rate=number[1])
    fields["contract_value"]["wrong_unflagged"] = wrong
    out = vrdu_eval.second_verdict({"contract_fields": fields})
    assert (out["needs_a_decision"], out["layout_experiment_worth_proposing"]) == (decision, worth)
    assert (out["values_wrong_unflagged"], out["labelled_values"]) == (wrong, 160)


def test_the_first_report_stays_as_it_was_measured():
    saved = evaluate_vrdu.REPORTS / "external-vrdu.json"
    report = json.loads(saved.read_text())
    # The saved JSON has sorted keys, so kinds and fields come in another order.
    rows = [sorted(sorted(re.findall(r"[^\s,;()|]+", line)) for line in text.splitlines())
            for text in (vrdu_eval.render(report), saved.with_suffix(".md").read_text())]
    assert rows[0] == rows[1]
    assert [m["model"]["version"] for m in report["models"]] == list(evaluate_vrdu.USES["external-vrdu"][1])


@pytest.mark.parametrize("split", ["train", "validation"])
def test_development_results_never_reach_the_documentation(split, capsys):
    assert evaluate_vrdu.main(["--split", split]) == 2
    assert "don't go to docs/evaluation" in capsys.readouterr().err


def test_the_test_split_is_never_measured_with_unreleased_rules(capsys):
    assert evaluate_vrdu.main(["--rules", "rules-9.9.9"]) == 2
    assert "released rules only" in capsys.readouterr().err
