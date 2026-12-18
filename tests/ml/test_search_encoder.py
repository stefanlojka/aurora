"""A passage's vector doesn't depend on the passages computed with it (docs/architecture/semantic-search.md,
second attempt). Needs the models in the Hugging Face cache and ONNX Runtime (.venv-search):

    .venv-search/bin/python -m pytest -q tests/ml/test_search_encoder.py

Elsewhere, as in CI, it is skipped.
"""

import sys
from pathlib import Path

import pytest

pytest.importorskip("onnxruntime")
pytest.importorskip("tokenizers")
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import evaluate_semantic_search as ev  # noqa: E402

TEXTS = [
    "The patient is unfit for work from 3 May to 10 May.",
    "Invoice number INV-2024-1234, total amount due 500 SEK, payable within 30 days of the invoice date.",
    "Either party may terminate this Agreement upon thirty days written notice to the other party. " * 4,
    "Ansökan om bygglov för ett uteserveringstält.",
]


@pytest.mark.parametrize("model,kind", [(m, k) for m in ev.MODELS for k in ("full", "int8")])
def test_a_passage_gets_the_same_vector_alone_and_with_others(model, kind):
    ev.set_attempt(2)
    try:
        enc = ev.encoder(model, kind)
    except SystemExit as missing:
        pytest.skip(str(missing))
    together = enc.passages(TEXTS)
    for i, text in enumerate(TEXTS):
        alone = enc.passages([text])[0]
        assert float(alone @ together[i]) > 1 - 1e-5
    assert np.allclose(np.linalg.norm(together, axis=1), 1, atol=1e-5)
