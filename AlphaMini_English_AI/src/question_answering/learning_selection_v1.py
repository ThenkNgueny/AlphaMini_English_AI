"""Intent for selecting a registered lesson through conversation.

A scope change is an explicit action. An ordinary question about another
grade/Unit must not silently unlock the current source filter.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata

from src.robot.spoken_numbers import normalize_education_numbers


def _fold(value: str) -> str:
    text = unicodedata.normalize("NFD", value.lower().replace("đ", "d"))
    return "".join(ch for ch in text if unicodedata.category(ch) != "Mn")


def _normalize(value: str) -> str:
    text = _fold(value)
    text = re.sub(r"(?<=[a-z])(?=\d)", " ", text)
    text = re.sub(r"[,.!?;:]+", " ", text)
    text = re.sub(r"\b(?:lop|khoi|grade|class)\b", "lớp", text)
    text = re.sub(r"\b(?:bai(?: hoc)?|unit|lesson)\b", "unit", text)
    text = re.sub(r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\b",
                  lambda m: str(("one two three four five six seven eight nine ten eleven twelve".split()).index(m[0])+1), text)
    text = normalize_education_numbers(text)[0]
    return " ".join(_fold(text).split())


# Grammar handles a family of requests rather than matching the screenshot.
# Full-match prevents "học lớp 2 có từ gì?" from being treated as permission
# to change a scope, or a greeting from swallowing a mixed factual request.
_PREFIX = (
    r"(?:(?:xin )?chao(?: (?:ban|alphamini|mini|robot|bro))? )?"
    r"(?:(?:cho|giup) (?:em|minh|tui|toi|con) |hay |"
    r"(?:em|minh|tui|toi|con|to|tao|i) (?:(?:muon|can|se|xin|would like to|want to) )?)?"
    r"(?:(?:bat dau |tiep tuc )?(?:hoc|study|learn)(?: (?:tieng anh|chuong trinh|tu vung|ngu phap|mau cau|unit))?"
    r"(?: cua| cho)? |(?:chon|doi|chuyen|switch)(?: (?:hoc|sang|qua|to))? )?"
)
_SUFFIX = r"(?: (?:di|nhe|nha|a|voi|duoc khong|giup minh|giup tui))?"
_GRADE = r"(?:lop)\s+(?:so\s+)?(?P<grade>\d{1,3})"
_UNIT = r"(?:unit)\s+(?:so|thu)?\s*(?P<unit>\d{1,3})"
_GRADE_FIRST = re.compile(_PREFIX + _GRADE + r"(?: (?:hoc |chon )?" + _UNIT + r")?" + _SUFFIX)
_UNIT_FIRST = re.compile(_PREFIX + _UNIT + r"(?: (?:cua |cho |trong )?" + _GRADE + r")?" + _SUFFIX)
_PROMPT = re.compile(
    r"(?:(?:em|minh|tui|toi|con) (?:muon|can) |cho (?:em|minh|tui|toi) |hay )?"
    r"(?:hoc|chon|bat dau hoc) (?:(?:1|mot) )?(?:unit|unit hoc) (?:cu the|bat ky|nao do)"
    + _SUFFIX
)


# A request to study the whole curriculum is a source-scope command, not
# a question about Grade 12. Match the entire normalized sentence so
# "What does Grade 12 teach?" never silently changes the current scope.
_ALL_GRADE_SELECTION = re.compile(
    r"(?:(?:toi|minh|tui|em|con) (?:muon|can|xin) |cho (?:em|minh|tui|toi|con) )?"
    r"(?:(?:bat dau|tiep tuc) )?"
    r"(?:hoc|chon|chuyen(?: sang)?|doi(?: sang)?|mo|learn|study|switch(?: to)?) "
    r"(?:(?:tieng anh|chuong trinh) )?"
    r"(?:"
    r"(?:full|toan bo|tat ca(?: cac)?|ca) (?:12|muoi hai|cac) lop"
    r"|(?:full|tat ca|toan bo) (?:cac )?lop"
    r"|(?:tu )?lop 1 (?:den|toi) lop 12"
    r")"
    r"(?: (?:di|nhe|nha|a|voi|duoc khong|giup minh|giup tui))?",
    re.I,
)


@dataclass(frozen=True)
class Selection:
    grade: int | None = None
    unit: int | None = None
    prompt: bool = False
    all_grades: bool = False


def parse_selection(question: str) -> Selection | None:
    if not isinstance(question, str) or len(question) > 170:
        return None
    text = _normalize(question)
    if _ALL_GRADE_SELECTION.fullmatch(text):
        return Selection(all_grades=True)
    if _PROMPT.fullmatch(text):
        return Selection(prompt=True)
    for rule in (_GRADE_FIRST, _UNIT_FIRST):
        match = rule.fullmatch(text)
        if match:
            g, u = match["grade"], match["unit"]
            return Selection(int(g) if g is not None else None, int(u) if u is not None else None)
    return None


def lesson_followup(question: str, grade: int | None, unit: int | None) -> str | None:
    """Resolve a short activity request only after an actual lesson is locked."""
    if grade is None or unit is None or len(question) > 90:
        return None
    topic = _normalize(question)
    where = f"Unit {unit} lớp {grade}"
    if re.fullmatch(r"(?:(?:hoc|lay|liet ke|cho em|minh muon hoc) )?tu vung(?: (?:di|nhe|unit nay|cua unit nay))?", topic):
        return f"Lấy từ vựng {where}"
    if re.fullmatch(r"(?:(?:hoc|lay|cho em|minh muon hoc) )?(?:ngu phap|mau cau)(?: (?:di|nhe|unit nay|cua unit nay))?", topic):
        return f"Ngữ pháp {where} là gì?"
    if re.fullmatch(r"(?:unit (?:nay|do) hoc gi|hoc gi|bat dau bai hoc|bat dau unit)", topic):
        return f"Nội dung {where} là gì?"
    return None
