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
from sklearn.feature_extraction.text import CountVectorizer, TfidfVectorizer
from sklearn.frozen import FrozenEstimator
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion, Pipeline

from ml.preprocessing.text import normalize_for_classification

ALGORITHM = "tfidf(word1-2+char3-5) + logistic-regression + sigmoid-calibration"
WORD_NGRAMS = (1, 2)
WORD_MIN_DF = 2
WORD_MAX_FEATURES = 40_000


def word_vocabulary(texts: list[str], exclude: set[str]) -> list[str]:
    """The word vocabulary the vectorizer would choose (min_df, then the most frequent
    terms up to max_features), with the excluded terms removed before choosing."""
    counter = CountVectorizer(ngram_range=WORD_NGRAMS, min_df=WORD_MIN_DF)
    counts = counter.fit_transform(texts).sum(axis=0).A1
    terms = counter.get_feature_names_out()
    kept = [(int(n), t) for n, t in zip(counts, terms, strict=True) if t not in exclude]
    kept.sort(key=lambda x: (-x[0], x[1]))
    return sorted(t for _, t in kept[:WORD_MAX_FEATURES])


def build_pipeline(seed: int = 13, c: float = 4.0,
                   word_vocab: list[str] | None = None) -> Pipeline:
    if word_vocab is None:
        word = TfidfVectorizer(ngram_range=WORD_NGRAMS, min_df=WORD_MIN_DF,
                               max_features=WORD_MAX_FEATURES, sublinear_tf=True)
    else:
        word = TfidfVectorizer(ngram_range=WORD_NGRAMS, vocabulary=word_vocab, sublinear_tf=True)
    features = FeatureUnion(
        [
            ("word", word),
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
        exclude_terms: set[str] | None = None,
    ) -> tuple[TextClassifier, TextClassifier]:
        """Return (calibrated, uncalibrated) classifiers trained on the same data.

        `exclude_terms` are kept out of the word vocabulary (`ml/classification/vocabulary.py`);
        only the vocabulary that is kept is stored in the model.
        """
        texts = [normalize_for_classification(t) for t in train_texts]
        vocab = word_vocabulary(texts, exclude_terms) if exclude_terms else None
        pipe = build_pipeline(seed, word_vocab=vocab)
        pipe.fit(texts, train_labels)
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
