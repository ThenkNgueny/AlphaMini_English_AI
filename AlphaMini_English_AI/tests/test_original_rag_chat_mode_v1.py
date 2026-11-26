"""Opt-in Original RAG inside the existing KB Chat, no KB reply regression."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from src.rag.kb_service import KBBackedRagService
from src.web.chat_rag_bridge import fuse_chat_rag
from src.web import routes_chat, db as webdb
from src.web.app import app
from src.question_answering.intent_classifier import IntentDecision
from src.question_answering.entity_linker import link_entities
from src.question_answering.service import QAResult
from src.kb.publication_guard import PRODUCTION_DATASET


def test_original_rag_chat_mode_keeps_kb_source_as_authority(tmp_path):
    service=KBBackedRagService(rag_root=tmp_path/"rag")
    request=dict(
        question="Tiếng Anh lớp 6 tập 2 Unit 11: Reduce Reuse Recycle",
        kb_answer="KB: OUR GREENER WORLD",
        kb_error=None,
        kb_intent="GET_UNIT_INFO",
        analysis_mode="hybrid_auto",
        selected_graph=None,
        mode="upstream",
        generation_mode="deterministic",
        rag_service=service,
    )
    output=fuse_chat_rag(**request)
    assert output.telemetry["pipeline"]=="rag_kb_native"
    assert output.telemetry["status"]=="retrieved",output.telemetry
    assert output.telemetry["added_to_answer"] is True
    assert output.telemetry["generation"]["requested_mode"]=="deterministic"
    assert output.answer_text.startswith("KB: OUR GREENER WORLD")
    assert "RAG — ngữ cảnh" in output.answer_text
    assert output.evidence and len(output.evidence) == output.telemetry["hits"]
    for e in output.evidence:
        assert e["raw"]["source"]=="rag_kb_source"
        assert e["raw"]["source_sha256"].startswith("eaaaf74bc")
        assert e["raw"]["source_block_ids"]
        assert (e["raw"]["grade"],e["raw"]["volume"],e["raw"]["unit_number"])==(6,2,11)
        assert e["raw"]["verification_status"]=="kb_canonical_text_not_teacher_approved"

    disabled=fuse_chat_rag(**(request|{"analysis_mode":"kb_only"}))
    assert disabled.answer_text==request["kb_answer"]
    assert disabled.evidence==[]
    assert disabled.telemetry["status"]=="disabled"
    wrong_graph=fuse_chat_rag(**(request|{
        "selected_graph":"urn:alphamini:kb-v3:source:"+"b"*64,
    }))
    assert wrong_graph.answer_text==request["kb_answer"]
    assert wrong_graph.telemetry["status"]=="insufficient_evidence"
    vocab=fuse_chat_rag(**(request|{
        "question":"recycle nghĩa là gì lớp 6 Unit 11",
        "kb_intent":"GET_VOCAB_MEANING",
    }))
    assert vocab.answer_text==request["kb_answer"]  # KB owns the main answer
    assert vocab.telemetry["status"]=="retrieved"
    assert len(vocab.evidence)==1
    assert vocab.evidence[0]["raw"]["english"]=="recycle"
    assert vocab.evidence[0]["raw"]["evidence_role"]=="glossary_image_checked_not_teacher_approved"


def test_api_chat_upstream_mode_returns_both_kb_and_original_rag_evidence(tmp_path,monkeypatch):
    monkeypatch.setattr(webdb,"DEFAULT_DB_PATH",tmp_path/"chat.db")
    from src.web import chat_rag_bridge
    service=KBBackedRagService(rag_root=tmp_path/"rag")
    monkeypatch.setattr(chat_rag_bridge,"KBBackedRagService",
                        lambda **kwargs:service)

    class FakeQA:
        def ask(self,question):
            return QAResult(
                question=question,
                intent=IntentDecision("GET_UNIT_INFO",1.0),
                entities=link_entities(question),
                planned=None,
                sparql_query="SELECT ?s WHERE { ?s ?p ?o } LIMIT 1",
                rows=[{"text":"OUR GREENER WORLD"}],
                answer_text="KB: OUR GREENER WORLD",
                graphs=[],
            )
    def selection(context,*,legacy_graphs=None):
        return SimpleNamespace(service=FakeQA(),
                               backend="v3",dataset=PRODUCTION_DATASET)
    monkeypatch.setattr(routes_chat,"create_web_qa",selection)

    with TestClient(app) as c:
        resp=c.post("/api/chat",json={
            "question":"Lớp 6 Unit 11 dạy về gì?",
            "use_qwen3":False,"analysis_mode":"hybrid_auto",
            "rag_mode":"upstream","rag_generation_mode":"deterministic",
        })
        assert resp.status_code==200,resp.text
        data=resp.json()
        assert data["answer_text"].startswith("KB: OUR GREENER WORLD")
        assert "RAG — ngữ cảnh" in data["answer_text"]
        assert data["rag_telemetry"]["pipeline"]=="rag_kb_native"
        assert data["rag_telemetry"]["status"]=="retrieved"
        assert any(item.get("raw",{}).get("source")=="rag_kb_source"
                   for item in data["evidence"])
        assert data["qa_backend"]=="v3"

        wrong=c.post("/api/chat",json={
            "question":"Lớp 6 Unit 11 dạy về gì?",
            "rag_mode":"not-a-mode","analysis_mode":"hybrid_auto"
        })
        assert wrong.status_code==422

        old=c.post("/api/chat",json={
            "question":"Lớp 6 Unit 11 dạy về gì?",
            "rag_mode":"upstream","analysis_mode":"kb_only",
            "use_qwen3":False,
        })
        assert old.status_code==200
        assert old.json()["rag_telemetry"]["status"]=="disabled"
