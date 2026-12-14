"""How many examples a new layout needs before its type stops going to review. An experiment on
training data only, no test split (docs/evaluation/unnecessary-reviews.md, step 4).

Each synthetic training layout is left out in turn, as in `left_out_layouts`, and then some of its
documents are added to the training split, as approved documents are with `--feedback`. The model
is fitted and its threshold selected exactly as a release's are, with validation lacking the
layout. The layout's other documents are then classified. Every size is repeated with different
documents, and one repetition measures the same documents at every size.

    python -m ml.training.new_layouts --out docs/evaluation/new-layouts.json
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

import numpy as np

from ml.datasets.build import Dataset, build
from ml.training.fitting import fit, select_classification_threshold
from ml.training.left_out_layouts import splits

SIZES = (0, 5, 20, 50)
DRAWS = 10


def measure(clf, threshold: float, documents: list, label: str) -> dict[str, int]:
    proba = clf.predict_proba([d.text for d in documents])
    right = np.array([clf.labels[i] == label for i in proba.argmax(1)])
    accepted = proba.max(1) >= threshold
    return {"documents": len(documents), "flagged": int((~accepted).sum()),
            "right": int(right.sum()), "accepted_wrong": int((accepted & ~right).sum())}


def run(dataset: Dataset, sizes=SIZES, draws: int = DRAWS) -> list[dict]:
    """One row per layout, repetition and number of added documents."""
    rows = []
    for label, layout, train, validation, left_out in splits(dataset):
        models = {}
        for draw in range(draws):
            documents = random.Random(f"{layout}-{draw}").sample(left_out, len(left_out))
            added, rest = documents[:max(sizes)], documents[max(sizes):]
            if not rest:
                raise ValueError(f"{layout} has only {len(left_out)} documents")
            for n in sizes:
                # Without added documents every repetition has the same model.
                if n or 0 not in models:
                    clf, _, _ = fit(train + added[:n], validation)
                    chosen, _, _ = select_classification_threshold(clf, validation)
                    models[n] = clf, float(chosen["threshold"])
                rows.append({"layout": layout, "label": label, "draw": draw, "added": n,
                             "threshold": round(models[n][1], 4), **measure(*models[n], rest, label)})
    return rows


def summarize(rows: list[dict]) -> dict:
    """Totals for each number of added documents, over all layouts and for each of them."""
    def total(chosen: list[dict]) -> dict:
        sums = {k: sum(r[k] for r in chosen)
                for k in ("documents", "flagged", "right", "accepted_wrong")}
        shares = [r["flagged"] / r["documents"] for r in chosen]
        return {**sums, "flagged_share": round(sums["flagged"] / sums["documents"], 4),
                "lowest_flagged_share": round(min(shares), 4),
                "highest_flagged_share": round(max(shares), 4),
                "runs_with_accepted_wrong": sum(r["accepted_wrong"] > 0 for r in chosen),
                "runs": len(chosen)}

    def by_size(chosen: list[dict]) -> dict:
        return {str(n): total([r for r in chosen if r["added"] == n])
                for n in sorted({r["added"] for r in chosen})}

    return {"all": by_size(rows),
            "layouts": {layout: by_size([r for r in rows if r["layout"] == layout])
                        for layout in sorted({r["layout"] for r in rows})}}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--draws", type=int, default=DRAWS)
    args = parser.parse_args(argv)
    dataset = build(template_set="v2")
    result = {"dataset": dataset.version, "draws": args.draws,
              **summarize(run(dataset, draws=args.draws))}
    text = json.dumps(result, indent=2) + "\n"
    if args.out:
        args.out.write_text(text)
    for n, t in result["all"].items():
        print(f"{n:>3} added: {t['flagged']} of {t['documents']} flagged ({t['flagged_share']:.1%}), "
              f"{t['accepted_wrong']} wrong types accepted in {t['runs_with_accepted_wrong']} of "
              f"{t['runs']} runs")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
