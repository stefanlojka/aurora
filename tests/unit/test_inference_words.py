"""The inference worker passes the OCR's word confidences to the extractor."""

import json

import pytest

from app.core.storage import StorageError, ocr_artifact_key
from workers.inference.engine import LoadedModel, infer
from workers.runner import StageTimeLimit

TEXT = "Amount 870.74\nINVOICE\nInvoice number INV-1042\nTotal amount due: 870.74 EUR\n"


class FakeClassifier:
    def predict(self, text):
        return "invoice", 0.99, {"invoice": 0.99}, 1.0


class FakeStorage:
    class buckets:  # mirrors ObjectStorage.buckets
        derived = "derived"

    def __init__(self, artifact=None):
        self.artifact = artifact

    def get(self, bucket, key):
        if self.artifact is None:
            raise StorageError("missing")
        assert key == ocr_artifact_key("doc", "run")
        return json.dumps(self.artifact).encode()


def _tokens(low):
    out, pos = [], 0
    for word in TEXT.split():
        start = TEXT.index(word, pos)
        pos = start + len(word)
        out.append({"t": word, "s": start, "e": pos, "b": [0, 0, 1, 1],
                    "c": 0.3 if word == low else 0.95})
    return out


def _infer(storage):
    model = LoadedModel("id", "m", "1", "d", 0.9, 0.5, FakeClassifier())
    out = infer(model, [(1, TEXT, 0.9)], storage, "doc", "run")
    return {f.name: f for f in out.fields}


def test_a_word_the_ocr_was_unsure_of_flags_the_value():
    artifact = {"pages": [{"page_number": 1, "tokens": _tokens(low="INV-1042")}]}
    fields = _infer(FakeStorage(artifact))
    assert fields["invoice_number"].review_hints == ["ocr_low_confidence"]
    assert fields["invoice_number"].bboxes  # the same tokens still give the boxes
    assert fields["total_amount"].review_hints == []


def test_without_the_ocr_artifact_values_are_extracted_without_the_check():
    fields = _infer(FakeStorage(None))
    assert fields["invoice_number"].value == "INV-1042"
    assert fields["invoice_number"].review_hints == []


def test_word_boxes_find_a_contract_number_the_text_separates_from_its_label():
    class Contract:
        def predict(self, text):
            return "contract", 0.99, {"contract": 0.99}, 1.0

    text = "Contract\n#\nEstimate\n26800111\n"
    boxes = {"Contract": [0.28, 0.034, 0.35, 0.046], "#": [0.36, 0.034, 0.37, 0.046],
             "Estimate": [0.28, 0.06, 0.35, 0.072], "26800111": [0.39, 0.034, 0.47, 0.046]}
    tokens = [{"t": w, "s": text.index(w), "e": text.index(w) + len(w), "b": b, "c": None}
              for w, b in boxes.items()]
    model = LoadedModel("id", "m", "1", "d", 0.9, 0.5, Contract())
    for artifact, number in (({"pages": [{"page_number": 1, "tokens": tokens}]}, "26800111"),
                             (None, None)):
        out = infer(model, [(1, text, None)], FakeStorage(artifact), "doc", "run")
        field = next(f for f in out.fields if f.name == "contract_number")
        assert field.value == number
    # and the box of the value is the one the review screen highlights
    out = infer(model, [(1, text, None)],
                FakeStorage({"pages": [{"page_number": 1, "tokens": tokens}]}), "doc", "run")
    field = next(f for f in out.fields if f.name == "contract_number")
    assert [field.bboxes[0].x0, field.bboxes[0].y1] == [0.39, 0.046]


def test_the_worker_reports_a_month_first_date_on_any_page():
    model = LoadedModel("id", "m", "1", "d", 0.9, 0.5, FakeClassifier())

    def shown(*pages):
        numbered = [(i, text, 0.9) for i, text in enumerate(pages, start=1)]
        return infer(model, numbered, FakeStorage(None), "doc", "run").shows_month_first

    assert shown(TEXT, "Invoice date 03/04/2026") is False
    assert shown(TEXT, "Invoice date 03/04/2026", "Printed 04/18/2026") is True


