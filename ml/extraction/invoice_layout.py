"""An invoice's values from where they stand on the page (since rules-1.29.0).

Accounting programs print a label with its value beside it, or under it in a table's column, and the
PDF's own text often has the two far apart. Here the words are put back into the rows a person sees:

* number, dates and total: a label, then a fitting value right of it, else right under it;
* the total is compared with the VAT: an amount before VAT isn't the total, whatever its label says;
* the supplier: named by a label ("From", but on a payment slip "To:"), or by several signs that agree:
  the letterhead, whom to pay, the registered company, the e-mail and web address.

Written on the councils' invoices (ml/datasets/council.py): first on the development half only, later
also on the mistakes in test invoices that were used up (docs/ai-ml.md).
"""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal

from ml.extraction import parsers as p
from ml.extraction.positions import Box, Boxes

# An A4 page is that much taller than wide; boxes are shares of the page's width and height.
_ASPECT = 1.414
# Words nearer than this many text heights belong together; further apart is another column.
_CLOSE = 0.9
# How far right of its label a value on a row of its own may start, as a share of the page's width.
_REACH = 0.25
# How far below, in text heights.
_BELOW = 4.0
# Strong enough to replace a value the text's order gave.
BESIDE, UNDER = 0.95, 0.9
# Without a label, or a name that only the letterhead has: below every field threshold, so a person
# always checks it.
UNLABELLED_DATE = UNLABELLED_NUMBER = ONLY_AMOUNT = ONLY_LETTERHEAD = ONE_OF_SEVERAL = 0.45


@dataclass(frozen=True)
class Found:
    raw: str
    value: str
    strength: float  # with the parse's quality in it
    page: int  # from 0
    parts: tuple[tuple[int, int], ...]
    unclear: bool = False  # a sign, or digits that don't group as an amount's do


@dataclass(frozen=True)
class _Word:
    text: str
    start: int
    box: Box


@dataclass(frozen=True)
class Line:
    """Words side by side: joined by a space, or by a tab where a new column starts."""

    page: int
    words: tuple[_Word, ...]
    text: str = field(init=False)
    starts: tuple[int, ...] = field(init=False)

    def __post_init__(self) -> None:
        text, starts = "", []
        for i, w in enumerate(self.words):
            if i:
                text += " " if _close(self.words[i - 1], w) else "\t"
            starts.append(len(text))
            text += w.text
        object.__setattr__(self, "text", text)
        object.__setattr__(self, "starts", tuple(starts))

    def parts(self, start: int, end: int) -> tuple[tuple[int, int], ...]:
        """The places on the page's text of the characters start:end of this line."""
        out = []
        for w, s in zip(self.words, self.starts, strict=True):
            a, b = max(start, s), min(end, s + len(w.text))
            if a < b:
                out.append((w.start + a - s, w.start + b - s))
        return tuple(out)

    def box(self, start: int, end: int) -> Box:
        boxes = [w.box for w, s in zip(self.words, self.starts, strict=True)
                 if s < end and s + len(w.text) > start]
        return (min(b[0] for b in boxes), min(b[1] for b in boxes),
                max(b[2] for b in boxes), max(b[3] for b in boxes))

    def cells(self) -> Iterator[tuple[int, str]]:
        """(where it starts, text) of each column's words."""
        at = 0
        for cell in self.text.split("\t"):
            yield at, cell
            at += len(cell) + 1


def _height(w: _Word) -> float:
    return max(w.box[3] - w.box[1], 0.004)


def _close(a: _Word, b: _Word) -> bool:
    return b.box[0] - a.box[2] < _CLOSE * _ASPECT * min(_height(a), _height(b))


def _overlap(a: Box, b: Box) -> float:
    """The shared height, as a part of the smaller one."""
    return (min(a[3], b[3]) - max(a[1], b[1])) / max(min(a[3] - a[1], b[3] - b[1]), 1e-6)


def _beside_word(a: _Word, b: _Word) -> bool:
    a, b = (a, b) if a.box[0] <= b.box[0] else (b, a)
    return b.box[0] >= a.box[2] - 0.002 and _close(a, b) and _overlap(a.box, b.box) > 0.8


def lines(page: int, text: str, boxes: Boxes) -> list[Line]:
    words = sorted((_Word(text[s:e], s, box) for s, e, box in boxes if text[s:e].strip()),
                   key=lambda w: (w.box[1] + w.box[3], w.box[0]))
    rows: list[list[_Word]] = []
    for w in words:
        near = rows[:-5:-1]
        # A date beside it, printed a little higher, mustn't take one word out of a name: a word right
        # beside one of a row's words, at the same height, belongs to that row if it nearly reaches it.
        row = (next((r for r in near if _overlap(r[0].box, w.box) > 0.5), None)
               or next((r for r in near if _overlap(r[0].box, w.box) > 0.3
                        and any(_beside_word(o, w) for o in r)), None))
        if row is None:
            rows.append([w])
        else:
            row.append(w)
    return [Line(page, tuple(sorted(r, key=lambda w: w.box[0]))) for r in rows]


# --- one value at a place of a line -------------------------------------------------------

# (end, value, quality, unclear) of a value that starts exactly there
Reader = Callable[[str, int], tuple[int, int, str, float, bool] | None]
_GAP = r"[\s:.=#|\"\-–]*"
_WEEKDAY = r"(?:(?:mon|tues?|wed(?:nes)?|thu(?:rs)?|fri|sat(?:ur)?|sun)(?:day)?,?[ ]+)?"
# Marketplaces print "Invoice date / Delivery date" over one date, often in two lines.
_DATE = re.compile(rf"{_GAP}(?:/?\s*delivery date\s*)?{_WEEKDAY}"
                   rf"(?P<v>{p.DATE_PATTERN}|{p.SHORT_DATE_PATTERN}|{p.LOOSE_DATE_PATTERN})(?![\w/])",
                   re.IGNORECASE)
_AMOUNT = re.compile(
    rf"[\s:.=]*(?P<minus>[-−(]\s*)?(?P<c1>£|€|\$|(?:{'|'.join(p.CURRENCY_CODES)})\b)?\s*(?P<minus2>[-−]\s*)?"
    rf"(?P<v>{p.AMOUNT_NUM})(?P<more>[.,]?\d)?\s*(?P<c2>€|(?:{'|'.join(p.CURRENCY_CODES)})\b)?")
# Digits, maybe with letters, dashes and slashes, or a word in capitals and a number ("KFSI 26").
# Marketplaces print up to 28 characters. A run of more than 40 is no number, and never cut to one.
_NUMBER = re.compile(r"[\s:.=#>\-–]*(?:\|\s+)?(?P<v>(?=[A-Za-z_\-/]*\d)(?![\w\-/]{41})"
                     r"[A-Za-z0-9][A-Za-z0-9_\-/]{0,39}(?![\w£$€]|[.,]\d)"
                     r"|(?-i:[A-Z]{2,6}) \d{1,10}(?![\w/.,\-]))")
# "QX22 4JD" beside "Invoice Number" belongs to the address in the next column.
_POSTCODE = re.compile(r"[A-Z]{1,2}\d[A-Z\d]?[ ]\d[A-Z]{2}\b")
# So does the "18" of "18 Hazel Road".
_STREET = re.compile(r"\d{1,4}[A-Za-z]?,?[ ](?:[A-Z][\w'’]*[ ]){1,3}"
                     r"(?:Road|Rd|Street|St|Lane|Row|Avenue|Ave|Close|"
                     r"Drive|Way|Court|Place|Square|Crescent|Terrace|Gardens|Park|Hill|Green|Yard|Mews)\b")
