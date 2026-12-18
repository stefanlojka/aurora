"""Optional fields the rules found nothing for, although the document seems to have a value.

An empty optional field normally means that the document has no such value. When its label is
printed with a fitting value close behind it ("End Date", then a date), the value was more
likely missed, and the extractor adds a review hint. The value isn't proposed: if the rules
could read it reliably, they would have.

The distance and the wording were chosen on training documents only, with the criteria in
docs/evaluation/README.md, "Warn about likely misses".

`find_damaged` does the same where the scan damaged the label or the value, so that no rule could
read them: "Payment. due: 2026-05-03", "Due date: June 14. 2026", "Our refcrence: REF/2026/0712"
(docs/evaluation/README.md, "rules-1.12.0"); since rules-1.20.0 also "June 10, 2O23",
"Subjcct: Change of address" and "IBAN: 5E80 9528 1899 ..." (docs/evaluation/misread-words.md).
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


# Labels as the extractor's own rules know them, and a few more. "until" is an ordinary word, so it
# counts only with a damaged date right behind it.
_DAMAGED_LABELS = {
    "due_date": ("due date", "date due", "payment due", "pay by", "payment deadline"),
    "end_date": ("end date", "ending date", "expiry date", "expiration date", "termination date",
                 "expires on", "terminates on", "in force until", "valid until", "valid through", "until"),
    "contract_value": ("contract value", "total contract value", "contract price", "contract amount",
                       "grand total", "total consideration", "total value", "agreement value"),
    "reference_number": ("our reference", "reference", "reference number"),
    "subject": ("subject",),
    "iban": ("iban",),
}
DAMAGED_FIELDS = frozenset(_DAMAGED_LABELS)
# What text recognition makes of a letter. Any other letter means another word: "and date" isn't
# "end date".
_MISREAD = {
    "a": "[aàáä]", "b": "[b8]", "c": "[ce]", "d": "(?:d|cl)", "e": "[ecé]", "g": "[g9]",
    "i": "[iíì1l|!]", "l": "[l1i|!]", "m": "(?:m|rn|nn|in)", "n": "(?:n|ri|ñ)", "o": "[o0ö]",
    "s": "[s5]", "u": "[uü]", "z": "[z2]",
}
_DIGIT = r"[\dOoIlSB]"
_GAP = r"(?:[ \t]{0,2}[.,:;/\-'’][ \t]{0,2}|[ \t])"
_YEAR = r"(?:[1l]9|2[0Oo])[\dOoIlSB]{2}"
_WORD = r"[^\W\d_]{3,9}"
# "20.06 2026", "2025-03-3O", "14 June. 2026", "Apni 8, 2023"
_DAMAGED_DATE = re.compile(
    rf"(?:{_DIGIT}{{1,2}}{_GAP}{_DIGIT}{{1,2}}{_GAP}{_YEAR}|{_YEAR}{_GAP}{_DIGIT}{{1,2}}{_GAP}{_DIGIT}{{1,2}}|"
    rf"{_DIGIT}{{1,2}}{_GAP}?{_WORD}{_GAP}{_YEAR}|{_WORD}{_GAP}{_DIGIT}{{1,2}}{_GAP}{_YEAR})(?![\d/])")
# "REF 2023-05994", "REF.2024-2 7078"
_DAMAGED_REFERENCE = re.compile(
    r"[A-Z]{2,5}(?:[ \t]{0,2}[/\-.,][ \t]{0,2}|[ \t])?\d[\dA-Z/\-. ]{3,}")
_REFERENCE = re.compile(r"\b(?=[A-Z0-9/\-]*\d)[A-Z]{2,5}[/\-]?[A-Z0-9][A-Z0-9/\-]{3,}")
# "5E80 9528 1899 9798", "SEB2 3855 0487 1324 94183193"
_DAMAGED_IBAN = re.compile(r"[A-Z5][A-Z0-9][\dOoIlSB]{2}(?:[ \t]?[\dA-Z]{4}){3,7}")
# A subject is any words: the label is what was damaged.
_SUBJECT = re.compile(r"[^\W\d_][^\n]{2,}")
_DAMAGED_VALUES = {"due_date": _DAMAGED_DATE, "end_date": _DAMAGED_DATE,
                   "reference_number": _DAMAGED_REFERENCE, "iban": _DAMAGED_IBAN, "subject": _SUBJECT}
# Labels only with a colon or the like behind them: "subject to the terms" and "quoting the
# reference above" aren't labels.
_PUNCTUATED = frozenset({"reference_number", "subject"})
_BEHIND_LABEL = re.compile(r"[ \t:;.,!'’|_\-]{0,5}")


def _damaged(label: str) -> re.Pattern[str]:
    words = ("".join(_MISREAD.get(ch, ch) for ch in word) for word in label.split())
    between = r"[ \t]{0,2}[.,:;]?[ \t]{0,2}"
    return re.compile(rf"(?<![A-Za-z0-9]){between.join(words)}(?![A-Za-z])", re.IGNORECASE)


_DAMAGED_PATTERNS = {name: tuple((label, _damaged(label)) for label in labels)
                     for name, labels in _DAMAGED_LABELS.items()}


def find_damaged(name: str, pages: Sequence[str],
                 read: Collection[tuple[int | None, int | None]]) -> Label | None:
    """The first label of this field that has a damaged value right behind it, or that is damaged
    itself and has a fitting value close behind it. `read` is the same as for `find_label`."""
    for number, text in enumerate(pages, 1):
        taken = [start for page, start in read if page == number and start is not None]
        for label, pattern in _DAMAGED_PATTERNS[name]:
            for m in pattern.finditer(text):
                value = _value_behind(name, label, text, m)
                if value and not any(value.start() <= start < value.end() for start in taken):
                    return Label(number, m.start(), m.end())
    return None


def _value_behind(name: str, label: str, text: str, m: re.Match[str]) -> re.Match[str] | None:
    behind = _BEHIND_LABEL.match(text, m.end())
    assert behind is not None  # it can match nothing at all
    if name in _PUNCTUATED and not re.search(r"[:;.,!]", behind[0]):
        return None
    if name in _DAMAGED_VALUES and (value := _DAMAGED_VALUES[name].match(text, behind.end())):
        return value
    if label == "until" or " ".join(m[0].lower().split()) == label:
        return None  # nothing is damaged: find_label has looked already
    if name not in _VALUES and name != "reference_number":
        return None  # a subject or an IBAN is only one with the value right behind its label
    value = (_REFERENCE if name == "reference_number" else _VALUES[name]).search(
        text, m.end(), m.end() + MAX_DISTANCE)
    return value if value and not _BLANK_LINE.search(text, m.end(), value.start()) else None
