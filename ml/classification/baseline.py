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
# Calibration methods: one sigmoid per class (Platt scaling, every released model), or one
# temperature shared by every class (added after 1.4.0, used by no released model: a per-class
# sigmoid fitted on a single third-party form's fills mapped a middling medical-certificate
# score to near certainty).
CALIBRATION_METHODS = ("sigmoid", "temperature")


def algorithm(method: str = "sigmoid") -> str:
    return ALGORITHM if method == "sigmoid" else ALGORITHM.replace("sigmoid-calibration",
                                                                   "temperature-scaling")


@dataclass
class TemperatureScaled:
    """softmax(scores / temperature) of a fitted multinomial model: one parameter for every
    class, so calibration can't move one class's confidence on its own."""

    model: object  # fitted pipeline with decision_function
    temperature: float

    @property
    def classes_(self):
        return self.model.classes_

    def predict_proba(self, texts) -> np.ndarray:
        scores = _per_class(self.model.decision_function(texts)) / self.temperature
        scores -= scores.max(axis=1, keepdims=True)
        e = np.exp(scores)
        return e / e.sum(axis=1, keepdims=True)

    @classmethod
    def fit(cls, model, texts, labels) -> TemperatureScaled:
        """The temperature minimizing the log loss on (texts, labels)."""
        index = {c: i for i, c in enumerate(model.classes_)}
        return cls(model, fit_temperature(model.decision_function(texts),
                                          np.array([index[label] for label in labels])))


def _per_class(scores: np.ndarray) -> np.ndarray:
    """One column per class: for two classes, scikit-learn gives the second one's score only."""
    return np.column_stack([np.zeros(len(scores)), scores]) if scores.ndim == 1 else scores


def fit_temperature(scores: np.ndarray, y: np.ndarray) -> float:
    """The temperature T minimizing the log loss of softmax(scores / T) on the class indices
    `y`. Shared by the TF-IDF model's `--calibration temperature` and the transformer
    comparison (docs/evaluation/README.md)."""
    from scipy.optimize import minimize_scalar

    scores = _per_class(scores)

    def nll(log_t):
        s = scores / np.exp(log_t)
        s = s - s.max(axis=1, keepdims=True)
        return float(-(s[np.arange(len(y)), y] - np.log(np.exp(s).sum(axis=1))).mean())

    best = minimize_scalar(nll, bounds=(-5, 5), method="bounded")
    return float(np.exp(best.x))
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
        method: str = "sigmoid",
    ) -> tuple[TextClassifier, TextClassifier]:
        """Return (calibrated, uncalibrated) classifiers trained on the same data.

        `exclude_terms` are kept out of the word vocabulary (`ml/classification/vocabulary.py`);
        only the vocabulary that is kept is stored in the model. `method`: CALIBRATION_METHODS.
        """
        if method not in CALIBRATION_METHODS:
            raise ValueError(f"unknown calibration method {method}")
        texts = [normalize_for_classification(t) for t in train_texts]
        vocab = word_vocabulary(texts, exclude_terms) if exclude_terms else None
        pipe = build_pipeline(seed, word_vocab=vocab)
        pipe.fit(texts, train_labels)
        raw = cls(pipe, list(pipe.classes_))
        if not calibrate or not calib_texts or not calib_labels:
            return raw, raw
        calib = [normalize_for_classification(t) for t in calib_texts]
        if method == "temperature":
            calibrated = TemperatureScaled.fit(pipe, calib, calib_labels)
        else:
            calibrated = CalibratedClassifierCV(FrozenEstimator(pipe), method="sigmoid")
            calibrated.fit(calib, calib_labels)
        return cls(calibrated, list(calibrated.classes_)), raw

    def word_vocabulary(self) -> dict[str, int]:
        """The fitted word-level TF-IDF vocabulary, regardless of calibration wrapper."""
        est = self.model
        while not hasattr(est, "steps"):
            est = est.estimator if hasattr(est, "estimator") else est.model
        return dict(est.steps[0][1].transformer_list[0][1].vocabulary_)

    def predict_proba(self, texts: list[str]) -> np.ndarray:
        return self.model.predict_proba([normalize_for_classification(t) for t in texts])

    def predict(self, text: str) -> tuple[str, float, dict[str, float], float]:
        start = time.perf_counter()
        proba = self.predict_proba([text])[0]
        latency_ms = (time.perf_counter() - start) * 1000
        idx = int(np.argmax(proba))
        probs = {label: round(float(p), 6) for label, p in zip(self.labels, proba, strict=True)}
        return self.labels[idx], float(proba[idx]), probs, latency_ms
