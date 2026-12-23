"""A receipt check in front of the classifier (ADR 0005; docs/architecture/receipts.md, step 3).

One classifier with receipts as a sixth type called most unfamiliar invoices receipts. So the
classifier keeps its types, and a second model answers one question before it: is this surely a
receipt? Every other document gets exactly the type and confidence it would get without the check.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np

from ml.classification.baseline import TextClassifier

RECEIPT = "receipt"


@dataclass
class ReceiptFirst:
    """Serializable, with TextClassifier's interface, so the inference worker needs no change."""

    classifier: TextClassifier  # every type but receipts
    check: TextClassifier  # trained on the same documents and receipts; only its receipt score is used
    cutoff: float

    @property
    def labels(self) -> list[str]:
        return [*self.classifier.labels, RECEIPT]

    def receipt_scores(self, texts: list[str]) -> np.ndarray:
        return self.check.predict_proba(texts)[:, self.check.labels.index(RECEIPT)]

    def predict_proba(self, texts: list[str]) -> np.ndarray:
        """For a receipt, its score, and the rest shared out as the classifier would. For any
        other document the classifier's own probabilities and 0: a score below the cut-off
        decides nothing."""
        score = self.receipt_scores(texts)
        score = np.where(score >= self.cutoff, score, 0.0)[:, None]
        return np.hstack([self.classifier.predict_proba(texts) * (1 - score), score])

    def predict(self, text: str) -> tuple[str, float, dict[str, float], float]:
        start = time.perf_counter()
        proba = self.predict_proba([text])[0]
        latency_ms = (time.perf_counter() - start) * 1000
        idx = int(np.argmax(proba))
        probs = {label: round(float(p), 6) for label, p in zip(self.labels, proba, strict=True)
                 if label != RECEIPT or p > 0}  # "0% receipt" would be a claim the check doesn't make
        return self.labels[idx], float(proba[idx]), probs, latency_ms

    def word_vocabulary(self) -> dict[str, int]:
        """Every word either model stores (for the name check of a release), numbered anew."""
        words = {*self.classifier.word_vocabulary(), *self.check.word_vocabulary()}
        return {word: i for i, word in enumerate(sorted(words))}
