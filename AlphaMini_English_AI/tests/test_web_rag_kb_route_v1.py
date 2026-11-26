"""Integration: FastAPI can query KB-backed RAG evidence without ingesting PDFs."""
from __future__ import annotations

from fastapi.testclient import TestClient

from src.rag.kb_service import KBBackedRagService
from src.web.app import app


def test_post_rag_search_returns_only_original_kb_unit_metadata(tmp_path, monkeypatch):
    import src.web.routes_rag as route
    # Use a temporary index, the production physical KB source remains read-only.
    service = KBBackedRagService(rag_root=tmp_path / "rag")
    service.sync_from_kb(6, 2, unit=11)
    monkeypatch.setattr(route, "KBBackedRagService", lambda **kwargs: service)
    with TestClient(app) as c:
        response = c.post("/api/rag/search", json={
            "question": "Reduce reuse recycle rubbish",
            "grade": 6, "volume": 2, "unit": 11, "top_k": 3,
        })
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["backend"] == "kb_backed_rag"
        assert result["source_authority"] == "physical_kb_dataset"
        assert result["count"] == 3
        for hit in result["hits"]:
            assert hit["grade"] == 6 and hit["volume"] == 2
            assert hit["unit"] == 11 and 50 <= hit["page"] <= 59
            assert hit["source_block_ids"]
            assert hit["source_graph"].startswith("urn:alphamini:kb-v3:source:")

        # No fallback to other book/Unit, and no implicit RAG PDF input.
        response = c.post("/api/rag/search", json={
            "question": "environment", "grade": 6, "volume": 2, "unit": 10,
        })
        assert response.status_code == 404
        response = c.post("/api/rag/search", json={
            "question": "environment", "grade": 0, "volume": 2,
        })
        assert response.status_code == 422


def test_legacy_rag_facade_exposes_kb_source_api(tmp_path, monkeypatch):
    from src.rag.service import RagService
    from src.rag.kb_service import KBBackedRagService

    # Legacy constructor still accepts structured_root for compatibility;
    # the new KB path does NOT read it.
    legacy = RagService(structured_root=tmp_path / "nonexistent-input",
                        rag_root=tmp_path / "rag")
    index = legacy.build_from_kb(6, 2, unit=11)
    assert index.chunks > 5
    hits = legacy.query_from_kb(6, 2, "Reduce Reuse Recycle", unit=11, top_k=2)
    assert len(hits) == 2 and all(hit.unit == 11 for hit in hits)


def test_rag_status_reports_e5_unavailable_truthfully_without_network(tmp_path, monkeypatch):
    monkeypatch.setenv("ALPHAMINI_E5_MODEL_PATH", str(tmp_path / "not-installed"))
    monkeypatch.setenv("ALPHAMINI_RAG_EMBEDDER", "hash")
    with TestClient(app) as c:
        response = c.get("/api/rag/status")
    assert response.status_code == 200
    status = response.json()
    assert status["active_embedder"] == "hash"
    assert status["e5_model"] == "intfloat/multilingual-e5-small"
    assert status["e5_configured"] is False
    assert status["e5_runtime_verified"] is False
    assert status["offline_only"] is True
    assert status["source_authority"] == "physical_kb_dataset"
