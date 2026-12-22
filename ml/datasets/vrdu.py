"""VRDU's ad-buy forms as an external evaluation set (ADR 0011, slice 5).

641 real documents between US TV stations and political advertisers: contracts, invoices and
orders, with fields labelled by people. The split, the type rule and the field mapping were
fixed before any model, extractor or OCR was run on them (docs/evaluation/README.md, "Real
broadcast documents: VRDU"). The data is read straight from the verified archive.

**Split.** VRDU's own unseen-layout split: its training and validation documents are for
development (read together, as "train"; rules are written on the training documents and checked
on the validation ones), its test documents are the test split. Test documents that share a
contract number with a development document are dropped. The 182 documents the split doesn't
cover are the reserve, measured once by its own plan (docs/evaluation/README.md, "VRDU's
reserve"); those that share a contract number with a development or test document are dropped.

**Text.** The PDFs are read by AURORA's production PDF path (`scripts/ocr_external.py`). The
OCR text that comes with VRDU is used for the type rule only.

**Type.** VRDU doesn't label it: `document_kind` derives it from a heading.

**Gold values** (contracts only) are VRDU's labels, parsed by code that shares nothing with
the extractor. Invoices keep the labelled order number, station and advertiser, as printed, for
the indirect checks of `ml/evaluation/vrdu_eval.py`. A label that isn't a complete date, amount or
number is excluded and counted.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import random
import re
import zipfile
from collections import Counter
from datetime import date
from pathlib import Path

from ml.datasets.cuad import ExternalDocument, ExternalSplit

ROOT = "vrdu-04a4df7ac5cc694e51c48115c03fe428f0e240cc/ad-buy-form/"
IMAGES = ROOT + "main/pdfs/"
DATASET = ROOT + "main/dataset.jsonl.gz"
SPLIT_FILE = (ROOT + "few_shot-splits/"
              "DeepForm-unk_template-train_200-test_159-valid_100-SD_0.json")
OCR_DIR = "ocr"
KINDS = ("contract", "invoice", "order", "unclear")
# AURORA field -> VRDU label
FIELDS = {"contract_number": "contract_num", "start_date": "flight_from",
          "end_date": "flight_to", "contract_value": "gross_amount"}
HEADING_CHARS = 2500

_INVOICE_NUMBER = re.compile(r"\binvoice\s*(?:#|no\b|num)", re.IGNORECASE)
_DATE = re.compile(r"(\d{1,2})([/-])(\d{1,2})\2(\d{4}|\d{2})")
_MONTH_DATE = re.compile(r"([A-Z]{3})(\d{1,2})/(\d{2})", re.IGNORECASE)
_MONTHS = {m: i + 1 for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"))}
_AMOUNT = re.compile(r"(?:USD\s*)?\$?\s*(\d{1,3}(?:,\d{3})+|\d+)(\.\d{2})?")
_NUMBER = re.compile(r"[A-Z0-9][A-Z0-9-]*", re.IGNORECASE)


# --- type and gold values ---------------------------------------------------------------


def document_kind(text: str) -> str:
    """contract, invoice, order or unclear, from the headings at the top of VRDU's text."""
    top = text[:HEADING_CHARS]
    headings = {re.sub(r"^\W+|\W+$", "", line).upper() for line in top.splitlines()}
    if "INVOICE" in headings:
        return "invoice" if _INVOICE_NUMBER.search(top) else "unclear"
    if "CONTRACT" in headings:
        return "contract"
    return "order" if "ORDER" in headings else "unclear"


def gold_date(text: str) -> str | None:
    """Month first, as every document here is American; None unless it is a complete date."""
    s = text.strip()
    if m := _DATE.fullmatch(s):
        month, day, year = int(m[1]), int(m[3]), int(m[4])
    elif (m := _MONTH_DATE.fullmatch(s)) and m[1].lower() in _MONTHS:
        month, day, year = _MONTHS[m[1].lower()], int(m[2]), int(m[3])
    else:
        return None
    try:
        return date(year + 2000 if year < 100 else year, month, day).isoformat()
    except ValueError:
        return None


def gold_amount(text: str) -> str | None:
    m = _AMOUNT.fullmatch(text.strip())
    return m[1].replace(",", "") + (m[2] or ".00") if m else None


def gold_number(text: str) -> str | None:
    s = text.strip()
    return s.upper() if _NUMBER.fullmatch(s) and any(c.isdigit() for c in s) else None


_PARSERS = {"contract_number": gold_number, "start_date": gold_date, "end_date": gold_date,
            "contract_value": gold_amount}