# A telephone company's bill: "Q715 KD", alone in its cell.
_BILL_NUMBER = re.compile(r"[\s:.#]*(?P<v>(?=[A-Z]*\d)[A-Z0-9]{3,6}[ ][A-Z0-9]{2,4})(?=\t|$)")
_CURRENCY = re.compile(rf"£|€|\$|\b(?:{'|'.join(p.CURRENCY_CODES)})\b(?=[ ]?\d)")
_MONTH = re.compile(rf"(?:{p.MONTH_ALT})\b", re.IGNORECASE)


def _date_reader(order: str | None) -> Reader:
    def read(text: str, at: int) -> tuple[int, int, str, float, bool] | None:
        m = _DATE.match(text, at)
        if not m:
            return None
        value, quality = p.parse_date(p.usual_date(m["v"]), order)
        return (*m.span("v"), value, quality, False) if value else None
    return read


def _amount(text: str, at: int) -> tuple[int, int, str, float, bool] | None:
    m = _AMOUNT.match(text, at)
    # A bare whole number is a count, a percentage or a number of days.
    if not m or text[m.end():m.end() + 2].strip()[:1] == "%":
        return None
    if not (m["c1"] or m["c2"] or re.search(r"[.,]\d{2}$", m["v"])):
        return None
    value, quality = p.parse_amount(m["v"])
    unclear = bool(m["minus"] or m["minus2"] or m["more"]) or quality < 1
    return (*m.span("v"), value, quality, unclear) if value else None


def _number(text: str, at: int) -> tuple[int, int, str, float, bool] | None:
    m = _NUMBER.match(text, at)
    if not m or any(x.match(text, m.start("v")) for x in (_DATE, _POSTCODE, _STREET, _MONTH)):
        return None
    value = " ".join(m["v"].upper().split())
    return (*m.span("v"), value, 1.0, False) if len(value) < 4 else _checked_number(m, value)


def _bill_number(text: str, at: int) -> tuple[int, int, str, float, bool] | None:
    m = _BILL_NUMBER.match(text, at)
    return _checked_number(m, m["v"]) if m and not _POSTCODE.fullmatch(m["v"]) else _number(text, at)


def _checked_number(m: re.Match[str], value: str) -> tuple[int, int, str, float, bool] | None:
    cleaned, quality = p.clean_reference(value)
    return (*m.span("v"), cleaned, quality, False) if cleaned else None


# --- labels -------------------------------------------------------------------------------

_I = re.IGNORECASE
_NUMBER_LABEL = re.compile(
    r"\binv(?:oice)?[.\\]?[ \t]*(?:(?:no|num|nr|ref)\b\.?|no\.?(?=\d)|number\b|reference\b|id\b|#)", _I)
# "INVOICE 20417", "INVOICE: 1204/24", "VAT Invoice HZLP/26/27/15"
_NUMBER_HEADING = re.compile(r"(?:^|\t|\b(?:tax|vat|remittance)[ ])invoice"
                             r"(?=(?:[ \t]*[:>][ \t]*|[ \t]+)(?:[A-Za-z]{0,4}\d{3}|[A-Za-z]{1,6}/\d))", _I)
_BILL_LABEL = re.compile(r"\bbill[ ](?:number|no\b\.?|reference|ref\b\.?)", _I)
# "Number:" under the title "Invoice".
_BARE_NUMBER_LABEL = re.compile(r"(?:^|(?<=\t))(?:number|no\.?)(?=[ ]?:)", _I)
# What is probably the number, for a person to check: under the title, "No. 07700123" without saying
# of what, a number that calls itself an invoice's.
_TITLE_ALONE = re.compile(r"(?:(?:^|(?<=\t))(?:(?:tax|vat)[ ])?(?i:invoice)|\bINVOICE)(?=[ ]?\W?(?:\t|$))")
_UNDER_TITLE = re.compile(r"(?=[A-Za-z]{0,5}[\-/]?\d[\d\-/]{3})[\w\-/]+(?=\t|$)")
_NO_LABEL = re.compile(r"(?:^|(?<=\t))no\.(?=[ \t]*\d{5,}(?:\t|$))", _I)
_SELF_NAMED = re.compile(r"(?<![\w\-/])(?:[A-Z]{2,3}-[A-Z]{3}-)?INV[\-_/]?(?:[A-Z]{2}-)?(?=\d[\d\-/]{3})")
_DATE_LABEL = re.compile(
    r"\b(?:invoice(?:[ ]*/[ ]*tax)?[ ]date\b|date[ ]\(tax[ ]?point\)|tax[ ]?point(?:[ ]date)?\b|"
    r"issue[ ]date\b|date[ ]of[ ](?:issue|invoice)\b|date[ ]issued\b|pro-?[ ]?forma[ ]date\b)", _I)
_PLAIN_DATE_LABEL = re.compile(
    r"(?:(?:^|\t)dated?\b|(?<!due )(?<!order )(?<!ship )(?<!delivery )(?<!despatch )(?<!dispatch )"
    r"(?<!expiry )(?<!completed )\bdate(?=[ ]?:))", _I)
_DUE_LABEL = re.compile(
    r"\b(?:due[ ]date|date[ ]due|payment[ ]due(?:[ ](?:by|date|on))?|pay(?:ment)?[ ]by|due[ ](?:by|on)|"
    r"payable[ ]by|payment[ ]required[ ]by)\b", _I)
_INCLUDING_VAT = r"\(?inc(?:l(?:uding|usive)?)?\.?[ ]*(?:of[ ])?(?:vat|tax)\)?"
# What an invoice comes to, VAT included. Not "gross total": on a broadcaster's invoice that is the
# amount before the agency's commission.
_TOTAL_LABEL = re.compile(
    rf"(?:\binvoice[ ]total(?:[ ]{_INCLUDING_VAT})?|\btotal[ ]invoice[ ](?:value|amount|total)|"
    rf"\binvoice[ ](?:value|amount)|"
    rf"\btotal[ ](?:amount[ ])?{_INCLUDING_VAT}|\btotal[ ]invoice\b|\bgrand[ ]total|"
    r"\btotal[ ]c(?:ost|harge)\b)"
    r"(?![ ]\(?(?:net|vat|ex))", _I)
# "Incl Vat" on its own, under "Total: Nett" and "Vat". Only beside its amount: over a column it is a price's.
_INCLUDING_CELL = re.compile(rf"(?:^|(?<=\t)){_INCLUDING_VAT}(?=[ ]?:?[ ]?[\t£€$\d])", _I)
# What is left to pay; the same unless something was paid already.
_PAYABLE_LABEL = re.compile(
    r"\b(?:please[ ]pay|amount[ ]outstanding|total[ ](?:sum[ ]|amount[ ])?(?:payable|due|to[ ]pay)|"
    r"(?:amount|balance)[ ](?:payable|due|to[ ]pay)|amount[ ]of[ ][a-z]+[ ]due)"
    r"(?:[ ](?:on|for)[ ]this[ ]invoice)?\b", _I)
# A scan's "TOTAL£" can read "TOTALE".
_PLAIN_TOTAL_LABEL = re.compile(
    r"(?<!sub )(?<!sub-)(?<!net )(?<!nett )(?<!vat )(?<!tax )(?<!line )(?<!goods )(?<!item )"
    r"(?<![\w-])total(?:[e€£](?=[ ]?:))?(?!\w)"
    r"(?![ \t:]*(?:nett?|vat|v\.a\.t|tax|ex\b|exc|goods|discount|parts|labour|hours|hrs|qty|quantity|"
    r"days))", _I)
_VAT_LABEL = re.compile(
    r"(?<![\w])(?:total[ ])?(?:vat|v\.a\.t\.?|tax)(?:[ ](?:total|amount))?"
    r"(?:\s*[@(]?[ ]*(?:at[ ])?\d{1,2}(?:\.\d+)?[ ]?%\)?)?"
    r"(?=[\s:£€$\d(])", _I)