def test_the_worker_reports_payment_days_and_a_vendor_at_the_top():
    class Invoice(FakeClassifier):
        def predict(self, text):
            _, *rest = super().predict(text)
            return ("invoice", *rest)

    model = LoadedModel("id", "m", "1", "d", 0.9, 0.5, Invoice())

    def told(text):
        out = infer(model, [(1, text, 0.9)], FakeStorage(None), "doc", "run")
        return out.payment_days, out.vendor_in_letterhead

    assert told("Nordvik Bygg AB\nINVOICE\nInvoice number: INV-4711\nPayment terms: 45 days net") == (45, True)
    assert told("INVOICE\nInvoice number: INV-4711\nTotal: 5.00 EUR\nNordvik Bygg AB") == (None, False)


def test_a_name_the_second_reading_reads_differently_is_flagged_with_what_it_read():
    class Certificate:
        def predict(self, text):
            return "medical_certificate", 0.99, {"medical_certificate": 0.99}, 1.0

    text = "MEDICAL CERTIFICATE\nPatient: Tomas Oberg\n"
    places = {"MEDICAL": [0.1, 0.1, 0.3, 0.13], "CERTIFICATE": [0.32, 0.1, 0.6, 0.13],
              "Patient:": [0.1, 0.2, 0.22, 0.23], "Tomas": [0.24, 0.2, 0.33, 0.23],
              "Oberg": [0.35, 0.2, 0.45, 0.23]}
    tokens = [{"t": w, "s": text.index(w), "e": text.index(w) + len(w), "b": b, "c": 0.9}
              for w, b in places.items()]
    second = {"language": "swe", "tokens": [{"t": "Öberg" if w == "Oberg" else w, "b": b}
                                            for w, b in places.items()]}
    model = LoadedModel("id", "m", "1", "d", 0.9, 0.5, Certificate())

    def patient(page):
        out = infer(model, [(1, text, 0.9)], FakeStorage({"pages": [page]}), "doc", "run")
        return next(f for f in out.fields if f.name == "patient_name")

    flagged = patient({"page_number": 1, "tokens": tokens, "second": second})
    assert flagged.review_hints == ["ocr_readings_differ"]
    assert flagged.second_reading == "Tomas Öberg"
    # A failed second reading, or an artifact from before there were any: no warning.
    for page in ({"page_number": 1, "tokens": tokens, "second": {"language": "swe", "error": "timed out"}},
                 {"page_number": 1, "tokens": tokens}):
        assert patient(page).review_hints == [] and patient(page).second_reading is None


def test_a_value_the_picture_of_the_page_does_not_show_is_flagged():
    """The text came with the scan and says something else than the picture."""
    class Invoice:
        def predict(self, text):
            return "invoice", 0.99, {"invoice": 0.99}, 1.0

    text = "INVOICE\nInvoice number: INV-4711\n"
    places = {"INVOICE": [0.1, 0.1, 0.3, 0.13], "Invoice": [0.1, 0.2, 0.2, 0.23],
              "number:": [0.21, 0.2, 0.3, 0.23], "INV-4711": [0.32, 0.2, 0.45, 0.23]}
    tokens = [{"t": w, "s": text.index(w), "e": text.index(w) + len(w), "b": b, "c": None}
              for w, b in places.items()]
    model = LoadedModel("id", "m", "1", "d", 0.9, 0.5, Invoice())

    def number(**picture):
        page = {"page_number": 1, "tokens": tokens} | picture
        out = infer(model, [(1, text, None)], FakeStorage({"pages": [page]}), "doc", "run")
        assert not out.ocr_checks_skipped
        found = next(f for f in out.fields if f.name == "invoice_number")
        assert found.value == "INV-4711"  # the value itself stays
        return found.review_hints, found.second_reading

    def shows(word):
        return {"language": "eng+swe", "tokens": [{"t": word if w == "INV-4711" else w, "b": b}
                                                  for w, b in places.items() if word or w != "INV-4711"]}

    assert number(picture=shows("INV-4711")) == ([], None)
    assert number(picture=shows("INV-9711")) == (["text_differs_from_page"], "INV-9711")
    assert number(picture=shows("")) == (["text_differs_from_page"], "")
    failed = {"language": "eng+swe", "error": "timed out"}
    assert number(picture=failed) == (["page_not_compared"], None)
    assert number() == ([], None)  # the check is off, or the page is no such scan


