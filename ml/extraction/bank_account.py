"""The British bank account an invoice asks to be paid into: a sort code and an account number.

Most British invoices print these instead of an IBAN. Both are read or neither, because one alone
names no account. Nothing is read if a page shows two accounts: which of them is the supplier's
can't be told from the text (ADR 0021).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# "10-20-30", "10 - 20 - 30", "10 20 30", "102030", "10-20-" with "30" in the next line. Some PDFs
# write the hyphen as a soft one, or as another dash.
_GAP = r"[ \t]{0,2}[-\u00ad\u2010-\u2015.]?\s{0,2}"
_SORT = re.compile(rf"(?<!\d)(?<!\d[/.,\-])\d{{2}}{_GAP}\d{{2}}{_GAP}\d{{2}}(?![\d/]|[.,-]\d)")
# "BSB" is what an accounting program's Australian template calls it. Not "Sorting Code Number": on a
# paying-in slip that is the bank's own.
_SORT_LABEL = re.compile(r"\b(?:sort[ \t]*code|sort(?=[ \t]*(?:no\b|[:.\-]|\d))|s/c|bsb)\b", re.IGNORECASE)
_ACCOUNT = re.compile(r"(?<!\d)(?<!\d[/.,\-])(?:\d{8}|\d{4} \d{4})(?![\d/]|[.,-]\d)")
_ACCOUNT_LABEL = re.compile(
    r"\b(?:account|acct?|a/c)\b\.?[ \t]*(?:number|num|no|nr|code|#)?[ \t]*[.:#\-\u2013=]*\s{0,3}$",
    re.IGNORECASE)
# What else has eight digits: a company's or a charity's registration, a telephone or invoice number.
_OTHER_LABEL = re.compile(
    r"(?:reg(?:istration|istered)?|company|charity|vat|tax|utr|invoice|order|customer|client|tel|phone|"
    r"mobile|fax|ref(?:erence)?)\b\.?[ \t]*(?:number|num|no|nr|#)?[ \t]*[.:#\-\u2013=]*\s{0,3}$",
    re.IGNORECASE)
_AFTER_LABEL = 60  # characters: another label can stand between, as in a table's headings
_APART = 160  # characters between a sort code and its account number


@dataclass(frozen=True)
class Account:
    page: int  # from 0
    sort_code: tuple[int, int]
    account_number: tuple[int, int]


def sort_code(raw: str) -> str | None:
    """"10-20-30", however it is printed."""
    digits = re.sub(r"[\s.\-\u00ad\u2010-\u2015]", "", raw)
    return f"{digits[:2]}-{digits[2:4]}-{digits[4:]}" if re.fullmatch(r"[0-9]{6}", digits) else None


def account_number(raw: str) -> str | None:
    digits = re.sub(r"\s", "", raw)
    return digits if re.fullmatch(r"[0-9]{8}", digits) else None


def _sort_codes(text: str) -> list[tuple[int, int]]:
    found = []
    for label in _SORT_LABEL.finditer(text):
        m = _SORT.search(text, label.end(), label.end() + _AFTER_LABEL)
        if m and m.span() not in found:
            found.append(m.span())
    return found


def _nearest(text: str, code: tuple[int, int]) -> tuple[int, int] | None:
    """The account number that belongs to a sort code: a labelled one, or else the closest."""
    numbers = []
    for m in _ACCOUNT.finditer(text, max(0, code[0] - _APART), code[1] + _APART):
        before = text[max(0, m.start() - 40):m.start()]
        if m.start() < code[1] and m.end() > code[0]:
            continue
        if re.search(r"\d $", before) and m.start() != code[1] + 1:  # a part of a longer number
            continue
        labelled = bool(_ACCOUNT_LABEL.search(before))
        if not labelled and (" " in m[0] or _OTHER_LABEL.search(before)):
            continue
        distance = code[0] - m.end() if m.end() <= code[0] else m.start() - code[1]
        numbers.append((not labelled, distance, m.span()))
    return min(numbers)[2] if numbers else None


def find(pages: list[str]) -> Account | None:
    """The only account on the pages."""
    accounts: dict[tuple[str | None, str | None], Account] = {}
    for page, text in enumerate(pages):
        for code in _sort_codes(text):
            if number := _nearest(text, code):
                key = sort_code(text[slice(*code)]), account_number(text[slice(*number)])
                accounts.setdefault(key, Account(page, code, number))
    return next(iter(accounts.values())) if len(accounts) == 1 else None
