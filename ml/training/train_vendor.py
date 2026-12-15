"""The vendor model: training, and its pre-registered evaluation on left-out layouts.

    python -m ml.training.train_vendor --out artifacts/vendor-model

Step 2 of "Vendor names" (docs/evaluation/README.md), which fixes everything here: one
configuration, the folds, how the limits are set and what passes. It failed on 2026-12-13, so no model
is released; this file is the record of how it was measured. Needs FATURA and VRDU under
data/external, and the vendors of VRDU's development invoices labelled by hand there. Prints and
writes counts only, never a document's text.
"""

from __future__ import annotations

import argparse
import itertools
import json
import random
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression

from ml.datasets import fatura, vrdu
from ml.datasets.build import build
from ml.datasets.sources import SOURCES
from ml.extraction.extractor import LOW_WORD_CONFIDENCE, VENDOR_UNLABELLED, RuleBasedExtractor
from ml.training.vendor_candidates import Candidate, candidates, name_key

ROOT = Path(__file__).resolve().parents[2]
VENDOR_LABELS = Path("vrdu") / "vendor-labels"
CS = (0.01, 0.1, 1.0, 10.0)
OUTER, INNER, SEED = 10, 5, 0
MAX_WRONG = 0.01  # of each source's documents, in the inner folds
MIN_RIGHT = 0.2


@dataclass
class Invoice:
    source: str
    group: str
    gold: set[str]
    in_text: bool
    labelled: str | None  # a vendor the rules read from its label
    found: list[Candidate]
    x: np.ndarray | None = None
    y: np.ndarray | None = None


def invoice(source: str, group: str, names: list[str], doc, extractor: RuleBasedExtractor) -> Invoice:
    words, boxes = getattr(doc, "page_words", None), getattr(doc, "page_boxes", None)
    rules = {e.name: e for e in extractor.extract(
        "invoice", doc.pages, getattr(doc, "page_confidences", None), words, boxes)}["vendor_name"]
    gold = {name_key(n) for n in names}
    text = name_key("\n".join(doc.pages))
    labelled = rules.value if rules.value and VENDOR_UNLABELLED not in rules.review_hints else None
    return Invoice(source, f"{source}:{group}", gold, any(g in text for g in gold), labelled,
                   candidates(doc.pages, boxes, words))


def load(data_dir: Path) -> list[Invoice]:
    extractor = RuleBasedExtractor()
    out = [invoice("fatura", d.group, [d.fields["vendor_name"]], d, extractor)
           for d in fatura.load(data_dir / "fatura" / SOURCES["fatura"].archive, ("train",)).train
           if "vendor_name" in d.fields]
    labels = json.loads((data_dir / VENDOR_LABELS / "development.json").read_text())["labels"]
    for d in vrdu.load(data_dir / "vrdu" / SOURCES["vrdu"].archive, ("train",)).train:
        if d.label == "invoice":
            # The first name is the station's, as VRDU labels it.
            out.append(invoice("vrdu", name_key(labels[d.doc_id][0]), labels[d.doc_id], d, extractor))
    out += [invoice("synthetic", d.template, [d.fields["vendor_name"]], d, extractor)
            for d in build().train if d.label == "invoice" and d.fields.get("vendor_name")]
    return out


def matrices(docs: list[Invoice]) -> list[str]:
    names = sorted({k for d in docs for c in d.found for k in c.features})
    index = {k: i for i, k in enumerate(names)}
    for d in docs:
        d.x = np.zeros((len(d.found), len(names)))
        for row, c in enumerate(d.found):
            for k, v in c.features.items():
                d.x[row, index[k]] = v
        d.y = np.array([name_key(c.raw) in d.gold for c in d.found], dtype=int)
    return names


@dataclass
class Model:
    mean: np.ndarray
    scale: np.ndarray
    weights: np.ndarray
    intercept: float

    def first_choice(self, d: Invoice) -> tuple[float, bool, int] | None:
        """(score, right, candidate) of the best candidate."""
        if not d.found:
            return None
        z = ((d.x - self.mean) / self.scale) @ self.weights + self.intercept
        best = int(z.argmax())
        return float(1 / (1 + np.exp(-z[best]))), bool(d.y[best]), best


def fit(docs: list[Invoice], c: float) -> Model:
    """Every layout or station weighs the same, every document the same within it, and the right
    and the wrong candidates of a document half each."""
    docs = [d for d in docs if d.found and d.y.any()]
    sizes: dict[str, int] = defaultdict(int)
    for d in docs:
        sizes[d.group] += 1
    x, y = np.vstack([d.x for d in docs]), np.concatenate([d.y for d in docs])
    w = np.concatenate([np.where(d.y == 1, 0.5 / d.y.sum(), 0.5 / max(1, (1 - d.y).sum())) / sizes[d.group]
                        for d in docs])
    w *= len(docs) / w.sum()
    mean, scale = x.mean(axis=0), x.std(axis=0)
    scale[scale == 0] = 1.0
    lr = LogisticRegression(C=c, max_iter=5000).fit((x - mean) / scale, y, sample_weight=w)
    return Model(mean, scale, lr.coef_[0], float(lr.intercept_[0]))


