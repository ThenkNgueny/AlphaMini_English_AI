"""Textbook footer is not a fabricated count of Units."""
from src.question_answering.verification import _count_claims,verify_answer


def test_printed_page_and_unit_number_not_read_as_count_claim():
    assert _count_claims("  - 34 Unit 15 - Our health")==[]
    assert _count_claims("34 Unit 15: Our health")==[]


def test_true_unsupported_counts_are_still_extracted():
    assert _count_claims("There are 34 Units in this book.")==[34]
    assert _count_claims("Trang 35 có 14 từ mới.")==[14]


def test_source_footer_in_page_quotation_stays_faithful():
    text="34 Unit 15 - Our health"
    result=verify_answer(
        question="What is on page 35 in grade 5 volume 2?",
        rows=[{"label":text,"pageNum":"35","kind":"SourceBlock"}],
        answer_text="Trang 35 — Global Success Grade 5 Volume 2\n- "+text,
    )
    assert result.faithful,result.issues
    assert "unsupported_count" not in result.issue_codes
