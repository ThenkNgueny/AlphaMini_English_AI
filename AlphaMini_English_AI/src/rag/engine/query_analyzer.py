"""Source-first query analysis for the student RAG API.

Parses book/grade/volume/Unit via the established deterministic router, then
explicit Lesson, Section and Task references. Never infers a Lesson from Unit
page offsets or an audio track. The extraction is inspectable in API traces.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, asdict

from .unified_rag import route

LESSON_RE = re.compile(r"\b(?:lesson|bài\s+học|tiết)\s*([1-9]\d?)\b",re.I)
TASK_RE = re.compile(r"\b(?:activity|exercise|task|bài\s+tập)\s*(?:số\s*)?(\d{1,2})\b",re.I)
SECTION_RE = re.compile(
    r"\b(getting\s+started|a\s+closer\s+look\s*[12]|"
    r"communication|skills?\s*[12]|looking\s+back|project|"
    r"listen\s+and\s+repeat|listen\s+and\s+tick|"
    r"review\s*\d+|starter)\b", re.I,
)
_VI_LESSON_RE = re.compile(r"\b(?:lesson|bài\s+học|tiết)\b",re.I)


@dataclass(frozen=True)
class QueryAnalysis:
    intent: str
    term: str | None
    grade: int | None
    volume: int | None
    unit_number: int | None
    document_id: str | None
    lesson_number: int | None
    section: str | None
    activity_number: int | None
    pdf_page: int | None
    page_kind: str | None
    conflicts: tuple[str,...]
    retrieval_query: str
    requires_lesson_evidence: bool
    source_scope: str

    def as_dict(self):
        d=asdict(self)
        d["conflicts"]=list(self.conflicts)
        return d


def analyze(question: str, *, grade=None,volume=None,unit_number=None,
            document_id=None) -> QueryAnalysis:
    p=route(question,grade=grade,volume=volume,unit_number=unit_number,
            document_id=document_id)
    lesson=LESSON_RE.search(question)
    section=SECTION_RE.search(question)
    task=TASK_RE.search(question)
    lesson_no=int(lesson.group(1)) if lesson else None
    section_name=(re.sub(r"\s+"," ",section.group(1)).title() if section else None)
    activity=int(task.group(1)) if task else None
    # Students explicitly requesting a numbered Lesson or Section must not
    # receive a Unit-wide Wordlist or Book Map range as if it were lesson text.
    requires_lesson=bool(lesson_no is not None or section_name is not None)
    # Embed terms + structural context, not a guessed document location.
    if p.term:
        tokens=[p.term]
        if p.grade:tokens.append(f"tiếng Anh Global Success lớp {p.grade}")
        if p.unit_number:tokens.append(f"Unit {p.unit_number}")
        if lesson_no:tokens.append(f"Lesson {lesson_no}")
        if section_name:tokens.append(section_name)
        if p.intent == "vocabulary":
            tokens.append("từ vựng nghĩa tiếng Việt IPA")
        elif p.intent == "vocabulary_occurrence":
            tokens.append("vị trí trong sách trang PDF Unit từ vựng")
        embed_query=" ".join(tokens)
    else:
        embed_query=question.strip()
    scope=("lesson" if requires_lesson else
           "unit" if p.unit_number is not None else
           "book" if p.grade is not None or p.document_id is not None else
           "global")
    return QueryAnalysis(
        intent=p.intent,term=p.term,grade=p.grade,volume=p.volume,
        unit_number=p.unit_number,document_id=p.document_id,
        lesson_number=lesson_no,section=section_name,
        activity_number=activity,pdf_page=p.pdf_page,page_kind=p.page_kind,
        conflicts=p.conflicts,retrieval_query=embed_query,
        requires_lesson_evidence=requires_lesson,source_scope=scope
    )
