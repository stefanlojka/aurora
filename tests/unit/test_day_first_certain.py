"""Unclear dates that can only be day first, or only fit that way, need no review (app.workflows.processing.routing)."""
from datetime import date

import pytest

from app.workflows.contracts import ClassificationOutput, FieldOutput
from app.workflows.processing.routing import (
    day_first_fits,
    day_first_fits_usual_terms,
    day_first_is_certain,
    route,
)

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


@pytest.mark.parametrize(("issued", "due", "due_unclear", "days", "fits", "why"), [
    ("2025-08-02", "2025-09-16", False, 45, True, "02/08 and 16 September, 45 days net"),
    ("2025-08-02", "2025-09-16", False, 30, False, "the terms say something else"),
    ("2025-08-02", "2025-09-16", False, None, False, "the invoice gives no terms"),
    ("2025-08-02", None, False, 45, False, "no due date"),
    ("2026-04-04", "2026-05-04", False, 30, False, "the same day in both orders"),
    ("2025-03-04", "2025-03-04", True, 0, False, "paid at once: both orders fit"),
])
def test_payment_terms_can_confirm_the_order(issued, due, due_unclear, days, fits, why):
    assert day_first_fits("invoice", invoice(issued, due, due_unclear), LATER, days) is fits, why


@pytest.mark.parametrize(("start", "end", "end_unclear", "fits"), [
    ("2023-11-07", "2024-11-06", False, True),  # a year, to the day before
    ("2023-11-07", "2024-11-07", False, True),  # or to the anniversary
    ("2023-09-08", "2025-09-07", True, True),  # 07.09.2025 month first is 9 July
    ("2023-11-07", "2024-10-31", False, False),
    ("2023-11-07", "2023-11-07", False, False),  # no period at all
    ("2023-11-07", "2043-11-06", False, False),  # too long to say anything
    ("2024-05-05", "2025-05-04", False, False),  # the start is the same day in both orders
    ("2023-05-06", "2024-05-06", True, False),  # both orders give a whole year
])
def test_a_contract_of_whole_years_confirms_it_too(start, end, end_unclear, fits):
    fields = [field("start_date", start), field("end_date", end, end_unclear)]
    assert day_first_fits("contract", fields, LATER, None) is fits
    assert not day_first_fits("medical_certificate", [
        field("incapacity_from", start), field("incapacity_to", end, end_unclear)], LATER, None)


def test_american_dates_that_fit_month_first_keep_their_warning():
    # 08/02/2025 for 2 August, 45 days net; read day first it would be 8 February.
    assert not day_first_fits("invoice", invoice("2025-02-08", "2025-09-16", False), LATER, 45)
    assert not day_first_fits("contract", [
        field("start_date", "2023-07-11"), field("end_date", "2024-11-06", False)], LATER, None)


def test_dates_that_fit_but_are_impossible_settle_nothing():
    """The terms fit day first, but the invoice would be dated after it arrived."""
    assert not day_first_fits("invoice", invoice("2025-08-02", "2025-09-16", False), date(2025, 3, 1), 45)


@pytest.mark.parametrize(("issued", "issued_unclear", "due", "due_unclear", "days", "fits", "why"), [
    ("2023-08-02", True, "2023-09-01", False, None, True, "02/08/2023, due 1 September: 30 days, or 205"),
    ("2023-03-09", False, "2023-04-08", True, None, True, "due 08.04.2023: 30 days, or 148"),
    ("2026-04-03", True, "2026-05-03", True, None, True, "03.04 and 03/05: 30 days, or 2"),
    ("2025-11-07", True, "2025-12-07", False, 30, False, "the invoice states its terms: the other rule decides"),
    ("2025-11-07", True, "2025-12-09", False, None, False, "32 days is no usual term"),
    ("2026-04-04", True, "2026-05-04", False, None, False, "the same day in both orders"),
    ("2026-02-01", True, "2026-03-03", False, None, False, "01.02.2026: 30 days, or 60, both usual"),
    ("2025-11-07", False, "2025-12-07", False, None, False, "no unclear date"),
    ("2025-11-07", True, None, False, None, False, "no due date"),
])
def test_a_usual_payment_term_can_confirm_the_order(issued, issued_unclear, due, due_unclear, days, fits, why):
    fields = [field("invoice_date", issued, issued_unclear), field("due_date", due, due_unclear)]
    assert day_first_fits_usual_terms("invoice", fields, LATER, days) is fits, why


def test_american_invoices_with_a_usual_term_keep_their_warning():
    """11/07/2025 for 7 November, due 2025-12-07: read day first it is 11 July, 149 days before."""
    fields = [field("invoice_date", "2025-07-11"), field("due_date", "2025-12-07", False)]
    assert not day_first_fits_usual_terms("invoice", fields, LATER, None)


def test_usual_terms_are_only_for_invoices_and_possible_dates():
    contract = [field("start_date", "2023-08-02"), field("end_date", "2023-09-01", False)]
    assert not day_first_fits_usual_terms("contract", contract, LATER, None)
    # Day first, the invoice would be dated after it arrived.
    fields = [field("invoice_date", "2023-08-02"), field("due_date", "2023-09-01", False)]
    assert not day_first_fits_usual_terms("invoice", fields, date(2023, 3, 1), None)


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
    fitting = routed(day_first_fits_terms=True)
    assert not fitting.review_required
    assert fitting.as_dict()["dates_settled_by_terms"] == ["letter_date"]
    assert fitting.as_dict()["dates_settled_by_elimination"] == []
    usual = routed(day_first_fits_usual_terms=True)
    assert not usual.review_required
    assert usual.as_dict()["dates_settled_by_usual_terms"] == ["letter_date"]
    assert usual.as_dict()["dates_settled_by_terms"] == []
    date_field.review_hints.append("ocr_low_confidence")
    assert "low confidence" in routed(only_day_first_is_possible=True).field_reasons["letter_date"][0]["message"]
