"""VI/EN/code-switching NLU regression; intent -> NER -> evidence route.

Tests use many unseen headwords so improvements are syntactic and generic,
not a per-word fix. No production Fuseki or OCR/WordSense data changes.
"""
from __future__ import annotations

import pytest

from src.question_answering.entity_linker import (
    detect_requested_count, detect_scope, link_entities,
)
from src.question_answering.intent_classifier import classify_intent
from src.question_answering.question_understanding_v3 import analyze_question


@pytest.mark.parametrize("question,expected_intent,term,route", [
    ("What does school mean?", "GET_WORD_MEANING", "school", "source_glossary"),
    ("What does banana mean?", "GET_WORD_MEANING", "banana", "source_glossary"),
    ("What is school in Vietnamese?", "GET_WORD_MEANING", "school", "source_glossary"),
    ("Translate school into Vietnamese", "GET_WORD_MEANING", "school", "source_glossary"),
    ("Dịch school sang tiếng Việt", "GET_WORD_MEANING", "school", "source_glossary"),
    ("Từ book có nghĩa là gì?", "GET_WORD_MEANING", "book", "source_glossary"),
    ("Nghĩa của từ elephant?", "GET_WORD_MEANING", "elephant", "source_glossary"),
    ("Từ \"apple\" means what?", "GET_WORD_MEANING", "apple", "source_glossary"),
    ("Meaning of ruler?", "GET_WORD_MEANING", "ruler", "source_glossary"),
    ("Tell me the meaning of the word red", "GET_WORD_MEANING", "red", "source_glossary"),
    ("What is the IPA of dog?", "GET_WORD_PRONUNCIATION", "dog", "source_glossary"),
    ("What is the pronunciation of book?", "GET_WORD_PRONUNCIATION", "book", "source_glossary"),
    ("How do you pronounce elephant?", "GET_WORD_PRONUNCIATION", "elephant", "source_glossary"),
    ("How do I say school?", "GET_WORD_PRONUNCIATION", "school", "source_glossary"),
    ("How to pronounce animal?", "GET_WORD_PRONUNCIATION", "animal", "source_glossary"),
    ("What is the IPA of family?", "GET_WORD_PRONUNCIATION", "family", "source_glossary"),
    ("School phát âm là gì?", "GET_WORD_PRONUNCIATION", "school", "source_glossary"),
    ("Phiên âm của từ fish?", "GET_WORD_PRONUNCIATION", "fish", "source_glossary"),
    ("Give me 5 example sentences using school", "GET_WORD_USAGE", "school", "source_glossary"),
    ("Show me three example sentences containing school", "GET_WORD_USAGE", "school", "source_glossary"),
    ("Give me 5 sentences with dog", "GET_WORD_USAGE", "dog", "source_glossary"),
    ("Lấy 5 câu có sử dụng từ school", "GET_WORD_USAGE", "school", "source_glossary"),
    ("Show five sentences with book", "GET_WORD_USAGE", "book", "source_glossary"),
    ("Từ orange xuất hiện ở đâu?", "FIND_WORD_OCCURRENCES", "orange", "source_lexical_occurrences"),
    ("/red/ là phiên âm của từ nào?", "FIND_WORD_BY_IPA", "/red/", "source_reverse_glossary"),
    ("Which word has IPA /red/?", "FIND_WORD_BY_IPA", "/red/", "source_reverse_glossary"),
    ("What English word means trường học?", "FIND_WORD_BY_MEANING", "trường học", "source_reverse_glossary"),
    ("Which English word is the translation of trường học?", "FIND_WORD_BY_MEANING", "trường học", "source_reverse_glossary"),
    ("What is the English of trường học?", "FIND_WORD_BY_MEANING", "trường học", "source_reverse_glossary"),
    ("How do you say trường học in English?", "FIND_WORD_BY_MEANING", "trường học", "source_reverse_glossary"),
    ("What is the meaning of trường học?", "FIND_WORD_BY_MEANING", "trường học", "source_reverse_glossary"),
    ("Trường học tiếng Anh là gì?", "FIND_WORD_BY_MEANING", "trường học", "source_reverse_glossary"),
    ("Từ school phiên âm /sku:l/ đúng không?", "VERIFY_WORD_IPA", "school", "source_reverse_glossary"),
    ("Từ means có nghĩa là gì?", "GET_WORD_MEANING", "means", "source_glossary"),
])
def test_equivalent_vietnamese_english_lexical_questions(
    question, expected_intent, term, route,
):
    a=analyze_question(question)
    assert a.issue is None, (question,a.issue)
    assert a.intent.intent == expected_intent, question
    assert a.route == route
    assert a.lexical is not None and a.lexical.term.casefold() == term.casefold()
    assert classify_intent(question).intent == expected_intent


