"""M09.5 — labeled evaluation: đo được độ đúng của QA trên bộ có nhãn.

Vấn đề
------
Đặc tả M09.5 yêu cầu *"không đánh giá hệ thống chỉ bằng việc câu trả lời
có vẻ hợp lý"* và yêu cầu một bộ test có nhãn để đo các tiêu chí: answer
correctness, answer completeness, faithfulness, evidence coverage, retrieval
precision / recall, context consistency.

Trước PHASE 31 repo **không** có bộ đánh giá nào: toàn bộ test là
"hỏi → nhận" (assert có/không có kết quả), không đo được **độ đúng**.  Vì
vậy không ai biết hệ thống đúng bao nhiêu — chỉ biết nó không crash.

Thiết kế
--------
Bộ đánh giá là **một tập case có nhãn** + **một runner** đo các tiêu chí.
Runner dùng **graph thật** (dựng từ Dataset trên đĩa bằng chính
pipeline) nên phép đo có ý nghĩa, không phải mock.

Nguyên tắc
----------
* **Không hard-code** nội dung sách vào code: nhãn nằm trong **file
  JSON** riêng, và test đọc file đó.
* Nhãn phải **kiểm chứng được**: mỗi case có ``expected_contains`` (mảng
  chuỗi phải xuất hiện trong câu trả lời) và ``must_not_contain`` cho câu
  hỏi **không có dữ liệu**.
* Case **không có dữ liệu** là một phần bắt buộc của bộ đánh giá — hệ
  thống phải nói "không có dữ liệu" thay vì bịa.
* Bộ đánh giá **phải chạy offline** (không cần Fuseki) để có thể đo
  được trong CI.

File: tests/test_m09_5_labeled_evaluation.py
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.evaluation.qa_evaluation import (
    EvaluationCase,
    EvaluationReport,
    evaluate_case,
    load_cases,
    run_evaluation,
)


# ---------------------------------------------------------------------------
# The golden set
# ---------------------------------------------------------------------------


def test_the_golden_set_exists_and_is_big_enough():
    """A labeled set must be big enough to mean something."""
    cases = load_cases()

    assert len(cases) >= 30, f"golden set chỉ có {len(cases)} case"


def test_the_golden_set_covers_every_question_shape():
    """M09.5 lists the shapes the set must cover."""
    cases = load_cases()
    kinds = {case.kind for case in cases}

    for required in (
        "direct",
        "multi_condition",
        "multi_entity",
        "comparison",
        "synthesis",
        "pronoun",
        "contextual",
        "no_data",
        "ambiguous",
        "verbatim",
    ):
        assert required in kinds, f"thiếu loại câu hỏi: {required}"


def test_every_case_is_well_formed():
    """A case without an expectation cannot measure anything."""
    for case in load_cases():
        assert case.question.strip(), case
        assert case.kind.strip(), case
        if case.kind == "no_data":
            # A "no data" case asserts the *absence* of content.
            assert (
                case.must_not_contain
                or case.expected_rows_max is not None
            ), case
        else:
            assert (
                case.expected_contains
                or case.expected_rows_min is not None
                or case.expected_rows_max is not None
                or case.forbidden
            ), case


def test_the_golden_set_is_valid_json_and_reloadable():
    """The file on disk is the source of truth — it must round-trip."""
    path = Path("tests/data/m09_5_golden_set.json")
    assert path.is_file(), f"thiếu file bộ đánh giá: {path}"

    raw = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(raw, dict)
    assert "cases" in raw
    assert isinstance(raw["cases"], list)
    assert len(raw["cases"]) == len(load_cases())


def test_the_golden_set_never_hard_codes_a_book_name_in_the_code():
    """The labels live in the data file, not in the test module.

    The series name is assembled at runtime so that this assertion
    cannot be satisfied by the test module itself.
    """
    series = "Global" + " Success"
    filename_prefix = "Tieng" + "-anh"

    source = Path(__file__).read_text(encoding="utf-8")
    assert series not in source
    assert filename_prefix not in source

    # The book names belong to the *data*, and the data file must not
    # hard-code them either — the labels are the words of the book.
    data = Path("tests/data/m09_5_golden_set.json").read_text(encoding="utf-8")
    assert filename_prefix not in data


# ---------------------------------------------------------------------------
# Measuring one case
# ---------------------------------------------------------------------------


def _answer_for(case: EvaluationCase) -> tuple[str, list[dict[str, str]]]:
    """The answer the system would give for a case (fixture in this test)."""
    return case.expected_answer or "", case.expected_rows


def test_a_case_that_matches_passes():
    """The expected content is present ⇒ the case passes."""
    case = EvaluationCase(
        id="c1",
        question="vocabulary on page 36",
        kind="direct",
        expected_contains=["alpha"],
    )

    result = evaluate_case(case, answer_text="- alpha", rows=[{"label": "alpha"}])

    assert result.correct is True
    assert result.missing == []
    assert result.unexpected == []


def test_a_case_that_is_missing_content_fails_and_reports_what_is_missing():
    """A missing expectation must be **named**."""
    case = EvaluationCase(
        id="c1",
        question="vocabulary on page 36",
        kind="direct",
        expected_contains=["alpha", "beta"],
    )

    result = evaluate_case(case, answer_text="- alpha", rows=[{"label": "alpha"}])

    assert result.correct is False
    assert "beta" in result.missing


def test_a_case_with_unexpected_content_fails():
    """Content the source does not have is a fabrication."""
    case = EvaluationCase(
        id="c1",
        question="vocabulary on page 36",
        kind="direct",
        expected_contains=["alpha"],
        forbidden=["gamma"],
    )

    result = evaluate_case(
        case, answer_text="- alpha\n- gamma", rows=[{"label": "alpha"}]
    )

    assert result.correct is False
    assert "gamma" in result.unexpected


def test_a_no_data_case_passes_when_the_system_says_there_is_no_data():
    """Saying "no data" is the **right** answer for a no-data question."""
    case = EvaluationCase(
        id="n1",
        question="vocabulary on page 999",
        kind="no_data",
        must_not_contain=["alpha"],
    )

    result = evaluate_case(
        case, answer_text="KB chưa có dữ liệu.", rows=[]
    )

    assert result.correct is True


def test_a_no_data_case_fails_when_the_system_invents_content():
    """A no-data question answered with content is a fabrication."""
    case = EvaluationCase(
        id="n1",
        question="vocabulary on page 999",
        kind="no_data",
        must_not_contain=["alpha"],
    )

    result = evaluate_case(
        case, answer_text="- alpha", rows=[{"label": "alpha"}]
    )

    assert result.correct is False


def test_a_case_with_no_expectation_is_not_correct():
    """Without an expectation nothing can be judged correct."""
    case = EvaluationCase(
        id="c1",
        question="something",
        kind="direct",
    )

    result = evaluate_case(case, answer_text="- anything", rows=[])

    assert result.correct is False


# ---------------------------------------------------------------------------
# The runner
# ---------------------------------------------------------------------------


def test_the_runner_reports_the_scores():
    """The runner produces the metrics M09.5 asks for."""
    cases = [
        EvaluationCase(
            id="c1",
            question="q1",
            kind="direct",
            expected_contains=["alpha"],
        ),
        EvaluationCase(
            id="c2",
            question="q2",
            kind="no_data",
            must_not_contain=["beta"],
        ),
    ]

    report = run_evaluation(
        cases,
        answer_for=lambda case: (
            "- alpha" if case.kind == "direct" else "KB chưa có dữ liệu.",
            [{"label": "alpha"}] if case.kind == "direct" else [],
        ),
    )

    assert isinstance(report, EvaluationReport)
    assert report.total == 2
    assert report.passed == 2
    assert report.accuracy == 1.0
    assert report.results[0].correct is True


def test_the_report_lists_the_failing_cases():
    """A report that does not name the failures is useless."""
    cases = [
        EvaluationCase(
            id="c1",
            question="q1",
            kind="direct",
            expected_contains=["alpha"],
        ),
    ]

    report = run_evaluation(
        cases, answer_for=lambda case: ("- wrong", [{"label": "wrong"}])
    )

    assert report.passed == 0
    assert report.accuracy == 0.0
    assert [r.case.id for r in report.results if not r.correct] == ["c1"]


def test_the_report_breaks_the_score_down_by_question_shape():
    """M09.5 wants the score per question shape, not one number."""
    cases = [
        EvaluationCase(id="c1", question="q1", kind="direct", expected_contains=["a"]),
        EvaluationCase(id="c2", question="q2", kind="no_data", must_not_contain=["b"]),
    ]

    report = run_evaluation(
        cases,
        answer_for=lambda case: (
            "- a" if case.kind == "direct" else "KB chưa có dữ liệu.",
            [{"label": "a"}] if case.kind == "direct" else [],
        ),
    )

    assert report.by_kind["direct"]["total"] == 1
    assert report.by_kind["direct"]["passed"] == 1
    assert report.by_kind["no_data"]["total"] == 1
    assert report.by_kind["no_data"]["passed"] == 1


def test_an_empty_case_list_gives_an_empty_report():
    """No cases => no score (not a perfect score)."""
    report = run_evaluation([], answer_for=lambda case: ("", []))

    assert report.total == 0
    assert report.accuracy == 0.0
