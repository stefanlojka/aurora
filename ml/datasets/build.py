"""Build a versioned dataset (train / validation / test) with a content manifest.

Dataset version = generator version + seed + sizes + content hash, so the exact
data used for any model can be regenerated and verified bit-for-bit.

    python -m ml.datasets.build --out data/datasets
"""

from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from ml.datasets.synthetic import LABELS, TEMPLATE_SETS, SyntheticDocument, generate_corpus

MIN_FEEDBACK_TEXT_CHARS = 50
FEEDBACK_TEMPLATE = "feedback"  # marks an approved document among the generated ones


@dataclass
class Dataset:
    version: str
    train: list[SyntheticDocument]
    validation: list[SyntheticDocument]
    test: list[SyntheticDocument]
    manifest: dict


def _digest(docs: list[SyntheticDocument]) -> str:
    h = hashlib.sha256()
    for d in docs:
        h.update(json.dumps(d.to_dict(), sort_keys=True).encode())
    return h.hexdigest()


def _text_hash(text: str) -> str:
    return hashlib.sha256(" ".join(text.split()).lower().encode()).hexdigest()


def load_feedback(path: Path, exclude_hashes: set[str],
                  validation_hashes: frozenset[str] | set[str] = frozenset(),
                  ) -> tuple[list[SyntheticDocument], dict]:
    """Quality-check reviewed examples exported by `app.cli export-feedback`."""
    accepted, report = [], {"read": 0, "accepted": 0, "rejected": {}}

    def reject(reason: str) -> None:
        report["rejected"][reason] = report["rejected"].get(reason, 0) + 1

    seen: set[str] = set()
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        report["read"] += 1
        ex = json.loads(line)
        text = "\n\n".join(ex.get("pages", []))
        th = _text_hash(text)
        if ex.get("label") not in LABELS:
            reject("unknown_label")
        elif len(text.strip()) < MIN_FEEDBACK_TEXT_CHARS:
            reject("too_little_text")
        elif th in exclude_hashes:
            reject("overlaps_test_set")  # prevents leakage into evaluation
        elif th in validation_hashes:
            reject("overlaps_validation_set")  # the threshold is selected on it
        elif th in seen:
            reject("duplicate")
        else:
            seen.add(th)
            accepted.append(
                SyntheticDocument(
                    doc_id=f"fb-{ex['document_id'][:8]}", label=ex["label"],
                    template=FEEDBACK_TEMPLATE,
                    pages=ex["pages"], fields=ex.get("fields", {}), tags=["feedback"],
                )
            )
    report["accepted"] = len(accepted)
    return accepted, report


def build(seed: int = 42, n_train: int = 1800, n_val: int = 600, n_test: int = 800,
          feedback: Path | None = None, template_set: str = "v2") -> Dataset:
    generator_version = TEMPLATE_SETS[template_set]
    train = generate_corpus(n_train, seed, allow_holdout=False, id_offset=0,
                            template_set=template_set)
    validation = generate_corpus(n_val, seed + 1, allow_holdout=False, id_offset=100_000,
                                 template_set=template_set)
    test = generate_corpus(n_test, seed + 2, allow_holdout=True, id_offset=200_000,
                           template_set=template_set)

    test_hashes = {_text_hash(d.text) for d in test}
    overlap = sum(1 for d in train + validation if _text_hash(d.text) in test_hashes)
    if overlap:
        raise ValueError(f"{overlap} documents overlap between train/validation and test")

    feedback_report = None
    if feedback:
        extra, feedback_report = load_feedback(feedback, test_hashes,
                                               {_text_hash(d.text) for d in validation})
        train = train + extra

    content = _digest(train) + _digest(validation) + _digest(test)
    short = hashlib.sha256(content.encode()).hexdigest()[:10]
    version = f"synthetic-{generator_version}-s{seed}-{short}"
    if feedback_report:
        version += f"-fb{feedback_report['accepted']}"

    def dist(docs: list[SyntheticDocument]) -> dict:
        out: dict[str, int] = {}
        for d in docs:
            out[d.label] = out.get(d.label, 0) + 1
        return dict(sorted(out.items()))

    manifest = {
        "version": version,
        "generator_version": generator_version,
        "template_set": template_set,
        "seed": seed,
        "splits": {
            "train": {"n": len(train), "sha256": _digest(train), "labels": dist(train)},
            "validation": {"n": len(validation), "sha256": _digest(validation),
                           "labels": dist(validation)},
            "test": {"n": len(test), "sha256": _digest(test), "labels": dist(test),
                     "holdout_template_docs": sum(d.holdout_template for d in test),
                     "noisy_docs": sum(d.noisy for d in test),
                     "confuser_docs": sum("confuser" in d.tags for d in test)},
        },
        "leakage_check": {"identical_texts_across_splits": overlap},
        "feedback": feedback_report,
    }
    return Dataset(version, train, validation, test, manifest)


def write(dataset: Dataset, out_dir: Path) -> Path:
    target = out_dir / dataset.version
    target.mkdir(parents=True, exist_ok=True)
    for split in ("train", "validation", "test"):
        with (target / f"{split}.jsonl").open("w") as fh:
            for d in getattr(dataset, split):
                fh.write(json.dumps(d.to_dict()) + "\n")
    (target / "manifest.json").write_text(json.dumps(dataset.manifest, indent=2))
    return target


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="data/datasets")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--feedback", type=Path, default=None)
    parser.add_argument("--template-set", choices=list(TEMPLATE_SETS), default="v2")
    args = parser.parse_args()
    ds = build(seed=args.seed, feedback=args.feedback, template_set=args.template_set)
    path = write(ds, Path(args.out))
    print(f"dataset {ds.version} written to {path}")


if __name__ == "__main__":
    main()
