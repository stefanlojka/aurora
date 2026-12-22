from datetime import date

import pytest

from app.core.errors import ValidationFailed
from app.workflows.review import normalize_input
from app.workflows.schemas import DOCUMENT_TYPES, field_spec
from app.workflows.validation import blocking_errors, iban_is_valid, validate

TODAY = date(2026, 6, 1)


def outcome(outcomes, rule_id, field=None):
    matches = [o for o in outcomes if o.rule_id == rule_id and (field is None or o.field_name == field)]
    assert matches, f"rule {rule_id} produced no outcome"
    return matches[0]


def valid_invoice(**overrides):
    values = {
        "invoice_number": "INV-2026-000123",
        "invoice_date": "2026-03-01",
        "due_date": "2026-03-31",
        "vendor_name": "Nordvik Bygg AB",
        "total_amount": "1250.00",
        "currency": "SEK",
        "iban": "SE4550000000058398257466",
    }
    values.update(overrides)
    return values


def test_valid_invoice_has_no_blocking_errors():
    assert blocking_errors(validate("invoice", valid_invoice(), TODAY)) == []


def test_iban_checksum():
    assert iban_is_valid("SE4550000000058398257466")
    assert iban_is_valid("GB82 WEST 1234 5698 7654 32")
    assert not iban_is_valid("SE4650000000058398257466")
    assert not iban_is_valid("not-an-iban")


def test_invalid_iban_is_a_blocking_error():
    errors = blocking_errors(validate("invoice", valid_invoice(iban="SE4650000000058398257466"), TODAY))
    [iban] = [e for e in errors if e.field_name == "iban"]
    # Reviewers asked what to do when the document itself shows the invalid number.
    assert "even if the document shows it" in iban.message and "reject this field" in iban.message
    assert not field_spec("invoice", "iban").required  # so the field can be rejected


def test_missing_required_field_blocks():
    errors = blocking_errors(validate("invoice", valid_invoice(total_amount=None), TODAY))
    assert any(e.field_name == "total_amount" for e in errors)


def test_due_date_before_invoice_date_blocks():
    errors = blocking_errors(validate("invoice", valid_invoice(due_date="2026-02-01"), TODAY))
    assert {e.rule_id for e in errors} & {"due_after_invoice_date"}


def test_negative_amount_and_unknown_currency_block():
    errors = blocking_errors(validate("invoice", valid_invoice(total_amount="-5.00", currency="XYZ"), TODAY))
    fields = {e.field_name for e in errors}
    assert {"total_amount", "currency"} <= fields


def test_future_date_is_only_a_warning():
    outcomes = validate("invoice", valid_invoice(invoice_date="2026-12-01", due_date="2026-12-31"), TODAY)
    assert blocking_errors(outcomes) == []
    assert any(not o.passed and o.severity == "warning" for o in outcomes)


def test_a_receipt_needs_shop_date_and_total_but_no_currency():
    receipt = {"vendor_name": "Ekeby Livs AB", "receipt_date": "2026-03-01", "total_amount": "89.50"}
    assert blocking_errors(validate("receipt", receipt, TODAY)) == []
    assert {e.field_name for e in blocking_errors(validate("receipt", {}, TODAY))} == set(receipt)
    later = validate("receipt", {**receipt, "receipt_date": "2026-12-01"}, TODAY)
    assert not outcome(later, "date_not_in_future", "receipt_date").passed


def test_every_type_has_at_most_one_amount():
    """Approval stores it as the document's amount."""
    for name, specs in DOCUMENT_TYPES.items():
        assert sum(s.data_type == "money" for s in specs) <= 1, name


def test_incapacity_period_must_be_ordered():
    values = {
        "patient_name": "Nora Karlsson",
        "issue_date": "2026-03-01",
        "incapacity_from": "2026-03-10",
        "incapacity_to": "2026-03-02",
        "physician_name": "Dr. Lind",
    }
    assert blocking_errors(validate("medical_certificate", values, TODAY))


def test_malformed_date_is_rejected():
    errors = blocking_errors(validate("invoice", valid_invoice(invoice_date="31/31/2026"), TODAY))
    assert any(e.field_name == "invoice_date" for e in errors)


