"""Values that stand beside their label on the page, where the text's order separates them.

A PDF's text can list a form's labels first and its values later, so a pattern on the text finds
nothing after "Contract #". The word boxes the OCR worker stores show the value right beside it.
Developed on VRDU's development documents only (ADR 0011, docs/ai-ml.md for
contracts, "rules-1.16.0" for invoices' numbers and dates, "rules-1.17.0" for whom they are paid to).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ml.extraction.parsers import SHORT_DATE_PATTERN

# x0, y0, x1, y1, relative to the page (0..1, from the top left)
Box = tuple[float, float, float, float]
# (start, end, box) of each word on a page, as offsets into its text
Boxes = list[tuple[int, int, Box]]


@dataclass(frozen=True)
class Placed:
    raw: str
    start: int
    end: int
    strength: float
    # The places of a value of several words.
    parts: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True)
class _Word:
    text: str
    start: int
    end: int
    box: Box


# How far the next word may be from its label, as a share of the page's width. "Contract:" says
# that a value follows, so its value may stand at the other side of a column.
_NEAR, _SAME_COLUMN = 0.1, 0.5
_AFTER_HASH = re.compile(r"\d{4,12}")
# At least five digits without a "#": "Contract 2026" is a heading.
_AFTER_CONTRACT = re.compile(r"\d{5,12}")
# "1234567-2", "TV1234567"
_INVOICE_NUMBER = re.compile(r"[A-Z]{0,4}\d{4,12}(?:-\d{1,3})?")
_INVOICE_DATE = re.compile(SHORT_DATE_PATTERN)
# "Remit To", "Remit Address", "Payment To:", also read as one word. A label starts with a
# capital, and "Payment To" needs its colon: "... payment to the station" is a sentence.
_PAYEE_LABELS = {("remit", "to"), ("remit", "address"), ("remittance", "address"), ("payment", "to:")}
# Where the next column starts: another label, or the words of one.
_NEXT_COLUMN = re.compile(r".*:|invoice|date|page|order|terms|due", re.IGNORECASE)
# A stamp beside or under the label on later pages, not a name.
_STAMP = re.compile(r"duplicate|copy|original|reprint|\W+", re.IGNORECASE)
# A name starts with a letter. A postcode or a post box's number is an address, not a name.
_PAYEE = re.compile(r"[A-Za-z](?!.*\d{4}).{1,59}")
# The rest of a sentence, or a heading: "Remittance Address as per above", "For Payment by Transfer:".
_NO_PAYEE = re.compile(r"(?:as|at|below|by|for|if|is|on|per|please|see|shown|the address|via|with)\b|"
                       r".*\(invoice\b", re.IGNORECASE)
# A broadcaster's call sign and what may follow it: "KQZX", "WQZX-TV12", "WQZX TV", "KQZX7".
_CALL_SIGN = re.compile(r"[KW][A-Z]{2,3}(?:[-_ ]?(?:TV|DT|LP|CD|MT)?\d{0,2})?")
# A name under a payment label is the vendor's, but weaker than "Vendor:". A call sign or another
# single word is weaker still: it names a station, not the company that sends the invoice, or it
# is a name the scan cut or misread.
PAYEE_STRENGTH, SHORT_STRENGTH = 0.85, 0.6


def _same_line(a: Box, b: Box) -> bool:
    overlap = min(a[3], b[3]) - max(a[1], b[1])
    return overlap > 0.5 * min(a[3] - a[1], b[3] - b[1])


def _right_of(word: _Word, words: list[_Word], reach: float) -> _Word | None:
    """The next word on the same line of the page, if it is within reach."""
    right = word.box[2]
    tolerance = 0.005  # boxes of neighbouring words may touch
    after = [w for w in words if w is not word and w.box[0] >= right - tolerance
             and _same_line(word.box, w.box)]
    nearest = min(after, key=lambda w: w.box[0], default=None)
    return nearest if nearest and nearest.box[0] - right <= reach else None


def contract_numbers(text: str, boxes: Boxes) -> tuple[list[Placed], list[Placed]]:
    """The numbers directly right of "Contract #", and those directly right of "Contract" or
    "Contract:", which is weaker evidence."""
    words = [_Word(text[s:e], s, e, box) for s, e, box in boxes]
    numbered, plain = [], []
    for word in words:
        label = word.text.lower()
        if label in ("contract#", "contract#:"):
            mark = word
        elif label == "contract":
            mark = _right_of(word, words, _NEAR)
            if mark is None or mark.text not in ("#", "#:"):
                mark = None
        else:
            mark = None
        if mark:
            value = _right_of(mark, words, _NEAR)
            if value and _AFTER_HASH.fullmatch(value.text):
                numbered.append(Placed(value.text, value.start, value.end, 0.92))
        elif label in ("contract", "contract:"):
            value = _right_of(word, words, _SAME_COLUMN if label.endswith(":") else _NEAR)
            if value and _AFTER_CONTRACT.fullmatch(value.text):
                plain.append(Placed(value.text, value.start, value.end, 0.85))
    return numbered, plain


def _run(first: _Word, words: list[_Word]) -> list[_Word]:
    """A word and those that follow it closely on its line, up to the next column."""
    run = [first]
    while ((nxt := _right_of(run[-1], words, 0.02)) is not None and nxt not in run
           and not _NEXT_COLUMN.fullmatch(nxt.text)):
        run.append(nxt)
    return run


def _first(word: _Word, label: _Word, words: list[_Word]) -> _Word:
    """The first word of a name, from one of its words. The one under the label can be the second:
    "PLEASE REMIT TO:" starts before its label. But if a word lines up with the label, the name starts
    there; what a scan has left of it is a stray mark, unless it has words of its own."""
    row = _run(word, words)
    while before := [w for w in words if w not in row and _same_line(w.box, row[0].box)
                     and w.box[0] < row[0].box[0] and -0.005 <= row[0].box[0] - w.box[2] <= 0.02]:
        row.insert(0, max(before, key=lambda w: w.box[0]))
    lined_up = next((w for w in row if abs(w.box[0] - label.box[0]) < 0.005), row[0])
    words_before = any(re.search(r"[^\W\d_]{4}", w.text) for w in row[:row.index(lined_up)])
    return row[0] if words_before else lined_up


def _label(word: _Word, words: list[_Word]) -> _Word | None:
    """The label's last word, if a payment label starts with this word."""
    if not word.text[:1].isupper():
        return None
    first = word.text.lower()
    if any(first.rstrip(":") == "".join(pair).rstrip(":") for pair in _PAYEE_LABELS):
        return word
    second = _right_of(word, words, _NEAR)
    if second is None:
        return None
    text = second.text.lower()
    pairs = {(first, text), (first, text.rstrip(":"))}
    return second if pairs & _PAYEE_LABELS else None


