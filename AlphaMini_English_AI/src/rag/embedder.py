"""RAG embedder — deterministic local hash-based embedding — Phase 6.

Theo rule 36.9 (khong hard-code LLM/VectorDB):
- Interface abstract: `Embedder.embed(texts) -> list[Vector]`.
- Default: `HashBagEmbedder` — deterministic, khong can internet,
  khong can model, chi phu thuoc hash + vocab thuong gap.
- Swap duoc: user co the thay bang OpenAI/SBERT/etc (rule 36.9).

Layer: src/rag/embedder.py
"""
from __future__ import annotations

import hashlib
import math
import re
from abc import ABC, abstractmethod
from typing import Sequence

Vector = list[float]

_TOKEN_RE = re.compile(r"[A-Za-zÀ-ỹ]+", re.UNICODE)


def _tokens(text: str) -> list[str]:
    return [t.lower() for t in _TOKEN_RE.findall(text or "")]


class Embedder(ABC):
    """Interface chung cho embedding backends."""

    dim: int

    @abstractmethod
    def embed(self, texts: Sequence[str]) -> list[Vector]:
        """Tra ve 1 vector embedding cho moi text trong batch."""


class HashBagEmbedder(Embedder):
    """Deterministic local hash-based embedding.

    Moi token duoc hash ve 1 trong `dim` buckets, moi bucket dem so lan.
    Vector L2-normalize de cosine similarity != inner product scaled.
    """

    dim = 256

    def __init__(self, dim: int = 256) -> None:
        if dim < 32:
            raise ValueError("dim phai >= 32 de tranh sai so")
        self.dim = dim

    def _bucket(self, token: str) -> int:
        h = hashlib.md5(token.encode("utf-8")).digest()
        return int.from_bytes(h[:4], "big") % self.dim

    def _vec(self, toks: list[str]) -> Vector:
        v = [0.0] * self.dim
        for t in toks:
            v[self._bucket(t)] += 1.0
        # L2-normalize
        norm = math.sqrt(sum(x * x for x in v))
        if norm > 0:
            v = [x / norm for x in v]
        return v

    def embed(self, texts: Sequence[str]) -> list[Vector]:
        return [self._vec(_tokens(t)) for t in texts]


def cosine(a: Vector, b: Vector) -> float:
    if len(a) != len(b):
        return 0.0
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    if na == 0 or nb == 0:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    return dot / (na * nb)


__all__ = ["Embedder", "HashBagEmbedder", "Vector", "cosine"]
