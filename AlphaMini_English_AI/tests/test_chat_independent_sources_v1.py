"""Source controls: KB, RAG, both, neither; Ollama only edits phrasing.

The RAG index is built from real KB JSON, not a second project/ZIP/PDF.
All HTTP tests use a temporary Chat SQLite database and never publish RDF.
"""
from __future__ import annotations

from threading import Event
from types import SimpleNamespace

from bs4 import BeautifulSoup
from fastapi.testclient import TestClient
import pytest

from src.kb.publication_guard import PRODUCTION_DATASET
from src.question_answering.entity_linker import link_entities
from src.question_answering.intent_classifier import IntentDecision
from src.question_answering.service import QAResult
from src.web import db as webdb, routes_chat, chat_language
from src.web.app import app
from src.web.chat_source_modes import run_sources


@pytest.fixture
def isolated_chat(tmp_path, monkeypatch):
    monkeypatch.setattr(webdb, "DEFAULT_DB_PATH", tmp_path / "chat.db")
    counter = {"kb": 0}

    class FakeQA:
        def ask(self, question):
            counter["kb"] += 1
            return QAResult(
                question=question,
                intent=IntentDecision("GET_UNIT_INFO", confidence=1.0),
                entities=link_entities(question),
                planned=None,
                sparql_query="SELECT ?s WHERE { ?s ?p ?o } LIMIT 1",
                rows=[{"source_block_id": "kb-test-block-1",
                       "label": "KB trả lời từ ontology"}],
                answer_text="Dữ kiện KB: Unit 1 thuộc lớp 1.",
                graphs=[],
            )

    def qa_select(context, *, legacy_graphs=None):
        return SimpleNamespace(service=FakeQA(), backend="v3-read-only",
                               dataset=PRODUCTION_DATASET)
    monkeypatch.setattr(routes_chat, "create_web_qa", qa_select)
    with TestClient(app) as client:
        yield client, counter


@pytest.mark.parametrize("kb,rag,mode", [
    (True, False, "kb_only"), (False, True, "rag_only"),
    (True, True, "kb_rag"), (False, False, "off"),
])
def test_all_four_switch_positions_use_only_selected_sources(
    isolated_chat, kb, rag, mode,
):
    client, counter = isolated_chat
    before = counter["kb"]
    resp = client.post("/api/chat", json={
        "question": "unit 1 lớp 1 học về cái gì",
        "kb_enabled": kb, "rag_enabled": rag, "ollama_enabled": False,
    })
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["source_mode"] == mode
    assert body["kb_enabled"] is kb and body["rag_enabled"] is rag
    assert counter["kb"] == before + int(kb)
    assert body["qwen3_called"] is False and body["qwen3_used"] is False
    assert body["ollama_telemetry"]["status"] == "disabled"

    evidence = body["evidence"]
    rag_items = [x for x in evidence
                 if x.get("raw", {}).get("source") == "rag_kb_source"]
    if kb:
        assert body["sparql_query"] and body["rows"]
        assert body["qa_backend"] == "v3-read-only"
        assert "Dữ kiện KB: Unit 1" in body["answer_text"]
    else:
        assert body["qa_backend"] == "not_called"
        assert body["sparql_query"] is None and body["rows"] == []
        assert "Dữ kiện KB: Unit 1" not in body["answer_text"]
    if rag:
        assert rag_items and body["rag_telemetry"]["status"] == "answered"
        assert all(x["raw"]["source_sha256"]
                   and x["raw"]["source_block_ids"] for x in rag_items)
        assert all((x["raw"]["grade"], x["raw"]["volume"],
                    x["raw"]["unit_number"]) == (1, 1, 1)
                   for x in rag_items)
        assert "Unit 1" in body["answer_text"]
    else:
        assert not rag_items
        assert body["rag_telemetry"]["called"] is False
    if mode == "off":
        assert body["evidence"] == []
        assert "bật ít nhất một nguồn" in body["answer_text"]


def test_rag_only_never_calls_kb_fuseki_qa(isolated_chat, monkeypatch):
    client, _ = isolated_chat
    monkeypatch.setattr(routes_chat, "create_web_qa",
                        lambda *a, **kw: (_ for _ in ()).throw(
                            AssertionError("KB QA unexpectedly invoked")))
    resp = client.post("/api/chat", json={
        "question": "unit 1 lớp 1 học về cái gì",
        "kb_enabled": False, "rag_enabled": True,
        "dataset": PRODUCTION_DATASET,
    })
    assert resp.status_code == 200, resp.text
    assert resp.json()["rag_telemetry"]["hits"] > 0


def test_no_source_never_calls_kb_rag_or_ollama(isolated_chat, monkeypatch):
    client, _ = isolated_chat
    from src.rag import pipeline_adapter
    monkeypatch.setattr(routes_chat, "create_web_qa",
                        lambda *a, **kw: (_ for _ in ()).throw(
                            AssertionError("KB should remain off")))
    monkeypatch.setattr(pipeline_adapter, "run_rag_from_kb",
                        lambda *a, **kw: (_ for _ in ()).throw(
                            AssertionError("RAG should remain off")))
    monkeypatch.setattr(chat_language, "_ollama_style",
                        lambda *a: (_ for _ in ()).throw(
                            AssertionError("Ollama should remain off")))
    resp = client.post("/api/chat", json={
        "question": "Xin chào",
        "kb_enabled": False, "rag_enabled": False,
        "ollama_enabled": True,
    })
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["source_mode"] == "off"
    assert body["ollama_telemetry"]["called"] is False
    assert body["ollama_telemetry"]["status"] == "no_evidence"


