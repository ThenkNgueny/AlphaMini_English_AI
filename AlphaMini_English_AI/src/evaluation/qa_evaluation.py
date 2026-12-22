"""M09.5 — labeled evaluation của tầng QA.

Vì sao module này tồn tại
-----------------------
Đặc tả M09.5 nói rõ: *"không đánh giá hệ thống chỉ bằng việc câu trả lời
có vẻ hợp lý"*, và yêu cầu đo các tiêu chí: answer correctness, answer
completeness, faithfulness, evidence coverage, retrieval precision /
recall, context consistency.

Trước PHASE 31 repo **không** có phép đo nào như vậy: toàn bộ test là
"hỏi → nhận" (assert có/không có kết quả), không đo **độ đúng**.  Vì vậy
không ai biết hệ thống đúng bao nhiêu — chỉ biết nó không crash.

Thiết kế
--------
* **Bộ case có nhãn** nằm ở ``data/qa_eval/m09_5_golden_set.json`` — nhãn
  là **dữ liệu**, không phải code, nên đổi bộ đánh giá không phải sửa
  test.
* **Runner** đo từng case và tổng hợp theo *loại câu hỏi*.
* Kết quả mang **bằng chứng**: mỗi case báo cáo cái gì thiếu, cái gì
  thừa.

Nguyên tắc
----------
* **Không hard-code** nội dung sách trong code: nhãn ở file JSON.
* Case **không có dữ liệu** là bắt buộc — hệ thống phải nói "không có
  dữ liệu" thay vì bịa.
* Một case **không có kỳ vọng** thì không thể đánh giá ⇒ không tính là
  đúng.

Layer: src/evaluation/qa_evaluation.py
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Sequence

__version__ = "1.0.0"


#: Nơi bộ case có nhãn được nạp từ (mặc định).
DEFAULT_GOLDEN_SET = Path("data/qa_eval/m09_5_golden_set.json")

#: Các loại câu hỏi M09.5 yêu cầu bộ đánh giá phải phủ.
REQUIRED_KINDS: tuple[str, ...] = (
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
)


def _norm(text: str) -> str:
    """Normalise for comparison: case-fold, collapse whitespace."""
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _contains_term(haystack_norm: str, term: str) -> bool:
    """``term`` có xuất hiện trong ``haystack_norm`` như một **từ** không?

    So khớp theo ranh giới từ, không phải chuỗi con: "b" **không** khớp
    "kb" — nếu so chuỗi con thì một mục cấm 1 ký tự sẽ khớp vô tình vào
    hầu hết câu trả lời.
    """
    if not term or not haystack_norm:
        return False
    pattern = r"(?<![0-9a-zà-ỹ])" + re.escape(term.lower()) + r"(?![0-9a-zà-ỹ])"
    return re.search(pattern, haystack_norm) is not None


@dataclass(frozen=True)
class EvaluationCase:
    """Một câu hỏi có nhãn.

    Attributes:
        id: mã case — duy nhất trong bộ.
        question: câu hỏi.
        kind: loại câu hỏi (xem :data:`REQUIRED_KINDS`).
        expected_contains: các chuỗi **phải** xuất hiện trong câu trả lời.
        forbidden: các chuỗi **không được** xuất hiện.
        must_not_contain: các chuỗi không được xuất hiện (dùng cho case
            "không có dữ liệu").
        expected_rows: số dòng bằng chứng mong đợi (tuỳ chọn).
        expected_rows_min: số dòng bằng chứng **tối thiểu** (tuỳ chọn).
        expected_rows_max: số dòng bằng chứng **tối đa** (tuỳ chọn).
        note: ghi chú cho người đọc bộ đánh giá.
    """

    id: str
    question: str
    kind: str
    expected_contains: tuple[str, ...] = ()
    forbidden: tuple[str, ...] = ()
    must_not_contain: tuple[str, ...] = ()
    expected_rows: int | None = None
    expected_rows_min: int | None = None
    expected_rows_max: int | None = None
    note: str = ""

    @classmethod
    def from_dict(cls, raw: dict) -> "EvaluationCase":
        def _int_or_none(key: str) -> int | None:
            value = raw.get(key)
            return int(value) if value is not None else None

        return cls(
            id=str(raw.get("id") or ""),
            question=str(raw.get("question") or ""),
            kind=str(raw.get("kind") or ""),
            expected_contains=tuple(raw.get("expected_contains") or ()),
            forbidden=tuple(raw.get("forbidden") or ()),
            must_not_contain=tuple(raw.get("must_not_contain") or ()),
            expected_rows=_int_or_none("expected_rows"),
            expected_rows_min=_int_or_none("expected_rows_min"),
            expected_rows_max=_int_or_none("expected_rows_max"),
            note=str(raw.get("note") or ""),
        )


@dataclass
class CaseResult:
    """Kết quả của một case.

    Attributes:
        case: case đã đánh giá.
        correct: case có đạt không.
        missing: nội dung **thiếu** so với nhãn.
        unexpected: nội dung **có** nhưng không có trong nhãn.
        answered: câu trả lời đã dùng để đánh giá.
    """

    case: EvaluationCase
    correct: bool
    missing: list[str] = field(default_factory=list)
    unexpected: list[str] = field(default_factory=list)
    answered: str = ""

    def to_dict(self) -> dict:
        return {
            "id": self.case.id,
            "kind": self.case.kind,
            "question": self.case.question,
            "correct": self.correct,
            "missing": list(self.missing),
            "unexpected": list(self.unexpected),
        }


@dataclass
class EvaluationReport:
    """Tổng hợp một lần đánh giá.

    Attributes:
        results: kết quả từng case.
        by_kind: điểm theo loại câu hỏi.
    """

    results: list[CaseResult] = field(default_factory=list)
    by_kind: dict[str, dict[str, int]] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def passed(self) -> int:
        return sum(1 for r in self.results if r.correct)

    @property
    def accuracy(self) -> float:
        """Tỉ lệ đúng — 0.0 khi không có case nào (không phải 1.0)."""
        if not self.results:
            return 0.0
        return self.passed / len(self.results)

    def to_dict(self) -> dict:
        return {
            "total": self.total,
            "passed": self.passed,
            "accuracy": round(self.accuracy, 4),
            "by_kind": {k: dict(v) for k, v in sorted(self.by_kind.items())},
            "results": [r.to_dict() for r in self.results],
        }


def evaluate_case(
    case: EvaluationCase,
    *,
    answer_text: str,
    rows: Sequence[dict] | None = None,
) -> CaseResult:
    """Đánh giá một case.

    Args:
        case: case có nhãn.
        answer_text: câu trả lời của hệ thống.
        rows: các dòng bằng chứng đã truy xuất.

    Returns:
        :class:`CaseResult` — nêu rõ cái gì thiếu và cái gì thừa.
    """
    answer = answer_text or ""
    answer_norm = _norm(answer)
    missing: list[str] = []
    unexpected: list[str] = []

    for expected in case.expected_contains:
        if _contains_term(answer_norm, expected):
            continue
        # A multi-word expectation may be a *phrase* that the answer
        # breaks across two bullets — fall back to a plain substring
        # check before reporting it missing.
        if " " in expected and _norm(expected) in answer_norm:
            continue
        missing.append(expected)

    for forbidden in case.forbidden:
        if _contains_term(answer_norm, forbidden):
            unexpected.append(forbidden)

    for forbidden in case.must_not_contain:
        if _contains_term(answer_norm, forbidden):
            unexpected.append(forbidden)

    if case.expected_rows is not None and rows is not None:
        if len(rows) != case.expected_rows:
            missing.append(
                f"<{case.expected_rows} dòng bằng chứng, thực tế {len(rows)}>"
            )
    if case.expected_rows_min is not None and rows is not None:
        if len(rows) < case.expected_rows_min:
            missing.append(
                f"<ít nhất {case.expected_rows_min} dòng bằng chứng, "
                f"thực tế {len(rows)}>"
            )
    if case.expected_rows_max is not None and rows is not None:
        if len(rows) > case.expected_rows_max:
            missing.append(
                f"<nhiều nhất {case.expected_rows_max} dòng bằng chứng, "
                f"thực tế {len(rows)}>"
            )

    # A case with no expectation cannot be judged — it is not "correct".
    has_expectation = bool(
        case.expected_contains
        or case.forbidden
        or case.must_not_contain
        or case.expected_rows is not None
        or case.expected_rows_min is not None
        or case.expected_rows_max is not None
    )

    return CaseResult(
        case=case,
        correct=bool(has_expectation and not missing and not unexpected),
        missing=missing,
        unexpected=unexpected,
        answered=answer,
    )


def run_evaluation(
    cases: Iterable[EvaluationCase],
    *,
    answer_for: Callable[[EvaluationCase], tuple[str, list[dict]]],
) -> EvaluationReport:
    """Chạy bộ đánh giá và tổng hợp.

    Args:
        cases: các case có nhãn.
        answer_for: hàm trả về ``(câu trả lời, dòng bằng chứng)`` cho
            một case.

    Returns:
        :class:`EvaluationReport`.
    """
    report = EvaluationReport()
    for case in cases:
        answer_text, rows = answer_for(case)
        result = evaluate_case(case, answer_text=answer_text, rows=rows)
        report.results.append(result)
        bucket = report.by_kind.setdefault(
            case.kind, {"total": 0, "passed": 0}
        )
        bucket["total"] += 1
        if result.correct:
            bucket["passed"] += 1
    return report


def load_cases(path: Path | str | None = None) -> list[EvaluationCase]:
    """Nạp bộ case có nhãn từ file JSON.

    Args:
        path: đường dẫn file; mặc định là :data:`DEFAULT_GOLDEN_SET`.

    Returns:
        Danh sách :class:`EvaluationCase`.
    """
    target = Path(path) if path else DEFAULT_GOLDEN_SET
    raw = json.loads(target.read_text(encoding="utf-8"))
    entries = raw.get("cases") if isinstance(raw, dict) else raw
    return [EvaluationCase.from_dict(entry) for entry in entries or []]


__all__ = [
    "CaseResult",
    "DEFAULT_GOLDEN_SET",
    "EvaluationCase",
    "EvaluationReport",
    "REQUIRED_KINDS",
    "evaluate_case",
    "load_cases",
    "run_evaluation",
]
