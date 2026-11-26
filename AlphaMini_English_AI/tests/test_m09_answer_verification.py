"""M09 — kiểm tra tính đầy đủ và trung thực của câu trả lời.

Vấn đề
-------
Tầng QA (:mod:`src.question_answering`) **sinh** câu trả lời, nhưng
**không kiểm tra** câu trả lời đó.  M09 của đặc tả yêu cầu hai bước
độc lập trước khi trả lời:

* **M09.2 Answer Completeness** — đã trả lời đúng câu hỏi chưa? có bỏ
  sót thành phần quan trọng (điều kiện, quan hệ, số lượng, phủ định)
  không? có cần tổng hợp nhiều bản ghi không?
* **M09.3 Answer Faithfulness** — nội dung có khớp với nguồn không? có
  thêm thông tin không có căn cứ không? có đổi ý nghĩa câu gốc không?

Không có bước nào trong hai bước này tồn tại trong repo: grep toàn
bộ ``src/`` không tìm thấy module hay hàm nào kiểm tra *completeness*
hoặc *faithfulness* của một câu trả lời.  Vì vậy một câu trả lời sai
lệch (nhầm sách, bỏ sót phần bị hỏi, tự thêm thông tin) đi qua toàn
bộ pipeline mà không ai chặn được.

Thiết kế
--------
Module :mod:`src.question_answering.verification` nhận **câu hỏi**,
**các ràng buộc đã trích** (từ :mod:`entity_linker`), **các dòng bằng
chứng** (từ SPARQL) và **câu trả lời đã dựng** (từ
:mod:`answer_builder`), rồi trả về một :class:`AnswerVerification`
gồm:

* ``complete`` / ``incomplete`` — các thành phần bị hỏi mà câu trả lời
  chưa đáp;
* ``faithful`` / ``unfaithful`` — các lỗi trung thực đã phát hiện;
* ``coverage`` — tỉ lệ thành phần đã đáp;
* ``evidence_coverage`` — tỉ lệ dòng bằng chứng đã được dùng.

Bộ kiểm tra là **rule-based**, không dùng LLM, và **không hard-code**
tên sách / số trang / headword: kỳ vọng trong test được suy ra từ
fixture.
"""

from __future__ import annotations

import pytest

