"""bge-m3 embeddings and bge-reranker-v2-m3 scores, on PyTorch and transformers alone.

Used by the embeddings service and by the CPU ingestion pipeline, so that a chunk and the
question that looks for it are always embedded by the same code.

FlagEmbedding, the models' own library, did this until its last version for transformers 4
(1.2.11). Its later versions cut every text at 512 tokens unless told otherwise, ignore the old
`device` argument without an error, and compute the first batch of every call twice. The service
needs two calculations from it: the normalised vector of the first token, and one relevance score
per pair. What is computed here matches 1.2.11, so knowledge bases embedded with it stay valid.

torch and transformers are imported on use: only the embeddings and CPU ingestion images have them.
"""

from __future__ import annotations

import os
from typing import Any

import numpy as np

EMBED_MODEL = "BAAI/bge-m3"
RERANK_MODEL = "BAAI/bge-reranker-v2-m3"

# Longer inputs are cut. Changing the first one changes the vectors of long chunks: re-ingest.
EMBED_MAX_TOKENS = 8192
RERANK_MAX_TOKENS = 512

# bge-m3's repository also holds an ONNX export as large as the model itself.
_UNUSED_FILES = ["onnx/*", "flax_model.msgpack", "rust_model.ot", "tf_model.h5"]


def model_dir(model: str) -> str:
    """The local directory of a model: a path as given, a HuggingFace id from the cache.

    transformers could take the id itself, but for a model without safetensors files (bge-m3) it
    then asks HuggingFace to convert it, in the background, on every start.
    """
    if os.path.isdir(model):
        return model
    from huggingface_hub import snapshot_download

    return snapshot_download(model, ignore_patterns=_UNUSED_FILES)


def _load(auto_class: Any, model: str, device: str, use_fp16: bool) -> tuple[Any, Any]:
    import torch
    from transformers import AutoTokenizer

    path = model_dir(model)
    # The precision is explicit: by default transformers 5 takes the one the weights were saved in.
    dtype = torch.float16 if use_fp16 else torch.float32
    loaded = auto_class.from_pretrained(path, dtype=dtype).to(device).eval()
    return AutoTokenizer.from_pretrained(path), loaded


class BGEEmbedder:
    """Dense vectors from bge-m3 or a fine-tuned copy of it (a sentence-transformers directory)."""

    def __init__(self, model: str = EMBED_MODEL, *, device: str = "cpu", use_fp16: bool = False):
        from transformers import AutoModel

        self._device = device
        self._tokenizer, self._model = _load(AutoModel, model, device, use_fp16)

    def encode(self, texts: list[str], batch_size: int = 8) -> dict[str, np.ndarray]:
        import torch

        batches = []
        for start in range(0, len(texts), batch_size):
            inputs = self._tokenizer(
                texts[start : start + batch_size],
                padding=True,
                truncation=True,
                max_length=EMBED_MAX_TOKENS,
                return_tensors="pt",
            ).to(self._device)
            with torch.inference_mode():
                first_token = self._model(**inputs).last_hidden_state[:, 0]
                vectors = torch.nn.functional.normalize(first_token.float(), dim=-1)
            batches.append(vectors.cpu().numpy())
        if not batches:
            return {"dense_vecs": np.empty((0, self._model.config.hidden_size), np.float32)}
        return {"dense_vecs": np.concatenate(batches)}


class BGEReranker:
    """Relevance of a document to a query, from 0 to 1."""

    def __init__(self, model: str = RERANK_MODEL, *, device: str = "cpu", use_fp16: bool = False):
        from transformers import AutoModelForSequenceClassification

        self._device = device
        self._tokenizer, self._model = _load(
            AutoModelForSequenceClassification, model, device, use_fp16
        )

    def compute_score(self, pairs: list[list[str]], batch_size: int = 256) -> list[float]:
        import torch

        scores: list[float] = []
        for start in range(0, len(pairs), batch_size):
            inputs = self._tokenizer(
                pairs[start : start + batch_size],
                padding=True,
                truncation=True,
                max_length=RERANK_MAX_TOKENS,
                return_tensors="pt",
            ).to(self._device)
            with torch.inference_mode():
                logits = self._model(**inputs).logits.view(-1).float()
            scores.extend(torch.sigmoid(logits).tolist())
        return scores
