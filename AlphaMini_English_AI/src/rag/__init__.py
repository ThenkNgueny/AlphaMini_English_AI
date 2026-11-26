"""RAG domain — Phase 6 (Spec §19).

Layer chinh:
- chunker.py    : rule-based sentence chunking (max_tokens, overlap)
- embedder.py   : Embedder interface + HashBagEmbedder default
- store.py      : VectorStore interface + InMemoryStore default
- service.py    : RagService facade (build / load / query)

Theo rule 36.9 (khong hard-code LLM/VectorDB), Embedder/VectorStore
la interface, co the swap backend ma khong phai doi spec contract.
"""
from .chunker import Chunk, chunk_text, write_chunks_jsonl
from .embedder import Embedder, HashBagEmbedder, Vector, cosine
from .service import RagIndex, RagService
from .store import Hit, InMemoryStore, StoredVector, VectorStore
from .kb_adapter import KBChunk, KBDataReader, KBSource
from .kb_service import KBBackedRagService, KBHit, KBRagIndex
from .e5_embedder import E5SmallEmbedder, configured_embedder

__all__ = [
    # chunker
    "Chunk",
    "chunk_text",
    "write_chunks_jsonl",
    # embedder
    "Embedder",
    "HashBagEmbedder",
    "Vector",
    "cosine",
    # store
    "Hit",
    "InMemoryStore",
    "StoredVector",
    "VectorStore",
    # service
    "RagIndex",
    "RagService",
    "KBChunk", "KBDataReader", "KBSource",
    "KBBackedRagService", "KBHit", "KBRagIndex",
    "E5SmallEmbedder", "configured_embedder",
]