def labels(annotations: list) -> dict[str, list[str]]:
    """VRDU label -> the text of each of its mentions (line items are nested and left out)."""
    out: dict[str, list[str]] = {}
    for name, mentions in annotations:
        if isinstance(name, str):
            out.setdefault(name, []).extend(m[0].strip() for m in mentions)
    return out


def gold(found: dict[str, list[str]]) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """(values, values as printed, reasons a field isn't scored)"""
    fields, printed, excluded = {}, {}, {}
    for name, label in FIELDS.items():
        mentions = found.get(label, [])
        parsed = [(v, m) for m in mentions if (v := _PARSERS[name](m)) is not None]
        values = {v for v, _ in parsed}
        if not mentions:
            excluded[name] = "no_annotation"
        elif not values:
            excluded[name] = "incomplete_or_unparsed"
        elif len(values) > 1:
            excluded[name] = "conflicting_values"
        else:
            fields[name], printed[name] = parsed[0]
    return fields, printed, excluded


# --- split ------------------------------------------------------------------------------


def _number_keys(row: dict) -> set[str]:
    """The digits of each labelled contract number, so "12345 /" and "12345" are the same."""
    return {d for m in labels(row["annotations"]).get("contract_num", [])
            if (d := re.sub(r"\D", "", m))}


def _rows(z: zipfile.ZipFile) -> dict[str, dict]:
    return {r["filename"]: r
            for r in map(json.loads, gzip.decompress(z.read(DATASET)).splitlines())}


def _split_names(z: zipfile.ZipFile, rows: dict[str, dict]) -> dict[str, list[str]]:
    official = json.loads(z.read(SPLIT_FILE))
    dev, test = set(official["train"]) | set(official["valid"]), set(official["test"])
    if dev & test:
        raise ValueError("VRDU's test split overlaps its development documents")
    if missing := (dev | test) - set(rows):
        raise ValueError(f"{len(missing)} of VRDU's documents have no annotations")
    seen = set().union(*(_number_keys(rows[n]) for n in dev))
    dropped = {n for n in test if _number_keys(rows[n]) & seen}
    seen |= set().union(*(_number_keys(rows[n]) for n in test))
    reserve = set(rows) - dev - test
    held = {n for n in reserve if _number_keys(rows[n]) & seen}
    return {"train": sorted(dev), "validation": sorted(official["valid"]),
            "test": sorted(test - dropped), "dropped": sorted(dropped),
            "reserve": sorted(reserve - held), "reserve_dropped": sorted(held)}


def split_images(z: zipfile.ZipFile, split: str) -> list[str]:
    """File names of a split's PDFs (the name `scripts/ocr_external.py` expects)."""
    return _split_names(z, _rows(z))[split]


# --- loading ----------------------------------------------------------------------------


def ocr_path(archive: Path, split: str) -> Path:
    return archive.parent / OCR_DIR / f"{split}.jsonl"


def doc_id(name: str) -> str:
    return "vrdu-" + hashlib.sha256(name.encode()).hexdigest()[:12]


def to_document(name: str, row: dict, record: dict) -> ExternalDocument:
    kind = document_kind(row["ocr"]["text"])
    found = labels(row["annotations"])
    fields, printed, excluded = gold(found) if kind == "contract" else ({}, {}, {})
    if kind == "invoice":
        # The order's number, never the invoice's: an invoice_number equal to it is wrong.
        numbers = {v for m in found.get("contract_num", []) if (v := gold_number(m))}
        if len(numbers) == 1:
            printed["order_number"] = numbers.pop()
        # Whom the invoice is from and whom it is to, for the vendor check: every spelling
        # labelled, one per line, as VRDU often labels a station twice in different forms.
        for key, label in (("station", "property"), ("advertiser", "advertiser")):
            names = {" ".join(m.split()): None for m in found.get(label, []) if m.strip()}
            if names:
                printed[key] = "\n".join(names)
    pages = record["pages"]
    return ExternalDocument(
        doc_id(name), "vrdu", kind,
        [p["text"] for p in pages], fields, [], excluded,
        page_confidences=[p["confidence"] for p in pages],
        page_words=[[tuple(w) for w in p["words"]] for p in pages],
        page_boxes=[[(w[0], w[1], tuple(b)) for w, b in zip(p["words"], p["boxes"], strict=True)]
                    for p in pages],
        printed=printed, group=kind)


