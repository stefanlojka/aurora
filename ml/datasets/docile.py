"""DocILE's labelled invoices as an external evaluation set (ADR 0011).

Real invoice-like documents in English from two archives: UCSF's tobacco-industry papers
("ucsf") and the public inspection files of US broadcasters ("pif"). The split, the gold values
and the measures were fixed before any document was read (docs/evaluation/external-docile.md).
The data is read straight from the zip archive, which DocILE gives out on request.

**Split.** DocILE's validation split, all 500 documents, is AURORA's test split. Its training
split is for development; `TRIAL` documents of it try out the reading and the measuring code.

**Text.** The PDFs are read as production reads an upload (`scripts/ocr_external.py`). The OCR
text that comes with DocILE isn't used.

**Gold values** are DocILE's labels, parsed by code that shares nothing with the extractor. A
field whose labels don't give exactly one value is excluded and counted.

Many documents name real people: nothing read from them is committed or quoted, only counts.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
import unicodedata
import zipfile
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

SPLIT_FILES = {"test": "val.json", "train": "train.json"}
TRIAL, TRIAL_SEED = 40, 43
OCR_DIR = "ocr"
LABEL = "invoice"  # orders, receipts and credit notes count as invoices here
DOCUMENT_SOURCES = ("ucsf", "pif")

# AURORA's field -> the DocILE classes it can come from.
FIELDS: dict[str, tuple[str, ...]] = {
    "invoice_number": ("document_id",),
    "invoice_date": ("date_issue",),
    "due_date": ("date_due",),
    "vendor_name": ("vendor_name",),
    "total_amount": ("amount_due", "amount_total_gross"),
    "currency": ("currency_code_amount_due",),
    "iban": ("iban",),
}

# --- gold values ------------------------------------------------------------------------

_MONTHS = {name: i for i, names in enumerate((
    ("jan", "january"), ("feb", "february"), ("mar", "march"), ("apr", "april"), ("may",),
    ("jun", "june"), ("jul", "july"), ("aug", "august"), ("sep", "sept", "september"),
    ("oct", "october"), ("nov", "november"), ("dec", "december")), start=1) for name in names}
_YEAR = r"(\d{4}|'?\d{2})"
_NUMERIC = re.compile(rf"(\d{{1,2}})\s*([/.\- ])\s*(\d{{1,2}})\s*\2\s*{_YEAR}")
_ISO = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
_MONTH_FIRST = re.compile(rf"([a-z]+)\.?[\s\-]*(\d{{1,2}})(?:st|nd|rd|th)?\s*[,./\- ]\s*{_YEAR}", re.I)
_DAY_FIRST = re.compile(rf"(\d{{1,2}})(?:st|nd|rd|th)?[\s\-./]*([a-z]+)\.?[\s,\-./]*{_YEAR}", re.I)
# "97" is 1997: most of the tobacco papers are from the 1980s and 1990s.
CENTURY_PIVOT = 30

CURRENCIES = frozenset({"USD", "EUR", "GBP", "CHF", "CAD", "AUD", "JPY", "SEK", "NOK", "DKK", "CZK"})
_AMOUNT = re.compile(r"(\d{1,3}(?:,\d{3})+|\d+)(\.\d{2})?")
_MARK = r"(?:US\$|[$£€]|" + "|".join(sorted(CURRENCIES)) + ")"
_AROUND = re.compile(rf"^{_MARK}?\s*(.*?)\s*{_MARK}?$", re.S)


def _plain(text: str) -> str:
    """Whitespace collapsed, and without the stray accents DocILE's labels have on some symbols."""
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).split())


def gold_date(text: str) -> str | None:
    """Month first, as the documents are American; None unless it is one complete date."""
    s = _plain(text).strip(" .,;:()")
    if m := _ISO.fullmatch(s):
        year, month, day = m[1], int(m[2]), int(m[3])
    elif m := _NUMERIC.fullmatch(s):
        month, day, year = int(m[1]), int(m[3]), m[4]
    elif (m := _MONTH_FIRST.fullmatch(s)) and m[1].lower() in _MONTHS:
        month, day, year = _MONTHS[m[1].lower()], int(m[2]), m[3]
    elif (m := _DAY_FIRST.fullmatch(s)) and m[2].lower() in _MONTHS:
        month, day, year = _MONTHS[m[2].lower()], int(m[1]), m[3]
    else:
        return None
    number = int(year.lstrip("'"))
    if number < 100:
        number += 2000 if number < CENTURY_PIVOT else 1900
    try:
        return date(number, month, day).isoformat() if 1900 <= number < 2100 else None
    except ValueError:
        return None


def gold_amount(text: str) -> str | None:
    m = _AMOUNT.fullmatch(_AROUND.fullmatch(_plain(text))[1])
    return m[1].replace(",", "") + (m[2] or ".00") if m else None


def gold_number(text: str) -> str | None:
    s = re.sub(r"\s", "", text).upper()
    return s if any(c.isdigit() for c in s) else None


def gold_name(text: str) -> str | None:
    return " ".join(text.split()) or None


def gold_currency(text: str) -> str | None:
    s = _plain(text).upper()
    return "USD" if s == "$" else s if s in CURRENCIES else None


def gold_iban(text: str) -> str | None:
    s = re.sub(r"\s", "", text).upper()
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", s):
        return None
    return s if int("".join(str(int(c, 36)) for c in s[4:] + s[:4])) % 97 == 1 else None


_PARSERS: dict[str, Callable[[str], str | None]] = {
    "invoice_number": gold_number, "invoice_date": gold_date, "due_date": gold_date,
    "vendor_name": gold_name, "total_amount": gold_amount, "currency": gold_currency, "iban": gold_iban}


