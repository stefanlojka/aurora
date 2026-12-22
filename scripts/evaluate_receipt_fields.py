"""Count how AURORA reads a receipt's shop, date and total, given that it is one
(docs/architecture/receipts.md, step 2). Counts only: nothing read from a receipt is printed.

    python scripts/evaluate_receipt_fields.py development   # receipts to write rules on
    python scripts/evaluate_receipt_fields.py opened        # more of them
    python scripts/evaluate_receipt_fields.py rehearsal     # the others, once: writes receipt-fields.json
"""

from __future__ import annotations

import argparse
import json
import sys
import zipfile
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.datasets import sroie  # noqa: E402
from ml.datasets.sources import SOURCES  # noqa: E402
from ml.extraction.extractor import EXTRACTOR_VERSION, Extraction, RuleBasedExtractor  # noqa: E402

FIELD_THRESHOLD = 0.475  # of every release since 1.1.0
KINDS = ("right", "right_flagged", "wrong", "wrong_flagged", "missing")
FIELDS = ("vendor_name", "receipt_date", "total_amount")  # the currency isn't labelled
RESULT = ROOT / "docs" / "evaluation" / "receipt-fields.json"


def outcome(name: str, gold: str, e: Extraction | None) -> str:
    """Any hint counts as a flag."""
    if e is None or not e.value:
        return "missing"
    right = (sroie.shop_text(e.value) == sroie.shop_text(gold) if name == "vendor_name"
             else e.value == gold)
    flagged = e.review_hints or e.confidence < FIELD_THRESHOLD
    return ("right" if right else "wrong") + ("_flagged" if flagged else "")


def count(rows: list[tuple[str, dict[str, str], tuple]], extractor=None) -> dict:
    """`rows`: a receipt's shop, its labelled fields, and what the extractor is given."""
    extractor = extractor or RuleBasedExtractor()
    kinds, by_shop = defaultdict(Counter), defaultdict(lambda: defaultdict(Counter))
    for shop, gold, taken in rows:
        read = {e.name: e for e in extractor.extract("receipt", *taken)}
        for name in FIELDS:
            if name in gold:
                kind = outcome(name, gold[name], read.get(name))
                kinds[name][kind] += 1
                by_shop[name][shop][kind] += 1
    return {name: {"labelled": kinds[name].total(), "outcomes": {k: kinds[name][k] for k in KINDS},
                   "shops_with_a_wrong_value": sum(bool(c["wrong"]) for c in by_shop[name].values())}
            for name in FIELDS}


def limits(counts: dict) -> dict[str, bool]:
    """The plan's, fixed before a rule was written."""
    def share(name: str, *kinds: str) -> Decimal:
        c = counts[name]
        return Decimal(sum(c["outcomes"][k] for k in kinds)) / max(c["labelled"], 1)

    return {"total_right_at_least_60%": share("total_amount", "right", "right_flagged") >= Decimal("0.60"),
            "total_right_without_a_flag_at_least_45%": share("total_amount", "right") >= Decimal("0.45"),
            "total_wrong_without_a_flag_at_most_6%": share("total_amount", "wrong") <= Decimal("0.06"),
            "date_wrong_without_a_flag_at_most_10%": share("receipt_date", "wrong") <= Decimal("0.10"),
            "shop_wrong_without_a_flag_at_most_10%": share("vendor_name", "wrong") <= Decimal("0.10")}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("split", choices=("development", "opened", "rehearsal"))
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data" / "external")
    args = parser.parse_args(argv)
    if args.split == "rehearsal" and RESULT.exists():
        parser.error(f"rehearsal is measured once, and {RESULT.name} has the result")
    archive = args.data_dir / "sroie" / SOURCES["sroie"].archive
    docs, manifest = sroie.load(archive, args.split)
    with zipfile.ZipFile(archive) as z:
        gold = {n[:-4]: sroie.receipt_fields(row) for n, row in sroie.labels(z).items()}
    counts = count([(d.group, gold[d.doc_id], (d.pages, d.page_confidences, d.page_words, d.page_boxes))
                    for d in docs])
    text = json.dumps({"split": args.split, "extractor": EXTRACTOR_VERSION} | manifest
                      | {"fields": counts, "limits": limits(counts)}, indent=2)
    if args.split == "rehearsal":
        RESULT.write_text(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
