"""Text normalization shared by training, evaluation and inference.

Using the same function everywhere avoids training/serving skew.
"""

from __future__ import annotations

import re
import unicodedata

_WS = re.compile(r"[ \t ]+")
_DIGITS = re.compile(r"\d")
_NON_WORD = re.compile(r"[^\w\s%]+")


def normalize_page_text(text: str) -> str:
    """Normalization for stored/displayed page text (offset-stable per line)."""
    text = unicodedata.normalize("NFKC", text)
    lines = [_WS.sub(" ", line).strip() for line in text.splitlines()]
    out: list[str] = []
    for line in lines:
        if line or (out and out[-1]):
            out.append(line)
    return "\n".join(out).strip()


def normalize_for_classification(text: str) -> str:
    """Lowercase, map digits to 0 and strip punctuation.

    Digits carry identifiers and amounts that are irrelevant (and leak noise)
    for the document *type*; mapping them keeps format cues like 0000-00-00.
    """
    text = unicodedata.normalize("NFKC", text).lower()
    text = _DIGITS.sub("0", text)
    text = _NON_WORD.sub(" ", text)
    return _WS.sub(" ", text.replace("\n", " ")).strip()
