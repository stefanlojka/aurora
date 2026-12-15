"""Confidence- and rule-based routing to human review.

Routing is deterministic given the model output, thresholds and validation
outcomes, and the reasons are stored so reviewers can see *why* something needs
attention.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.workflows.contracts import ClassificationOutput, FieldOutput
from app.workflows.schemas import fields_for
from app.workflows.validation import RuleOutcome


@dataclass
class Routing:
    review_required: bool
    document_reasons: list[dict] = field(default_factory=list)
    field_reasons: dict[str, list[dict]] = field(default_factory=dict)
    classification_threshold: float = 0.0
    field_threshold: float = 0.0
    # Dates that were left unflagged only because the operator set AURORA_DATE_ORDER.
    dates_settled_by_setting: list[str] = field(default_factory=list)
    # The approved invoices because of which the vendor was left unflagged; 0 if that isn't why.
    known_supplier_invoices: int = 0

    def as_dict(self) -> dict:
        return {
            "review_required": self.review_required,
            "decision": "review_required" if self.review_required else "straight_through",
            "document_reasons": self.document_reasons,
            "field_reasons": self.field_reasons,
            "classification_threshold": self.classification_threshold,
            "field_threshold": self.field_threshold,
            "dates_settled_by_setting": self.dates_settled_by_setting,
            "known_supplier_invoices": self.known_supplier_invoices,
        }


# The extractor's hint for a date it read day first although it could be month first.
DATE_ORDER_UNKNOWN = "date_order_unknown"
# Its hint for a company without a label such as "Vendor:", which could be the customer.
VENDOR_UNLABELLED = "vendor_unlabelled"
# Its hint for a person's name that a second reading of the scanned page reads differently.
OCR_READINGS_DIFFER = "ocr_readings_differ"
# So many earlier invoices with the same name and IBAN, approved by people, answer that.
KNOWN_SUPPLIER_INVOICES = 2

REVIEW_HINT_MESSAGES = {
    "possibly_truncated": "The value ends at a line break without a terminator and may be incomplete",
    "ocr_low_confidence": "The OCR read part of this value with low confidence; check it against the page",
    "total_far_from_subtotal": (
        "The total is under half or over twice the subtotal on the same page; a digit may be misread"
    ),
    "currency_marks_doubled": (
        "The amount has a currency symbol before it and a code after it; the symbol may be a misread "
        "digit"
    ),
    "amount_unclear": (
        "The amount has a minus sign, brackets or unusual decimals or grouping; check it. A credit "
        "note's amount can't be entered: reject the document instead"
    ),
    "name_role_unclear": (
        "The form names this person only as the employee; check that the employee is also the patient"
    ),
    "name_implausible": (
        "The name is one word, contains a digit or runs onto the next line; it may be incomplete or "
        "misread"
    ),
    VENDOR_UNLABELLED: (
        "No label such as \"Vendor:\" names this company; check that it issued the invoice and isn't "
        "the customer"
    ),
    DATE_ORDER_UNKNOWN: (
        "The date could be day-first or month-first and the document does not show which; check it"
    ),
}

# The extractor's hint for an empty optional field whose label is printed with a value after it
# (ml/extraction/missed.py). Its place is the label's.
LIKELY_MISSED = "likely_missed"


def _likely_missed_message(label: str) -> str:
    name = label.lower()
    return (
        f"The document mentions {'an' if name[0] in 'aeiou' else 'a'} {name}, but no value could be "
        "read. Enter it, or reject the field if the document has none."
    )


def _hint_message(hint: str, out: FieldOutput) -> str:
    if hint == OCR_READINGS_DIFFER:
        # The second reading is shown, not used: it reads other characters worse (ADR 0004).
        if out.second_reading:
            return (f"A second reading of the page has \"{out.second_reading}\" here; check the name "
                    "against the page")
        return "A second reading of the page found no name here; check the name against the page"
    return REVIEW_HINT_MESSAGES.get(hint, hint)


def route(
    classification: ClassificationOutput,
    fields: list[FieldOutput],
    outcomes: list[RuleOutcome],
    *,
    classification_threshold: float,
    field_threshold: float,
    dates_are_day_first: bool = False,
    supplier_approvals: int = 0,
    ocr_checks_skipped: bool = False,
) -> Routing:
    """`dates_are_day_first`: unclear dates need no review, because the operator says so and the
    document shows nothing else. The extractor reads them day first already.
    `supplier_approvals`: the earlier invoices with this vendor and IBAN that people approved."""
    routing = Routing(
        review_required=False,
        classification_threshold=classification_threshold,
        field_threshold=field_threshold,
    )

    if classification.confidence < classification_threshold:
        routing.document_reasons.append(
            {
                "code": "classification_low_confidence",
                "message": (
                    f"Document type '{classification.label}' predicted with confidence "
                    f"{classification.confidence:.2f} (< {classification_threshold:.2f})"
                ),
            }
        )

    if ocr_checks_skipped:
        routing.document_reasons.append(
            {
                "code": "ocr_checks_skipped",
                "message": (
                    "The details of the text recognition are missing, so misread values aren't marked: "
                    "compare every value with the page, or process the document again"
                ),
            }
        )

    def add(field_name: str, code: str, message: str) -> None:
        routing.field_reasons.setdefault(field_name, []).append({"code": code, "message": message})

    by_name = {f.name: f for f in fields}
    for spec in fields_for(classification.label):
        out = by_name.get(spec.name)
        if out is None or not out.value:
            if spec.required:
                add(spec.name, "field_missing", f"Required field '{spec.label}' was not found")
            elif out is not None and LIKELY_MISSED in out.review_hints:
                add(spec.name, "field_likely_missed", _likely_missed_message(spec.label))
            continue
        for hint in out.review_hints:
            if hint == DATE_ORDER_UNKNOWN and dates_are_day_first:
                routing.dates_settled_by_setting.append(spec.name)
                continue
            if hint == VENDOR_UNLABELLED and supplier_approvals >= KNOWN_SUPPLIER_INVOICES:
                routing.known_supplier_invoices = supplier_approvals
                continue
            add(spec.name, "extraction_uncertain", _hint_message(hint, out))
        if out.confidence is not None and out.confidence < field_threshold:
            add(
                spec.name,
                "field_low_confidence",
                f"Extraction confidence {out.confidence:.2f} (< {field_threshold:.2f})",
            )

    for outcome in outcomes:
        if outcome.passed:
            continue
        code = "validation_error" if outcome.severity == "error" else "validation_warning"
        if outcome.field_name:
            add(outcome.field_name, code, outcome.message)
        else:
            routing.document_reasons.append({"code": code, "message": outcome.message})

    routing.review_required = bool(routing.document_reasons or routing.field_reasons)
    return routing
