"""Real per-request Qwen3 toggle, not a decorative UI switch.

Tests stay offline: no production Fuseki updates and no Ollama generation.
The browser E2E separately validates the actual DOM/request behavior.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from src.question_answering.entity_linker import EntityLinkingResult
from src.question_answering.intent_classifier import IntentDecision
from src.question_answering.semantic_qa_v3 import SourceBackedV3QA
from src.question_answering.service import ConversationContext, QAResult
from src.web.routes_chat import ChatIn, api_chat

ROOT = Path(__file__).resolve().parents[1]


def _qa_result(question, context, *, name="CLARIFICATION_NEEDED", error=None):
    return QAResult(
        question=question,
        intent=IntentDecision(name, 0.9, "unit test"),
        entities=EntityLinkingResult(),
        planned=None,
        sparql_query=None,
        rows=[],
        graphs=[],
        answer_text="Truy vấn từ KB / Fuseki.",
        context=context,
        error=error,
    )


@pytest.mark.parametrize("bad", ["false", "true", 0, 1, None, {}, []])
def test_toggle_requires_real_boolean_not_string_or_number(bad):
    with pytest.raises(ValidationError):
        ChatIn(question="Kiểm thử", use_qwen3=bad)


def test_legacy_api_defaults_to_previous_enabled_behavior():
    assert ChatIn(question="Tra sách").use_qwen3 is True
    assert ChatIn(question="Tra sách", use_qwen3=False).use_qwen3 is False


def test_off_suppresses_model_call_for_unknown_nlu(monkeypatch):
    from src.question_answering import ontology_dynamic_qa, semantic_turn_v3

    monkeypatch.setenv("ALPHAMINI_NL2SPARQL_ENGINE", "ollama")
    monkeypatch.setattr(ontology_dynamic_qa, "semantic_model_enabled", lambda: True)
    invoked = []
    def fake_model(service, question):
        invoked.append(question)
        return _qa_result(question, service.context, name="ONTOLOGY_DYNAMIC")
    monkeypatch.setattr(semantic_turn_v3, "answer_semantic_turn", fake_model)
    monkeypatch.setattr(SourceBackedV3QA, "_ask_understanding",
                        lambda service, q, nlu: _qa_result(q, service.context))
    vague = "Trình bày mô hình tri thức đang sử dụng"
    off = SourceBackedV3QA(fuseki_client=MagicMock(), context=ConversationContext())
    off.qwen3_enabled = False
    result_off = off.ask(vague)
    assert result_off.intent.intent == "CLARIFICATION_NEEDED"
    assert invoked == []
    assert getattr(off, "qwen3_called", False) is False

    on = SourceBackedV3QA(fuseki_client=MagicMock(), context=ConversationContext())
    on.qwen3_enabled = True
    result_on = on.ask(vague)
    assert result_on.intent.intent == "ONTOLOGY_DYNAMIC"
    assert invoked == [vague]
    assert on.qwen3_called is True


def test_toggle_does_not_mutate_global_environment_or_leak_between_services(monkeypatch):
    from src.question_answering import ontology_dynamic_qa, semantic_turn_v3
    monkeypatch.setenv("ALPHAMINI_NL2SPARQL_ENGINE", "ollama")
    monkeypatch.setattr(ontology_dynamic_qa, "semantic_model_enabled", lambda: True)
    calls = []
    monkeypatch.setattr(semantic_turn_v3, "answer_semantic_turn",
                        lambda service, q: (calls.append(q) or
                                            _qa_result(q, service.context,
                                                       name="ONTOLOGY_DYNAMIC")))
    monkeypatch.setattr(SourceBackedV3QA, "_ask_understanding",
                        lambda service, q, nlu: _qa_result(q, service.context))
    before = dict(__import__("os").environ)
    for index, enabled in enumerate([False, True, False, True]):
        service = SourceBackedV3QA(
            fuseki_client=MagicMock(), context=ConversationContext())
        service.qwen3_enabled = enabled
        service.ask("Kiểm tra tổng quan mô hình")
        assert getattr(service, "qwen3_called", False) is enabled
    assert len(calls) == 2
    assert dict(__import__("os").environ) == before


def test_api_echoes_model_mode_and_persists_per_turn_in_sqlite_meta(monkeypatch):
    from src.web import routes_chat, chat_dataset_router, fuseki_selection

    saves = []
    monkeypatch.setattr(routes_chat.webdb, "ensure_chat_session", lambda sid: None)
    monkeypatch.setattr(routes_chat.webdb, "list_recent_chat_messages",
                        lambda sid: [])
    monkeypatch.setattr(routes_chat.webdb, "append_chat_message",
                        lambda sid, **kwargs: saves.append((sid, kwargs)))
    monkeypatch.setattr(fuseki_selection, "resolve_selection",
                        lambda dataset, graph: (None, None))
    creations = []
    class StubQA:
        def __init__(self, ctx):
            self.context = ctx
            creations.append(self)
        def ask(self, question):
            self.qwen3_called = self.qwen3_enabled and question == "Khó"
            self.qwen3_used = self.qwen3_called
            return _qa_result(question, self.context, name="TEST_KB")
    def choose(context, **options):
        return SimpleNamespace(service=StubQA(context), backend="v3-read-only",
                               dataset=options["dataset"])
    monkeypatch.setattr(chat_dataset_router, "choose_web_qa", choose)

    off = api_chat(ChatIn(
        question="Khó", session_id="toggle-test-off-12345",
        dataset="AlphaminiEnglishAi", use_qwen3=False))
    on = api_chat(ChatIn(
        question="Khó", session_id="toggle-test-on-123456",
        dataset="AlphaminiEnglishAi", use_qwen3=True))
    bypass = api_chat(ChatIn(
        question="Dễ", session_id="toggle-test-easy-1234",
        dataset="AlphaminiEnglishAi", use_qwen3=True))
    assert [c.qwen3_enabled for c in creations] == [False, True, True]
    assert [x.qwen3_enabled for x in (off,on,bypass)] == [False, True, True]
    assert [x.qwen3_called for x in (off,on,bypass)] == [False, True, False]
    assert [x.qwen3_used for x in (off,on,bypass)] == [False, True, False]
    assistant_meta = [
        data["meta"] for _, data in saves
        if data.get("role") == "assistant"
    ]
    assert len(assistant_meta) == 3
    assert [m["qwen3_enabled"] for m in assistant_meta] == [False, True, True]
    assert [m["qwen3_used"] for m in assistant_meta] == [False, True, False]


def test_html_js_css_controls_are_real_and_mobile_safe():
    html = (ROOT/"src/web/templates/chat.html").read_text(encoding="utf8")
    js = (ROOT/"src/web/static/js/chat.js").read_text(encoding="utf8")
    css = (ROOT/"src/web/static/css/workbench-v4.css").read_text(encoding="utf8")
    # The user removed manual analysis controls from the composer.
    assert 'id="qaAnalysisMode"' not in html
    assert 'id="qwen3ModeToggle"' not in html
    assert 'id="qaAnalysisMetrics"' not in html
    assert 'id="chatInput"' in html and 'id="chatBtn"' in html
    # Backend mode comparison remains available to API clients, but the
    # browser always submits Hybrid without honoring stale localStorage modes.
    assert 'const analysisPreference = "hybrid_auto";' in js
    assert 'use_qwen3: qwenEnabledForTurn' in js
    assert 'analysis_mode: analysisForTurn' in js
    assert 'qwen3_called: data.qwen3_called' in js
    assert 'qwen3_enabled: data.qwen3_enabled' in js
    assert '@media(max-width:600px)' in css
