"""Fine-tuned transformer document classifier: the comparison with the TF-IDF baseline that
ADR 0005 leaves open. An experiment, pre-registered in docs/evaluation/README.md (Transformer
comparison); nothing here is packaged for the registry or loaded by a worker.

Each model gets its architecture's standard sequence-classification head, all weights are
fine-tuned with the settings below, and one temperature fitted on the validation split
calibrates the probabilities. `TransformerClassifier` has the TF-IDF classifier's interface
(`labels`, `predict_proba`, `predict`), so the training pipeline's evaluation, threshold
selection and left-out-layout gate run unchanged.

Needs the `transformer` extra and the pinned files in data/models/<key> (git-ignored); torch
is imported only when a model is loaded, so the rest is tested without it.
"""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ml.classification.baseline import fit_temperature
from ml.classification.embedding_guard import sha256_of


@dataclass(frozen=True)
class Pin:
    name: str  # Hugging Face repository
    revision: str
    weights_sha256: str
    license: str


# Pinned in the pre-registration (docs/evaluation/README.md) before any fine-tuning.
MODELS = {
    "bge-small-en-v1.5": Pin(
        "BAAI/bge-small-en-v1.5", "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a",
        "3c9f31665447c8911517620762200d2245a2518d6e7208acc78cd9db317e21ad", "MIT"),
    "distilbert-base-multilingual-cased": Pin(
        "distilbert/distilbert-base-multilingual-cased", "45c032ab32cc946ad88a166f7cb282f58c753c2e",
        "fcf002be901b9ad708e0df430b8d18deaa4b3fe3519e24e9017a5ee17ca2c228", "Apache-2.0"),
}


@dataclass(frozen=True)
class FineTuning:
    """The pre-registered settings. The epochs are fixed: validation isn't used to stop early
    or to choose a checkpoint, only to calibrate and select the threshold."""

    max_tokens: int = 512  # special tokens included
    learning_rate: float = 3e-5
    weight_decay: float = 0.01
    batch_size: int = 16
    epochs: int = 3
    warmup_share: float = 0.1
    max_grad_norm: float = 1.0
    seed: int = 13
    predict_batch_size: int = 32


def prepare(text: str) -> str:
    """The model's input: the text with whitespace runs collapsed, nothing else. The TF-IDF
    model's lower-casing and digit masking aren't applied; truncation is the tokenizer's."""
    return " ".join(text.split())


def verify(model_dir: Path, key: str) -> Pin:
    """The pin of `key`, after checking the local weights against it."""
    pin = MODELS[key]
    weights = model_dir / "model.safetensors"
    if sha256_of(weights) != pin.weights_sha256:
        raise ValueError(f"{weights} does not match the pinned SHA-256 of {pin.name}")
    return pin


def softmax(logits: np.ndarray, temperature: float = 1.0) -> np.ndarray:
    s = logits / temperature
    s = s - s.max(axis=1, keepdims=True)
    e = np.exp(s)
    return e / e.sum(axis=1, keepdims=True)


