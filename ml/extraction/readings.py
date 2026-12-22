"""Does a second OCR reading of a page have the same words where a value was read? Measured in
docs/evaluation/approved-documents-and-names.md (part B, step 1) and unchanged since. Also used to
compare the text that came with a scan with the page's picture
(docs/evaluation/hidden-text-warning.md).

* **The place** of a value is the box around its words. Words of the second reading whose middle
  lies in it, give or take a quarter of the words' height above and below, are what the second
  reading has there.
* **A difference:** the letters and digits differ. Upper and lower case, spaces and punctuation
  don't count; accents do. No word at that place is a difference too.
"""

from __future__ import annotations

import statistics
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

Box = tuple[float, float, float, float]  # x0, y0, x1, y1, relative to the page
LINE_SLACK = 0.25  # of the median height of the value's words, above and below


@dataclass(frozen=True)
class Picture:
    """Our own reading of a page whose text came with the file. `words` is None if it failed."""

    words: Sequence[tuple[str, Box]] | None


def letters(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def place(boxes: Sequence[Box]) -> tuple[Box, float]:
    """The box around a value's words, and the slack above and below it."""
    xs0, ys0, xs1, ys1 = zip(*boxes, strict=True)
    height = statistics.median(b - t for t, b in zip(ys0, ys1, strict=True))
    return (min(xs0), min(ys0), max(xs1), max(ys1)), height * LINE_SLACK


def read_at(box: Box, slack: float, words: Sequence[tuple[str, Box]]) -> str:
    """What a reading has at a place: the words whose middle lies in it, in page order."""
    x0, y0, x1, y1 = box
    return " ".join(t for t, (a, b, c, d) in words
                    if x0 <= (a + c) / 2 <= x1 and y0 - slack <= (b + d) / 2 <= y1 + slack)


def differs(first: str, second: str) -> bool:
    return letters(first) != letters(second)
