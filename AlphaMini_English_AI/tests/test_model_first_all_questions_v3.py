"""Semantic-model-first comparison: every test-mode utterance is parsed.

Fixtures use verified-source-shaped context, never hardcoded source answers.
"""
from types import SimpleNamespace
from pathlib import Path

import pytest

from src.question_answering.hybrid_router_v3 import begin_hybrid_turn
from src.question_answering.service import ConversationContext
from src.question_answering import hybrid_router_v3 as router

GRAPH = "urn:alphamini:kb-v3:source:" + "a" * 64


def _service(mode="qwen_always"):
    context = ConversationContext(lexical_batch=[
        {"word": word, "graph": GRAPH,
         "block": f"daaaaaaaa-p0041-b{i:04d}"}
        for i, word in enumerate(["gardener", "writer", "teacher"], 1)
    ])
    index = SimpleNamespace(dataset_graphs=[GRAPH], dataset_books={
        GRAPH: [SimpleNamespace(grade=5, volume=1)]
    })
    return SimpleNamespace(
        context=context, analysis_mode=mode, qwen3_enabled=True,
        _graph_index=lambda: index, qwen3_called=False, qwen3_used=False,
    )


@pytest.mark.parametrize("mode", ["qwen_always", "hybrid_auto"])
def test_model_can_select_one_verified_explicit_word_not_first_list(
    monkeypatch, mode,
):
    svc = _service(mode)
    monkeypatch.setenv("ALPHAMINI_NL2SPARQL_ENGINE", "ollama")
    monkeypatch.setattr(
        "src.question_answering.ontology_dynamic_qa.semantic_model_enabled",
        lambda: True,
    )
    model_calls = []
    monkeypatch.setattr(
        router, "_qwen_frame",
        lambda question, ctx, relations: model_calls.append(question) or {
            "intent": "sentence_examples", "reference": "previous_vocabulary",
            "entities": {"words": ["teacher"]}, "filters": {},
            "relations": [], "quantity": {"count": 2},
        },
    )
    selected = []
    def answer(_svc, _question, request):
        selected.append(request)
        return SimpleNamespace(error=None, rows=[{"word": "teacher"}],
                               answer_text="Verified source answer")
    monkeypatch.setattr(
        "src.question_answering.source_sentence_batch_v3.answer_sentence_request",
        answer,
    )
    result = begin_hybrid_turn(svc, "teacher lấy 2 câu có từ này")
    assert result.answer_text == "Verified source answer"
    assert model_calls == ["teacher lấy 2 câu có từ này"]
    assert selected[0].mode == "target"
    assert selected[0].count == 2
    assert selected[0].target_word == "teacher"
    assert svc.hybrid_router["model_applied"] is True
    assert svc.hybrid_router["validated_slots"]["entities"]["words"] == ["teacher"]


def test_unavailable_model_is_reported_without_pretending_it_was_called(monkeypatch):
    svc = _service()
    monkeypatch.delenv("ALPHAMINI_NL2SPARQL_ENGINE", raising=False)
    monkeypatch.setattr(
        "src.question_answering.ontology_dynamic_qa.semantic_model_enabled",
        lambda: False,
    )
    monkeypatch.setattr(
        "src.question_answering.local_llm_v3.local_model_status",
        lambda: {"model_connected": False},
    )
    monkeypatch.setattr(router, "_qwen_frame",
                        lambda *args: pytest.fail("Model not installed"))
    assert begin_hybrid_turn(svc, "teacher lấy 2 câu có từ này") is None
    assert svc.analysis_mode == "qwen_always"
    assert svc.qwen3_called is False
    assert svc.hybrid_router["status"] == "model_not_installed_or_offline"


def test_web_keeps_explicit_test_mode_when_model_unavailable():
    script = Path("src/web/static/js/chat.js").read_text(encoding="utf8")
    assert "return analysisPreference;" in script
    assert 'return qwenAvailable ? analysisPreference : "kb_only";' not in script


def test_status_auto_detects_local_model_without_env_vars(monkeypatch):
    from src.web.routes_chat import api_chat_understanding_status
    monkeypatch.delenv("ALPHAMINI_NL2SPARQL_ENGINE", raising=False)
    monkeypatch.setattr(
        "src.question_answering.ontology_dynamic_qa.semantic_model_enabled",
        lambda: False,
    )
    monkeypatch.setattr(
        "src.question_answering.local_llm_v3.local_model_status",
        lambda: {"model": "qwen3:0.6b", "model_connected": True,
                 "provider": "ollama"},
    )
    status = api_chat_understanding_status()
    assert status["model_configured"] is True
    assert status["model_connected"] is True
    assert status["engine"] == "kb_hybrid_local"
