"""QA verifier must protect source truth while preserving literal exercises."""
from src.question_answering.verification import verify_answer,_claims,_count_claims


def _v(question,printed,rows=None):
    return verify_answer(question=question,rows=rows or [
        {"label":printed,"pageNum":"25","kind":"SourceBlock"}
    ],answer_text="Trang 25 — Global Success\n- "+printed)


def test_incomplete_letter_worksheet_is_quoted_without_losing_blanks():
    for word in ("_uiz","___illage","__eddy bear","___, please!"):
        result=_v("What is on page 25 in grade 2?",word)
        assert result.faithful,(word,result.issues)
        assert _claims("- "+word)==[word]


def test_writing_length_is_quotation_not_claiming_total_items():
    source="(40 words)"
    result=_v("What is on page 25 in grade 5 volume 2?",source)
    assert result.faithful,result.issues


def test_ocr_running_header_without_space_is_printed_page_not_count():
    for printed in ("44Unit 6 - Our school facilities",
                    "56Unit 18 - Playing and doing"):
        assert _count_claims("- "+printed)==[]
        assert _v("What is on page 25 in grade 4?",printed).faithful


def test_unquoted_fake_item_is_still_rejected():
    result=verify_answer(
        question="What is on page 25 in grade 2?",
        rows=[{"label":"_uiz","pageNum":"25","kind":"SourceBlock"}],
        answer_text="Trang 25 — Global Success\n- _uiz\n- giraffe",
    )
    assert not result.faithful
    assert "unsupported_claim" in result.issue_codes


def test_false_numeric_assertion_still_rejected_when_book_has_writing_prompt():
    result=verify_answer(
        question="What is on page 25 in grade 5 volume 2?",
        rows=[
            {"label":"(40 words)","pageNum":"25","kind":"SourceBlock"},
            {"label":"Write about your healthy habits.","pageNum":"25","kind":"SourceBlock"},
        ],
        answer_text=(
            "Trang 25 — Global Success\n- (40 words)\n"
            "- Write about your healthy habits.\n"
            "- There are 999 words on this page"
        ),
    )
    assert not result.faithful
    assert "unsupported_count" in result.issue_codes


def test_apostrophe_ocr_equivalent_is_not_fake_fact():
    result=verify_answer(
        question="What is on page 25 in grade 3?",
        rows=[{"label":"I’m","pageNum":"25","kind":"SourceBlock"}],
        answer_text="Trang 25 — Global Success\n- I'm",
    )
    assert result.faithful,result.issues
