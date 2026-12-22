"""Source-verified named Unit questions, independent of any hardcoded title.

Only rewrites a natural-language study question after an *exact* complete
Unit heading match against registered physical SourceBlocks. The returned
Unit/grade/volume are typed, not inferred from approximate embeddings or LLM.
Ambiguous titles deliberately do not authorize a rewrite without context.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from .entity_linker import link_entities
from .source_grade_study_summary_v1 import (
    GradeStudyIntent, registered_grade_study, _compact,
)
from .source_unit_study_summary_v2 import _fold
from src.ingestion.grade_collections import ALL_VOLUMES


@dataclass(frozen=True)
class NamedUnitStudy:
    title: str
    grade: int
    volume: int
    unit: int
    graph: str
    canonical_question: str


# Grammar belongs to question understanding; the printed title comes from
# source data, not this expression. Vietnamese accents (including a typing
# error such as 'cài') are normalized only in the interrogative *suffix*.
_STUDY_SUFFIX = re.compile(
    r"^(?P<title>.+?)\s+"
    r"(?:(?P<grade>(?:lop|khoi|grade|class)\s*\d{1,2})\s+)?"
    r"(?:(?P<volume>(?:tap|quyen|volume|vol)\s*[12])\s+)?"
    r"(?P<task>(?:day(?:\s+hoc)?|hoc|noi)(?:\s+ve)?"
    r"(?:\s+(?:cai|dieu|nhung|noi\s+dung|chu\s+de))?\s+(?:gi|nao)|"
    r"tom\s+tat|tong\s+quan|noi\s+dung(?:\s+chinh)?(?:\s+la\s+gi)?|"
    r"chu\s+de(?:\s+la\s+gi)?)$"
)


def _named_title(question: str) -> str | None:
    raw = str(question or "").strip()
    if not 9 <= len(raw) <= 220:
        return None
    folded = _fold(raw).rstrip(" ?!.,")
    if re.search(r"\b(?:unit|lesson|bai)\s*\d+\b", folded):
        return None  # Existing explicit Unit/lesson handlers retain priority.
    if re.search(r"\b(?:ipa|phat am|nghia|dich|tu vung|ngu phap|"
                 r"bao nhieu|so sanh|vi du|bai tap)\b", folded):
        return None  # Do not hijack lexical, grammar and count intents.
    match = _STUDY_SUFFIX.fullmatch(folded)
    if match is None:
        return None
    title = match.group("title")
    # A grade question is not a Unit title question. Other Vietnamese
    # framing terms must never be treated as the name of an English Unit.
    if (re.match(r"^(?:lop|khoi|grade|class|tieng\s+anh|chuong\s+trinh|global\s+success|english)\b", title)
            or re.search(r"\b(?:lop|khoi|grade|class)\s*\d+\b", title)):
        return None
    if not 2 <= len(title) <= 110 or len(title.split()) > 12:
        return None
    return title


def resolve_named_unit_study(
    question: str, *, grade_scope: int | None = None,
    context_grade: int | None = None, selected_graph: str | None = None,
    reader=None,
) -> NamedUnitStudy | None:
    """An exact registered heading picks the matching Unit without guessing.

    Explicit grade outranks context; otherwise a verified prior grade may
    disambiguate *only among matching real titles*. If several titles remain
    in the same scope, return None for existing clarification/fallback routes.
    """
    title = _named_title(question)
    if title is None:
        return None
    entities = link_entities(question)
    if len(entities.grades) > 1 or len(entities.volumes) > 1:
        return None
    explicit = entities.grades[0] if entities.grades else grade_scope
    if grade_scope is not None and explicit is not None and grade_scope != explicit:
        return None
    volume = entities.volumes[0] if entities.volumes else None
    if reader is None:
        from src.rag.kb_adapter import KBDataReader
        reader = KBDataReader()

    matches = []
    for grade in sorted(ALL_VOLUMES):
        if explicit is not None and grade != explicit:
            continue
        units, _ = registered_grade_study(
            GradeStudyIntent(grade, volume, question),
            reader=reader, graph_filter=selected_graph,
        )
        # Preserve every printed character while tolerating OCR-joined
        # spacing (e.g. `REMEMBERINGTHEPAST` vs `Remembering the past`).
        matches.extend(u for u in units if _compact(u["title"]) == _compact(title))
    if not matches:
        return None
    # A conversational prior grade can only restrict this real title set;
    # it never manufactures a missing Unit in the previous textbook.
    if explicit is None and context_grade is not None:
        local = [u for u in matches if u["grade"] == context_grade]
        if local:
            matches = local
    if len(matches) != 1:
        return None

    found = matches[0]
    grade, vol, unit = (int(found[k]) for k in ("grade", "volume", "unit"))
    return NamedUnitStudy(
        title=str(found["title"]), grade=grade, volume=vol, unit=unit,
        graph=str(found["source_graph"]),
        canonical_question=f"Unit {unit} lớp {grade} tập {vol} học những gì?",
    )
