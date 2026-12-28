"""Confidence- and rule-based routing to human review.

Routing is deterministic given the model output, thresholds and validation
outcomes, and the reasons are stored so reviewers can see *why* something needs
attention.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta

from app.workflows import validation
from app.workflows.contracts import ClassificationOutput, FieldOutput
from app.workflows.processing.own_name import is_own_name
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
    # Dates left unflagged because only day first is possible (day_first_is_certain).
    dates_settled_by_elimination: list[str] = field(default_factory=list)
    # Dates left unflagged because only day first fits the document's terms (day_first_fits).
    dates_settled_by_terms: list[str] = field(default_factory=list)
    # Dates left unflagged because only day first gives a usual payment term, on an invoice that
    # states none (day_first_fits_usual_terms).
    dates_settled_by_usual_terms: list[str] = field(default_factory=list)
    # The vendor was left unflagged because the name stands at the top of the document.
    vendor_settled_by_letterhead: bool = False
    # Or because several signs on the invoice agree that the name is the supplier's.
    vendor_settled_by_signs: bool = False
    # The approved invoices because of which the vendor was left unflagged; 0 if that isn't why.
    known_supplier_invoices: int = 0
    # The model was unsure of the type, but the document itself shows it.
    type_settled_by_evidence: bool = False

    def as_dict(self) -> dict:
        return {
            "review_required": self.review_required,
            "decision": "review_required" if self.review_required else "straight_through",
            "document_reasons": self.document_reasons,
            "field_reasons": self.field_reasons,
            "classification_threshold": self.classification_threshold,
            "field_threshold": self.field_threshold,
            "dates_settled_by_setting": self.dates_settled_by_setting,
            "dates_settled_by_elimination": self.dates_settled_by_elimination,
            "dates_settled_by_terms": self.dates_settled_by_terms,
            "dates_settled_by_usual_terms": self.dates_settled_by_usual_terms,
            "vendor_settled_by_letterhead": self.vendor_settled_by_letterhead,
            "vendor_settled_by_signs": self.vendor_settled_by_signs,
            "known_supplier_invoices": self.known_supplier_invoices,
            "type_settled_by_evidence": self.type_settled_by_evidence,
        }


# Types a person checks whatever the confidence, also with AURORA_AUTO_APPROVE_STRAIGHT_THROUGH
# (docs/ai-ml.md).
ALWAYS_REVIEWED = {"receipt": "Receipts are always checked by a person"}

# The extractor's hint for a date it read day first although it could be month first.
DATE_ORDER_UNKNOWN = "date_order_unknown"
# Its hint for a company without a label such as "Vendor:", which could be the customer.
VENDOR_UNLABELLED = "vendor_unlabelled"
# Its hint for a person's name that a second reading of the scanned page reads differently.
OCR_READINGS_DIFFER = "ocr_readings_differ"
# Its hints for a value from a text that came with a scan: the page's picture shows something
# else at that place, or it couldn't be read.
TEXT_DIFFERS_FROM_PAGE = "text_differs_from_page"
PAGE_NOT_COMPARED = "page_not_compared"
# So many earlier invoices with the same name and account, approved by people, answer that.
KNOWN_SUPPLIER_INVOICES = 2
# What names the account to pay into. Asked about if a known supplier's invoice has another one.
ACCOUNT_FIELDS = ("iban", "account_number")
NEW_ACCOUNT = (
    "People approved invoices of this supplier before, but none with this account. Before anything is "
    "paid into it, ask the supplier through a contact you already know, not one from this invoice"
)
OWN_NAME = (
    "This is your own organisation's name, or nearly. If your organisation is only the customer here, "
    "enter the supplier instead"
)

REVIEW_HINT_MESSAGES = {
    "possibly_truncated": "The value ends at a line break without a terminator and may be incomplete",
    "ocr_low_confidence": "The OCR read part of this value with low confidence; check it against the page",
    "total_far_from_subtotal": (
        "The total is under half or over twice the subtotal on the same page; a digit may be misread"
    ),
    "total_before_vat": (
        "The VAT on the page doesn't seem to be in this amount; check that it is the total to pay"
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
    "start_date_is_agreement_date": (
        "This is the date the agreement was made; check that the contract also starts on that day"
    ),
    "number_cut_off": "More digits follow this number on the page; check that it is complete",
    "word_misread": (
        "A word here isn't in the dictionary but would be with a letter read differently; check it "
        "against the page"
    ),
    PAGE_NOT_COMPARED: (
        "This value comes from text stored in the file, which couldn't be compared with the picture of "
        "the page; check it against the page"
    ),
    "digit_misread": "The number ends in a letter that looks like a digit; check the number",
    "total_not_confirmed": (
        "Nothing else on the document confirms this total, or another amount contradicts it; check it "
        "against the page"
    ),
    "date_year_first": (
        "The date is printed without the century and was read year first, as in Sweden; check it"
    ),
    "dates_differ": (
        "The receipt shows several dates and does not say clearly which is the day of the purchase; check it"
    ),
    "currency_assumed": (
        "No currency is printed; Swedish kronor were assumed from the Swedish tax and company number"
    ),
    "marks_restored": (
        "A second reading of the page added the marks of å, ä or ö to the name; check them"
    ),
    "shop_uncertain": "The shop's name was guessed from its place on the receipt; check it",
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
        # The name is not changed: the second reading gets other characters wrong more often (ADR 0004).
        if out.second_reading:
            return (f"A second reading of the page has \"{out.second_reading}\" here; check the name "
                    "against the page")
        return "A second reading of the page found no name here; check the name against the page"
    if hint == TEXT_DIFFERS_FROM_PAGE:
        shown = (f"the picture of the page seems to show \"{out.second_reading}\" here"
                 if out.second_reading else "nothing like it could be read here in the picture of the page")
        return f"This value comes from text stored in the file, but {shown}; check it against the page"
    return REVIEW_HINT_MESSAGES.get(hint, hint)


# The validation rules that say which dates can't be, as opposed to those that are only unusual.
IMPOSSIBLE_DATES = {"due_after_invoice_date", "end_after_start", "incapacity_order", "date_not_in_future"}


def _month_first(value: str | None) -> str | None:
    """A date that was read day first, read month first instead: "2026-04-03" as "2026-03-04"."""
    parsed = validation.parse_date(value)
    if parsed is None or parsed.day > 12:
        return value
    return parsed.replace(month=parsed.day, day=parsed.month).isoformat()


def _is_impossible(label: str, values: dict[str, str | None], received: date) -> bool:
    return any(not o.passed and o.rule_id in IMPOSSIBLE_DATES
               for o in validation.validate(label, values, received))


def _read_both_ways(fields: list[FieldOutput]) -> tuple[dict[str, str | None], dict[str, str | None]]:
    """The values as the extractor read them, day first, and with the unclear dates month first."""
    return ({f.name: f.value for f in fields},
            {f.name: _month_first(f.value) if DATE_ORDER_UNKNOWN in f.review_hints else f.value
             for f in fields})


def day_first_is_certain(label: str, fields: list[FieldOutput], received: date) -> bool:
    """Whether the document's unclear dates can only be day first, as the extractor read them: month
    first, it would be due before it was issued, for example, or dated after the day it was received.

    One document is taken to write all its dates alike. If day first is impossible too, nothing is
    certain. If only month first is possible, the values are wrong, so the warning must stay."""
    if not any(DATE_ORDER_UNKNOWN in f.review_hints for f in fields):
        return False
    day_first, month_first = _read_both_ways(fields)
    return not _is_impossible(label, day_first, received) and _is_impossible(label, month_first, received)


def _whole_years(start: date, end: date) -> bool:
    """Whether a period ends on its start's anniversary or the day before, up to ten years later."""
    return any((end + timedelta(days=extra)).timetuple()[1:3] == start.timetuple()[1:3]
               and 1 <= (end + timedelta(days=extra)).year - start.year <= 10 for extra in (0, 1))