@pytest.mark.parametrize("question,intent,grades,volumes,units,lessons,pages,count", [
    ("List 5 words from Grade 5 Volume 1", "GET_VOCAB", [5],[1],[],[],[],5),
    ("Give me five words grade five vol one", "GET_VOCAB", [5],[1],[],[],[],5),
    ("Give me fifteen words from Grade 5 Volume 1", "GET_VOCAB", [5],[1],[],[],[],15),
    ("Lấy 5 vocabulary words grade 5 volume 1", "GET_VOCAB", [5],[1],[],[],[],5),
    ("5 từ vựng from Grade 5 Volume 1", "GET_VOCAB", [5],[1],[],[],[],5),
    ("Liệt kê năm từ vựng lớp 3 tập 1", "GET_VOCAB", [3],[1],[],[],[],5),
    ("List grammar rules in Unit two Grade four Volume one", "GET_GRAMMAR", [4],[1],[2],[],[],None),
    ("Show 5 grammar patterns in Unit 3 Grade 4 Vol 1", "GET_GRAMMAR", [4],[1],[3],[],[],5),
    ("Lấy 5 grammar rules unit 2 grade 4", "GET_GRAMMAR", [4],[],[2],[],[],5),
    ("Lấy năm mẫu câu Unit two lớp four", "GET_SENTENCE", [4],[],[2],[],[],5),
    ("What are the exercises on page 20 grade 4 vol 1?", "GET_EXERCISE", [4],[1],[],[],[20],None),
    ("Show 3 exercises from page twenty grade four vol one", "GET_EXERCISE", [4],[1],[],[],[20],3),
    ("Cho 5 bài tập page twenty grade four volume one", "GET_EXERCISE", [4],[1],[],[],[20],5),
    ("What is on page 74 grade 3 volume 1?", "GET_PAGE_CONTENT", [3],[1],[],[],[74],None),
    ("What is on page twenty of grade four?", "GET_PAGE_CONTENT", [4],[],[],[],[20],None),
    ("Nội dung trang one hundred twenty của lớp three", "GET_PAGE_CONTENT", [3],[],[],[],[120],None),
    ("Show 3 example sentences from page 44 containing school", "GET_WORD_USAGE", [],[],[],[],[44],3),
    ("Give me three example sentences using school", "GET_WORD_USAGE", [],[],[],[],[],3),
    ("What do we learn in Unit 2 of Grade 4?", "GET_UNIT_INFO", [4],[],[2],[],[],None),
    ("What is in Unit two of Grade five?", "GET_UNIT_INFO", [5],[],[2],[],[],None),
    ("Tell me about lesson 2 in unit 3 grade 4 volume 1", "GET_LESSON_CONTENT", [4],[1],[3],[2],[],None),
    ("List all units in grade 3", "LIST_UNITS", [3],[],[],[],[],None),
    ("How many vocabulary words in Grade 3?", "COUNT", [3],[],[],[],[],None),
])
def test_language_independent_intent_and_ner_slots(
    question,intent,grades,volumes,units,lessons,pages,count,
):
    a=analyze_question(question)
    assert a.issue is None,(question,a.issue)
    assert a.intent.intent==intent,question
    assert a.entities.grades==grades,(question,a.entities.grades)
    assert a.entities.volumes==volumes,(question,a.entities.volumes)
    assert a.entities.units==units,(question,a.entities.units)
    assert a.entities.lessons==lessons,(question,a.entities.lessons)
    assert a.entities.pages==pages,(question,a.entities.pages)
    assert a.entities.requested_count==count,(question,a.entities.requested_count)