@pytest.mark.parametrize(("artifact", "skipped"), [
    ({"pages": [{"page_number": 1, "tokens": _tokens(low=None)}]}, False),
    (None, True), ([1], True), ({"pages": [{"page_number": 1}]}, True), ({"pages": None}, True),
])
def test_a_missing_or_damaged_ocr_artifact_is_reported(artifact, skipped):
    model = LoadedModel("id", "m", "1", "d", 0.9, 0.5, FakeClassifier())
    assert infer(model, [(1, TEXT, 0.9)], FakeStorage(artifact), "doc", "run").ocr_checks_skipped is skipped


def test_the_document_is_also_read_as_every_other_type():
    from app.workflows.schemas import DOCUMENT_TYPES

    model = LoadedModel("id", "m", "1", "d", 0.9, 0.5, FakeClassifier())
    out = infer(model, [(1, TEXT, 0.9)], FakeStorage(None), "doc", "run")
    others = {r.document_type: {f.name: f.value for f in r.fields} for r in out.other_readings}
    assert set(others) == set(DOCUMENT_TYPES) - {"invoice"}
    assert set(others["receipt"]) == {"vendor_name", "receipt_date", "total_amount", "currency"}


@pytest.mark.parametrize("error,missing", [(ValueError, {"contract"}), (StageTimeLimit, None)])
def test_a_failure_with_another_types_rules_does_not_stop_the_document(monkeypatch, error, missing):
    from workers.inference import engine

    real = engine.RuleBasedExtractor.extract

    def extract(self, doc_type, *args):
        if doc_type == "contract":
            raise error("stop")
        return real(self, doc_type, *args)

    monkeypatch.setattr(engine.RuleBasedExtractor, "extract", extract)
    model = LoadedModel("id", "m", "1", "d", 0.9, 0.5, FakeClassifier())
    out = infer(model, [(1, TEXT, 0.9)], FakeStorage(None), "doc", "run")
    assert {f.name: f.value for f in out.fields}["invoice_number"] == "INV-1042"
    read = [r.document_type for r in out.other_readings]
    types = [t for t in engine.FIELDS if t != "invoice"]
    # After the time limit, no further type is read.
    assert read == ([t for t in types if t not in missing] if missing else types[:types.index("contract")])


def test_the_worker_reports_whether_the_page_shows_the_type():
    page = ("Nordvik Bygg AB\nINVOICE\nInvoice number: INV-4711\nInvoice date: 2026-12-01\nSubtotal: 100.00 EUR\n"
            "VAT 25%: 25.00\nTotal amount due: 125.00 EUR\n")

    class Letter(FakeClassifier):
        def predict(self, text):
            return "correspondence", 0.5, {"correspondence": 0.5}, 1.0

    def shown(text, classifier=FakeClassifier):
        model = LoadedModel("id", "m", "1", "d", 0.9, 0.5, classifier())
        return infer(model, [(1, text, 0.9)], FakeStorage(None), "doc", "run").type_is_shown

    assert shown(page) is True
    assert shown(page.replace("INVOICE", "QUOTATION")) is False
    assert shown(page, Letter) is False  # it confirms the model's choice and never makes another
