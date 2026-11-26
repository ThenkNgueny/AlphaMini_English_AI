"""Regression: a NEW scoped vocabulary request must override stale chat memory.

Qwen's structured proposal must be grounded before choosing a source-only
executor. No examples or answers are embedded in these tests.
"""
from types import SimpleNamespace
import pytest

from src.question_answering.service import ConversationContext
from src.question_answering.vocabulary_sequence_v3 import (
    VocabRequest, parse_vocabulary_request,
)
from src.question_answering.hybrid_router_v3 import (
    _execute_validated, begin_hybrid_turn,
)
from src.question_answering import hybrid_router_v3 as router

GRAPH = "urn:alphamini:kb-v3:source:" + "a" * 64
QUESTION = (
    "Hãy tìm 5 từ vựng trong sách Tiếng Anh lớp 5 tập 1, "
    "sau đó cho biết phiên âm và trang PDF xuất hiện của từng từ. "
    "Không lấy từ ở tập 2."
)


def _ctx():
    return ConversationContext(
        lexical_batch=[
            {"word": w, "graph": GRAPH, "block": f"daaaaaaaa-p0082-b{i:04d}"}
            for i, w in enumerate(("garden", "forest", "school", "book"), 1)
        ], lexical_count=4,
    )


@pytest.mark.parametrize("ctx", [ConversationContext(), _ctx()])
def test_fresh_explicit_book_selection_ignores_previous_batch(ctx):
    req = parse_vocabulary_request(QUESTION, ctx)
    assert req == VocabRequest(
        "sample", 5, "pronunciation", grade=5, volume=1,
        include_source_page=True,
    )


def test_short_unscoped_facet_followup_still_uses_previous():
    req = parse_vocabulary_request("Phiên âm của các từ này", _ctx())
    assert req.mode == "previous"
    assert req.count == 4


def test_qwen_validated_new_list_can_retrieve_via_safe_executor(monkeypatch):
    service = SimpleNamespace(context=_ctx())
    received = []

    def fake_vocab(svc, q, req):
        received.append(req)
        return SimpleNamespace(error=None, answer_text="Source-verified", rows=[])

    monkeypatch.setattr(
        "src.question_answering.vocabulary_sequence_v3.answer_vocabulary_sequence",
        fake_vocab,
    )
    frame = {
        "intent": "vocabulary_list", "reference": "none",
        "entities": {}, "filters": {
            "grade": 5, "volume": 1, "facet": "pronunciation",
        }, "quantity": {"count": 5}, "relations": [],
    }
    result = _execute_validated(service, QUESTION, frame)
    assert result.answer_text == "Source-verified"
    assert received[0] == VocabRequest(
        "sample", 5, "pronunciation", grade=5, volume=1,
        include_source_page=True,
    )


def test_hybrid_applies_valid_new_list_instead_of_stale_batch(monkeypatch):
    service = SimpleNamespace(
        context=_ctx(), analysis_mode="hybrid_auto",
        qwen3_called=False, qwen3_used=False,
        _graph_index=lambda: SimpleNamespace(
            dataset_graphs=[GRAPH], dataset_books={
                GRAPH: [SimpleNamespace(grade=5, volume=1)]},
        ),
    )
    monkeypatch.setenv("ALPHAMINI_NL2SPARQL_ENGINE", "ollama")
    monkeypatch.setattr(
        "src.question_answering.ontology_dynamic_qa.semantic_model_enabled",
        lambda: True,
    )
    monkeypatch.setattr(router, "_qwen_frame", lambda *_: {
        "intent": "vocabulary_list", "reference": "none",
        "entities": {}, "filters": {
            "grade": 5, "volume": 1, "facet": "pronunciation"},
        "quantity": {"count": 5}, "relations": [],
    })
    monkeypatch.setattr(
        "src.question_answering.vocabulary_sequence_v3.answer_vocabulary_sequence",
        lambda _svc, _q, req: SimpleNamespace(
            error=None, answer_text="Grounded vocabulary",
            rows=[{"word": "verified"}] if req.count == 5 and req.grade == 5
                 and req.volume == 1 and req.mode == "sample" else [],
        ),
    )
    result = begin_hybrid_turn(service, QUESTION)
    assert result.answer_text == "Grounded vocabulary"
    assert service.qwen3_called is True
    assert service.qwen3_used is True
    assert service.hybrid_router["model_valid"] is True
    assert service.hybrid_router["model_applied"] is True
    assert service.hybrid_router["status"] == "grounded_recovery"
