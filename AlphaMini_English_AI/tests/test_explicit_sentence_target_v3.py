"""Regression: explicit source-backed headword beats old plural lexical batch.

All modes use the same deterministic sentence executor; no hardcoded answers.
"""
from types import SimpleNamespace
import pytest

from src.question_answering.service import ConversationContext
from src.question_answering.source_sentence_batch_v3 import (
    SentenceRequest, parse_sentence_request, answer_sentence_request,
)
from src.question_answering.semantic_qa_v3 import SourceBackedV3QA

GRAPH = "urn:alphamini:kb-v3:source:" + "a" * 64
WORDS = ("gardener", "writer", "theatre", "teacher")


def _context():
    return ConversationContext(
        lexical_batch=[{
            "word": w, "graph": GRAPH,
            "block": f"daaaaaaaa-p0082-b{i:04d}",
            "grade": "5", "volume": "1", "page": "82",
        } for i, w in enumerate(WORDS, 1)],
        lexical_count=len(WORDS),
    )


@pytest.mark.parametrize("question", [
    "teacher lấy 2 câu có từ này",
    "Lấy 2 câu có từ teacher",
    "teacher: cho 2 câu sử dụng từ này",
])
def test_explicit_word_wins_over_prior_batch(question):
    assert parse_sentence_request(question, _context()) == SentenceRequest(
        "target", 2, target_word="teacher",
    )


def test_anaphora_without_named_word_still_uses_prior_batch():
    assert parse_sentence_request("Lấy 2 câu chứa các từ đó", _context()) == (
        SentenceRequest("previous", 2)
    )


def test_two_named_words_need_disambiguation():
    assert parse_sentence_request(
        "teacher và writer lấy 2 câu có các từ này", _context()
    ).mode == "ambiguous_target"


class FakeFuseki:
    def __init__(self):
        self.queries = []
    def query(self, sparql):
        self.queries.append(sparql)
        # Deterministic emulation: each source sentence has distinct provenance.
        return {"results": {"bindings": [
            {"g": GRAPH, "blockId": "daaaaaaaa-p0027-b0001",
             "pageNum": "27", "label": "Do you have a new English teacher?"},
            {"g": GRAPH, "blockId": "daaaaaaaa-p0028-b0002",
             "pageNum": "28", "label": "My teacher is friendly."},
        ]}}


@pytest.mark.parametrize("mode", ["kb_only", "hybrid_auto", "qwen_always"])
def test_all_modes_use_explicit_target_and_preserve_previous_words(
    monkeypatch, mode,
):
    monkeypatch.setattr(
        "src.question_answering.ontology_dynamic_qa.semantic_model_enabled",
        lambda: True,
    )
    monkeypatch.setenv("ALPHAMINI_NL2SPARQL_ENGINE", "ollama")
    from src.question_answering import hybrid_router_v3
    monkeypatch.setattr(
        hybrid_router_v3, "_qwen_frame",
        lambda *_: {
            "intent": "sentence_examples",
            "reference": "previous_vocabulary",
            "entities": {}, "relations": [], "filters": {},
            "quantity": {"count": 2},
        },
    )
    ctx = _context()
    fuseki = FakeFuseki()
    svc = SourceBackedV3QA(fuseki_client=fuseki, context=ctx)
    svc._graph_index = lambda: SimpleNamespace(
        dataset_graphs=[GRAPH],
        dataset_books={GRAPH: [SimpleNamespace(grade=5, volume=1)]},
    )
    svc.analysis_mode = mode
    svc.qwen3_enabled = mode != "kb_only"
    svc._bindings_to_rows = lambda bindings: bindings
    result = svc.ask("teacher lấy 2 câu có từ này")
    assert result.error is None
    assert len(result.rows) == 2
    assert all(row["word"] == "teacher" for row in result.rows)
    assert all("teacher" in row["display_label"].lower() for row in result.rows)
    assert [row["word"] for row in ctx.lexical_batch] == list(WORDS)
    assert all("SELECT" in query.upper() and "DELETE" not in query.upper()
               for query in fuseki.queries)
