from src.question_answering.source_unit_study_summary_v2 import parse_study_intent
import pytest

@pytest.mark.parametrize("query", ["Giải thích ngữ pháp Unit 7 lớp 6 tập 2", "Giải thích chi tiết ngữ pháp Unit 2 lớp 8", "Explain the grammar in Unit 2 Grade 8", "Tất cả ngữ pháp Unit 2 lớp 8, giải thích đầy đủ"])
def test_grammar_explanation_not_wordlist_or_reading(query):
    result=parse_study_intent(query)
    assert result and set(result.facets)=={"grammar"} and not result.requested_all

def test_full_unit_still_includes_all():
    result=parse_study_intent("Giải thích toàn bộ Unit 7 lớp 6, gồm ngữ pháp và từ vựng")
    assert result and result.requested_all


def test_overview_and_wordlist_preserves_independent_overview():
    result=parse_study_intent("Unit 3 Music lớp 10 dạy học về cái gì? Và có các từ vựng nào cần học")
    assert result and result.requested_all and "vocabulary" in result.facets
