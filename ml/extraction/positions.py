"""Values that stand beside their label on the page, where the text's order separates them.

A PDF's text can list a form's labels first and its values later, so a pattern on the text finds
nothing after "Contract #". The word boxes the OCR worker stores show the value right beside it.
Developed on VRDU's development contracts only (ADR 0011, docs/evaluation/README.md, "Step 2").
"""

from __future__ import annotations

import re
from dataclasses import dataclass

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
