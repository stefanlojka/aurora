"""1.2.2's pre-registered experiment: 1.2.1 with a novelty guard in an embedding space.

Training and validation data only; the forms' test splits are never loaded here
(docs/evaluation/README.md, ADR 0012).

    python -m ml.training.novelty_guard --stage training     # stage 1: the forms' training splits
    python -m ml.training.novelty_guard --stage validation   # stage 2, once: their validation families

The published 1.2.1 package classifies, unchanged, at its own threshold. The guard's references
are 1.2.1's training documents and its cut-offs come from 1.2.1's validation documents, rebuilt
by the current code; the dataset version must equal 1.2.1's. Embeddings are cached under
data/cache/embeddings (git-ignored), keyed by the model's weights and each document's text.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

import joblib
import numpy as np

from ml import environment
from ml.classification.embedding_guard import VARIANTS, WEIGHTS_SHA256, Embedder, NoveltyGuard
from ml.datasets import forms
from ml.datasets.build import build
from ml.datasets.combined import combine, source_of

DATASET_121 = "synthetic-1.1.0-s42-ac3c4a39eb+cuad+fatura-5c7d255252"
STAGES = {"training": "train", "validation": "validation"}
FORM_SETS = ("us-medical-forms", "us-application-forms")
GATE = "novelty_guard_forms_auto_accepted_wrong"


class CachedEmbedder:
    def __init__(self, embedder, cache_dir: Path):
        self.embedder = embedder
        self.path = cache_dir / f"{WEIGHTS_SHA256[:16]}.npz"
        self.cache: dict[str, np.ndarray] = {}
        if self.path.exists():
            with np.load(self.path) as z:
                self.cache = {k: z[k] for k in z.files}

    def embed(self, texts: list[str]) -> np.ndarray:
        keys = [hashlib.sha256(t.encode()).hexdigest() for t in texts]
        missing = sorted({k: t for k, t in zip(keys, texts, strict=True)
                          if k not in self.cache}.items())
        if missing:
            print(f"embedding {len(missing)} documents", file=sys.stderr, flush=True)
            for start in range(0, len(missing), 64):
                part = missing[start:start + 64]
                vectors = self.embedder.embed([t for _, t in part])
                self.cache.update({k: v for (k, _), v in zip(part, vectors, strict=True)})
                self._save()
        return np.stack([self.cache[k] for k in keys])

    def _save(self) -> None:
        """Whole or not at all: a half-written cache couldn't be loaded the next time."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        partial = self.path.with_suffix(".partial.npz")  # savez adds the suffix to other names
        np.savez(partial, **self.cache)
        partial.replace(self.path)


# model.joblib of the 1.2.1 build whose evidence is in docs/evaluation/ (it was pinned in
# ml/releases.py until its release was removed on 2026-12-20).
MODEL_1_2_1_SHA256 = "2f848248bf92ac60431fc0b444fe1a0464465f9466b51e1b3597640e2b619f4b"


def load_model(model_dir: Path, meta: dict):
    """The 1.2.1 whose evidence is published, checked before it is unpickled (a pickle can run any code)."""
    model = model_dir / "model.joblib"
    if hashlib.sha256(model.read_bytes()).hexdigest() != MODEL_1_2_1_SHA256:
        raise SystemExit(f"{model} is not the 1.2.1 whose evidence is published")
    if problems := environment.mismatches(meta.get("environment", {})):
        raise SystemExit(f"{model} needs other library versions: {'; '.join(problems)}")
    return joblib.load(model)


def classify(clf, docs) -> tuple[list[str], np.ndarray]:
    proba = clf.predict_proba([d.text for d in docs])
    return [clf.labels[i] for i in proba.argmax(1)], proba.max(1)


def outcome(guard: NoveltyGuard, vectors, pred, conf, threshold: float, labels, groups) -> dict:
    """Auto-accepted wrong type without the guard and with each variant, overall and per group."""
    wrong = np.array([p != y for p, y in zip(pred, labels, strict=True)])
    confident = conf >= threshold
    accepted = {"without": confident} | {
        v: confident & guard.passes(vectors, pred, v) for v in VARIANTS}
    per_group = defaultdict(dict)
    for g in sorted(set(groups)):
        m = np.array([x == g for x in groups])
        per_group[g] = {"n": int(m.sum()), "predicted": dict(Counter(np.array(pred)[m]).most_common()),
                        **{f"auto_accepted_wrong_{k}": int((a & wrong & m).sum())
                           for k, a in accepted.items()},
                        **{f"median_score_{v}": round(float(np.median(
                            guard.scores(vectors[m], list(np.array(pred)[m]), v))), 4)
                           for v in VARIANTS}}
    return {"n": len(pred), "correct": int((~wrong).sum()),
            **{f"auto_accepted_wrong_{k}": int((a & wrong).sum()) for k, a in accepted.items()},
            **{f"auto_accepted_{k}": int(a.sum()) for k, a in accepted.items()},
            "per_group": dict(per_group)}


