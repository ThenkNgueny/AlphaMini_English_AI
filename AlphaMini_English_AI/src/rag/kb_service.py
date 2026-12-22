"""KB-backed RAG index that reuses AlphaMini's existing embedding/vector modules.

No duplicate ingestion. SourceBlock identity and KB Unit scope are preserved.
Index manifests are written last, after atomic chunk/vector replacements.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
from uuid import uuid4

from .embedder import Embedder, HashBagEmbedder
from .kb_adapter import KBChunk, KBDataReader, KBSource
from .store import StoredVector
from .hybrid_fts import create_index, hybrid_rank


@dataclass(frozen=True)
class KBHit:
    chunk_id: str
    dataset_id: str
    source_sha256: str
    source_graph: str
    grade: int
    volume: int
    unit: int
    page: int
    source_block_ids: tuple[str, ...]
    text: str
    score: float
    lexical_match: bool = False
    dense_score: float | None = None


@dataclass(frozen=True)
class KBRagIndex:
    dataset_id: str
    source_sha256: str
    grade: int
    volume: int
    unit: int | None
    chunks: int
    embedded: int
    reused: int
    stale_removed: int
    index_dir: Path


class KBBackedRagService:
    INDEX_VERSION = 3

    def __init__(
        self,
        *,
        reader: KBDataReader | None = None,
        rag_root: Path | None = None,
        embedder: Embedder | None = None,
    ) -> None:
        self.reader = reader or KBDataReader()
        if rag_root is None:
            from src.data_source import rag_root_for
            rag_root = rag_root_for(self.reader.datasets_root)
        self.rag_root = Path(rag_root)
        self.embedder = embedder or HashBagEmbedder()

    def _index_dir(self, source: KBSource, unit: int | None) -> Path:
        # Preserve the existing hash baseline index while isolating E5 vectors.
        # Never let an E5 sync silently overwrite an index built with hash-256.
        root = self.rag_root / source.dataset_id
        if type(self.embedder).__name__ == "E5SmallEmbedder":
            root = root / "e5"
        return root / ("all-units" if unit is None else f"unit-{unit:02d}")

    @staticmethod
    def _file_digest(path: Path) -> str:
        sha = sha256()
        with path.open("rb") as stream:
            for part in iter(lambda: stream.read(1024 * 1024), b""):
                sha.update(part)
        return sha.hexdigest()

    def _profile_digest(self, source: KBSource) -> str:
        sha = sha256()
        folder = self.reader.profiles_root / source.source_sha256
        for path in sorted(folder.glob("unit-*.json")):
            sha.update(path.name.encode("utf8"))
            sha.update(self._file_digest(path).encode("ascii"))
        return sha.hexdigest()

    @staticmethod
    def _read_jsonl(path: Path) -> list[dict]:
        if not path.exists():
            return []
        out = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                out.append(json.loads(line))
        return out

    @staticmethod
    def _atomic_jsonl(path: Path, rows: list[dict]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + "." + uuid4().hex + ".tmp")
        try:
            with temp.open("w", encoding="utf-8", newline="\n") as fh:
                for row in rows:
                    fh.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)

    @staticmethod
    def _atomic_json(path: Path, row: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + "." + uuid4().hex + ".tmp")
        try:
            temp.write_text(json.dumps(row, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)

    def sync_from_kb(
        self, grade: int, volume: int, *,
        unit: int | None = None,
        max_tokens: int = 120,
    ) -> KBRagIndex:
        source, chunks = self.reader.chunks(
            grade, volume, unit=unit, max_tokens=max_tokens,
        )
        folder = self._index_dir(source, unit)
        manifest_path = folder / "manifest.json"
        vector_path = folder / "vectors.jsonl"
        chunks_path = folder / "chunks.jsonl"
        hybrid_path = folder / "hybrid.sqlite"
        model = type(self.embedder).__name__
        dim = self.embedder.dim
        model_signature = getattr(self.embedder, "model_signature", f"{model}:{dim}")

        # Reuse embeddings only if the full embedder specification matches.
        # HashBagEmbedder's dimensionality is exposed; custom production
        # embedders must use a distinct class name to avoid stale vectors.
        prior_manifest = {}
        if manifest_path.is_file():
            try:
                prior_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                prior_manifest = {}
        compatible = (
            prior_manifest.get("index_version") == self.INDEX_VERSION
            and prior_manifest.get("dataset_id") == source.dataset_id
            and prior_manifest.get("source_sha256") == source.source_sha256
            and prior_manifest.get("grade") == grade
            and prior_manifest.get("volume") == volume
            and prior_manifest.get("unit") == unit
            and prior_manifest.get("embedder") == model
            and prior_manifest.get("dim") == dim
            and prior_manifest.get("model_signature") == model_signature
            and prior_manifest.get("max_tokens") == max_tokens
        )
        old: dict[str, dict] = {}
        if compatible and vector_path.is_file() and chunks_path.is_file():
            old_chunks = {r["chunk_id"]: r for r in self._read_jsonl(chunks_path)}
            for item in self._read_jsonl(vector_path):
                meta = old_chunks.get(item.get("id"))
                if (meta is not None
                        and item.get("text") == meta.get("text")
                        and len(item.get("vector") or ()) == dim
                        and item.get("book_id") == source.dataset_id):
                    old[item["id"]] = item

        entries: list[dict] = []
        newly: list[KBChunk] = []
        new_indices: list[int] = []
        reused = 0
        for chunk in chunks:
            previous = old.get(chunk.chunk_id)
            if previous and previous["text"] == chunk.text:
                entries.append(previous)
                reused += 1
            else:
                entries.append({})
                new_indices.append(len(entries) - 1)
                newly.append(chunk)

        if newly:
            embeddings = self.embedder.embed([chunk.text for chunk in newly])
            if len(embeddings) != len(newly):
                raise ValueError("Embedder trả số vector không khớp số chunk")
            for position, chunk, vector in zip(new_indices, newly, embeddings):
                if len(vector) != dim:
                    raise ValueError("Embedding sai số chiều")
                entries[position] = asdict(StoredVector(
                    id=chunk.chunk_id,
                    book_id=source.dataset_id,
                    page=chunk.page,
                    section_id=chunk.source_block_ids[0],
                    text=chunk.text,
                    vector=vector,
                ))

        ids = {c.chunk_id for c in chunks}
        stale_count = len(set(old) - ids)
        # Never alter the source KB Dataset/graphs; persist only to data/rag.
        self._atomic_jsonl(chunks_path, [c.to_dict() for c in chunks])
        self._atomic_jsonl(vector_path, entries)
        create_index(hybrid_path, [c.to_dict() for c in chunks])
        self._atomic_json(manifest_path, {
            "index_version": self.INDEX_VERSION,
            "authority": "physical_kb_dataset_only",
            "dataset_json_digest": self._file_digest(source.dataset_path),
            "unit_profiles_digest": self._profile_digest(source),
            "chunks_file_digest": self._file_digest(chunks_path),
            "vectors_file_digest": self._file_digest(vector_path),
            "hybrid_file_digest": self._file_digest(hybrid_path),
            "ranking": "sqlite_fts5_bm25_plus_cosine_rrf_k50",
            "dataset_id": source.dataset_id,
            "source_sha256": source.source_sha256,
            "source_graph": "urn:alphamini:kb-v3:source:" + source.source_sha256,
            "grade": grade, "volume": volume, "unit": unit,
            "embedder": model, "dim": dim, "model_signature": model_signature,
            "max_tokens": max_tokens,
            "chunk_count": len(chunks),
            "index_hash": sha256("\n".join(c.chunk_id for c in chunks).encode()).hexdigest(),
        })
        return KBRagIndex(
            dataset_id=source.dataset_id,
            source_sha256=source.source_sha256,
            grade=grade, volume=volume, unit=unit,
            chunks=len(chunks), embedded=len(newly), reused=reused,
            stale_removed=stale_count, index_dir=folder,
        )

    def search(
        self, question: str, *,
        grade: int, volume: int,
        unit: int | None = None, top_k: int = 5,
    ) -> list[KBHit]:
        """Read a built KB-derived index with strict source/book/Unit checks."""
        if not question.strip():
            return []
        if not 1 <= top_k <= 50:
            raise ValueError("top_k phải từ 1 đến 50")
        source = self.reader.registered_source(grade, volume)
        # Prefer the one-per-book canonical index and filter it by real Unit.
        # Legacy per-Unit indexes remain readable only for backward compatibility.
        shared = self._index_dir(source, None)
        index_unit = None if (shared / "manifest.json").is_file() else unit
        folder = self._index_dir(source, index_unit)
        manifest_path = folder / "manifest.json"
        if not manifest_path.is_file():
            raise FileNotFoundError("Chưa có index RAG từ KB; chạy sync_from_kb trước")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if (manifest.get("authority") != "physical_kb_dataset_only"
                or manifest.get("index_version") != self.INDEX_VERSION
                or manifest.get("dataset_id") != source.dataset_id
                or manifest.get("source_sha256") != source.source_sha256
                or manifest.get("grade") != grade
                or manifest.get("volume") != volume
                or manifest.get("unit") != index_unit
                or manifest.get("embedder") != type(self.embedder).__name__
                or manifest.get("dim") != self.embedder.dim
                or manifest.get("model_signature") != getattr(
                    self.embedder,"model_signature",
                    f"{type(self.embedder).__name__}:{self.embedder.dim}")
                or manifest.get("dataset_json_digest") != self._file_digest(source.dataset_path)
                or manifest.get("unit_profiles_digest") != self._profile_digest(source)
                or manifest.get("ranking") != "sqlite_fts5_bm25_plus_cosine_rrf_k50"
                or manifest.get("chunks_file_digest") != self._file_digest(folder / "chunks.jsonl")
                or manifest.get("vectors_file_digest") != self._file_digest(folder / "vectors.jsonl")
                or manifest.get("hybrid_file_digest") != self._file_digest(folder / "hybrid.sqlite")):
            raise ValueError("Index RAG không tương thích hoặc sai nguồn KB")
        records = self._read_jsonl(folder / "chunks.jsonl")
        vectors = self._read_jsonl(folder / "vectors.jsonl")
        if (manifest["chunk_count"] != len(records)
                or len(records) != len(vectors)
                or manifest["index_hash"] != sha256(
                    "\n".join(c["chunk_id"] for c in records).encode()
                ).hexdigest()):
            raise ValueError("Index RAG bị thay đổi hoặc không hoàn chỉnh")
        metadata = {r["chunk_id"]: r for r in records}
        for raw in vectors:
            if raw.get("id") not in metadata:
                raise ValueError("Vector không liên kết SourceBlock của KB")
        # The metadata filter must apply to BOTH dense and BM25 ranking.
        # Passing every book vector with a Unit-scoped FTS SQL query would
        # otherwise leak unrelated Units or trip the strict cross-index check.
        scoped_vectors = (vectors if unit is None or index_unit is not None else [
            v for v in vectors if metadata[v["id"]]["unit"] == unit
        ])
        if not scoped_vectors:
            return []
        by_vector_id = {v["id"]: v for v in scoped_vectors}
        if hasattr(self.embedder, "embed_query"):
            query_vector = self.embedder.embed_query([question])[0]
        else:
            query_vector = self.embedder.embed([question])[0]
        if len(query_vector) != self.embedder.dim:
            raise ValueError("Embedding truy vấn sai số chiều")
        rankings = hybrid_rank(
            question, db_path=folder / "hybrid.sqlite",
            items=[StoredVector(**v) for v in scoped_vectors],
            query_vec=query_vector, dataset_id=source.dataset_id,
            grade=grade, volume=volume, unit=unit, top_k=top_k,
        )
        hits: list[KBHit] = []
        for rank in rankings:
            hit = by_vector_id[rank.chunk_id]
            row = metadata[rank.chunk_id]
            if (row["source_sha256"] != source.source_sha256
                    or row["dataset_id"] != source.dataset_id
                    or row["grade"] != grade or row["volume"] != volume
                    or (unit is not None and row["unit"] != unit)
                    or row["source_graph"] != "urn:alphamini:kb-v3:source:" + source.source_sha256):
                raise ValueError("Phát hiện dữ liệu lẫn lớp/Unit/nguồn")
            hits.append(KBHit(
                chunk_id=rank.chunk_id, dataset_id=row["dataset_id"],
                source_sha256=row["source_sha256"], source_graph=row["source_graph"],
                grade=row["grade"], volume=row["volume"], unit=row["unit"],
                page=row["page"], source_block_ids=tuple(row["source_block_ids"]),
                text=hit["text"], score=rank.score,
                lexical_match=rank.lexical_match,
                dense_score=rank.dense_score,
            ))
        return hits


__all__ = ["KBBackedRagService", "KBRagIndex", "KBHit"]
