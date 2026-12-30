"""Source-backed, no-LLM clarification for mistyped Unit identifiers.

Never infer a Unit from malformed text. Only suggest Unit numbers backed by
registered book profiles; keep the original requested study activities.
"""
from __future__ import annotations

import re

_MALFORMED = re.compile(r"(?i)\bunit\s*(\d{1,2})([a-zA-ZÀ-ỹ]+)(?![\w])")
_UNIT = re.compile(r"(?i)\bunit\s*(\d{1,2})(?![\w])")
_GRADE = re.compile(r"(?i)\b(?:lớp|lop|grade)\s*(1[0-2]|[1-9])(?!\d)")


def suggest_unit_correction(question: str, grade_scope: int | None = None) -> list[dict]:
    if len(question) > 1800:
        return []
    malformed = _MALFORMED.search(question)
    valid = _UNIT.search(question)
    if malformed is None and valid is None:
        return []
    number = int((malformed or valid).group(1))
    explicit_grade = _GRADE.search(question)
    grade = int(explicit_grade.group(1)) if explicit_grade else grade_scope
    if grade is None or grade not in range(1, 13):
        return []
    if explicit_grade and grade_scope and grade != grade_scope:
        return []  # existing grade-selection error handler
    from src.rag.kb_adapter import KBDataReader
    reader = KBDataReader()
    available = set()
    for volume in (1, 2):
        try:
            source = reader.registered_source(grade, volume)
        except (OSError, ValueError, KeyError, TypeError):
            continue
        for file in (reader.profiles_root / source.source_sha256).glob("unit-*.json"):
            try:
                available.add(int(file.stem.split("-")[1]))
            except (ValueError, IndexError):
                pass
    if not available or (malformed is None and number in available):
        return []
    # When entered '1ă', prioritize Unit 1, not invented 'Unit 11'.
    nearest = sorted(available, key=lambda n: (abs(n-number), n))
    choices = ([number] if number in available else []) + [
        n for n in nearest if n != number
    ][:2]
    marker = malformed or valid
    suggestions = []
    for unit in choices:
        corrected = question[:marker.start()] + f"Unit {unit}" + question[marker.end():]
        suggestions.append({
            "label": f"Unit {unit} · lớp {grade}",
            "question": corrected,
            "unit": unit,
            "grade": grade,
        })
    return suggestions


def clarification_text(question: str, choices: list[dict]) -> str:
    options = ", ".join(f"Unit {x['unit']}" for x in choices)
    return (
        "Mình chưa xác định chắc chắn Unit bạn muốn học. "
        "Mình cần xác nhận bài học trước khi trả lời để không lấy nhầm nội dung.\n\n"
        f"Bạn muốn hỏi **{options}**? Bạn có thể chọn câu hỏi gợi ý bên dưới "
        "hoặc nói rõ Unit; mình sẽ giữ nguyên các yêu cầu còn lại."
    )
