"""Embedders. The model is a config value; a change of name or dim forces a re-embed."""

from __future__ import annotations

import hashlib
import re
from typing import Protocol

import numpy as np

DEFAULT_MODEL = "BAAI/bge-small-en-v1.5"


class Embedder(Protocol):
    name: str
    dim: int

    def embed(self, texts: list[str]) -> np.ndarray: ...

    def embed_query(self, text: str) -> np.ndarray: ...


class FastEmbedder:
    """FastEmbed/ONNX on CPU. Imported lazily so tests and BM25-only use need no model."""

    def __init__(self, name: str = DEFAULT_MODEL):
        from fastembed import TextEmbedding

        self.name = name
        self._m = TextEmbedding(name)
        self.dim = len(next(iter(self._m.embed(["probe"]))))

    def embed(self, texts):
        return np.asarray(list(self._m.embed(texts)), dtype=np.float32)

    def embed_query(self, text):
        return np.asarray(next(iter(self._m.query_embed([text]))), dtype=np.float32)


class HashEmbedder:
    """Deterministic bag-of-hashed-words embedder for unit tests (no model, no network)."""

    def __init__(self, dim: int = 64):
        self.name = f"hash-{dim}"
        self.dim = dim

    def _one(self, text: str) -> np.ndarray:
        v = np.zeros(self.dim, dtype=np.float32)
        for tok in re.findall(r"\w+", text.lower()):
            h = int(hashlib.md5(tok.encode()).hexdigest(), 16)
            v[h % self.dim] += 1.0 if (h >> 8) & 1 else -1.0
        n = np.linalg.norm(v)
        return v / n if n else v

    def embed(self, texts):
        return np.stack([self._one(t) for t in texts]) if texts else np.zeros((0, self.dim), np.float32)

    def embed_query(self, text):
        return self._one(text)
