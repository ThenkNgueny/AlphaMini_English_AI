"""Page transcription should not mistake quoted textbook pronouns for hallucination."""
from src.question_answering.verification import verify_answer


def test_page_question_quote_it_is_source_faithful():
    text="What number is it?"
    result=verify_answer(
        question="What is on page 65 in grade 2?",
        rows=[{"label":text,"pageNum":"65","kind":"SentencePattern"}],
        answer_text="Trang 65 - Global Success 2\n- "+text,
    )
    assert result.faithful, result.issues
    assert "unresolved_pronoun" not in result.issue_codes


def test_referent_question_still_requires_evidence_for_it():
    text="What number is it?"
    result=verify_answer(
        question="Why is it that number?",
        rows=[{"label":text,"pageNum":"65","kind":"SentencePattern"}],
        answer_text="- "+text,
    )
    assert not result.faithful
    assert "unresolved_pronoun" in result.issue_codes


def test_dialogue_on_page_quotes_source_pronouns_without_false_unfaithful():
    raw="B: Yes, I did. I swam with them."
    result=verify_answer(
        question="Trang 8 của sách Tiếng Anh lớp 5 tập 2 có những đoạn hội thoại nào?",
        rows=[{"label":raw,"pageNum":"8","kind":"Dialogue"}],
        answer_text="Trang 8 — Global Success Grade 5 Volume 2\\nHội thoại:\\n- "+raw,
    )
    assert result.faithful, result.issue_codes
    assert "unresolved_pronoun" not in result.issue_codes

