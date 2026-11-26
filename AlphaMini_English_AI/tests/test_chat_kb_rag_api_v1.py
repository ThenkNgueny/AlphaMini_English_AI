"""FastAPI Chat proof: existing KB QA + scoped RAG excerpts share one response.

Uses the real KB-to-RAG implementation, not a mocked result, but replaces the
Fuseki QA answer with a deterministic source-verified fixture and uses a temp
Chat DB. Ensures existing chat session and KB-only mode remain compatible.
"""
from __future__ import annotations

from types import SimpleNamespace

from fastapi.testclient import TestClient

from src.web import db as webdb
from src.web import routes_chat
from src.web import chat_rag_bridge
from src.web.app import app
from src.kb.publication_guard import PRODUCTION_DATASET
from src.question_answering.entity_linker import link_entities
from src.question_answering.intent_classifier import IntentDecision
from src.question_answering.service import QAResult
from src.rag.kb_service import KBBackedRagService


def test_chat_api_hybrid_rag_uses_kb_citations_and_keeps_answer(tmp_path, monkeypatch):
    monkeypatch.setenv("ALPHAMINI_RAG_EMBEDDER", "hash")
    monkeypatch.setattr(webdb, "DEFAULT_DB_PATH", tmp_path / "app.db")
    real_rag = KBBackedRagService(rag_root=tmp_path / "rag")
    real_rag.sync_from_kb(6, 2, unit=11)
    monkeypatch.setattr(chat_rag_bridge, "KBBackedRagService",
                        lambda **kwargs: real_rag)

    source = real_rag.reader.registered_source(6, 2)
    source_graph = "urn:alphamini:kb-v3:source:" + source.source_sha256

    class FakeQA:
        def ask(self, question):
            return QAResult(
                question=question,
                intent=IntentDecision("GET_UNIT_INFO", confidence=1.0),
                entities=link_entities(question),
                planned=None,
                sparql_query="SELECT ?source WHERE { ?source ?p ?o } LIMIT 1",
                rows=[{"label": "OUR GREENER WORLD", "g": source_graph}],
                answer_text="KB: Unit 11 là Our Greener World.",
                graphs=[source_graph],
            )

    def selection(context, *, legacy_graphs=None):
        return SimpleNamespace(service=FakeQA(),
                               backend="v3", dataset=PRODUCTION_DATASET)
    monkeypatch.setattr(routes_chat, "create_web_qa", selection)

    q = "Lớp 6 Unit 11: The three Rs stand for Reduce Reuse Recycle?"
    with TestClient(app) as client:
        hybrid = client.post("/api/chat", json={
            "question": q, "analysis_mode": "hybrid_auto",
            "use_qwen3": False, "rag_mode": "auto",
        })
        assert hybrid.status_code == 200, hybrid.text
        response = hybrid.json()
        assert response["answer_text"].startswith("KB: Unit 11")
        assert "Đoạn sách liên quan" in response["answer_text"]
        assert response["rag_telemetry"]["status"] == "retrieved"
        assert response["rag_telemetry"]["added_to_answer"]
        assert len(response["evidence"]) >= 2
        rag_evidence = [ev for ev in response["evidence"]
                        if ev["raw"].get("source") == "rag_kb_verified_scope"]
        assert rag_evidence
        assert all(e["raw"]["unit"] == 11 and e["raw"]["source_block_ids"]
                   for e in rag_evidence)
        assert response["qa_backend"] == "v3"
        sid = response["session_id"]
        history = client.get("/api/chat/history",
                             params={"session_id": sid})
        assert history.status_code == 200
        assert any(row["role"] == "assistant"
                   for row in history.json()["messages"])

        kb_only = client.post("/api/chat",json={
            "question": q, "analysis_mode": "kb_only",
            "use_qwen3": False, "rag_mode": "auto",
        })
        assert kb_only.status_code == 200, kb_only.text
        data = kb_only.json()
        assert data["answer_text"] == "KB: Unit 11 là Our Greener World."
        assert data["rag_telemetry"]["status"] == "disabled"

        disabled = client.post("/api/chat",json={
            "question": q, "analysis_mode": "hybrid_auto",
            "use_qwen3": False, "rag_mode": "off",
        })
        assert disabled.status_code == 200
        assert disabled.json()["rag_telemetry"]["status"] == "disabled"

        ambiguous = client.post("/api/chat", json={
            "question": "Unit 11 nói về điều gì?",
            "analysis_mode": "hybrid_auto", "use_qwen3": False,
        })
        assert ambiguous.status_code == 200
        assert ambiguous.json()["rag_telemetry"]["status"] == "unresolved_kb_scope"
