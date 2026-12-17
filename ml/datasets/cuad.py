"""CUAD contracts as an external evaluation set (ADR 0011).

CUAD labels clauses with text spans; AURORA extracts normalized values. Gold values are
derived conservatively and independently of the extractor:

* `start_date` from "Effective Date" and `end_date` from "Expiration Date", only when the
  annotated span is nothing but one date. Spans that are clauses ("The term of this
  Agreement shall be ten (10) years ..."), ambiguous numeric dates (both parts <= 12) and
  conflicting dates are excluded and counted, never guessed.
* Parties: every annotated "Parties" span, normalized. CUAD does not say which party is
  first, so `party_a` and `party_b` are scored as "matches one of the annotated parties".
* `contract_number` and `contract_value` have no CUAD category and are not scored.

The split is CUAD's own: the 102 contracts in `test.json` are the test set, the other 408
are the training set. Nobody in this project chose it, and the test set must not be
inspected to tune rules (ADR 0011).
"""

from __future__ import annotations

import hashlib
import json
import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

LABEL = "contract"
DATE_FIELDS = {"start_date": "Effective Date", "end_date": "Expiration Date"}
PARTIES = "Parties"

_MONTHS = {
    m: i + 1
    for i, names in enumerate([
        ("january", "jan"), ("february", "feb"), ("march", "mar"), ("april", "apr"),
        ("may",), ("june", "jun"), ("july", "jul"), ("august", "aug"),
        ("september", "sep", "sept"), ("october", "oct"), ("november", "nov"),
        ("december", "dec"),
    ])
    for m in names
}
_MONTH = "(" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\.?"
_DAY = r"(\d{1,2})(?:st|nd|rd|th)?"
_YEAR = r"(\d{4})"
_WORDY = [
    # September 7, 1999 / Sept. 7 1999
    (re.compile(rf"{_MONTH}\s+{_DAY},?\s+{_YEAR}"), ("month", "day", "year")),
    # 7 September 1999 / 7th September, 1999 / the 7th day of September, 1999
    (re.compile(rf"(?:(?:this|the)\s+)?{_DAY}\s+(?:day\s+of\s+)?{_MONTH},?\s+{_YEAR}"),
     ("day", "month", "year")),
]
_ISO = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
_NUMERIC = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})")


def parse_gold_date(span: str) -> tuple[str | None, str | None]:
    """(ISO date, None) if the span is exactly one date, else (None, exclusion reason)."""
    s = re.sub(r"\s+", " ", span).strip().strip(" .,;:\"'()[]").lower()
    if not s:
        return None, "empty"
    try:
        m = _ISO.fullmatch(s)
        if m:
            return date(int(m[1]), int(m[2]), int(m[3])).isoformat(), None
        m = _NUMERIC.fullmatch(s)
        if m:
            a, b = int(m[1]), int(m[2])
            if a <= 12 and b <= 12 and a != b:
                return None, "ambiguous_numeric_date"
            month, day = (a, b) if a <= 12 else (b, a)
            return date(int(m[3]), month, day).isoformat(), None
        for pattern, order in _WORDY:
            m = pattern.fullmatch(s)
            if m:
                parts = dict(zip(order, m.groups(), strict=True))
                return date(int(parts["year"]), _MONTHS[parts["month"]],
                            int(parts["day"])).isoformat(), None
    except ValueError:
        return None, "invalid_date"
    return None, "not_a_date"


def normalize_party(span: str) -> str:
    s = re.sub(r"\s+", " ", span).strip()
    s = re.sub(r"^the\s+", "", s, flags=re.IGNORECASE)
    return s.strip(" .,;:\"'()[]“”").casefold()


