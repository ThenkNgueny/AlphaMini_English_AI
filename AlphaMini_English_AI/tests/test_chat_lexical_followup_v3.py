"""General multi-turn lexical memory, not any hard-coded headword.

Tests cover NLU anaphora, session history durability, old message migration
and mocked API evidence. No live Fuseki or primary Dataset writes.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from src.question_answering.question_understanding_v3 import analyze_question
from src.question_answering.lexical_intent_v3 import classify_lexical_followup
from src.question_answering.service import ConversationContext, QAResult
from src.question_answering.semantic_qa_v3 import SourceBackedV3QA
from src.question_answering.intent_classifier import IntentDecision
from src.web import db as webdb
from src.web.chat_context_v3 import context_to_metadata, restore_chat_context


@pytest.mark.parametrize("followup,intent", [
    ("Phát âm là gì?", "GET_WORD_PRONUNCIATION"),
    ("Pháp âm là gì?", "GET_WORD_PRONUNCIATION"),
    ("Phiên âm của nó?", "GET_WORD_PRONUNCIATION"),
    ("Cách đọc thế nào?", "GET_WORD_PRONUNCIATION"),
    ("Nó đọc ra sao?", "GET_WORD_PRONUNCIATION"),
    ("How do you pronounce it?", "GET_WORD_PRONUNCIATION"),
    ("Nghĩa của nó là gì?", "GET_WORD_MEANING"),
    ("Vậy nó có nghĩa gì?", "GET_WORD_MEANING"),
    ("Dịch nghĩa của từ đó?", "GET_WORD_MEANING"),
    ("Cho ví dụ với từ đó?", "GET_WORD_USAGE"),
    ("Cách dùng của nó?", "GET_WORD_USAGE"),
    ("Từ này xuất hiện ở đâu?", "FIND_WORD_OCCURRENCES"),
    ("Nghĩa và cách phát âm của nó?", "GET_WORD_ENTRY"),
])
@pytest.mark.parametrize("prior", ["ruler", "elephant", "orange", "book"])
def test_generic_followup_uses_only_supplied_anchor(followup, intent, prior):
    result = analyze_question(followup, previous_lexical_term=prior)
    assert result.lexical is not None
    assert result.lexical.term == prior
    assert result.intent.intent == intent
    assert result.route in ("source_glossary", "source_lexical_occurrences")
    assert result.contextual and result.issue is None


@pytest.mark.parametrize("followup", [
    "Phát âm là gì?", "Pháp âm là gì", "Nghĩa của nó là gì?",
    "Cho ví dụ với từ đó?", "Từ này xuất hiện ở đâu?",
])
def test_followup_without_same_session_anchor_asks_for_target(followup):
    result = analyze_question(followup)
    assert result.issue == "lexical_referent_missing"
    assert result.route == "clarification"
    assert result.clarification and "từ nào" in result.clarification


@pytest.mark.parametrize("new_question,new_term", [
    ("Từ book có nghĩa là gì?", "book"),
    ('Từ "computer" đọc thế nào?', "computer"),
    ("What does apple mean?", "apple"),
    ("Từ vựng school là gì?", "school"),
])
def test_explicit_new_word_overrides_old_context(new_question, new_term):
    result = analyze_question(new_question, previous_lexical_term="ruler")
    assert result.lexical and result.lexical.term == new_term
    assert result.contextual is False


@pytest.mark.parametrize("unrelated", [
    "Liệt kê 5 từ vựng lớp 3",
    "Ngữ pháp Unit 3 lớp 4",
    "Bài tập trang 20 lớp 4",
    "Unit 2 nói về gì?",
    "Phát âm từ nào?",
    "Cho tôi 3 từ phát âm IPA",
])
def test_nonlexical_question_cannot_inherit_word(unrelated):
    result=analyze_question(unrelated, previous_lexical_term="ruler")
    assert result.contextual is False
    assert result.lexical is None


def test_conversation_context_clear_removes_lexical_anchor():
    ctx = ConversationContext(grade=3, volume=1, lexical_term="ruler",
                              lexical_grade=3, lexical_volume=1)
    assert not ctx.is_empty()
    ctx.clear()
    assert ctx.is_empty()
    assert ctx.lexical_term is None and ctx.lexical_grade is None


def _turn(role, content, meta=None):
    return {"role": role, "content": content, "meta": meta}


def test_session_history_restores_verified_word_after_server_restart():
    ctx = ConversationContext(lexical_term="ruler", lexical_grade=3,
                              lexical_volume=1)
    history = [
        _turn("user", "Ruler có nghĩa là gì?"),
        _turn("assistant", "nguồn", {
            "intent": "GET_WORD_MEANING",
            "row_count": 3,
            "qa_backend": "v3-read-only",
            "qa_context_v3": context_to_metadata(ctx),
        }),
    ]
    restored = restore_chat_context(history)
    assert restored.lexical_term == "ruler"
    assert restored.lexical_grade == 3
    assert analyze_question("Phát âm là gì?", previous_lexical_term=restored.lexical_term).lexical.term == "ruler"


def test_legacy_successful_source_answer_is_recoverable_without_qa_context():
    history = [
        _turn("user", "Từ ruler có nghĩa là gì?"),
        _turn("assistant", "thước kẻ", {
            "intent":"GET_WORD_MEANING", "qa_backend":"v3-read-only",
            "row_count":3,
        }),
        _turn("user", "Pháp âm là gì?"),
        _turn("assistant", "Chưa xác định", {
            "intent":"CLARIFICATION_NEEDED", "row_count":0,
        }),
    ]
    restored = restore_chat_context(history)
    assert restored.lexical_term == "ruler"


@pytest.mark.parametrize("meta", [
    {"intent":"GET_WORD_MEANING","row_count":0,"qa_backend":"v3-read-only"},
    {"intent":"GET_WORD_MEANING","row_count":3,"qa_backend":"legacy"},
    {"intent":"GET_VOCAB","row_count":5,"qa_backend":"v3-read-only"},
    {"intent":"CLARIFICATION_NEEDED","row_count":0},
])
def test_unverified_or_nonlexical_history_cannot_establish_referent(meta):
    history=[_turn("user","Ruler có nghĩa là gì?"),
             _turn("assistant","some answer",meta)]
    assert restore_chat_context(history).lexical_term is None


def test_successful_nonlexical_topic_shift_invalidates_older_anchor():
    ctx=ConversationContext(lexical_term="ruler")
    history=[
        _turn("user","Ruler có nghĩa là gì?"),
        _turn("assistant","result",{"qa_context_v3":context_to_metadata(ctx)}),
        _turn("user","Lấy 5 từ vựng lớp 3"),
        _turn("assistant","5 từ",{"intent":"GET_VOCAB","row_count":5,
                                  "qa_context_v3":context_to_metadata(ConversationContext())})
    ]
    assert restore_chat_context(history).lexical_term is None


def test_db_recent_message_reader_uses_latest_messages_and_session_isolation(tmp_path,monkeypatch):
    db_path=tmp_path/"chat_test.sqlite3"
    monkeypatch.setattr(webdb,"DEFAULT_DB_PATH",db_path)
    webdb.init_db()
    for index in range(26):
        webdb.append_chat_message("session-a", role="user", content=f"older message {index}")
    webdb.append_chat_message("session-a", role="user",content="Từ ruler nghĩa là gì?")
    webdb.append_chat_message("session-a", role="assistant",content="verified",meta={
        "intent":"GET_WORD_MEANING", "qa_backend":"v3-read-only",
        "row_count":3, "qa_context_v3":context_to_metadata(
            ConversationContext(lexical_term="ruler")),
    })
    webdb.append_chat_message("session-b",role="user",content="Từ book nghĩa là gì?")
    webdb.append_chat_message("session-b",role="assistant",content="verified",meta={
        "intent":"GET_WORD_MEANING", "qa_backend":"v3-read-only",
        "row_count":3, "qa_context_v3":context_to_metadata(
            ConversationContext(lexical_term="book")),
    })
    rows_a=webdb.list_recent_chat_messages("session-a",limit=4)
    rows_b=webdb.list_recent_chat_messages("session-b",limit=4)
    assert len(rows_a)==4 and len(rows_b)==2
    assert restore_chat_context(rows_a).lexical_term == "ruler"
    assert restore_chat_context(rows_b).lexical_term == "book"
    assert restore_chat_context(webdb.list_recent_chat_messages("session-c")).lexical_term is None


def test_source_backed_service_updates_anchor_only_after_success(monkeypatch):
    ctx=ConversationContext()
    service=SourceBackedV3QA(fuseki_client=object(),context=ctx)
    def fake_respond(question,analysis):
        # Simulate verified source row without writing or reading Fuseki.
        success = "unknownnonword" not in question and not analysis.issue
        return QAResult(
            question=question, intent=analysis.intent, entities=analysis.entities,
            planned=None, sparql_query="SELECT ?b WHERE {}", 
            rows=[{"block":"id","graph":"urn:source","label":"source"}] if success else [],
            graphs=["urn:source"] if success else [],
            answer_text="source" if success else "clarify",
            error=None if success else "no_match", context=service.context,
        )
    monkeypatch.setattr(service,"_ask_understanding",fake_respond)
    service.ask("Từ ruler nghĩa là gì?")
    assert ctx.lexical_term == "ruler"
    service.ask("Phát âm là gì?")
    assert ctx.lexical_term == "ruler"
    service.ask("Từ book nghĩa là gì?")
    assert ctx.lexical_term == "book"
    service.ask("Lấy 5 từ vựng?")
    assert ctx.lexical_term is None


def test_failed_new_headword_clears_previous_anchor(monkeypatch):
    ctx=ConversationContext(lexical_term="ruler")
    service=SourceBackedV3QA(fuseki_client=object(),context=ctx)
    def fake_failure(question,analysis):
        return QAResult(question=question,intent=analysis.intent,
                        entities=analysis.entities,planned=None,sparql_query=None,
                        rows=[],graphs=[],answer_text="no source",
                        error="glossary_entry_not_verified",context=ctx)
    monkeypatch.setattr(service,"_ask_understanding",fake_failure)
    service.ask("Từ unknownnonword nghĩa là gì?")
    assert ctx.lexical_term is None


def test_http_api_session_isolation_and_restart_recovery_with_fake_source(tmp_path,monkeypatch):
    """Exercises the actual FastAPI route and durable SQLite metadata.

    No real Fuseki or PDF is needed for this transport-level context test.
    """
    from src.web.app import app
    from src.web import routes_chat
    from src.web.qa_backend_v3 import QASelection
    import src.question_answering.source_glossary_v3 as glossary

    monkeypatch.setattr(webdb,"DEFAULT_DB_PATH",tmp_path/"isolated_web.sqlite")
    webdb.init_db()
    monkeypatch.setattr(webdb,"list_upload_graph_uris",lambda:[])
    def fake_glossary(service,question,*,term,intent,entities=None):
        return QAResult(
            question=question,intent=intent,entities=entities,
            planned=None,sparql_query="SELECT ?source WHERE {}",
            rows=[{"block":"source-block-1","graph":"urn:sha","label":term}],
            graphs=["urn:sha"],answer_text=f"Mục từ: {term}, facet: {intent.intent}",
            error=None,context=service.context,
        )
    monkeypatch.setattr(glossary,"answer_word_entry",fake_glossary)
    monkeypatch.setattr(routes_chat,"create_web_qa",lambda ctx,legacy_graphs=None: QASelection(
        service=SourceBackedV3QA(fuseki_client=object(),context=ctx),
        backend="v3-read-only",dataset="AlphaminiEnglishAi",
    ))
    with TestClient(app) as client:
        def query(sid,question):
            response=client.post("/api/chat",json={"session_id":sid,"question":question})
            assert response.status_code==200
            return response.json()
        a=query("sid-a","Từ ruler có nghĩa là gì?")
        assert a["intent"]=="GET_WORD_MEANING"
        a=query("sid-a","Pháp âm là gì?")
        assert a["intent"]=="GET_WORD_PRONUNCIATION"
        assert "ruler" in a["answer_text"]
        b=query("sid-b","Phát âm là gì?")
        assert b["intent"]=="CLARIFICATION_NEEDED"
        assert b["error"]=="lexical_referent_missing"
        query("sid-b","Từ elephant có nghĩa là gì?")
        b=query("sid-b","Cách đọc thế nào?")
        assert "elephant" in b["answer_text"] and "ruler" not in b["answer_text"]
        a=query("sid-a","Từ book có nghĩa là gì?")
        a=query("sid-a","Đọc thế nào?")
        assert "book" in a["answer_text"] and "ruler" not in a["answer_text"]
        # Every POST restores from the DB, not a singleton context map.
        saved=webdb.list_recent_chat_messages("sid-a")
        assert restore_chat_context(saved).lexical_term=="book"
        # Fresh session (New chat button creates a fresh ID) has no anchor.
        fresh=query("sid-new","Nó có nghĩa là gì?")
        assert fresh["error"]=="lexical_referent_missing"