@dataclass
class TransformerClassifier:
    """A fine-tuned model with the TF-IDF classifier's predict interface. `temperature` 1.0 is
    the uncalibrated model; calibrated and uncalibrated share the weights."""

    model: object  # transformers PreTrainedModel, in eval mode
    tokenizer: object
    labels: list[str]
    temperature: float = 1.0
    max_tokens: int = 512
    batch_size: int = 32

    def logits(self, texts: Sequence[str]) -> np.ndarray:
        import torch

        prepared = [prepare(t) for t in texts]
        order = np.argsort([len(t) for t in prepared], kind="stable")  # similar lengths together
        out = np.zeros((len(prepared), len(self.labels)), dtype=np.float64)
        self.model.eval()
        with torch.inference_mode():
            for start in range(0, len(order), self.batch_size):
                idx = order[start:start + self.batch_size]
                batch = self.tokenizer([prepared[i] for i in idx], truncation=True,
                                       max_length=self.max_tokens, padding=True,
                                       return_tensors="pt")
                out[idx] = self.model(**batch).logits.double().numpy()
        return out

    def predict_proba(self, texts: Sequence[str]) -> np.ndarray:
        return softmax(self.logits(texts), self.temperature)

    def predict(self, text: str) -> tuple[str, float, dict[str, float], float]:
        start = time.perf_counter()
        proba = self.predict_proba([text])[0]
        latency_ms = (time.perf_counter() - start) * 1000
        idx = int(np.argmax(proba))
        probs = {label: round(float(p), 6) for label, p in zip(self.labels, proba, strict=True)}
        return self.labels[idx], float(proba[idx]), probs, latency_ms

    def calibrated(self, texts: Sequence[str], labels: Sequence[str]) -> TransformerClassifier:
        """The same weights with the temperature that minimizes the log loss on (texts, labels)."""
        index = {c: i for i, c in enumerate(self.labels)}
        t = fit_temperature(self.logits(texts), np.array([index[label] for label in labels]))
        return TransformerClassifier(self.model, self.tokenizer, self.labels, t, self.max_tokens,
                                     self.batch_size)

    def save(self, out: Path) -> None:
        """Weights (safetensors), tokenizer and the calibration, for reproduction only."""
        out.mkdir(parents=True, exist_ok=True)
        self.model.save_pretrained(out)
        self.tokenizer.save_pretrained(out)
        (out / "calibration.json").write_text(json.dumps(
            {"labels": self.labels, "temperature": self.temperature,
             "max_tokens": self.max_tokens}, indent=2))


def fine_tune(model_dir: Path, texts: Sequence[str], labels: Sequence[str],
              settings: FineTuning = FineTuning()) -> TransformerClassifier:
    """The uncalibrated classifier: the checkpoint in `model_dir` with a classification head
    for the sorted label set, every weight trained on (texts, labels). CPU, float32,
    deterministic algorithms, seeded."""
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer
    from transformers.optimization import get_linear_schedule_with_warmup

    torch.use_deterministic_algorithms(True)
    torch.manual_seed(settings.seed)
    names = sorted(set(labels))
    index = {c: i for i, c in enumerate(names)}
    tokenizer = AutoTokenizer.from_pretrained(model_dir, local_files_only=True)
    model = AutoModelForSequenceClassification.from_pretrained(
        model_dir,
        local_files_only=True,
        use_safetensors=True,
        id2label=dict(enumerate(names)),
        label2id=index,
    )
    prepared = [prepare(t) for t in texts]
    y = torch.tensor([index[label] for label in labels])

    no_decay = ("bias", "LayerNorm.weight", "layer_norm.weight")
    groups = [
        {"params": [p for n, p in model.named_parameters() if not n.endswith(no_decay)],
         "weight_decay": settings.weight_decay},
        {"params": [p for n, p in model.named_parameters() if n.endswith(no_decay)],
         "weight_decay": 0.0},
    ]
    optimizer = torch.optim.AdamW(groups, lr=settings.learning_rate)
    steps_per_epoch = -(-len(prepared) // settings.batch_size)
    total = steps_per_epoch * settings.epochs
    schedule = get_linear_schedule_with_warmup(optimizer, int(settings.warmup_share * total), total)
    shuffle = torch.Generator().manual_seed(settings.seed)
    model.train()
    for _ in range(settings.epochs):
        order = torch.randperm(len(prepared), generator=shuffle).tolist()
        for start in range(0, len(order), settings.batch_size):
            idx = order[start:start + settings.batch_size]
            batch = tokenizer([prepared[i] for i in idx], truncation=True,
                              max_length=settings.max_tokens, padding=True, return_tensors="pt")
            loss = model(**batch, labels=y[idx]).loss
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), settings.max_grad_norm)
            optimizer.step()
            schedule.step()
            optimizer.zero_grad()
    model.eval()
    return TransformerClassifier(model, tokenizer, names, 1.0, settings.max_tokens,
                                 settings.predict_batch_size)


def fitter(model_dir: Path, settings: FineTuning = FineTuning()):
    """A `fit` for the training pipeline (`ml/training/fitting.fit`'s signature and result):
    fine-tuned on `train`, temperature-calibrated on `validation`."""

    def fit(train: list, validation: list, *_args, **_kwargs):
        raw = fine_tune(model_dir, [d.text for d in train], [d.label for d in train], settings)
        return raw.calibrated([d.text for d in validation], [d.label for d in validation]), raw, None

    return fit