@dataclass
class ExternalDocument:
    doc_id: str
    source: str
    label: str
    pages: list[str]
    fields: dict[str, str]                       # gold normalized values that could be derived
    parties: list[str] = field(default_factory=list)   # normalized annotated party spans
    excluded: dict[str, str] = field(default_factory=dict)  # field -> reason not scored
    # Set for documents read by OCR: the extractor weighs values by page confidence, as the
    # OCR worker's output makes it do in production.
    page_confidences: list[float | None] | None = None
    page_words: list[list[tuple[int, int, float | None]]] | None = None  # OCR word spans
    page_boxes: list[list[tuple[int, int, tuple]]] | None = None  # each word's place on the page
    printed: dict[str, str] = field(default_factory=dict)  # field -> the value as printed
    group: str | None = None  # layout or template, for results per group

    @property
    def text(self) -> str:
        return "\n\n".join(self.pages)


@dataclass
class ExternalSplit:
    name: str
    train: list[ExternalDocument]
    test: list[ExternalDocument]
    manifest: dict
    # A source's own validation split, where it has one (the filled forms, from 1.5.0's
    # pre-registration); otherwise validation is divided off its training split by group.
    validation: list[ExternalDocument] = field(default_factory=list)
    # VRDU's documents outside its split, measured once (docs/evaluation/README.md).
    reserve: list[ExternalDocument] = field(default_factory=list)


def _answers(qas: list[dict]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for q in qas:
        category = q["id"].split("__")[-1]
        out[category] = [a["text"] for a in q.get("answers", [])]
    return out


def to_document(title: str, context: str, qas: list[dict]) -> ExternalDocument:
    answers = _answers(qas)
    fields, excluded = {}, {}
    for name, category in DATE_FIELDS.items():
        spans = answers.get(category, [])
        if not spans:
            excluded[name] = "no_annotation"
            continue
        parsed = [parse_gold_date(s) for s in spans]
        dates = {d for d, _ in parsed if d}
        if len(dates) == 1 and all(d for d, _ in parsed):
            fields[name] = dates.pop()
        elif len(dates) > 1:
            excluded[name] = "conflicting_dates"
        else:
            excluded[name] = next(r for d, r in parsed if r)
    parties = sorted({normalize_party(s) for s in answers.get(PARTIES, []) if normalize_party(s)})
    if not parties:
        excluded["parties"] = "no_annotation"
    doc_id = "cuad-" + hashlib.sha256(title.encode()).hexdigest()[:12]
    return ExternalDocument(doc_id, "cuad", LABEL, [context], fields, parties, excluded)


def _digest(docs: list[ExternalDocument]) -> str:
    h = hashlib.sha256()
    for d in docs:
        h.update(json.dumps([d.doc_id, d.fields, d.parties, d.excluded], sort_keys=True).encode())
        h.update(hashlib.sha256(d.text.encode()).digest())
    return h.hexdigest()


def load(archive: Path) -> ExternalSplit:
    """Read CUAD straight from the verified archive (nothing is unpacked to disk)."""
    with zipfile.ZipFile(archive) as z:
        full = json.loads(z.read("CUADv1.json"))["data"]
        test_titles = {c["title"] for c in json.loads(z.read("test.json"))["data"]}
    train, test = [], []
    for c in full:
        p = c["paragraphs"][0]
        doc = to_document(c["title"], p["context"], p["qas"])
        (test if c["title"] in test_titles else train).append(doc)
    if len(test) != len(test_titles):
        raise ValueError(f"{len(test_titles) - len(test)} CUAD test contracts are missing")
    train.sort(key=lambda d: d.doc_id)
    test.sort(key=lambda d: d.doc_id)

    def summary(docs: list[ExternalDocument]) -> dict:
        excluded: Counter = Counter()
        for d in docs:
            excluded.update(f"{k}:{v}" for k, v in d.excluded.items())
        return {
            "n": len(docs),
            "sha256": _digest(docs),
            "gold": {f: sum(f in d.fields for d in docs) for f in DATE_FIELDS}
                    | {"parties": sum(bool(d.parties) for d in docs)},
            "excluded": dict(sorted(excluded.items())),
        }

    manifest = {"source": "cuad", "split": "CUAD's own test.json",
                "train": summary(train), "test": summary(test)}
    return ExternalSplit("cuad", train, test, manifest)
