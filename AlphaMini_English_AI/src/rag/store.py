"""RAG vector store — in-memory cosine top-k — Phase 6.

Theo rule 36.9 (khong hard-code LLM/VectorDB):
- Interface abstract: `VectorStore.add / query`.
- Default: `InMemoryStore` luu trong RAM, persistence JSONL.
- Swap duoc: FAISS, Chroma, Milvus (Phase 6 chi can in-memory cho local).

Layer: src/rag/store.py
"""
from __future__ import annotations

import json
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Sequence

from .embedder import Vector, cosine


@dataclass
class StoredVector:
    id: str
    book_id: str
    page: int
    section_id: str
    text: str
    vector: Vector


@dataclass
class Hit:
    id: str
    book_id: str
    page: int
    section_id: str
    text: str
    score: float


class VectorStore(ABC):
    @abstractmethod
    def add(self, items: Sequence[StoredVector]) -> None: ...

    @abstractmethod
    def query(self, vec: Vector, top_k: int = 5) -> list[Hit]: ...

    @abstractmethod
    def save(self, path: Path) -> None: ...

    @abstractmethod
    def load(self, path: Path) -> None: ...


class InMemoryStore(VectorStore):
    """In-memory cosine-similarity store, persistence JSONL."""

    def __init__(self) -> None:
        self._items: list[StoredVector] = []

    def add(self, items: Sequence[StoredVector]) -> None:
        self._items.extend(items)

    def query(self, vec: Vector, top_k: int = 5) -> list[Hit]:
        scored: list[Hit] = []
        for it in self._items:
            s = cosine(vec, it.vector)
            scored.append(
                Hit(
                    id=it.id,
                    book_id=it.book_id,
                    page=it.page,
                    section_id=it.section_id,
                    text=it.text,
                    score=s,
                )
            )
        scored.sort(key=lambda h: h.score, reverse=True)
        return scored[:top_k]

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as f:
            for it in self._items:
                f.write(json.dumps(asdict(it), ensure_ascii=False) + "\n")

    def load(self, path: Path) -> None:
        if not path.exists():
            return
        self._items.clear()
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                d = json.loads(line)
                self._items.append(StoredVector(**d))

    def __len__(self) -> int:
        return len(self._items)


__all__ = [
    "StoredVector",
    "Hit",
    "VectorStore",
    "InMemoryStore",
]
