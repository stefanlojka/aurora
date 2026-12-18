"""Words that a scan likely misread: "Adrninistrative", "Rcsponse", "Buildíng".

A word in a name or a subject that isn't in the dictionary, but would be if one letter, or in a
long word two, were read as text recognition typically misreads it, gets a review hint. The
dictionary is the OCR's own, for English and Swedish (dictionary/words.txt.gz, see dictionary/NOTICE).

What counts was chosen on development data only (docs/evaluation/misread-words.md): fresh
synthetic documents with simulated OCR noise, and the training splits of CUAD, FATURA and the
filled forms. Two words run together count only when both are lower case ("yourapplication"):
company names are often written as one ("VerticalNet").
"""

from __future__ import annotations

import gzip
import re
from collections.abc import Iterator
from functools import cache
from pathlib import Path

WORD_LIST = Path(__file__).with_name("dictionary") / "words.txt.gz"
# Shorter words are too often abbreviations or parts of a code.
MIN_LENGTH = 4
# From this length a word may have two misread letters.
TWO_MISREADS_FROM = 8
# Letters that text recognition confuses, in both directions. The case matters: "C" and "E"
# don't look alike.
_CONFUSED = (
    ("rn", "m"), ("nn", "m"), ("cl", "d"), ("vv", "w"), ("li", "h"), ("ii", "u"), ("c", "e"),
    ("í", "i"), ("ì", "i"), ("é", "e"), ("l", "i"), ("1", "l"), ("1", "i"), ("I", "l"),
    ("0", "o"), ("0", "O"), ("5", "s"), ("5", "S"), ("8", "B"),
    ("o", "ö"), ("a", "ä"), ("a", "å"), ("O", "Ö"), ("A", "Ä"), ("A", "Å"),
)
_SUBSTITUTIONS = _CONFUSED + tuple((b, a) for a, b in _CONFUSED)
_TOKEN = re.compile(r"[^\W_]+")


@cache
def _words() -> frozenset[str]:
    with gzip.open(WORD_LIST, "rt", encoding="utf-8") as f:
        return frozenset(f.read().split())


def _known(word: str) -> bool:
    return word.casefold() in _words()


def _variants(word: str) -> Iterator[str]:
    for a, b in _SUBSTITUTIONS:
        i = word.find(a)
        while i >= 0:
            yield word[:i] + b + word[i + len(a):]
            i = word.find(a, i + 1)


def _run_together(word: str) -> bool:
    return word.islower() and any(_known(word[:i]) and _known(word[i:]) for i in range(3, len(word) - 2))


def misread(word: str) -> bool:
    """Whether `word` is likely a misreading of a dictionary word."""
    if len(word) < MIN_LENGTH or not any(c.isalpha() for c in word) or _known(word):
        return False
    if any(_known(v) for v in _variants(word)):
        return True
    if len(word) >= TWO_MISREADS_FROM and any(_known(v2) for v in _variants(word) for v2 in _variants(v)):
        return True
    return _run_together(word)


def misread_word(value: str) -> str | None:
    """The first word of `value` that is likely misread, or None."""
    return next((w for w in _TOKEN.findall(value) if misread(w)), None)
