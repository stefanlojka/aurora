"""The transformer comparison (docs/evaluation/README.md, pre-registered): the parts that need no
download. Fine-tuning itself is tested on a tiny randomly initialised BERT when the
`transformer` extra is installed (CI installs it in no job)."""

import json
from pathlib import Path

import numpy as np
import pytest

from ml.classification import transformer as T
from ml.datasets.combined import TEST_SOURCES
from ml.training import left_out_layouts
from ml.training.train_classifier import GATES_FILE
from ml.training.train_transformer import EXPECTED_DATASET, baseline, criterion

ROOT = Path(__file__).resolve().parents[2]
PREREGISTRATION = (ROOT / "docs/evaluation/README.md").read_text()


def test_the_pins_and_settings_are_the_pre_registered_ones():
    for pin in T.MODELS.values():
        assert pin.revision in PREREGISTRATION
        assert pin.weights_sha256 in PREREGISTRATION
    s = T.FineTuning()
    assert (s.max_tokens, s.learning_rate, s.weight_decay, s.batch_size, s.epochs,
            s.warmup_share, s.max_grad_norm, s.seed) == (512, 3e-5, 0.01, 16, 3, 0.1, 1.0, 13)
    assert f"`{EXPECTED_DATASET}`" in PREREGISTRATION


def test_the_input_only_collapses_whitespace():
    assert T.prepare("  Invoice\n\nNo. 42\tSEK 1,250.00 ") == "Invoice No. 42 SEK 1,250.00"


def test_temperature_keeps_the_ranking_and_softens_or_sharpens():
    logits = np.array([[2.0, 0.0, -1.0], [0.0, 3.0, 1.0]])
    for t in (0.5, 1.0, 2.0):
        p = T.softmax(logits, t)
        assert np.allclose(p.sum(axis=1), 1.0)
        assert (p.argmax(axis=1) == [0, 1]).all()
    assert T.softmax(logits, 2.0).max() < T.softmax(logits, 1.0).max() < T.softmax(logits, 0.5).max()


def test_the_baseline_is_1_1_3s_published_evidence():
    base = baseline(ROOT / "docs/evaluation")
    assert base["version"] == "1.1.3"
    assert base["test_review_rate"] == 0.2812
    assert set(base["external"]) == set(TEST_SOURCES)
    assert all(r["auto_accepted_correct"] == 0 and r["auto_accepted_wrong"] == 0
               for r in base["external"].values())


def _gates(passed: bool = True) -> dict:
    names = [g["name"] for g in json.loads(GATES_FILE.read_text())["gates"]]
    return {"results": [{"name": n, "passed": passed} for n in names]}


def _unseen(wrong: int = 0, correct: int = 0) -> dict:
    return {s: {"measured": True, "auto_accepted_wrong": wrong, "auto_accepted_correct": correct}
            for s in TEST_SOURCES}


BASE = {"test_review_rate": 0.2812,
        "external": {s: {"auto_accepted_correct": 0} for s in TEST_SOURCES}}


def test_better_needs_all_four_conditions():
    assert criterion(_gates(), 0, _unseen(), 0.10, BASE)["better_than_baseline"]
    assert criterion(_gates(), 0, _unseen(correct=5), 0.2812, BASE)["better_than_baseline"]
    assert not criterion(_gates(False), 0, _unseen(), 0.10, BASE)["better_than_baseline"]
    assert not criterion(_gates(), 1, _unseen(), 0.10, BASE)["better_than_baseline"]
    assert not criterion(_gates(), 0, _unseen(wrong=1), 0.10, BASE)["better_than_baseline"]
    # Neither less review nor more correct documents auto-accepted: not better.
    assert not criterion(_gates(), 0, _unseen(), 0.2812, BASE)["better_than_baseline"]


