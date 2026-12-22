"""SROIE: scanned shop receipts with labelled totals (CC BY 4.0; docs/evaluation/receipt-totals.md).

Only the 626 training receipts are used, divided by shop into `development`, for writing rules, and
`check`, which was used once. For a second attempt the used half is divided by shop again, into
`opened`, for writing rules, and `rehearsal`, for one measurement. The text comes from AURORA's OCR,
not from SROIE's transcripts.
"""

from __future__ import annotations

import hashlib
import json
import re
import zipfile
from collections import Counter, defaultdict
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path

from ml.datasets.cuad import ExternalDocument

LABEL = "invoice"  # what the rules for totals were measured as (docs/evaluation/receipt-totals.md)
IMAGES = ""  # the archive has no folders
SPLITS = ("development", "check")
PARTS = ("opened", "rehearsal")  # of the used check half
SAME_SHOP = 0.85  # how alike two names are that belong to one shop: labels have typing errors

_TOTAL = re.compile(r"(?:RM|\$)?\s*(\d{1,3}(?:,\d{3})+|\d+)(\.\d{2})")
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_REGISTRATION = re.compile(r"\([^)]*\d[^)]*\)")


def gold_total(text: str) -> str | None:
    m = _TOTAL.fullmatch(text.strip())
    return f"{int(m[1].replace(',', ''))}{m[2]}" if m else None


def gold_date(text: str) -> str | None:
    """A label's date as ISO. The receipts write the day first; the month is first only where nothing
    else is possible. Anything that isn't one plain date is None."""
    text = text.strip(" ()")
    if m := re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", text):
        year, month, day = map(int, m.groups())
    elif m := re.fullmatch(r"(\d{1,2})[-/. ](\d{1,2})[-/. ](\d{4}|\d{2})", text):
        day, month, year = map(int, m.groups())
        if month > 12:
            day, month = month, day
    elif m := re.fullmatch(r"(\d{1,2})[-/. ]?([A-Za-z]{3})[A-Za-z]*[-/. ,]*(\d{4}|\d{2})", text):
        if m[2].lower() not in _MONTHS:
            return None
        day, month, year = int(m[1]), _MONTHS.index(m[2].lower()) + 1, int(m[3])
    else:
        return None
    try:
        return date(year + 2000 if year < 100 else year, month, day).isoformat()
    except ValueError:
        return None


def shop_text(name: str) -> str:
    """What must agree for a shop's name to be right: every letter and digit, but not case, spaces,
    punctuation or a registration number in brackets."""
    return re.sub(r"[\W_]", "", _REGISTRATION.sub("", name.casefold()))


def receipt_fields(row: dict) -> dict[str, str]:
    """The fields of the type "receipt" that a label file answers clearly."""
    found = {"vendor_name": row.get("company", "").strip() if shop_text(row.get("company", "")) else None,
             "receipt_date": gold_date(row.get("date", "")), "total_amount": gold_total(row.get("total", ""))}
    return {k: v for k, v in found.items() if v}


def shop_key(name: str) -> str:
    return re.sub(r"[^a-z]", "", _REGISTRATION.sub("", name.lower()))


def labels(z: zipfile.ZipFile) -> dict[str, dict]:
    """Image name -> its label file."""
    return {n[:-4] + ".jpg": json.loads(z.read(n).decode("utf-8-sig"))
            for n in sorted(z.namelist()) if n.endswith(".txt")}


def shops(z: zipfile.ZipFile) -> dict[str, str]:
    """Image name -> its shop. Names that are nearly alike, and copies of one image, are one shop."""
    keys = {n: shop_key(row.get("company", "")) for n, row in labels(z).items()}
    parent = {k: k for k in keys.values()}

    def root(k: str) -> str:
        while parent[k] != k:
            k = parent[k]
        return k

    def join(a: str, b: str) -> None:
        a, b = sorted((root(a), root(b)))
        parent[b] = a

    names = sorted(parent)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if SequenceMatcher(None, a, b, autojunk=False).ratio() >= SAME_SHOP:
                join(a, b)
    copies = defaultdict(list)
    for n in keys:
        copies[hashlib.sha256(z.read(n)).digest()].append(keys[n])
    for same in copies.values():
        for k in same[1:]:
            join(same[0], k)
    return {n: root(k) for n, k in keys.items()}


def _half(shop: str) -> str:
    return SPLITS[hashlib.sha256(f"shop {shop}".encode()).digest()[0] % 2]


def _part(shop: str) -> str:
    return PARTS[hashlib.sha256(f"part {shop}".encode()).digest()[0] % 2]


def split_images(z: zipfile.ZipFile, split: str) -> list[str]:
    if split not in SPLITS:
        raise ValueError(f"SROIE's training receipts have the halves {' and '.join(SPLITS)}, not {split}")
    return sorted(n for n, shop in shops(z).items() if _half(shop) == split)


def ocr_path(archive: Path, split: str) -> Path:
    return archive.parent / "ocr" / f"{split}.jsonl"


def load(archive: Path, split: str) -> tuple[list[ExternalDocument], dict]:
    half = "check" if split in PARTS else split
    path = ocr_path(archive, half)
    if not path.exists():
        raise FileNotFoundError(f"{path} is missing: run `make external-receipts-ocr SPLIT={half}`")
    header, *records = map(json.loads, path.read_text().splitlines())
    read = {r["image"]: r for r in records}
    docs = []
    with zipfile.ZipFile(archive) as z:
        wanted, gold, shop = split_images(z, half), labels(z), shops(z)
        if set(read) != set(wanted):
            raise ValueError(f"{path} doesn't cover the {half} half")
        if split in PARTS:
            wanted = [n for n in wanted if _part(shop[n]) == split]
        for n in wanted:
            r = read[n]
            if r["sha256"] != hashlib.sha256(z.read(n)).hexdigest():
                raise ValueError(f"{path}: {n} was read from a different image")
            total = gold_total(gold[n].get("total", ""))
            words, boxes = r.get("words", []), r.get("boxes", [])
            docs.append(ExternalDocument(
                n[:-4], "sroie", LABEL, [r["text"]], {"total_amount": total} if total else {},
                excluded={} if total else {"total_amount": "not_one_amount"},
                page_confidences=[r["confidence"]], page_words=[[tuple(w) for w in words]],
                page_boxes=[[(w[0], w[1], tuple(b)) for w, b in zip(words, boxes, strict=True)]],
                group=shop[n]))
    return docs, {"receipts": len(docs), "shops": len({d.group for d in docs}),
                  "largest_shops": [n for _, n in Counter(d.group for d in docs).most_common(5)],
                  "without_a_clear_total": sum(bool(d.excluded) for d in docs),
                  "not_read": sum("error" in read[n] for n in wanted),
                  "ocr": {k: header[k] for k in ("engine", "language", "reader") if k in header}}
