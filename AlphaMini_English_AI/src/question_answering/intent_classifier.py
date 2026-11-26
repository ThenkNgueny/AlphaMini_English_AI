"""QA intent classifier (rule-based, action-first) — Phase 5, PHASE 20 rewrite.

Phan loai cau hoi theo **action** (nguoi dung muon lam gi) truoc, roi den
**subject** (noi dung nao), **cuoi cung** moi den entity.

Viet lai sau PHASE 20 vi ban cu match theo *entity*:
``LIST_UNITS`` co regex ``\\b(bai hoc|bai|danh sach|list|units?)\\b`` — chu
"Unit" trong "Unit 10" (mot *thuc the*) duoc coi nhu hanh dong "liet ke
unit", nen cau hoi "Describe the lesson content and activities on page 68"
bi phan loai LIST_UNITS va moi dieu kien trang bi bo qua.

Quy tac moi
------------
1. **Count** ("bao nhieu", "how many") thang tat ca.
2. **Loai noi dung cu the** (vocabulary / dialogue / activity / exercise /
   track / review / grammar / sentence / topic / lesson) -> intent rieng.
3. **Pham vi dac biet** (page > lesson > unit > book) -> intent dung pham vi
   vi; chi con lai khi khong co loai noi dung cu the nao.
4. **Hanh dong liet ke** -> LIST_UNITS / LIST_GRADES / LIST_BOOKS.
5. **Hanh dong mo ta** ("la gi", "about", "describe", "noi dung") ->
   GET_UNIT_INFO / GET_BOOK_INFO.
6. Khong khop -> UNKNOWN.

Layer: src/question_answering/intent_classifier.py
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from .entity_linker import detect_content_types, detect_scope

__version__ = "2.0.0"


@dataclass(frozen=True)
class IntentDecision:
    """Ket qua phan loai intent.

    intent: ten intent
    confidence: 0.0..1.0
    matched_pattern: pattern regex da match (debug)
    action: hanh dong nguoi dung muon thuc hien (list/describe/count/lookup)
    content_type: loai noi dung duoc yeu cau (neu co)
    """

    intent: str
    confidence: float
    matched_pattern: str = ""
    action: str = ""
    content_type: str = ""


UNKNOWN = IntentDecision("UNKNOWN", 0.0, "")


# --- Hanh dong -------------------------------------------------------------

_COUNT_RE = re.compile(
    r"\b(?:bao\s*nhi[eu]u|bao\s+nhiêu|how\s+many|count|đếm|dem|số\s+lượng|so\s*luong)\b", re.IGNORECASE
)

_LIST_RE = re.compile(
    r"\b(?:list|lists|listing|enumerate|enumerating|all\s+the)\b"
    r"|\bdanh\s*s[aá]ch\b"
    r"|\bli[eê]t\s*k[eê]\b"
    r"|\b(?:nh[uư]ng|c[aá]c)\b[^?]{0,60}\bnao\b"
    r"|\bwhich\b[^?]{0,60}\b(?:are|is|do|does)\b",
    re.IGNORECASE,
)

_DESCRIBE_RE = re.compile(
    r"\b(?:describe|describes|describing|m[oô]\s*t[aả]|introduce|introducing|"
    r"explain|explaining|what(?:'s| is| are| does| do)\b|"
    r"n[oô]i\s*dung|content\s+of|contents\b|about\b|"
    r"la\s*gi|gi\s*\?|co\s*gi|cho\s*minh\s*thay)\b",
    re.IGNORECASE,
)

# --- Chu de "danh sach" (generic plural subject) ---------------------------

_UNIT_GENERIC_RE = re.compile(
    r"\b(?:units?|b[aâ]i\s*h[oọ]c)\b", re.IGNORECASE
)

def _is_unit_catalogue_request(question: str) -> bool:
    """Recognize a *list* of Units, not a numbered Unit or Unit contents.

    Accent/colloquial normalization here is only for the requested operation.
    Book, grade and volume restrictions remain the normal EntityLinker slots.
    """
    folded = unicodedata.normalize("NFD", question.lower())
    folded = "".join(ch for ch in folded
                     if unicodedata.category(ch) != "Mn").replace("đ", "d")
    folded = " ".join(folded.split())
    if not re.search(r"\b(?:units?|bai\s+hoc)\b", folded):
        return False
    # Written number ("Unit two") and Arabic number ("Unit 2") are
    # both scope constraints, not requests to list Unit titles.
    if re.search(
        r"\bunit\s*(?:\d{1,2}|one|two|three|four|five|six|seven|"
        r"eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|"
        r"sixteen|seventeen|eighteen|nineteen|twenty)\b", folded,
    ):
        return False
    # A request to LIST grammar/vocabulary/sentences inside a Unit has
    # a different object. The Unit is only its location constraint.
    if re.search(
        r"\b(?:grammar|grammatical|vocabulary|vocab|lexical|"
        r"sentences?|examples?|dialogues?|dialog|exercises?|"
        r"ngu\s*phap|tu\s*vung|mau\s*cau|bai\s*tap|phat\s*am)\b",
        folded,
    ):
        return False
    if re.search(r"\b(?:bao nhieu|how many|count|dem)\b", folded):
        return False
    return bool(re.search(
        r"\b(?:liet\s+ke|danh\s+sach|tat\s+ca|toan\s+bo|"
        r"lay|cho\s+(?:toi|tui|minh)|dua\s+ra|hien\s+thi|"
        r"list|enumerate|all|show|give|find)\b", folded,
    ) or re.search(r"\b(?:cac|nhung)\s+units?\b", folded))

_GRADE_GENERIC_RE = re.compile(
    r"\b(?:grades?|kho[ií]\b|l[oó]p)\b", re.IGNORECASE
)
_BOOK_GENERIC_RE = re.compile(
    r"\b(?:books?|s[aá]ch)\b", re.IGNORECASE
)


#: Mapping loai noi dung -> intent.
_CONTENT_INTENT: dict[str, str] = {
    "vocabulary": "GET_VOCAB",
    "dialogue": "GET_DIALOGUE",
    "activity": "GET_ACTIVITY",
    "exercise": "GET_EXERCISE",
    "track": "GET_TRACK",
    "review": "GET_REVIEW",
    "test": "GET_TEST",
    "grammar": "GET_GRAMMAR",
    "sentence": "GET_SENTENCE",
    "topic": "GET_TOPIC",
    "lesson": "GET_LESSON_CONTENT",
}

#: Do tin cay cua tung intent (gia tri cho confidence).
_CONFIDENCE: dict[str, float] = {
    "COUNT": 0.95,
    "GET_VOCAB": 0.85,
    "GET_DIALOGUE": 0.85,
    "GET_ACTIVITY": 0.85,
    "GET_EXERCISE": 0.85,
    "GET_TRACK": 0.85,
    "GET_REVIEW": 0.85,
    "GET_TEST": 0.85,
    "GET_GRAMMAR": 0.85,
    "GET_SENTENCE": 0.85,
    "GET_TOPIC": 0.8,
    "GET_PAGE_CONTENT": 0.85,
    "GET_LESSON_CONTENT": 0.85,
    "GET_UNIT_INFO": 0.85,
    "GET_BOOK_INFO": 0.8,
    "LIST_UNITS": 0.9,
    "LIST_GRADES": 0.9,
    "LIST_BOOKS": 0.9,
}


def _first_content_intent(content_types: list[str]) -> str | None:
    """Intent cua loai noi dung dac biet, neu co **mot** loai duy nhat.

    Khi cau hoi nhac toi nhieu loai ("lesson content and activities") thi
    khong duy nhat — pham vi (page/lesson/unit) moi la thu tach chinh.
    """
    if len(content_types) != 1:
        return None
    return _CONTENT_INTENT.get(content_types[0])


def classify_intent(question: str) -> IntentDecision:
    """Tra ve intent phu hop nhat.

    Args:
        question: cau hoi cua nguoi dung (VI/EN).

    Returns:
        :class:`IntentDecision` — ``UNKNOWN`` khi khong khop quy tac nao.
    """
    if not question or not question.strip():
        return UNKNOWN
    from .lexical_intent_v3 import normalize_question
    from .source_sentence_batch_v3 import primary_request_clause
    # A subordinate condition such as 'If fewer than 10 sentences...' must
    # not replace the primary list/book/vocabulary operation with COUNT.
    text = normalize_question(primary_request_clause(question))

    # Cross-book occurrence and Word Sense requests are lexical queries,
    # not generic LIST_BOOKS / LIST_GRADES questions. Share this parser
    # with the v3 QA executor so intent and query cannot diverge.
    from .lexical_intent_v3 import parse_lexical_question
    from .lexical_intent_v3 import parse_reverse_lexical_question
    lexical = parse_reverse_lexical_question(text) or parse_lexical_question(text)
    if lexical is not None:
        return IntentDecision(
            lexical.intent, 0.94, f"lexical:{lexical.term}",
            action="compare" if lexical.intent == "COMPARE_WORD_SENSE" else "lookup",
            content_type="vocabulary",
        )

    # "Lấy từ của sách lớp 5 tập 1" requests vocabulary FROM a book.
    # A generic GET_BOOK_INFO lookup cannot answer with any vocabulary.
    # This rule is lexical-list syntax, not a hardcoded grade or headword.
    if (not re.search(
        r"\btừ\s+(?:lớp|lop|khối|khoi|grade)\s*(?:1[0-2]|[1-9])\s*"
        r"(?:đến|tới|den|toi|to|[-–])\s*"
        r"(?:(?:lớp|lop|khối|khoi|grade)\s*)?(?:1[0-2]|[1-9])\b",
        text, re.I,
    ) and re.search(
        r"\b(?:lấy|lay|cho|liệt\s*kê|liệt\s*ke|tìm|tim|danh\s*sách)\b"
        r"[^?\n]{0,55}?\b(?:các\s+|những\s+)?từ\s+"
        r"(?:(?:của|trong|ở|tại|từ)\s+)?"
        r"(?:sách|bộ\s+sách|lớp|khối|tập|global\s+success)\b",
        text, re.I,
    )):
        return IntentDecision(
            "GET_VOCAB", _CONFIDENCE["GET_VOCAB"],
            "list_book_vocabulary", action="list", content_type="vocabulary",
        )

    content_types = detect_content_types(text)
    # Review exercises are one scoped request, not two incompatible intents.
    if set(content_types) in ({"review", "exercise"}, {"test", "exercise"},
                              {"review", "activity"}, {"test", "activity"}):
        section = "test" if "test" in content_types else "review"
        target = _CONTENT_INTENT[section]
        return IntentDecision(target, _CONFIDENCE[target],
                              f"section_exercises:{section}", action="lookup",
                              content_type=section)

    # 1) COUNT — "bao nhieu unit", "how many units".
    m = _COUNT_RE.search(text)
    if m:
        return IntentDecision(
            "COUNT", _CONFIDENCE["COUNT"], m.group(0), action="count"
        )

    # Plural Unit catalogue is the PRIMARY operation even when the user
    # requests an overview of the topic/context for EACH Unit. It outranks
    # generic content_type 'topic', but not a numeric Unit or COUNT request.
    if _is_unit_catalogue_request(text):
        return IntentDecision(
            "LIST_UNITS", _CONFIDENCE["LIST_UNITS"],
            "source_unit_catalogue", action="list",
        )

    # 2) Loai noi dung dac biet (chi khi duy nhat mot loai).
    content_intent = _first_content_intent(content_types)
    if content_intent:
        ctype = content_types[0]
        return IntentDecision(
            content_intent,
            _CONFIDENCE.get(content_intent, 0.8),
            f"content_type:{ctype}",
            action="lookup",
            content_type=ctype,
        )

    list_action = bool(_LIST_RE.search(text))
    describe_action = bool(_DESCRIBE_RE.search(text))
    scope = detect_scope(text)

    # 3) Pham vi **trang** — thu tach chinh khi nguoi dung chi dinh trang.
    #    Thoi diem nay dung truoc ca loai noi dung: "describe the lesson
    #    content and activities on page 68" nhac toi **hai** loai noi dung,
    #    nen khong duy nhat — nhung pham vi trang van la pham vi can truy.
    if scope == "page":
        if content_types and len(content_types) == 1:
            content_intent = _CONTENT_INTENT.get(content_types[0])
            if content_intent:
                return IntentDecision(
                    content_intent,
                    _CONFIDENCE.get(content_intent, 0.8),
                    f"content_type:{content_types[0]}",
                    action="lookup",
                    content_type=content_types[0],
                )
        return IntentDecision(
            "GET_PAGE_CONTENT",
            _CONFIDENCE["GET_PAGE_CONTENT"],
            "scope:page",
            action="describe" if describe_action else "lookup",
        )

    # 4) Pham vi **lesson** — noi dung cua mot bai hoc.
    if scope == "lesson":
        return IntentDecision(
            "GET_LESSON_CONTENT",
            _CONFIDENCE["GET_LESSON_CONTENT"],
            "scope:lesson",
            action="lookup",
        )

    # 5) Pham vi **unit** — thong tin tong quan ve mot don vi.
    #    "Unit 10" la *thuc the*, khong phai yeu cau liet ke danh sach.
    if scope == "unit":
        return IntentDecision(
            "GET_UNIT_INFO",
            _CONFIDENCE["GET_UNIT_INFO"],
            "scope:unit",
            action="describe",
        )

    # 6) Pham vi **sach / khoi** — thong tin tong quan ve quyen sach.
    #    "Tap 1" la pham vi *sach*, nhung "List all units in Global Success
    #    3 - Tap 1" van la yeu cau **liet ke**: hanh dong "list" manh hon
    #    pham vi sach.
    if scope == "book" and not list_action:
        return IntentDecision(
            "GET_BOOK_INFO",
            _CONFIDENCE["GET_BOOK_INFO"],
            "scope:book",
            action="describe",
        )

    # 7) Hanh dong liet ke — chi khi chu de la *danh sach* chung (khong co
    #    so thu tu cu the), va khong co hanh dong "mo ta" manh hon.
    unit_generic = bool(_UNIT_GENERIC_RE.search(text))
    grade_generic = bool(_GRADE_GENERIC_RE.search(text))
    book_generic = bool(_BOOK_GENERIC_RE.search(text))

    if list_action and not describe_action:
        if unit_generic:
            return IntentDecision(
                "LIST_UNITS", _CONFIDENCE["LIST_UNITS"], "list_action:units",
                action="list",
            )
        if grade_generic and not unit_generic:
            return IntentDecision(
                "LIST_GRADES", _CONFIDENCE["LIST_GRADES"], "list_action:grades",
                action="list",
            )
        if book_generic and not unit_generic and not grade_generic:
            return IntentDecision(
                "LIST_BOOKS", _CONFIDENCE["LIST_BOOKS"], "list_action:books",
                action="list",
            )

    # 8) Chu de chung (khong co so thu tu cu the) + "la gi" — van la mot
    #    danh sach: "Cac khoi la gi?" = "Which grades are there?".
    if grade_generic and not unit_generic and not book_generic:
        return IntentDecision(
            "LIST_GRADES", _CONFIDENCE["LIST_GRADES"], "generic:grades",
            action="list",
        )
    if unit_generic and not grade_generic and not book_generic:
        return IntentDecision(
            "LIST_UNITS", _CONFIDENCE["LIST_UNITS"], "generic:units",
            action="list",
        )

    return IntentDecision(
        "UNKNOWN", 0.0, "", action="describe" if describe_action else ""
    )


__all__ = ["IntentDecision", "classify_intent", "UNKNOWN"]