def run(stage: str, model_dir: Path, embedding_dir: Path, data_dir: Path, cache_dir: Path,
        embedder=None) -> dict:
    meta = json.loads((model_dir / "metadata.json").read_text())
    if meta["dataset_version"] != DATASET_121:
        raise SystemExit(f"{model_dir} is not 1.2.1 (dataset {meta['dataset_version']})")
    dataset = combine(build(seed=42, template_set="v2"), ("cuad", "fatura"), data_dir, 42)
    if dataset.version != DATASET_121:
        raise SystemExit(f"rebuilt dataset {dataset.version} differs from 1.2.1's {DATASET_121}")
    clf = load_model(model_dir, meta)
    threshold = float(meta["thresholds"]["classification"])
    emb = CachedEmbedder(embedder or Embedder(embedding_dir), cache_dir)

    refs = emb.embed([d.text for d in dataset.train])
    val = emb.embed([d.text for d in dataset.validation])
    val_pred, val_conf = classify(clf, dataset.validation)
    guard = NoveltyGuard.fit(refs, [d.label for d in dataset.train], val, val_pred)

    val_cost = {}
    for v in VARIANTS:
        held = (val_conf >= threshold) & ~guard.passes(val, val_pred, v)
        by_source = Counter(source_of(d) for d, h in zip(dataset.validation, held, strict=True) if h)
        val_cost[v] = {"auto_accepted_without_guard": int((val_conf >= threshold).sum()),
                       "sent_to_review_by_guard": int(held.sum()), "by_source": dict(by_source)}

    split = STAGES[stage]
    results = {}
    for name in FORM_SETS:
        loaded = forms.load(forms.FORM_SETS[name], data_dir, (split,))
        docs = loaded.train if split == "train" else loaded.validation
        pred, conf = classify(clf, docs)
        vectors = emb.embed([d.text for d in docs])
        results[name] = outcome(guard, vectors, pred, conf, threshold, [d.label for d in docs],
                                [d.group for d in docs])
    primary_ok = all(r["auto_accepted_wrong_one-cutoff"] == 0 for r in results.values())
    passing = [v for v in VARIANTS if all(r[f"auto_accepted_wrong_{v}"] == 0
                                          for r in results.values())]
    return {
        "stage": stage, "split": split, "measured_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "classifier": {"version": meta["version"], "dataset_version": meta["dataset_version"],
                       "threshold": threshold},
        "embedding_weights_sha256": WEIGHTS_SHA256,
        "references": len(dataset.train), "validation_documents": len(dataset.validation),
        "cutoffs": {v: {k: round(x, 4) for k, x in c.items()} for v, c in guard.cutoffs.items()},
        "validation_cost": val_cost, "forms": results,
        "passes": bool(passing), "carried_variant": ("one-cutoff" if primary_ok else
                                                     (passing[0] if passing else None)),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--stage", choices=sorted(STAGES), required=True)
    parser.add_argument("--model-dir", type=Path,
                        default=Path("artifacts/models/document-classifier/1.2.1"))
    parser.add_argument("--embedding-dir", type=Path, default=Path("data/models/bge-small-en-v1.5"))
    parser.add_argument("--data-dir", type=Path, default=Path("data/external"))
    parser.add_argument("--cache-dir", type=Path, default=Path("data/cache/embeddings"))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    result = run(args.stage, args.model_dir, args.embedding_dir, args.data_dir, args.cache_dir)
    text = json.dumps(result, indent=2)
    if args.out:
        args.out.write_text(text + "\n")
    print(text)
    print(f"{GATE} ({args.stage}): " + ", ".join(
        f"{v} {sum(r[f'auto_accepted_wrong_{v}'] for r in result['forms'].values())}"
        for v in ("without", *VARIANTS)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
