"""Cut a page's text into overlapping passages of words, each with its place on the page.

A passage is a character span of the page, so a search result can show the passage and say
where it is. Whitespace decides what a word is; nothing is normalised, so the text of a passage
is exactly the page's text between its start and end.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_WORD = re.compile(r"\S+")


@dataclass(frozen=True)
class Passage:
    page: int  # 1-based, as document_pages.page_number
    index: int  # 0-based, within the page
    start: int  # character offsets into the page's text
    end: int


def cut(text: str, page: int, *, words: int, overlap: int) -> list[Passage]:
    """Passages of at most `words` words, each starting `words - overlap` words after the last."""
    if words < 1 or not 0 <= overlap < words:
        raise ValueError(f"need words >= 1 and 0 <= overlap < words, got {words} and {overlap}")
    spans = [(m.start(), m.end()) for m in _WORD.finditer(text)]
    out: list[Passage] = []
    step = words - overlap
    for i, first in enumerate(range(0, len(spans), step)):
        last = min(first + words, len(spans)) - 1
        out.append(Passage(page, i, spans[first][0], spans[last][1]))
        if last == len(spans) - 1:
            break
    return out


def cut_pages(pages: list[str], *, words: int, overlap: int) -> list[Passage]:
    return [p for n, text in enumerate(pages, 1) for p in cut(text, n, words=words, overlap=overlap)]
