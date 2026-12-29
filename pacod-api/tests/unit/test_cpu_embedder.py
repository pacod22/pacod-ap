"""The inline CPU embedder, and the versions it shares with the embeddings service."""

from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import pytest

from app.core import bge
from ingestion.cpu_embedder import CpuEmbedder

DOCKER = Path(__file__).resolve().parents[2] / "docker"


@pytest.mark.asyncio
class TestCpuEmbedder:
    async def test_loads_once_and_returns_plain_lists(self, monkeypatch):
        embedder = MagicMock()
        embedder.return_value.encode.return_value = {"dense_vecs": np.ones((2, 4), np.float32)}
        monkeypatch.setattr(bge, "BGEEmbedder", embedder)

        cpu = CpuEmbedder()
        assert await cpu.embed(["a", "b"]) == [[1.0] * 4] * 2
        await cpu.embed(["a", "b"])

        embedder.assert_called_once_with("BAAI/bge-m3", use_fp16=False, device="cpu")

    async def test_no_texts_loads_no_model(self, monkeypatch):
        embedder = MagicMock()
        monkeypatch.setattr(bge, "BGEEmbedder", embedder)
        assert await CpuEmbedder().embed([]) == []
        embedder.assert_not_called()


@pytest.mark.skipif(not DOCKER.is_dir(), reason="the Dockerfiles are not in the images")
@pytest.mark.parametrize("package", ["torch", "transformers"])
def test_questions_and_chunks_are_embedded_with_the_same_version(package):
    """One image embeds the questions, the other the chunks they are compared with."""
    versions = [
        re.findall(rf"\b{package}==([\w.]+)", (DOCKER / name).read_text())
        for name in ("embeddings.Dockerfile", "ingestion_cpu.Dockerfile")
    ]
    assert len(versions[0]) == 1
    assert versions[0] == versions[1]
