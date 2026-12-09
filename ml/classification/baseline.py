"""TF-IDF + logistic regression document classifier (ADR 0005).

Word n-grams capture vocabulary; character n-grams make the model robust to OCR
errors. Probabilities are calibrated post hoc on a held-out validation split
(sigmoid / Platt scaling) because routing decisions depend on them.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np
from sklearn.calibration import CalibratedClassifierCV
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.frozen import FrozenEstimator
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion, Pipeline

from ml.preprocessing.text import normalize_for_classification

ALGORITHM = "tfidf(word1-2+char3-5) + logistic-regression + sigmoid-calibration"


def build_pipeline(seed: int = 13, c: float = 4.0) -> Pipeline:
    features = FeatureUnion(
        [
            ("word", TfidfVectorizer(ngram_range=(1, 2), min_df=2, max_features=40_000,
                                     sublinear_tf=True)),
            ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=3,
                                     max_features=60_000, sublinear_tf=True)),
        ]
    )
    clf = LogisticRegression(C=c, max_iter=3000, class_weight="balanced", random_state=seed)
    return Pipeline([("features", features), ("clf", clf)])


@dataclass
class TextClassifier:
    """Serializable model object with a stable predict interface."""

    model: object  # fitted estimator with predict_proba
    labels: list[str]

    @classmethod
    def train(
        cls,
        train_texts: list[str],
        train_labels: list[str],
        calib_texts: list[str] | None = None,
        calib_labels: list[str] | None = None,
        *,
        seed: int = 13,
        calibrate: bool = True,
    ) -> tuple[TextClassifier, TextClassifier]:
        """Return (calibrated, uncalibrated) classifiers trained on the same data."""
        pipe = build_pipeline(seed)
        pipe.fit([normalize_for_classification(t) for t in train_texts], train_labels)
        raw = cls(pipe, list(pipe.classes_))
        if not calibrate or calib_texts is None:
            return raw, raw
        calibrated = CalibratedClassifierCV(FrozenEstimator(pipe), method="sigmoid")
        calibrated.fit([normalize_for_classification(t) for t in calib_texts], calib_labels)
        return cls(calibrated, list(calibrated.classes_)), raw

    def predict_proba(self, texts: list[str]) -> np.ndarray:
        return self.model.predict_proba([normalize_for_classification(t) for t in texts])

    def predict(self, text: str) -> tuple[str, float, dict[str, float], float]:
        start = time.perf_counter()
        proba = self.predict_proba([text])[0]
        latency_ms = (time.perf_counter() - start) * 1000
        idx = int(np.argmax(proba))
        probs = {label: round(float(p), 6) for label, p in zip(self.labels, proba, strict=True)}
        return self.labels[idx], float(proba[idx]), probs, latency_ms