def test_an_unmeasured_external_split_is_not_better():
    unseen = _unseen()
    unseen["fatura"] = {"measured": False, "reason": "missing"}
    result = criterion(_gates(), 0, unseen, 0.10, BASE)
    assert not result["checks"]["3_external_none_wrong"]
    assert not result["better_than_baseline"]


def test_the_layout_gate_takes_another_classifier():
    from ml.datasets.build import build

    dataset = build(seed=42, n_train=300, n_val=100, n_test=10, template_set="v2")
    calls = []

    class Uniform:
        labels = sorted({d.label for d in dataset.train})

        def predict_proba(self, texts):
            return np.full((len(texts), len(self.labels)), 1 / len(self.labels))

    def fitter(train, validation, *_):
        calls.append(len(train))
        return Uniform(), Uniform(), None

    runs = left_out_layouts.run(dataset, fitter=fitter)
    assert len(calls) == len(left_out_layouts.training_layouts(dataset)) == len(runs)
    assert all(n < len(dataset.train) for n in calls)


@pytest.fixture
def tiny_model(tmp_path):
    pytest.importorskip("torch")
    transformers = pytest.importorskip("transformers")
    words = ["invoice", "total", "due", "contract", "party", "agreement", "dear", "sincerely",
             "apply", "applicant", "patient", "diagnosis"]
    vocab = tmp_path / "vocab.txt"
    vocab.write_text("\n".join(["[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]", *words]) + "\n")
    tokenizer = transformers.BertTokenizerFast(vocab_file=str(vocab))
    config = transformers.BertConfig(vocab_size=len(words) + 5, hidden_size=16, num_hidden_layers=1,
                                     num_attention_heads=2, intermediate_size=32,
                                     max_position_embeddings=64)
    transformers.BertModel(config).save_pretrained(tmp_path / "model")
    tokenizer.save_pretrained(tmp_path / "model")
    return tmp_path / "model"


TEXTS = ["invoice total due", "contract party agreement", "dear applicant sincerely",
         "apply applicant", "patient diagnosis"] * 4
LABELS = ["invoice", "contract", "correspondence", "application", "medical_certificate"] * 4


def test_fine_tuning_is_repeatable_and_calibrated(tiny_model, tmp_path):
    settings = T.FineTuning(batch_size=4, epochs=2, max_tokens=16)
    a = T.fine_tune(tiny_model, TEXTS, LABELS, settings)
    b = T.fine_tune(tiny_model, TEXTS, LABELS, settings)
    assert a.labels == sorted(set(LABELS))
    assert np.array_equal(a.logits(TEXTS), b.logits(TEXTS))
    calibrated = a.calibrated(TEXTS, LABELS)
    assert calibrated.temperature > 0
    proba = calibrated.predict_proba(TEXTS[:5])
    assert proba.shape == (5, 5) and np.allclose(proba.sum(axis=1), 1.0)
    label, conf, probs, _ = calibrated.predict(TEXTS[0])
    assert label in a.labels
    assert conf == pytest.approx(max(probs.values()), abs=1e-6)
    calibrated.save(tmp_path / "out")
    assert json.loads((tmp_path / "out/calibration.json").read_text())["temperature"] == calibrated.temperature


def test_the_fitter_calibrates_on_validation(tiny_model):
    class Doc:
        def __init__(self, text, label):
            self.text, self.label = text, label

    docs = [Doc(t, label) for t, label in zip(TEXTS, LABELS, strict=True)]
    clf, raw, exclude = T.fitter(tiny_model, T.FineTuning(batch_size=4, epochs=1, max_tokens=16))(
        docs, docs[:10], 13, "validation", "sigmoid")
    assert exclude is None and raw.temperature == 1.0 and clf.model is raw.model


def test_a_checkpoint_that_does_not_match_its_pin_is_refused(tmp_path):
    (tmp_path / "model.safetensors").write_bytes(b"not the pinned weights")
    with pytest.raises(ValueError, match="pinned SHA-256"):
        T.verify(tmp_path, "bge-small-en-v1.5")
