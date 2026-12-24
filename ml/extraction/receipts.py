"""The fields of a shop's receipt (rules-1.26.0): shop, date, total and currency.

A total stays without a review hint only when something else on the receipt confirms it: the cash less
the change, what a card paid, or the sum before tax and the tax. A receipt prints many amounts called
"total", and a scan misreads digits, so the amount behind the word alone isn't enough.

Developed on 530 of SROIE's receipts (CC BY 4.0; docs/evaluation/receipt-fields.md). Every pattern
works on one line and has bounded repetitions.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from decimal import Decimal
from itertools import pairwise
from math import inf

from ml.extraction import parsers as p

# Review hint (message in backend/app/workflows/processing/routing.py): nothing on the receipt confirms
# the total, or something contradicts it.
TOTAL_NOT_CONFIRMED = "total_not_confirmed"
# The shop's name is only a guess by its place: it doesn't end like a company's.
SHOP_UNCERTAIN = "shop_uncertain"


@dataclass(frozen=True)
class Read:
    value: str
    start: int
    end: int
    strength: float
    hints: tuple[str, ...] = ()


# --- Total ---------------------------------------------------------------------------------------

MAX_LINES = 400  # a longer text isn't a receipt, and comparing its amounts would take long
ROUNDING = Decimal("0.05")  # a total and the same total rounded to the nearest coin

# "Total" as a scan may read it: "T0ta1", "Fata1", "Jotai".
_TOTAL = r"[tfjli][oa0]ta ?[li1!|\])k]"
_LABEL = re.compile(rf"(?<![^\W\d_]){_TOTAL}s?(?![^\W\d_])", re.IGNORECASE)
# The labels that name the amount to pay, whatever else is called a total.
_PAYABLE = re.compile(
    rf"\b(?:grand|final|nett?|bill|round(?:ed|ing)?)[ \t]{{1,3}}{_TOTAL}|{_TOTAL}[ \t]{{1,3}}after|"
    r"\b(?:total|amount|amt)[ _](?:payable|due)|\bto[ \t]{1,3}be[ \t]{1,3}paid\b|"
    r"\bnett?[ \t]{1,3}(?:amount|amt)\b", re.IGNORECASE)
_TAX_WORD = r"(?:[g6b]st|tax)"
_BEFORE_TAX = re.compile(r"\bsu[^\W\dm]\w?[ _.\-]{0,3}t[oa]|\b[eb]xc?[clo]|\bbefore\b", re.IGNORECASE)
# Other totals: of the items, the points, the tax or the discount.
_OTHER_TOTAL = re.compile(
    r"\bq[tu]|\b[oa]ty\b|\bitems?\b|\bpoints?\b|\bdisc|\bsav(?:ed|ings?)|\bincl\w{0,6}[ \t]{1,3}in[ \t]|"
    rf"\bt[oa]ta[l1!][ \t]{{1,3}}{_TAX_WORD}\b(?!\W{{0,3}}inc)|\b{_TAX_WORD}[ \t]{{1,3}}t[oa]ta|"
    rf"^\W{{0,3}}{_TAX_WORD}\b", re.IGNORECASE)
# The heading of a table with the tax per rate. The totals below it are the table's own.
_TAX_TABLE = re.compile(r"\b(?:[gc6b]s[t7]|[g6]57|tax)[ \t]{0,3}(?:summ?ary|analysis)|\bsumm?ary\b",
                        re.IGNORECASE)
_ROUNDING_LINE = re.compile(r"\bround|\badj", re.IGNORECASE)
_CHANGE = re.compile(r"\bchanges?\b", re.IGNORECASE)
_PAID = re.compile(r"\b(?:cash|visa|master(?:card)?|credit|card|paid|payment|tender(?:ed)?|"
                   r"received)\b", re.IGNORECASE)
_TAX = re.compile(rf"\b(?:{_TAX_WORD}|serv\w{{0,4}}|svc)\b", re.IGNORECASE)

# An amount has two decimals. A scan can put a space beside the mark ("918. 00"), or lose the mark at
# the end of the line ("918 40").
_AMOUNT = re.compile(r"(?<![\d.,])(\d{1,3}(?:[.,]\d{3}){1,3}|\d{1,6})"
                     r"(?:[.,]| [.,]|[.,] )(\d{2})(?![\d%])(?![.,]\d)")
# "1 234,50": the amount above begins behind the space. "3 234.50" can also be three pieces.
_GROUP_BEFORE = re.compile(r"\d[ \u00a0\u202f]$")
_NO_MARK = re.compile(r"(?<![\d.,])(\d{1,6}) (\d{2})(?=[^\w%]{0,4}$)")


@dataclass(frozen=True)
class Amount:
    value: Decimal
    start: int
    end: int
    line: int
    payable: bool = False


@dataclass
class _Lines:
    """The amounts of a receipt by what their line says they are."""
    totals: list[Amount] = field(default_factory=list)
    before_tax: list[Amount] = field(default_factory=list)
    tax: list[Amount] = field(default_factory=list)
    rounding: list[Amount] = field(default_factory=list)
    paid: list[Amount] = field(default_factory=list)
    change: list[Amount] = field(default_factory=list)
    every: list[Amount] = field(default_factory=list)
    # Lines with a rounding, or with a total that can't be read: a total above isn't the last word.
    open: list[int] = field(default_factory=list)
    table: float = inf  # the line where the table of the tax rates begins
    cash_less_change: set[Decimal] = field(default_factory=set)


def _amount(m: re.Match, line: int) -> Amount:
    return Amount(Decimal(f"{re.sub('[.,]', '', m[1])}.{m[2]}"), m.start(), m.end(), line)


def _close(a: Amount, b: Amount) -> bool:
    return abs(a.value - b.value) <= ROUNDING


def _read_lines(text: str) -> _Lines:
    found = _Lines()
    end = -1
    for i, line in enumerate(text.split("\n", MAX_LINES)[:MAX_LINES]):
        start, end = end + 1, end + 1 + len(line)
        amounts = [_amount(m, i) for m in _AMOUNT.finditer(text, start, end)]
        last = amounts[-1:]
        found.every += amounts
        if found.table > i and _TAX_TABLE.search(line):
            found.table = i
        label, payable = _LABEL.search(line), _PAYABLE.search(line)
        if i >= found.table and not payable:
            continue
        if _CHANGE.search(line):
            found.change += last
        elif (label or payable) and not _BEFORE_TAX.search(line) and not _OTHER_TOTAL.search(line):
            behind = start + min(m.end() for m in (label, payable) if m)
            values = [a for a in amounts if a.start >= behind]
            if not amounts and (m := _NO_MARK.search(text, behind, end)):
                values = [_amount(m, i)]
            if values:
                found.totals.append(replace(values[-1], payable=bool(payable)))
            else:
                found.open.append(i)
        elif _PAID.search(line):
            found.paid += last
        elif _ROUNDING_LINE.search(line):
            if last and last[0].value > 1 and any(_close(last[0], t) for t in found.totals):
                found.totals += last  # "Rounding 918.35" under "Total 918.34"
            else:
                found.rounding += last
                if not last or last[0].value:
                    found.open.append(i)
        elif _BEFORE_TAX.search(line):
            found.before_tax += last
        elif _TAX.search(line):
            found.tax += last
    found.cash_less_change = {cash.value - change.value for cash in found.paid for change in found.change}
    return found


def _paid(found: _Lines, total: Amount) -> bool:
    """Whether the cash less the change was this total, or, where there is no change, the same amount was
    paid. Not where a sum above was half as much again: a scan can misread the same digit twice, and with
    a voucher a person says which sum counts."""
    if any(a.line < total.line and total.value * 3 < a.value * 2 for a in found.totals + found.before_tax):
        return False
    if any(a.value for a in found.change):
        return total.value in found.cash_less_change
    return any(_same_elsewhere(a, total) for a in found.paid) and not _contradicted(found, total)


def _same_elsewhere(a: Amount, total: Amount) -> bool:
    return a.value == total.value and a.line != total.line


def _contradicted(found: _Lines, total: Amount) -> bool:
    """Whether a sum above the total was higher, or the amount to pay is another one."""
    higher = any(a.line < total.line and a.value > total.value and not _close(a, total)
                 for a in found.totals + found.before_tax)
    return higher or any(t.payable and not _close(t, total) for t in found.totals)


def _adds_up(found: _Lines, total: Amount) -> bool:
    """Whether other amounts on the receipt give the same total, and nothing below it can change it."""
    if any(line > total.line for line in found.open) or _contradicted(found, total):
        return False
    # The same sum elsewhere, or the total before the rounding.
    if (any(_same_elsewhere(a, total) for a in found.before_tax)
            or any(t.line != total.line and _close(t, total) for t in found.totals)):
        return True
    if any(total.line < a.line < found.table and a.value == total.value for a in found.every):
        return True
    steps = {s * a.value for a in found.rounding if a.value <= ROUNDING for s in (1, -1)} | {Decimal(0)}
    taxes = [a.value for a in found.tax]
    sums = {a.value + t for a in found.totals + found.before_tax for t in (*taxes, sum(taxes)) if t}
    # In a row of the tax table, the tax stands behind the sum. No rate is as high as a third.
    sums |= {a.value + b.value for a, b in pairwise(found.every)
             if a.line == b.line and 0 < b.value * 3 < a.value}
    return any(s + step == total.value for s in sums for step in steps)


def read_total(text: str) -> Read | None:
    found = _read_lines(text)
    hints = ()
    if paid := [t for t in found.totals if _paid(found, t)]:
        total = paid[-1]
    elif paid := [a for a in found.paid for t in found.totals for r in found.rounding
                  if a.line > t.line and 0 < abs(a.value - t.value) == r.value <= ROUNDING]:
        total = paid[-1]  # the rounded total stands only in the payment
    elif found.totals:
        total = found.totals[-1]
        if not _adds_up(found, total):
            hints = (TOTAL_NOT_CONFIRMED,)
    elif found.change:
        # No total can be read, but the cash less the change stands somewhere.
        payment = {a.line for a in found.paid + found.change}
        agreed = [a for a in found.every if a.line not in payment and _paid(found, a)]
        if len({a.value for a in agreed}) != 1:
            return None
        total = agreed[0]
    elif len({a.value for a in found.paid}) == 1:
        total, hints = found.paid[0], (TOTAL_NOT_CONFIRMED,)
    else:
        return None
    return Read(f"{total.value:.2f}", total.start, total.end, 0.95, hints)


def cut_at_a_space(before: str, amount: str) -> bool:
    """Whether the amount may be the end of one with a space between the thousands."""
    return bool(re.match(r"\d{3}(?!\d)", amount) and _GROUP_BEFORE.search(before))


# --- Date ----------------------------------------------------------------------------------------

# A scan can put a space behind a dash and read a zero as a letter: "27-09- 2019", "O3/11/19".
_NUMERIC = r"[\dO]\d?[-/.] ?[\dO]\d?[-/.] ?(?:20\d{2}|\d{2})"
_WITH_MONTH = rf"\d{{1,2}}[ /\-]?(?:{p.MONTH_ALT})[ /.\-]{{0,2}}(?:20\d{{2}}|\d{{2}})"
_DATE = re.compile(rf"(?<![\w./\-])(?:20\d{{2}}[-/.]\d{{1,2}}[-/.]\d{{1,2}}|{_NUMERIC}|{_WITH_MONTH})"
                   r"(?![\d/]|[-.]\d)", re.IGNORECASE)


def _parse_date(raw: str, order: str | None) -> tuple[str | None, bool]:
    """The date, and whether it could also be read month first."""
    a, b, c = re.findall(r"\d+|[^\W\d_]+", re.sub(r"O(?=\d)", "0", raw, flags=re.IGNORECASE))
    if len(a) == 4:
        return p.parse_date(f"{a}/{b}/{c}")[0], False
    year = c if len(c) == 4 else f"20{c}"
    if not b.isdigit():
        return p.parse_date(f"{a} {b} {year}")[0], False
    numeric = f"{a}/{b}/{year}"
    return p.parse_date(numeric, order)[0], order is None and p.date_order_ambiguous(numeric)


def read_date(text: str, order: str | None, order_unknown: str) -> Read | None:
    """The first date. `order`: the receipt's order of day and month if it shows one; `order_unknown`: the
    hint for a date that can be read both ways. A date in the future is flagged by the validation, which
    knows the day (backend/app/workflows/validation.py)."""
    for m in _DATE.finditer(text):
        value, both = _parse_date(m[0], order)
        if value:
            return Read(value, m.start(), m.end(), 0.9, (order_unknown,) if both else ())
    return None


# --- Shop ----------------------------------------------------------------------------------------

SHOP_LINES = 5  # the first lines with words, where a shop's name stands
ABOVE_ADDRESS = 2  # the first of them, where the one above the address is a name
MAX_LINE = 100
# What a company's name ends in. A scan often reads "SDN" as "SON".
_SDN_BHD = r"s[do0]n\.?[ \t]{0,2}bhd\b\.?|s/b\b"
_COMPANY = re.compile(rf"\b(?:{_SDN_BHD}|(?:bhd|enterprise|trading)\b|"
                      r"company\b(?![ \t]{0,3}(?:re[gq]|no)))", re.IGNORECASE)
_NOTHING_BEHIND = re.compile(rf"\b(?:{_SDN_BHD})", re.IGNORECASE)
# The rest of a name that began on the line above: "SDN BHD", "CO. (M) SDN BHD", "TRADING".
_REST_OF_NAME = re.compile(r"\W{0,3}(?:(?:co\b\.?|\([a-z ]{1,20}\))[ \t]{0,2}){0,3}(?:s[do0]n\b|bhd\b|"
                           r"(?:trading|enterprise|company)\W{0,3}$)", re.IGNORECASE)
# "(123456-X)" or "123456-X" behind the name.
_REGISTRATION = re.compile(r"[ \t]{0,3}[(\[{][^()\[\]{}]{0,30}\d[^()]{0,30}(?:[)\]}].{0,5})?$"
                           r"|[ \t]{1,3}\(?\d{4,12}[-\w]{0,4}\)?\W{0,3}$")
_ADDRESS = re.compile(r"^\W{0,3}(?:(?:n[oq0]|lot|jalan|jln|level|unit|tel|gst|reg|roc|"
                      r"(?:co|company)\b.{0,6}(?:reg|no))\b|[a-z]{0,3}\d)|\d{5}|"
                      # A Swedish postcode and its town: "211 34 Malmö".
                      r"(?<!\d)\d{3} \d{2}(?=[ \t]{1,3}[^\W\d_]{2})", re.IGNORECASE)
# The street on its own line: "Storgatan 14" above "211 34 Malmö".
_HOUSE_NUMBER = re.compile(r"[ \t]\d{1,3}[ \t]?[a-z]?\W{0,3}$", re.IGNORECASE)
_POSTCODE_FIRST = re.compile(r"\W{0,3}\d{3} \d{2}[ \t]{1,3}[^\W\d_]{2}")


def _is_name(line: str) -> bool:
    letters = sum(c.isalpha() for c in line)
    return letters >= 5 and letters * 5 >= 3 * len(line.replace(" ", ""))


def read_shop(text: str) -> Read | None:
    """The first line that ends like a company's name, or else the one above the address or the
    registration number. Only at the top: further down stand the customer and the goods."""
    lines: list[tuple[int, str]] = []
    at = 0
    for line in text.split("\n"):
        # A line of stray marks doesn't count.
        if sum(c.isalpha() for c in line[:MAX_LINE]) >= 4 or re.search(r"\d{4}", line[:MAX_LINE]):
            lines.append((at, line[:MAX_LINE]))
            if len(lines) > SHOP_LINES:
                break
        at += len(line) + 1
    names = {i: name for i, (_, line) in enumerate(lines[:SHOP_LINES])
             if _is_name(name := _REGISTRATION.sub("", line))}
    company = [i for i, name in names.items() if _COMPANY.search(name)]
    streets = {i for i, ((_, line), (_, below)) in enumerate(pairwise(lines))
               if _HOUSE_NUMBER.search(line) and _POSTCODE_FIRST.match(below)}
    above = [i for i, name in names.items() if i < ABOVE_ADDRESS
             and i not in streets and not _ADDRESS.search(name)
             and i + 1 < len(lines) and (i + 1 in streets or _ADDRESS.search(lines[i + 1][1]))]
    if not company and not above:
        return None
    i = (company or above)[0]
    start, name = lines[i][0], names[i]
    if m := _NOTHING_BEHIND.search(name):
        name = name[:m.end()]  # behind it stand stray marks or a number
    end = start + len(name.rstrip())
    if i - 1 in names and (_REST_OF_NAME.match(name) or names[i - 1].rstrip().endswith("&")):
        start = lines[i - 1][0]
    value = p.clean_name(re.sub(r"\bS[O0]N(?=\.? ?BHD\b)", "SDN", text[start:end]))[0]
    return Read(value, start, end, 0.9, () if company else (SHOP_UNCERTAIN,)) if value else None


# --- Currency ------------------------------------------------------------------------------------

_CODE = "|".join(p.CURRENCY_CODES)
_DECIMALS = r"\d{1,6}[.,]\d{2}(?!\d)"
_WRITTEN = re.compile(rf"(?<![^\W_])(?:{_CODE}|kr)(?=\.?[ \t]{{0,3}}{_DECIMALS})"
                      rf"|(?<=\d[.,]\d\d)[ \t]{{0,3}}(?:{_CODE}|kr)(?![^\W_])", re.IGNORECASE)
_SYMBOL = re.compile(rf"(?<![^\W_])[€£](?=[ \t]{{0,2}}{_DECIMALS})")


def read_currency(text: str, total: Read | None) -> Read | None:
    """A currency written beside an amount, or a symbol before the total and another amount. One symbol
    alone is no evidence: a scan reads digits and letters as "£" or "€". "$" stands for the money of many
    countries, also on receipts in ringgit."""
    found = [(m[0].strip(), m.end() - len(m[0].strip()), m.end()) for m in _WRITTEN.finditer(text)]
    if not found and total:
        symbols = [(m[0], *m.span()) for m in _SYMBOL.finditer(text)]
        found = [s for s in symbols if 0 <= total.start - s[2] <= 2 and not text[s[2]:total.start].strip()
                 and sum(s[0] == other[0] for other in symbols) > 1]
    values = {p.parse_currency(mark) for mark, _, _ in found}
    return Read(values.pop(), *found[0][1:], 0.95) if len(values) == 1 else None