def _digest(docs: list[ExternalDocument]) -> str:
    h = hashlib.sha256()
    for d in docs:
        h.update(json.dumps([d.doc_id, d.label, d.fields, d.excluded], sort_keys=True).encode())
        h.update(hashlib.sha256(d.text.encode()).digest())
    return h.hexdigest()


def _load_split(z: zipfile.ZipFile, archive: Path, split: str, names: list[str],
                rows: dict[str, dict]) -> tuple[list[ExternalDocument], dict]:
    path = ocr_path(archive, split)
    if not path.exists():
        raise FileNotFoundError(f"{path} is missing: read the PDFs first (make external-vrdu-ocr)")
    header, *records = map(json.loads, path.read_text().splitlines())
    by_name = {r["doc"]: r for r in records}
    if header.get("archive_sha256") is None or sorted(by_name) != names:
        raise ValueError(f"{path} doesn't cover VRDU's {split} documents: read them again")
    if any("boxes" not in p for r in records for p in r["pages"]):
        raise ValueError(f"{path} has no word boxes: read the PDFs again (make external-vrdu-ocr)")
    docs = []
    for name in names:
        if hashlib.sha256(z.read(IMAGES + name)).hexdigest() != by_name[name]["sha256"]:
            raise ValueError(f"{path}: {name} was read from a different file")
        docs.append(to_document(name, rows[name], by_name[name]))
    methods = Counter(p.get("method", "failed") for r in records for p in r["pages"])
    return docs, {k: header[k] for k in ("engine", "language", "psm", "reader")} | {
        "pages": dict(sorted(methods.items())), "failed": sum("error" in r for r in records)}


def load(archive: Path, splits: tuple[str, ...] = ("test",)) -> ExternalSplit:
    """Read labels from the archive and text from the OCR cache of each split."""
    with zipfile.ZipFile(archive) as z:
        rows = _rows(z)
        names = _split_names(z, rows)
        loaded = {s: _load_split(z, archive, s, names[s], rows) for s in splits}
    if "train" in loaded:
        docs, header = loaded["train"]
        held = {doc_id(n) for n in names["validation"]}
        loaded["train"] = [d for d in docs if d.doc_id not in held], header
        loaded["validation"] = [d for d in docs if d.doc_id in held], header

    def summary(split: str) -> dict:
        docs, header = loaded[split]
        excluded: Counter = Counter()
        for d in docs:
            excluded.update(f"{k}:{v}" for k, v in d.excluded.items())
        kinds = Counter(d.label for d in docs)
        return {"n": len(docs), "kinds": {k: kinds[k] for k in KINDS}, "sha256": _digest(docs),
                "gold": {f: sum(f in d.fields for d in docs) for f in FIELDS},
                "excluded": dict(sorted(excluded.items())), "ocr": header}

    manifest = {"source": "vrdu", "split": SPLIT_FILE.rsplit("/", 1)[1],
                "dropped_from_test": len(names["dropped"]), **{s: summary(s) for s in loaded}}
    if "reserve" in loaded:
        manifest["dropped_from_reserve"] = len(names["reserve_dropped"])
    return ExternalSplit("vrdu", loaded["train"][0] if "train" in loaded else [],
                         loaded["test"][0] if "test" in loaded else [], manifest,
                         loaded["validation"][0] if "validation" in loaded else [],
                         loaded["reserve"][0] if "reserve" in loaded else [])


# --- registration forms: training data for a layout-aware extractor only ----------------
#
# docs/evaluation/layout-extractor.md, step 3 (pre-registered 2026-12-18): a fixed sample of
# VRDU's registration forms (filings under the Foreign Agents Registration Act, in 3 layouts)
# is training data for a layout-aware extractor, read with VRDU's own OCR and word boxes. Its
# six fields are tags of their own and are never scored. The forms carry real people's names
# from public filings, so nothing read from them is committed or quoted.

REGISTRATION = "vrdu-04a4df7ac5cc694e51c48115c03fe428f0e240cc/registration-form/"
REGISTRATION_DATASET = REGISTRATION + "main/dataset.jsonl.gz"
REGISTRATION_LAYOUTS = ("Amendment", "Dissemination_Report", "Short-Form")
REGISTRATION_FIELDS = ("file_date", "foreign_principle_name", "registrant_name",
                       "registration_num", "signer_name", "signer_title")
REGISTRATION_SAMPLE = 100  # per layout
REGISTRATION_SEED = 42
# The OCR measurement on real scans (docs/evaluation/ocr-real-scans.md): documents outside the
# training sample, drawn with a seed of their own.
REGISTRATION_IMAGES = REGISTRATION + "main/pdfs/"
REGISTRATION_OCR_SAMPLE = 150  # per layout
REGISTRATION_OCR_SEED = 43


