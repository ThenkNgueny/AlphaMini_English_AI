"""Grounded VI/EN query understanding for *concepts*, not question fixtures.

This is an offline ontology-concept matcher, NOT an LLM and NOT full natural
language understanding. Semantic aliases are attached to RDF evidence
concepts; each user's scope/quantity/skill filters are extracted separately.
Novel formulations can compose known concepts instead of requiring one regex
per entire question. Unknown/ambiguous intents fail closed.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata

# Controlled ontology vocabulary, NOT example questions or stored answers.
_CONCEPTS: dict[str, tuple[str, ...]] = {
    "exercise": (
        "bai tap", "luyen tap", "thuc hanh", "bai luyen", "lam bai",
        "cau hoi thuc hanh", "bai doc hieu", "bai nghe",
        "luyen viet", "luyen noi", "luyen nghe", "luyen doc",
        "exercises", "exercise", "practice",
        "practice questions", "tasks", "workbook", "assignment",
    ),
    "activity": (
        "hoat dong", "tro choi", "activities", "activity", "classwork",
        "learning activities",
    ),
    "review": (
        "on tap", "phan on", "bai on", "tu on", "tu kiem tra",
        "self check", "selfcheck", "revision", "review",
        "fun time", "extension activities", "consolidation",
    ),
    "test": (
        "bai kiem tra", "de kiem tra", "kiem tra", "bai thi", "de thi",
        "quiz", "quizzes", "tests", "test", "assessment", "assessments", "exam", "exams",
        "evaluate", "evaluation",
    ),
    "grammar": (
        "ngu phap", "cau truc ngu phap", "grammar", "grammatical",
        "grammatical structure", "sentence structure",
    ),
    "sentence": (
        "mau cau", "cau mau", "cau vi du", "sentence patterns",
        "sentence pattern", "example sentences", "sample sentences",
        "sentence structures",
    ),
    "vocabulary": (
        "tu vung", "tu moi", "danh sach tu", "wordlist", "vocabulary",
        "vocab", "lexicon", "glossary", "words",
    ),
    "pronunciation": (
        "phien am", "phat am", "cach doc", "ipa", "phonetic",
        "pronunciation", "pronunciations", "pronounce",
    ),
    "dialogue": (
        "hoi thoai", "doi thoai", "cuoc tro chuyen", "conversations",
        "conversation", "dialogues", "dialogue",
    ),
}
_SKILLS: dict[str, tuple[str, ...]] = {
    "listen": ("nghe", "luyen nghe", "listening", "listen", "audio"),
    "read": ("doc hieu", "luyen doc", "reading", "read"),
    "write": ("tap viet", "luyen viet", "writing", "write"),
    "speak": ("luyen noi", "noi", "speaking", "speak", "talk", "hoi dap"),
}
_COUNT = re.compile(r"\b(?:bao nhieu|may|dem|count|how many|so luong|number of)\b")
_REVIEW_NUM = re.compile(r"\b(?:review|on tap|phan on|bai on|revision|fun time)(?:\s*(?:so|number|no))?\s*(\d{1,2})\b")
_ITEM_NUM = re.compile(r"\b(?:cau|question|exercise|bai tap)\s*(\d{1,2})\b")
_ANSWERS = re.compile(r"\b(?:giai|loi giai|dap an|correct answer|answer key|solution|solutions|solve)\b")


def fold(value: str) -> str:
    value = value.casefold().replace("đ", "d")
    value = "".join(c for c in unicodedata.normalize("NFD", value)
                    if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", value)).strip()


def _hits(text: str, vocabulary: dict[str, tuple[str, ...]]) -> list[str]:
    padded = " " + text + " "
    found = []
    for concept, aliases in vocabulary.items():
        if any(" " + fold(alias) + " " in padded for alias in aliases):
            found.append(concept)
    return found


@dataclass(frozen=True)
class SemanticRequest:
    facets: tuple[str, ...]
    operation: str
    skills: tuple[str, ...] = ()
    review_number: int | None = None
    review_subtype: str | None = None
    item_number: int | None = None
    asks_for_answers: bool = False
    interpretation: str = "controlled_ontology_concepts"


def interpret(question: str) -> SemanticRequest | None:
    """Derive a *query specification*; no book number or response is hardcoded."""
    compact = fold(question)
    found = _hits(compact, _CONCEPTS)
    if not found:
        return None
    # Nested "exercises in Review" refers to a REVIEW section, not arbitrary
    # exercises mixed across the book. Otherwise preserve genuine combinations.
    if "review" in found and ("exercise" in found or "activity" in found):
        found = [f for f in found if f not in ("exercise", "activity")]
    if "test" in found and "exercise" in found:
        found = [f for f in found if f != "exercise"]
    # An explicit request for grammar *exercises* requires an item-to-topic
    # binding, which unreviewed SourceBlocks do not currently certify.
    # Return both evidence types rather than pretend they are linked.
    match_review = _REVIEW_NUM.search(compact)
    match_item = _ITEM_NUM.search(compact)
    return SemanticRequest(
        facets=tuple(found),
        operation="count" if _COUNT.search(compact) else "list",
        skills=tuple(_hits(compact, _SKILLS)),
        review_number=int(match_review.group(1)) if match_review else None,
        review_subtype=(
            "self_check" if " self check " in " " + compact + " " else
            "fun_time" if " fun time " in " " + compact + " " else
            "extension" if " extension activities " in " " + compact + " " else
            "review" if "review" in found else None
        ),
        item_number=int(match_item.group(1)) if match_item else None,
        asks_for_answers=bool(_ANSWERS.search(compact)),
    )
