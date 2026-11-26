"""Systemic NLU regression: intent -> NER slots -> query-route -> safe fallback.

Not a per-word dictionary fixture. Uses many unseen term strings and both
Vietnamese/English paraphrases. No RDF or PDF writes.
"""
from __future__ import annotations

import pytest

from src.question_answering.question_understanding_v3 import analyze_question
from src.question_answering.intent_classifier import classify_intent
from src.question_answering.lexical_intent_v3 import parse_lexical_question
from src.question_answering.entity_linker import detect_requested_count


@pytest.mark.parametrize("question,intent,term", [
    ('Từ " Six " Có nghĩa và cách đọc là gì?', "GET_WORD_ENTRY","six"),
    ('Từ “ Elephant ” có nghĩa và cách đọc là gì?', "GET_WORD_ENTRY","elephant"),
    ('Từ vựng book là gì?', "GET_WORD_MEANING","book"),
    ('Từ mới classroom có nghĩa gì?', "GET_WORD_MEANING","classroom"),
    ('Nghĩa của từ school là gì?', "GET_WORD_MEANING","school"),
    ('Dịch từ animal sang tiếng Việt', "GET_WORD_MEANING","animal"),
    ('What does apple mean?', "GET_WORD_MEANING","apple"),
    ('What does the word banana mean?', "GET_WORD_MEANING","banana"),
    ('How do you pronounce fish?', "GET_WORD_PRONUNCIATION","fish"),
    ('Từ vựng football đọc như nào?', "GET_WORD_PRONUNCIATION","football"),
    ('Đọc từ elephant thế nào?', "GET_WORD_PRONUNCIATION","elephant"),
    ('Phiên âm của từ computer là gì?', "GET_WORD_PRONUNCIATION","computer"),
    ('Cách phát âm từ cat?', "GET_WORD_PRONUNCIATION","cat"),
    ('word apple pronunciation?', "GET_WORD_PRONUNCIATION","apple"),
    ('Từ book dùng trong câu nào?', "GET_WORD_USAGE","book"),
    ('Từ school xuất hiện ở những trang nào?', "FIND_WORD_OCCURRENCES","school"),
    ('Từ "orange" có cùng một nghĩa ở các lớp không?', "COMPARE_WORD_SENSE","orange"),
])
def test_generic_lexical_ner_across_vocabulary(question,intent,term):
    result=analyze_question(question)
    assert result.issue is None, question
    assert result.lexical is not None, question
    assert result.intent.intent==intent, question
    assert (result.lexical.intent,result.lexical.term)==(intent,term)
    assert result.route in ("source_glossary","source_lexical_occurrences")
    assert classify_intent(question).intent==intent


@pytest.mark.parametrize("question,intent,route", [
    ("Lấy 5 từ vựng?", "GET_VOCAB","source_typed_listing"),
    ("Cho tôi ba từ vựng lớp 3", "GET_VOCAB","source_typed_listing"),
    ("Give me five vocabulary words from grade 3", "GET_VOCAB","source_typed_listing"),
    ("Liệt kê từ vựng lớp 3", "GET_VOCAB","source_typed_listing"),
    ("Từ vựng em học ở lớp 3 là gì?", "GET_VOCAB","source_typed_listing"),
    ("Cho tôi 10 mẫu câu Unit 3 lớp 4", "GET_SENTENCE","source_typed_listing"),
    ("Câu ví dụ lớp 4 tập 1 Unit 3", "GET_SENTENCE","source_typed_listing"),
    ("Cấu trúc câu Unit 3 lớp 4", "GET_GRAMMAR","source_typed_listing"),
    ("Cho 5 cấu trúc ngữ pháp", "GET_GRAMMAR","source_typed_listing"),
    ("Ngữ pháp Unit 1 lớp 4 tập 1", "GET_GRAMMAR","source_typed_listing"),
    ("Lấy 2 từ vựng trang 14 lớp 3 tập 1","GET_VOCAB","source_typed_listing"),
    ("Bài tập trang 20 lớp 4 tập 1","GET_EXERCISE","source_page_exercises"),
    ("Cho biết hoạt động trang 20 lớp 4 tập 1","GET_ACTIVITY","source_page_exercises"),
    ("Ngữ pháp trang 20 lớp 4 tập 1","GET_GRAMMAR","page_content"),
    ("Nội dung trang 68 sách tiếng Anh 3 tập 2","GET_PAGE_CONTENT","catalogue_or_page"),
    ("Unit 5 nói về gì?","GET_UNIT_INFO","catalogue_or_page"),
    ("Lớp 3 tập 1 Unit 2 Lesson 1 dạy gì?","GET_LESSON_CONTENT","catalogue_or_page"),
    ("Sách Global Success lớp 3 có bao nhiêu unit?","COUNT","source_unit_count"),
    ("Liệt kê các Unit lớp 3","LIST_UNITS","catalogue_or_page"),
])
def test_nonlexical_intents_route_consistently(question,intent,route):
    analysis=analyze_question(question)
    assert analysis.intent.intent==intent,question
    assert analysis.route==route,question
    assert not analysis.issue, (question,analysis.issue)
    assert analysis.lexical is None


