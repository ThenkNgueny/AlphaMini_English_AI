"""Regression: an output-length caveat must not change the primary Chat task.

A generic conditional ("Nếu sách không có đủ 10 câu...") mentions 'câu',
but it isn't a request for example sentences if the user asked for Unit
titles. Session context from a previous vocabulary batch may not override it.
"""
from types import SimpleNamespace

import pytest

from src.question_answering.intent_classifier import classify_intent
from src.question_answering.hybrid_router_v3 import assess_question
from src.question_answering.question_understanding_v3 import analyze_question
from src.question_answering.service import ConversationContext
from src.question_answering.source_sentence_batch_v3 import parse_sentence_request


def previous_vocabulary_context():
    ctx = ConversationContext()
    ctx.lexical_batch = [
        {"word": "painter",
         "graph": "urn:alphamini:kb-v3:source:" + "a" * 64,
         "block": "daaaaaaaa-p0012-b0001"},
        {"word": "skater",
         "graph": "urn:alphamini:kb-v3:source:" + "a" * 64,
         "block": "daaaaaaaa-p0013-b0002"},
    ]
    ctx.lexical_term = None
    ctx.lexical_grade = 5
    ctx.lexical_volume = 1
    return ctx


@pytest.mark.parametrize("question", [
    "Lấy cho tui tất cả unit của sách lớp 3. Nếu sách không có đủ 10 câu thì chỉ trả về số câu thực sự tìm được.",
    "Tìm tất cả tên unit của lớp 3. Nếu không đủ 10 câu thì chỉ trả số câu tìm được.",
    "Liệt kê toàn bộ các Unit lớp 3, nếu thiếu 10 câu thì chỉ lấy số câu có thực.",
    "List all the units in grade 3. If fewer than 10 sentences are found, return the actual count.",
    "Cho mình danh sách bài học lớp 3; nếu thiếu 10 câu thì cứ trả kết quả thật.",
])
def test_caveat_not_new_sentence_request(question):
    for ctx in (ConversationContext(), previous_vocabulary_context()):
        assert parse_sentence_request(question, ctx) is None
        nlu = analyze_question(question)
        assert nlu.intent.intent == "LIST_UNITS"
        assert nlu.entities.grades == [3]
        assert assess_question(question, ctx).inferred_intent == "catalogue_or_page"
        assert not assess_question(question, ctx).need_model


@pytest.mark.parametrize("question,count", [
    ("Lấy 10 câu tiếng Anh trong sách lớp 3. Nếu không đủ 10 câu thì trả số câu tìm được.", 10),
    ("Find 4 English sentences in grade 3. If fewer than 4 are available, return what you found.", 4),
    ("Mỗi từ lấy 1 câu có từ đó", 1),
])
def test_explicit_sentence_request_still_has_priority(question, count):
    ctx=previous_vocabulary_context()
    result = parse_sentence_request(question, ctx)
    assert result is not None
    if "Mỗi từ" not in question:
        assert result.count == count
    else:
        assert result.per_word == count
