"""Check that documented evaluation evidence is reproduced by the current code.

    python scripts/check_evaluation.py <package-dir> docs/evaluation/document-classifier-1.1.19.json

Compares every numeric metric in the freshly trained package's evaluation.json with
the documented one. Timing values are skipped (machine dependent); other values must
agree within a small tolerance (floating-point differences across BLAS builds).
Exit code 1 lists the differences: re-export with scripts/export_evaluation.py and
explain the change in docs/evaluation/README.md.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

TOLERANCE = 0.005
SKIP = ("latency", "_ms", "created_at", "environment")


def flatten(value, prefix=""):
    if isinstance(value, dict):
        for k, v in value.items():
            yield from flatten(v, f"{prefix}{k}.")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from flatten(v, f"{prefix}{i}.")
    else:
        yield prefix.rstrip("."), value


def main(package: Path, documented: Path) -> int:
    fresh = dict(flatten(json.loads((package / "evaluation.json").read_text())))
    doc = dict(flatten(json.loads(documented.read_text())["evaluation"]))
    problems = []
    for key in sorted(set(fresh) | set(doc)):
        if any(s in key for s in SKIP):
            continue
        a, b = doc.get(key), fresh.get(key)
        if isinstance(a, int | float) and isinstance(b, int | float) and not isinstance(a, bool):
            if abs(a - b) > TOLERANCE:
                problems.append(f"{key}: documented {a}, measured {b}")
        elif a != b:
            problems.append(f"{key}: documented {a!r}, measured {b!r}")
    for p in problems:
        print(p)
    print(f"{len(problems)} difference(s) against {documented}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1]), Path(sys.argv[2])))