@pytest.mark.parametrize("question,grades,volumes,units,lessons,pages,count",[
    ("Cho 3 từ vựng Unit 2 lớp 4 tập 1",[4],[1],[2],[],[],3),
    ("Cho tôi ba từ mới lớp 3 tập 2",[3],[2],[],[],[],3),
    ("Give me five vocabulary words from grade 3",[3],[],[],[],[],5),
    ("Cho 5 mẫu câu Unit 1 Lesson 2 lớp 3",[3],[],[1],[2],[],5),
    ("Ngữ pháp trang 20 sách tiếng Anh 4 tập 1",[4],[1],[],[],[20],None),
    ("Từ vựng trang 60 lớp 5",[5],[],[],[],[60],None),
    ("Lớp 5 có các Unit nào?",[5],[],[],[],[],None),
])
def test_ner_slots_preserve_scopes_and_counts(question,grades,volumes,units,lessons,pages,count):
    entities=analyze_question(question).entities
    assert entities.grades==grades,question
    assert entities.volumes==volumes,question
    assert entities.units==units,question
    assert entities.lessons==lessons,question
    assert entities.pages==pages,question
    assert entities.requested_count==count,question


@pytest.mark.parametrize("question,issue",[
    ("Từ book và cat khác nhau gì?","multiple_headwords"),
    ("Nghĩa và cách đọc của các từ book, cat?","multiple_headwords"),
    ('Từ "book" và "cat" có nghĩa là gì?',"multiple_headwords"),
    ("Lấy 5 từ vựng và 5 mẫu câu lớp 4","multiple_content_types"),
    ("Lấy 5 từ vựng lớp 13","grade_out_of_scope"),
    ("Cho tôi 5 bài tập","exercise_scope_missing"),
    ("Dự án lớp 4 có gì?","unrecognized_intent"),
])
def test_ambiguous_or_unsupported_requests_are_never_answered_as_other_question(question,issue):
    analysis=analyze_question(question)
    assert analysis.route=="clarification"
    assert analysis.issue==issue
    assert analysis.clarification and len(analysis.clarification)>40


@pytest.mark.parametrize("question",[
    "Từ vựng lớp 3 là gì?", "Từ vựng Unit 3 có những gì?",
    "Lấy 5 từ vựng?", "Từ vựng trang 20 lớp 4",
    "Liệt kê từ vựng lớp 3 tập 1",
    "Từ vựng em học ở lớp 3 là gì?",
])
def test_vocab_list_not_interpreted_as_single_word(question):
    assert parse_lexical_question(question) is None
    analysis=analyze_question(question)
    assert analysis.intent.intent=="GET_VOCAB"
    # Unbounded lists use SourceBlock listing; explicit page-only requests
    # keep the established page-content planner until a count is requested.
    assert analysis.route==("page_content" if analysis.entities.pages else "source_typed_listing")


def test_normalization_does_not_change_raw_user_text():
    original='  Từ “   Computer  ”   có   nghĩa và cách   đọc là gì ? '
    analysis=analyze_question(original)
    assert analysis.original==original
    assert analysis.normalized=='Từ " Computer " có nghĩa và cách đọc là gì ?'
    assert analysis.lexical and analysis.lexical.term=="computer"


def test_count_words_do_not_confuse_grade_with_quantity():
    assert detect_requested_count("Lấy năm mẫu câu Unit 1")==5
    assert detect_requested_count("Give me five vocabulary words")==5
    assert detect_requested_count("Lớp ba từ vựng")==None
    assert detect_requested_count("Tập 3 từ vựng")==None
