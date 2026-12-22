"""Count how AURORA reads the totals of SROIE's receipts (docs/evaluation/receipt-totals.md).
Counts only: nothing read from a receipt is printed.

    python scripts/evaluate_receipts.py development   # the half on which rules are written
    python scripts/evaluate_receipts.py others        # do the new rules harm other invoices?
    python scripts/evaluate_receipts.py check         # the other half, once: writes receipt-totals.json
    python scripts/evaluate_receipts.py opened        # a part of that half, for the second attempt
    python scripts/evaluate_receipts.py rehearsal     # the other part, once: writes receipt-rehearsal.json
"""

from __future__ import annotations

import argparse
import importlib
import io
import json
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.datasets import fatura, sroie, vrdu  # noqa: E402
from ml.datasets.build import build  # noqa: E402
from ml.datasets.cuad import ExternalDocument  # noqa: E402
from ml.datasets.sources import SOURCES  # noqa: E402
from ml.extraction.extractor import EXTRACTOR_VERSION, Extraction, RuleBasedExtractor  # noqa: E402

FIELD_THRESHOLD = 0.475  # of every release since 1.1.0
KINDS = ("right", "right_flagged", "wrong", "wrong_flagged", "missing")
ROUNDING = Decimal("0.05")
MIN_WRONG = 15  # fewer totals wrong without a flag than this give nothing to write rules from
BEFORE, BEFORE_COMMIT = "rules-1.22.0", "a376342"  # the rules that new ones are compared with
RESULTS = ROOT / "docs" / "evaluation"
# Measured once each: the result, and the highest share of totals wrong without a flag.
ONCE = {"check": ("receipt-totals.json", Decimal("0.05")),
        "rehearsal": ("receipt-rehearsal.json", Decimal("0.04"))}
Item = tuple[set[str], tuple]  # the right totals, and what the extractor is given


def rules_before() -> RuleBasedExtractor:
    """The released rules from git, under another package name beside the current ones."""
    git = subprocess.run(  # noqa: S603 - a fixed commit and path of this repository
        ["git", "archive", BEFORE_COMMIT, "ml/extraction"], cwd=ROOT, check=True,  # noqa: S607
        capture_output=True).stdout
    where = Path(tempfile.mkdtemp())
    with tarfile.open(fileobj=io.BytesIO(git)) as tar:
        tar.extractall(where, filter="data")
    (where / "ml" / "extraction").rename(where / "rules_before")
    for path in (where / "rules_before").glob("*.py"):
        path.write_text(path.read_text().replace("ml.extraction", "rules_before"))
    sys.path.insert(0, str(where))
    module = importlib.import_module("rules_before.extractor")
    if module.EXTRACTOR_VERSION != BEFORE:
        raise ValueError(f"commit {BEFORE_COMMIT} has {module.EXTRACTOR_VERSION}, not {BEFORE}")
    return module.RuleBasedExtractor()


def total(extractor, taken: tuple) -> Extraction:
    return next(e for e in extractor.extract("invoice", *taken) if e.name == "total_amount")


def taken(doc: ExternalDocument) -> tuple:
    return doc.pages, doc.page_confidences, doc.page_words, doc.page_boxes


def outcome(right: set[str], e: Extraction) -> str:
    if not e.value:
        return "missing"
    flagged = e.review_hints or e.confidence < FIELD_THRESHOLD
    return ("right" if e.value in right else "wrong") + ("_flagged" if flagged else "")


def count(docs: list[ExternalDocument], extractor=None) -> dict:
    extractor = extractor or RuleBasedExtractor()
    outcomes, by_shop, rounded = Counter(), defaultdict(Counter), 0
    for d in docs:
        if not (right := d.fields.get("total_amount")):
            continue
        e = total(extractor, taken(d))
        kind = outcome({right}, e)
        outcomes[kind] += 1
        by_shop[d.group][kind] += 1
        rounded += kind == "wrong" and abs(Decimal(e.value) - Decimal(right)) <= ROUNDING
    shares = [c["wrong"] / c.total() for c in by_shop.values()]
    return {"labelled": outcomes.total(), "outcomes": {k: outcomes[k] for k in KINDS},
            "wrong_by_at_most_0.05": rounded,
            "shops_with_a_wrong_total": sum(bool(c["wrong"]) for c in by_shop.values()),
            "wrong_share_with_every_shop_counting_the_same":
                round(sum(shares) / len(shares), 4) if shares else None}


