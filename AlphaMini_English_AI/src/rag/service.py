"""RAG service facade — Phase 6 (Spec §19).

Layer chinh Spec §19:
    Document Chunking
    -> Embedding
    -> Vector Store
    -> Query Top-k
    -> TEXT OUTPUT.

Doc sources: data/structured/<book_id>/{units,lessons,exercises,vocabulary,
grammar}.jsonl (Pha 2 da co).

Layer: src/rag/service.py
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

from .chunker import Chunk, chunk_text, write_chunks_jsonl
from .embedder import Embedder, HashBagEmbedder, Vector
from .store import Hit, InMemoryStore, StoredVector, VectorStore

log = logging.getLogger(__name__)

# Structured files that co raw_text/text de chunk
_STRUCTURED_FILES = (
    "units.jsonl",
    "lessons.jsonl",
    "exercises.jsonl",
    "vocabulary.jsonl",
    "grammar.jsonl",
)


@dataclass
class RagIndex:
    book_id: str
    n_chunks: int
    n_vectors: int
    rag_root: Path
    embedder: str
    dim: int
    files: list[str] = field(default_factory=list)


class RagService:
    """Facade RAG.

    Args:
        structured_root: thu muc cha data/structured/<book_id>.
        rag_root: thu muc output data/rag/<book_id>.
        embedder: instance Embedder (default HashBagEmbedder dim=256).
        store: instance VectorStore (default InMemoryStore).
    """

    def __init__(
        self,
        structured_root: Path,
        rag_root: Path,
        embedder: Embedder | None = None,
        store: VectorStore | None = None,
    ) -> None:
        self.structured_root = Path(structured_root)
        self.rag_root = Path(rag_root)
        self.embedder = embedder or HashBagEmbedder()
        self.store = store or InMemoryStore()

    # ----- KB-authoritative source path (preferred for AlphaMini) -----
    def build_from_kb(self, grade: int, volume: int, *, unit: int | None = None,
                      max_tokens: int = 120):
        """Use the validated KB Dataset JSON; never read RAG's old raw input.

        Legacy build(book_id) is retained only for compatibility with older
        local code. New integrations must call this KB-authoritative method.
        """
        from .kb_service import KBBackedRagService
        return KBBackedRagService(
            rag_root=None if self.rag_root.resolve()==Path("data/rag").resolve() else self.rag_root / "kb", embedder=self.embedder,
        ).sync_from_kb(grade, volume, unit=unit, max_tokens=max_tokens)

    def query_from_kb(self, grade: int, volume: int, question: str, *,
                      unit: int | None = None, top_k: int = 5):
        """Search the matching KB-bound RAG index, returning source IDs."""
        from .kb_service import KBBackedRagService
        return KBBackedRagService(
            rag_root=None if self.rag_root.resolve()==Path("data/rag").resolve() else self.rag_root / "kb", embedder=self.embedder,
        ).search(question, grade=grade, volume=volume, unit=unit, top_k=top_k)

    # ----- build -----

    def build(self, book_id: str) -> RagIndex:
        book_dir = self.structured_root / book_id
        if not book_dir.exists():
            log.warning("Structured data khong ton tai cho %s: %s", book_id, book_dir)
            return RagIndex(
                book_id=book_id,
                n_chunks=0,
                n_vectors=0,
                rag_root=self.rag_root / book_id,
                embedder=type(self.embedder).__name__,
                dim=self.embedder.dim,
                files=[],
            )

        chunks, files_used = self._collect_chunks(book_id, book_dir)
        if not chunks:
            return RagIndex(
                book_id=book_id,
                n_chunks=0,
                n_vectors=0,
                rag_root=self.rag_root / book_id,
                embedder=type(self.embedder).__name__,
                dim=self.embedder.dim,
                files=files_used,
            )

        # Embed
        vectors = self.embedder.embed([c.text for c in chunks])
        items = [
            StoredVector(
                id=c.chunk_id,
                book_id=c.book_id,
                page=c.page,
                section_id=c.section_id,
                text=c.text,
                vector=vec,
            )
            for c, vec in zip(chunks, vectors)
        ]
        self.store.add(items)

        # Persist
        out = self.rag_root / book_id
        out.mkdir(parents=True, exist_ok=True)
        write_chunks_jsonl(chunks, out / "chunks.jsonl")
        self.store.save(out / "vectors.jsonl")
        manifest = {
            "book_id": book_id,
            "n_chunks": len(chunks),
            "n_vectors": len(items),
            "embedder": type(self.embedder).__name__,
            "dim": self.embedder.dim,
            "files": files_used,
        }
        (out / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        log.info("RAG built: %s chunks=%d vectors=%d", book_id, len(chunks), len(items))

        return RagIndex(
            book_id=book_id,
            n_chunks=len(chunks),
            n_vectors=len(items),
            rag_root=out,
            embedder=type(self.embedder).__name__,
            dim=self.embedder.dim,
            files=files_used,
        )

    def load(self, book_id: str) -> bool:
        """Load existing RAG index tu data/rag/<book_id>/vectors.jsonl."""
        path = self.rag_root / book_id / "vectors.jsonl"
        if not path.exists():
            return False
        self.store.load(path)
        return True

    # ----- query -----

    def query(self, book_id: str, question: str, top_k: int = 5) -> list[Hit]:
        if not self.store or len(self.store) == 0:  # type: ignore[arg-type]
            self.load(book_id)
        if len(self.store) == 0:  # type: ignore[arg-type]
            return []
        vec = self.embedder.embed([question])[0]
        hits = self.store.query(vec, top_k=top_k)
        # Filter theo book_id neu store co nhieu book (trong truong hop nay la in-memory 1 book)
        return [h for h in hits if h.book_id == book_id or h.book_id.startswith(book_id[:6])]

    # ----- helpers -----

    def _collect_chunks(
        self, book_id: str, book_dir: Path
    ) -> tuple[list[Chunk], list[str]]:
        chunks: list[Chunk] = []
        files_used: list[str] = []
        for fname in _STRUCTURED_FILES:
            fpath = book_dir / fname
            if not fpath.exists():
                continue
            files_used.append(fname)
            with fpath.open("r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    text = (rec.get("raw_text") or rec.get("text") or "").strip()
                    if not text:
                        continue
                    page = int(rec.get("page_number") or rec.get("page") or 0)
                    section_id = (
                        rec.get("canonical_key")
                        or rec.get("stable_key")
                        or rec.get("instance")
                        or ""
                    )
                    chunks.extend(
                        chunk_text(
                            book_id=book_id,
                            page=page,
                            section_id=section_id,
                            text=text,
                        )
                    )
        return chunks, files_used


__all__ = ["RagService", "RagIndex"]