@pytest.mark.parametrize(("typed", "stored"), [
    ("1234.5", "1234.50"), ("1,234.50", "1234.50"), ("1.234,50", "1234.50"), ("1 234,50", "1234.50"),
    ("1\u00a0234\u202f567,00", "1234567.00"), ("999999999999.99", "999999999999.99"),
])
def test_amounts_as_people_type_them(typed, stored):
    assert normalize_input("money", typed) == stored


@pytest.mark.parametrize("typed", ["NaN", "Infinity", "-5", "1e15", "1E3", "1000000000000", "1234.567", "12,34.5",
                                   "\u0661\u0662", "5 EUR", "abc"])
def test_what_is_no_amount_is_refused(typed):
    with pytest.raises(ValidationFailed):
        normalize_input("money", typed)


@pytest.mark.parametrize(
    "value", ["NaN", "Infinity", "-Infinity", "0", "-1", "999999999999.999", "1000000000000.00", "1e400"]
)
def test_an_amount_the_database_cannot_hold_blocks_the_approval(value):
    outcomes = validate("invoice", {"total_amount": value}, date(2026, 1, 1))
    assert [o.passed for o in outcomes if o.rule_id == "amount_positive"] == [False]


@pytest.mark.parametrize("value", [
    "APP/2O23/30922", "REF/2023/O9278", "APP2O4690", "CASE/2026/97L01", "REF9B729", "INV5S8636856", "INVO7445110",
    "inv-2o26-1", "REFS8253", "REF/2025/S8908", "REF-2026-L5175", "INVB97665", "APP/2024/Z1234",
])
def test_a_letter_that_is_likely_a_misread_digit_is_a_warning(value):
    found = outcome(validate("invoice", valid_invoice(invoice_number=value), TODAY), "number_characters")
    assert not found.passed
    assert (found.severity, found.field_name) == ("warning", "invoice_number")


@pytest.mark.parametrize("value", [
    "INV-2026-000123", "APP204690", "INV/09-70/201", "5Y4M2D-953", "PO-2026-17", "SO12345", "2026-A-17", "KO1234",
    "S12345", "AGRS1234", "REF/S8908", "REF-2025-S17", "INV-2026-SE1234", "CASES-2026-17", "REF-2025-A1234",
])
def test_usual_numbers_are_not_questioned(value):
    assert outcome(validate("invoice", valid_invoice(invoice_number=value), TODAY), "number_characters").passed


@pytest.mark.parametrize("value", [
    "Si1verdal Cleaning Services AS", "Silverdal Cleaning 5ervices AS", "Regiona1 Social Insurance Office",
    "N0rdvik Bygg AB", "0rion Media", "Å1und Security", "SI1VERDAL AB",
])
def test_a_digit_that_is_likely_a_misread_letter_is_a_warning(value):
    found = outcome(validate("invoice", valid_invoice(vendor_name=value), TODAY), "name_characters")
    assert not found.passed
    assert (found.severity, found.field_name) == ("warning", "vendor_name")


@pytest.mark.parametrize("value", [
    "Nordvik Bygg AB", "3M", "G4S", "B2B Media", "Web2Print", "7-Eleven", "Formula 1", "1st Choice", "Route 66 Motel",
])
def test_company_names_with_real_digits_are_not_questioned(value):
    assert outcome(validate("invoice", valid_invoice(vendor_name=value), TODAY), "name_characters").passed


def test_a_value_that_looks_misread_does_not_block_the_approval():
    values = valid_invoice(invoice_number="INV-2O26-1", vendor_name="Si1verdal AB")
    assert blocking_errors(validate("invoice", values, TODAY)) == []


def test_only_numbers_and_company_names_are_checked_for_misread_characters():
    """A person's name with a digit has the extractor's own warning already."""
    values = {"patient_name": "Tom4s Nov1k", "physician_name": "Dr. Ann1ka Berg"}
    rules = {o.rule_id for o in validate("medical_certificate", values, TODAY)}
    assert not rules & {"number_characters", "name_characters"}
    assert not {o.rule_id for o in validate("invoice", {}, TODAY)} & {"number_characters", "name_characters"}
