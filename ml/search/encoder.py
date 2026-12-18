"""Text to vectors with a sentence-embedding model in ONNX format, on the CPU.

Needs `onnxruntime`, `tokenizers` and `numpy`, not PyTorch. The vectors are the mean of the
model's token outputs over the real (unpadded) tokens, scaled to length 1, as both candidate
models were trained (their `1_Pooling/config.json`), so a dot product is the cosine similarity.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class ModelSpec:
    name: str  # Hugging Face repository
    revision: str
    max_tokens: int  # the model's own limit (sentence_bert_config.json)
    query_prefix: str = ""
    passage_prefix: str = ""


E5_SMALL = ModelSpec("intfloat/multilingual-e5-small", "614241f622f53c4eeff9890bdc4f31cfecc418b3",
                     512, "query: ", "passage: ")
MINILM = ModelSpec("sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
                   "e8f8c211226b894fcb81acc59f3b34ba3efd5f42", 128)


class Encoder:
    def __init__(self, spec: ModelSpec, model_dir: Path, onnx_file: str, *, threads: int | None = None,
                 batch: int = 32):
        """`batch`: passages per model call. Use 1 for 8-bit files: they scale their numbers per call,
        so a passage's vector would otherwise depend on the passages computed with it."""
        import onnxruntime
        from tokenizers import Padding, Tokenizer, Truncation

        self.spec = spec
        self.onnx_file = onnx_file
        self.batch = batch
        tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        pad = "<pad>"  # both candidates use XLM-R's vocabulary
        pad_id = tokenizer.compile().token_to_id(pad)
        if pad_id is None:
            raise ValueError(f"{spec.name}: no {pad} token")
        tokenizer.truncation = Truncation(spec.max_tokens)
        tokenizer.padding = Padding(pad_id=pad_id, pad_token=pad)  # to the longest in a batch
        self.tokenizer = tokenizer.compile()
        options = onnxruntime.SessionOptions()
        if threads:
            options.intra_op_num_threads = threads
        self.session = onnxruntime.InferenceSession(str(model_dir / onnx_file), options,
                                                    providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.session.get_inputs()}

    def _encode(self, texts: list[str]) -> np.ndarray:
        enc = self.tokenizer.encode_batch(texts)
        ids = np.array([e.ids for e in enc], dtype=np.int64)
        mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
        feed = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in self.inputs:
            feed["token_type_ids"] = np.zeros_like(ids)
        tokens = self.session.run(None, feed)[0]  # (batch, tokens, dim)
        m = mask[:, :, None].astype(np.float32)
        mean = (tokens * m).sum(1) / np.maximum(m.sum(1), 1e-9)
        return (mean / np.linalg.norm(mean, axis=1, keepdims=True)).astype(np.float32)

    def passages(self, texts: list[str]) -> np.ndarray:
        texts = [self.spec.passage_prefix + t for t in texts]
        batch = self.batch
        parts = [self._encode(texts[i:i + batch]) for i in range(0, len(texts), batch)]
        return np.concatenate(parts) if parts else np.zeros((0, 384), np.float32)

    def query(self, text: str) -> np.ndarray:
        return self._encode([self.spec.query_prefix + text])[0]
