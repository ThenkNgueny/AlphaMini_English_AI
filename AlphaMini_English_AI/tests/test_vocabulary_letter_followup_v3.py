"""Follow-up letter switching keeps the user's verified vocabulary request.

Real-world failure: 'Lấy 10 từ vựng bắt đầu bằng chữ f' -> 'Chữ "a"'
-> 'bắt đầu bằng chữ b'. Only the letter changes; count and any explicit
book filters come from the prior session state. No fixed word-answer list.
"""
from __future__ import annotations

import pytest

from src.question_answering.service import ConversationContext
from src.question_answering.vocabulary_sequence_v3 import parse_vocabulary_request
from src.web.chat_context_v3 import context_to_metadata, restore_chat_context

GRAPH = "urn:alphamini:kb-v3:source:" + "a" * 64
SOURCE = "daaaaaaaaa-p0044-b0001"


def prior_vocab_context(*, count=10, batch_size=10, letter="f",
                        grade=None, volume=None):
    batch = [{
        "word": f"flower{chr(96+i)}" if i else "flower",
        "label": f"flower{chr(96+i)}" if i else "flower",
        "graph": GRAPH,
        "block": f"daaaaaaaaa-p0044-b{i+1:04d}",
        "grade": str(grade or 5),
        "volume": str(volume or 1),
        "page": "44",
    } for i in range(batch_size)]
    return ConversationContext(
        lexical_batch=batch,
        lexical_initial=letter,
        lexical_count=count,
        lexical_filter_grade=grade,
        lexical_filter_volume=volume,
    )


@pytest.mark.parametrize(("question", "letter"), [
    ('Chữ "a"', "a"),
    ("chữ A", "a"),
    ("chữu A", "a"),
    ("Chữ cái 'a'?", "a"),
    ("bắt đầu bằng chữ b", "b"),
    ("bắt đầu bằng chữ B?", "b"),
    ("Bắt đầu với chữ c", "c"),
    ("còn chữ d thì sao?", "d"),
    ("đổi sang chữ e", "e"),
    ("chuyển sang chữ G", "g"),
    ("letter M", "m"),
])
def test_short_utterance_switches_initial_but_keeps_previous_count(question, letter):
    request = parse_vocabulary_request(question, prior_vocab_context())
    assert request is not None
    assert (request.mode, request.count, request.facet, request.initial) == (
        "sample", 10, "entry", letter)


def test_partial_previous_batch_does_not_reduce_requested_count():
    ctx = prior_vocab_context(count=10, batch_size=4)
    for question in ("chữ a", "bắt đầu bằng chữ b", "Từ khác"):
        request = parse_vocabulary_request(question, ctx)
        assert request is not None and request.count == 10


def test_short_switch_keeps_earlier_book_filters():
    ctx = prior_vocab_context(count=7, batch_size=7,
                              grade=5, volume=2)
    for question in ("chữ a", "bắt đầu bằng chữ b", "Từ khác"):
        request = parse_vocabulary_request(question, ctx)
        assert request is not None
        assert (request.count, request.grade, request.volume) == (7, 5, 2)


def test_session_metadata_restored_across_clarification():
    ctx = prior_vocab_context(count=10, letter="f")
    messages = [
        {"role": "assistant", "meta": {
            "intent": "GET_VOCAB",
            "qa_context_v3": context_to_metadata(ctx),
        }},
        {"role": "user", "content": "Chữ a"},
        {"role": "assistant", "meta": {
            "intent": "CLARIFICATION_NEEDED",
            "qa_context_v3": context_to_metadata(ctx),
        }},
    ]
    restored = restore_chat_context(messages)
    assert restored.lexical_initial == "f"
    assert restored.lexical_count == 10
    request = parse_vocabulary_request('bắt đầu bằng chữ "b"', restored)
    assert request is not None and request.initial == "b" and request.count == 10


def test_legacy_metadata_count_uses_verified_batch_length():
    ctx = prior_vocab_context(count=None, batch_size=5)
    recovered = restore_chat_context([
        {"role": "assistant", "meta": {"qa_context_v3": context_to_metadata(ctx)}}
    ])
    request = parse_vocabulary_request('chữ a', recovered)
    assert request is not None and request.count == 5


@pytest.mark.parametrize("invalid_count", [-1, 0, 41, 100, True, "10"])
def test_untrusted_count_is_rejected(invalid_count):
    ctx = prior_vocab_context()
    state = context_to_metadata(ctx)
    state["lexical_count"] = invalid_count
    restored = restore_chat_context([{
        "role": "assistant", "meta": {"qa_context_v3": state}
    }])
    assert restored.lexical_count is None
    assert parse_vocabulary_request("chữ a", restored).count == 10


@pytest.mark.parametrize("question", [
    'Chữ "a"', "bắt đầu bằng chữ b", "Còn chữ G thì sao?",
    "letter P",
])
def test_without_verified_batch_no_implicit_new_vocabulary_request(question):
    assert parse_vocabulary_request(question, ConversationContext()) is None


def test_newer_single_headword_blocks_stale_batch_reference():
    ctx = prior_vocab_context()
    ctx.lexical_term = "garden"
    assert parse_vocabulary_request("chữ a", ctx) is None
    assert parse_vocabulary_request("bắt đầu bằng chữ b", ctx) is None


@pytest.mark.parametrize("question", [
    "Unit 5 có bao nhiêu bài?", "Bài tập trang 44",
    "garden có nghĩa là gì", "Phát âm của flower",
    "Liệt kê 10 từ vựng", "Từ nào có chữ b ở giữa?",
])
def test_unrelated_requests_are_not_letter_switches(question):
    ctx = prior_vocab_context()
    result = parse_vocabulary_request(question, ctx)
    assert result is None or result.initial is None


def test_clear_drops_all_letter_selection_state():
    ctx = prior_vocab_context(count=10, grade=5, volume=2)
    ctx.clear()
    assert ctx.lexical_batch == []
    assert ctx.lexical_initial is None
    assert ctx.lexical_count is None
    assert ctx.lexical_filter_grade is None
    assert ctx.lexical_filter_volume is None
