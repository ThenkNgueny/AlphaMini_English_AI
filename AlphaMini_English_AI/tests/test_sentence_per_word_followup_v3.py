"""Natural per-headword English sentence requests, source-only and persistent context.

No hardcoded answer vocabulary in the app; tests use generic synthetic names and
original source fragments. Qwen3 cannot invent classroom sentences or citations.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.question_answering.service import ConversationContext
from src.question_answering.source_sentence_batch_v3 import (
    SentenceRequest, parse_sentence_request, answer_sentence_request,
)
from src.question_answering.source_sentence_fallback_v3 import source_candidate_fragments
from src.question_answering import source_sentence_batch_v3 as sentence_module
from src.web.chat_context_v3 import context_to_metadata, restore_chat_context

GRAPH = "urn:alphamini:kb-v3:source:" + "a" * 64
BLOCK = "daaaaaaaa-p0041-b0001"
TARGETS = ("water", "basket", "school", "book")


def word(text, i):
    return dict(
        word=text, kind="vocabulary", label=text, graph=GRAPH,
        block=f"daaaaaaaa-p0041-b{i:04d}", grade="5", volume="1",
        page="41", source_type="verified_glossary_row",
    )


def context(with_pending=False):
    ctx = ConversationContext(
        lexical_batch=[word(w, i) for i, w in enumerate(TARGETS, 1)],
        lexical_count=4,
    )
    if with_pending:
        ctx.lexical_pending_spelling = [{
            "word": "baskte",
            "suggested_word": "basket",
            "graph": GRAPH,
            "block": BLOCK,
        }]
    return ctx


@pytest.mark.parametrize("question", [
    "Mỗi từ lấy 1 câu",
    "Mỗi từ lấy 1 câu có từ đó",
    "Lấy 1 câu cho mỗi từ",
    "Từng từ lấy một câu",
    "mỗi từ viết 1 câu",
])
def test_every_word_is_one_each_not_one_total(question):
    req = parse_sentence_request(question, context())
    assert req == SentenceRequest("previous", 4, per_word=1)


def test_each_two_source_sentences_multiply_by_number_of_words():
    req = parse_sentence_request("Mỗi từ lấy 2 câu", context())
    assert req == SentenceRequest("previous", 8, per_word=2)
    assert parse_sentence_request(
        "Lấy 3 từ và mỗi từ 1 câu", ConversationContext()
    ) == SentenceRequest("combined", 3, per_word=1)


def test_long_copied_answer_then_per_word_instruction_is_followup_not_random():
    copy = " ".join(
        f"{i}. {item} — /example/ Nguồn IPA: Lớp 5, tập 1, trang PDF 41."
        for i, item in enumerate(TARGETS, 1)
    )
    copy += " Không thấy đúng từ này; Có phải bạn muốn hỏi basket? "
    copy += "Mỗi từ lấy 1 câu có từ đó"
    assert parse_sentence_request(copy, context()) == SentenceRequest(
        "previous", 4, per_word=1,
    )
    assert parse_sentence_request(
        "Mỗi từ lấy 1 câu", ConversationContext()
    ) == SentenceRequest("missing", 0, per_word=1)


def test_each_count_limit_rejects_more_than_twenty_source_sentences():
    ctx = ConversationContext(
        lexical_batch=[word(f"word{i}", i) for i in range(15)]
    )
    assert parse_sentence_request(
        "Mỗi từ lấy 2 câu", ctx
    ) == SentenceRequest("invalid", 30, per_word=2)


def test_plain_total_count_is_not_reinterpreted_as_every_word():
    assert parse_sentence_request(
        "Lấy 1 câu có các từ này", context()
    ) == SentenceRequest("previous", 1)


class FakeFuseki:
    def __init__(self, source_rows):
        self.queries = []
        self.source_rows = source_rows

    def query(self, query):
        self.queries.append(query)
        return {"results": {"bindings": self.source_rows}}


class FakeQA:
    def __init__(self, rows):
        self.fuseki = FakeFuseki(rows)

    @staticmethod
    def _bindings_to_rows(raw):
        return raw


def _source_row(text, block=BLOCK):
    return dict(g=GRAPH, blockId=block, pageNum="41",
                label=text, kind="other")


def test_fallback_extracts_only_verbatim_complete_sentence_not_extra_words():
    raw = (
        "team and take care of other people. "
        "Mary would like to be a gardener. She"
    )
    qa = FakeQA([_source_row(raw)])
    found = source_candidate_fragments(qa, [GRAPH], "gardener")
    assert len(found) == 1
    assert found[0]["label"] == "Mary would like to be a gardener."
    assert found[0]["source_label"] == raw
    assert found[0]["source_fragment_of_block"] is True
    assert found[0]["blockId"] == BLOCK
    assert qa.fuseki.queries and "SELECT" in qa.fuseki.queries[0].upper()
    assert not any(tag in qa.fuseki.queries[0] for tag in ("INSERT", "DELETE", "UPDATE"))


def test_fallback_accepts_full_sentence_pattern_but_not_incomplete_exercise():
    qa = FakeQA([
        _source_row("3. Why would you like to be a reporter?"),
        _source_row("3. Mary would like to be a gardener because she wants to"),
        _source_row("c. gardener"),
        _source_row("gardener (n)"),
    ])
    reporter = source_candidate_fragments(qa, [GRAPH], "reporter")
    gardener = source_candidate_fragments(qa, [GRAPH], "gardener")
    assert len(reporter) == 1
    assert reporter[0]["label"] == "Why would you like to be a reporter?"
    assert gardener == []


def test_provenance_scope_and_term_are_validated_before_fuseki_query():
    qa = FakeQA([])
    for graphs, word in ((["https://example.com"], "garden"),
                         ([GRAPH], "garden\" UNION {?s ?p ?o}")):
        with pytest.raises(ValueError):
            source_candidate_fragments(qa, graphs, word)
    assert qa.fuseki.queries == []


def test_persisted_unconfirmed_spelling_looks_like_hint_not_a_word():
    ctx = context(with_pending=True)
    meta = context_to_metadata(ctx)
    assert len(meta["lexical_batch"]) == 4
    assert len(meta["lexical_pending_spelling"]) == 1
    old = restore_chat_context([
        {"role": "assistant", "meta": {"qa_context_v3": meta}},
    ])
    assert len(old.lexical_batch) == 4
    assert old.lexical_pending_spelling[0]["word"] == "baskte"
    assert old.lexical_pending_spelling[0]["suggested_word"] == "basket"
    assert all(r["word"] != "baskte" for r in old.lexical_batch)
    # Bad graph ID cannot survive local SQLite context restoration.
    meta["lexical_pending_spelling"][0]["graph"] = "http://forged"
    invalid = restore_chat_context([
        {"role": "assistant", "meta": {"qa_context_v3": meta}},
    ])
    assert invalid.lexical_pending_spelling == []


def test_response_keeps_verified_sentences_and_marks_typo_example_as_tentative(
    monkeypatch,
):
    ctx = context(with_pending=True)
    service = SimpleNamespace(context=ctx)
    calls = []

    def fake_lookup(svc, selected, n, *, per_word=1):
        calls.append((tuple(r["word"] for r in selected), n, per_word))
        if len(selected) == 1:
            return [dict(
                word="basket", label="Can you see the basket?",
                display_label="Can you see the basket?", kind="usage_example",
                graph=GRAPH, block=BLOCK, page="41", grade="5", volume="1",
                sentence_origin="source_pdf",
            )], [], "SELECT"
        return [dict(
            word=r["word"], label=f"I see {r['word']}.",
            display_label=f"I see {r['word']}.", kind="usage_example",
            graph=GRAPH, block=BLOCK, page="41", grade="5", volume="1",
            sentence_origin="source_pdf",
        ) for r in selected], [], "SELECT"

    monkeypatch.setattr(sentence_module, "_lookup_source_sentences", fake_lookup)
    question = "Mỗi từ lấy 1 câu"
    result = answer_sentence_request(
        service, question, parse_sentence_request(question, ctx)
    )
    assert result.error is None
    assert calls == [(TARGETS, 4, 1), (("basket",), 1, 1)]
    assert "4/4 câu" in result.answer_text
    assert "Có phải bạn muốn hỏi **basket**?" in result.answer_text
    assert "Câu gợi ý" in result.answer_text
    assert "Dịch:" not in result.answer_text
    assert len([r for r in result.rows if r["kind"] == "usage_example"]) == 4
    suggestions = [r for r in result.rows if r["kind"] == "usage_example_suggestion"]
    assert len(suggestions) == 1
    assert suggestions[0]["is_confirmed"] is False
    assert suggestions[0]["requested_word"] == "baskte"
    assert len(ctx.lexical_batch) == 4
    assert len(ctx.sentence_last_rows) == 4



def test_existing_chat_before_new_pending_metadata_recovers_only_source_evidence():
    """A previously saved 5-item answer can be continued without new Chat."""
    old = context(with_pending=False)
    meta_old = context_to_metadata(old)
    assert "lexical_pending_spelling" in meta_old
    verified_evidence = [{"raw": r} for r in old.lexical_batch]
    unresolved_evidence = [{
        "raw": {
            "word": "baskte", "kind": "vocabulary", "graph": "",
            "block": "", "source_type": "not_found",
            "suggested_word": "basket", "glossary_graph": GRAPH,
            "glossary_blocks": [BLOCK],
        }
    }]
    messages = [
        {"role": "assistant", "meta": {
            "intent": "GET_VOCAB_PRONUNCIATION",
            "error": "vocabulary_batch_partially_sourced",
            "qa_context_v3": meta_old,
            "evidence": unresolved_evidence + verified_evidence,
        }},
        {"role": "user", "content": "Mỗi từ lấy 1 câu"},
        {"role": "assistant", "meta": {
            "intent": "GET_ENGLISH_SENTENCES",
            "qa_context_v3": meta_old,
            "evidence": [],
        }},
    ]
    restored = restore_chat_context(messages)
    assert len(restored.lexical_batch) == 4
    assert restored.lexical_pending_spelling == [{
        "word": "baskte", "suggested_word": "basket",
        "graph": GRAPH, "block": BLOCK,
    }]
    # A newer verified word set must not inherit the old typo suggestion.
    newer = ConversationContext(lexical_batch=[word("different", 10)])
    messages.append({
        "role": "assistant",
        "meta": {
            "intent": "GET_VOCAB",
            "qa_context_v3": context_to_metadata(newer),
            "evidence": [{"raw": newer.lexical_batch[0]}],
        },
    })
    updated = restore_chat_context(messages)
    assert updated.lexical_pending_spelling == []