def registration_layouts(z: zipfile.ZipFile) -> dict[str, list[str]]:
    """Layout -> its documents, from VRDU's few-shot split files (one file per layout lists all
    of that layout's documents across its training, validation and test lists)."""
    out = {}
    for layout in REGISTRATION_LAYOUTS:
        prefix = f"{REGISTRATION}few_shot-splits/FARA-lv1-single_{layout}-train_200-"
        files = sorted(n for n in z.namelist() if n.startswith(prefix) and n.endswith("SD_0.json"))
        if len(files) != 1:
            raise ValueError(f"VRDU has {len(files)} split files for the {layout} layout")
        split = json.loads(z.read(files[0]))
        out[layout] = sorted({*split["train"], *split["valid"], *split["test"]})
    if sum(map(len, out.values())) != len(set().union(*out.values())):
        raise ValueError("a VRDU registration form is listed under two layouts")
    return out


def registration_sample(z: zipfile.ZipFile) -> list[str]:
    """The fixed sample: REGISTRATION_SAMPLE documents per layout, drawn with REGISTRATION_SEED."""
    rng = random.Random(REGISTRATION_SEED)
    return [name for layout, names in registration_layouts(z).items()
            for name in rng.sample(names, REGISTRATION_SAMPLE)]


def registration_ocr_sample(z: zipfile.ZipFile) -> dict[str, str]:
    """Document -> layout: REGISTRATION_OCR_SAMPLE documents per layout that aren't in the
    training sample, drawn with REGISTRATION_OCR_SEED. The rest stay unread as a reserve."""
    rng, training = random.Random(REGISTRATION_OCR_SEED), set(registration_sample(z))
    return {name: layout for layout, names in registration_layouts(z).items()
            for name in rng.sample([n for n in names if n not in training], REGISTRATION_OCR_SAMPLE)}


def registration_rows(z: zipfile.ZipFile) -> dict[str, dict]:
    return {r["filename"]: r
            for r in map(json.loads, gzip.decompress(z.read(REGISTRATION_DATASET)).splitlines())}


def page_texts(row: dict) -> list[str]:
    """VRDU's own OCR text of each page."""
    return [row["ocr"]["text"][slice(*p["segment"])] for p in row["ocr"]["pages"]]


def registration_values(row: dict) -> list[dict]:
    """Each labelled value with its page (from 0) and box (0-1). `split`: its text lies on more
    than one page."""
    pages = [p["segment"] for p in row["ocr"]["pages"]]
    out = []
    for field, mentions in row["annotations"]:
        if field not in REGISTRATION_FIELDS:
            continue
        for text, (page, *box), spans in mentions:
            on = {i for i, (a, b) in enumerate(pages) for s, e in spans if s < b and e > a}
            out.append({"field": field, "text": text, "page": page, "box": box, "split": len(on) > 1})
    return out


def registration_pages(row: dict) -> list[dict]:
    """One entry per page: VRDU's words, their boxes (0-1000, as layout models take them) and
    each word's field (None for none). A word is a field's if its text lies inside a labelled
    mention of that field."""
    spans = [(s, e, name) for name, mentions in row["annotations"] if name in REGISTRATION_FIELDS
             for m in mentions for s, e in m[2]]
    pages = []
    for page in row["ocr"]["pages"]:
        words, boxes, tags = [], [], []
        for token in page["tokens"]:
            text = token["text"].strip()
            if not text:
                continue
            segments = token["segments"] or [(0, 0)]
            start, end = min(s for s, _ in segments), max(e for _, e in segments)
            inside = [n for s, e, n in spans if s <= start and end <= e]
            _, x0, y0, x1, y1 = token["bbox"]
            words.append(text)
            boxes.append(tuple(min(1000, max(0, round(c * 1000))) for c in (x0, y0, x1, y1)))
            tags.append(inside[0] if len(set(inside)) == 1 else None)
        pages.append({"words": words, "boxes": boxes, "tags": tags})
    return pages


def registration_documents(archive: Path) -> list[tuple[str, list[dict]]]:
    """(document id, pages) of the sample, read from the verified archive."""
    with zipfile.ZipFile(archive) as z:
        rows = registration_rows(z)
        names = registration_sample(z)
    if missing := [n for n in names if n not in rows]:
        raise ValueError(f"{len(missing)} sampled VRDU registration forms have no annotations")
    return [(doc_id(n), registration_pages(rows[n])) for n in names]
