"""Does a second OCR reading of the same page show which names were misread? An experiment on the
training splits of the filled US forms, no test split (docs/evaluation/approved-documents-and-names.md,
part B, step 1). `scripts/second_reading.py` runs it.

Fixed before any page was read a second time:

* **Variants:** the page twice and three times as large, and Swedish only instead of English and
  Swedish, also together. Enlarging is what the OCR does with small images (`ocr._upscaled`).
* **A difference:** the letters and digits at the name's place on the page differ between the two
  readings. Upper and lower case, spaces and punctuation don't count; accents do. No word at that
  place is a difference.
* **Halves:** the form families of each set, in alphabetical order, go to the two halves in turn.
* **The choice:** on the first half, the variant that warns on at most `MAX_RIGHT_WARNED` of the
  right names and on the most wrong ones. Only that variant is judged, once, on the second half.

**Changed after the first half was seen, and before the second was:** the slack around a name is a
share of its words' height. It was a share of the whole box's height, so where first and last name
are on different lines, the comparison also took the printed label above them. The control showed
it: the same reading differed from itself on 40 of 329 right names, all on one form.
"""

from __future__ import annotations

import statistics
import unicodedata
from dataclasses import dataclass

# (times as large, Tesseract's languages). The first is today's reading, as a control.
CONTROL = "1x eng+swe"
VARIANTS = {CONTROL: (1, "eng+swe"), "1x swe": (1, "swe"), "2x eng+swe": (2, "eng+swe"),
            "3x eng+swe": (3, "eng+swe"), "2x swe": (2, "swe"), "3x swe": (3, "swe")}
MAX_RIGHT_WARNED = 0.05
MIN_WRONG_CAUGHT = 0.5
LINE_SLACK = 0.25  # of the median height of the name's words, above and below

Box = tuple[float, float, float, float]


@dataclass(frozen=True)
class Name:
    """One extracted name without a warning, and the words of the first reading it came from."""

    document: str
    family: str
    page: int  # 1-based
    first_word: int  # its position among the page's words
    words: tuple[str, ...]  # as first read, in page order
    gold: str
    value: str

    @property
    def kind(self) -> str:
        """Whether the extracted value is right, wrong only in accents, or wrong otherwise."""
        if self.gold.strip().casefold() == self.value.strip().casefold():
            return "right"
        return "accent" if without_accents(letters(self.gold)) == without_accents(
            letters(self.value)) else "other"


def letters(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def without_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def words_of(text: str, spans: list, start: int, end: int) -> tuple[int, tuple[str, ...]] | None:
    """The words of a page that overlap a span of its text, and the first one's position."""
    found = [i for i, w in enumerate(spans) if w[0] < end and w[1] > start]
    return (found[0], tuple(text[spans[i][0]:spans[i][1]] for i in found)) if found else None


def place(name: Name, control: list[tuple[str, Box]]) -> tuple[Box, float]:
    """The box around the name's words, and the slack above and below it. The stored first reading
    has no boxes, so they come from the control, which must have read the same words there."""
    found = control[name.first_word:name.first_word + len(name.words)]
    if tuple(t for t, _ in found) != name.words:
        raise ValueError(f"{name.document}, page {name.page}: the control read something else")
    xs0, ys0, xs1, ys1 = zip(*(b for _, b in found), strict=True)
    height = statistics.median(b - t for t, b in zip(ys0, ys1, strict=True))
    return (min(xs0), min(ys0), max(xs1), max(ys1)), height * LINE_SLACK


def read_at(box: Box, slack: float, words: list[tuple[str, Box]]) -> str:
    """What a reading has at a place: the words whose middle lies in it, in page order."""
    x0, y0, x1, y1 = box
    return " ".join(t for t, (a, b, c, d) in words
                    if x0 <= (a + c) / 2 <= x1 and y0 - slack <= (b + d) / 2 <= y1 + slack)


def differs(name: Name, second: str) -> bool:
    return letters(" ".join(name.words)) != letters(second)


def halves(families: dict[str, list[str]]) -> tuple[set[str], set[str]]:
    """Each set's families in alphabetical order, dealt to the two halves in turn."""
    first, second = set(), set()
    for names in families.values():
        for i, family in enumerate(sorted(set(names))):
            (second if i % 2 else first).add(family)
    return first, second


Reading = dict[tuple[str, int], list[tuple[str, Box]]]  # (document, page) -> its words


def tally(names: list[Name], control: Reading, second: Reading) -> dict:
    """Counts only: the names by kind, how many would get a warning, and for how many of the
    wrong ones the second reading has the right name."""
    out = {kind: {"names": 0, "warned": 0} for kind in ("right", "accent", "other")}
    corrected = 0
    for name in names:
        page = name.document, name.page
        reading = read_at(*place(name, control[page]), second[page])
        warned = differs(name, reading)
        out[name.kind]["names"] += 1
        out[name.kind]["warned"] += warned
        corrected += name.kind != "right" and letters(name.gold) in letters(reading)
    wrong, caught = (sum(out[k][c] for k in ("accent", "other")) for c in ("names", "warned"))
    right = out["right"]
    return {**out, "second_reading_has_the_right_name": corrected,
            "wrong_caught_share": round(caught / wrong, 4) if wrong else None,
            "right_warned_share": round(right["warned"] / right["names"], 4) if right["names"] else None}


def choose(results: dict[str, dict]) -> str | None:
    """The variant to judge, from the first half's results, or None if none may be."""
    allowed = [v for v, r in results.items() if v != CONTROL and r["right_warned_share"] is not None
               and r["right_warned_share"] <= MAX_RIGHT_WARNED and r["wrong_caught_share"]]
    return min(allowed, default=None, key=lambda v: (-results[v]["wrong_caught_share"],
                                                     results[v]["right_warned_share"], v))


def passes(result: dict) -> bool:
    return (result["wrong_caught_share"] >= MIN_WRONG_CAUGHT
            and result["right_warned_share"] <= MAX_RIGHT_WARNED)
