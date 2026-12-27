"""Real supplier invoices that English parish councils publish, as an external evaluation set (ADR 0011).

Councils put the invoices they pay on their websites: heating engineers, gardeners, printers,
insurers. The files are third-party documents without a licence to pass them on, and some name
sole traders with their bank details. They stay in the git-ignored `data/external/council-invoices/`,
and nothing read from them is committed, only counts.

    pdf/             the files, as downloaded on 2026-12-26
    manifest.json    address, name, size and SHA-256 of each
    selection.json   the invoices used: at most three per supplier, halved by supplier (seed 43)
    gold-<split>.json   the right values, read from the page by a person or by Claude
    ocr/<split>.jsonl   the text, read as production reads an upload (scripts/ocr_external.py)

A second set from seven other councils, a test split only, has the same files in
`data/external/council-second/council-invoices/`.

A third set, a test split only, is in `data/external/council-third/council-invoices/`. Beside it,
`data/external/council-third-others/council-invoices/` holds documents that aren't invoices; its
`kinds.json` says what each one is.

A fourth, a fifth and a sixth set, test splits only, are in `data/external/council-fourth/`,
`council-fifth/` and `council-sixth/`, each with its `council-invoices/`. `council-office/` and
`council-office-others/` hold every paper of ten meeting packs, invoices and other documents.

The seventh is in two parts: `council-seventh-totals/`, and `council-seventh-regular/` with the
invoices of five councils in the order of their meetings, whose `regular.json` has the office, the day
and the printed account of each (`scripts/evaluate_regular_suppliers.py`). `council-seventh-older/` has the
older ones that were left over, and `council-seventh-memory/` those of them that no test had used.

The ninth and the tenth, test splits only, are in `council-ninth/council-invoices/` and
`council-tenth/council-invoices/`: scans of three and of five councils.

**Split.** `development` may be looked at to write rules. `test` holds other suppliers; it was
opened only after the rules were finished, and is used once.

**Gold values.** A field the page doesn't print is left out and not scored. `vendor_name` lists every
name the page gives the supplier (trading name, legal name): each of them counts as right.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

NAME = "council-invoices"
LABEL = "invoice"
SPLITS = ("development", "test")
FIELDS = ("invoice_number", "invoice_date", "due_date", "vendor_name", "total_amount", "currency", "iban")


@dataclass(frozen=True)
class CouncilInvoice:
    name: str
    supplier: str
    fields: Mapping[str, tuple[str, ...]]  # every value that counts as right
    pages: list[dict]  # as the OCR worker stores them; empty if the reading failed
    seconds: float
    error: str | None = None

    @property
    def text(self) -> str:
        return "\n\n".join(p["text"] for p in self.pages)


def _suppliers(root: Path, split: str) -> dict[str, str]:
    if split not in SPLITS:
        raise ValueError(f"unknown split {split!r}")
    chosen = json.loads((root / "selection.json").read_text())["split"]
    if shared := set(chosen["development"]) & set(chosen["test"]):
        raise ValueError(f"suppliers in both splits: {sorted(shared)}")
    return {name: supplier for supplier, names in chosen[split].items() for name in names}


def names(root: Path, split: str) -> list[str]:
    return sorted(_suppliers(root, split))


def pdf(root: Path, name: str) -> bytes:
    """A file, refused if it isn't the one that was downloaded."""
    wanted = {r["file"]: r["sha256"] for r in json.loads((root / "manifest.json").read_text())}
    blob = (root / "pdf" / name).read_bytes()
    if hashlib.sha256(blob).hexdigest() != wanted.get(name):
        raise ValueError(f"{name} isn't the file that was downloaded")
    return blob


def ocr_path(root: Path, split: str) -> Path:
    return root / "ocr" / f"{split}.jsonl"


def load_others(root: Path) -> list[CouncilInvoice]:
    """Documents that aren't invoices: `kinds.json` says what each one is, and `supplier` holds that."""
    kinds = json.loads((root / "kinds.json").read_text())
    _header, *records = map(json.loads, ocr_path(root, "test").read_text().splitlines())
    if set(names(root, "test")) != set(kinds) or {r["doc"] for r in records} != set(kinds):
        raise ValueError("the kinds or the reading don't cover the other documents")
    for r in records:
        if hashlib.sha256(pdf(root, r["doc"])).hexdigest() != r["sha256"]:
            raise ValueError(f"{r['doc']} was read from a different file")
    return [CouncilInvoice(r["doc"], kinds[r["doc"]], {}, r["pages"], r["seconds"], r.get("error"))
            for r in sorted(records, key=lambda r: r["doc"])]


def load(root: Path, split: str) -> tuple[list[CouncilInvoice], dict[str, str]]:
    """The scored invoices of a split, and the reason each of the others is left out."""
    suppliers = _suppliers(root, split)
    gold = json.loads((root / f"gold-{split}.json").read_text())
    _header, *records = map(json.loads, ocr_path(root, split).read_text().splitlines())
    by_name = {r["doc"]: r for r in records}
    if not set(suppliers) == set(gold) == set(by_name):
        raise ValueError(f"the gold values or the reading don't cover the {split} invoices")
    docs, left_out = [], {}
    for name in sorted(suppliers):
        row, record = gold[name], by_name[name]
        if hashlib.sha256(pdf(root, name)).hexdigest() != record["sha256"]:
            raise ValueError(f"{name} was read from a different file")
        if "left_out" in row:
            left_out[name] = row["left_out"]
            continue
        if unknown := set(row) - set(FIELDS):
            raise ValueError(f"{name}: unknown fields {sorted(unknown)}")
        fields = {n: (v,) if isinstance(v, str) else tuple(v) for n, v in row.items()}
        docs.append(CouncilInvoice(name, suppliers[name], fields, record["pages"], record["seconds"],
                                   record.get("error")))
    return docs, left_out
