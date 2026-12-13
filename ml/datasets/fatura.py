"""FATURA invoice images as an external evaluation set (ADR 0011).

FATURA is 10,000 invoice images generated from 50 layouts (200 images each) by other
authors. Each image comes with an annotation file: a box and its text for each of 24
classes. The data is read straight from the verified archive, and nothing is unpacked.

**Split.** FATURA's own "strategy 2" split (`Strat2_Split.txt`) holds out whole layouts: 40
templates for training and 10 for testing, so the test set (2,000 images) measures layouts
the rules have never seen. FATURA uses the same 10 templates for validation and test; we
don't validate on them. Rules are developed on the 40 training templates only.

**Text.** The images are read by AURORA's production OCR (`scripts/ocr_external.py`, which
caches the result under `data/external/fatura/ocr/`). The annotations' `OTHER` text isn't
used: it is OCR of the original template, from before the generator printed new values over
it, so its names and numbers don't match the image.

**Gold values** come from the annotated text of single classes, parsed by code that doesn't
share anything with the extractor. A value is derived only when the annotation has one of
the label forms below; anything else is excluded and counted:

* `invoice_number` from NUMBER ("INVOICE # INV/78-64/532", "Invoice number 3125-883").
* `invoice_date` from DATE and `due_date` from DUE_DATE ("Due Date : 19-Mar-2002"). FATURA
  writes dates as day-month name-year, so they are never ambiguous.
* `vendor_name` from SELLER_NAME, when it is a single line.
* `total_amount` and `currency` from TOTAL ("TOTAL : 870.74 USD", "BALANCE DUE : 148.28
  EUR"). A bare "$" doesn't say which dollar: the amount is scored, the currency isn't. The
  generated totals don't add up (subtotal plus tax differs from the total); the printed total
  is the gold value, as a reader of the image would take it.
* `iban`: FATURA has no IBANs, so any IBAN found is a false positive.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
import zipfile
from collections import Counter
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ml.datasets.cuad import ExternalDocument, ExternalSplit

LABEL = "invoice"
FIELDS = ("invoice_number", "invoice_date", "due_date", "vendor_name", "total_amount",
          "currency", "iban")
ROOT = "invoices_dataset_final/"
ANNOTATIONS = ROOT + "Annotations/Original_Format/"
IMAGES = ROOT + "images/"
SPLIT_FILE = ROOT + "Strat2_Split.txt"
OCR_DIR = "ocr"
# Training images read for rule development: a fixed sample per template, not all 8,000.
TRAIN_SAMPLE_PER_TEMPLATE = 20
TRAIN_SAMPLE_SEED = 0

_NAME = re.compile(r"Template(\d+)_Instance(\d+)\.(?:jpg|json)$")
_MONTHS = {m: i + 1 for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"))}
_DATE = re.compile(r"(?:invoice\s+date|due\s+date|date)\s*:\s*(\d{1,2})-([a-z]{3})-(\d{4})",
                   re.IGNORECASE)
_NUMBER = re.compile(r"invoice\s*(?:id|#|number)\s*:?\s*(\S+)", re.IGNORECASE)
_TOTAL = re.compile(r"(?:total|balance\s+due|amount\s+due)\s*:\s*([\d,]+\.\d{2})\s*(\S+)?",
                    re.IGNORECASE)
_CURRENCIES = {"usd": "USD", "eur": "EUR", "gbp": "GBP", "€": "EUR", "£": "GBP"}


@dataclass(frozen=True)
class Image:
    name: str  # Template17_Instance112.jpg
    template: int
    instance: int


def parse_name(name: str) -> Image:
    m = _NAME.search(name)
    if not m:
        raise ValueError(f"not a FATURA image name: {name!r}")
    base = name.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    return Image(base + ".jpg", int(m[1]), int(m[2]))


def template_split(text: str) -> dict[str, list[int]]:
    """Read `Strat2_Split.txt` (Python-style list assignments) without evaluating it."""
    out = {}
    for key in ("train_inds", "test_inds", "dev_inds"):
        m = re.search(rf"^{key}\s*=\s*(\[[\d,\s]*\])", text, re.MULTILINE)
        if m:
            out[key] = json.loads(m[1])
    if "test_inds" not in out:  # "test_inds = dev_inds" in the published file
        m = re.search(r"^test_inds\s*=\s*(\w+)\s*$", text, re.MULTILINE)
        if not m or m[1] not in out:
            raise ValueError("Strat2_Split.txt has no test templates")
        out["test_inds"] = out[m[1]]
    train, test = sorted(out["train_inds"]), sorted(out["test_inds"])
    if set(train) & set(test):
        raise ValueError("FATURA's training and test templates overlap")
    return {"train": train, "test": test}


# --- gold derivation (independent of ml/extraction) ---------------------------------


def _text(annotation: dict, cls: str) -> str | None:
    v = annotation.get(cls)
    return v.get("text") if isinstance(v, dict) else None


def gold_date(text: str) -> tuple[str | None, str | None]:
    m = _DATE.fullmatch(text.strip())
    if not m:
        return None, "unrecognised_label"
    month = _MONTHS.get(m[2].lower())
    if month is None:
        return None, "not_a_date"
    try:
        return date(int(m[3]), month, int(m[1])).isoformat(), None
    except ValueError:
        return None, "invalid_date"


def gold_number(text: str) -> tuple[str | None, str | None]:
    m = _NUMBER.fullmatch(text.strip())
    return (m[1], None) if m else (None, "unrecognised_label")


def gold_total(text: str) -> tuple[str | None, str | None, str | None]:
    """(amount, currency, why the currency is excluded)."""
    m = _TOTAL.fullmatch(text.strip())
    if not m:
        return None, None, "unrecognised_label"
    try:
        amount = str(Decimal(m[1].replace(",", "")).quantize(Decimal("0.01")))
    except InvalidOperation:
        return None, None, "not_an_amount"
    symbol = (m[2] or "").lower()
    if not symbol:
        return amount, None, "no_currency"
    currency = _CURRENCIES.get(symbol)
    return amount, currency, None if currency else ("dollar_sign_only" if symbol == "$"
                                                    else "unknown_currency")


def gold(annotation: dict) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """(gold values, the printed text of each, field -> reason it isn't scored)."""
    fields, printed, excluded = {}, {}, {}

    def missing(name: str) -> None:
        excluded[name] = "no_annotation"

    if (t := _text(annotation, "NUMBER")) is None:
        missing("invoice_number")
    else:
        value, why = gold_number(t)
        if value:
            fields["invoice_number"] = printed["invoice_number"] = value
        else:
            excluded["invoice_number"] = why
    for name, cls in (("invoice_date", "DATE"), ("due_date", "DUE_DATE")):
        if (t := _text(annotation, cls)) is None:
            missing(name)
            continue
        value, why = gold_date(t)
        if value:
            fields[name] = value
            printed[name] = _DATE.fullmatch(t.strip()).group(0).split(":", 1)[1].strip()
        else:
            excluded[name] = why
    if (t := _text(annotation, "SELLER_NAME")) is None:
        missing("vendor_name")
    elif "\n" in t.strip() or not t.strip():
        excluded["vendor_name"] = "not_a_single_line"
    else:
        fields["vendor_name"] = printed["vendor_name"] = " ".join(t.split())
    if (t := _text(annotation, "TOTAL")) is None:
        missing("total_amount")
        missing("currency")
    else:
        amount, currency, why = gold_total(t)
        if amount:
            fields["total_amount"] = printed["total_amount"] = amount
        else:
            excluded["total_amount"] = why
        if currency:
            fields["currency"] = currency
        else:
            excluded["currency"] = why
    return fields, printed, excluded


# --- OCR cache ------------------------------------------------------------------------


def train_sample(names: list[str], templates: list[int]) -> list[str]:
    """The training images read for rule development: a fixed random sample per template."""
    by_template: dict[int, list[str]] = {}
    for n in names:
        img = parse_name(n)
        if img.template in templates:
            by_template.setdefault(img.template, []).append(img.name)
    rng = random.Random(TRAIN_SAMPLE_SEED)
    out = []
    for t in sorted(by_template):
        pool = sorted(by_template[t], key=lambda n: parse_name(n).instance)
        out += rng.sample(pool, min(TRAIN_SAMPLE_PER_TEMPLATE, len(pool)))
    return sorted(out, key=lambda n: (parse_name(n).template, parse_name(n).instance))


def split_images(z: zipfile.ZipFile, split: str) -> list[str]:
    """Image names of a split: every test image, or the training sample."""
    templates = template_split(z.read(SPLIT_FILE).decode())[split]
    names = [n.rsplit("/", 1)[-1] for n in z.namelist()
             if n.startswith(IMAGES) and n.endswith(".jpg")]
    if split == "train":
        return train_sample(names, templates)
    chosen = [n for n in names if parse_name(n).template in templates]
    return sorted(chosen, key=lambda n: (parse_name(n).template, parse_name(n).instance))


def ocr_path(archive: Path, split: str) -> Path:
    return archive.parent / OCR_DIR / f"{split}.jsonl"


def read_ocr(path: Path) -> tuple[dict, dict[str, dict]]:
    """(header, image name -> record) from a cache written by scripts/ocr_external.py."""
    lines = path.read_text().splitlines()
    header = json.loads(lines[0])
    if header.get("kind") != "header":
        raise ValueError(f"{path} has no header line")
    records = {r["image"]: r for r in map(json.loads, lines[1:])}
    return header, records


# --- loading --------------------------------------------------------------------------


def to_document(img: Image, annotation: dict, ocr: dict) -> ExternalDocument:
    fields, printed, excluded = gold(annotation)
    return ExternalDocument(
        f"fatura-t{img.template}-i{img.instance}", "fatura", LABEL, [ocr["text"]], fields, [],
        excluded, page_confidences=[ocr["confidence"]],
        page_words=[[tuple(w) for w in ocr["words"]]] if "words" in ocr else None,
        page_boxes=([[(w[0], w[1], tuple(b)) for w, b in zip(ocr["words"], ocr["boxes"], strict=True)]]
                    if "boxes" in ocr else None), printed=printed,
        group=f"template-{img.template}")


def _digest(docs: list[ExternalDocument]) -> str:
    h = hashlib.sha256()
    for d in docs:
        h.update(json.dumps([d.doc_id, d.fields, d.excluded], sort_keys=True).encode())
        h.update(hashlib.sha256(d.text.encode()).digest())
    return h.hexdigest()


def _load_split(z: zipfile.ZipFile, archive: Path, split: str) -> tuple[list, dict]:
    path = ocr_path(archive, split)
    if not path.exists():
        raise FileNotFoundError(
            f"{path} is missing: read the images first (make external-ocr SOURCE=fatura)")
    header, records = read_ocr(path)
    expected = split_images(z, split)
    if header.get("archive_sha256") is None or sorted(records) != sorted(expected):
        raise ValueError(f"{path} doesn't cover FATURA's {split} images: read them again")
    docs = []
    for name in expected:
        blob = z.read(IMAGES + name)
        rec = records[name]
        if hashlib.sha256(blob).hexdigest() != rec["sha256"]:
            raise ValueError(f"{path}: {name} was read from a different image")
        img = parse_name(name)
        annotation = json.loads(z.read(ANNOTATIONS + name[:-4] + ".json"))
        docs.append(to_document(img, annotation, rec))
    return docs, header


def load(archive: Path, splits: tuple[str, ...] = ("test",)) -> ExternalSplit:
    """Read gold values from the archive and text from the OCR cache of each split."""
    with zipfile.ZipFile(archive) as z:
        templates = template_split(z.read(SPLIT_FILE).decode())
        loaded = {s: _load_split(z, archive, s) for s in splits}

    def summary(split: str) -> dict:
        docs, header = loaded[split]
        excluded: Counter = Counter()
        for d in docs:
            excluded.update(f"{k}:{v}" for k, v in d.excluded.items())
        return {
            "n": len(docs),
            "templates": templates[split],
            "sha256": _digest(docs),
            "gold": {f: sum(f in d.fields for d in docs) for f in FIELDS},
            "excluded": dict(sorted(excluded.items())),
            "ocr": {k: header[k] for k in ("engine", "language", "psm", "reader")},
        }

    manifest = {"source": "fatura", "split": "FATURA's strategy 2 (held-out templates)",
                **{s: summary(s) for s in splits}}
    return ExternalSplit("fatura", loaded["train"][0] if "train" in loaded else [],
                         loaded["test"][0] if "test" in loaded else [], manifest)