def folds(docs: list[Invoice], n: int, seed: int) -> list[set[str]]:
    """Whole groups, each source spread over the folds."""
    out: list[set[str]] = [set() for _ in range(n)]
    rng, at = random.Random(seed), 0
    for source in sorted({d.source for d in docs}):
        groups = sorted({d.group for d in docs if d.source == source})
        rng.shuffle(groups)
        for g in groups:
            out[at % n].add(g)
            at += 1
    return out


def limits(scored: list[tuple[Invoice, tuple[float, bool, int]]]) -> tuple[float, float]:
    """(no flag from this score, not shown below this score)"""
    used = [(s, right, d.source) for d, (s, right, _) in scored if d.in_text and not d.labelled]
    total: dict[str, int] = defaultdict(int)
    for _, _, source in used:
        total[source] += 1
    no_flag, wrong = 1.01, defaultdict(int)
    # Equal scores together: a limit lets all of them through or none.
    for s, tied in itertools.groupby(sorted(used, reverse=True), key=lambda x: x[0]):
        for _, right, source in tied:
            wrong[source] += not right
        if any(wrong[source] > MAX_WRONG * n for source, n in total.items()):
            break
        no_flag = s
    not_shown, right_so_far = 0.0, 0
    ordered = sorted(used)
    for n, (_, right, _) in enumerate(ordered, 1):
        right_so_far += right
        last_of_score = n == len(ordered) or ordered[n][0] != ordered[n - 1][0]
        if last_of_score and right_so_far < MIN_RIGHT * n:
            not_shown = ordered[n][0] if n < len(ordered) else 1.01
    return no_flag, min(not_shown, no_flag)


def select(docs: list[Invoice], seed: int) -> tuple[float, float, float]:
    """(C, no-flag limit, not-shown limit), from folds inside these documents."""
    best = None
    for c in CS:
        scored = []
        for held in folds(docs, INNER, seed):
            model = fit([d for d in docs if d.group not in held], c)
            scored += [(d, r) for d in docs if d.group in held and (r := model.first_choice(d))]
        by_group: dict[str, list[bool]] = defaultdict(list)
        for d, (_, right, _) in scored:
            by_group[d.group].append(right)
        share = float(np.mean([np.mean(v) for v in by_group.values()]))
        if best is None or share > best[0]:
            best = (share, c, scored)
    return best[1], *limits(best[2])


def outcome(d: Invoice, model: Model, no_flag: float, not_shown: float) -> str:
    if d.labelled:
        return "right" if name_key(d.labelled) in d.gold else "wrong"
    choice = model.first_choice(d)
    if choice is None or choice[0] < not_shown:
        return "missing"
    score, right, best = choice
    flagged = score < no_flag or d.found[best].features["lowest confidence"] < LOW_WORD_CONFIDENCE
    return ("right" if right else "wrong") + (", flagged" if flagged else "")


def evaluate(docs: list[Invoice]) -> dict:
    """Each document by a model that hasn't seen its layout or station."""
    results: list[tuple[Invoice, str]] = []
    chosen = []
    for i, held in enumerate(folds(docs, OUTER, SEED)):
        inside = [d for d in docs if d.group not in held]
        c, no_flag, not_shown = select(inside, SEED + 1 + i)
        model = fit(inside, c)
        results += [(d, outcome(d, model, no_flag, not_shown)) for d in docs if d.group in held]
        chosen.append({"C": c, "no_flag": round(no_flag, 4), "not_shown": round(not_shown, 4)})
        print(f"fold {i + 1}: {chosen[-1]}", file=sys.stderr)
    counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    groups: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for d, o in results:
        counts[d.source][o] += 1
        groups[d.group][o] += 1
    layouts = {g: dict(v) for g, v in groups.items() if g.startswith(("fatura", "synthetic"))}
    good = sum(v.get("right", 0) >= 0.9 * sum(v.values())
               for g, v in layouts.items() if g.startswith("fatura"))
    f, v = counts["fatura"], counts["vrdu"]
    found = v["right"] + v["right, flagged"]
    return {
        "documents": {s: sum(c.values()) for s, c in counts.items()},
        "counts": {s: dict(sorted(c.items())) for s, c in counts.items()},
        "layouts": dict(sorted(layouts.items())), "folds": chosen,
        "criteria": {
            "1 fatura layouts at least 90% right and unflagged (>= 15)": [good, good >= 15],
            "1 fatura wrong and unflagged (<= 5)": [f["wrong"], f["wrong"] <= 5],
            "2 vrdu right (>= 31)": [found, found >= 31],
            "2 vrdu wrong and unflagged (<= 2)": [v["wrong"], v["wrong"] <= 2],
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data" / "external")
    parser.add_argument("--out", type=Path, default=ROOT / "artifacts" / "vendor-model")
    args = parser.parse_args(argv)
    docs = load(args.data_dir)
    matrices(docs)
    result = evaluate(docs)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "left-out.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({k: result[k] for k in ("documents", "counts", "criteria")}, indent=2))
    return 0 if all(passed for _, passed in result["criteria"].values()) else 1


if __name__ == "__main__":
    sys.exit(main())
