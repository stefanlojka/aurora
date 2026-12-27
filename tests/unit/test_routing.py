import pytest

from app.core.config import Settings
from app.workflows.contracts import ClassificationOutput, FieldOutput
from app.workflows.processing.routing import route
from app.workflows.validation import RuleOutcome
from ml.extraction import receipts


def classification(confidence: float, label: str = "correspondence") -> ClassificationOutput:
    return ClassificationOutput(
        label=label, confidence=confidence, probabilities={label: confidence},
        model_name="m", model_version="1", threshold=0.9,
    )


def fields(confidence: float = 0.99, **missing) -> list[FieldOutput]:
    values = {"reference_number": "REF-1234", "letter_date": "2026-01-01",
              "sender": "Lakeside County", "subject": "Your request"}
    return [FieldOutput(name=n, value=None if n in missing else v, confidence=confidence)
            for n, v in values.items()]


def codes(routing):
    out = [r["code"] for r in routing.document_reasons]
    for reasons in routing.field_reasons.values():
        out += [r["code"] for r in reasons]
    return out


def test_confident_and_valid_is_straight_through():
    r = route(classification(0.99), fields(), [], classification_threshold=0.9, field_threshold=0.9)
    assert not r.review_required
    assert r.as_dict()["decision"] == "straight_through"


def test_low_classification_confidence_routes_to_review():
    r = route(classification(0.5), fields(), [], classification_threshold=0.9, field_threshold=0.9)
    assert r.review_required
    assert "classification_low_confidence" in codes(r)


def test_a_receipt_always_asks_for_a_person():
    values = {"vendor_name": "Ekeby Livs AB", "receipt_date": "2026-01-01", "total_amount": "89.50"}
    read = [FieldOutput(name=n, value=v, confidence=1.0) for n, v in values.items()]
    r = route(classification(1.0, "receipt"), read, [], classification_threshold=0.9, field_threshold=0.9)
    assert r.review_required and codes(r) == ["type_always_reviewed"]  # the empty currency is optional


@pytest.mark.parametrize(("name", "hint", "says"), [
    ("total_amount", receipts.TOTAL_NOT_CONFIRMED, "Nothing else on the document confirms this total"),
    ("vendor_name", receipts.SHOP_UNCERTAIN, "guessed from its place on the receipt"),
])
def test_a_receipts_hints_tell_the_reviewer_what_to_check(name, hint, says):
    read = [FieldOutput(name=name, value="89.50", confidence=1.0, review_hints=[hint])]
    r = route(classification(1.0, "receipt"), read, [], classification_threshold=0.9, field_threshold=0.9)
    message = next(reason["message"] for reason in r.field_reasons[name] if says in reason["message"])
    assert "invoice" not in message


def test_threshold_boundary_is_inclusive():
    r = route(classification(0.9), fields(0.9), [], classification_threshold=0.9, field_threshold=0.9)
    assert not r.review_required


def test_low_confidence_fields_are_reported_per_field():
    r = route(classification(0.99), fields(0.5), [], classification_threshold=0.9, field_threshold=0.9)
    assert r.field_reasons["letter_date"][0]["code"] == "field_low_confidence"


def test_missing_required_field_routes_but_missing_optional_does_not():
    r = route(classification(0.99), fields(sender=True), [], classification_threshold=0.9, field_threshold=0.9)
    assert r.field_reasons["sender"][0]["code"] == "field_missing"
    r = route(classification(0.99), fields(subject=True), [], classification_threshold=0.9, field_threshold=0.9)
    assert not r.review_required


def contract_fields(**change) -> list[FieldOutput]:
    values = {"party_a": "Lakeside County", "party_b": "Rosendal Bygg AB", "contract_number": "C-17",
              "start_date": "2026-01-01", "end_date": None, "contract_value": None}
    return [FieldOutput(name=n, value=v, confidence=0.99 if v else None, **change.get(n, {}))
            for n, v in values.items()]


def route_contract(**change):
    return route(classification(0.99, "contract"), contract_fields(**change), [],
                 classification_threshold=0.9, field_threshold=0.5)


def test_an_empty_optional_field_that_was_likely_missed_needs_a_decision():
    assert not route_contract().review_required
    hint = {"review_hints": ["likely_missed"], "page_number": 2, "span_start": 3, "span_end": 9}
    r = route_contract(end_date=hint, contract_value=hint)
    assert r.review_required and r.as_dict()["decision"] == "review_required"
    assert r.field_reasons == {
        "end_date": [{"code": "field_likely_missed", "message": (
            "The document mentions an end date, but no value could be read. Enter it, or reject the "
            "field if the document has none.")}],
        "contract_value": [{"code": "field_likely_missed", "message": (
            "The document mentions a contract value, but no value could be read. Enter it, or reject "
            "the field if the document has none.")}],
    }