def day_first_fits(label: str, fields: list[FieldOutput], received: date, payment_days: int | None) -> bool:
    """Whether the document's unclear dates fit its own terms day first, but not month first: an
    invoice is due exactly `payment_days` after its date, or a contract runs for whole years.

    Both dates take part, so nothing else on the document is settled by them. It's strong evidence
    and no proof: an American document could fit by chance."""
    def fits(values: dict[str, str | None]) -> bool:
        first, last = ("invoice_date", "due_date") if label == "invoice" else ("start_date", "end_date")
        start, end = (validation.parse_date(values.get(name)) for name in (first, last))
        if start is None or end is None:
            return False
        if label == "invoice":
            return payment_days is not None and (end - start).days == payment_days
        return label == "contract" and _whole_years(start, end)

    day_first, month_first = _read_both_ways(fields)
    return fits(day_first) and not fits(month_first) and not _is_impossible(label, day_first, received)


# Payment terms in common use, in days. Fixed on 2026-12-19, before it was measured which of them
# the documents here use.
USUAL_PAYMENT_DAYS = frozenset({7, 10, 14, 15, 20, 21, 28, 30, 45, 60, 90})


def day_first_fits_usual_terms(label: str, fields: list[FieldOutput], received: date,
                               payment_days: int | None) -> bool:
    """Whether an invoice that states no terms is due a usual number of days after its date day first,
    but not month first: 02/08/2023, due 2023-09-01, is 30 days day first and 205 month first.

    Weaker than `day_first_fits`, so it is recorded apart from it. An invoice that states its terms is
    left to that rule alone."""
    if label != "invoice" or payment_days is not None:
        return False

    def usual(values: dict[str, str | None]) -> bool:
        start, end = (validation.parse_date(values.get(name)) for name in ("invoice_date", "due_date"))
        return start is not None and end is not None and (end - start).days in USUAL_PAYMENT_DAYS

    if not any(DATE_ORDER_UNKNOWN in f.review_hints
               for f in fields if f.name in ("invoice_date", "due_date")):
        return False
    day_first, month_first = _read_both_ways(fields)
    return usual(day_first) and not usual(month_first) and not _is_impossible(label, day_first, received)