_NET_LABEL = re.compile(
    r"\b(?:sub[ -]?total|total[ ]nett?(?:[ ](?:amount|value))?|nett?[ ](?:total|amount)|"
    r"total[ ]ex(?:c|cl|cluding)?\.?[ ]vat|"
    r"goods[ ](?:total|value)|total[ ]goods)\b", _I)
# "Net", "VAT" and "Gross" over or beside three amounts, each a cell of its own.
_CELL_ENDS = r"(?=[ ]?:?[ ]?(?:[\t£€$\d]|$))"
_NET_CELL = re.compile(rf"(?:^|(?<=\t))nett?(?:[ ](?:total|amount|value))?{_CELL_ENDS}", _I)
_GROSS_CELL = re.compile(rf"(?:^|(?<=\t))gross(?:[ ](?:total|amount|value))?{_CELL_ENDS}", _I)
# The usual rates, British and Swedish.
VAT_RATES = tuple(map(Decimal, ("0.05", "0.06", "0.12", "0.20", "0.25")))


class Layout:
    """The pages of an invoice whose words have places."""

    def __init__(self, pages: Sequence[str], page_boxes: Sequence[Boxes | None]) -> None:
        self.lines = [line for i, (text, boxes) in enumerate(zip(pages, page_boxes, strict=True)) if boxes
                      for line in lines(i, text, boxes)]
        self.pages = pages
        self._on_page = {i: sorted((x for x in self.lines if x.page == i), key=lambda x: x.words[0].box[1])
                         for i in range(len(pages))}
        self._tops = {i: [x.words[0].box[1] for x in found] for i, found in self._on_page.items()}

    def _near(self, page: int, top: float, bottom: float) -> Iterator[tuple[Line, int, str, Box]]:
        """(row, where the cell starts, its text, its box) of the rows between two heights of a page."""
        # No row is taller than a tenth of the page, so earlier ones needn't be looked at.
        first = bisect_left(self._tops[page], top - 0.1)
        for line in self._on_page[page][first:bisect_right(self._tops[page], bottom)]:
            if line.words[0].box[3] >= top:
                for at, cell in line.cells():
                    if cell:
                        yield line, at, cell, line.box(at, at + len(cell))

    def _shifted(self, line: Line, label: re.Match[str], read: Reader) -> Found | None:
        """Beside the label, but printed a little higher or lower, so that it is a row of its own."""
        return self._beside(line.page, line.box(*label.span()), read, line)

    def _beside(self, page: int, box: Box, read: Reader, *but: Line) -> Found | None:
        for other, at, _, there in self._near(page, box[1], box[3]):
            if (other not in but and 0 <= there[0] - box[2] < _REACH and _overlap(box, there) > 0.05
                    and (found := self._at(other, at, read, UNDER))):
                return found
        return None

    def _under(self, line: Line, label: re.Match[str], read: Reader) -> Found | None:
        """In the next row that has anything under the label."""
        x0, y0, x1, y1 = line.box(*label.span())
        bottom = y1 + _BELOW * (y1 - y0)
        for other, at, cell, there in self._near(line.page, y1, bottom):
            middle = (there[1] + there[3]) / 2
            if other is line or not y1 < middle < bottom or there[0] > x1 or there[2] < x0:
                continue
            if found := self._at(other, at, read, UNDER):
                return found
            # Columns that stand close together are one cell: start at the word under the label.
            for w, start in zip(other.words, other.starts, strict=True):
                if at <= start < at + len(cell) and w.box[0] <= x1 and w.box[2] >= x0:
                    return self._at(other, start, read, UNDER)
            return None
        return None

    @staticmethod
    def _at(line: Line, at: int, read: Reader, strength: float) -> Found | None:
        found = read(line.text, at)
        if found is None:
            return None
        start, end, value, quality, unclear = found
        return Found(line.text[start:end], value, strength * quality, line.page, line.parts(start, end),
                     unclear)

    def labelled(self, label: re.Pattern[str], read: Reader, under: bool = True) -> list[Found]:
        out = []
        for line in self.lines:
            for m in label.finditer(line.text):
                found = self._at(line, m.end(), read, BESIDE)
                if found is None and under and not re.match(r"[ ][a-z]", line.text[m.end():]):
                    found = self._under(line, m, read) or self._shifted(line, m, read)
                if found:
                    out.append(found)
        return out

    # --- number and dates ---------------------------------------------------------------

    def number(self) -> Found | None:
        found = _agreed(self.labelled(_NUMBER_LABEL, _number))
        if found is None:
            heading = _agreed(self.labelled(_NUMBER_HEADING, _number, under=False))
            found = replace(heading, strength=heading.strength * 0.8) if heading else None
        if found is None:
            found = _agreed(self.labelled(_BILL_LABEL, _bill_number)) or self._number_under_title()
        return found or self._likely_number()

    def _number_under_title(self) -> Found | None:
        """"Number:" with its value, right under the title "Invoice"."""
        out = []
        for line in self.lines:
            for m in _BARE_NUMBER_LABEL.finditer(line.text):
                box = line.box(*m.span())
                above = self._near(line.page, box[1] - _BELOW * (box[3] - box[1]), box[1])
                titled = any(_TITLE_START.match(cell) and abs(there[0] - box[0]) < 0.05
                             for _, _, cell, there in above)
                if titled and (found := self._at(line, m.end(), _number, BESIDE * 0.8)):
                    out.append(found)
        return _agreed(out)

    def _likely_number(self) -> Found | None:
        """The only one of its kind on the invoice."""
        def under_title(text: str, at: int) -> tuple[int, int, str, float, bool] | None:
            return _number(text, at) if _UNDER_TITLE.match(text, at) else None

        for likely in (
            [f for x in self.lines for m in _SELF_NAMED.finditer(x.text)
             if (f := self._at(x, m.start(), _number, UNDER))],
            [f for x in self.lines for m in _TITLE_ALONE.finditer(x.text)
             if x.page == 0 and x.words[0].box[1] < 0.4 and (f := self._under(x, m, under_title))],
            self.labelled(_NO_LABEL, _number, under=False),
        ):
            if likely and len({f.value for f in likely}) == 1:
                return replace(likely[0], strength=min(likely[0].strength, UNLABELLED_NUMBER))
        return None

    def invoice_date(self, order: str | None) -> Found | None:
        read = _date_reader(order)
        found = _agreed(self.labelled(_DATE_LABEL, read))
        if found is None:
            plain = _agreed(self.labelled(_PLAIN_DATE_LABEL, read, under=False))
            found = replace(plain, strength=plain.strength * 0.9) if plain else None
        return found

    def due_date(self, order: str | None) -> Found | None:
        return _agreed(self.labelled(_DUE_LABEL, _date_reader(order)))

    # --- the total ----------------------------------------------------------------------

    def total(self) -> tuple[Found | None, bool]:
        """The total, and whether its label says that VAT is in it or it is what to pay."""
        for label, under in ((_TOTAL_LABEL, True), (_INCLUDING_CELL, False), (_PAYABLE_LABEL, True)):
            if found := self.labelled(label, _amount, under):
                return _agreed(found), True
        if found := self._two_row_total() or self._gross():
            return found, True
        plain = self.labelled(_PLAIN_TOTAL_LABEL, _amount, under=False) or self._total_column()
        if not plain:
            return None, False
        agreed = 0.9 if len({f.value for f in plain}) == 1 else 0.75
        # The last of several is one part's if another is larger.
        if any(not f.unclear and Decimal(f.value) > Decimal(plain[-1].value) for f in plain):
            agreed = ONE_OF_SEVERAL
        return replace(plain[-1], strength=plain[-1].strength * agreed), False

    def _two_row_total(self) -> Found | None:
        """"Invoice" and under it "Total", too wide for its column, with the amount beside either."""
        for upper, lower in zip(self.lines, self.lines[1:], strict=False):
            for at, cell in lower.cells():
                if upper.page != lower.page or not re.fullmatch(r"total:?", cell, _I):
                    continue
                for a, c in upper.cells():
                    if (re.fullmatch(r"invoice|grand", c, _I)
                            and abs(upper.box(a, a + len(c))[0] - lower.box(at, at + len(cell))[0]) < 0.01):
                        first, second = upper.box(a, a + len(c)), lower.box(at, at + len(cell))
                        both = (first[0], first[1], max(first[2], second[2]), second[3])
                        return (self._at(upper, a + len(c), _amount, UNDER)
                                or self._at(lower, at + len(cell), _amount, UNDER)
                                or self._beside(upper.page, both, _amount, upper, lower))
        return None

    def _gross(self) -> Found | None:
        """"Net", "VAT" and "Gross", beside their amounts or over them, if the amounts add up. Without
        that a gross amount can be anything, such as a broadcaster's before the agency's commission."""
        beside = self.labelled(_GROSS_CELL, _amount, under=False)
        if beside:
            net = self._values(_NET_CELL) | self._values(_NET_LABEL)
            sums = {n + v for n in net for v in self._values(_VAT_LABEL)}
            return _agreed([f for f in beside if not f.unclear and Decimal(f.value) in sums])
        for line in reversed(self.lines):
            m = _GROSS_CELL.search(line.text)
            if (m and _NET_CELL.search(line.text) and _VAT_LABEL.search(line.text)
                    and (f := self._under(line, m, _amount)) and not f.unclear):
                row = next(o for o in self.lines if o.page == f.page and any(
                    w.start <= f.parts[0][0] < w.start + len(w.text) for w in o.words))
                amounts = [Decimal(a) for a in _amounts(row.text)]
                # A row with words is one of several items, and not the sum of them.
                if (len(amounts) == 3 and not re.search(r"[^\W\d_]", row.text)
                        and Decimal(f.value) == amounts[0] + amounts[1]):
                    return f
        return None

    def _values(self, label: re.Pattern[str]) -> set[Decimal]:
        """The clear amounts beside a label."""
        return {Decimal(f.value) for f in self.labelled(label, _amount, under=False) if not f.unclear}

    def more_than(self, total: str) -> Found | None:
        """The total, if `total` is the amount before VAT although its label sounds like the sum
        ("Invoice Value"): the amount beside another label for the total is `total` and the VAT."""
        sums = {Decimal(total) + v for v in self._values(_VAT_LABEL) if v > 0}
        labels = (_TOTAL_LABEL, _PAYABLE_LABEL, _PLAIN_TOTAL_LABEL, _GROSS_CELL)
        return _agreed([f for label in labels for f in self.labelled(label, _amount, under=False)
                        if not f.unclear and Decimal(f.value) in sums])

    def before_vat(self, total: str) -> bool:
        """Whether `total` is probably the amount before VAT: the VAT printed is a usual share of it,
        and nothing on the pages is `total` less the VAT, as it would be if the VAT were in it."""
        value = Decimal(total)
        printed = {Decimal(a) for line in self.lines for a in _amounts(line.text)}
        if any(value - v not in printed for v in self._values(_VAT_LABEL)
               if v > 0 and any(abs(value * rate - v) <= Decimal("0.01") for rate in VAT_RATES)):
            return True
        # Or the amount with the VAT on it is printed, whatever stands beside it.
        return value > 0 and any(abs(value * (1 + rate) - v) <= Decimal("0.01")
                                 for rate in VAT_RATES for v in printed if v > value)

    def only_amount(self) -> Found | None:
        """The only amount with a currency on the document, for a person to check: "membership: £12"."""
        found = [f for line in self.lines for m in re.finditer(_CURRENCY, line.text)
                 if (f := self._at(line, m.start(), _amount, ONLY_AMOUNT)) and not f.unclear]
        return found[0] if len({f.value for f in found}) == 1 else None

    def _total_column(self) -> list[Found]:
        """"Net amount | VAT | Total" with the three amounts under them, if they add up."""
        out = []
        for line in self.lines:
            m = _PLAIN_TOTAL_LABEL.search(line.text)
            if m and _VAT_LABEL.search(line.text + " ") and (f := self._under(line, m, _amount)):
                row = next(o for o in self.lines if o.page == f.page and any(
                    w.start <= f.parts[0][0] < w.start + len(w.text) for w in o.words))
                amounts = [Decimal(a) for a in _amounts(row.text)]
                if len(amounts) >= 3 and Decimal(f.value) == sum(amounts[-3:-1]):
                    out.append(f)
        return out

    def with_vat(self, total: str | None) -> Found | None:
        """The amount on the page that is `total` and its VAT, or without a total the net amount and
        its VAT: `total` is then the amount before VAT."""
        vat = self._values(_VAT_LABEL)
        net = ({Decimal(total)} if total else
               {Decimal(f.value) for f in self.labelled(_NET_LABEL, _amount, under=False)})
        sums = {n + v for n in net for v in vat if 0 < v <= n * Decimal("0.3")}
        if len(sums) != 1:
            return None
        gross = sums.pop()
        for line in reversed(self.lines):
            for m in re.finditer(p.AMOUNT_NUM, line.text):
                value, quality = p.parse_amount(m[0])
                if value and quality == 1 and Decimal(value) == gross:
                    return Found(m[0], value, UNDER, line.page, line.parts(*m.span()))
        return None

    # --- the supplier -------------------------------------------------------------------

    def supplier(self) -> tuple[Found | None, bool]:
        """The supplier, and whether a label names it. Without a label at least two signs agree."""
        customers = self._customers()
        labelled = [(f, how) for f, how in self._labelled_suppliers() if _key(f.value) not in customers]
        for wanted in ("sure", "slip"):
            if named := next((f for f, how in labelled if how == wanted), None):
                return named, wanted == "sure"
        if (seller := self._seller()) and _key(seller.value) not in customers:
            return seller, False  # a person checks it: scans lose letters in names nobody has seen before
        groups = self._signs(customers)
        # Who is paid comes first, then whose account it is, then a name that only stands at the top or
        # fits a web address.
        scored = [(sum(_WEIGHT[x] for x in signs), 2 * ("pay" in signs) + ("account" in signs), key)
                  for key, (_, signs) in groups.items() if signs != {"printed"}]
        scored.sort(reverse=True)
        if not scored or scored[0][0] < 2:
            if labelled:
                return labelled[0][0], False
            beside = filter(None, map(self._beside_date, self.lines))
            return next((f for f in beside if _key(f.value) not in customers), None), False
        # Two that are as likely: nobody knows, unless they are names of one group ("Hedlund Direct",
        # "Hedlund Insurance plc").
        if (len(scored) > 1 and scored[0][:2] == scored[1][:2]
                and scored[0][2].split()[0] != scored[1][2].split()[0]):
            return None, False
        best, signs = groups[scored[0][2]]
        # As the payment details and another place have it ("Hazel Hall Trust", not "Hazel Hall"), with its
        # legal form if it is printed with it, and no more than the name.
        keys = Counter(_key(f.value) for f in best)
        paid = {k for f, sign in self._names() if sign in ("pay", "account") and keys[k := _key(f.value)] > 1}
        name = max(best, key=lambda f: (bool(_WHOLE.search(f.value)), _key(f.value) in paid, -len(f.value)))
        if signs <= {"printed", "top"} and scored[0][0] == 2:
            name = replace(name, strength=ONLY_LETTERHEAD)
        return name, False

    def _signs(self, customers: set[str]) -> dict[str, tuple[list[Found], set[str]]]:
        """The names that could be the supplier's, by key, each with every sign for it."""
        hosts = _hosts("\n".join(self.pages))
        groups: dict[str, tuple[list[Found], set[str]]] = {}
        for f, sign in self._names():
            key = _key(f.value)
            if key and key not in customers:
                found, signs = groups.setdefault(next((k for k in groups if _same(k, key)), key), ([], set()))
                found.append(f)
                signs.add(sign)
        for found, signs in groups.values():
            if any(_fits_host(_key(f.value), h) for f in found for h in hosts):
                signs.add("site")
        return groups

    def shows_supplier(self, name: str) -> bool:
        """Whether the invoice itself shows that this unlabelled name is the supplier's: the money goes to
        it, or it is the registered company, and a second sign of another kind says the same. A
        letterhead with its own web address is enough if a label names somebody else as the customer.
        Not when any sign but its being printed speaks for another name: a broker, a marketplace, a
        customer whose address stands at the top."""
        customers = self._customers()
        key = _key(name)
        # Of this name in full: "Hazel" isn't paid if "Hazel Heating" is.
        names = [(_key(f.value), sign) for f, sign in self._names(likely=False)]
        own = {sign for k, sign in names if k == key and key not in customers}
        if any(_fits_host(key, h) for h in _hosts("\n".join(self.pages))):
            own.add("site")
        others = any(signs != {"printed"} and all(_key(f.value) != key for f in found)
                     for found, signs in self._signs(customers).values())
        # An account may be called "Hazel Heating Fund", but a longer name elsewhere is the whole one.
        cut = any(k.startswith(key + " ") and sign not in ("pay", "account") for k, sign in names)
        paid = bool(own & {"pay", "account"})
        registered = "registered" in own
        kinds = paid + registered + ("site" in own) + ("top" in own)
        somebody_else = any(len(c.split()) >= 2 and not re.search(r"\d", c) for c in customers)
        return bool(key) and (paid or registered or somebody_else) and kinds >= 2 and not (others or cut)

    def backs_letterhead(self, name: str) -> bool:
        """Whether a name at the top of the page is more than a place or the customer, who can stand there
        too: it has a legal form, or whom to pay, the registered company or the web address says the
        same, and none of these names somebody else."""
        customers, key = self._customers(), _key(name)
        own = {sign for f, sign in self._names(likely=False) if _key(f.value) == key} - {"printed", "top"}
        site = any(_fits_host(key, h) for h in _hosts("\n".join(self.pages)))
        others = any(signs - {"printed", "top"} and all(not _same(_key(f.value), key) for f in found)
                     for found, signs in self._signs(customers).values())
        return key not in customers and not others and bool(own or site or _BUSINESS.search(name))

    def _named(self, line: Line, at: int, cell: str, label_end: int) -> list[tuple[Line, int, str]]:
        """What a label in this cell names: the rest of the cell, the next cell, or what is under it."""
        if cell[label_end:].strip(" :.-"):
            return [(line, at + label_end, cell[label_end:])]
        beside = at + len(cell) + 1
        if beside < len(line.text):
            other = line.text[beside:].split("\t")[0]
            if not other.endswith(":") and not _CUSTOMER.match(other) and not _FROM.match(other):
                return [(line, beside, other)]
        return self._column_under(line.page, line.box(at, at + len(cell)), 4)

    def _customers(self) -> set[str]:
        out = set()
        for line in self.lines:
            for at, cell in line.cells():
                m = _CUSTOMER.match(cell)
                if m and _SLIP_TO.match(cell) and self._is_slip(line):
                    continue
                if m := m or self._slip_sender(line, cell):
                    out |= {_key(c) for _, _, c in self._named(line, at, cell, m.end())
                            if c[:1] == " " or c[:1].isupper()}
        return out - {""}

    def _column_under(self, page: int, box: Box, rows: int) -> list[tuple[Line, int, str]]:
        height = box[3] - box[1]
        top, bottom = box[3] - 0.2 * height, box[3] + 1.8 * rows * height
        return [(other, at, cell) for other, at, cell, there in self._near(page, top, bottom)
                if top < there[1] < bottom and abs(there[0] - box[0]) < 0.03][:rows]

    def _is_slip(self, line: Line) -> bool:
        """"To:" on the slip that the customer sends back with the payment names the supplier."""
        # Scans pull its large heading apart: "PAYM E N T ADVI C E", or "ADVICE" on a row of its own.
        return self._is_clear_slip(line) or self._slip_above(line, lambda o: any(
            _SPACED_SLIP.fullmatch(re.sub(r"\s", "", cell)) for _, cell in o.cells()))

    def _is_clear_slip(self, line: Line) -> bool:
        return self._slip_above(line, lambda o: bool(_SLIP.search(o.text)))

    def _slip_above(self, line: Line, heads: Callable[[Line], bool]) -> bool:
        y = line.words[0].box[1]
        return any(o.page == line.page and 0 <= y - o.words[0].box[1] < 0.12 and heads(o) for o in self.lines)

    def _slip_sender(self, line: Line, cell: str) -> re.Match[str] | None:
        """"From" on that slip names who pays, the customer."""
        y = line.words[0].box[1]
        under = any(o.page == line.page and 0 <= y - o.words[0].box[1] < 0.12
                    and any(_SLIP_HEADING.fullmatch(c) for _, c in o.cells()) for o in self.lines)
        return _FROM.match(cell) if under else None

    def _labelled_suppliers(self) -> Iterator[tuple[Found, str]]:
        """Each with how sure its label is. Unless it is "sure", a person checks the name."""
        for line in self.lines:
            for at, cell in line.cells():
                if self._slip_sender(line, cell):
                    continue
                m = _FROM.match(cell) or (_SLIP_TO.match(cell) if self._is_slip(line) else None)
                likely = _INVOICE_FROM.match(cell) if m is None else None
                if (m := m or likely) and (named := self._named(line, at, cell, m.end())):
                    where, start, text = named[0]
                    if name := _name(text):
                        sure = _FROM.match(cell) or (not likely and self._is_clear_slip(line))
                        yield (self._found(where, start + name[0], name[1]),
                               "sure" if sure else "period" if likely else "slip")

    def _seller(self) -> Found | None:
        """Who sells through a marketplace: "Sold by Hedlund Ltd". On other invoices that can be a member
        of the staff."""
        if not any(_MARKETPLACE.search(line.text) for line in self.lines):
            return None
        for line in self.lines:
            for at, cell in line.cells():
                if (m := _SOLD_BY.match(cell)) and (named := self._named(line, at, cell, m.end())):
                    where, start, text = named[0]
                    if name := _name(text):
                        return self._found(where, start + name[0], name[1])
                    if _SMALL_NAME.fullmatch(text):  # some sellers' names have no capitals
                        return self._found(where, start + len(text) - len(text.lstrip()), text.strip())
        return None

    def _beside_date(self, line: Line) -> Found | None:
        """The name over an address in the column right of "Invoice Date", which has its date under it, as
        a widespread accounting program prints it."""
        for m in _DATE_HEADING.finditer(line.text):
            at = m.end() + 1
            cell = line.text[at:].split("\t")[0]
            if (not (name := _name(cell)) or not (_TITLE_CASE.fullmatch(cell) or _COMPANY.fullmatch(cell))
                    or not self._under(line, m, _date_reader(None))):
                continue
            address = self._column_under(line.page, line.box(at, at + len(cell)), 8)
            if any(_CONTACT.search(c) or _STREET.match(c) or _COUNTRY.fullmatch(c) for _, _, c in address):
                return self._found(line, at + name[0], name[1])
        return None

    def _payee_below(self, line: Line) -> Found | None:
        """"Please make cheques payable to" at the end of a line, and the name in the next one."""
        if not (m := _PAY_TO_END.search(line.text)):
            return None
        box = line.box(m.start(), len(line.text))
        height = box[3] - box[1]
        for other, at, cell, there in self._near(line.page, box[3], box[3] + height):
            if other is not line and there[1] > box[1] + 0.4 * height and (name := _name(cell)):
                return self._found(other, at + name[0], name[1]) if _TITLE_CASE.match(name[1]) else None
        return None

    def _payment_below(self, line: Line) -> Found | None:
        """The same for "Please make payment to:"."""
        if not (m := _PAYMENT_TO_END.search(line.text)):
            return None
        # The name lines up with the sentence, not with these words in it.
        box = line.box(line.text.rfind("\t", 0, m.start()) + 1, len(line.text.rstrip()))
        for other, at, cell in self._column_under(line.page, box, 1):
            if re.fullmatch(r"(?:account|name|payee)[ ]?:?", cell, _I):  # with the name in the next column
                at += len(cell) + 1
                cell = other.text[at:].split("\t")[0]
            label = _ACCOUNT_LABEL.match(cell)
            start = label.end() if label else 0
            if name := _payee(cell[start:]):
                return self._found(other, at + start + name[0], name[1])
        return None

    def _bank_account(self, line: Line) -> Iterator[Found]:
        """Whose account it is, next to a sort code: "Name: Rowan Hill", or a name alone right over it."""
        for at, cell in line.cells():
            label = _ACCOUNT_LABEL.match(cell)
            start = label.end() if label else 0
            if not (name := _payee(cell[start:])):
                continue
            under = [c for _, _, c in self._column_under(line.page, line.box(at, at + len(cell)), 3)]
            if not any(_SORT_CODE.match(c) for c in under):
                continue
            alone = name[0] + len(name[1]) >= len(cell.rstrip(" ."))
            if label or (alone and (_ACCOUNT_LINE.match(under[0]) or _BANK.search(under[0]))):
                yield self._found(line, at + start + name[0], name[1])

    def _under_heading(self, line: Line, m: re.Match[str]) -> Found | None:
        """"Payable to" as the heading of a column, with another heading beside it."""
        label = m[0][:m.start("v") - m.start()]
        if "\t" not in label or not _COLUMN.match(m["v"]):
            return None
        end = m.start() + len(label.rstrip(" \t:.-"))
        for other, at, cell in self._column_under(line.page, line.box(m.start(), end), 1):
            if name := _payee(cell):
                return self._found(other, at + name[0], name[1])
        return None

    @staticmethod
    def _found(line: Line, start: int, name: str) -> Found:
        value, quality = p.clean_name(name)
        return Found(name, value or name, 0.92 * quality, line.page, line.parts(start, start + len(name)))

    def _names(self, likely: bool = True) -> Iterator[tuple[Found, str]]:
        """Names on the invoice that could be the supplier's, each with the sign for it. `likely`: also
        from the sentences that no test on new invoices has proven yet. They propose a name, but don't
        settle one without a person."""
        second_halves = set()
        for line, following in zip(self.lines, [*self.lines[1:], None], strict=False):
            for pattern, sign in _SIGNS:
                for m in pattern.finditer(line.text):
                    if likely and pattern is _PAY_TO and (found := self._under_heading(line, m)):
                        yield found, sign
                        continue
                    if not (name := _name(m["v"])) or NO_NAME.match(name[1]):
                        continue
                    # "Account name: Rowan Hill t/a Quarry Lane Garden": a person's business has the second.
                    trade = _TRADING_AS.search(m["v"]) if likely and not _FORM.search(name[1]) else None
                    if trade and (business := _payee(trade["v"])):
                        at = m.start("v") + trade.start("v") + business[0]
                        yield self._found(line, at, business[1]), sign
                        continue
                    start = m.start("v") + name[0]
                    found = self._found(line, start, name[1])
                    if following and start + len(name[1]) == len(line.text):
                        found = self._wrapped(found, following)
                    yield found, sign
            for pattern, sign in _SENTENCES if likely else ():
                for m in pattern.finditer(line.text):
                    group = next((g for g in ("w", "v") if _payee(m.groupdict().get(g) or "")), None)
                    if group and (name := _payee(m[group])):
                        yield self._found(line, m.start(group) + name[0], name[1]), sign
            if (likely and following and following.page == line.page
                    and _REGISTERED_BELOW.match(following.text)
                    and (m := _COMPANY_AT_END.search(line.text))):
                yield self._found(line, m.start("v"), m["v"]), "registered"
            for found in self._bank_account(line) if likely else ():
                yield found, "account"
            if found := self._payee_below(line) or (self._payment_below(line) if likely else None):
                yield found, "pay"
            if line.page == 0:
                top = line.words[0].box[1] < 0.4
                for at, cell in line.cells():
                    if (line, at) in second_halves:
                        continue
                    if joined := self._two_line_name(line, at, cell):
                        whole, below = joined
                        second_halves.add(below)
                        yield whole, "printed"
                        continue
                    company = _COMPANY.match(cell)
                    alone = company and (not cell[company.end():].strip(" .") or cell[company.end()] in ",.")
                    if (alone or (top and _TITLE_CASE.fullmatch(cell))) and (name := _name(cell)):
                        yield self._found(line, at + name[0], name[1]), "printed"

        if found := self._letterhead():
            yield found, "top"

    def _letterhead(self) -> Found | None:
        """The first name on the invoice, if an address, a phone number or an e-mail is under it."""
        for line in (x for x in self.lines if x.page == 0):
            for at, cell in line.cells():
                if _TITLE.fullmatch(cell.strip()) or not (name := _name(cell)):
                    continue
                joined = self._two_line_name(line, at, cell)
                whole = joined or _TITLE_CASE.fullmatch(cell) or _COMPANY.fullmatch(cell)
                if line.words[0].box[1] > 0.2 or not whole:
                    return None
                under = self._column_under(0, line.box(at, at + len(cell)), 6 if joined else 5)
                if not any(_CONTACT.search(c) for _, _, c in under):
                    return None
                if joined:
                    return joined[0]
                # "Rowan Hill" / "Quarry Lane Ltd": the company is the supplier, not who works there.
                other, start, below = under[0]
                if not _FORM.search(cell) and _COMPANY.fullmatch(below.rstrip(" .")):
                    return self._found(other, start, below.rstrip(" ."))
                return self._found(line, at + name[0], name[1])
        return None

    def completed(self, name: str) -> Found | None:
        """The whole name of which this is only the second line, for a person to check."""
        for line in self.lines:
            for at, cell in line.cells():
                if (line.page == 0 and (joined := self._two_line_name(line, at, cell))
                        and _key(joined[0].value).endswith(" " + _key(name))):
                    return replace(joined[0], strength=ONLY_LETTERHEAD)
        return None

    def _two_line_name(self, line: Line, at: int, cell: str) -> tuple[Found, tuple[Line, int]] | None:
        """A name that goes on in the line under it, and where: it ends in "of" or "&", or the next
        line has the legal form, and both are the larger print of a letterhead, or a long name and only
        its last word ("Quarry Lane Heating and Plumbing" / "Services Ltd")."""
        if line.words[0].box[1] > 0.2 or _FORM.search(cell) or not _TITLE_CASE.fullmatch(cell):
            return None
        box = line.box(at, at + len(cell))
        under = self._column_under(line.page, box, 2)
        if not under or not _name(cell):
            return None
        below, start, rest = under[0]
        rest = rest.rstrip(" .")
        if not rest:  # a speck, read as a full stop
            return None
        there = below.box(start, start + len(rest))
        height, other = box[3] - box[1], there[3] - there[1]
        if (abs(there[0] - box[0]) > 0.01 or there[1] - box[3] > height
                or not rest[:1].isupper() or re.search(r"[\d,:@]", rest)):
            return None
        if not re.search(r" (?:of|and|&|for|the)$", cell):
            after = under[1][0].box(under[1][1], under[1][1] + len(under[1][2])) if len(under) > 1 else None
            larger = after and min(height, other) >= 1.2 * (after[3] - after[1])
            last_word = len(cell.split()) >= 3 and len(rest.split()) == 2
            if not _COMPANY.fullmatch(rest) or not 0.7 < other / height < 1.43 or not (larger or last_word):
                return None
        value, quality = p.clean_name(f"{cell} {rest}")
        found = Found(f"{cell} {rest}", value or f"{cell} {rest}", 0.92 * quality, line.page,
                      (*line.parts(at, at + len(cell)), *below.parts(start, start + len(rest))))
        return found, (below, start)

    def _wrapped(self, found: Found, following: Line) -> Found:
        """A company whose legal form is on the next line: "payable to Hedlund" / "Heating Ltd."."""
        whole = _COMPANY.match(f"{found.raw} {following.text}")
        if _FORM.search(found.raw) or not whole or following.page != found.page or len(whole[0].split()) > 8:
            return found
        value, quality = p.clean_name(whole[0])
        return Found(whole[0], value or whole[0], 0.92 * quality, found.page,
                     (*found.parts, *following.parts(0, len(whole[0]) - len(found.raw) - 1)))


