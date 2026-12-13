import pytest

from app.workflows.contracts import ClassificationOutput, FieldOutput
from app.workflows.processing.routing import route
from app.workflows.validation import RuleOutcome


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


@pytest.mark.parametrize(("hint", "words"), [
    ("ocr_low_confidence", "low confidence"),
    ("currency_marks_doubled", "misread digit"),
    ("total_far_from_subtotal", "subtotal"),
    ("name_role_unclear", "employee"),
    ("name_implausible", "misread"),
    ("date_order_unknown", "month-first"),
    ("vendor_unlabelled", "customer"),
])
def test_every_extractor_hint_has_a_reviewer_message(hint, words):
    fs = fields(confidence=0.99)
    fs[2] = fs[2].model_copy(update={"review_hints": [hint]})
    r = route(classification(0.99), fs, [], classification_threshold=0.9, field_threshold=0.5)
    reason = r.field_reasons["sender"][0]
    assert reason["code"] == "extraction_uncertain" and words in reason["message"]
