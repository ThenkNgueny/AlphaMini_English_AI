"""Generic Vietnamese grammar for English-word meaning questions."""
import pytest
from src.question_answering.lexical_intent_v3 import parse_lexical_question

@pytest.mark.parametrize('term',['ball','bike','book','live','road','making-models'])
def test_vietnamese_language_qualifier_does_not_hide_target(term):
    q=f'Cho biết nghĩa của từ tiếng Anh {term}.'
    result=parse_lexical_question(q)
    assert result is not None and result.intent=='GET_WORD_MEANING'
    assert result.term==term

@pytest.mark.parametrize('question',['Cho biết nghĩa của từ tiếng Anh.', 'Cho biết nghĩa của từ.', 'Từ đó có nghĩa gì?'])
def test_prefix_without_a_real_english_headword_is_not_guessed(question):
    parsed=parse_lexical_question(question)
    assert parsed is None or parsed.term not in {'tiếng','anh','từ','đó'}