from src.question_answering.verification import (
    AnswerVerification,
    verify_answer,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _row(label: str, *, page: str = "12", kind: str = "VocabularyItem", **extra: str) -> dict[str, str]:
    row = {"label": label, "pageNum": page, "kind": kind, "pdf": "book.pdf"}
    row.update(extra)
    return row


# ---------------------------------------------------------------------------
# Completeness
# ---------------------------------------------------------------------------


def test_every_asked_content_type_must_be_answered():
    """The question asks for two kinds; only one is present."""
    result = verify_answer(
        question="Cho tôi biết từ vựng và hội thoại ở trang 12",
        wanted_content_types=["vocabulary", "dialogue"],
        rows=[_row("apple")],
        answer_text="**Từ vựng**:\n  - apple",
    )

    assert isinstance(result, AnswerVerification)
    assert not result.complete
    assert "dialogue" in result.missing_aspects


def test_an_answer_that_covers_every_asked_aspect_is_complete():
    result = verify_answer(
        question="Cho tôi biết từ vựng và hội thoại ở trang 12",
        wanted_content_types=["vocabulary", "dialogue"],
        rows=[
            _row("apple"),
            _row("A: What's your hobby?", kind="Dialogue"),
        ],
        answer_text=(
            "**Từ vựng**:\n  - apple\n\n"
            "**Hội thoại**:\n  - A: What's your hobby?"
        ),
    )

    assert result.complete
    assert result.missing_aspects == []
    assert result.coverage == 1.0


def test_an_empty_retrieval_is_not_complete_but_is_honest():
    """No rows at all: the answer says so — that is faithful, not complete."""
    result = verify_answer(
        question="Từ vựng trang 99 là gì?",
        wanted_content_types=["vocabulary"],
        rows=[],
        answer_text="Trang 99: KB chưa có dữ liệu từ vựng cho phạm vi này.",
    )

    assert not result.complete
    assert "vocabulary" in result.missing_aspects
    # The answer *states* the absence — it does not invent content.
    assert result.faithful


def test_a_missing_scope_makes_the_answer_incomplete():
    """The rows come from a different page than the one asked for."""
    result = verify_answer(
        question="Nội dung trang 12 là gì?",
        wanted_content_types=[],
        rows=[_row("apple", page="40")],
        answer_text="**Từ vựng**:\n  - apple",
        asked_pages=[12],
        evidence_pages=["40"],
    )

    assert not result.complete
    assert "scope_mismatch" in result.issue_codes


# ---------------------------------------------------------------------------
# Faithfulness
# ---------------------------------------------------------------------------


def test_a_claim_absent_from_the_evidence_is_unfaithful():
    """The answer states something the retrieved rows do not contain."""
    result = verify_answer(
        question="Từ vựng trang 12 là gì?",
        wanted_content_types=["vocabulary"],
        rows=[_row("apple")],
        answer_text="**Từ vựng**:\n  - apple\n  - pineapple",
    )

    assert not result.faithful
    assert any("pineapple" in issue for issue in result.issues)


def test_a_claim_that_is_in_the_evidence_is_faithful():
    result = verify_answer(
        question="Từ vựng trang 12 là gì?",
        wanted_content_types=["vocabulary"],
        rows=[_row("apple"), _row("banana")],
        answer_text="**Từ vựng**:\n  - apple\n  - banana",
    )

    assert result.faithful
    assert result.issues == []


def test_the_answer_must_not_claim_a_number_the_evidence_does_not_support():
    """``12 từ`` when the rows hold 2 — the count is fabricated."""
    result = verify_answer(
        question="Có bao nhiêu từ vựng ở trang 12?",
        wanted_content_types=["vocabulary"],
        rows=[_row("apple"), _row("banana")],
        answer_text="Trang 12 có 12 từ vựng.",
    )

    assert not result.faithful
    assert any("12" in issue for issue in result.issues)


def test_a_correct_count_is_faithful():
    result = verify_answer(
        question="Có bao nhiêu từ vựng ở trang 12?",
        wanted_content_types=["vocabulary"],
        rows=[_row("apple"), _row("banana")],
        answer_text="Trang 12 có 2 từ vựng.",
    )

    assert result.faithful


def test_the_size_of_one_section_is_not_a_fabricated_count():
    """The heading says "**Từ vựng** (27 mục)" — that counts the rows of
    that one section, not every retrieved row."""
    rows = [
        _row(f"word{i}", kind="VocabularyItem") for i in range(27)
    ] + [_row("A: Hello.", kind="Dialogue")]

    result = verify_answer(
        question="Unit 5 nội dung gì?",
        wanted_content_types=[],
        rows=rows,
        answer_text=(
            "Unit 5\n\n"
            "**Từ vựng** (27 mục):\n"
            + "\n".join(f"  - word{i}" for i in range(27))
            + "\n\n**Hội thoại**:\n  - A: Hello."
        ),
    )

    assert result.faithful
    assert result.issue_codes == []


def test_the_answer_must_carry_its_provenance():
    """Without a page number the answer cannot be traced back to the book."""
    result = verify_answer(
        question="Từ vựng trang 12 là gì?",
        wanted_content_types=["vocabulary"],
        rows=[_row("apple")],
        answer_text="**Từ vựng**:\n  - apple",
        require_provenance=True,
    )

    assert not result.faithful
    assert any("provenance" in issue for issue in result.issues)


def test_the_answer_with_provenance_is_faithful():
    result = verify_answer(
        question="Từ vựng trang 12 là gì?",
        wanted_content_types=["vocabulary"],
        rows=[_row("apple", page="12")],
        answer_text="**Từ vựng**:\n  - apple\n\nNguồn: trang 12; nguồn: book.pdf.",
        require_provenance=True,
    )

    assert result.faithful


# ---------------------------------------------------------------------------
# Evidence coverage
# ---------------------------------------------------------------------------


def test_evidence_coverage_reports_the_unused_rows():
    """Two rows retrieved, one of them never mentioned in the answer."""
    result = verify_answer(
        question="Từ vựng trang 12 là gì?",
        wanted_content_types=["vocabulary"],
        rows=[_row("apple"), _row("banana")],
        answer_text="**Từ vựng**:\n  - apple",
    )

    assert result.evidence_coverage < 1.0
    assert result.unused_evidence == ["banana"]


def test_all_evidence_used_gives_full_evidence_coverage():
    result = verify_answer(
        question="Từ vựng trang 12 là gì?",
        wanted_content_types=["vocabulary"],
        rows=[_row("apple"), _row("banana")],
        answer_text="**Từ vựng**:\n  - apple\n  - banana",
    )

    assert result.evidence_coverage == 1.0
    assert result.unused_evidence == []


# ---------------------------------------------------------------------------
# The gate
# ---------------------------------------------------------------------------


def test_the_gate_blocks_an_incomplete_unfaithful_answer():
    result = verify_answer(
        question="Từ vựng và hội thoại trang 12?",
        wanted_content_types=["vocabulary", "dialogue"],
        rows=[_row("apple")],
        answer_text="**Từ vựng**:\n  - apple\n  - pineapple",
    )

    assert not result.complete
    assert not result.faithful
    assert not result.passed


def test_the_gate_passes_a_complete_faithful_answer():
    result = verify_answer(
        question="Từ vựng trang 12?",
        wanted_content_types=["vocabulary"],
        rows=[_row("apple")],
        answer_text="**Từ vựng**:\n  - apple\n\nNguồn: trang 12.",
        require_provenance=True,
    )

    assert result.passed
    assert result.complete
    assert result.faithful


@pytest.mark.parametrize(
    "answer_text",
    [
        "",
        "   ",
    ],
)
def test_an_empty_answer_never_passes_the_gate(answer_text: str):
    result = verify_answer(
        question="Từ vựng trang 12?",
        wanted_content_types=["vocabulary"],
        rows=[_row("apple")],
        answer_text=answer_text,
    )

    assert not result.passed
    assert not result.complete