def _agreed(found: list[Found]) -> Found | None:
    """The strongest value; weaker if there are different ones, and none if they are as strong."""
    if not found:
        return None
    best = max(found, key=lambda f: f.strength)
    if len({f.value for f in found}) == 1:
        return best
    if len({f.value for f in found if f.strength == best.strength}) > 1:
        return None
    return replace(best, strength=best.strength * 0.8)


def _amounts(text: str) -> list[str]:
    return [v for m in re.finditer(p.AMOUNT_NUM, text) if (v := p.parse_amount(m[0])[0])]


# --- names --------------------------------------------------------------------------------

_LEGAL = r"(?:Ltd|LTD|ltd|Limited|LIMITED|LLP|PLC|Plc|plc|CIC|CIO|Inc|LLC|GmbH|AB)"
_FORM = re.compile(rf"\b{_LEGAL}\b")
_BUSINESS = re.compile(rf"\b(?:{_LEGAL}|Group)\b|(?:\band|&) (?:Sons|Co)\b")
_WORD = r"(?:[A-Z0-9][\w'’&.\-]*|\([A-Z][\w ]*\)|&|and|of|the|for|at)"
_COMPANY = re.compile(rf"[A-Z][\w'’&.\-]*(?: {_WORD}){{0,7}} {_LEGAL}\b")
_TITLE_CASE = re.compile(rf"[A-Z][\w'’&\-]*(?: {_WORD}){{1,5}}")
_CUSTOMER = re.compile(
    r"(?:(?:invoice|bill(?:ed)?|sold|ship(?:ped)?|deliver)[ -]to|to(?=[ ]*[:.]|$)|to(?=[ ](?-i:[A-Z]))|"
    r"customer(?:[ ]name)?(?![ ](?:no|number|id|order|details|vat|po|ref|account)\b)|"
    r"client(?:[ ]name)?|recipient|invoice[ ]for|buyer|advertiser|attention|f\.?a\.?o\.?)\b[ ]*[:.\-]*", _I)
