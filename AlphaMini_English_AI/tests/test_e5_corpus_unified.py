"""Single canonical E5 index per book, scoped unit search, and open-ended Unit profile."""
from __future__ import annotations

import json
from hashlib import sha256

from src.rag.kb_adapter import KBChunk, KBDataReader, KBSource
from src.rag.kb_service import KBBackedRagService
from src.rag.embedding_config import active_embedder_name, DEFAULT_BACKEND


class E5SmallEmbedder:
    """Tiny deterministic fake; no neural weights or network needed."""
    dim = 384
    model_signature = "unified-e5-index-test"

    def embed(self, texts):
        return [self._vector(text) for text in texts]

    def embed_query(self, texts):
        return [self._vector(text) for text in texts]

    def _vector(self, text):
        values = [0.0] * self.dim
        values[0 if "environment" in text.lower() else 1] = 1.0
        return values


class Reader:
    def __init__(self, source, chunks, profiles_root):
        self.source = source
        self.all_chunks = chunks
        self.profiles_root = profiles_root

    def registered_source(self, grade, volume):
        assert (grade, volume) == (6, 2)
        return self.source

    def chunks(self, grade, volume, *, unit=None, max_tokens=120):
        assert (grade, volume) == (6, 2)
        return self.source, [c for c in self.all_chunks if unit is None or c.unit == unit]


def _dummy(tmp_path):
    sha = "a" * 64
    source_path = tmp_path / "dataset.json"
    source_path.write_text('{"dataset_id":"ds-' + sha[:16] + '"}', encoding="utf-8")
    source = KBSource("ds-" + sha[:16], sha, 6, 2, source_path)
    chunks = []
    for i, (unit, text) in enumerate(
        [(11, "recycle bags to protect the environment"),
         (12, "learn grammar and use the classroom")], 1
    ):
        digest = sha256(text.encode("utf-8")).hexdigest()
        chunks.append(KBChunk(
            chunk_id=f"chunk-{i}", dataset_id=source.dataset_id,
            source_sha256=sha, source_graph="urn:alphamini:kb-v3:source:" + sha,
            grade=6, volume=2, unit=unit, page=70 + i,
            source_block_ids=(f"block-{i}",), text=text, content_hash=digest,
        ))
    return Reader(source, chunks, tmp_path / "profiles")


def test_one_shared_e5_index_provides_strict_unit_isolation(tmp_path):
    reader = _dummy(tmp_path)
    service = KBBackedRagService(reader=reader, rag_root=tmp_path / "rag",
                                 embedder=E5SmallEmbedder())
    index = service.sync_from_kb(6, 2, unit=None)
    assert index.chunks == 2
    assert (index.index_dir / "manifest.json").exists()
    assert index.index_dir.name == "all-units"
    assert index.index_dir.parent.name == "e5"
    first = service.search("environment", grade=6, volume=2, unit=11, top_k=5)
    second = service.search("environment", grade=6, volume=2, unit=12, top_k=5)
    assert [h.chunk_id for h in first] == ["chunk-1"]
    assert [h.chunk_id for h in second] == ["chunk-2"]
    assert first[0].source_block_ids == ("block-1",)
    assert second[0].page == 72
    assert all(h.source_sha256 == "a" * 64 for h in first + second)


def test_legacy_unit_index_still_readable_without_shared_index(tmp_path):
    reader = _dummy(tmp_path)
    service = KBBackedRagService(reader=reader, rag_root=tmp_path / "rag",
                                 embedder=E5SmallEmbedder())
    service.sync_from_kb(6, 2, unit=11)
    assert [h.unit for h in service.search("environment", grade=6, volume=2, unit=11)] == [11]


def test_open_ended_last_unit_uses_verified_last_with_text(tmp_path):
    sha = "b" * 64
    folder = tmp_path / sha
    folder.mkdir()
    (folder / "unit-12.json").write_text(json.dumps({
        "grade": 8, "volume": 1, "unit": 12,
        "source_graph": "urn:alphamini:kb-v3:source:" + sha,
        "pdf_pages": {"start": 125, "exclusive_end": 99999, "last_with_text": 139}
    }), encoding="utf-8")
    reader = KBDataReader(profiles_root=tmp_path)
    source = KBSource("ds-" + sha[:16], sha, 8, 1, tmp_path / "unused.json")
    found = reader._unit_pages(source)
    assert list(found) == list(range(125, 140))
    assert set(found.values()) == {12}


def test_one_production_backend_default(monkeypatch):
    monkeypatch.delenv("ALPHAMINI_RAG_EMBEDDER", raising=False)
    assert DEFAULT_BACKEND == "e5"
    assert active_embedder_name() == "e5"
    monkeypatch.setenv("ALPHAMINI_RAG_EMBEDDER", "hash")
    assert active_embedder_name() == "hash"
