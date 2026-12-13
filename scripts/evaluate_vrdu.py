"""Measure packaged models on VRDU's ad-buy forms, as pre-registered (ADR 0011, slice 5).

    make fetch-data external-vrdu-ocr
    python scripts/evaluate_vrdu.py --split train --out-dir <dir>   # development documents
    python scripts/evaluate_vrdu.py                                 # the test split

The test split was used twice, and each use has its own report: `external-vrdu` (1.1.3 and
1.2.1) and `external-vrdu-1.1.4`, the default, with the contract rules written because of the
first. Every model is measured with the extractor it was released with. An extractor the code no
longer contains is read from this repository's git history.
"""

from __future__ import annotations

import argparse
import importlib
import json
import subprocess
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path

import joblib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.datasets import vrdu  # noqa: E402
from ml.datasets.sources import SOURCES  # noqa: E402
from ml.evaluation import vrdu_eval  # noqa: E402
from ml.extraction.extractor import EXTRACTOR_VERSION, RuleBasedExtractor  # noqa: E402

# Report -> (which use of the test split it is, the models measured in it)
USES = {"external-vrdu": (1, ("1.1.3", "1.2.1")), "external-vrdu-1.1.4": (2, ("1.1.4",))}
MODEL_ROOT = ROOT / "artifacts" / "models" / "document-classifier"
REPORTS = ROOT / "docs" / "evaluation"
# The last commit with each earlier extractor that a measured model was released with.
EXTRACTOR_COMMITS = {"rules-1.3.0": "1ffe387", "rules-1.5.0": "24c576a",
                     "rules-1.6.0": "7e35a43", "rules-1.7.0": "94fdf05"}
DESCRIPTIONS = {"test": "the test documents of VRDU's unseen-layout split",
                "train": "VRDU's training documents, on which rules are developed",
                "validation": "VRDU's validation documents, the check for rules"}


def released_extractor(version: str):
    """The rule-based extractor with this version: the current one, or one from git."""
    if version == EXTRACTOR_VERSION:
        return RuleBasedExtractor()
    commit = EXTRACTOR_COMMITS[version]
    package = "aurora_" + version.replace("-", "_").replace(".", "_")
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / package).mkdir()
        def git(*args: str) -> str:
            return subprocess.run(  # noqa: S603 - a fixed commit and paths of this repository
                ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout  # noqa: S607

        # All its modules: rules-1.6.0 added positions.py.
        for path in git("ls-tree", "--name-only", commit, "ml/extraction/").split():
            if path.endswith(".py"):
                source = git("show", f"{commit}:{path}")
                (Path(tmp) / package / Path(path).name).write_text(
                    source.replace("ml.extraction", package))
        sys.path.insert(0, tmp)
        try:
            extractor = importlib.import_module(f"{package}.extractor")
        finally:
            sys.path.remove(tmp)
    if version != extractor.EXTRACTOR_VERSION:
        raise ValueError(f"commit {commit} has {extractor.EXTRACTOR_VERSION}, not {version}")
    return extractor.RuleBasedExtractor()


def measure(version: str, docs, rules: str | None = None, use: int = 1) -> dict:
    path = MODEL_ROOT / version
    meta = json.loads((path / "metadata.json").read_text())
    rules = rules or meta["extractor_version"]
    extractor = released_extractor(rules)
    thresholds = {k: meta["thresholds"][k] for k in ("classification", "field")}
    results = vrdu_eval.evaluate(docs, joblib.load(path / "model.joblib"), extractor, thresholds)
    return {"model": {"version": version, "extractor_version": rules,
                      "training_sources": meta.get("training_sources", ["synthetic"]),
                      "thresholds": thresholds},
            "results": results,
            "verdict": (vrdu_eval.second_verdict if use == 2 else vrdu_eval.verdict)(results)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--split", choices=("test", "train", "validation"), default="test")
    parser.add_argument("--report", choices=sorted(USES), default="external-vrdu-1.1.4")
    parser.add_argument("--rules", help="development only: use this extractor version instead "
                                        f"of each model's own, for example {EXTRACTOR_VERSION}")
    parser.add_argument("--out-dir", type=Path, default=REPORTS)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data" / "external")
    args = parser.parse_args(argv)
    if args.split == "test" and args.rules:
        print("the test split is measured with released rules only", file=sys.stderr)
        return 2
    if args.split != "test" and args.out_dir.resolve() == REPORTS:
        print("development results don't go to docs/evaluation: pass --out-dir", file=sys.stderr)
        return 2
    use, models = USES[args.report]
    archive = args.data_dir / "vrdu" / SOURCES["vrdu"].archive
    missing = [str(p) for p in (archive, *(MODEL_ROOT / v / "model.joblib" for v in models))
               if not p.exists()]
    if missing:
        print(f"missing: {', '.join(missing)} (make fetch-data, train, fetch-model)",
              file=sys.stderr)
        return 2
    split = vrdu.load(archive, ("test",) if args.split == "test" else ("train",))
    docs = getattr(split, args.split)
    report = {"source": asdict(SOURCES["vrdu"]),
              "split": {"name": args.split, "description": DESCRIPTIONS[args.split],
                        "manifest": split.manifest},
              "models": [measure(v, docs, args.rules, use) for v in models]}
    if use != 1:
        report["use"] = use
    args.out_dir.mkdir(parents=True, exist_ok=True)
    # Not with_suffix: the version's last number would be taken for one.
    out = args.out_dir / args.report
    Path(f"{out}.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    Path(f"{out}.md").write_text(vrdu_eval.render(report))
    print(f"wrote {out}.json and {out}.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
