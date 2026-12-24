"""Count how AURORA reads made-up Swedish receipts (docs/architecture/swedish-receipts.md).

    python scripts/evaluate_swedish_receipts.py development  # receipts to write rules on
    python scripts/evaluate_swedish_receipts.py opened       # another author's: the first check, used up
    python scripts/evaluate_swedish_receipts.py check        # a third author's, once: writes the result

Each receipt is drawn in a fixed-width font, damaged like a scan and read by the OCR, as an upload would
be. `check` prints counts only.
"""

from __future__ import annotations

import argparse
import importlib
import json
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.evaluation import ocr_eval  # noqa: E402
from ml.extraction.extractor import EXTRACTOR_VERSION, RuleBasedExtractor  # noqa: E402
from ml.preprocessing import ocr  # noqa: E402
from scripts.evaluate_receipt_fields import FIELD_THRESHOLD, KINDS  # noqa: E402

MODULES = {"development": "swedish_receipts", "opened": "swedish_receipts_check",
           "check": "swedish_receipts_check_2"}
FIELDS = ("vendor_name", "receipt_date", "total_amount", "currency")
# The scan quality of a layout's receipts in turn: 20% clean, 40% good, 20% fair, 20% poor.
QUALITIES = ("clean", "good", "fair", "good", "poor")
BEFORE = "e732808"  # the rules before the Swedish ones, 1.26.0
SECOND_LANGUAGE = "swe"  # as AURORA_OCR_SECOND_LANGUAGE; the checks of rules-1.27.0 had no second reading
FONT = Path("/System/Library/Fonts/Menlo.ttc")
CACHE = ROOT / "data" / "cache" / "swedish-receipts"
RESULT = ROOT / "docs" / "evaluation" / "swedish-receipts-2.json"  # the first check: swedish-receipts.json


@dataclass(frozen=True)
class Page:
    text: str
    confidence: float | None
    words: list
    boxes: list
    second: list | None = None  # the words of the Swedish-only reading, with their places


def _read(job: tuple[str, str, str, str, int]) -> Page:
    name, text, quality, font, seed = job
    preset = next(d for d in ocr_eval.PRESETS if d.name == quality)
    image = ocr_eval.render_page(text, preset, ocr_eval.load_font(Path(font)), seed=seed, key=name)
    r = ocr.read_image(image, second_language=SECOND_LANGUAGE)
    return Page(r.text, r.confidence, [(t.start, t.end, t.confidence) for t in r.tokens],
                [(t.start, t.end, t.bbox) for t in r.tokens],
                None if r.second is None or r.second.error else [(t.text, t.bbox) for t in r.second.tokens])


def read_pages(module, font: Path, workers: int) -> tuple[list, list[Page], str]:
    """The receipts, what the OCR read of them, and their fingerprint. The readings are kept."""
    receipts = module.generate()
    mark = module.fingerprint(receipts)
    kept = CACHE / f"{mark[:16]}-twice.json"
    if kept.exists():
        return receipts, [Page(**page) for page in json.loads(kept.read_text())], mark
    jobs = [(r.name, r.text, QUALITIES[i % len(QUALITIES)], str(font), module.SEED)
            for i, r in enumerate(receipts)]
    with ProcessPoolExecutor(workers) as pool:
        pages = list(pool.map(_read, jobs, chunksize=4))
    CACHE.mkdir(parents=True, exist_ok=True)
    kept.write_text(json.dumps([asdict(p) for p in pages]))
    return receipts, pages, mark


def _plain(name: str, value: str) -> str:
    return " ".join(value.casefold().split()) if name == "vendor_name" else value


def outcome(name: str, gold: str, e) -> str:
    """Any hint counts as a flag."""
    if e is None or not e.value:
        return "missing"
    flagged = e.review_hints or e.confidence < FIELD_THRESHOLD
    right = _plain(name, e.value) == _plain(name, gold)
    return ("right" if right else "wrong") + ("_flagged" if flagged else "")


def judge(receipts: list, pages: list[Page], extractor) -> list[dict[str, str]]:
    out = []
    for r, page in zip(receipts, pages, strict=True):
        read = {e.name: e for e in extractor.extract(
            "receipt", [page.text], [page.confidence], [page.words], [page.boxes], [page.second])}
        out.append({name: outcome(name, r.fields[name], read.get(name)) for name in FIELDS})
    return out


def count(judged: list[dict[str, str]]) -> dict[str, dict[str, int]]:
    kinds = {name: Counter(row[name] for row in judged) for name in FIELDS}
    return {name: {k: kinds[name][k] for k in KINDS} for name in FIELDS}


def limits(counts: dict[str, dict[str, int]]) -> dict[str, bool]:
    """The plan's, fixed before a rule was written."""
    def share(name: str, *kinds: str) -> Decimal:
        return Decimal(sum(counts[name][k] for k in kinds)) / max(sum(counts[name].values()), 1)

    return {"total_right_at_least_80%": share("total_amount", "right", "right_flagged") >= Decimal("0.80"),
            "total_wrong_without_a_flag_at_most_2%": share("total_amount", "wrong") <= Decimal("0.02"),
            "date_right_at_least_90%": share("receipt_date", "right", "right_flagged") >= Decimal("0.90"),
            "date_wrong_without_a_flag_at_most_2%": share("receipt_date", "wrong") <= Decimal("0.02"),
            "shop_never_wrong_without_a_flag": not counts["vendor_name"]["wrong"],
            "currency_never_wrong_without_a_flag": not counts["currency"]["wrong"]}


def rules_at(commit: str, folder: str):
    """The extractor as committed, under another package name so that both can be loaded."""
    archive = subprocess.run(["git", "archive", commit, "ml/extraction"], cwd=ROOT,  # noqa: S603, S607
                             check=True, capture_output=True).stdout
    subprocess.run(["tar", "-x", "-C", folder], input=archive, check=True)  # noqa: S603, S607
    package = Path(folder) / "ml" / "extraction"
    for source in package.rglob("*.py"):
        source.write_text(source.read_text().replace("ml.extraction", "rules_before"))
    package.rename(Path(folder) / "rules_before")
    sys.path.insert(0, folder)
    return importlib.import_module("rules_before.extractor")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("split", choices=tuple(MODULES))
    parser.add_argument("--font", type=Path, default=FONT)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--before", default=BEFORE, help="the commit whose rules to compare with")
    args = parser.parse_args(argv)
    if args.split == "check" and RESULT.exists():
        parser.error(f"the check is counted once, and {RESULT.name} has the result")
    module = importlib.import_module(f"ml.datasets.{MODULES[args.split]}")
    receipts, pages, mark = read_pages(module, args.font, args.workers)
    judged = judge(receipts, pages, RuleBasedExtractor())
    by_layout = defaultdict(list)
    for r, row in zip(receipts, judged, strict=True):
        by_layout[r.layout].append(row)
    counts = count(judged)
    with tempfile.TemporaryDirectory() as folder:
        old = rules_at(args.before, folder)
        before = count(judge(receipts, pages, old.RuleBasedExtractor()))
    report = {"split": args.split, "receipts": len(receipts), "fingerprint": mark,
              "extractor": EXTRACTOR_VERSION, "ocr": ocr.tesseract_version(),
              "font": ocr_eval.font_fingerprint(ocr_eval.load_font(args.font), args.font),
              "fields": counts, "limits": limits(counts),
              "before": {"extractor": old.EXTRACTOR_VERSION, "fields": before},
              "total_by_layout": {k: count(rows)["total_amount"] for k, rows in by_layout.items()}}
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.split == "check":
        RESULT.write_text(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
