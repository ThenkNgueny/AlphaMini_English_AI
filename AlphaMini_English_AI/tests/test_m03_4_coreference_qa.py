"""M03.4 — coreference in the QA layer: an unresolved pronoun is flagged.

Vấn đề
------
M03.4 giải quyết tham chiếu ở tầng mapping, nhưng câu trả lời mà người
dùng đọc là ở tầng QA.  Khi bằng chứng chứa một câu có đại từ mà không
giải quyết được ("It is brown." — "It" không có tiền tố trong bản ghi),
câu trả lời **trích nguyên văn** câu đó và người đọc không có cách biết
"it" chỉ cái gì.

M09.3 (faithfulness) nói: không được đưa ra nội dung mà hệ thống không
thể bảo chứng.  Vậy nên verifier phải báo đại từ chưa xác định — và đó
là trạng thái **trung thực**, không phải lỗi của câu trả lời.

Không test nào hard-code nội dung sách thật: fixture là tổng quát.
"""

from __future__ import annotations

from src.question_answering.verification import verify_answer


def _row(label: str, *, page: str = "12", kind: str = "SentencePattern") -> dict:
    return {"label": label, "pageNum": page, "kind": kind, "pdf": "book.pdf"}


# ---------------------------------------------------------------------------
# A pronoun with no antecedent in the same block
# ---------------------------------------------------------------------------


def test_a_pronoun_without_an_antecedent_is_flagged():
    """"It" has no antecedent in the record — the answer cannot vouch for it."""
    result = verify_answer(
        question="What is on page 12?",
        wanted_content_types=["sentence"],
        rows=[_row("It is brown.")],
        answer_text="- It is brown.",
    )

    assert "unresolved_pronoun" in result.issue_codes
    assert result.faithful is False


def test_a_resolved_pronoun_is_not_flagged():
    """The antecedent is in the same record — the reference is clear."""
    result = verify_answer(
        question="What is on page 12?",
        wanted_content_types=["sentence"],
        rows=[_row("I have a school bag. It is brown.")],
        answer_text="- I have a school bag. It is brown.",
    )

    assert "unresolved_pronoun" not in result.issue_codes


def test_a_record_without_a_pronoun_is_not_flagged():
    """Nothing to resolve — nothing to report."""
    result = verify_answer(
        question="What is on page 12?",
        wanted_content_types=["sentence"],
        rows=[_row("My schoolbag is blue.")],
        answer_text="- My schoolbag is blue.",
    )

    assert "unresolved_pronoun" not in result.issue_codes


# ---------------------------------------------------------------------------
# A person pronoun whose gender the source does not state
# ---------------------------------------------------------------------------


def test_a_person_pronoun_with_an_unknown_gender_is_flagged():
    """The source never says whether the name is male or female."""
    result = verify_answer(
        question="What is on page 12?",
        wanted_content_types=["sentence"],
        rows=[_row("This is Ben. He has a pencil.")],
        answer_text="- This is Ben. He has a pencil.",
    )

    assert "unresolved_pronoun" in result.issue_codes


def test_the_issue_names_the_pronoun():
    """The warning says which pronoun could not be resolved."""
    result = verify_answer(
        question="What is on page 12?",
        wanted_content_types=["sentence"],
        rows=[_row("This is Ben. He has a pencil.")],
        answer_text="- This is Ben. He has a pencil.",
    )

    issues = " ".join(result.issues)
    assert "he" in issues


# ---------------------------------------------------------------------------
# No evidence => no pronoun report
# ---------------------------------------------------------------------------


def test_no_rows_means_no_pronoun_issue():
    """Without evidence there is nothing to inspect."""
    result = verify_answer(
        question="What is on page 12?",
        wanted_content_types=["sentence"],
        rows=[],
        answer_text="KB chưa có dữ liệu.",
    )

    assert "unresolved_pronoun" not in result.issue_codes
