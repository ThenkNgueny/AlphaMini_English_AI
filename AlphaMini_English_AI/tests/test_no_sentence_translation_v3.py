"""No example-sentence translations; explicit vocabulary meaning must stay KB sourced.

This protects the product decision that 'dịch' after a verified word batch
means glossary meanings, NOT translating English example sentences by an LLM.
"""
from types import SimpleNamespace

import pytest

from src.question_answering.service import ConversationContext, QAResult
from src.question_answering.intent_classifier import IntentDecision
from src.question_answering.source_sentence_batch_v3 import (
    _sentence_lines, _vocabulary_lines,
    answer_sentence_request, answer_sentence_preference,
    parse_sentence_request, parse_sentence_preference,
)
from src.question_answering.vocabulary_sequence_v3 import (
    parse_vocabulary_request,
)
from src.question_answering import source_sentence_batch_v3 as batch


GRAPH = "urn:alphamini:kb-v3:source:" + "a" * 64


def word(name):
    return {
        "word": name, "meaning": "nghĩa trong sách", "pronunciation": "/test/",
        "kind": "vocabulary", "grade": "3", "volume": "1", "page": "10",
        "graph": GRAPH, "block": "daaaaaaaa-p0010-b0001",
    }


def sentence(name):
    return {
        "word": name, "kind": "usage_example",
        "display_label": f"I like {name}.", "label": f"I like {name}.",
        "grade": "3", "volume": "1", "page": "10",
        "graph": GRAPH, "block": "daaaaaaaa-p0010-b0002",
        "translation_vi": "BẢN DỊCH CÂU KHÔNG ĐƯỢC HIỆN",
        "sentence_origin": "source_pdf",
    }


@pytest.mark.parametrize("include_translation", [True, False])
def test_sentence_render_never_contains_translation_or_placeholder(include_translation):
    out = "\n".join(_sentence_lines([sentence("cake")], 1, include_translation))
    assert "**I like cake.**" in out
    assert "Nguồn: Lớp 3" in out
    assert "Dịch:" not in out
    assert "BẢN DỊCH" not in out
    assert "chưa có bản dịch" not in out


def test_word_list_defaults_to_words_only_until_explicit_meaning_request():
    out = "\n".join(_vocabulary_lines([word("cake")]))
    assert "**cake**" in out
    assert "nghĩa trong sách" not in out
    assert "/test/" not in out


@pytest.mark.parametrize("utterance", [
    "dịch", "Dịch nghĩa", "lấy nghĩa", "nghĩa",
    "nghĩa của các từ này", "dịch nghĩa các từ vừa lấy",
])
def test_translation_after_last_word_batch_routes_to_kb_glossary_not_llm(utterance):
    context = ConversationContext(lexical_batch=[word("cake"), word("jam")])
    assert parse_sentence_preference(utterance) is None
    request = parse_vocabulary_request(utterance, context)
    assert request is not None
    assert request.mode == "previous"
    assert request.count == 2
    assert request.facet == "meaning"


def test_explicit_sentence_translation_cannot_turn_sentence_translation_on():
    ctx = ConversationContext(
        lexical_batch=[word("cake")],
        sentence_last_mode="combined",
        sentence_last_rows=[sentence("cake")],
        sentence_include_translation=True,
    )
    request = parse_sentence_preference("Dịch các câu trên luôn")
    assert request is True
    response = answer_sentence_preference(
        SimpleNamespace(context=ctx), "Dịch các câu trên luôn", request,
    )
    assert response.error is None
    assert ctx.sentence_include_translation is False
    assert "I like cake." in response.answer_text
    assert "nghĩa trong sách" not in response.answer_text
    assert "BẢN DỊCH" not in response.answer_text
    assert "Dịch:" not in response.answer_text
    assert all(not row.get("translation_vi") for row in response.rows)


def test_compound_outputs_only_words_english_sentences_and_sources(monkeypatch):
    ctx = ConversationContext()
    service = SimpleNamespace(context=ctx)
    words = [word("cake"), word("jam")]
    sentences = [sentence("cake"), sentence("jam")]

    def sample(service, question, request):
        ctx.lexical_batch = list(words)
        ctx.lexical_count = 2
        return QAResult(
            question=question,
            intent=IntentDecision("GET_VOCAB", 1.0),
            entities=None, planned=None, sparql_query=None,
            rows=list(words), answer_text="Câu cũ gồm nghĩa từ không được hiển thị",
            context=ctx,
        )

    monkeypatch.setattr(batch, "answer_vocabulary_sequence", sample)
    monkeypatch.setattr(batch, "_lookup_source_sentences",
                        lambda service, words, count: (sentences, [], "SELECT"))
    question = "Lấy 2 từ và 2 câu có các từ đó"
    request = parse_sentence_request(question, ctx)
    assert request.mode == "combined"
    result = answer_sentence_request(service, question, request)
    assert result.error is None
    assert len(result.rows) == 4
    assert [r["word"] for r in result.rows[:2]] == ["cake", "jam"]
    assert [r["word"] for r in result.rows[2:]] == ["cake", "jam"]
    assert "**cake**" in result.answer_text
    assert "**I like cake.**" in result.answer_text
    assert "Nguồn: Lớp 3" in result.answer_text
    for forbidden in ("Dịch:", "BẢN DỊCH", "nghĩa trong sách", "/test/",
                      "chưa có bản dịch"):
        assert forbidden not in result.answer_text


def test_old_sqlite_context_cannot_reenable_or_reintroduce_sentence_translation():
    from src.web.chat_context_v3 import context_to_metadata, restore_chat_context
    ctx = ConversationContext(
        lexical_batch=[word("cake")], sentence_last_mode="combined",
        sentence_include_translation=True, sentence_last_rows=[sentence("cake")],
    )
    exported = context_to_metadata(ctx)
    assert exported["sentence_include_translation"] is False
    assert exported["sentence_last_rows"][0]["translation_vi"] == ""
    # Simulate a historical SQLite turn saved before this product decision.
    exported["sentence_include_translation"] = True
    exported["sentence_last_rows"][0]["translation_vi"] = "OLD TRANSLATION"
    restored = restore_chat_context([
        {"role": "assistant", "meta": {"qa_context_v3": exported}},
    ])
    assert restored.sentence_include_translation is False
    assert restored.sentence_last_rows[0]["translation_vi"] == ""