def test_ollama_can_only_format_verified_language(isolated_chat, monkeypatch):
    client, _ = isolated_chat
    question = "unit 1 lớp 1 học về cái gì"
    payload = {"question": question, "kb_enabled": True, "rag_enabled": False}
    raw = client.post("/api/chat", json=payload).json()["answer_text"]

    monkeypatch.setattr(chat_language, "_ollama_style",
                        lambda q, mode: "student")
    polished = client.post("/api/chat", json={
        **payload, "ollama_enabled": True,
    }).json()
    assert polished["ollama_telemetry"]["status"] == "applied"
    assert polished["answer_text"] == raw
    assert polished["qwen3_called"] is True
    assert "Bạn có thể đọc phần trả lời trước" not in polished["answer_text"]

    # An LLM must not invent or change meaning, grade, page or source.
    monkeypatch.setattr(chat_language, "_ollama_style",
                        lambda q, mode: "Unit 1 dạy tàu vũ trụ và IPA /abc/")
    rejected = client.post("/api/chat", json={
        **payload, "ollama_enabled": True,
    }).json()
    assert rejected["answer_text"] == raw
    assert rejected["ollama_telemetry"]["status"] == "rejected_invalid_language_output"
    assert rejected["qwen3_used"] is False


def test_sources_execute_concurrently_when_both_enabled():
    kb_started, rag_started = Event(), Event()

    def kb_fetch():
        kb_started.set()
        assert rag_started.wait(4), "RAG did not begin concurrently"
        return SimpleNamespace(answer_text="KB", error=None), None, None

    def rag_fetch():
        rag_started.set()
        assert kb_started.wait(4), "KB did not begin concurrently"
        return SimpleNamespace(status="insufficient_evidence", sources=[],
                               answer="Chưa xác minh được", intent="curriculum",
                               retrieval_trace={})

    combined = run_sources(
        "Question", kb_enabled=True, rag_enabled=True,
        kb_fetch=kb_fetch, rag_fetch=rag_fetch,
        kb_evidence_builder=lambda kb: [],
    )
    assert combined.source_mode == "kb_rag"
    assert combined.status["kb"]["called"] and combined.status["rag"]["called"]
    assert combined.kb.answer_text == "KB"


def test_chat_ui_has_independent_controls_and_no_zip_label():
    with TestClient(app) as client:
        page = client.get("/chat")
    assert page.status_code == 200
    doc = BeautifulSoup(page.text, "html.parser")
    kb = doc.select_one("#qaKbEnabled")
    rag = doc.select_one("#qaRagEnabled")
    ollama = doc.select_one("#qaOllamaEnabled")
    assert all([kb, rag, ollama])
    assert kb.has_attr("checked") and rag.has_attr("checked")
    assert not ollama.has_attr("checked")
    assert not doc.select_one("#qaRagMode")
    assert not doc.select_one("#qaRagGenerationMode")
    assert not doc.select_one(".ai-chat-disclaimer")
    assert not doc.select_one(".ai-composer-shortcut")
    assert len(doc.select(".ai-composer-preferences > .ai-toggle-chip")) == 3
    assert "ZIP" not in doc.select_one("#chatForm").get_text()
    assert "kb-rag-compact-toggles-20261120" in page.text


def test_ollama_cannot_change_kb_source_facts(isolated_chat, monkeypatch):
    client, _ = isolated_chat
    observed = {}
    from src.web import routes_chat
    from types import SimpleNamespace
    from src.question_answering.service import QAResult
    from src.question_answering.intent_classifier import IntentDecision
    from src.question_answering.entity_linker import link_entities

    class VerifiedKB:
        def ask(self, question):
            observed["analysis_mode"] = self.analysis_mode
            observed["qwen_enabled"] = self.qwen3_enabled
            return QAResult(
                question=question, intent=IntentDecision("GET_UNIT_INFO", 1.0),
                entities=link_entities(question), planned=None,
                sparql_query="SELECT ?s WHERE { ?s ?p ?o } LIMIT 1",
                rows=[{"label": "KB verified Unit 1"}],
                answer_text="Dữ kiện KB: Lớp 1, Unit 1 — sân chơi.",
                graphs=[],
            )

    monkeypatch.setattr(routes_chat, "create_web_qa", lambda *args, **kwargs:
                        SimpleNamespace(service=VerifiedKB(),backend="v3-read-only",
                                        dataset=PRODUCTION_DATASET))
    monkeypatch.setattr(chat_language, "_ollama_style",
                        lambda q, mode: "student")
    result = client.post("/api/chat", json={
        "question": "unit 1 lớp 1 học về cái gì", "kb_enabled": True,
        "rag_enabled": False, "ollama_enabled": True,
    })
    assert result.status_code == 200, result.text
    body = result.json()
    assert observed == {"analysis_mode": "kb_only", "qwen_enabled": False}
    assert body["source_mode"] == "kb_only"
    assert "Dữ kiện KB: Lớp 1, Unit 1" in body["answer_text"]
    assert body["ollama_telemetry"]["status"] == "applied"
    assert "Dịch:" not in body["answer_text"]
    assert body["kb_telemetry"]["called"] is True
