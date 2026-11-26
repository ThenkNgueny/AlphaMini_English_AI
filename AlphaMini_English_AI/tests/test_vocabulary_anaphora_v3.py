"""Cross-turn, source-grounded lexical batch anaphora.

Regression for: 'Lấy 10 từ vựng' -> 'Nó là ai' -> 'Lấy phiên âm của nó'.
Only the old sourced batch may be referenced; an unrelated user string or a
newer verified single lexical item must not be rewritten as that batch.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.question_answering.service import ConversationContext
from src.question_answering.vocabulary_sequence_v3 import (
    answer_vocabulary_sequence,
    parse_vocabulary_request,
)
from src.web.chat_context_v3 import context_to_metadata, restore_chat_context

GRAPH = "urn:alphamini:kb-v3:source:" + "a" * 64
WORDS = ("eye", "yam", "toothache", "football", "tiger",
         "bakery", "yo-yo", "good luck", "badminton", "four")


def batch_context(count=10):
    return ConversationContext(
        lexical_batch=[
            {
                "word": word, "label": word, "kind": "vocabulary",
                "grade": "5", "volume": "1", "page": "44",
                "graph": GRAPH, "block": f"daaaaaaaa-p0044-b{n:04d}",
                "pronunciation": f"/source-{n}/",
                "meaning": f"source-meaning-{n}",
                "source_type": "verified_glossary_row",
            }
            for n, word in enumerate(WORDS[:count], 1)
        ],
        lexical_seen=list(WORDS[:count]),
    )


@pytest.mark.parametrize("q,facet", [
    ("Lấy phiên âm của nó", "pronunciation"),
    ("Phát âm của chúng", "pronunciation"),
    ("Phiên âm của chúng nó?", "pronunciation"),
    ("Cho tôi cách đọc của tụi nó", "pronunciation"),
    ("Nghĩa của nó", "meaning"),
    ("Nghĩa tiếng Việt của chúng", "meaning"),
    ("Nghĩa và phiên âm của nó", "entry"),
    ("Phiên âm của 10 từ đó", "pronunciation"),
    ("Lấy phát âm của các từ trên", "pronunciation"),
    ("Pronunciation of them?", "pronunciation"),
    ("How do I pronounce them?", "pronunciation"),
])
def test_pronoun_references_entire_verified_word_batch(q, facet):
    ctx = batch_context()
    req = parse_vocabulary_request(q, ctx)
    assert req is not None
    assert (req.mode, req.count, req.facet) == ("previous", 10, facet)


@pytest.mark.parametrize("q", [
    "Nó là ai", "Nó là gì?", "Chúng là gì", "Các từ đó là gì?",
    "Danh sách này gồm những gì?",
])
def test_reference_identity_is_about_the_sourced_batch(q):
    ctx = batch_context()
    req = parse_vocabulary_request(q, ctx)
    assert req is not None and req.mode == "referent" and req.count == 10
    result = answer_vocabulary_sequence(SimpleNamespace(context=ctx), q, req)
    assert result.intent.intent == "RESOLVE_REFERENCE"
    assert result.error is None
    assert "10 từ vựng" in result.answer_text
    assert "eye" in result.answer_text and "four" in result.answer_text
    assert result.rows == [] and result.sparql_query is None
    assert result.context is ctx and len(ctx.lexical_batch) == 10


def test_reference_identity_saves_exact_batch_through_multiple_clarifications():
    ctx = batch_context()
    before = [
        {"role": "assistant", "meta": {
            "intent": "GET_VOCAB", "row_count": 10,
            "qa_context_v3": context_to_metadata(ctx),
        }},
    ]
    for q in ("Nó là ai", "Còn những từ đó?"):
        before.append({"role": "user", "content": q})
        before.append({"role": "assistant", "meta": {
            "intent": "RESOLVE_REFERENCE" if q == "Nó là ai" else "CLARIFICATION_NEEDED",
            "row_count": 0, "qa_context_v3": context_to_metadata(ctx),
        }})
    restored = restore_chat_context(before)
    assert [entry["word"] for entry in restored.lexical_batch] == list(WORDS)
    req = parse_vocabulary_request("Lấy phiên âm của nó", restored)
    assert req is not None and (req.mode, req.count, req.facet) == (
        "previous", 10, "pronunciation")


@pytest.mark.parametrize("q", [
    "Nó là ai", "Phiên âm của nó", "Nghĩa của chúng",
])
def test_no_unsupported_batch_reference_without_batch(q):
    assert parse_vocabulary_request(q, ConversationContext()) is None


@pytest.mark.parametrize("q", [
    "Phiên âm của nó", "Nghĩa của nó", "Phát âm của từ đó", "Nó là ai",
])
def test_newer_single_word_lookup_wins_over_stale_batch(q):
    ctx = batch_context()
    ctx.lexical_term = "garden"
    assert parse_vocabulary_request(q, ctx) is None


def test_explicit_plural_reference_wins_when_single_word_also_exists():
    ctx = batch_context()
    ctx.lexical_term = "garden"
    req = parse_vocabulary_request("Phiên âm của 10 từ trên", ctx)
    assert req is not None and req.mode == "previous" and req.count == 10


def test_unrelated_followup_does_not_reinterpret_or_overwrite_batch():
    ctx = batch_context()
    assert parse_vocabulary_request("Nó ở trang nào trong Unit 5?", ctx) is None
    assert parse_vocabulary_request("Phát âm của từ garden", ctx) is None
    assert [x["word"] for x in ctx.lexical_batch] == list(WORDS)
