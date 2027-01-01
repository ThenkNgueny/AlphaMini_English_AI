import pytest
from src.web import routes_chat as chat, recovery_qa, chat_tutor_conversation_v1 as tutor
from src import data_source

@pytest.fixture
def missing(monkeypatch,tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(data_source,"datasets_root",lambda:tmp_path/"missing")

def test_tutor_only_survives_without_canonical_data(monkeypatch,missing):
    marker=object()
    monkeypatch.setattr(chat,"_try_tutor_chat",lambda b:marker)
    monkeypatch.setattr(recovery_qa,"run",lambda *a:pytest.fail("dialogue must not enter RDF recovery"))
    body=chat.ChatIn(question="Hello! I like drawing.",tutor_only=True,tutor_chat_enabled=True)
    assert chat.api_chat(body) is marker

def test_explicit_clear_conversation_survives_in_lesson_scope(monkeypatch,missing):
    marker=object()
    monkeypatch.setattr(chat,"_try_tutor_chat",lambda b:marker)
    body=chat.ChatIn(question="Hello! I like drawing.",grade_scope=4,unit_scope=1,tutor_chat_enabled=True)
    assert chat.api_chat(body) is marker

def test_source_question_still_reaches_evidence_recovery(monkeypatch,missing):
    monkeypatch.setattr(chat,"_try_tutor_chat",lambda b:pytest.fail("textbook request routed to tutor"))
    class RecoveryReached(Exception):pass
    def recovery(*a):raise RecoveryReached()
    monkeypatch.setattr(recovery_qa,"run",recovery)
    with pytest.raises(RecoveryReached):
        chat.api_chat(chat.ChatIn(question="từ happy nghĩa là gì",grade_scope=4,tutor_chat_enabled=True))

def test_tutor_only_source_without_scope_is_not_503(monkeypatch,missing):
    monkeypatch.setattr(chat,"_try_tutor_chat",lambda b:None)
    marker=object()
    monkeypatch.setattr(chat,"_save_scope_notice",lambda *a,**k:marker)
    assert chat.api_chat(chat.ChatIn(question="từ happy nghĩa là gì",tutor_only=True)) is marker

def test_susu_context_cap(monkeypatch):
    monkeypatch.setattr(tutor,"_susu_context",lambda:4096)
    assert tutor.tutor_max_context()==4096
    assert tutor._context_for([{"role":"user","content":"Hello"}])==4096
    assert tutor._tutor_timeout(12)==28

