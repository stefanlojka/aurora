"""Business schema of the structured data AURORA produces per document type.

This is the *contract* exposed to downstream systems (versioned), independent of
how the ML extractor produces values. tests/ml/test_extraction.py checks that the
ML extractor covers every field of the types the model predicts.
"""

from __future__ import annotations

from dataclasses import dataclass

# 1.1 (2026-12-22): the type "receipt". Which changes raise it: docs/api.md, "A result".
SCHEMA_VERSION = "1.1"


@dataclass(frozen=True)
class FieldSpec:
    name: str
    data_type: str  # text | date | money | currency | iban | sort_code | account_number | reference
    required: bool
    label: str


DOCUMENT_TYPES: dict[str, list[FieldSpec]] = {
    "invoice": [
        FieldSpec("invoice_number", "reference", True, "Invoice number"),
        FieldSpec("invoice_date", "date", True, "Invoice date"),
        FieldSpec("due_date", "date", False, "Due date"),
        FieldSpec("vendor_name", "text", True, "Vendor"),
        FieldSpec("total_amount", "money", True, "Total amount"),
        FieldSpec("currency", "currency", True, "Currency"),
        FieldSpec("iban", "iban", False, "IBAN"),
        FieldSpec("sort_code", "sort_code", False, "Sort code"),
        FieldSpec("account_number", "account_number", False, "Account number"),
    ],
    "contract": [
        FieldSpec("contract_number", "reference", True, "Contract number"),
        FieldSpec("party_a", "text", True, "First party"),
        FieldSpec("party_b", "text", True, "Second party"),
        FieldSpec("start_date", "date", True, "Start date"),
        FieldSpec("end_date", "date", False, "End date"),
        FieldSpec("contract_value", "money", False, "Contract value"),
    ],
    "application": [
        FieldSpec("application_number", "reference", True, "Application number"),
        FieldSpec("applicant_name", "text", True, "Applicant"),
        FieldSpec("application_date", "date", True, "Application date"),
        FieldSpec("service_requested", "text", True, "Service requested"),
    ],
    "medical_certificate": [
        FieldSpec("patient_name", "text", True, "Patient"),
        FieldSpec("issue_date", "date", True, "Issue date"),
        FieldSpec("incapacity_from", "date", True, "Incapacity from"),
        FieldSpec("incapacity_to", "date", True, "Incapacity to"),
        FieldSpec("physician_name", "text", True, "Physician"),
    ],
    "correspondence": [
        FieldSpec("reference_number", "reference", False, "Reference"),
        FieldSpec("letter_date", "date", True, "Letter date"),
        FieldSpec("sender", "text", True, "Sender"),
        FieldSpec("subject", "text", False, "Subject"),
    ],
    # The model doesn't predict it yet: only a reviewer sets it (docs/ai-ml.md).
    "receipt": [
        FieldSpec("vendor_name", "text", True, "Shop"),
        FieldSpec("receipt_date", "date", True, "Receipt date"),
        FieldSpec("total_amount", "money", True, "Total paid"),
        FieldSpec("currency", "currency", False, "Currency"),  # many receipts print none
    ],
}


def is_required(document_type: str, name: str, stored: bool) -> bool:
    """Whether the document's type requires the field. A field's row (`stored`) keeps what the type
    it was read as required, and two types can share a field: an invoice needs a currency, a receipt
    doesn't."""
    spec = field_spec(document_type, name)
    return spec.required if spec else stored


def fields_for(document_type: str) -> list[FieldSpec]:
    return DOCUMENT_TYPES.get(document_type, [])


def field_spec(document_type: str, name: str) -> FieldSpec | None:
    return next((f for f in fields_for(document_type) if f.name == name), None)
