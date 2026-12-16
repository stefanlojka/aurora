"""Unclear dates that can only be day first need no review (app.workflows.processing.routing)."""
from datetime import date

import pytest

from app.workflows.contracts import ClassificationOutput, FieldOutput
from app.workflows.processing.routing import day_first_is_certain, route

LATER = date(2026, 12, 1)  # both readings of every date here are in the past


def field(name: str, value: str | None, unclear: bool = True) -> FieldOutput:
    return FieldOutput(name=name, value=value, confidence=0.99,
                       review_hints=["date_order_unknown"] if unclear else [])


def invoice(issued: str, due: str | None, due_unclear: bool = True) -> list[FieldOutput]:
    return [field("invoice_date", issued), field("due_date", due, due_unclear)]


@pytest.mark.parametrize(("issued", "due", "due_unclear", "certain", "why"), [
    ("2026-03-04", "2026-04-03", True, True, "04/03 and 03/04: month first, it is due before it is issued"),
    ("2026-04-03", "2026-05-03", True, False, "03/04 and 03/05 are possible in both orders"),
    ("2026-04-03", "2026-03-04", True, False, "only month first is possible, so the value is wrong"),
    ("2026-02-09", "2026-03-20", False, True, "a due date that is clear counts too: 2 September is after it"),
    ("2026-02-03", "2026-03-20", False, False, "2 March is before it as well"),
    ("2026-04-04", "2026-04-04", True, False, "the same day in both orders"),
    ("2026-04-03", None, False, False, "nothing to compare with"),
])
def test_a_due_date_can_settle_the_order(issued, due, due_unclear, certain, why):
    assert day_first_is_certain("invoice", invoice(issued, due, due_unclear), LATER) is certain, why


@pytest.mark.parametrize(("received", "certain"), [
    # 9 February or 2 September, with the validation rule's tolerance of one day for time zones
    (date(2026, 2, 7), False),
    (date(2026, 2, 8), True),
    (date(2026, 8, 31), True),
    (date(2026, 9, 1), False),
    (LATER, False),
])
def test_a_document_is_not_dated_after_its_arrival(received, certain):
    assert day_first_is_certain("correspondence", [field("letter_date", "2026-02-09")], received) is certain


def test_an_american_date_keeps_its_warning():
    """02/09/2026 for 9 February, received the next day: day first it would be 2 September."""
    assert not day_first_is_certain("correspondence", [field("letter_date", "2026-09-02")], date(2026, 2, 10))


@pytest.mark.parametrize(("label", "start", "end"), [
    ("contract", "start_date", "end_date"), ("medical_certificate", "incapacity_from", "incapacity_to")])
def test_periods_settle_it_too(label, start, end):
    assert day_first_is_certain(label, [field(start, "2026-03-04"), field(end, "2026-04-03")], LATER)
    assert not day_first_is_certain(label, [field(start, "2026-03-04"), field(end, "2026-05-04")], LATER)


def test_an_unusual_date_is_no_proof():
    """Month first, the sick leave would last over a year. That is unusual, but not impossible."""
    fields = [field("incapacity_from", "2025-12-01"), field("incapacity_to", "2026-01-12")]
    assert not day_first_is_certain("medical_certificate", fields, date(2027, 1, 1))


@pytest.mark.parametrize("value", ["2026-02-31", "", None])
def test_without_a_usable_unclear_date_nothing_is_certain(value):
    assert not day_first_is_certain("correspondence", [field("letter_date", value)], LATER)
    assert not day_first_is_certain("invoice", invoice("2026-03-04", "2026-04-03")[1:], LATER)
    clear = [field("invoice_date", "2026-03-04", False), field("due_date", "2026-04-03", False)]
    assert not day_first_is_certain("invoice", clear, LATER)


def test_only_this_warning_goes_and_the_routing_says_so():
    cls = ClassificationOutput(label="correspondence", confidence=0.99, probabilities={}, model_name="m",
                               model_version="1", threshold=0.9)
    names = ("sender", "recipient", "subject", "reference_number")
    fields = [FieldOutput(name=n, value="x", confidence=0.99) for n in names]
    date_field = field("letter_date", "2026-02-09")

    def routed(**options):
        return route(cls, [*fields, date_field], [], classification_threshold=0.9, field_threshold=0.5, **options)

    assert "letter_date" in routed().field_reasons
    assert routed().as_dict()["dates_settled_by_elimination"] == []
    settled = routed(only_day_first_is_possible=True)
    assert not settled.review_required
    assert settled.as_dict()["dates_settled_by_elimination"] == ["letter_date"]
    date_field.review_hints.append("ocr_low_confidence")
    assert "low confidence" in routed(only_day_first_is_possible=True).field_reasons["letter_date"][0]["message"]
