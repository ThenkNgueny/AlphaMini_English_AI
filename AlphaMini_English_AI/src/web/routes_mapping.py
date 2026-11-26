"""Mapping search REST route — Phase 11.7.

GET /api/mapping/search?kind=<kind>&identifier=<id|pattern> -> {rows, count, kind, identifier}

Supported kinds:
    entity    -> search ?s matching identifier (regex) anywhere in subject URI
    book      -> subject is rdf:type CurriculumSeries (or matching identifier)
    chunk     -> subject is Chunk / block / page chunk
    block     -> subject is TextBlock
    page      -> subject is Page

All queries are LIMIT 200 to keep the UI responsive. Audit row logged
in mapping_query table.
"""
from __future__ import annotations

import logging
import re
import sys
from typing import Any

# PYTHONPATH guard
from . import _path  # noqa: F401

from fastapi import APIRouter, HTTPException, Query

# UTF-8 stdout
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

from . import db as webdb

router = APIRouter()
log = logging.getLogger("src.web.routes_mapping")


@router.get("/api/mapping/content-search")
def api_mapping_content_search(
    q: str = Query(..., min_length=2, max_length=180),
    grade: int | None = Query(None, ge=1, le=5),
    volume: int | None = Query(None, ge=1, le=2),
    kind: str = Query("all", pattern="^(all|vocabulary|grammar|sentence_pattern|example_sentence|exercise|instruction|dialogue)$"),
    limit: int = Query(30, ge=1, le=60),
) -> dict[str, Any]:
    """Student-facing read-only search of source text in the verified KB."""
    from .mapping_content_search import search_source_content
    return search_source_content(q, grade=grade, volume=volume, kind=kind, limit=limit)



# --- SPARQL templates per kind ---

NS_EDU = "https://alphamini.edu.vn/ontology#"

# class URIs (chỉ TBox có sẵn; khi pipeline ingest thật, sẽ có Book/Page/Block instances)
KIND_CLASS = {
    "book":  f"<{NS_EDU}CurriculumSeries>",
    "chunk": f"<{NS_EDU}Chunk>",
    "block": f"<{NS_EDU}TextBlock>",
    "page":  f"<{NS_EDU}Page>",
    "entity": None,  # wildcard
}

KIND_LABELS = {
    "book": "Book / CurriculumSeries",
    "chunk": "Chunk",
    "block": "TextBlock",
    "page": "Page",
    "entity": "Entity (wildcard)",
}


def _build_sparql(kind: str, identifier: str) -> str:
    """Build a SPARQL SELECT cho kind + identifier.

    identifier có thể là:
        - URI đầy đủ (http(s)://...)
        - URI fragment (#xxx)
        - local name (GS-G1, ...)
        - pattern với * (GS-G3*) — chuyển sang regex
    """
    safe_id = identifier.replace("\\", "\\\\").replace('"', '\\"')

    if kind == "entity":
        # Wildcard: regex trên subject URI
        if "*" in identifier:
            pattern = "^" + safe_id.replace("*", ".*") + "$"
            return (
                'SELECT ?s ?p ?o WHERE {\n'
                f'  ?s ?p ?o . FILTER(REGEX(STR(?s), "{pattern}"))\n'
                '}\nLIMIT 200'
            )
        # Exact match by local name OR full URI
        return (
            'SELECT ?s ?p ?o WHERE {\n'
            f'  {{ ?s ?p ?o . FILTER(?s = <{identifier}>) }}\n'
            '  UNION\n'
            f'  {{ ?s ?p ?o . FILTER(REGEX(STR(?s), "#{re.escape(safe_id)}$")) }}\n'
            '}\nLIMIT 200'
        )

    cls = KIND_CLASS.get(kind)
    if cls is None:
        raise HTTPException(400, f"unknown kind: {kind}")

    if "*" in identifier:
        pattern = "^" + safe_id.replace("*", ".*") + "$"
        return (
            'SELECT ?s ?p ?o WHERE {\n'
            f'  ?s a {cls} ; ?p ?o .\n'
            f'  FILTER(REGEX(STR(?s), "{pattern}"))\n'
            '}\nLIMIT 200'
        )
    return (
        'SELECT ?s ?p ?o WHERE {\n'
        f'  ?s a {cls} ; ?p ?o .\n'
        f'  FILTER(REGEX(STR(?s), "#{re.escape(safe_id)}$") || ?s = <{identifier}>)\n'
        '}\nLIMIT 200'
    )


def _bindings_to_rows(bindings: list[dict]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for b in bindings:
        rows.append({
            "subject":   (b.get("s") or {}).get("value", ""),
            "predicate": (b.get("p") or {}).get("value", ""),
            "object":    (b.get("o") or {}).get("value", ""),
        })
    return rows


# --- GET /api/mapping/search ---

@router.get("/api/mapping/search")
def api_mapping_search(
    kind: str = Query(..., pattern="^(entity|chunk|block|page|book)$"),
    identifier: str = Query(..., min_length=1, max_length=512),
    limit: int = Query(200, ge=1, le=500),
) -> dict[str, Any]:
    """Tra cứu Fuseki theo kind + identifier. Audit log vào mapping_query."""
    sparql = _build_sparql(kind, identifier)

    from src.kb.fuseki_client import FusekiClient
    fc = FusekiClient()
    if not fc.ping():
        raise HTTPException(503, "Fuseki offline")

    try:
        res = fc.query(sparql)
    except Exception as exc:  # noqa: BLE001
        log.warning("sparql error: %s", exc)
        raise HTTPException(400, f"sparql error: {exc}") from exc

    bindings = (res.get("results") or {}).get("bindings") or []
    rows = _bindings_to_rows(bindings)

    # Audit log
    webdb.log_mapping_query(
        kind=kind,
        identifier=identifier,
        result_count=len(rows),
        payload=rows[:50],  # cap payload
    )

    return {
        "kind": kind,
        "kind_label": KIND_LABELS.get(kind, kind),
        "identifier": identifier,
        "sparql": sparql,
        "count": len(rows),
        "rows": rows,
    }


@router.get("/api/mapping/kinds")
def api_mapping_kinds() -> dict[str, Any]:
    return {"kinds": [{"value": k, "label": KIND_LABELS[k]} for k in KIND_LABELS]}
