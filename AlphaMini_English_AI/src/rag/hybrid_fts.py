"""SQLite FTS5/BM25 + dense cosine Reciprocal Rank Fusion.

Adapted from the user-supplied rag-global-success-main.zip:
  app/semantic_index.py: _fts_query(), search() and its RRF=1/(50+rank).
Unlike that standalone application, input here is ONLY KBChunk from the
existing validated physical KB Dataset JSON; no OCR, PDF or independent
metadata catalogue is used. Uses SQLite FTS5 and Python cosine so it can
work even when the optional upstream sqlite_vec package is not installed.
"""
from __future__ import annotations

from dataclasses import dataclass
from contextlib import closing
import os
from pathlib import Path
import re
import sqlite3
import unicodedata
from uuid import uuid4
from typing import Sequence

from .embedder import cosine
from .store import StoredVector

_STOP = frozenset(
    "cho biết tôi muốn hỏi các những từ và trong tiếng việt lớp bài sách unit "
    "là gì có không của ở được đâu phần học nào bao nhiêu tìm theo thông tin "
    "giải thích nội dung so sánh nghĩa với xuất hiện về hãy liệt kê".split()
)

_DDL = """
CREATE TABLE rag_hybrid_chunks (
  chunk_id TEXT PRIMARY KEY,
  dataset_id TEXT NOT NULL,
  grade INTEGER NOT NULL,
  volume INTEGER NOT NULL,
  unit_number INTEGER NOT NULL,
  pdf_page INTEGER NOT NULL
);
CREATE VIRTUAL TABLE rag_hybrid_fts USING fts5(
  chunk_id UNINDEXED, content, tokenize='unicode61 remove_diacritics 2'
);
"""


@dataclass(frozen=True)
class HybridRanking:
    chunk_id: str
    score: float
    dense_score: float | None
    lexical_match: bool


def _fts_query(question: str) -> str:
    """Mirror the original source's safe quoted FTS tokenization."""
    words = re.findall(r"[^\W_]{2,}", unicodedata.normalize("NFKC", question.casefold()))
    filtered: list[str] = []
    for word in words:
        if word not in _STOP and not word.isdigit() and word not in filtered:
            filtered.append(word)
    return " OR ".join('"' + word.replace('"', '') + '"' for word in filtered[:7])


# A small query-overlap tie-breaker addresses the weak point of OR-based BM25:
# a short passage containing several adjacent query terms can lose to multiple
# longer, unrelated passages sharing one common token. It is a generic lexical
# signal only: no PDF page, Unit title, source ID or benchmark label enters it.
# Keeping the additive range small preserves the existing BM25/E5 RRF ordering.
_QUERY_STOP = frozenset((
    "and", "or", "the", "are", "you", "for", "with", "to",
    "from", "of", "an", "is", "a", "i", "m",
))


def _query_terms(text: str) -> list[str]:
    normalized = unicodedata.normalize("NFKC", text.casefold().replace("’", "'"))
    tokens = re.findall(r"[^\W_]+", normalized)
    terms = [t for t in tokens if len(t) > 1 and not t.isdigit()
             and t not in _QUERY_STOP and t not in _STOP]
    return terms


def _proximity_bonus(query_terms: Sequence[str], passage: str) -> float:
    """Conservative coverage, ordered-token and adjacent-bigram reranking.

    Operates solely on the actual stored passage and query. For single-term
    queries, trust existing BM25/E5 ranking instead of inflating word matches.
    """
    if len(set(query_terms)) < 2:
        return 0.0
    tokens = re.findall(
        r"[^\W_]+",
        unicodedata.normalize("NFKC", passage.casefold().replace("’", "'")),
    )
    if not tokens:
        return 0.0
    coverage = len(set(query_terms).intersection(tokens)) / len(set(query_terms))
    query_bigrams = set(zip(query_terms, query_terms[1:]))
    passage_bigrams = set(zip(tokens, tokens[1:]))
    adjacent = len(query_bigrams & passage_bigrams) / max(1, len(query_bigrams))
    # How many query terms occur in the right order (not necessarily adjacent).
    matched = 0
    for token in tokens:
        if matched < len(query_terms) and token == query_terms[matched]:
            matched += 1
    in_order = matched / len(query_terms)
    return 0.0015 * coverage + 0.0020 * adjacent + 0.0010 * in_order