_FROM = re.compile(r"(?:from|sender|issued by)\b(?=[ ]*(?:[:.]|$)|[ ](?-i:[A-Z]))[ .:]*", _I)
_SOLD_BY = re.compile(r"sold[ ]by\b[ ]*:?", _I)
# "Invoice From:" can also be over a period, so a person checks the name.
_INVOICE_FROM = re.compile(r"invoice[ ]from\b[ ]*[:.]*[ ]*", _I)
_MARKETPLACE = re.compile(r"\bpayment reference id\b|\binvoice date ?/ ?delivery\b|\bamazon\b", _I)
_SMALL_NAME = re.compile(r"[ ]*[a-z]+(?:[ ][a-z]+){1,7}[ ]*")
_SLIP = re.compile(r"\b(?:payment|remittance)[ ](?:advice|slip)\b", _I)
# The same, or only "REMITTANCE", as the heading of a slip. Not "Invoice/Remittance Advice": the whole page.
_SLIP_HEADING = re.compile(r"\W*(?:payment[ ](?:advice|slip)|remittance(?:[ ](?:advice|slip))?)\W*", _I)
_SPACED_SLIP = re.compile(r"\W*(?:p?ayment|remittance)?(?:advice|slip)\W*", _I)
_SLIP_TO = re.compile(r"to[ ]*:[ ]*", _I)
# How much each sign says that a name is the supplier's.
_WEIGHT = {"pay": 2, "account": 2, "registered": 2, "site": 2, "printed": 1, "top": 1}
_TITLE = re.compile(r"(?:(?:tax|vat|sales|pro-?[ ]?forma)[ ])?invoice|page.*|original|copy|\W*", _I)
# A British postcode, a phone number or an e-mail address
_TITLE_START = re.compile(r"(?:(?:tax|vat)[ ])?invoice(?:[ ]\W?\w?\W?)?$", _I)
_DATE_HEADING = re.compile(r"(?:^|(?<=\t))invoice[ ]date(?=\t)", _I)
_COUNTRY = re.compile(r"united kingdom|gbr?|england|scotland|wales", _I)
_WHOLE = re.compile(rf"\b(?:{_LEGAL}\b|(?:Parish|Town|District|County|Borough|City) Council$)")
_CONTACT = re.compile(r"\b[A-Z]{1,2}\d[A-Z\d]?[ ]?\d[A-Z]{2}\b|\b0\d{3,4}[ ]?\d{3}[ ]?\d{3,4}\b|\S@\S")
_PAY_TO = re.compile(
    r"(?:(?i:payable[ ]to|cheques?[ ]to|payee))[\s:.\-]*[‘’'“\"]?(?P<v>[^\t\n]+)")
