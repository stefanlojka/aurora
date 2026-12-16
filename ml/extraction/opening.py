"""The date in a contract's opening sentence: "entered into as of March 1, 2019", "made this 1st
day of March, 2019".

It says when the agreement was made, which often is when it starts, but not always. So the
extractor only uses it where nothing states a start date, and always asks a person
(`start_date_is_agreement_date`). The wordings come from CUAD's training contracts
(docs/evaluation/README.md, rules-1.13.0).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ml.extraction import parsers as p

# Only here: further down, a contract names the dates of other agreements.
OPENING = 3000
# Below a labelled start date's. Not a probability: the review hint is what sends it to a person.
STRENGTH = 0.8

_MONTH = rf"(?:{p.MONTH_ALT})\b\.?"
_YEAR = r"(?:19|20)\d{2}(?!\d)"
_DATE = (rf"(?:(?P<m1>{_MONTH})\s{{1,3}}(?P<d1>\d{{1,2}})(?:st|nd|rd|th)?\s{{0,3}},?\s{{0,3}}(?P<y1>{_YEAR})"
         rf"|(?P<d2>\d{{1,2}})\s{{0,3}}(?:st|nd|rd|th)?\s{{1,3}}(?:day\s{{1,3}})?(?:of\s{{1,3}})?"
         rf"(?P<m2>{_MONTH})\s{{0,3}},?\s{{0,3}}(?P<y2>{_YEAR}))")
_MADE = r"(?:made|entered\s{1,3}into|dated|effective|executed)"
_SENTENCE = re.compile(
    rf"\b{_MADE}(?:\s{{1,3}}and\s{{1,3}}{_MADE})?[\s,:]{{1,4}}"
    rf"(?:(?:as\s{{1,3}}of|on|effective|this|the|date\s{{1,3}}of)\s{{1,3}}){{0,4}}(?P<v>{_DATE})",
    re.IGNORECASE)


@dataclass(frozen=True)
class AgreementDate:
    raw: str
    value: str
    quality: float
    page_index: int
    start: int
    end: int


def find_agreement_date(pages: list[str]) -> AgreementDate | None:
    """The first such date within the document's first OPENING characters."""
    left = OPENING
    for page_index, text in enumerate(pages):
        for m in _SENTENCE.finditer(text):
            if m.end() > left:
                break
            k = "1" if m["m1"] else "2"
            value, quality = p.parse_date(f"{m['d' + k]} {m['m' + k].rstrip('.')} {m['y' + k]}")
            if value:
                return AgreementDate(m["v"], value, quality, page_index, m.start("v"), m.end("v"))
        left -= len(text)
        if left <= 0:
            return None
    return None