def route(
    classification: ClassificationOutput,
    fields: list[FieldOutput],
    outcomes: list[RuleOutcome],
    *,
    classification_threshold: float,
    field_threshold: float,
    dates_are_day_first: bool = False,
    only_day_first_is_possible: bool = False,
    day_first_fits_terms: bool = False,
    day_first_fits_usual_terms: bool = False,
    vendor_in_letterhead: bool = False,
    vendor_is_shown: bool = False,
    supplier_approvals: int = 0,
    account_is_new: bool = False,
    own_names: Iterable[str] = (),
    ocr_checks_skipped: bool = False,
    type_is_shown: bool = False,
) -> Routing:
    """`dates_are_day_first`: unclear dates need no review, because the operator says so and the
    document shows nothing else. The extractor reads them day first already.
    `only_day_first_is_possible`: they need none either, because of `day_first_is_certain`.
    `day_first_fits_terms`: nor then, because of `day_first_fits`.
    `day_first_fits_usual_terms`: nor then, because of `day_first_fits_usual_terms`.
    `vendor_in_letterhead`: a vendor without a label needs none, because the name stands at the top
    and the supplier isn't known with another account only.
    `vendor_is_shown`: nor then, because several signs agree, under the same condition.
    `supplier_approvals`: the earlier invoices with this vendor and account that people approved. Enough
    of them also answer the low confidence of a vendor without a label: it says that nothing else on the
    page backs the name, and the account does. Doubts about how the name was read stay.
    `account_is_new`: people approved invoices of this vendor, but none with this account. The account
    needs review then, whoever names the vendor. An invoice without one gives nothing to look at.
    `own_names`: a vendor with one of them needs review, whatever else speaks for the name.
    `type_is_shown`: an unsure type needs no review, because the document itself shows it."""
    routing = Routing(
        review_required=False,
        classification_threshold=classification_threshold,
        field_threshold=field_threshold,
    )

    unsure = classification.confidence < classification_threshold
    routing.type_settled_by_evidence = unsure and type_is_shown
    if unsure and not type_is_shown:
        routing.document_reasons.append(
            {
                "code": "classification_low_confidence",
                "message": (
                    f"Document type '{classification.label}' predicted with confidence "
                    f"{classification.confidence:.2f} (< {classification_threshold:.2f})"
                ),
            }
        )

    if classification.label in ALWAYS_REVIEWED:
        routing.document_reasons.append(
            {"code": "type_always_reviewed", "message": ALWAYS_REVIEWED[classification.label]})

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
        known_supplier = (VENDOR_UNLABELLED in out.review_hints
                          and supplier_approvals >= KNOWN_SUPPLIER_INVOICES)
        for hint in out.review_hints:
            if hint == DATE_ORDER_UNKNOWN and dates_are_day_first:
                routing.dates_settled_by_setting.append(spec.name)
                continue
            if hint == DATE_ORDER_UNKNOWN and only_day_first_is_possible:
                routing.dates_settled_by_elimination.append(spec.name)
                continue
            if hint == DATE_ORDER_UNKNOWN and day_first_fits_terms:
                routing.dates_settled_by_terms.append(spec.name)
                continue
            if hint == DATE_ORDER_UNKNOWN and day_first_fits_usual_terms:
                routing.dates_settled_by_usual_terms.append(spec.name)
                continue
            if hint == VENDOR_UNLABELLED and known_supplier:
                routing.known_supplier_invoices = supplier_approvals
                continue
            if hint == VENDOR_UNLABELLED and vendor_in_letterhead:
                routing.vendor_settled_by_letterhead = True
                continue
            if hint == VENDOR_UNLABELLED and vendor_is_shown:
                routing.vendor_settled_by_signs = True
                continue
            add(spec.name, "extraction_uncertain", _hint_message(hint, out))
        if out.confidence is not None and out.confidence < field_threshold and not known_supplier:
            add(
                spec.name,
                "field_low_confidence",
                f"Extraction confidence {out.confidence:.2f} (< {field_threshold:.2f})",
            )
        if account_is_new and spec.name in ACCOUNT_FIELDS:
            add(spec.name, "supplier_account_new", NEW_ACCOUNT)
        if spec.name == "vendor_name" and is_own_name(out.value, own_names):
            add(spec.name, "own_organisation", OWN_NAME)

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
