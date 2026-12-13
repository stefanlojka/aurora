"""Candidates for an invoice's vendor, and what a small model may know about each of them.

An experiment that failed its criteria; nothing in production uses it. Step 2 of "Vendor names"
(docs/evaluation/README.md). A candidate is a run of capitalised words on
a line, or the beginning or the end of one. Its features are the label words around it, its place
and size on the page, its form, the OCR's confidence and how often it occurs: never the words of
the name itself, which would identify the vendors it was trained on.

Text without word boxes gets boxes made from its lines, so the same features work for both.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from statistics import median

from ml.extraction.positions import Box, Boxes

MAX_WORDS = 8
# Label words by what they say about a name near them. Fixed by hand, not learned.
GROUPS: dict[str, frozenset[str]] = {k: frozenset(v.split()) for k, v in {
    "customer": "bill billed billing buyer customer client sold ship shipped shipping advertiser agency "
                "attention attn recipient deliver delivery",
    "vendor": "supplier vendor seller from issuer issued remit remittance payable payee beneficiary send",
    "title": "invoice receipt statement",
    "address": "address street road avenue box suite floor drive city zip",
    "contact": "tel telephone phone fax email mail web website www main",
    "tax": "vat tax gstin reg registration org",
    "person": "executive salesperson representative manager contact signature",
    "order": "order estimate product property station description item quantity qty reference number no",
    "date": "date due period month terms",
    "money": "total amount balance price subtotal discount",
    "bank": "bank iban swift bic account branch",
}.items()}
_GROUPS_OF: dict[str, tuple[str, ...]] = {}
for _group, _words in GROUPS.items():
    for _word in _words:
        _GROUPS_OF[_word] = (*_GROUPS_OF.get(_word, ()), _group)

_CAPITAL = re.compile(r"[^\w]*[A-ZÅÄÖÉÜØÆ]")
_JOINING = frozenset({"and", "&", "of", "the", "de", "for", "von", "och", "und"})
_LEGAL = re.compile(r"(?:AB|AS|Oy|GmbH|Ltd|Limited|PLC|LLC|L\.L\.C|Inc|Corp|Corporation|Co|Group|Sons)",
                    re.IGNORECASE)
_EDGE = " \t,;:.|-_*\"'‘’“”()[]{}<>"
# Pseudo boxes for text without any: a page of this many lines and characters.
_LINES, _CHARACTERS = 60, 100


@dataclass(frozen=True)
class Word:
    text: str
    start: int
    end: int
    box: Box
    line: int
    confidence: float | None

    @property
    def key(self) -> str:
        return re.sub(r"[^\w&]", "", self.text.lower())


@dataclass(frozen=True)
class Candidate:
    page: int  # from 0
    start: int
    end: int
    raw: str
    features: dict[str, float]


def name_key(name: str) -> str:
    return re.sub(r"[\W_]", "", name.casefold())


def page_words(text: str, boxes: Boxes | None, words: list | None) -> list[Word]:
    confidences = {(s, e): c for s, e, c in words or []}
    spans: list[tuple[int, int, Box | None]] = (
        [(s, e, b) for s, e, b in boxes] if boxes else
        [(m.start(), m.end(), None) for m in re.finditer(r"\S+", text)])
    lines = max(_LINES, text.count("\n") + 1)
    out = []
    for start, end, box in spans:
        line = text.count("\n", 0, start)
        if box is None:
            x = start - (text.rfind("\n", 0, start) + 1)
            box = (x / _CHARACTERS, line / lines, (x + end - start) / _CHARACTERS, (line + 0.8) / lines)
        out.append(Word(text[start:end], start, end, box, line, confidences.get((start, end))))
    return out


def _runs(words: list[Word]) -> list[list[Word]]:
    """Capitalised words that follow each other on a line of the text. A word with a colon is a
    label: it ends the run and isn't part of it."""
    runs: list[list[Word]] = []
    run: list[Word] = []
    for w in words:
        same = bool(run) and w.line == run[-1].line
        if not same and run:
            runs.append(run)
            run = []
        if ":" not in w.text and (_CAPITAL.match(w.text) or (run and w.text.lower() in _JOINING)):
            run.append(w)
        elif run:
            runs.append(run)
            run = []
    return [*runs, run] if run else runs


def _spans(run: list[Word]) -> list[tuple[int, int]]:
    n = len(run)
    whole = {(0, n)} if n <= MAX_WORDS else set()
    starts = {(0, k) for k in range(1, min(n, MAX_WORDS) + 1)}
    ends = {(n - k, n) for k in range(1, min(n, MAX_WORDS) + 1)}
    return sorted(s for s in whole | starts | ends
                  if run[s[0]].text.lower() not in _JOINING and run[s[1] - 1].text.lower() not in _JOINING)


