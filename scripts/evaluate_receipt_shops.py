"""Count how a receipt's shop changes when it is compared with the shops approved before it
(docs/architecture/receipt-shop-names.md). Counts only: nothing read from a receipt is printed.

    python scripts/evaluate_receipt_shops.py opened      # the 530 receipts that have been read
    python scripts/evaluate_receipt_shops.py rehearsal   # the other 96, once: writes receipt-shops.json

The receipts arrive in 20 random orders. Each is approved with its labelled name before the next one.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import zipfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from app.workflows import known_shops  # noqa: E402
from ml.datasets import sroie  # noqa: E402
from ml.datasets.sources import SOURCES  # noqa: E402
from ml.extraction.extractor import EXTRACTOR_VERSION, RuleBasedExtractor  # noqa: E402
from scripts.evaluate_receipt_fields import FIELD_THRESHOLD, KINDS  # noqa: E402

ORDERS = 20
PARTS = {"opened": ("development", "opened"), "rehearsal": ("rehearsal",)}
RESULT = ROOT / "docs" / "evaluation" / "receipt-shops.json"


@dataclass(frozen=True)
class Receipt:
    group: str  # the receipts of one shop, however its name is written
    name: str  # as labelled
    page: str
    read: str | None
    flagged: bool


def kind(r: Receipt, name: str | None, flagged: bool) -> str:
    if not name:
        return "missing"
    right = sroie.shop_text(name) == sroie.shop_text(r.name)
    return ("right" if right else "wrong") + ("_flagged" if flagged else "")


def compare(r: Receipt, approved: list[str]) -> str | None:
    """The approved name the reviewer would see instead of the one that was read."""
    if r.read and not r.flagged:
        return None
    found = known_shops.find(r.page, approved[:known_shops.MOST_NAMES], r.read)
    return found.name if found else None


def in_order(receipts: list[Receipt], seed: int) -> Counter:
    counts: Counter = Counter()
    approved: list[str] = []
    for r in random.Random(seed).sample(receipts, len(receipts)):
        before = kind(r, r.read, r.flagged)
        name = compare(r, approved)
        after = kind(r, name, True) if name else before
        counts[after] += 1
        if name:
            counts["changed_to_a_wrong_name"] += after == "wrong_flagged"
            counts["of_these_right_before"] += after == "wrong_flagged" and before == "right_flagged"
            counts["corrected"] += after == "right_flagged" and before != "right_flagged"
        counts["name_approved_before"] += r.name in approved
        if r.name in approved:
            approved.remove(r.name)
        approved.insert(0, r.name)
    return counts


def shop_unknown(receipts: list[Receipt], one: Receipt) -> bool:
    """Whether the name changes when no receipt of the same shop was approved."""
    return compare(one, sorted({r.name for r in receipts if r.group != one.group})) is not None


def limits(split: str, today: dict, mean: dict, unknown_changed: int) -> dict[str, bool]:
    """The plan's, fixed before the code was written."""
    corrected, harmed = mean["corrected"], mean["changed_to_a_wrong_name"]
    same = {"wrong_without_a_flag_no_more_than_today": mean["wrong"] <= today["wrong"]}
    if split == "opened":
        return same | {"corrected_at_least_70": corrected >= 70,
                       "changed_to_a_wrong_name_at_most_6": harmed <= 6,
                       "shop_unknown_none_changed": unknown_changed == 0}
    return same | {"corrected_at_least_3": corrected >= 3,
                   "corrected_at_least_three_times_the_changed_to_a_wrong_name": corrected >= 3 * harmed,
                   "changed_to_a_wrong_name_at_most_2": harmed <= 2}


def load(archive: Path, split: str) -> list[Receipt]:
    with zipfile.ZipFile(archive) as z:
        gold = {n[:-4]: sroie.receipt_fields(row) for n, row in sroie.labels(z).items()}
    extractor, receipts = RuleBasedExtractor(), []
    for part in PARTS[split]:
        for d in sroie.load(archive, part)[0]:
            if name := gold[d.doc_id].get("vendor_name"):
                e = next(e for e in extractor.extract("receipt", d.pages, d.page_confidences, d.page_words,
                                                      d.page_boxes) if e.name == "vendor_name")
                flagged = bool(e.value and (e.review_hints or e.confidence < FIELD_THRESHOLD))
                receipts.append(Receipt(d.group, name, d.pages[0], e.value, flagged))
    return receipts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("split", choices=PARTS)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data" / "external")
    args = parser.parse_args(argv)
    if args.split == "rehearsal" and RESULT.exists():
        parser.error(f"rehearsal is measured once, and {RESULT.name} has the result")
    receipts = load(args.data_dir / "sroie" / SOURCES["sroie"].archive, args.split)
    with ProcessPoolExecutor(4) as pool:
        total = sum(pool.map(in_order, [receipts] * ORDERS, range(ORDERS)), Counter())
        unknown = sum(pool.map(shop_unknown, [receipts] * len(receipts), receipts, chunksize=20))
    today = Counter(kind(r, r.read, r.flagged) for r in receipts)
    names = (*KINDS, "corrected", "changed_to_a_wrong_name", "of_these_right_before", "name_approved_before")
    mean = {name: total[name] / ORDERS for name in names}
    text = json.dumps({
        "split": args.split, "extractor": EXTRACTOR_VERSION, "receipts": len(receipts),
        "shops": len({r.group for r in receipts}), "orders": ORDERS,
        "today": {k: today[k] for k in KINDS}, "mean_of_the_orders": mean,
        "changed_with_the_shop_unknown": unknown, "limits": limits(args.split, today, mean, unknown),
    }, indent=2)
    if args.split == "rehearsal":
        RESULT.write_text(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
