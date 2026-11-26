"""AlphaMini adaptive Qwen3 typed semantic router: no generated facts or SPARQL.

Fast KB path and model-assisted analysis share the original trusted QA,
and the 3-mode interface is separately tested through the API & browser.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from src.question_answering.service import ConversationContext
from src.question_answering.hybrid_router_v3 import (
    MODES, assess_question, validate_frame, begin_hybrid_turn,
)
from src.question_answering.ontology_dynamic_qa import OntologyRegistry
from src.web.routes_chat import ChatIn

SHA = "a" * 64
GRAPH = "urn:alphamini:kb-v3:source:" + SHA


def context(has_list=True):
    return ConversationContext(
        lexical_batch=([{
            "word": "garden", "graph": GRAPH,
            "block": "daaaaaaaa-p0001-b0001",
            "grade": "5", "volume": "1", "page": "41",
        }, {
            "word": "reporter", "graph": GRAPH,
            "block": "daaaaaaaa-p0001-b0002",
            "grade": "5", "volume": "1", "page": "82",
        }] if has_list else []),
    )


def service(has_list=True, mode="hybrid_auto"):
    fake_book = SimpleNamespace(grade=5, volume=1)
    idx = SimpleNamespace(
        dataset_graphs=[GRAPH], dataset_books={GRAPH: [fake_book]},
    )
    return SimpleNamespace(
        context=context(has_list), analysis_mode=mode,
        qwen3_enabled=mode != "kb_only",
        _graph_index=lambda: idx,
        qwen3_called=False, qwen3_used=False,
    )


def typed(intent="vocabulary_list", reference="none", *, qty=None,
          entities=None, filters=None, relations=None):
    return {
        "intent": intent, "reference": reference,
        "entities": entities if entities is not None else {},
        "filters": filters if filters is not None else {},
        "relations": relations if relations is not None else [],
        "quantity": qty if qty is not None else {},
        "confidence": 0.78,
    }


def test_default_and_explicit_modes_are_typed_and_backward_compatible():
    assert MODES == {"kb_only", "hybrid_auto", "qwen_always"}
    assert ChatIn(question="Hi").analysis_mode is None
    assert ChatIn(question="Hi", use_qwen3=False).use_qwen3 is False
    for mode in MODES:
        assert ChatIn(question="Hi", analysis_mode=mode).analysis_mode == mode
    for bad in ("all", "kb", "auto", "true", "", "qwen3"):
        with pytest.raises(ValidationError):
            ChatIn(question="Hi", analysis_mode=bad)


def test_fast_simple_request_skips_model_in_hybrid_auto():
    service_obj = service()
    assessment = assess_question("Lấy 2 từ vựng", service_obj.context)
    assert assessment.need_model is False
    assert assessment.confidence >= .8
    assert begin_hybrid_turn(service_obj, "Lấy 2 từ vựng") is None
    assert service_obj.hybrid_router["status"] == "fast_path"
    assert service_obj.qwen3_called is False


def test_complex_and_anaphora_are_low_confidence_cues():
    ctx = context()
    for q in ("Mỗi từ lấy 1 câu", "Phiên âm của chúng",
              "Sửa yêu cầu trước, chỉ lấy 2 từ",
              "Lấy 2 từ rồi sau đó đưa ra câu ví dụ"):
        assessment = assess_question(q, ctx)
        assert assessment.need_model and assessment.confidence < .8


def test_kb_only_never_calls_model_even_for_ambiguous_request(monkeypatch):
    svc = service(mode="kb_only")
    monkeypatch.setattr(
        "src.question_answering.hybrid_router_v3._qwen_frame",
        lambda *a, **k: pytest.fail("KB_ONLY must never call Ollama"),
    )
    assert begin_hybrid_turn(svc, "Mỗi từ lấy 1 câu") is None
    assert svc.hybrid_router["status"] == "kb_only"
    assert svc.qwen3_called is False


@pytest.mark.parametrize("bad", [
    {"intent": "vocabulary_list", "sparql": "DELETE WHERE {?s ?p ?o}"},
    {"intent": "vocabulary_list", "answer": "I made it up"},
    typed(qty={"count": "2"}),
    typed(qty={"count": 22}),
    typed(entities={"grade": 3}),
    typed(entities={"words": ["invented"]}),
    typed(relations=["FakeOntologyPredicate"]),
    typed(filters={"grade": 5, "volume": 1, "injection": 1}),
    typed(intent="arbitrary_request"),
    typed(reference="previous_vocabulary"),
])
def test_untrusted_model_payload_is_rejected(bad):
    svc = service(has_list=False)
    with pytest.raises(ValueError):
        validate_frame(
            bad, question="Lấy 2 từ vựng",
            context=svc.context, ontology=OntologyRegistry(), service=svc,
        )


def test_model_cannot_invent_page_even_if_book_exists():
    svc = service()
    frame = typed(entities={"grade": 5, "volume": 1, "page": 82})
    with pytest.raises(ValueError):
        validate_frame(
            frame, question="Lấy từ bắt đầu bằng chữ G",
            context=svc.context, ontology=OntologyRegistry(), service=svc,
        )


def test_existing_ontology_relation_and_book_scope_must_be_declared():
    svc = service()
    ont = OntologyRegistry()
    relation = next(iter(ont.objects.keys()), next(iter(ont.datatypes.keys())))
    frame = typed(
        intent="ontology_query", relations=[relation],
        filters={"grade": 5, "volume": 1, "page": 82},
    )
    valid = validate_frame(
        frame, question="Lớp 5 tập 1 trang PDF 82 có gì?",
        context=svc.context, ontology=ont, service=svc,
    )
    assert valid["relations"] == [relation]
    assert valid["filters"] == {"grade": 5, "volume": 1, "page": 82}


def test_previous_batch_and_per_word_quantity_allowed_only_when_grounded():
    svc = service()
    frame = typed(
        intent="sentence_examples", reference="previous_vocabulary",
        qty={"per_word": 1}, entities={"words": ["garden", "reporter"]},
    )
    valid = validate_frame(
        frame, question="Mỗi từ lấy 1 câu",
        context=svc.context, ontology=OntologyRegistry(), service=svc,
    )
    assert valid["quantity"]["per_word"] == 1
    assert valid["entities"]["words"] == ["garden", "reporter"]


def test_hybrid_auto_calls_model_for_complex_language_but_no_llm_answer(
    monkeypatch,
):
    svc = service()
    monkeypatch.setenv("ALPHAMINI_NL2SPARQL_ENGINE", "ollama")
    monkeypatch.setattr(
        "src.question_answering.ontology_dynamic_qa.semantic_model_enabled",
        lambda: True,
    )
    hits = []
    def model(q, ctx, rel):
        hits.append(q)
        return typed(
            intent="sentence_examples", reference="previous_vocabulary",
            qty={"per_word": 1},
        )
    monkeypatch.setattr("src.question_answering.hybrid_router_v3._qwen_frame", model)
    result = begin_hybrid_turn(svc, "Mỗi từ lấy 1 câu")
    assert result is None  # deterministic handler remains authoritative
    assert hits == ["Mỗi từ lấy 1 câu"]
    assert svc.qwen3_called and svc.qwen3_used
    assert svc.hybrid_router["model_valid"] is True
    assert svc.hybrid_router["model_applied"] is False
    assert svc.hybrid_router["model_ms"] >= 0


def test_qwen_always_calls_for_simple_question_without_overriding_kb(
    monkeypatch,
):
    svc = service(mode="qwen_always")
    monkeypatch.setenv("ALPHAMINI_NL2SPARQL_ENGINE", "ollama")
    monkeypatch.setattr(
        "src.question_answering.ontology_dynamic_qa.semantic_model_enabled",
        lambda: True,
    )
    calls = []
    monkeypatch.setattr(
        "src.question_answering.hybrid_router_v3._qwen_frame",
        lambda *args: calls.append(args[0]) or typed(qty={"count": 2}),
    )
    assert begin_hybrid_turn(svc, "Lấy 2 từ vựng") is None
    assert calls == ["Lấy 2 từ vựng"]
    assert svc.hybrid_router["model_called"] is True


def test_invalid_model_frame_falls_back_to_rule_based_qa(monkeypatch):
    svc = service(mode="qwen_always")
    monkeypatch.setenv("ALPHAMINI_NL2SPARQL_ENGINE", "ollama")
    monkeypatch.setattr(
        "src.question_answering.ontology_dynamic_qa.semantic_model_enabled",
        lambda: True,
    )
    monkeypatch.setattr(
        "src.question_answering.hybrid_router_v3._qwen_frame",
        lambda *args: {"sparql": "DELETE WHERE {?s ?p ?o}"},
    )
    assert begin_hybrid_turn(svc, "Lấy 2 từ vựng") is None
    assert svc.hybrid_router["model_called"] is True
    assert svc.hybrid_router["status"] == "invalid_or_unavailable"
    assert svc.qwen3_used is False


def test_unresolved_question_rescued_only_by_existing_typed_kb_executor(
    monkeypatch,
):
    from src.question_answering import hybrid_router_v3 as module

    svc = service()
    monkeypatch.setenv("ALPHAMINI_NL2SPARQL_ENGINE", "ollama")
    monkeypatch.setattr(
        "src.question_answering.ontology_dynamic_qa.semantic_model_enabled",
        lambda: True,
    )
    monkeypatch.setattr(
        module, "assess_question",
        lambda *_: module.Assessment(.32, "unknown", ("ambiguous",), True),
    )
    monkeypatch.setattr(
        module, "_qwen_frame",
        lambda *_: typed(
            "vocabulary_facet", "previous_vocabulary",
            filters={"facet": "pronunciation"},
        ),
    )
    dispatched = []
    def fake_answer(_service, _question, req):
        dispatched.append((req.mode, req.count, req.facet))
        return SimpleNamespace(error=None, rows=[], answer_text="Verified lookup")
    monkeypatch.setattr(
        "src.question_answering.vocabulary_sequence_v3.answer_vocabulary_sequence",
        fake_answer,
    )
    result = begin_hybrid_turn(svc, "Phát âm của chúng sao?")
    assert result.answer_text == "Verified lookup"
    assert dispatched == [("previous", 2, "pronunciation")]
    assert svc.hybrid_router["status"] == "grounded_recovery"
    assert svc.hybrid_router["model_applied"] is True


def test_web_uses_automatic_hybrid_without_visible_mode_controls():
    from pathlib import Path
    html = Path("src/web/templates/chat.html").read_text(encoding="utf8")
    script = Path("src/web/static/js/chat.js").read_text(encoding="utf8")
    assert 'id="qaAnalysisMode"' not in html
    assert 'id="qaAnalysisMetrics"' not in html
    assert 'id="qwen3ModeToggle"' not in html
    assert 'const analysisPreference = "hybrid_auto";' in script
    assert "analysis_mode: analysisForTurn" in script
    assert "router_telemetry" in script




def test_api_session_metrics_are_separated_by_mode_and_not_falsely_accurate(
    monkeypatch,
):
    from src.web import routes_chat
    from fastapi import HTTPException

    rows = [
        {"role": "user", "content": "test"},
        {"role": "assistant", "meta": {
            "analysis_mode": "kb_only", "duration_ms": 100,
            "qwen3_called": False, "error": None, "evidence_count": 2,
        }},
        {"role": "assistant", "meta": {
            "analysis_mode": "hybrid_auto", "duration_ms": 140,
            "qwen3_called": True, "error": None, "evidence_count": 1,
            "router_telemetry": {
                "model_called": True, "model_valid": True,
                "model_applied": False, "model_ms": 30,
            },
        }},
        {"role": "assistant", "meta": {
            "analysis_mode": "qwen_always", "duration_ms": 210,
            "qwen3_called": True, "error": "no_source", "evidence_count": 0,
            "router_telemetry": {
                "model_called": True, "model_valid": False,
                "model_applied": False, "model_ms": 120,
            },
        }},
    ]
    monkeypatch.setattr(
        routes_chat.webdb, "list_recent_chat_messages",
        lambda session_id, limit=200: rows,
    )
    res = routes_chat.api_chat_analysis_metrics("a" * 32)
    kb = res["modes"]["kb_only"]
    hybrid = res["modes"]["hybrid_auto"]
    always = res["modes"]["qwen_always"]
    assert (kb["turns"], kb["model_calls"], kb["median_duration_ms"]) == (1, 0, 100)
    assert (hybrid["turns"], hybrid["model_calls"],
            hybrid["typed_model_validated"], hybrid["median_model_ms"]) == (1, 1, 1, 30)
    assert always["successful_turns"] == 0
    assert always["source_backed_turns"] == 0
    assert all(
        value["intent_accuracy"] is None for value in res["modes"].values()
    )
    with pytest.raises(HTTPException):
        routes_chat.api_chat_analysis_metrics("../../shadow")


def test_api_mode_default_is_adaptive_and_legacy_off_cannot_call_model():
    from src.web.routes_chat import ChatIn
    assert ChatIn(question="One").analysis_mode is None
    assert ChatIn(question="One", use_qwen3=False).use_qwen3 is False
    assert ChatIn(
        question="One", analysis_mode="qwen_always", use_qwen3=True,
    ).analysis_mode == "qwen_always"