def _around(box: Box, words: list[Word], height: float) -> dict[str, list[Word]]:
    """The words beside, above and below a place, near enough to belong to it."""
    x0, y0, x1, y1 = box
    out: dict[str, list[Word]] = {"left": [], "right": [], "above": [], "below": [], "heading": []}
    for w in words:
        a0, b0, a1, b1 = w.box
        overlap = min(y1, b1) - max(y0, b0)
        if overlap > 0.4 * min(y1 - y0, b1 - b0):
            if a1 <= x0 + 0.005 and x0 - a1 < 0.25:
                out["left"].append(w)
            elif a0 >= x1 - 0.005 and a0 - x1 < 0.25:
                out["right"].append(w)
        elif min(x1, a1) > max(x0, a0) or abs(a0 - x0) < 0.02:
            if b1 <= y0 + 0.3 * height:
                if y0 - b1 < 2 * height:
                    out["above"].append(w)
                if y0 - b1 < 8 * height:
                    out["heading"].append(w)
            elif b0 >= y1 - 0.3 * height and b0 - y1 < 2 * height:
                out["below"].append(w)
    out["left"] = sorted(out["left"], key=lambda w: -w.box[2])[:4]
    out["right"] = sorted(out["right"], key=lambda w: w.box[0])[:4]
    return out


def candidates(pages: list[str], page_boxes: list[Boxes | None] | None = None,
               page_confidences: list | None = None) -> list[Candidate]:
    """Every candidate on the first page, with its features. `page_confidences` are the words'
    (start, end, confidence) per page."""
    if not pages or not pages[0].strip():
        return []
    text = pages[0]
    words = page_words(text, page_boxes[0] if page_boxes else None,
                       page_confidences[0] if page_confidences else None)
    if not words:
        return []
    height = median(w.box[3] - w.box[1] for w in words) or 0.01
    all_keys = name_key("\n".join(pages))
    runs = _runs(words)
    legal_runs = sum(any(_LEGAL.fullmatch(w.text.strip(_EDGE)) for w in r) for r in runs)
    found: list[tuple[int, str, dict[str, float]]] = []
    for run in runs:
        for a, b in _spans(run):
            part = run[a:b]
            raw = text[part[0].start:part[-1].end]
            lead = len(raw) - len(raw.lstrip(_EDGE))
            name = raw.strip(_EDGE)
            letters = [c for c in name if c.isalpha()]
            if len(letters) < 2 or all(w.key in _GROUPS_OF or not w.key for w in part):
                continue
            box = (min(w.box[0] for w in part), min(w.box[1] for w in part),
                   max(w.box[2] for w in part), max(w.box[3] for w in part))
            f: dict[str, float] = {}
            near = _around(box, words, height)
            for side, ws in near.items():
                for w in ws:
                    for g in _GROUPS_OF.get(w.key, ()):
                        if side != "heading" or g in ("customer", "vendor", "bank", "title"):
                            f[f"{side}:{g}"] = 1.0
                if side != "heading":
                    f[f"{side}:none"] = float(not ws)
            f["below:number"] = float(any(w.text[:1].isdigit() for w in near["below"]))
            f["right:number"] = float(any(w.text[:1].isdigit() for w in near["right"]))
            # Where the run was cut: a name that goes on, or a wide gap to the next column.
            f["cut:before"], f["cut:after"] = float(a > 0), float(b < len(run))
            if a > 0:
                f["gap:before"] = min(5.0, max(0.0, box[0] - run[a - 1].box[2]) / height)
            if b < len(run):
                f["gap:after"] = min(5.0, max(0.0, run[b].box[0] - box[2]) / height)
            # Place and size
            y, x = (box[1] + box[3]) / 2, box[0]
            for i, edge in enumerate((0.08, 0.16, 0.3, 0.5, 0.75, 1.01)):
                if y < edge:
                    f[f"y:{i}"] = 1.0
                    break
            f[f"x:{min(3, max(0, int(x * 4)))}"] = 1.0
            f["size"] = min(4.0, (box[3] - box[1]) / height)
            f["first lines"] = float(sum(w.box[3] < box[1] for w in words) < 5)
            # Form
            n = len(part)
            f[f"words:{min(n, 5)}"] = 1.0
            f["legal form last"] = float(bool(_LEGAL.fullmatch(part[-1].text.strip(_EDGE))))
            f["legal form inside"] = float(any(_LEGAL.fullmatch(w.text.strip(_EDGE)) for w in part[:-1]))
            f["capitals"] = float(all(c.isupper() for c in letters))
            f["short capitals"] = float(n == 1 and f["capitals"] == 1 and len(letters) <= 5)
            f["joined"] = float(any(w.text.lower() in _JOINING for w in part))
            f["comma"] = float("," in name)
            f["digit"] = float(any(c.isdigit() for c in name))
            f["label words"] = sum(w.key in _GROUPS_OF for w in part) / n
            # OCR confidence
            confidences = [w.confidence for w in part if w.confidence is not None]
            f["lowest confidence"] = min(confidences) if confidences else 1.0
            # Rivals and repeats
            f["occurs"] = min(4.0, float(all_keys.count(name_key(name))))
            f["legal form rivals"] = min(5.0, float(legal_runs))
            f["candidates"] = math.log1p(len(runs))
            found.append((part[0].start + lead, name, f))
    # The same name elsewhere on the page, beside a label that says whose it is.
    for side_group in ("left:customer", "above:customer", "left:vendor", "above:vendor"):
        named = {name_key(name) for _, name, f in found if f.get(side_group)}
        for _, name, f in found:
            if name_key(name) in named:
                f[f"anywhere {side_group}"] = 1.0
    return [Candidate(0, start, start + len(name), name, f) for start, name, f in found]
