"""Learner-friendly read-only search over source-grounded Global Success RDF.

The existing advanced /api/mapping/search endpoint remains unchanged.
No free-form SPARQL, regex, arbitrary graph URI, external host or RDF writes.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from src.ingestion.grade_collections import build_collections
from src.kb.fuseki_client import FusekiClient
from src.kb.publication_guard import PRODUCTION_DATASET
from src.question_answering.grade_collection_scope import (
    SOURCE_GRAPH_PREFIX_V3,
    build_v3_graph_index,
)
from src.question_answering.graph_scope import BookIndex

_OFFICIAL_SOURCES_PATH = Path("data/collections/official_sources.json")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_RES_NS = "https" + "://alphamini.edu.vn/resource/"

KINDS = {
    "all": "Tất cả",
    "vocabulary": "Từ vựng",
    "grammar": "Ngữ pháp",
    "sentence_pattern": "Mẫu câu",
    "example_sentence": "Câu ví dụ",
    "exercise": "Bài tập",
    "instruction": "Hướng dẫn",
    "dialogue": "Hội thoại",
}


def _literal(value: str) -> str:
    """Quote user text only as a SPARQL string literal."""
    return ('"' + value.replace("\\", "\\\\").replace('"', '\\"')
            .replace("\r", " ").replace("\n", " ").replace("\t", " ") + '"')


def _load_candidate_books(grade: int | None, volume: int | None) -> dict[str, BookIndex]:
    candidates: dict[str, BookIndex] = {}
    try:
        index = build_v3_graph_index(build_collections())
        for graph, books in index.dataset_books.items():
            for book in books:
                if (grade is None or book.grade == grade) and (volume is None or book.volume == volume):
                    candidates[graph] = book
                    break
        return candidates
    except FileNotFoundError:
        pass

    # Fallback when data/datasets is absent on disk: use the pinned
    # official_sources.json inventory matching the live Fuseki source graphs.
    if not _OFFICIAL_SOURCES_PATH.is_file():
        return candidates
    try:
        payload = json.loads(_OFFICIAL_SOURCES_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return candidates
    if payload.get("schema_version") != 1 or payload.get("series") != "GlobalSuccess":
        return candidates
    for item in payload.get("sources", []):
        sha = str(item.get("source_sha256", "")).lower()
        if not _SHA256_RE.match(sha):
            continue
        try:
            item_grade = int(item["grade"])
            item_volume = int(item["volume"])
        except (KeyError, TypeError, ValueError):
            continue
        if (grade is not None and item_grade != grade) or (volume is not None and item_volume != volume):
            continue
        graph = SOURCE_GRAPH_PREFIX_V3 + sha
        candidates[graph] = BookIndex(
            uri=f"{_RES_NS}GS-G{item_grade}-B{item_volume}",
            slug=f"gs-g{item_grade}-b{item_volume}",
            grade=item_grade,
            volume=item_volume,
            label_en=f"Global Success Grade {item_grade} Volume {item_volume}",
        )
    return candidates


def search_source_content(
    query: str,
    *,
    grade: int | None = None,
    volume: int | None = None,
    kind: str = "all",
    limit: int = 30,
) -> dict[str, Any]:
    term = " ".join(query.strip().split())
    if not 2 <= len(term) <= 180:
        raise HTTPException(status_code=422, detail="Vui lòng nhập từ hoặc câu dài 2–180 ký tự.")
    if grade is not None and grade not in range(1, 13):
        raise HTTPException(status_code=422, detail="Chỉ hỗ trợ lớp 1–12 (chỉ trả dữ liệu đã được nạp và xác minh).")
    if volume is not None and volume not in (1, 2):
        raise HTTPException(status_code=422, detail="Tập phải là 1 hoặc 2.")
    if kind not in KINDS:
        raise HTTPException(status_code=422, detail="Loại nội dung không hợp lệ.")
    if not 1 <= limit <= 60:
        raise HTTPException(status_code=422, detail="Số kết quả phải từ 1 đến 60.")

    candidates = _load_candidate_books(grade, volume)
    if not candidates:
        return {"query": term, "count": 0, "results": [], "limit": limit, "read_only": True}

    # Graphs come only from the physical Dataset registry, never the request.
    graph_values = " ".join(f"<{graph}>" for graph in sorted(candidates))
    source_type = (f"FILTER(?type = {_literal(kind)})" if kind != "all" else "")
    sparql = f"""PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT DISTINCT ?g ?text ?type ?pageNum ?blockId WHERE {{
  VALUES ?g {{ {graph_values} }}
  GRAPH ?g {{
    ?block a ex:SourceBlock ;
           ex:labelEn ?text ;
           ex:sourceBlockId ?blockId ;
           ex:sourceContentType ?type ;
           ex:partOfPage ?page .
    ?page ex:pageNumber ?pageNum .
    FILTER(CONTAINS(LCASE(STR(?text)), LCASE({_literal(term)})))
    {source_type}
  }}
}}
ORDER BY ?g ?pageNum ?blockId
LIMIT {limit}"""
    client = FusekiClient(
        endpoint="http://127.0.0.1:3030",
        dataset=PRODUCTION_DATASET,
        timeout=16.0,
        max_attempts=1,
    )
    try:
        result = client.query(sparql)
    except Exception as exc:
        # Do not return query internals, server paths or untrusted payloads.
        raise HTTPException(status_code=503, detail="Chưa thể tìm trong Fuseki. Hãy kiểm tra kết nối kho tri thức.") from exc

    matches: list[dict[str, Any]] = []
    rows = result.get("results", {}).get("bindings", [])
    for entry in rows:
        v = lambda key: str((entry.get(key) or {}).get("value") or "")
        graph = v("g")
        book = candidates.get(graph)
        if not book:
            continue
        text = v("text").strip()
        if not text:
            continue
        try:
            page = int(v("pageNum"))
        except (ValueError, TypeError):
            continue
        matches.append({
            "grade": book.grade,
            "volume": book.volume,
            "page": page,
            "content_type": v("type"),
            "content_label": KINDS.get(v("type"), "Nội dung sách"),
            "text": text,
            "block_id": v("blockId"),
            "graph": graph,
            "book_title": f"Global Success · Lớp {book.grade} · Tập {book.volume}",
        })
    return {
        "query": term,
        "count": len(matches),
        "results": matches,
        "limit": limit,
        "read_only": True,
        "partial": len(rows) >= limit,
    }
