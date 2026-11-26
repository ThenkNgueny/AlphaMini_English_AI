"""Phase 1: real original RAG pipeline, original parsing/formatting/speech,
with KB-only evidence provider. Never let legacy Wordlist metadata become
assertions about AlphaMini's canonical textbook Dataset.
"""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from src.rag.kb_adapter import KBDataReader
from src.rag.kb_service import KBBackedRagService
from src.rag.pipeline_adapter import (
    KBRagProvider,
    run_rag_from_kb,
)
from src.rag.engine.query_analyzer import analyze
from src.rag.engine.rag_pipeline import retrieve
from src.web import routes_rag
from src.web.app import app


def _service(tmp_path):
    reader=KBDataReader()
    return KBBackedRagService(reader=reader,rag_root=tmp_path/"vectors")


def test_native_kb_rag_engine_has_no_extracted_zip_in_runtime():
    native=Path("src/rag/engine")
    assert native.is_dir()
    for module in ("query_analyzer", "unified_rag", "rag_pipeline",
                   "grounded_generation", "response_formatter", "robot_speech"):
        assert (native/(module+".py")).is_file(), module
    assert not Path("src/rag/upstream").exists()
    # The original archive must remain external to the actual application.
    assert not (native/"data").exists()
    assert not (native/"metadata").exists()
    assert not (native/"audio").exists()
    assert not (native/"tests").exists()


def test_original_pipeline_reads_only_validated_kb_source_blocks(tmp_path):
    service=_service(tmp_path)
    question="Tiếng Anh lớp 6 tập 2 Unit 11 có nội dung Reduce Reuse Recycle không?"
    actual=run_rag_from_kb(question,rag_service=service)
    assert actual.status=="answered"
    assert actual.intent=="curriculum"
    assert actual.sources and actual.retrieved_chunks
    assert "OUR GREENER WORLD" in actual.answer
    assert actual.query_analysis["grade"]==6
    assert actual.query_analysis["unit_number"]==11
    assert actual.retrieval_trace["route"]=="query_analysis->kb_source_adapter->kb_hybrid_index"
    assert actual.retrieval_trace["embedding_model"]=="HashBagEmbedder"
    assert actual.retrieval_trace["source_policy"]=="kb_canonical_source_blocks_not_teacher_approved"
    assert actual.speech_text
    source=service.reader.registered_source(6,2)
    for citation in actual.sources:
        assert citation["source_sha256"]==source.source_sha256
        assert citation["source_graph"]=="urn:alphamini:kb-v3:source:"+source.source_sha256
        assert citation["document_id"]==source.dataset_id
        assert (citation["grade"],citation["volume"],citation["unit_number"])==(6,2,11)
        assert citation["source_type"]=="kb_canonical_source_block"
        assert citation["verification_status"]=="kb_canonical_text_not_teacher_approved"
        assert citation["source_block_ids"]
        assert "vietnamese" not in citation  # no invented translation
        assert not citation.get("ipa")
        assert 50<=citation["pdf_page"]<=59
    for hit in actual.retrieved_chunks:
        assert hit["document_id"]==source.dataset_id
        assert hit["metadata"]["source_sha256"]==source.source_sha256
        assert hit["source_type"]=="kb_canonical_source_block"
    assert not list(tmp_path.rglob("*.pdf"))


def test_native_pipeline_requires_a_kb_provider_and_no_independent_index(tmp_path):
    import pytest
    with pytest.raises(ValueError, match="KB Adapter"):
        retrieve("Lớp 6 Unit 11 dạy về gì?")
    # Dependency injection never reads the ZIP's independent SQLite index.
    from src.rag.engine import rag_pipeline as native_pipeline
    assert not hasattr(native_pipeline, "source_answer")
    assert not hasattr(native_pipeline, "semantic_index")
    service=_service(tmp_path)
    result=run_rag_from_kb(
        "Lớp 6 Unit 11 dạy về gì?", rag_service=service)
    assert result.status=="answered"
    assert result.retrieval_trace["storage"]=="kb_derived_sqlite_fts5_plus_vectors"