def test_other_hints_on_an_empty_field_mean_nothing():
    assert not route_contract(end_date={"review_hints": ["possibly_truncated"]}).review_required


def test_validation_failures_are_attached_to_fields():
    outcome = RuleOutcome("date_format", False, "error", "bad date", field_name="letter_date")
    r = route(classification(0.99), fields(), [outcome], classification_threshold=0.9, field_threshold=0.9)
    assert r.field_reasons["letter_date"][0]["code"] == "validation_error"


def test_passed_rules_do_not_route():
    outcome = RuleOutcome("date_format", True, "error", "ok", field_name="letter_date")
    r = route(classification(0.99), fields(), [outcome], classification_threshold=0.9, field_threshold=0.9)
    assert not r.review_required


def test_extractor_review_hint_routes_even_above_field_threshold():
    fs = fields(confidence=0.99)
    fs[2] = fs[2].model_copy(update={"review_hints": ["possibly_truncated"]})
    r = route(classification(0.99), fs, [], classification_threshold=0.9, field_threshold=0.5)
    assert r.review_required
    assert r.field_reasons["sender"][0]["code"] == "extraction_uncertain"
    assert "incomplete" in r.field_reasons["sender"][0]["message"]


@pytest.mark.parametrize(("second", "words"), [
    ("Tomas Öberg", 'has "Tomas Öberg" here'),
    ("", "found no name here"),
])
def test_names_a_second_reading_reads_differently_show_what_it_read(second, words):
    fs = fields(confidence=0.99)
    fs[2] = fs[2].model_copy(update={"review_hints": ["ocr_readings_differ"], "second_reading": second})
    r = route(classification(0.99), fs, [], classification_threshold=0.9, field_threshold=0.5)
    reason = r.field_reasons["sender"][0]
    assert r.review_required and reason["code"] == "extraction_uncertain"
    assert words in reason["message"] and "check the name" in reason["message"]


@pytest.mark.parametrize(("shown", "words"), [
    ("INV-9711", 'seems to show "INV-9711" here'),
    ("", "nothing like it could be read here"),
])
def test_a_value_the_picture_does_not_show_says_what_is_there(shown, words):
    fs = fields(confidence=0.99)
    fs[2] = fs[2].model_copy(update={"review_hints": ["text_differs_from_page"], "second_reading": shown})
    r = route(classification(0.99), fs, [], classification_threshold=0.9, field_threshold=0.5)
    reason = r.field_reasons["sender"][0]
    assert r.review_required and reason["code"] == "extraction_uncertain"
    assert words in reason["message"] and "text stored in the file" in reason["message"]


@pytest.mark.parametrize(("hint", "words"), [
    ("page_not_compared", "couldn't be compared"),
    ("ocr_low_confidence", "low confidence"),
    ("currency_marks_doubled", "misread digit"),
    ("total_far_from_subtotal", "subtotal"),
    ("total_before_vat", "VAT"),
    ("name_role_unclear", "employee"),
    ("name_implausible", "misread"),
    ("date_order_unknown", "month-first"),
    ("vendor_unlabelled", "customer"),
    ("start_date_is_agreement_date", "also starts"),
    ("number_cut_off", "complete"),
    ("word_misread", "dictionary"),
    ("digit_misread", "ends in a letter"),
])
def test_every_extractor_hint_has_a_reviewer_message(hint, words):
    fs = fields(confidence=0.99)
    fs[2] = fs[2].model_copy(update={"review_hints": [hint]})
    r = route(classification(0.99), fs, [], classification_threshold=0.9, field_threshold=0.5)
    reason = r.field_reasons["sender"][0]
    assert reason["code"] == "extraction_uncertain" and words in reason["message"]


def route_dates(hints: list[str], confidence: float = 0.99, **options):
    fs = fields(confidence)
    fs[1] = fs[1].model_copy(update={"review_hints": hints})
    return route(classification(0.99), fs, [], classification_threshold=0.9, field_threshold=0.5, **options)


def test_the_operators_date_order_answers_the_question_and_is_recorded():
    asked = route_dates(["date_order_unknown"])
    assert asked.review_required and asked.as_dict()["dates_settled_by_setting"] == []
    settled = route_dates(["date_order_unknown"], dates_are_day_first=True)
    assert not settled.review_required
    assert settled.as_dict()["dates_settled_by_setting"] == ["letter_date"]


def test_the_operators_date_order_answers_nothing_else():
    r = route_dates(["date_order_unknown", "ocr_low_confidence"], confidence=0.4, dates_are_day_first=True)
    assert [x["code"] for x in r.field_reasons["letter_date"]] == ["extraction_uncertain", "field_low_confidence"]
    assert "low confidence" in r.field_reasons["letter_date"][0]["message"]
    assert route_dates([], dates_are_day_first=True).dates_settled_by_setting == []


