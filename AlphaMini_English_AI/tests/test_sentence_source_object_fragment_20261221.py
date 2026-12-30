"""Do not teach cropped exercise tails as standalone source sentences."""
import pytest
from src.question_answering.source_sentence_quality_v3 import is_complete_english_sentence

@pytest.mark.parametrize("s",["I like best.","She likes the most.","We preferred least.","They loved the best."])
def test_missing_object_of_preference(s):
    assert not is_complete_english_sentence(s)

@pytest.mark.parametrize("s",["I like this picture best.","Which picture do you like best?","We preferred the red one.","She likes reading the most."])
def test_actual_object_or_question_phrase(s):
    assert is_complete_english_sentence(s)