def gold(labels: list[tuple[str, str]]) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """(values, values as printed, reasons a field isn't scored) from (class, text) labels."""
    fields, printed, excluded = {}, {}, {}
    for name, classes in FIELDS.items():
        texts = [t for c, t in labels if c in classes]
        parsed = [(v, t) for t in texts if (v := _PARSERS[name](t)) is not None]
        if not texts:
            excluded[name] = "no_label"
        elif not parsed:
            excluded[name] = "unparsed"
        elif len({v.casefold() for v, _ in parsed}) > 1:
            excluded[name] = "conflicting_values"
        else:
            fields[name], printed[name] = parsed[0]
    return fields, printed, excluded


# --- documents --------------------------------------------------------------------------


@dataclass(frozen=True)
class DocileDocument:
    doc_id: str  # a hash, not DocILE's own id
    source: str  # ucsf or pif
    document_type: str  # DocILE's own
    cluster: int  # layout
    fields: dict[str, str]
    printed: dict[str, str]
    excluded: dict[str, str]
    pages: list[dict]  # as the OCR worker stores them; empty if the reading failed
    seconds: float
    error: str | None = None

    @property
    def text(self) -> str:
        return "\n\n".join(p["text"] for p in self.pages)


def names(z: zipfile.ZipFile, split: str) -> list[str]:
    """DocILE's ids of a split's documents."""
    official = {s: json.loads(z.read(f)) for s, f in SPLIT_FILES.items()}
    if set(official["test"]) & set(official["train"]):
        raise ValueError("DocILE's validation split overlaps its training split")
    if split == "trial":
        return sorted(random.Random(TRIAL_SEED).sample(sorted(official["train"]), TRIAL))
    return sorted(official[split])


def pdf(z: zipfile.ZipFile, name: str) -> bytes:
    return z.read(f"pdfs/{name}.pdf")


def annotation(z: zipfile.ZipFile, name: str) -> dict:
    return json.loads(z.read(f"annotations/{name}.json"))


def doc_id(name: str) -> str:
    return "docile-" + hashlib.sha256(name.encode()).hexdigest()[:12]


def ocr_path(archive: Path, split: str) -> Path:
    return archive.parent / OCR_DIR / f"{split}.jsonl"


def to_document(name: str, row: dict, record: dict) -> DocileDocument:
    fields, printed, excluded = gold([(f["fieldtype"], f["text"]) for f in row["field_extractions"]])
    meta = row["metadata"]
    return DocileDocument(doc_id(name), meta["source"], meta["document_type"], meta["cluster_id"],
                          fields, printed, excluded, record["pages"], record["seconds"],
                          record.get("error"))


def load(archive: Path, split: str = "test") -> tuple[list[DocileDocument], dict]:
    """The documents of a split with their stored reading, and what is recorded about both."""
    path = ocr_path(archive, split)
    if not path.exists():
        raise FileNotFoundError(f"{path} is missing: read the PDFs first (make external-docile-ocr)")
    header, *records = map(json.loads, path.read_text().splitlines())
    by_name = {r["doc"]: r for r in records}
    docs = []
    with zipfile.ZipFile(archive) as z:
        wanted = names(z, split)
        if sorted(by_name) != wanted:
            raise ValueError(f"{path} doesn't cover DocILE's {split} documents: read them again")
        for name in wanted:
            if hashlib.sha256(pdf(z, name)).hexdigest() != by_name[name]["sha256"]:
                raise ValueError(f"{path}: a document was read from a different file")
            docs.append(to_document(name, annotation(z, name), by_name[name]))
    excluded = Counter(f"{k}:{v}" for d in docs for k, v in d.excluded.items())
    digest = hashlib.sha256(json.dumps(
        [[d.doc_id, d.fields, d.excluded, hashlib.sha256(d.text.encode()).hexdigest()] for d in docs],
        sort_keys=True).encode()).hexdigest()
    return docs, {"n": len(docs), "sources": dict(sorted(Counter(d.source for d in docs).items())),
                  "layouts": len({d.cluster for d in docs}),
                  "gold": {f: sum(f in d.fields for d in docs) for f in FIELDS},
                  "excluded": dict(sorted(excluded.items())), "sha256": digest,
                  "ocr": {k: v for k, v in header.items() if k not in ("kind", "source", "split")}}


def totals(archive: Path, split: str) -> dict[str, tuple[set[str], set[str]]]:
    """Document -> the values labelled as the amount due, and as the gross total."""
    out = {}
    with zipfile.ZipFile(archive) as z:
        for name in names(z, split):
            found: dict[str, set[str]] = {c: set() for c in FIELDS["total_amount"]}
            for f in annotation(z, name)["field_extractions"]:
                if f["fieldtype"] in found and (v := gold_amount(f["text"])):
                    found[f["fieldtype"]].add(v)
            out[doc_id(name)] = found["amount_due"], found["amount_total_gross"]
    return out


# --- overlap with VRDU ------------------------------------------------------------------


def fingerprint(text: str) -> str | None:
    """Of a page's letters and digits; None for a page with too few to compare."""
    s = "".join(c for c in text.casefold() if c.isalnum())
    return hashlib.sha256(s.encode()).hexdigest() if len(s) >= 100 else None


def overlaps(docs: Iterable[tuple[str, str, str]], others: Iterable[tuple[str, str]]) -> set[str]:
    """Ids of `docs` (id, SHA-256 of the file, text of the first page) found in `others` (SHA-256,
    first page), as the same file or with the same first page."""
    others = list(others)
    files, pages = {h for h, _ in others}, {f for _, t in others if (f := fingerprint(t))}
    return {i for i, h, t in docs if h in files or fingerprint(t) in pages}