_BACS_TO = re.compile(r"\b(?i:by)[ ]?BACS[ ]*:[\s—–\-]*(?P<v>[A-Z][\w'’&.]+[ ][A-Z][^\t\n]*)")
_PAY_TO_END = re.compile(r"\b(?:payable|cheques?)[ ]to[ ]?[:.]?$", _I)
_ACCOUNT_NAME = re.compile(
    r"(?i:(?:account|acc|a/c|acct)\.?[ ](?:name|holder)|name[ ]of[ ]account)"
    r"[\s:.\-]*[‘’'“\"]?(?P<v>[^\t\n]+)")
_REGISTERED = re.compile(
    rf"(?P<v>[A-Z][\w'’&.\-]*(?: {_WORD}){{0,7}} {_LEGAL})\b"
    r"(?=[^\n]{0,60}(?i:registered|company[ ](?:reg|no|number)|co[ ]reg))")
_ACCOUNT_OF = re.compile(
    rf"(?P<v>[A-Z][\w'’&.\-]*(?: {_WORD}){{0,7}} {_LEGAL})\b(?=[\s,]*(?i:account|a/c|sort[ ]code))")
# Sentences that name the supplier (since rules-1.43.0). What follows must look like a name.
_PAYMENT_TO = (r"(?i:(?:make[ ])?payments?(?:[ ]by[ ]BACS)?[ ]to(?:[ ]bank[ ]account)?|"
               r"bacs[ ]payments?(?:[ ]to)?(?=[ ]?:)|transfer[ ]funds[ ]to)")
