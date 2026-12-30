from src.question_answering.lexical_intent_v3 import parse_lexical_question
from src.question_answering.source_glossary_v3 import normalize_headword
def test_smart_apostrophe_is_inside_headword_not_word_boundary():
    question='Từ "bachelor’s degree" trong Unit 7 lớp 11 nghĩa là gì?'
    obj=parse_lexical_question(question)
    assert obj and obj.term=="bachelor's degree",obj
def test_ascii_and_smart_apostrophe_are_same_source_key():
    assert normalize_headword("bachelor’s degree")==normalize_headword("bachelor's degree")
def test_regular_nonpossessive_headword_unchanged():
    assert normalize_headword("washing machine")=="washing machine"
