"""Count the third-party test documents that a model's receipt check calls a receipt.

    python scripts/evaluate_receipt_check.py artifacts/models/document-classifier/1.8.0

None of them is one. The limit, 1% of each source, was fixed before the first run
(docs/architecture/receipts.md). Every run is a use of these test splits and is recorded there:
nothing may be tuned on the result (ADR 0011). Writes counts only.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import joblib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.datasets import vrdu  # noqa: E402
from ml.datasets.combined import LETTERS, TEST_SOURCES, load_test_split  # noqa: E402
from ml.datasets.sources import SOURCES  # noqa: E402

LIMIT = 0.01
VRDU = "vrdu"
# Not the letters: their test split was declared used up (docs/evaluation/external-letters.md).
MEASURED = (*(s for s in TEST_SOURCES if s != LETTERS), VRDU)


def load(name: str, data_dir: Path) -> list:
    if name == VRDU:
        return vrdu.load(data_dir / VRDU / SOURCES[VRDU].archive, ("test",)).test
    return load_test_split(name, data_dir)


def count(model, docs: list) -> dict:
    scores = model.receipt_scores([d.text for d in docs])
    called = int((scores >= model.cutoff).sum())
    return {"documents": len(docs), "called_receipt": called,
            "highest_score": round(float(scores.max()), 4), "passed": called <= LIMIT * len(docs)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("package", type=Path)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data" / "external")
    parser.add_argument("--out", type=Path, default=ROOT / "docs" / "evaluation" / "receipt-check.json")
    args = parser.parse_args(argv)
    if args.out.exists():
        parser.error(f"{args.out} exists: these test splits are measured once")
    splits = {name: load(name, args.data_dir) for name in MEASURED}  # all readable before one is counted
    model = joblib.load(args.package / "model.joblib")
    meta = json.loads((args.package / "metadata.json").read_text())
    result = {"model": meta["version"], "dataset": meta["dataset_version"], "cutoff": model.cutoff,
              "limit": LIMIT, "sources": {name: count(model, docs) for name, docs in splits.items()}}
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    return 0 if all(x["passed"] for x in result["sources"].values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