def test_original_rag_refuses_unproved_lessons_and_legacy_wordlist_meanings(tmp_path):
    service=_service(tmp_path)
    lesson=run_rag_from_kb("Giải thích Lesson 2 Unit 11 lớp 6",
                                     rag_service=service)
    assert lesson.status=="insufficient_evidence"
    assert lesson.sources==[] and not lesson.retrieved_chunks
    assert "lesson_evidence_missing" in lesson.warnings

    meaning=run_rag_from_kb("recycle nghĩa là gì lớp 6 Unit 11",
                                      rag_service=service)
    # This word is now linked to an individually image-checked KB Glossary
    # row; it is still explicitly NOT approved as an educator WordSense.
    assert meaning.status=="answered"
    assert len(meaning.sources)==1
    assert meaning.sources[0]["english"]=="recycle"
    assert meaning.sources[0]["vietnamese"]=="tái chế"
    assert meaning.sources[0]["evidence_role"]=="glossary_image_checked_not_teacher_approved"
    unknown=run_rag_from_kb("syzygy nghĩa là gì lớp 6 Unit 11", rag_service=service)
    assert unknown.status=="insufficient_evidence" and not unknown.sources
    assert "kb_approved_claim_missing" in unknown.warnings
    # No external standalone Wordlist is ever an authoritative KB WordSense.
    ambiguous=run_rag_from_kb("Unit 11 dạy gì?",rag_service=service)
    assert ambiguous.status=="insufficient_evidence"
    assert ambiguous.sources==[]


def test_original_rag_scope_conflicts_or_source_graph_mismatch_fail_closed(tmp_path):
    service=_service(tmp_path)
    clash=run_rag_from_kb(
        "Lớp 6 Unit 11 dạy về gì?", grade=7,rag_service=service)
    assert clash.status != "answered" and not clash.sources
    mismatch=run_rag_from_kb(
        "Lớp 6 Unit 11 dạy về gì?",
        selected_graph="urn:alphamini:kb-v3:source:"+("0"*64),rag_service=service)
    assert mismatch.status != "answered" and not mismatch.sources


def test_original_pipeline_api_exposes_source_qa_without_reingestion(tmp_path,monkeypatch):
    service=_service(tmp_path)
    from src.rag import pipeline_adapter
    original=pipeline_adapter.KBBackedRagService
    # The bridge is injected at its rag_service argument through a guarded
    # wrapper to isolate all derived files to tmp_path during this test.
    real_run=routes_rag.kb_rag_query
    def shim_run(question,**kwargs):
        kwargs["rag_service"]=service
        return run_rag_from_kb(question,**kwargs)
    monkeypatch.setattr(pipeline_adapter,"run_rag_from_kb",shim_run)
    monkeypatch.setattr(routes_rag,"KBBackedRagService",lambda **kwargs:service)
    with TestClient(app) as client:
        resp=client.post("/api/rag/original/query",json={
            "question":"Lớp 6 Unit 11 dạy về gì?","top_k":3,
        })
        assert resp.status_code==200,resp.text
        data=resp.json()
        assert data["pipeline"]=="kb_rag_native"
        assert data["no_pdf_ingestion"] is True
        assert data["generation"]=="evidence_first_optional_language_assist"
        assert data["generation_trace"]["requested_mode"]=="deterministic"
        assert data["status"]=="answered"
        assert data["sources"] and data["retrieved_chunks"]
        assert data["query_analysis"]["grade"]==6
        assert data["speech_text"]
        bad=client.post("/api/rag/original/query",json={
            "question":"Lớp 6 Unit 11 dạy về gì?",
            "selected_graph":"not-a-verified-source"
        })
        assert bad.status_code==422
        ambiguous=client.post("/api/rag/original/query",json={
            "question":"Unit 11 dạy về gì?"
        })
        assert ambiguous.status_code==200
        assert ambiguous.json()["status"]=="insufficient_evidence"
