"""The shop of a receipt, compared with the shops on receipts that people have approved
(docs/ai-ml.md).

A scan often misreads one or two letters of a shop's name. When a reviewer says that a document is a
receipt, and its shop has a warning or wasn't found, an approved name that stands in the first lines
with nearly the same letters is filled in, always with a warning.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.documents.models import Document
from app.workflows.models import ApprovedResult, DocumentPage

SHOP = "vendor_name"
REASON = "shop_from_earlier_receipt"

MOST_NAMES = 500  # the ones approved last, so that a type change stays fast
MISREAD = 10  # one letter in so many may differ
SHORTEST, SHORTEST_CORE = 8, 4  # a shorter name is too easily found by chance
LONGEST = 100
# The lines where the rules look for the shop (ml/extraction/receipts.py).
TOP_LINES, LONGEST_LINE = 5, 100

# What companies' names end in. Without it, two names must still be nearly the same.
_ENDINGS = frozenset({
    "sdn", "son", "bhd", "sbhd", "enterprise", "trading", "company", "co", "m",
    "ab", "aktiebolag", "hb", "handelsbolag", "kb", "ltd", "limited", "inc", "gmbh", "oy", "oyj", "as", "aps",
})
_REGISTRATION = re.compile(r"[(\[][^()\[\]]{0,30}\d[^()\[\]]{0,30}[)\]]\W{0,3}$")


@dataclass(frozen=True)
class Shop:
    name: str
    start: int  # where the page has it
    end: int


def _letters(text: str) -> str:
    """What is compared: letters and digits, not case, spaces or punctuation."""
    return "".join(c for c in text.casefold() if c.isalnum())


def name_core(name: str) -> str:
    """A company's name as it is compared, without endings such as "Ltd"."""
    words = re.findall(r"[^\W_]+", name.casefold())
    while words and words[-1] in _ENDINGS:
        words.pop()
    return "".join(words)


def _top(text: str) -> tuple[str, list[int]]:
    """The letters of the first lines with words, and where each stands in the text."""
    letters, places = [], []
    lines = at = 0
    for line in text.split("\n"):
        shown = line[:LONGEST_LINE]
        if sum(c.isalpha() for c in shown) >= 4 or re.search(r"\d{4}", shown):
            for i, c in enumerate(shown):
                for letter in _letters(c):
                    letters.append(letter)
                    places.append(at + i)
            lines += 1
            if lines == TOP_LINES:
                break
        at += len(line) + 1
    return "".join(letters), places


def _nearest(name: str, top: str) -> tuple[int, int, int] | None:
    """The fewest letters that differ between the name and some part of the text, and that part; None
    if more than one in ten do."""
    most = len(name) // MISREAD
    # With so few differences, one of these pieces is there unchanged. That is quick to look up.
    size = len(name) // (most + 1)
    if not any(name[i * size:(i + 1) * size] in top for i in range(most + 1)):
        return None
    # The cost of the name so far, ending at each place of the text, and where that part began.
    row = [(0, j) for j in range(len(top) + 1)]
    for i, letter in enumerate(name, 1):
        above, row = row, [(i, 0)]
        for j, other in enumerate(top, 1):
            row.append(min((above[j - 1][0] + (letter != other), above[j - 1][1]),
                           (above[j][0] + 1, above[j][1]), (row[-1][0] + 1, row[-1][1])))
    cost, end = min((cost, j) for j, (cost, _) in enumerate(row))
    return (cost, row[end][1], end) if cost <= most else None


def find(text: str, approved: Iterable[str], read: str | None = None) -> Shop | None:
    """The approved name that the text's first lines have with at most a tenth of its letters
    different. None if nothing fits, if several names do, or if the name that was `read` is itself an
    approved one. `approved`: the newest first, whose way of writing a name counts."""
    names: dict[str, str] = {}
    for name in approved:
        name = _REGISTRATION.sub("", name).strip()
        names.setdefault(_letters(name), name)
    if read and _letters(read) in names:
        return None
    top, places = _top(text)
    fits = []
    for letters, name in names.items():
        core = name_core(name)
        if not SHORTEST <= len(letters) <= LONGEST or len(core) < SHORTEST_CORE or not _nearest(core, top):
            continue
        if place := _nearest(letters, top):
            cost, start, end = place
            fits.append((cost / len(letters), -len(letters), letters, name, start, end))
    if not fits:
        return None
    _, _, best, name, start, end = min(fits)
    if any(letters not in best for _, _, letters, *_ in fits):
        return None
    return Shop(name, places[start], places[end - 1] + 1)


def approved_names(session: Session, document: Document) -> list[str]:
    """The shops on other receipts of the document's group that people approved, the newest first."""
    name = ApprovedResult.fields[SHOP].astext
    return list(session.scalars(
        select(name)
        .join(Document, Document.id == ApprovedResult.document_id)
        .where(
            Document.access_group == document.access_group,
            Document.id != document.id,
            ApprovedResult.superseded_at.is_(None),
            ApprovedResult.approval_mode == "human",
            ApprovedResult.document_type == "receipt",
            name.is_not(None),
        )
        .group_by(name)
        .order_by(func.max(ApprovedResult.created_at).desc(), name)
        .limit(MOST_NAMES)
    ))


def improve(session: Session, document: Document, run_id: uuid.UUID, field: dict) -> dict:
    """The shop's row as the worker read it, or with an approved name in its place."""
    if field["value"] and not field["review_reasons"]:
        return field
    page = session.execute(
        select(DocumentPage.page_number, DocumentPage.text)
        .where(DocumentPage.run_id == run_id).order_by(DocumentPage.page_number).limit(1)
    ).first()
    if page is None:
        return field
    shop = find(page.text, approved_names(session, document), field["value"])
    if shop is None:
        return field
    as_read = page.text[shop.start:shop.end]
    shown = " ".join(as_read.split())
    same_place = (field["page_number"] == page.page_number and field["span_start"] is not None
                  and field["span_start"] < shop.end and shop.start < field["span_end"])
    return {
        **field,
        "value": shop.name,
        "raw_value": as_read,
        "confidence": None,  # the extractor's was for what it read
        "page_number": page.page_number,
        "span_start": shop.start,
        "span_end": shop.end,
        "bboxes": field["bboxes"] if same_place else [],
        "review_reasons": [{
            "code": REASON,
            "message": f"Taken from an earlier approved receipt; this page reads \"{shown}\". "
                       "Check it against the page",
        }],
    }
