"""The fields of a shop's receipt (rules-1.27.0): shop, date, total and currency.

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
from statistics import median

from ml.extraction import parsers as p
from ml.extraction.positions import Boxes

# Review hint (message in backend/app/workflows/processing/routing.py): nothing on the receipt confirms
# the total, or something contradicts it.
TOTAL_NOT_CONFIRMED = "total_not_confirmed"
# The shop's name is only a guess by its place: it doesn't end like a company's.
SHOP_UNCERTAIN = "shop_uncertain"
# The name got the marks of å, ä or ö from a second reading of the page.
MARKS_RESTORED = "marks_restored"
# A date without the century, read year first as in Sweden: "26-03-14".
DATE_YEAR_FIRST = "date_year_first"
# The receipt shows several days, and nothing says which one is the day of the purchase.
DATES_DIFFER = "dates_differ"
# No currency is printed; the receipt is Swedish.
CURRENCY_ASSUMED = "currency_assumed"


@dataclass(frozen=True)
class Read:
    value: str
    start: int
    end: int
    strength: float
    hints: tuple[str, ...] = ()
    parts: tuple[tuple[int, int], ...] = ()  # the places of a value that stands in several


_LINE = re.compile(r"[^\n]+")

# --- Language ------------------------------------------------------------------------------------

# Words and an address that a Swedish receipt prints. A scan reads "org.nr" also as "0rg nr".
_SWEDISH = re.compile(r"\bmoms|\bkvitto|\b[o0]rg(?:anisations)?[. \-]{0,2}n(?:r|ummer)\b|"
                      r"(?<=\d[.,]\d\d)[ \t]{0,3}kr\b|"
                      r"^\W{0,3}\d{3} \d{2}[ \t]{1,3}[^\W\d_]{3}", re.IGNORECASE | re.MULTILINE)


_SWEDISH_WORDS = re.compile(r"\bmoms|\bkvitto|\b[o0]rg(?:anisations)?[. \-]{0,2}n(?:r|ummer)\b|\btotalt\b|"
                            r"\bbetala\b|\bbetalt\b|\bsumma\b", re.IGNORECASE)


def is_swedish(text: str) -> bool:
    """Whether the receipt comes from Sweden. It can still be in English."""
    return bool(_SWEDISH.search(text))


def in_swedish(text: str) -> bool:
    return is_swedish(text) and bool(_SWEDISH_WORDS.search(text))


# --- Rows ----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Rows:
    """A receipt's text with each row in one line, and where its characters stand in the page's text."""
    text: str
    at: list[int] | None = None  # None: the text is the page's

    def place(self, read: Read | None) -> Read | None:
        if read is None or self.at is None:
            return read
        parts: list[tuple[int, int]] = []
        for i in range(read.start, read.end):
            if (k := self.at[i]) >= 0 and parts and parts[-1][1] == k:
                parts[-1] = (parts[-1][0], k + 1)
            elif k >= 0 and not self.text[i].isspace():
                parts.append((k, k + 1))
        return replace(read, start=min(s for s, _ in parts), end=max(e for _, e in parts),
                       parts=tuple(parts) if len(parts) > 1 else ())


def rows(text: str, starts: list[int], page_boxes: list[Boxes | None] | None) -> Rows:
    """The OCR can read a receipt's amounts as a column of their own, below all the words. A line that
    stands beside another one is put behind it. `starts`: where the pages begin in the text."""
    lines: list[tuple[float, float, float, float, int, int]] = []  # middle, height, left, right, start, end
    slopes: list[float] = []  # a scan is still a little tilted when the OCR reads it
    for page, (start, boxes) in enumerate(zip(starts, page_boxes or [], strict=False)):
        words = iter(sorted((s + start, e + start, box) for s, e, box in boxes or []))
        word = next(words, None)
        for m in _LINE.finditer(text, start, starts[page + 1] - 1 if page + 1 < len(starts) else len(text)):
            inside = []
            while word and word[0] < m.end():
                if word[0] >= m.start():
                    inside.append(word[2])
                word = next(words, None)
            if inside:
                first, last = inside[0], inside[-1]
                across = last[0] + last[2] - first[0] - first[2]
                if across > 0.3:
                    slopes.append((last[1] + last[3] - first[1] - first[3]) / across)
                lines.append((page + (first[1] + first[3]) / 2, median(b[3] - b[1] for b in inside),
                              min(b[0] for b in inside), max(b[2] for b in inside), *m.span()))
    if len(lines) > MAX_LINES:
        return Rows(text)
    behind: dict[int, int] = {}  # a line's start -> the start of the one it stands behind
    slope = median(slopes) if slopes else 0.0
    by_height = sorted((line[0] - slope * line[2], *line[1:]) for line in lines)
    for i, a in enumerate(by_height):
        for b in by_height[i + 1:]:
            if b[0] - a[0] > min(a[1], b[1]) / 2:
                break
            left, right = (a, b) if a[2] <= b[2] else (b, a)
            if left[3] <= right[2] and right[4] not in behind:
                behind[right[4]] = left[4]
    if not behind:
        return Rows(text)
    groups: dict[int, list[tuple[float, int, int]]] = {}
    for _, _, x, _, start, end in lines:
        first, seen = start, set()
        while first in behind and first not in seen:
            seen.add(first)
            first = behind[first]
        groups.setdefault(first, []).append((x, start, end))
    out, at = [], []
    for _, group in sorted(groups.items()):
        for k, (_, start, end) in enumerate(sorted(group)):
            out.append(("" if not out else " " if k else "\n") + text[start:end])
            at += [-1] * (len(out[-1]) - (end - start)) + list(range(start, end))
    return Rows("".join(out), at)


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
class Words:
    """What the lines of a receipt are called in one language, and how it prints an amount."""
    label: re.Pattern
    payable: re.Pattern
    before_tax: re.Pattern
    other_total: re.Pattern
    tax_table: re.Pattern | None
    rounding: re.Pattern
    change: re.Pattern
    paid: re.Pattern
    tax: re.Pattern
    amount: re.Pattern = _AMOUNT
    discount: re.Pattern | None = None
    price: re.Pattern | None = None  # names the total only where nothing else does: "Pris 86,00"
    beside: re.Pattern | None = None  # what a total's line can say about its tax
    largest_step: Decimal = ROUNDING  # by which a line that says so rounds the total
    # Whether a payment of another amount contradicts the total, and a printed discount explains why a
    # sum above it was higher.
    strict: bool = False

    def names_an_amount(self, line: str) -> bool:
        return any(kind and kind.search(line) for kind in (
            self.label, self.payable, self.before_tax, self.rounding, self.change, self.paid, self.tax,
            self.discount, self.price))


ENGLISH = Words(_LABEL, _PAYABLE, _BEFORE_TAX, _OTHER_TOTAL, _TAX_TABLE, _ROUNDING_LINE, _CHANGE, _PAID, _TAX)

# Swedish words. A scan often loses the marks above å, ä and ö, or reads "Ö" as a zero.
_DASH = r"[-\u2013\u2014]"
_KRONOR = r"\d{1,3}(?:[ .]\d{3}){1,2}|\d{1,6}"
# "12 995,00", "12.995,00" and "12995,00", with a stray mark "12. 995,00";
# without decimals only with a sign of money: "45:-", "45 kr".
_SWEDISH_AMOUNT = re.compile(
    r"(?<![\d.,])(?<!\d:)(?<!\d: )"
    r"(?:(\d{1,3}(?:(?:[ .,\u00a0\u202f]|[.,:] )\d{3}){1,2}|\d{1,6})"
    r"(?:[.,]|[.,] | [.,])(\d{2})"
    r"(?![\d%])(?![.,]\d)"
    rf"|({_KRONOR})(?=[ \t]?[:,.;][ \t]?{_DASH}(?!\d)|[ \t]{{0,2}}(?:kr|sek)\b)"
    rf"|(?<=\bsek )({_KRONOR})(?![\d.,:]))", re.IGNORECASE)
# "174:00" is an amount only on a line that names one, and not beside a date.
_COLON_AMOUNT = re.compile(r"(?<![\d.,:])(\d{1,6}): ?(\d{2})(?![\d:]|[.,]\d)")
_BEFORE_WORD = r"f[öo0]re|exkl\w{0,6}"
SWEDISH = Words(
    label=re.compile(rf"\b(?:slut|k[öo]pe|kvitto)?summa\b|\btill betalning\b|"
                     r"\btotalpris\b|^\W{0,3}pris ink\w{0,6}\.? moms\b|"
                     rf"{_LABEL.pattern}|\b{_TOTAL}t(?:summa|belopp)?\b|"
                     r"\btotal(?:summa|belopp)\b|"
                     r"\batt[ .:]{1,2}betala\b", re.IGNORECASE),
    payable=re.compile(r"\batt[ .:]{1,2}betala\b|\btill betalning\b|\bavrundat\b", re.IGNORECASE),
    before_tax=re.compile(rf"\bdelsumma|\bnetto|\bsub|\b(?:{_BEFORE_WORD})\b", re.IGNORECASE),
    other_total=re.compile(r"\bvaror\b|\bantal\b|\bartik\w|\d ?st\b|\brabatt|\bspara[dt]|\bpo[äa]ng|\bbonus|"
                           r"\bmoms", re.IGNORECASE),
    tax_table=None,  # its rows have no words
    rounding=re.compile(r"\b[öo0]res\w|\bavrundning", re.IGNORECASE),
    change=re.compile(r"\bv[äa]xel|\btillbaka\b|\b[åa]ter\b", re.IGNORECASE),
    paid=re.compile(r"^\W{0,3}k[öo]p\b|\bkontant|\b(?:bank|konto|betal|kredit|debet)?kort(?:k[öo]p|betalning)?\b|\bswish\b|\bbetalt\b|\bmottaget\b|"
                    r"\berh[åa]llet\b|\berlagt\b|\bbetalning\b|\bbetals[äa]tt\b|\bvisa\b|\bmastercard\b|"
                    r"\bmaestro\b|\bamex\b|\bamerican express\b|\bklarna\b|\b(?:apple|google) ?pay\b|"
                    r"\bbelopp\b|\bavgift\b", re.IGNORECASE),
    tax=re.compile(r"\bmoms", re.IGNORECASE),
    amount=_SWEDISH_AMOUNT,
    discount=re.compile(r"\brabatt|\bavdrag\b", re.IGNORECASE),
    price=re.compile(r"^\W{0,3}pris\b", re.IGNORECASE),
    # "Totalt inkl. moms 125,00" and "Totalt 125,00 varav moms 25,00" are totals.
    beside=re.compile(r"\bink(?:l|lusive)?\b\.?[ \t]?moms\w{0,3}|\bvarav\b.*", re.IGNORECASE),
    largest_step=Decimal("0.50"),  # there are no coins under one krona
    strict=True)
# The goods came back, or the paper says that it isn't a receipt. "Returer inom 30 dagar" is neither.
_NOT_A_PURCHASE = re.compile(
    r"^\W{0,3}(?:retur(?:k[öo]p|kvitto)?\b[^\w\n]{0,3}(?:$|[^\n]{0,40}\d[.,]\d\d)|[åa]terbetal(?:at|ning)\b|"
    r"[åa]terk[öo]p\b)|\bej kvitto\b", re.IGNORECASE | re.MULTILINE)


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
    words: Words
    totals: list[Amount] = field(default_factory=list)
    before_tax: list[Amount] = field(default_factory=list)
    tax: list[Amount] = field(default_factory=list)
    rounding: list[Amount] = field(default_factory=list)
    paid: list[Amount] = field(default_factory=list)
    change: list[Amount] = field(default_factory=list)
    discounts: list[Amount] = field(default_factory=list)
    price: list[Amount] = field(default_factory=list)
    every: list[Amount] = field(default_factory=list)
    # Lines with a rounding, or with a total that can't be read: a total above isn't the last word.
    open: list[int] = field(default_factory=list)
    table: float = inf  # the line where the table of the tax rates begins
    cash_less_change: set[Decimal] = field(default_factory=set)


def _amount(m: re.Match, line: int) -> Amount:
    whole = next(filter(None, (m[1], *m.groups()[2:])))
    return Amount(Decimal(f"{re.sub(r'[^0-9]', '', whole)}.{m[2] or '00'}"), m.start(), m.end(), line)


def _close(a: Amount, b: Amount) -> bool:
    return abs(a.value - b.value) <= ROUNDING


def _read_lines(text: str, words: Words) -> _Lines:
    found = _Lines(words)
    end = -1
    for i, line in enumerate(text.split("\n", MAX_LINES)[:MAX_LINES]):
        start, end = end + 1, end + 1 + len(line)
        amounts = [_amount(m, i) for m in words.amount.finditer(text, start, end)]
        if words.strict and not amounts and words.names_an_amount(line) and not _DATE.search(line):
            amounts = [_amount(m, i) for m in _COLON_AMOUNT.finditer(text, start, end)]
        last = amounts[-1:]
        found.every += amounts
        if words.tax_table and found.table > i and words.tax_table.search(line):
            found.table = i
        label, payable = words.label.search(line), words.payable.search(line)
        if i >= found.table and not payable:
            continue
        named, until = line, end
        if words.beside and (label or payable):
            named = words.beside.sub("", line)
            if (m := words.beside.search(line)) and m[0][:1] in "vV":
                until = start + m.start()
        if words.change.search(line):
            found.change += last
        elif (label or payable) and not (words.before_tax.search(named) or words.other_total.search(named)):
            behind = start + min(m.end() for m in (label, payable) if m)
            values = [a for a in amounts if behind <= a.start < until]
            if not amounts and (m := _NO_MARK.search(text, behind, end)):
                values = [_amount(m, i)]
            if values:
                found.totals.append(replace(values[-1], payable=bool(payable)))
            else:
                found.open.append(i)
        elif words.paid.search(line):
            found.paid += last
        elif words.rounding.search(line):
            if last and last[0].value > 1 and any(_close(last[0], t) for t in found.totals):
                found.totals += last  # "Rounding 918.35" under "Total 918.34"
            else:
                found.rounding += last
                if not last or last[0].value:
                    found.open.append(i)
        elif words.before_tax.search(line):
            found.before_tax += last
        elif words.discount and words.discount.search(line):
            found.discounts += last
        elif words.tax.search(line):
            found.tax += last
        elif words.price and words.price.search(line):
            found.price += last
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
    steps = {r.value for r in found.rounding if r.value <= found.words.largest_step}
    off = [d.value for d in found.discounts]

    def differs(a: Amount) -> bool:
        return not _close(a, total) and abs(a.value - total.value) not in steps

    higher = any(a.line < total.line and a.value > total.value and differs(a)
                 and a.value - total.value not in (*off, sum(off)) for a in found.totals + found.before_tax)
    if found.words.strict and (paid := [a.value for a in found.paid]):
        given = found.cash_less_change if any(a.value for a in found.change) else {*paid, sum(paid)}
        if total.value not in given:
            return True
    return higher or any(t.payable and differs(t) for t in found.totals)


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
    steps = {s * a.value for a in found.rounding if a.value <= found.words.largest_step for s in (1, -1)}
    steps.add(Decimal(0))
    taxes = [a.value for a in found.tax]
    sums = {a.value + t for a in found.totals + found.before_tax for t in (*taxes, sum(taxes)) if t}
    # In a row of the tax table, the tax stands behind the sum. No rate is as high as a third.
    sums |= {a.value + b.value for a, b in pairwise(found.every)
             if a.line == b.line and 0 < b.value * 3 < a.value}
    return any(s + step == total.value for s in sums for step in steps)


def _larger(found: _Lines, total: Amount, text: str) -> bool:
    """Whether another amount than the money given is larger than the total, and no discount explains it: a
    scan can lose the first digit of "1 218,00" in the total and in the payment."""
    money = {a.line for a in found.paid + found.change}
    return not found.discounts and any(
        a.value - total.value > found.words.largest_step for a in found.every
        if a.line not in money and " " not in text[a.start:a.end])  # "3 120,50" may be three pieces


def read_total(text: str) -> Read | None:
    words = SWEDISH if in_swedish(text) else ENGLISH
    found = _read_lines(text, words)
    hints = ()
    if paid := [t for t in found.totals if _paid(found, t)]:
        total = paid[-1]
    elif paid := [a for a in found.paid for t in found.totals for r in found.rounding
                  if a.line > t.line and 0 < abs(a.value - t.value) == r.value <= words.largest_step]:
        total = paid[-1]  # the rounded total stands only in the payment
    elif found.totals:
        total = found.totals[-1]
        # "3 120,50" can also be three pieces at 120,50: only the payment tells.
        pieces = words is SWEDISH and re.search(r"\d[.,:]? \d{3}", text[total.start:total.end])
        if pieces or not _adds_up(found, total):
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
    elif len({a.value for a in found.price}) == 1:
        total, hints = found.price[0], (TOTAL_NOT_CONFIRMED,)
    else:
        return None
    if words is SWEDISH and (not total.value or _larger(found, total, text) or _NOT_A_PURCHASE.search(text)):
        hints = (TOTAL_NOT_CONFIRMED,)
    return Read(f"{total.value:.2f}", total.start, total.end, 0.95, hints)


def cut_at_a_space(before: str, amount: str) -> bool:
    """Whether the amount may be the end of one with a space between the thousands."""
    return bool(re.match(r"\d{3}(?!\d)", amount) and _GROUP_BEFORE.search(before))


# --- Date ----------------------------------------------------------------------------------------

MAX_DATES = 20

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


_CLOCK = r"(?:[01]\d|2[0-3])[:.]?[0-5]\d"
# Year first: "26-03-14", and without marks only where a time or the word "date" shows that it's a date:
# "260314 17:42", "Datum: 20260314". Day first with a space before the year: "14/3 2026", "14/3 -26".
_YEAR_FIRST = r"\d{2}-\d{2}-\d{2}"
_NO_MARKS = (rf"(?:(?<=datum )|(?<=datum: )|(?<=datum:))(?:20)?\d{{6}}"
             rf"|(?:20)?\d{{6}}(?=[ \t]{{1,3}}(?:kl\.?[ \t]?|tid:?[ \t]?)?{_CLOCK}(?!\d))")
_SWEDISH_DATE = re.compile(rf"(?<![\w./\-])(?:{_YEAR_FIRST}|{_NO_MARKS}|"
                           r"\d{1,2}/\d{1,2} (?:20\d{2}|-\d{2}))"
                           r"(?![\d/]|[-.]\d)", re.IGNORECASE)
# The last day to return the goods, or the day of a journey, isn't the day of the purchase.
_OTHER_DAY = re.compile(
    r"\b(?:byt|retur|[öo]ppet k[öo]p|senast|giltig|g[äa]ller|t\.?o\.?m|till och med|avg[åa]ng|ankomst|"
    r"(?:av|ut|[åa]ter|hem)resa|resdatum|leverans|h[äa]mtas|inl[äa]mnad|best[äa]lld|n[äa]sta|bokad|b[äa]st f|"
    r"f[öo]dd)", re.IGNORECASE)
_BOUGHT = re.compile(r"\bk[öo]p(?:t|datum|tid|es)\b|betal(?:d|t|ning)\b|\bs[åa]lt?d\b|\bf[öo]rs[äa]ljning|"
                     r"\butf[äa]rdad", re.IGNORECASE)
_DATE_WORD = re.compile(r"\b(?:kvitto)?datum\b(?:[/ ]?tid)?", re.IGNORECASE)
# Words beside a date that don't say whose day it is.
_PLAIN_WORD = re.compile(
    rf"{_DATE_WORD.pattern}|\b(?:tid|kl|den|kassa|kvitto(?:nr)?|nr|(?:m[åa]n|tis|ons|tor|fre|l[öo]r|s[öo]n)\w{{0,5}})\b",
    re.IGNORECASE)
_TIME_BEHIND = re.compile(rf"[ \t,;]{{0,3}}(?:kl\.?|tid:?|klockan)?[ \t]{{0,2}}{_CLOCK}(?!\d)", re.IGNORECASE)
_TIME_BEFORE = re.compile(rf"(?<!\d){_CLOCK}(?::\d\d)?[ \t,]{{1,3}}$")


def _swedish_date(raw: str) -> tuple[str | None, bool]:
    """The date, and whether its order had to be assumed."""
    a, *rest = re.findall(r"\d+", raw)
    if "/" in raw:
        month, year = rest
        return p.parse_date(f"{a}/{month}/{year if len(year) == 4 else f'20{year}'}", "dmy")[0], False
    digits = "".join((a, *rest))
    century = "" if len(digits) == 8 else "20"
    return p.parse_date(f"{century}{digits[:-4]}-{digits[-4:-2]}-{digits[-2:]}")[0], bool(century)


def _read_swedish_date(text: str, order: str | None, order_unknown: str) -> Read | None:
    """The day of the purchase. One without the century is confirmed by the same date printed in full."""
    found: list[Read] = []
    in_full = set()
    for m in sorted((*_SWEDISH_DATE.finditer(text), *_DATE.finditer(text)), key=lambda m: m.start()):
        if found and m.start() < found[-1].end:
            continue  # the same place, read as a Swedish date already
        swedish = m.re is _SWEDISH_DATE
        value, unsure = _swedish_date(m[0]) if swedish else _parse_date(m[0], order)
        if value is None:
            continue
        hint = DATE_YEAR_FIRST if swedish else order_unknown
        found.append(Read(value, m.start(), m.end(), 0.9, (hint,) if unsure else ()))
        if not unsure and re.search(r"20\d\d", m[0]):
            in_full.add(value)
        if len(found) == MAX_DATES:
            break
    day, clear = _day_of_purchase(text, found)
    if day is None:
        return None
    hints = () if day.value in in_full else day.hints
    return replace(day, hints=hints if clear else (*hints, DATES_DIFFER))


def _day_of_purchase(text: str, found: list[Read]) -> tuple[Read | None, bool]:
    """The date whose line says most clearly that it's the purchase's, and whether that is certain."""
    def rank(d: Read) -> int:
        """0: another day; 1: nothing says; 2: "Datum"; 3: a time beside it; 4: "Köpt"; 5: both."""
        before = text[text.rfind("\n", 0, d.start) + 1:d.start]
        if _OTHER_DAY.search(before):
            return 0
        timed = _TIME_BEHIND.match(text, d.end) or _TIME_BEFORE.search(before)
        if _BOUGHT.search(before):
            return 5 if timed else 4
        return 3 if timed else 2 if _DATE_WORD.search(before) else 1

    ranks = [rank(d) for d in found]
    best = max(ranks, default=0)
    if not best:
        return None, False
    first = [d for d, r in zip(found, ranks, strict=True) if r == best]
    day = first[0]
    if all(d.value == day.value for d in found):
        return day, True
    before = text[text.rfind("\n", 0, day.start) + 1:day.start]
    # A word that isn't known can say that the date is another day's.
    unknown = best < 4 and re.search(r"[^\W\d_]{3}", _PLAIN_WORD.sub("", before))
    rivals = first if best > 1 else [d for d, r in zip(found, ranks, strict=True) if r]
    return day, not unknown and all(d.value == day.value for d in rivals)


def read_date(text: str, order: str | None, order_unknown: str) -> Read | None:
    """The first date. `order`: the receipt's order of day and month if it shows one; `order_unknown`: the
    hint for a date that can be read both ways. A date in the future is flagged by the validation, which
    knows the day (backend/app/workflows/validation.py)."""
    if is_swedish(text):
        return _read_swedish_date(text, order, order_unknown)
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
# On a Swedish receipt also with the postcode misread, or without one: "Org.nr" stands below the name.
_SWEDISH_ADDRESS = re.compile(
    r"(?:gata|gatan|v[äa]g|v[äa]gen|gr[äa]nd|gr[äa]nden|torg|torget|plan|all[ée]n?|stigen|backen)[ .]{1,3}"
    r"\d{1,3}(?!\d)|^\W{0,3}(?:[o0]rg\b|tel\w{0,4}\b|[\d@]{3}[ .\-]{1,2}\d{2}\b)", re.IGNORECASE)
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
    if is_swedish(text):
        streets |= {i for i, (_, line) in enumerate(lines) if _SWEDISH_ADDRESS.search(line)}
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
# "412 kr", "SEK 45", and "45:-" beside the total.
_WHOLE_KRONOR = re.compile(r"(?<=\d)[ \t]{0,2}(?:kr|sek)\b(?!/)|\bsek(?=[ \t]\d)", re.IGNORECASE)
_MOMS = re.compile(r"\bmoms", re.IGNORECASE)
_ORG_NUMBER = re.compile(r"\b[o0]rg(?:anisations)?[. \-]{0,2}n(?:r|ummer)\b", re.IGNORECASE)
_SYMBOL = re.compile(rf"(?<![^\W_])[€£](?=[ \t]{{0,2}}{_DECIMALS})")


def read_currency(text: str, total: Read | None) -> Read | None:
    """A currency written beside an amount, or a symbol before the total and another amount. One symbol
    alone is no evidence: a scan reads digits and letters as "£" or "€". "$" stands for the money of many
    countries, also on receipts in ringgit. Where none is written, Swedish tax and a Swedish company's number
    stand for kronor, with a hint."""
    found = [(m[0].strip(), m.end() - len(m[0].strip()), m.end()) for m in _WRITTEN.finditer(text)]
    if not found and total:
        symbols = [(m[0], *m.span()) for m in _SYMBOL.finditer(text)]
        found = [s for s in symbols if 0 <= total.start - s[2] <= 2 and not text[s[2]:total.start].strip()
                 and sum(s[0] == other[0] for other in symbols) > 1]
    if not found and is_swedish(text):
        found = [(m[0].strip(), m.end() - len(m[0].strip()), m.end()) for m in _WHOLE_KRONOR.finditer(text)]
        if not found and (tax := _MOMS.search(text)) and _ORG_NUMBER.search(text):
            return Read("SEK", *tax.span(), 0.9, (CURRENCY_ASSUMED,))
    values = {p.parse_currency(mark) for mark, _, _ in found}
    return Read(values.pop(), *found[0][1:], 0.95) if len(values) == 1 else None
