"""Fail-closed grade validation before sampling, retrieval, or LLM routing.

An unsupported explicit grade must never become an unscoped search.
"""
from __future__ import annotations
import re

_GRADE = re.compile(r"(?<!\w)(?:lớp|lop|khối|khoi|grade|class)\s*(?:số\s*)?(\d+)(?!\d)", re.IGNORECASE)


def unsupported_explicit_grade(question: str) -> int | None:
    if not isinstance(question, str):
        return None
    for match in _GRADE.finditer(question):
        grade = int(match.group(1))
        if not 1 <= grade <= 12:
            return grade
    return None


def grade_scope_message(grade: int) -> str:
    return (f"Không có lớp {grade} trong kho Global Success. "
            "Hệ thống chỉ hỗ trợ lớp 1 đến lớp 12. "
            "Không lấy từ vựng của lớp khác để thay thế; hãy chọn lớp hợp lệ.")