@pytest.mark.parametrize("question,expected_intent,term", [
    ("What does it mean?", "GET_WORD_MEANING","ruler"),
    ("What does this mean?", "GET_WORD_MEANING","ruler"),
    ("Translate it into Vietnamese", "GET_WORD_MEANING","ruler"),
    ("Phát âm of this word?", "GET_WORD_PRONUNCIATION","ruler"),
    ("What is its pronunciation?", "GET_WORD_PRONUNCIATION","ruler"),
    ("How do I say it?", "GET_WORD_PRONUNCIATION","ruler"),
    ("Say it", "GET_WORD_PRONUNCIATION","ruler"),
    ("Cho ví dụ với từ đó", "GET_WORD_USAGE","ruler"),
    ("Give me examples with it", "GET_WORD_USAGE","ruler"),
    ("Lấy 5 câu sử dụng từ này", "GET_WORD_USAGE","ruler"),
])
def test_bilingual_followup_uses_only_verified_prior_headword(question,expected_intent,term):
    a=analyze_question(question,previous_lexical_term=term)
    assert a.issue is None,(question,a.issue)
    assert a.intent.intent == expected_intent
    assert a.lexical and a.lexical.term == term and a.contextual
    b=analyze_question(question)
    assert b.issue == "lexical_referent_missing"


@pytest.mark.parametrize("question,issue",[
    ("List five vocabulary words in grade thirteen", "grade_out_of_scope"),
    ("Lấy 5 từ vựng lớp thirteen", "grade_out_of_scope"),
    ("Show 5 words from volume three", "volume_out_of_scope"),
    ("Từ vựng tập four", "volume_out_of_scope"),
    ("Which English word means school?", "reverse_gloss_language_ambiguous"),
    ("What does that mean in English?", "lexical_referent_missing"),
])
def test_unsupported_scope_or_ambiguous_language_does_not_fall_back(question,issue):
    a=analyze_question(question)
    assert a.issue == issue,(question,a.issue)
    assert a.route == "clarification"


def test_english_definition_without_verified_english_definition_does_not_claim_vi_gloss():
    a=analyze_question("What does that mean in English?",previous_lexical_term="school")
    assert a.issue=="english_definition_not_source_backed"
    assert a.route=="clarification"


@pytest.mark.parametrize("word",["ruler","elephant","orange","computer","pencil"])
def test_target_word_can_change_without_changing_english_intent(word):
    meaning=analyze_question(f"What does {word} mean?")
    pronounce=analyze_question(f"What is the IPA of {word}?")
    assert meaning.lexical and meaning.lexical.term == word
    assert meaning.intent.intent=="GET_WORD_MEANING"
    assert pronounce.lexical and pronounce.lexical.term == word
    assert pronounce.intent.intent=="GET_WORD_PRONUNCIATION"


def test_count_and_spoken_scope_are_independent():
    a=analyze_question("List fifteen words Grade five Volume one")
    assert a.entities.requested_count == 15
    assert a.entities.grades == [5]
    assert a.entities.volumes == [1]
    b=analyze_question("What is on page twenty-one of grade four?")
    assert b.entities.pages == [21]
    assert b.entities.grades == [4]
    assert b.entities.requested_count is None



def test_supported_grades_six_through_twelve_not_falsely_rejected():
    from src.question_answering.question_understanding_v3 import analyze_question
    for grade in (6, 7, 8, 9, 10, 11, 12):
        question=f"Lấy 5 từ vựng lớp {grade}"
        assert analyze_question(question).issue != "grade_out_of_scope", question
