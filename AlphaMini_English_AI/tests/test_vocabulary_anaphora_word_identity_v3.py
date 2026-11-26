"""Cross-turn which-word anaphora for verified vocabulary + source sentences.

No hardcoded word/questions in the application. Mocked data are verifiable
source-graph/SourceBlock pointers; no Fuseki mutation or LLM in these tests.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.question_answering.service import ConversationContext
from src.question_answering.vocabulary_sequence_v3 import (
    parse_vocabulary_request, answer_vocabulary_sequence,
)
from src.web.chat_context_v3 import context_to_metadata, restore_chat_context

GRAPH = "urn:alphamini:kb-v3:source:" + "a" * 64


def word(name: str, i: int) -> dict:
    return {
        "word": name, "label": name, "kind": "vocabulary",
        "grade": "1", "volume": "1", "page": str(33 + i),
        "graph": GRAPH, "block": f"daaaaaaaa-p0034-b{i:04d}",
        "source_type": "verified_glossary_row",
    }


def sentence(name: str, i: int) -> dict:
    return {
        "word": name, "label": f"I like {name}.",
        "display_label": f"I like {name}.", "kind": "usage_example",
        "grade": "1", "volume": "1", "page": str(33 + i),
        "graph": GRAPH, "block": f"daaaaaaaa-p0034-b{i+20:04d}",
        "sentence_origin": "source_pdf", "translation_vi": "",
    }


def context(names=("goat", "hat")):
    return ConversationContext(
        lexical_batch=[word(name, i) for i, name in enumerate(names, 1)],
        lexical_count=len(names),
        sentence_last_mode="combined",
        sentence_last_rows=[sentence(name, i) for i, name in enumerate(names, 1)],
    )


@pytest.mark.parametrize("query", [
    "nó ở đây là từ nào",
    "Nó ở đây là từ gì?",
    "nó là từ nào",
    "nó là từ gì",
    "đó là từ nào",
    "những từ đó là từ nào",
    "ở đây gồm các từ nào",
    "từ nào vậy",
    "Which words were in the previous list?",
])
def test_discourse_word_identity_routes_to_prior_verified_batch(query):
    ctx = context()
    request = parse_vocabulary_request(query, ctx)
    assert request is not None
    assert (request.mode, request.count) == ("referent", 2)
    result = answer_vocabulary_sequence(SimpleNamespace(context=ctx), query, request)
    assert result.error is None
    assert result.intent.intent == "RESOLVE_REFERENCE"
    assert "2 từ vựng" in result.answer_text
    assert "một từ duy nhất" in result.answer_text
    assert "**goat**" in result.answer_text and "**hat**" in result.answer_text
    assert "**I like goat.**" in result.answer_text
    assert "trang PDF" in result.answer_text
    assert "Dịch:" not in result.answer_text
    assert result.sparql_query is None
    assert len([r for r in result.rows if r.get("kind") == "vocabulary"]) == 2
    assert len([r for r in result.rows if r.get("kind") == "usage_example"]) == 2
    assert [x["word"] for x in ctx.lexical_batch] == ["goat", "hat"]


def test_single_word_ambiguity_disappears_for_one_word():
    ctx = context(("goat",))
    query = "nó ở đây là từ nào"
    request = parse_vocabulary_request(query, ctx)
    result = answer_vocabulary_sequence(SimpleNamespace(context=ctx), query, request)
    assert result.error is None
    assert "một từ duy nhất" not in result.answer_text
    assert "**goat**" in result.answer_text
    assert len(result.rows) == 2


@pytest.mark.parametrize("query", [
    "nó ở đây là từ nào",
    "nó là từ nào",
    "từ nào vậy",
])
def test_missing_or_newer_unrelated_referent_is_not_repurposed(query):
    assert parse_vocabulary_request(query, ConversationContext()) is None
    ctx = context()
    ctx.lexical_term = "school"
    assert parse_vocabulary_request(query, ctx) is None


@pytest.mark.parametrize("query", [
    "nó ở trang nào trong Unit 5?",
    "lấy 7 từ bắt đầu bằng chữ G",
    "cho tôi 4 câu có từ garden",
    "đó là người nào",
    "từ greenhouse có nghĩa gì?",
])
def test_other_intents_are_not_taken_as_word_identity(query):
    ctx = context()
    req = parse_vocabulary_request(query, ctx)
    assert req is None or req.mode != "referent"


def test_saved_context_keeps_last_verified_pairs_through_followup():
    old = context(("goat", "hat"))
    meta = {"qa_context_v3": context_to_metadata(old)}
    restored = restore_chat_context([
        {"role":"user", "content": "Lấy 2 từ và 2 câu dùng các từ đó"},
        {"role":"assistant", "meta": meta},
    ])
    assert len(restored.lexical_batch) == 2
    assert len(restored.sentence_last_rows) == 2
    query = "nó ở đây là từ nào"
    result = answer_vocabulary_sequence(
        SimpleNamespace(context=restored),
        query, parse_vocabulary_request(query, restored),
    )
    assert result.error is None and "goat" in result.answer_text
    assert "hat" in result.answer_text
    assert [r["word"] for r in result.rows if r["kind"]=="usage_example"] == [
        "goat", "hat"
    ]


def test_invalid_source_sentence_is_not_presented():
    ctx = context()
    ctx.sentence_last_rows[0]["graph"] = "https://example.com/forged"
    query = "nó ở đây là từ nào"
    answer = answer_vocabulary_sequence(
        SimpleNamespace(context=ctx),
        query, parse_vocabulary_request(query, ctx),
    )
    assert answer.error is None
    assert "I like goat." not in answer.answer_text
    assert "**goat**" in answer.answer_text
    assert "I like hat." in answer.answer_text