_SENTENCES = (
    (re.compile(rf"\b{_PAYMENT_TO}[ ]?[:.\-]*[ \t]?[‘’'“\"]?(?P<v>[A-Z][^\t\n|]+)"), "pay"),
    (re.compile(r"\b(?i:please[ ]pay)[ ]?:?[ ](?P<v>[A-Z][^\t\n|]+)"), "pay"),
    (re.compile(r"(?P<v>[^\t\n.]{3,60}?)[ ]is[ ]a[ ]trading[ ](?:name|style)[ ]of[ ](?P<w>[^\t\n]+)"),
     "registered"),
    (re.compile(r"\b(?i:remains?[ ]the[ ]property[ ]of)[ ](?P<v>[A-Z][^\t\n]+)"), "registered"),
    (re.compile(r"\b(?i:agent[ ](?:on[ ]behalf[ ])?of)[ ](?P<v>[A-Z][^\t\n]+)"), "registered"),
)
_TRADING_AS = re.compile(r"[ ](?i:t/a|trading[ ]as)[ ](?P<v>[A-Z][^\t\n|]+)")
_PAYMENT_TO_END = re.compile(rf"\b{_PAYMENT_TO}[ ]?[:.]?[ ]*$")
_ACCOUNT_LABEL = re.compile(
    r"(?:bank[ ]account|account|name|payee)(?:[ ]?:[ ]*|[ ](?=[A-Z]))(?!(?:no|number)\b)", _I)