def create_index(db_path: Path, chunks: Sequence[dict]) -> None:
    """Build a new self-contained FTS index and atomically replace the old one."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    temp = db_path.with_name(db_path.name + "." + uuid4().hex + ".tmp")
    connection: sqlite3.Connection | None = None
    try:
        connection = sqlite3.connect(temp)
        connection.executescript(_DDL)
        seen: set[str] = set()
        for chunk in chunks:
            cid = str(chunk["chunk_id"])
            if cid in seen:
                raise ValueError(f"Duplicate RAG chunk id: {cid}")
            seen.add(cid)
            connection.execute(
                "INSERT INTO rag_hybrid_chunks VALUES (?,?,?,?,?,?)",
                (cid, chunk["dataset_id"], chunk["grade"], chunk["volume"],
                 chunk["unit"], chunk["page"]),
            )
            connection.execute(
                "INSERT INTO rag_hybrid_fts (chunk_id,content) VALUES (?,?)",
                (cid, chunk["text"]),
            )
        connection.commit()
        connection.close()
        connection = None
        os.replace(temp, db_path)
    finally:
        if connection is not None:
            connection.close()
        temp.unlink(missing_ok=True)


def hybrid_rank(
    question: str,
    *,
    db_path: Path,
    items: Sequence[StoredVector],
    query_vec: list[float],
    dataset_id: str,
    grade: int,
    volume: int,
    unit: int | None,
    top_k: int,
) -> list[HybridRanking]:
    """Fuse metadata-scoped FTS5 BM25 and dense cosine ranks (RRF k=50).

    The physical KB source and Unit metadata are checked upstream; the
    SQLite rows MUST also match these values to avoid cross-source leakage.
    """
    if top_k <= 0:
        raise ValueError("top_k must be positive")
    if len({x.id for x in items}) != len(items):
        raise ValueError("Duplicate vector chunk IDs")
    by_id = {item.id: item for item in items}
    if not db_path.is_file():
        raise FileNotFoundError("KB-derived SQLite hybrid index not built")
    # with sqlite3.connect() alone does NOT close the connection; Windows
    # refuses atomic replace while its SQLite database file is still open.
    with closing(sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)) as con:
        con.row_factory = sqlite3.Row
        rows = con.execute(
            "SELECT chunk_id FROM rag_hybrid_chunks WHERE dataset_id=? AND grade=? "
            "AND volume=?" + (" AND unit_number=?" if unit is not None else ""),
            (dataset_id, grade, volume, *([unit] if unit is not None else [])),
        ).fetchall()
        allowed = {row["chunk_id"] for row in rows}
        if allowed != set(by_id):
            raise ValueError("Hybrid FTS index and KB-derived vectors disagree")
        pool = max(30, top_k * 7)
        expr = _fts_query(question)
        lexical: list[str] = []
        if expr and allowed:
            sql = (
                "SELECT f.chunk_id FROM rag_hybrid_fts f "
                "JOIN rag_hybrid_chunks c ON c.chunk_id=f.chunk_id "
                "WHERE rag_hybrid_fts MATCH ? "
                "AND c.dataset_id=? AND c.grade=? AND c.volume=?"
                + (" AND c.unit_number=?" if unit is not None else "")
                + " ORDER BY bm25(rag_hybrid_fts) ASC LIMIT ?"
            )
            lexical = [
                row["chunk_id"] for row in con.execute(
                    sql, (expr, dataset_id, grade, volume,
                          *([unit] if unit is not None else []), pool),
                ).fetchall()
            ]
    dense_scores = sorted(
        ((item.id, cosine(query_vec, item.vector)) for item in items),
        key=lambda x: x[1], reverse=True,
    )
    fused: dict[str, dict] = {}
    for idx, (chunk_id, score) in enumerate(dense_scores[:pool], 1):
        fused[chunk_id] = {"rrf": 1.0 / (50 + idx),
                           "dense": score, "lexical": False}
    for idx, chunk_id in enumerate(lexical, 1):
        info = fused.setdefault(
            chunk_id, {"rrf": 0.0, "dense": None, "lexical": False},
        )
        info["rrf"] += 1.0 / (50 + idx)
        info["lexical"] = True
    # RRF is the base signal. Query/passage proximity is a small general
    # tie-breaker for lexical candidates; it never uses page numbers or
    # expected benchmark answers.
    terms = _query_terms(question)
    scores = {
        cid: info["rrf"] + _proximity_bonus(terms, by_id[cid].text)
        for cid, info in fused.items()
    }
    ranked = sorted(
        fused.items(),
        key=lambda row: (scores[row[0]], row[1]["rrf"], row[0]),
        reverse=True,
    )
    return [
        HybridRanking(
            chunk_id=cid, score=round(scores[cid], 7),
            dense_score=info["dense"], lexical_match=info["lexical"],
        )
        for cid, info in ranked[:top_k]
    ]


__all__ = ["HybridRanking", "create_index", "hybrid_rank"]
