"""Copy a trained model package's evaluation evidence into docs/evaluation.

    python scripts/export_evaluation.py artifacts/models/document-classifier/1.1.12

Writes <name>-<version>.md (human-readable report) and <name>-<version>.json
(metadata + full evaluation) so the documented numbers are exactly the measured ones.
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path, help="model package directory")
    parser.add_argument("--out", type=Path, default=Path("docs/evaluation"))
    args = parser.parse_args()

    metadata = json.loads((args.package / "metadata.json").read_text())
    evaluation = json.loads((args.package / "evaluation.json").read_text())
    stem = f"{metadata['name']}-{metadata['version']}"
    args.out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(args.package / "evaluation_report.md", args.out / f"{stem}.md")
    (args.out / f"{stem}.json").write_text(
        json.dumps({"metadata": metadata, "evaluation": evaluation}, indent=2, sort_keys=False) + "\n"
    )
    print(f"exported {stem} (quality gates passed: {metadata['quality_gates']['passed']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