def test_the_date_order_is_unknown_unless_the_operator_says_day_first(monkeypatch):
    monkeypatch.delenv("AURORA_DATE_ORDER", raising=False)
    assert Settings(_env_file=None, profile="test").date_order == "unknown"
    monkeypatch.setenv("AURORA_DATE_ORDER", "")  # a line without a value in .env
    assert Settings(_env_file=None, profile="test").date_order == "unknown"
    monkeypatch.setenv("AURORA_DATE_ORDER", "day-first")
    assert Settings(_env_file=None, profile="test").date_order == "day-first"
    monkeypatch.setenv("AURORA_DATE_ORDER", "month-first")  # dates aren't read that way
    with pytest.raises(ValueError, match="day-first"):
        Settings(_env_file=None, profile="test")


@pytest.mark.parametrize(("approvals", "asks", "recorded"), [(0, True, 0), (1, True, 0), (2, False, 2), (7, False, 7)])
def test_a_known_suppliers_name_is_not_questioned(approvals, asks, recorded):
    r = route_dates(["vendor_unlabelled"], supplier_approvals=approvals)
    assert r.review_required is asks
    assert r.as_dict()["known_supplier_invoices"] == recorded


@pytest.mark.parametrize(("hints", "approvals", "asks"), [
    (["vendor_unlabelled"], 2, False),
    (["vendor_unlabelled"], 1, True),
    ([], 2, True),  # it had a label, so the doubt is another one
])
def test_a_known_supplier_also_settles_that_nothing_else_backs_the_name(hints, approvals, asks):
    r = route_dates(hints, confidence=0.4, supplier_approvals=approvals)
    assert ("letter_date" in r.field_reasons) is asks


def test_a_known_supplier_settles_nothing_else():
    r = route_dates(["vendor_unlabelled", "ocr_low_confidence"], confidence=0.4, supplier_approvals=2)
    assert [x["code"] for x in r.field_reasons["letter_date"]] == ["extraction_uncertain"]
    assert "low confidence" in r.field_reasons["letter_date"][0]["message"]
    assert route_dates(["date_order_unknown"], supplier_approvals=2).review_required
    assert route_dates([], supplier_approvals=2).known_supplier_invoices == 0  # it had a label


def test_a_vendor_at_the_top_is_not_questioned():
    r = route_dates(["vendor_unlabelled"], vendor_in_letterhead=True)
    assert not r.review_required and r.as_dict()["vendor_settled_by_letterhead"] is True
    known = route_dates(["vendor_unlabelled"], vendor_in_letterhead=True, supplier_approvals=2)
    assert not known.vendor_settled_by_letterhead and known.known_supplier_invoices == 2
    assert route_dates([], vendor_in_letterhead=True).vendor_settled_by_letterhead is False  # it had a label


def test_signs_that_agree_settle_a_vendor_without_a_label():
    r = route_dates(["vendor_unlabelled"], vendor_is_shown=True)
    assert not r.review_required and r.as_dict()["vendor_settled_by_signs"] is True
    assert route_dates(["vendor_unlabelled", "ocr_low_confidence"], vendor_is_shown=True).review_required
    assert route_dates(["vendor_unlabelled"], confidence=0.4, vendor_is_shown=True).review_required
    top = route_dates(["vendor_unlabelled"], vendor_is_shown=True, vendor_in_letterhead=True)
    assert top.vendor_settled_by_letterhead and not top.vendor_settled_by_signs  # one reason is given
    assert route_dates([], vendor_is_shown=True).vendor_settled_by_signs is False  # it had a label


def test_an_unsure_type_that_the_document_shows_is_not_questioned():
    def routed(confidence, shown, read=None):
        return route(classification(confidence), read or fields(), [], classification_threshold=0.9,
                     field_threshold=0.9, type_is_shown=shown)

    r = routed(0.5, True)
    assert not r.review_required and r.as_dict()["type_settled_by_evidence"] is True
    assert routed(0.5, False).review_required and not routed(0.5, False).type_settled_by_evidence
    assert routed(0.95, True).type_settled_by_evidence is False  # the model was sure
    assert codes(routed(0.5, True, fields(0.5))).count("field_low_confidence") == 4  # it settles nothing else


def test_a_vendor_at_the_top_settles_nothing_else():
    r = route_dates(["vendor_unlabelled", "ocr_low_confidence"], confidence=0.4, vendor_in_letterhead=True)
    assert [x["code"] for x in r.field_reasons["letter_date"]] == ["extraction_uncertain", "field_low_confidence"]
    assert route_dates(["date_order_unknown"], vendor_in_letterhead=True).review_required