def _after_commission(gross: str) -> str:
    """A station's invoice asks for the gross less the agencies' usual 15%; VRDU labels the gross."""
    return str((Decimal(gross) * Decimal("0.85")).quantize(Decimal("0.01"), ROUND_HALF_UP))


def other_items(name: str, data: Path) -> list[Item]:
    """Invoices that aren't receipts: development data only, no test documents."""
    if name == "synthetic":
        made = build()
        return [({d.fields["total_amount"]}, (d.pages,)) for d in [*made.train, *made.validation]
                if d.label == "invoice" and d.fields.get("total_amount")]
    archive = data / name / SOURCES[name].archive
    if name == "fatura":
        return [({d.fields["total_amount"]}, taken(d)) for d in fatura.load(archive, ("train",)).train
                if "total_amount" in d.fields]
    with zipfile.ZipFile(archive) as z:
        gross = {vrdu.doc_id(n): {v for m in vrdu.labels(r["annotations"]).get("gross_amount", [])
                                  if (v := vrdu.gold_amount(m))} for n, r in vrdu._rows(z).items()}
    split = vrdu.load(archive, ("train",))
    return [(gross[d.doc_id] | {_after_commission(v) for v in gross[d.doc_id]}, taken(d))
            for d in [*split.train, *split.validation] if d.label == "invoice" and gross[d.doc_id]]


def _right(counts: dict) -> int:
    return counts["right"] + counts["right_flagged"]


def compare_others(job: tuple[str, Path]) -> tuple[str, dict]:
    name, data = job
    items, result = other_items(name, data), {}
    for when, extractor in (("before", rules_before()), ("after", RuleBasedExtractor())):
        kinds = Counter(outcome(right, total(extractor, t)) for right, t in items)
        result[when] = {k: kinds[k] for k in KINDS}
    before, after = result["before"], result["after"]
    result["no_harm"] = (after["wrong"] <= before["wrong"]
                         and _right(after) >= Decimal("0.99") * _right(before))
    return name, result


def compare(docs: list[ExternalDocument], share: Decimal) -> dict:
    """The plan's limits, fixed before a rule was written."""
    old, new = rules_before(), RuleBasedExtractor()
    before, after = count(docs, old), count(docs, new)
    kept = Counter()
    for d in docs:
        if (right := d.fields.get("total_amount")) and outcome({right}, total(old, taken(d))) == "right":
            kept[outcome({right}, total(new, taken(d)))] += 1
    b, a, clean = before["outcomes"], after["outcomes"], kept.total()
    harmed = kept["right_flagged"] + kept["wrong_flagged"] + kept["missing"]
    return {"before": before, "after": after, "right_without_a_flag_before": {k: kept[k] for k in KINDS},
            "limits": {
                "wrong_without_a_flag_at_most_a_third": a["wrong"] * 3 <= b["wrong"],
                f"wrong_without_a_flag_at_most_{share:.0%}": a["wrong"] <= share * after["labelled"],
                "at_least_as_many_right": _right(a) >= _right(b),
                "at_most_10_percent_newly_flagged_or_missing": harmed * 10 <= clean}}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("split", choices=("development", "others", "opened", *ONCE))
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data" / "external")
    args = parser.parse_args(argv)
    if args.split == "others":
        with ProcessPoolExecutor(3) as pool:
            jobs = [(n, args.data_dir) for n in ("synthetic", "fatura", "vrdu")]
            print(json.dumps(dict(pool.map(compare_others, jobs)), indent=2))
        return 0
    if args.split in ONCE and (RESULTS / ONCE[args.split][0]).exists():
        parser.error(f"{args.split} is measured once, and {ONCE[args.split][0]} has the result")
    docs, manifest = sroie.load(args.data_dir / "sroie" / SOURCES["sroie"].archive, args.split)
    if args.split in ONCE:
        name, share = ONCE[args.split]
        result = {"split": args.split, "rules": [BEFORE, EXTRACTOR_VERSION]} | manifest | compare(docs, share)
        (RESULTS / name).write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps(result, indent=2))
        return 0
    result = count(docs)
    print(json.dumps({"split": args.split, "extractor": EXTRACTOR_VERSION} | manifest | result
                     | {"enough_to_write_rules": result["outcomes"]["wrong"] >= MIN_WRONG}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
