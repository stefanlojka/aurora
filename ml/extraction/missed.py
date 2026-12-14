"""Optional fields the rules found nothing for, although the document seems to have a value.

An empty optional field normally means that the document has no such value. When its label is
printed with a fitting value close behind it ("End Date", then a date), the value was more
likely missed, and the extractor adds a review hint. The value isn't proposed: if the rules
could read it reliably, they would have.

The distance and the wording were chosen on training documents only, with the criteria in
docs/evaluation/README.md, "Warn about likely misses".
"""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass

from ml.extraction import parsers as p

# Between the label and the value. On the training documents, 40 missed two due dates and an end
# date that 80 finds, and more than 80 only added false alarms.
MAX_DISTANCE = 80
# Longer than any date. The search stops there, so a long page with many labels stays quick.
_LONGEST_VALUE = 40

# The wording a new kind of document is likely to use...
GENERAL_LABELS = {
    "due_date": (r"due[ _]date|date due|payment due|pay by|due on|due by|payable (?:by|on|before)|"
                 r"pay (?:on or )?before|payment deadline|last day (?:of|for) payment"),
    "end_date": (r"end date|ending date|expir(?:y|ation) date|expiry|termination date|expires on|"
                 r"terminates on|ends on|valid (?:until|through)|contract end|term ends"),
    "contract_value": (r"contract (?:value|total|price|amount|sum)|grand total|total consideration|"
                       r"(?:agreement|order) (?:value|total)|agreement (?:price|amount)|"
                       r"value of (?:the |this )?(?:contract|agreement)"),
}
# ...and the wording of US broadcasters' contracts (VRDU's development documents).
_BROADCAST_LABELS = {
    "end_date": r"contract dates|schedule dates|flight dates|flight",
    "contract_value": r"gross total|gross amount|totals",
}
LABELS = {name: "|".join(filter(None, (general, _BROADCAST_LABELS.get(name))))
          for name, general in GENERAL_LABELS.items()}

# Not part of a longer number. A hyphen may touch it: "04/06/26-05/03/26" is a range.
# "2024.07.26" isn't read, because it can be a version number, but it's worth a question.
_DATE = re.compile(rf"(?<![\d/])(?:{p.DATE_PATTERN}|{p.SHORT_DATE_PATTERN}|"
                   r"(?:19|20)\d{2}\.\d{1,2}\.\d{1,2})(?![\d/])", re.IGNORECASE)
# Any number: where the amount stands apart from its label, a count often follows it ("Grand
# Total: 24"). Not "(9)", a clause, nor a percentage or a number of days.
_AMOUNT = re.compile(rf"(?<!\()(?<!\( )(?:{p.MONEY_PATTERN})(?!\s*(?:%|days?\b))", re.IGNORECASE)
_VALUES = {"due_date": _DATE, "end_date": _DATE, "contract_value": _AMOUNT}
_BLANK_LINE = re.compile(r"\n[ \t]*\n")


@dataclass(frozen=True)
class Label:
    page_number: int
    start: int
    end: int


def find_label(name: str, pages: Sequence[str], read: Collection[tuple[int | None, int | None]],
               labels: str | None = None) -> Label | None:
    """The first label of this field with a fitting value after it, or None.

    `read` are the places (page number, start) of the values other fields were read from: in
    "payment due in 14 days. Date: 3 May 2026", the date is the invoice's. A blank line ends the
    search, because what follows it belongs to something else."""
    label_re = re.compile(rf"\b(?:{labels or LABELS[name]})\b", re.IGNORECASE)
    for number, text in enumerate(pages, 1):
        for label in label_re.finditer(text):
            last = label.end() + MAX_DISTANCE + _LONGEST_VALUE
            for value in _VALUES[name].finditer(text, label.end(), last):
                between = text[label.end():value.start()]
                if len(between) > MAX_DISTANCE or _BLANK_LINE.search(between):
                    break
                if not any(page == number and start is not None and value.start() <= start < value.end()
                           for page, start in read):
                    return Label(number, label.start(), label.end())
    return None
