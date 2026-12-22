"""Deterministic business-rule validation engine.

Rules are pure functions over a document type and a mapping of field name to
normalized value. They never call a model, so their behaviour is fully
predictable and unit-testable. The ruleset is versioned and the version is
stored with every validation result.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from app.workflows.schemas import fields_for

RULESET_VERSION = "2026.4"

ISO_CURRENCIES = {"SEK", "EUR", "USD", "GBP", "NOK", "DKK", "CHF"}
REFERENCE_RE = re.compile(r"^[A-Z0-9][A-Z0-9/\-]{3,29}$")


@dataclass(frozen=True)
class RuleOutcome:
    rule_id: str
    passed: bool
    severity: str  # error | warning
    message: str
    field_name: str | None = None


Values = dict[str, str | None]
Rule = Callable[[str, Values, date], list[RuleOutcome]]


def parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


# What `approved_results.amount_total` holds: 12 digits before the point.
AMOUNT_LIMIT = Decimal(10) ** 12


def parse_money(value: str | None) -> Decimal | None:
    if value is None:
        return None
    try:
        amount = Decimal(value)
    except (InvalidOperation, ValueError):
        return None
    return amount if amount.is_finite() else None


def iban_is_valid(iban: str) -> bool:
    iban = iban.replace(" ", "").upper()
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{10,30}", iban):
        return False
    rearranged = iban[4:] + iban[:4]
    digits = "".join(str(int(ch, 36)) for ch in rearranged)
    return int(digits) % 97 == 1


# --- generic rules ------------------------------------------------------------


def required_fields(doc_type: str, values: Values, _today: date) -> list[RuleOutcome]:
    out = []
    for spec in fields_for(doc_type):
        if spec.required:
            present = bool(values.get(spec.name))
            out.append(
                RuleOutcome(
                    "required_field_present",
                    present,
                    "error",
                    f"{spec.label} is present" if present else f"{spec.label} is missing",
                    spec.name,
                )
            )
    return out


# What a reviewer can do about it: approval stays blocked even when the document shows this value.
INVALID_IBAN = (
    "This isn't a valid IBAN, so it can't be approved, even if the document shows it. Either get the "
    "right one from the supplier, through a contact you already know, and enter it with Correct, or "
    "reject this field to approve the document without an IBAN."
)


def typed_values(doc_type: str, values: Values, today: date) -> list[RuleOutcome]:
    out = []
    for spec in fields_for(doc_type):
        value = values.get(spec.name)
        if not value:
            continue
        if spec.data_type == "date":
            parsed = parse_date(value)
            if parsed is None:
                out.append(
                    RuleOutcome("date_format", False, "error", f"{spec.label} is not a valid date", spec.name)
                )
            elif parsed.year < 1990 or parsed > today + timedelta(days=3650):
                out.append(
                    RuleOutcome(
                        "date_plausible", False, "error", f"{spec.label} is implausible", spec.name
                    )
                )
            else:
                out.append(RuleOutcome("date_format", True, "error", f"{spec.label} is valid", spec.name))
        elif spec.data_type == "money":
            amount = parse_money(value)
            ok = (
                amount is not None
                and 0 < amount < AMOUNT_LIMIT
                and amount.quantize(Decimal("0.01")) < AMOUNT_LIMIT
            )
            out.append(
                RuleOutcome(
                    "amount_positive",
                    ok,
                    "error",
                    f"{spec.label} is a positive amount" if ok
                    else f"{spec.label} must be more than 0 and less than {AMOUNT_LIMIT:,}",
                    spec.name,
                )
            )
        elif spec.data_type == "currency":
            ok = value.upper() in ISO_CURRENCIES
            out.append(
                RuleOutcome(
                    "currency_supported",
                    ok,
                    "error",
                    "Currency is supported" if ok else f"Unsupported currency {value}",
                    spec.name,
                )
            )
        elif spec.data_type == "iban":
            ok = iban_is_valid(value)
            out.append(
                RuleOutcome(
                    "iban_checksum",
                    ok,
                    "error",
                    "IBAN checksum is valid" if ok else INVALID_IBAN,
                    spec.name,
                )
            )
        elif spec.data_type == "reference":
            ok = bool(REFERENCE_RE.match(value))
            out.append(
                RuleOutcome(
                    "reference_format",
                    ok,
                    "warning",
                    "Reference format is valid" if ok else "Unexpected reference format",
                    spec.name,
                )
            )
    return out


# Characters that text recognition mixes up: 0 and O, 1 and I or L, 5 and S, 8 and B, 2 and Z.
# In a number: such a letter between two digits ("2O23"), an O that starts a group of digits
# ("REF/O9278"), or one between a usual prefix and the digits ("INVO7445110"). The other letters
# also start real groups, so they count only behind a usual prefix and before three digits
# ("REFS8253", "REF/2025/S8908").
_LETTER_FOR_DIGIT = re.compile(
    r"(?<=\d)[OILSBZ](?=\d)|(?<=[/\-])O(?=\d)|^(?:INV|REF|APP|CASE)O(?=\d)"
    r"|^(?:INV|REF|APP|CASE)(?:[/\-]?\d{4}[/\-])?[ILSBZ](?=\d{3})", re.IGNORECASE
)
# In a name: such a digit inside a word ("Si1verdal"), at its end ("Regiona1") or at its start
# ("5ervices"). Names such as "G4S", "3M" and "Web2Print" don't match.
_LETTER = r"[^\W\d_]"
_DIGIT_FOR_LETTER = re.compile(
    rf"(?<={_LETTER}{{2}})[0158](?={_LETTER})|(?<={_LETTER})[0158](?={_LETTER}{{2}})"
    rf"|(?<={_LETTER}{{3}})[015]\b|\b[05](?={_LETTER}{{3}})"
)
# The extractor already questions a person's name with a digit in it ("name_implausible").
COMPANY_NAMES = {"vendor_name", "party_a", "party_b", "sender"}


def misread_characters(doc_type: str, values: Values, _today: date) -> list[RuleOutcome]:
    """Only a warning: a real number or name can look like this, so a person decides."""
    out = []
    for spec in fields_for(doc_type):
        value = values.get(spec.name)
        if not value:
            continue
        if spec.data_type == "reference":
            rule_id, pattern = "number_characters", _LETTER_FOR_DIGIT
            problem = "has a letter where a digit is more likely, such as O for 0"
        elif spec.name in COMPANY_NAMES:
            rule_id, pattern = "name_characters", _DIGIT_FOR_LETTER
            problem = "has a digit where a letter is more likely, such as 1 for l"
        else:
            continue
        ok = not pattern.search(value)
        out.append(
            RuleOutcome(
                rule_id,
                ok,
                "warning",
                f"{spec.label} has no characters that look misread" if ok
                else f"{spec.label} {problem}; check it against the page",
                spec.name,
            )
        )
    return out


def _ordered_dates(
    rule_id: str, first: str, second: str, message: str, *, allow_equal: bool = True
) -> Rule:
    def rule(doc_type: str, values: Values, _today: date) -> list[RuleOutcome]:
        a, b = parse_date(values.get(first)), parse_date(values.get(second))
        if a is None or b is None:
            return []
        ok = b >= a if allow_equal else b > a
        return [RuleOutcome(rule_id, ok, "error", message if not ok else "Date order is valid", second)]

    return rule


def not_in_future(field: str, label: str) -> Rule:
    def rule(doc_type: str, values: Values, today: date) -> list[RuleOutcome]:
        d = parse_date(values.get(field))
        if d is None:
            return []
        ok = d <= today + timedelta(days=1)
        return [
            RuleOutcome(
                "date_not_in_future",
                ok,
                "warning",
                f"{label} is not in the future" if ok else f"{label} lies in the future",
                field,
            )
        ]

    return rule


def incapacity_period(doc_type: str, values: Values, _today: date) -> list[RuleOutcome]:
    a, b = parse_date(values.get("incapacity_from")), parse_date(values.get("incapacity_to"))
    if a is None or b is None or b < a:
        return []
    ok = (b - a).days <= 365
    return [
        RuleOutcome(
            "incapacity_period_reasonable",
            ok,
            "warning",
            "Incapacity period is within one year" if ok else "Incapacity period exceeds one year",
            "incapacity_to",
        )
    ]


GENERIC_RULES: list[Rule] = [required_fields, typed_values, misread_characters]

TYPE_RULES: dict[str, list[Rule]] = {
    "invoice": [
        _ordered_dates(
            "due_after_invoice_date", "invoice_date", "due_date", "Due date precedes invoice date"
        ),
        not_in_future("invoice_date", "Invoice date"),
    ],
    "contract": [
        _ordered_dates(
            "end_after_start", "start_date", "end_date", "End date must follow start date", allow_equal=False
        ),
    ],
    "application": [not_in_future("application_date", "Application date")],
    "medical_certificate": [
        _ordered_dates(
            "incapacity_order", "incapacity_from", "incapacity_to", "Incapacity end precedes start"
        ),
        incapacity_period,
        not_in_future("issue_date", "Issue date"),
    ],
    "correspondence": [not_in_future("letter_date", "Letter date")],
    "receipt": [not_in_future("receipt_date", "Receipt date")],
}


def validate(doc_type: str, values: Values, today: date | None = None) -> list[RuleOutcome]:
    today = today or date.today()
    outcomes: list[RuleOutcome] = []
    for rule in GENERIC_RULES + TYPE_RULES.get(doc_type, []):
        outcomes.extend(rule(doc_type, values, today))
    return outcomes


def blocking_errors(outcomes: list[RuleOutcome]) -> list[RuleOutcome]:
    return [o for o in outcomes if not o.passed and o.severity == "error"]
