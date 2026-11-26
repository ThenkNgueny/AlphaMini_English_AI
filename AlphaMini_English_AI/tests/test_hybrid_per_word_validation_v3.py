"""Security regression: Qwen3 may not invent per-word example counts."""
from types import SimpleNamespace

import pytest

from src.question_answering.hybrid_router_v3 import validate_frame
from src.question_answering.ontology_dynamic_qa import OntologyRegistry
from src.question_answering.service import ConversationContext

GRAPH = "urn:alphamini:kb-v3:source:" + "a" * 64


def _validate(per_word, question):
    ctx = ConversationContext(lexical_batch=[
        {"word": "garden", "graph": GRAPH, "block": "b1"},
        {"word": "reporter", "graph": GRAPH, "block": "b2"},
    ])
    index = SimpleNamespace(dataset_graphs=[GRAPH], dataset_books={
        GRAPH: [SimpleNamespace(grade=5, volume=1)]
    })
    service = SimpleNamespace(context=ctx, _graph_index=lambda: index)
    return validate_frame({
        "intent": "sentence_examples",
        "reference": "previous_vocabulary",
        "entities": {}, "filters": {}, "relations": [],
        "quantity": {"per_word": per_word},
    }, question=question, context=ctx, ontology=OntologyRegistry(), service=service)


def test_explicit_per_word_count_is_accepted():
    assert _validate(2, "Mỗi từ lấy 2 câu")["quantity"]["per_word"] == 2


@pytest.mark.parametrize("quantity, utterance", [
    (2, "Mỗi từ lấy 1 câu"),
    (2, "Mỗi từ tạo câu"),
    (3, "Each word gets 2 sentences"),
    (1, "Lấy 1 câu từ danh sách trước"),
])
def test_fabricated_or_implicit_count_is_rejected(quantity, utterance):
    with pytest.raises(ValueError, match="Unstated per-word quantity"):
        _validate(quantity, utterance)