_SORT_CODE = re.compile(r"sort(?:ing)?[ ]?code|sort\b|s/c\b", _I)
_ACCOUNT_LINE = re.compile(r"sort(?:ing)?[ ]?code|(?:account|acc|a/c)\b\.?[ ]?(?:no|number|num)\b", _I)
_REGISTERED_BELOW = re.compile(r"\W*company[ ](?:registered|registration|reg|no|number)\b", _I)
_COMPANY_AT_END = re.compile(rf"(?P<v>[A-Z][\w'’&.\-]*(?: {_WORD}){{0,7}} {_LEGAL})\.?$")
_COLUMN = re.compile(r"(?:invoice|date|due|amount|project|submitted)\b", _I)
# How a sentence goes on that names nobody: "cheques to THIS ADDRESS", "Please pay By BACS".
NO_NAME = re.compile(r"(?:this|that|these|by|within|on|in|at|us|our|your|if|when|via|direct|online|"
                      r"the[ ](?:following|above|below|address|account|bank|company|seller|supplier))\b", _I)
_NO_NAME_WORDS = re.compile(r"\b(?:details|bacs|payments?|banking|remittance|transfer|information|invoice|"
                            r"total|amount|account|balance|regards|thanks?|terms)\b", _I)
# The words of an invoice's own headings: "Invoice Date", "Job Description", "TERMS Net 30".
_HEADING = re.compile(
    r"(?:(?:account|address|amount|contact|currency|customer|date|delivery|description|details|due|email|invoice|"
    r"item|job|name|net|no|number|office|order|page|payment|phone|po|price|quantity|qty|rate|ref|reference|"
    r"registration|sales|service|site|sort|code|statement|tax|terms|total|unit|vat|your|our|\d+|"
    r"days)\b\W*)+", _I)
_BANK = re.compile(r"\b(?:bank|barclays|natwest|hsbc|santander|lloyds|handelsbanken|building society)\b", _I)
_SIGNS = ((_PAY_TO, "pay"), (_BACS_TO, "pay"), (_ACCOUNT_NAME, "account"), (_ACCOUNT_OF, "account"),
          (_REGISTERED, "registered"))
# Mail providers and accounting programs, not a supplier's own address.
_GENERIC_HOSTS = {
    "gmail", "googlemail", "hotmail", "outlook", "yahoo", "btinternet", "btconnect", "aol",
    "icloud", "live", "msn", "xero", "quickbooks", "intuit", "sage", "quickfile", "sky", "talktalk",
    "virginmedia",
}
_ENDINGS = {
    "www", "com", "co", "uk", "org", "net", "gov", "ac", "eu", "ltd", "io",
}
_OWN_MAILBOX = re.compile(r"([a-z0-9.\-]{8,})@(?:gmail|hotmail|outlook|yahoo)\.")


def _name(text: str) -> tuple[int, str] | None:
    """(offset, name) of a name at the start of this text, without what follows it."""
    lead = len(text) - len(text.lstrip(" .:-‘’'“\""))
    s = text[lead:]
    if company := _COMPANY.match(s):
        s = company[0]
    else:
        s = re.split(r"[\t,;:”\"]|’(?!\w)|"
                     r"[ ](?:t/a|trading|at[ ]the[ ](?=address|above)|and[ ](?!(?:of|the|for|at)\b)[a-z]+|"
                     r"within|quoting|"
                     r"sort|account|acc|a/c|or|with|to|is|was)\b|"
                     r"[ ]and(?:[ ](?=BACS\b)|$)|[ ]for[ ](?=[£$€\d])|"
                     r"[ ][–-][ ]|\.[ ]|[ ]\d{4,}", s)[0].rstrip(" .")
    if (not 3 <= len(s) <= 70 or (not s[0].isupper() and " " in s) or _BANK.search(s)
            or re.search(r"\d{3}", s) or _CUSTOMER.fullmatch(s) or _HEADING.fullmatch(s)
            or not re.search(r"[A-Za-z]{2}", s)):
        return None
    return lead, s


def _payee(text: str) -> tuple[int, str] | None:
    """(offset, name) of a name in a sentence about the payment: only a company, or words that all have a
    capital, without what follows."""
    if not (found := _name(text)):
        return None
    lead, name = found
    if title := re.match(r"(?:Mr|Mrs|Ms|Miss)\.? ", name):
        lead, name = lead + title.end(), name[title.end():]
    name = re.split(r"[ ](?:Account|Acc|A/C|Sort|Bank|BACS|IBAN)\b", name)[0]
    if _COMPANY.fullmatch(name):
        return lead, name
    if not (m := _TITLE_CASE.match(name)):
        return None
    name = re.sub(r"(?: (?:and|of|the|for|at|&))+$", "", m[0])
    if (" " not in name or NO_NAME.match(name) or _NO_NAME_WORDS.search(name) or _HEADING.fullmatch(name)
            or _CUSTOMER.match(name) or re.search(r"\d{3}", name)):
        return None
    return lead, name


def _key(name: str) -> str:
    words = re.findall(r"[a-z0-9]+", re.sub(r"['’]", "", name.casefold()))
    return " ".join(w for w in words if w not in ("ltd", "limited", "llp", "plc", "cic", "the", "and"))


def _same(a: str, b: str) -> bool:
    return a == b or (min(len(a), len(b)) >= 6 and (a.startswith(b) or b.startswith(a)))


def _hosts(text: str) -> set[str]:
    """The names in e-mail and web addresses: "hedlund-heating" of "info@hedlund-heating.co.uk"."""
    found = re.findall(r"(?:@|www\.|https?://)([a-z0-9][a-z0-9.\-]*\.[a-z]{2,})", text.lower())
    out = set()
    for host in found:
        parts = [x for x in host.split(".") if x not in _ENDINGS]
        if parts and parts[-1] not in _GENERIC_HOSTS and len(parts[-1]) >= 3:
            out.add(re.sub(r"[^a-z0-9]", "", parts[-1]))
    # "hedlundheating@gmail.com"
    return out | {re.sub(r"[^a-z0-9]", "", m) for m in _OWN_MAILBOX.findall(text.lower())}


def _fits_host(key: str, host: str) -> bool:
    joined, words = key.replace(" ", ""), key.split()
    initials = "".join(w[0] for w in words)
    return ((len(joined) >= 4 and (joined in host or (len(host) >= 5 and host in joined)))
            or (len(words) >= 3 and initials == host))
