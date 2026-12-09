"""Business schema of the structured data AURORA produces per document type.

This is the *contract* exposed to downstream systems (versioned), independent of
how the ML extractor produces values. A consistency test checks that the ML
extractor covers every field defined here.
"""

from __future__ import annotations

from dataclasses import dataclass

SCHEMA_VERSION = "1.0"


@dataclass(frozen=True)
class FieldSpec:
    name: str
    data_type: str  # text | date | money | currency | iban | reference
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
}


def fields_for(document_type: str) -> list[FieldSpec]:
    return DOCUMENT_TYPES.get(document_type, [])


def field_spec(document_type: str, name: str) -> FieldSpec | None:
    return next((f for f in fields_for(document_type) if f.name == name), None)