def is_call_sign(name: str) -> bool:
    return bool(_CALL_SIGN.fullmatch(name))


def is_short(name: str) -> bool:
    """A call sign, or a single word: not a company's whole name."""
    return is_call_sign(name) or " " not in name.strip()


def payees(text: str, boxes: Boxes) -> list[Placed]:
    """The name beside "Remit To", "Remit Address" or "Payment To", or on the line under it in the
    same column. Stamps such as "DUPLICATE" are passed over."""
    words = [_Word(text[s:e], s, e, box) for s, e, box in boxes]
    placed = []
    for word in words:
        label = _label(word, words)
        if label is None:
            continue
        height = word.box[3] - word.box[1]
        beside = _right_of(label, words, _NEAR)
        under = sorted((w for w in words if word.box[1] + 0.6 * height < w.box[1] < word.box[1] + 3.2 * height
                        and abs(w.box[0] - word.box[0]) < 0.06), key=lambda w: (round(w.box[1], 3), w.box[0]))
        for start in ([beside] if beside else []) + [_first(w, word, words) for w in under]:
            run = _run(start, words)
            if all(_STAMP.fullmatch(w.text) for w in run):
                continue
            raw = " ".join(w.text for w in run)
            after = _right_of(run[-1], words, 0.02)
            if _NO_PAYEE.match(raw) or (after and after.text.endswith(":") and len(run) > 1):
                continue
            if _PAYEE.fullmatch(raw):
                strength = SHORT_STRENGTH if is_short(raw) else PAYEE_STRENGTH
                placed.append(Placed(raw, run[0].start, run[-1].end, strength,
                                     tuple((w.start, w.end) for w in run)))
            break
    return placed


def _beside_invoice(text: str, boxes: Boxes, label: str, value: re.Pattern[str]) -> list[Placed]:
    """The values directly right of "Invoice <label>", with or without a colon or a space."""
    words = [_Word(text[s:e], s, e, box) for s, e, box in boxes]
    placed = []
    for word in words:
        mark: _Word | None = word
        if word.text.lower() == "invoice":
            mark = _right_of(word, words, _NEAR)
            if mark is None or mark.text.lower().removesuffix(":") != label:
                continue
        elif word.text.lower().removesuffix(":") != f"invoice{label}":
            continue
        found = _right_of(mark, words, _NEAR)
        if found and value.fullmatch(found.text):
            placed.append(Placed(found.text, found.start, found.end, 0.92))
    return placed


def invoice_numbers(text: str, boxes: Boxes) -> list[Placed]:
    """The numbers directly right of "Invoice #"."""
    return _beside_invoice(text, boxes, "#", _INVOICE_NUMBER)


def invoice_dates(text: str, boxes: Boxes) -> list[Placed]:
    """The numeric dates directly right of "Invoice Date", with two-digit years too."""
    return _beside_invoice(text, boxes, "date", _INVOICE_DATE)
