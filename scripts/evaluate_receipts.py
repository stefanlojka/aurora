"""Count how AURORA reads the totals of SROIE's receipts (docs/evaluation/receipt-totals.md).
Counts only: nothing read from a receipt is printed.

    python scripts/evaluate_receipts.py development
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.datasets import sroie  # noqa: E402
from ml.datasets.cuad import ExternalDocument  # noqa: E402
from ml.datasets.sources import SOURCES  # noqa: E402
from ml.extraction.extractor import EXTRACTOR_VERSION, Extraction, RuleBasedExtractor  # noqa: E402

FIELD_THRESHOLD = 0.475  # of every release since 1.1.0
KINDS = ("right", "right_flagged", "wrong", "wrong_flagged", "missing")
ROUNDING = Decimal("0.05")
MIN_WRONG = 15  # fewer totals wrong without a flag than this give nothing to write rules from


def total(doc: ExternalDocument) -> Extraction:
    found = RuleBasedExtractor().extract(doc.label, doc.pages, doc.page_confidences, doc.page_words,
                                         doc.page_boxes)
    return next(e for e in found if e.name == "total_amount")


def outcome(right: str, e: Extraction) -> str:
    if not e.value:
        return "missing"
    flagged = e.review_hints or e.confidence < FIELD_THRESHOLD
    return ("right" if e.value == right else "wrong") + ("_flagged" if flagged else "")


def count(docs: list[ExternalDocument]) -> dict:
    outcomes, by_shop, rounded = Counter(), defaultdict(Counter), 0
    for d in docs:
        if not (right := d.fields.get("total_amount")):
            continue
        e = total(d)
        kind = outcome(right, e)
        outcomes[kind] += 1
        by_shop[d.group][kind] += 1
        rounded += kind == "wrong" and abs(Decimal(e.value) - Decimal(right)) <= ROUNDING
    shares = [c["wrong"] / c.total() for c in by_shop.values()]
    return {"labelled": outcomes.total(), "outcomes": {k: outcomes[k] for k in KINDS},
            "wrong_by_at_most_0.05": rounded,
            "shops_with_a_wrong_total": sum(bool(c["wrong"]) for c in by_shop.values()),
            "wrong_share_with_every_shop_counting_the_same":
                round(sum(shares) / len(shares), 4) if shares else None}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("split", choices=("development",))
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data" / "external")
    args = parser.parse_args(argv)
    docs, manifest = sroie.load(args.data_dir / "sroie" / SOURCES["sroie"].archive, args.split)
    result = count(docs)
    print(json.dumps({"split": args.split, "extractor": EXTRACTOR_VERSION} | manifest | result
                     | {"enough_to_write_rules": result["outcomes"]["wrong"] >= MIN_WRONG}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
