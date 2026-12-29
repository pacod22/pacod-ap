"""Embeddings + reranking HTTP service.

Two backends, switched by EMBEDDINGS_BACKEND env var:

  - "bge"   (default): loads BAAI/bge-m3 + bge-reranker-v2-m3
            (app/core/bge.py). Real multilingual quality. Adds ~2-3GB RAM
            and a one-time model download on first start.

  - "hash"  deterministic hash-based embeddings and a simple lexical
            reranker. NO model downloads, fast, stable for unit tests.
            Quality is poor on real data — use only in CI.

Set EMBEDDINGS_BACKEND=hash to opt into the lightweight backend.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import os
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Lock
from typing import Protocol

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from app.core.bge import EMBED_MODEL, RERANK_MAX_TOKENS, BGEEmbedder, BGEReranker

# The pacod logging convention (pacod-stack/docs/LOGGING.md) from the standard library alone: the
# image carries app/core/log_schema.py but not structlog or the app's settings. APP_LOG_LEVEL,
# APP_LOG_FORMAT and SERVICE_NAME come from compose; uvicorn's lines go through it too.
from app.core.log_schema import configure_from_env

configure_from_env("pacod-embeddings")

_reload_lock = Lock()
_logger = logging.getLogger(__name__)

VECTOR_DIM = 1024  # match VectorStore


class EmbeddingBackend(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...
    async def rerank(self, query: str, documents: list[str]) -> list[float]: ...


# ---------- Hash backend (deterministic, no models) ----------


class HashBackend:
    """Deterministic embedding via SHA256-derived pseudo-random vectors,
    plus a tiny lexical reranker (Jaccard over word sets).

    The embeddings are normalized to unit length so cosine similarity is
    well-defined. They have no semantic meaning, but they ARE consistent —
    so retrieval is deterministic and tests are reproducible. For semantic
    behavior in dev, lean on the lexical reranker which actually compares
    surface forms.
    """

    @staticmethod
    def _vec_from_text(text: str) -> list[float]:
        # Build a 1024-dim vector by hashing slices of text into floats.
        out: list[float] = []
        i = 0
        seed = text.encode("utf-8")
        while len(out) < VECTOR_DIM:
            h = hashlib.sha256(seed + i.to_bytes(4, "little")).digest()
            for byte_pair_idx in range(0, len(h), 2):
                if len(out) >= VECTOR_DIM:
                    break
                # Map two bytes to a float in [-1, 1].
                val = int.from_bytes(h[byte_pair_idx : byte_pair_idx + 2], "little")
                out.append((val / 32767.5) - 1.0)
            i += 1
        # Normalize.
        norm = math.sqrt(sum(x * x for x in out)) or 1.0
        return [x / norm for x in out]

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._vec_from_text(t) for t in texts]

    @staticmethod
    def _tokens(text: str) -> set[str]:
        return {t.lower() for t in text.split() if len(t) > 2}

    async def rerank(self, query: str, documents: list[str]) -> list[float]:
        q = self._tokens(query)
        scores: list[float] = []
        for d in documents:
            dt = self._tokens(d)
            if not q or not dt:
                scores.append(0.0)
                continue
            inter = len(q & dt)
            union = len(q | dt) or 1
            scores.append(inter / union)
        return scores


# ---------- BGE backend (real multilingual models) ----------


def _resolve_device() -> str:
    """Pick the compute device. EMBEDDINGS_DEVICE=cpu|cuda forces it; auto (default)
    falls back to CUDA/ROCm when available, else CPU."""
    pref = os.environ.get("EMBEDDINGS_DEVICE", "auto").lower()
    if pref in ("cpu", "cuda"):
        return pref
    import torch

    return "cuda" if torch.cuda.is_available() else "cpu"


class ONNXReranker:
    """ONNX Runtime cross-encoder for the CPU path (RERANKER_BACKEND=onnx_int8).

    Loads the bge-reranker-v2-m3 ONNX model in the directory RERANKER_ONNX_PATH points at: the
    model file (model.onnx, or the only .onnx file there) and its tokenizer. Exporting and INT8
    quantization are an offline build step, done with optimum outside this image.

    Scores match BGEReranker: sigmoid over the single relevance logit.

    NOTE: requires hardware validation before production — INT8 can shift scores
    enough to change ordering; re-run `make eval` and compare MRR@10/Hit@10 to the
    fp32 baseline.
    """

    def __init__(self, path: str) -> None:
        import onnxruntime  # type: ignore
        from transformers import AutoTokenizer  # type: ignore

        model_file = self._model_file(Path(path))
        _logger.info("onnx_reranker_init path=%s", model_file)
        self._tokenizer = AutoTokenizer.from_pretrained(path)
        self._session = onnxruntime.InferenceSession(
            str(model_file), providers=["CPUExecutionProvider"]
        )
        self._input_names = [i.name for i in self._session.get_inputs()]
        # Smoke-test so a bad export surfaces at startup, not first request.
        if not self._score("test", ["test"]):
            raise RuntimeError("ONNX reranker smoke-test returned empty scores")

    @staticmethod
    def _model_file(path: Path) -> Path:
        if (path / "model.onnx").is_file():
            return path / "model.onnx"
        found = sorted(path.glob("*.onnx"))
        if len(found) != 1:
            names = ", ".join(f.name for f in found) or "none"
            raise RuntimeError(
                f"RERANKER_ONNX_PATH={path} needs a model.onnx or a single .onnx file, found: {names}"
            )
        return found[0]

    def _score(self, query: str, documents: list[str]) -> list[float]:
        pairs = [[query, d] for d in documents]
        inputs = self._tokenizer(
            pairs, padding=True, truncation=True, max_length=RERANK_MAX_TOKENS, return_tensors="np"
        )
        feed = {name: inputs[name].astype("int64") for name in self._input_names}
        logits = self._session.run(None, feed)[0].reshape(-1)
        return [1.0 / (1.0 + math.exp(-float(x))) for x in logits]

    async def rerank(self, query: str, documents: list[str]) -> list[float]:
        if not documents:
            return []
        return await asyncio.to_thread(self._score, query, documents)


class BGEBackend:
    """Real multilingual embeddings from bge-m3.

    The bi-encoder always runs on PyTorch (kept reloadable via /reload for the
    fine-tune hot-swap); so does the reranker by default, or it is an ONNX
    cross-encoder on the CPU path when RERANKER_BACKEND=onnx_int8.
    """

    def __init__(self, biencoder_path: str = EMBED_MODEL) -> None:
        device = _resolve_device()
        # fp16 halves memory and doubles throughput on GPU; keep fp32 on CPU
        # where fp16 has no hardware support.
        use_fp16 = device == "cuda"
        reranker_backend = os.environ.get("RERANKER_BACKEND", "flag").lower()
        onnx_path = os.environ.get("RERANKER_ONNX_PATH", "").strip()

        _logger.info(
            "bge_backend_init device=%s use_fp16=%s reranker_backend=%s",
            device,
            use_fp16,
            reranker_backend,
        )

        self._embedder = BGEEmbedder(biencoder_path, device=device, use_fp16=use_fp16)

        if reranker_backend == "onnx_int8" and not onnx_path:
            _logger.warning(
                "onnx_reranker_no_model_path using=pytorch_fp32 "
                "(set RERANKER_ONNX_PATH to a quantized dir for the INT8 speedup)"
            )
        if reranker_backend == "onnx_int8" and onnx_path:
            self._reranker: object = ONNXReranker(onnx_path)
            self._onnx_reranker = True
        else:
            # Score a pair now, so that a model that cannot run fails the start
            # with a clear error rather than the first request.
            reranker = BGEReranker(device=device, use_fp16=use_fp16)
            if not reranker.compute_score([["test", "test"]]):
                raise RuntimeError("Reranker smoke-test returned empty scores")
            self._reranker = reranker
            self._onnx_reranker = False

    async def embed(self, texts: list[str]) -> list[list[float]]:
        out = await asyncio.to_thread(
            lambda: self._embedder.encode(texts, batch_size=8)["dense_vecs"]
        )
        return [v.tolist() for v in out]

    async def rerank(self, query: str, documents: list[str]) -> list[float]:
        if not documents:
            return []
        if self._onnx_reranker:
            return await self._reranker.rerank(query, documents)  # type: ignore[attr-defined]
        pairs = [[query, d] for d in documents]
        scores = await asyncio.to_thread(
            lambda: self._reranker.compute_score(pairs)  # type: ignore[attr-defined]
        )
        return [float(s) for s in scores]


# ---------- App ----------


def _backend() -> EmbeddingBackend:
    name = os.environ.get("EMBEDDINGS_BACKEND", "bge").lower()
    if name == "hash":
        return HashBackend()
    return BGEBackend()


_BACKEND: EmbeddingBackend | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _BACKEND
    _BACKEND = _backend()
    yield


app = FastAPI(title="Embeddings + Reranker", lifespan=lifespan)

from app.core.metrics import setup_metrics  # noqa: E402 - after app creation

setup_metrics(app, "embeddings")


class EmbedRequest(BaseModel):
    texts: list[str]


class EmbedResponse(BaseModel):
    embeddings: list[list[float]]


class RerankRequest(BaseModel):
    query: str
    documents: list[str]


class RerankResponse(BaseModel):
    scores: list[float]


class ReloadRequest(BaseModel):
    biencoder_path: str  # local directory or HuggingFace model id


class ReloadResponse(BaseModel):
    status: str
    biencoder_path: str


@app.get("/health")
async def health() -> dict:
    return {
        "status": "ok",
        "backend": os.environ.get("EMBEDDINGS_BACKEND", "hash"),
        "dim": VECTOR_DIM,
    }


@app.post("/embed", response_model=EmbedResponse)
async def embed(req: EmbedRequest) -> EmbedResponse:
    assert _BACKEND is not None
    return EmbedResponse(embeddings=await _BACKEND.embed(req.texts))


@app.post("/rerank", response_model=RerankResponse)
async def rerank(req: RerankRequest) -> RerankResponse:
    assert _BACKEND is not None
    return RerankResponse(scores=await _BACKEND.rerank(req.query, req.documents))


@app.post("/reload", response_model=ReloadResponse)
async def reload_biencoder(req: ReloadRequest) -> ReloadResponse:
    """Hot-swap the bi-encoder weights.

    Only available for the "bge" backend. Reranker stays unchanged.
    Runs synchronously under a threading lock so concurrent reload requests
    queue rather than creating two BGEBackend instances simultaneously.
    """
    global _BACKEND
    if not isinstance(_BACKEND, BGEBackend):
        raise HTTPException(status_code=400, detail="reload only supported for bge backend")

    _logger.info("reload_requested path=%s", req.biencoder_path)

    def _do_reload() -> None:
        global _BACKEND
        with _reload_lock:
            _logger.info("reload_start path=%s", req.biencoder_path)
            new_backend = BGEBackend(biencoder_path=req.biencoder_path)
            _BACKEND = new_backend
            _logger.info("reload_complete path=%s", req.biencoder_path)

    await asyncio.to_thread(_do_reload)
    return ReloadResponse(status="ok", biencoder_path=req.biencoder_path)
