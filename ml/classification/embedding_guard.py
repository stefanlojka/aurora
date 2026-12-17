"""A novelty guard in a text-embedding space (ADR 0012, proposed; an experiment).

The classifier's answer may be auto-accepted only if the document is also close to the
classifier's training data in the space of a small, pinned embedding model. The guard can
send more documents to review, never fewer. Pre-registered in docs/evaluation/README.md
(1.2.2): the embedding, the rule and the cut-off below are fixed there.

The embedding model needs the `transformer` extra and the pinned files in
data/models/bge-small-en-v1.5 (git-ignored; see the ADR). Everything except `Embedder`
works on plain vectors, so it is tested without torch.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

MODEL_NAME = "BAAI/bge-small-en-v1.5"
MODEL_REVISION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
WEIGHTS_SHA256 = "3c9f31665447c8911517620762200d2245a2518d6e7208acc78cd9db317e21ad"
CHUNK_TOKENS = 510  # 512 minus [CLS] and [SEP]
MAX_CHUNKS = 8
CUTOFF_PERCENTILE = 1.0  # of the validation documents' scores
VARIANTS = ("one-cutoff", "per-type")  # primary first


def _normalize(m: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(m, axis=-1, keepdims=True)
    return m / np.where(norms == 0, 1.0, norms)


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


class Embedder:
    """A document's embedding: its text in chunks of at most 510 tokens, the first 8 kept,
    each chunk's normalized first-token (CLS) vector, averaged and normalized. CPU only;
    the files are read locally and their weights checked against the pinned SHA-256."""

    def __init__(self, model_dir: Path, batch_size: int = 16):
        weights = model_dir / "model.safetensors"
        if sha256_of(weights) != WEIGHTS_SHA256:
            raise ValueError(f"{weights} does not match the pinned SHA-256")
        import torch  # the `transformer` extra
        from transformers import AutoModel, AutoTokenizer

        self._torch = torch
        self.tokenizer = AutoTokenizer.from_pretrained(model_dir, local_files_only=True)
        self.model = AutoModel.from_pretrained(
            model_dir, local_files_only=True, use_safetensors=True
        ).eval()
        self.batch_size = batch_size

    def _chunks(self, text: str) -> list[list[int]]:
        ids = self.tokenizer(
            text,
            add_special_tokens=False,
            truncation=True,
            max_length=CHUNK_TOKENS * MAX_CHUNKS,
            verbose=False,
        )["input_ids"]
        chunks = [ids[i:i + CHUNK_TOKENS] for i in range(0, len(ids), CHUNK_TOKENS)]
        return (chunks or [[]])[:MAX_CHUNKS]

    def embed(self, texts: Sequence[str]) -> np.ndarray:
        torch = self._torch
        cls_id, sep_id, pad_id = (self.tokenizer.cls_token_id, self.tokenizer.sep_token_id,
                                  self.tokenizer.pad_token_id)
        if not len(texts):
            raise ValueError("no texts to embed")
        owners, chunks = [], []
        for i, text in enumerate(texts):
            for c in self._chunks(text):
                owners.append(i)
                chunks.append([cls_id, *c, sep_id])
        order = np.argsort([len(c) for c in chunks])  # batch chunks of similar length
        vectors = np.zeros((len(chunks), self.model.config.hidden_size), dtype=np.float32)
        with torch.inference_mode():
            for start in range(0, len(order), self.batch_size):
                idx = order[start:start + self.batch_size]
                width = max(len(chunks[j]) for j in idx)
                ids = torch.full((len(idx), width), pad_id, dtype=torch.long)
                mask = torch.zeros((len(idx), width), dtype=torch.long)
                for row, j in enumerate(idx):
                    ids[row, :len(chunks[j])] = torch.tensor(chunks[j])
                    mask[row, :len(chunks[j])] = 1
                out = self.model(input_ids=ids, attention_mask=mask).last_hidden_state[:, 0]
                vectors[idx] = out.numpy()
        vectors = _normalize(vectors)
        docs = np.zeros((len(texts), vectors.shape[1]), dtype=np.float32)
        np.add.at(docs, np.array(owners), vectors)
        return _normalize(docs)


@dataclass
class NoveltyGuard:
    """Reference vectors (the classifier's training documents) and cut-offs set on its
    validation documents. `one-cutoff`: the highest cosine similarity to any reference;
    `per-type`: to references of the predicted type, with a cut-off per type."""

    references: np.ndarray
    reference_labels: np.ndarray
    cutoffs: dict[str, dict[str, float]] = field(default_factory=dict)

    @classmethod
    def fit(cls, references: np.ndarray, reference_labels: Sequence[str],
            validation: np.ndarray, validation_predicted: Sequence[str],
            percentile: float = CUTOFF_PERCENTILE) -> NoveltyGuard:
        guard = cls(_normalize(np.asarray(references, dtype=np.float32)),
                    np.asarray(reference_labels))
        any_score = guard.scores(validation, validation_predicted, "one-cutoff")
        type_score = guard.scores(validation, validation_predicted, "per-type")
        predicted = np.asarray(validation_predicted)
        guard.cutoffs = {
            "one-cutoff": {"*": float(np.percentile(any_score, percentile))},
            "per-type": {
                str(t): float(np.percentile(finite, percentile))
                for t in sorted(set(predicted.tolist()))
                if len(finite := type_score[(predicted == t) & np.isfinite(type_score)]) > 0
            },
        }
        return guard

    def scores(self, vectors: np.ndarray, predicted: Sequence[str], variant: str) -> np.ndarray:
        if variant not in VARIANTS:
            raise ValueError(f"unknown variant {variant}")
        sims = _normalize(np.asarray(vectors, dtype=np.float32)) @ self.references.T
        if variant == "one-cutoff":
            return sims.max(axis=1)
        out = np.full(len(sims), -np.inf, dtype=np.float32)
        for i, t in enumerate(predicted):
            same = self.reference_labels == t
            if same.any():
                out[i] = sims[i, same].max()
        return out

    def passes(self, vectors: np.ndarray, predicted: Sequence[str], variant: str) -> np.ndarray:
        """True where the document is close enough to the training data to be auto-accepted.
        A predicted type with no cut-off (never predicted on validation) never passes."""
        s = self.scores(vectors, predicted, variant)
        cut = self.cutoffs[variant]
        limits = np.array([cut.get("*", cut.get(str(t), np.inf)) for t in predicted])
        return s >= limits
