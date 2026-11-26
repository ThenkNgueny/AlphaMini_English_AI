"""Original RAG ZIP integration: FTS5/BM25 + cosine RRF and offline E5 contract."""
from __future__ import annotations

import json
from pathlib import Path
import sqlite3

import pytest

from src.rag.hybrid_fts import _fts_query, create_index, hybrid_rank
from src.rag.store import StoredVector
from src.rag.e5_embedder import E5SmallEmbedder, configured_embedder
from src.rag.kb_service import KBBackedRagService

SHA = "e" * 64
DID = "ds-" + SHA[:16]


def _chunks():
    return [
        dict(chunk_id="a", dataset_id=DID, grade=6, volume=2, unit=11,
             page=52, text="Reduce, reuse, recycle plastic bottles and paper."),
        dict(chunk_id="b", dataset_id=DID, grade=6, volume=2, unit=11,
             page=53, text="Learn English grammar and listening activities."),
        dict(chunk_id="c", dataset_id=DID, grade=6, volume=2, unit=11,
             page=54, text="Bring a reusable bag to school to protect nature."),
    ]


def test_fts5_bm25_rrf_prioritizes_matching_real_source(tmp_path):
    db = tmp_path / "rag.sqlite"
    create_index(db, _chunks())
    vectors = [
        StoredVector(id="a", book_id=DID, page=52, section_id="source-a",
                     text="Reduce, reuse, recycle plastic bottles and paper.",
                     vector=[1.0, 0.0]),
        StoredVector(id="b", book_id=DID, page=53, section_id="source-b",
                     text="Learn English grammar and listening activities.",
                     vector=[0.9, 0.1]),
        StoredVector(id="c", book_id=DID, page=54, section_id="source-c",
                     text="Bring a reusable bag to school to protect nature.",
                     vector=[0.0, 1.0]),
    ]
    hits = hybrid_rank(
        "recycle plastic bottles",
        db_path=db, items=vectors, query_vec=[1.0, 0.0],
        dataset_id=DID, grade=6, volume=2, unit=11, top_k=3,
    )
    assert hits[0].chunk_id == "a"
    assert hits[0].lexical_match is True
    assert hits[0].dense_score == pytest.approx(1.0)
    assert hits[0].score > 0
    assert len({h.chunk_id for h in hits}) == len(hits)
    with sqlite3.connect(db) as con:
        n = con.execute("select count(*) from rag_hybrid_fts").fetchone()[0]
        assert n == 3


def test_hybrid_filters_are_enforced_not_guessing_other_source(tmp_path):
    db = tmp_path / "rag.sqlite"
    create_index(db, _chunks())
    rows = [StoredVector(
        id=c["chunk_id"], book_id=DID, page=c["page"], section_id=c["chunk_id"],
        text=c["text"], vector=[1.0, 0.0],
    ) for c in _chunks()]
    with pytest.raises(ValueError, match="disagree"):
        hybrid_rank("recycle",db_path=db,items=rows,query_vec=[1.0, 0.0],
                    dataset_id=DID,grade=6,volume=1,unit=11,top_k=3)
    with pytest.raises(ValueError, match="disagree"):
        hybrid_rank("recycle",db_path=db,items=rows,query_vec=[1.0, 0.0],
                    dataset_id=DID,grade=6,volume=2,unit=10,top_k=3)


def test_rebuild_can_replace_opened_index_on_windows(tmp_path):
    db = tmp_path / "rag.sqlite"
    create_index(db, _chunks())
    rows = [StoredVector(
        id=c["chunk_id"],book_id=DID,page=c["page"],section_id=c["chunk_id"],
        text=c["text"],vector=[1.0,0.0],
    ) for c in _chunks()]
    hybrid_rank("reduce",db_path=db,items=rows,query_vec=[1.0,0.0],
                dataset_id=DID,grade=6,volume=2,unit=11,top_k=3)
    create_index(db,_chunks()[:2])
    with sqlite3.connect(db) as con:
        assert con.execute("select count(*) from rag_hybrid_fts").fetchone()[0] == 2


def test_fts_query_sanitizes_input_without_sql_injection():
    query = _fts_query('recycle"); DROP TABLE rag_hybrid_fts; --')
    assert "recycle" in query
    assert "DROP TABLE" not in query
    assert query.count('"') % 2 == 0
    assert _fts_query("cho biết tôi muốn hỏi") == ""
    assert '"vựng"' in _fts_query("Từ vựng Unit 11 lớp 6")


def test_optional_e5_is_not_claimed_or_downloaded_when_missing():
    assert configured_embedder("hash").dim == 256
    with pytest.raises(ValueError,match="hash hoặc e5"):
        configured_embedder("unknown")
    try:
        import sentence_transformers  # noqa: F401
    except ImportError:
        with pytest.raises(RuntimeError,match="Thiếu model E5 cục bộ"):
            configured_embedder("e5")
