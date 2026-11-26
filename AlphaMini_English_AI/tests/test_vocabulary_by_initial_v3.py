"""Letter-constrained, source-verified Global Success vocabulary QA.

Select headwords dynamically from source glossary rows, never maintain a
handwritten G/A/... answer list. Follow-up meaning/IPA must retain the exact
five words and a "từ khác" follow-up must keep the initial-letter constraint.
"""
from __future__ import annotations

import pytest

from src.question_answering.service import ConversationContext
from src.question_answering.source_glossary_v3 import GlossaryRow
from src.question_answering.vocabulary_sequence_v3 import (
    VocabRequest, _choose_glossary_sample, parse_vocabulary_request,
    answer_vocabulary_sequence,
)
from src.web.chat_context_v3 import context_to_metadata, restore_chat_context

GRAPH = "urn:alphamini:kb-v3:source:" + "a" * 64
BLOCK = "daaaaaaaa-p0074-b0001"


@pytest.mark.parametrize("question,letter,count,grade,volume", [
    ('lấy 5 từ bắt đầu bằng chữu "G"', "g", 5, None, None),
    ('lấy 5 từ bắt đầu bằng chữ "G"', "g", 5, None, None),
    ('LẤY 5 TỪ BẮT ĐẦU BẰNG CHỮ g', "g", 5, None, None),
    ('lấy 5 từ bắt đầu bằng chữ cái G', "g", 5, None, None),
    ('Cho 5 từ vựng bắt đầu với chữ "G"', "g", 5, None, None),
    ('Liệt kê các từ bắt đầu bằng A', "a", 10, None, None),
    ('5 words starting with G', "g", 5, None, None),
    ('Give 5 words beginning with G', "g", 5, None, None),
    ('Lấy 5 từ bắt đầu bằng chữ G lớp 5 tập 1', "g", 5, 5, 1),
    ('Lấy 5 từ bắt đầu bằng G thuộc lớp 3 tập 2', "g", 5, 3, 2),
    ('Liệt kê 3 từ bắt đầu bằng chữ "B"', "b", 3, None, None),
    ('Lấy 25 từ bắt đầu bằng "M"', "m", 25, None, None),
])
def test_parse_letter_constraint(question, letter, count, grade, volume):
    request = parse_vocabulary_request(question, ConversationContext())
    assert request is not None
    assert request.mode == "sample"
    assert request.initial == letter
    assert request.count == count
    assert (request.grade, request.volume) == (grade, volume)


def _glossary(word: str, grade: int, volume: int, index: int):
    return GlossaryRow(
        word=word,
        ipa_ocr="/source/",
        meaning_ocr="nghĩa nguồn",
        unit_text=None,
        grade=grade,
        volume=volume,
        page=74,
        source_sha256="a" * 64,
        parts=(("headword", f"daaaaaaaa-p0074-b{index:04d}", word),
               ("pronunciation", f"daaaaaaaa-p0074-b{index+500:04d}", "/source/"),
               ("meaning", f"daaaaaaaa-p0074-b{index+700:04d}", "nghĩa nguồn")),
        pdf="sach.pdf",
    )


def test_filtered_sampling_correct_count_distinct_words_and_source_books():
    # The selected words derive from the source rows; the test does not
    # provide a prewritten vocabulary answer for a particular initial.
    source_words = [
        ("garden", 1, 1), ("goat", 2, 1), ("game", 3, 1),
        ("gift", 4, 1), ("good", 5, 1), ("girl", 5, 2),
        ("guitar", 3, 2), ("green", 2, 1), ("gold", 4, 2),
        ("apple", 2, 1), ("dog", 3, 2), ("orange", 5, 1),
    ]
    glossary = [
        _glossary(word, grade, volume, idx + 1)
        for idx, (word, grade, volume) in enumerate(source_words)
    ]
    sources = [
        ("urn:alphamini:kb-v3:source:" + f"{idx:064x}", grade, vol)
        for idx, (grade, vol) in enumerate(sorted({
            (row.grade, row.volume) for row in glossary
        }), 1)
    ]
    request = VocabRequest("sample", 5, "entry", initial="g")
    selected = _choose_glossary_sample(glossary, sources, request, seen=set())
    assert len(selected) == 5
    assert len({row.word for row in selected}) == 5
    assert all(row.word.casefold().startswith("g") for row in selected)
    prior = {row.word.casefold() for row in selected}
    rotated = _choose_glossary_sample(glossary, sources, request, seen=prior)
    assert len(rotated) == 4
    assert not prior.intersection(row.word.casefold() for row in rotated)
    assert all(row.word.startswith("g") for row in rotated)


def test_followup_keeps_alphabet_filter_only_in_same_chat():
    ctx = ConversationContext(
        lexical_initial="g",
        lexical_batch=[
            {"word": "garden", "graph": GRAPH, "block": BLOCK,
             "pronunciation": "/source/", "meaning": "vườn"}
        ],
        lexical_seen=["garden"],
    )
    state = context_to_metadata(ctx)
    restored = restore_chat_context([
        {"role": "assistant", "meta": {"qa_context_v3": state,
                                         "intent": "GET_VOCAB"}}
    ])
    assert restored.lexical_initial == "g"
    request = parse_vocabulary_request("Từ khác", restored)
    assert request is not None
    assert (request.mode, request.initial, request.count) == ("next", "g", 1)
    pron = parse_vocabulary_request("Phiên âm của chúng", restored)
    assert pron is not None
    assert pron.mode == "previous"
    assert pron.count == 1
    assert pron.facet == "pronunciation"
    assert parse_vocabulary_request("Từ khác", ConversationContext()).initial is None


def test_untrusted_context_letter_cannot_be_replayed():
    ctx = restore_chat_context([{
        "role": "assistant",
        "meta": {"qa_context_v3": {
            "v": 1, "lexical_initial": "G;DROP ALL",
            "lexical_batch": [{"word": "garden", "graph": GRAPH, "block": BLOCK}],
        }},
    }])
    assert ctx.lexical_initial is None


@pytest.mark.parametrize("question", [
    "lấy 5 bài tập ở Unit 5", "Lấy 10 từ vựng",
    "garden có nghĩa là gì", "Từ khác",
])
def test_other_qa_does_not_fabricate_letter_constraint(question):
    request = parse_vocabulary_request(question, ConversationContext())
    assert request is None or request.initial is None


def test_requested_count_over_limit_reports_error_not_random_fallback():
    from types import SimpleNamespace
    q = 'Lấy 100 từ bắt đầu bằng chữ G'
    request = parse_vocabulary_request(q, ConversationContext())
    assert request is not None and request.count == 100
    result = answer_vocabulary_sequence(
        SimpleNamespace(context=ConversationContext()), q, request
    )
    assert result.error == "vocabulary_count_limit"
    assert not result.rows
