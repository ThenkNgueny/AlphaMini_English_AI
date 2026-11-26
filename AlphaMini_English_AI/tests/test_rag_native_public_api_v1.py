"""Public API exposes one native RAG, with an optional language-only Ollama."""
from __future__ import annotations

from fastapi.testclient import TestClient

from src.web import chat_language
from src.web.app import app


def test_openapi_has_single_public_rag_query_not_reference_project():
    with TestClient(app) as c:
        schema = c.get("/openapi.json").json()
    assert "/api/rag/query" in schema["paths"]
    assert "/api/rag/original/query" not in schema["paths"]
    desc = schema["paths"]["/api/rag/query"]["post"]
    assert "Original" not in desc["operationId"]
    assert "Zip" not in desc["operationId"]


def test_public_rag_query_uses_only_canonical_kb_dataset():
    payload = {
        "question": "unit 1 lớp 1 học về cái gì",
        "grade": 1, "volume": 1, "unit": 1,
        "top_k": 3,
    }
    with TestClient(app) as c:
        result = c.post("/api/rag/query", json=payload)
    assert result.status_code == 200, result.text
    data = result.json()
    assert data["pipeline"] == "kb_rag_native"
    assert data["source_authority"] == "physical_kb_dataset"
    assert data["no_pdf_ingestion"] is True
    assert data["status"] == "answered"
    assert data["sources"]
    assert all(x["source_block_ids"] and x["source_sha256"]
               for x in data["sources"])
    assert all(x["grade"] == 1 and x["unit_number"] == 1
               for x in data["sources"])


def test_local_ollama_request_never_changes_rag_facts(monkeypatch):
    payload = {
        "question": "Unit 11 lớp 6 nói về Reduce Reuse Recycle",
        "grade": 6, "volume": 2, "unit": 11,
        "top_k": 3,
    }
    monkeypatch.setattr(chat_language, "_ollama_style",
                        lambda q, m: "concise")
    with TestClient(app) as c:
        raw = c.post("/api/rag/query", json=payload).json()
        improved = c.post("/api/rag/query",json={
            **payload, "generation_mode": "local_ollama",
        }).json()
    assert raw["status"] == "answered" and raw["sources"]
    assert improved["answer"].endswith(raw["answer"])
    assert improved["sources"] == raw["sources"]
    assert improved["generation_trace"]["role"] == "language_only"
    assert improved["generation_trace"]["validation_status"] == "applied"


def test_invalid_source_graph_prevents_rag_fabrication():
    payload = {
        "question": "Lớp 6 Unit 11 nói về gì?",
        "selected_graph": "urn:alphamini:kb-v3:source:" + "0" * 64,
    }
    with TestClient(app) as c:
        result = c.post("/api/rag/query",json=payload)
    assert result.status_code == 200
    data = result.json()
    assert data["status"] != "answered"
    assert not data["sources"]
