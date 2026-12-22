"""QA entity linker (rule-based) — Phase 5, PHASE 20 rewrite.

Trich xuat **toan bo** dieu kien cua cau hoi, khong chi grade/unit/topic:

* Grade / Volume / Book — phan biet "Global Success 3 – Tap 1" (mot
  cuon sach) voi "Global Success 3" (ca bo tap) va voi "Unit 10".
* Unit / Lesson — hai cap khac nhau, khong gop chung (xem ``_UNIT_RE``
  va ``_LESSON_RE``).
* Page — trang vat ly cua PDF.
* Content type — loai noi dung nguoi dung hoi (vocabulary, dialogue,
  activity, exercise, track, review, grammar, lesson, sentence, topic).
* Scope — pham vi truy xuat: ``page`` > ``lesson`` > ``unit`` > ``book``
  > ``grade`` > ``""`` (khong ro).

Viet lai sau PHASE 20 vi ban cu gop ``unit|bai|lesson`` vao mot regex
(``_UNIT_RE``) nen khong phan biet duoc "Unit 10" voi "Lesson 1", va
khong trich duoc Book/Volume — thong tin "Global Success 3 – Tap 1" bi
bo qua hoan toan.

Layer: src/question_answering/entity_linker.py
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

__version__ = "2.0.0"


@dataclass
class EntityLinkingResult:
    """Ket qua entity linking tu cau hoi.

    Cac truong moi (``volumes``, ``lessons``, ``book_mentions``,
    ``content_types``, ``scope``) bo sung cho cac truong cu
    (``grades``, ``units``, ``pages``, ``topics``, ``vocab_terms``,
    ``raw_tokens``) — giu nguyen ten va thu tu de khong pha API cu.
    """

    grades: list[int] = field(default_factory=list)
    units: list[int] = field(default_factory=list)
    pages: list[int] = field(default_factory=list)
    topics: list[str] = field(default_factory=list)
    vocab_terms: list[str] = field(default_factory=list)
    raw_tokens: list[str] = field(default_factory=list)

    # --- PHASE 20 ---
    #: Tap cua bo sach (1, 2, ...).  ``Global Success 3 – Tap 1`` -> [1].
    volumes: list[int] = field(default_factory=list)
    #: Bai hoc (Lesson) — khac voi Unit.
    lessons: list[int] = field(default_factory=list)
    #: Chuoi tro toi hieu nguoi dung (vd "global success", "volume 1").
    book_mentions: list[str] = field(default_factory=list)
    #: Loai noi dung nguoi dung hoi (xem ``CONTENT_TYPES``).
    content_types: list[str] = field(default_factory=list)
    #: Pham vi truy xuat: page | lesson | unit | book | grade | "".
    scope: str = ""
    #: Requested list size such as "5 từ vựng", not a class/unit/page number.
    requested_count: int | None = None
    #: "toàn bộ", "tất cả", "all": request exhaustive *source candidates*,
    #: not an arbitrary default five results.
    all_requested: bool = False
    #: Section of a large source listing, distinct from textbook "tập".
    list_part: int = 1


#: Cac loai noi dung co the hoi.  Thu tu trong tuple la thu tu uu tien
#: khi nhieu loai cung xuat hien (vd "lesson content and activities").
CONTENT_TYPES: tuple[str, ...] = (
    "vocabulary",
    "dialogue",
    "activity",
    "exercise",
    "track",
    "review",
    "test",
    "grammar",
    "sentence",
    "topic",
    "lesson",
)


# --- Grade -----------------------------------------------------------------

_GRADE_RE = re.compile(
    r"\b(?:khoi|khối|lop|lớp|grade|class)\s*((?:1[0-2]|[1-9]))\b", re.IGNORECASE
)
_GRADE_DIGIT_RE = re.compile(r"\bg((?:1[0-2]|[1-9]))\b", re.IGNORECASE)
#: "Global Success 3" — con so sau ten series la khoi lop.
_GRADE_SERIES_RE = re.compile(
    r"\bglobal\s*success\s*((?:1[0-2]|[1-9]))\b", re.IGNORECASE
)
#: "GS3", "GS-G3", "gs g3" — khoi lop trong ten ngan.
_GRADE_GS_RE = re.compile(r"\bgs[-\s]*g?((?:1[0-2]|[1-9]))\b", re.IGNORECASE)

# Explicit local textbook name, not a random digit in a sentence.
_GRADE_VI_BOOK_RE = re.compile(
    r"\b(?:(?:sách|sach)\s+)?(?:tiếng|tieng)\s+anh\s+((?:1[0-2]|[1-9]))\b", re.I
)

# --- Volume (tap) ----------------------------------------------------------

_VOLUME_RE = re.compile(
    r"\b(?:tap|tập|quyen|quyển|volume|vol\.?|book)\s*([1-9])\b", re.IGNORECASE
)

# --- Unit / Lesson / Page --------------------------------------------------

#: Unit — cap lon hon Lesson.  "Unit 10", "don vi 10".
_UNIT_RE = re.compile(
    r"\b(?:unit|don\s*vi|đơn\s*vị)\s*([0-9]{1,2})\b", re.IGNORECASE
)
#: Lesson — cap nho hon Unit.  "Lesson 1", "bai 1", "bai hoc 1".
_LESSON_RE = re.compile(
    r"\b(?:lesson|bai|bài)\s*([0-9]{1,2})\b", re.IGNORECASE
)
_PAGE_RE = re.compile(
    r"\b(?:trang|page)\s*(?:pdf\s*)?([0-9]{1,4})\b", re.IGNORECASE
)

# --- Book mentions ---------------------------------------------------------

_SERIES_RE = re.compile(r"\bglobal\s*success\b", re.IGNORECASE)
_SLUG_RE = re.compile(r"\bgs[-\s]*g?((?:1[0-2]|[1-9]))[-\s]*b([1-9])\b", re.IGNORECASE)
_VOLUME_MENTION_RE = re.compile(
    r"\b(?:tap|tập|volume|vol\.?)\s*([1-9])\b", re.IGNORECASE
)

# --- Content types ---------------------------------------------------------

_CONTENT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "vocabulary",
        re.compile(
            r"\b(?:vocab\w*|words?|tu\s*vung|từ\s*vựng|tu\s*moi|từ\s*mới|nghia)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "dialogue",
        re.compile(
            r"\b(?:dialog\w*|conversations?|hoi\s*thoai|hội\s*thoại|"
            r"doi\s*thoai|đối\s*thoại|noi\s*chuyen|nói\s*chuyện|"
            r"mau\s*cau\s*chuyen|mẫu\s*câu\s*chuyện|"
            r"hieu\s*thoai|hiểu\s*thoại)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "activity",
        re.compile(
            r"\b(?:activit\w*|tasks?|hoat\s*dong|hoạt\s*động)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "exercise",
        re.compile(
            r"\b(?:exercises?|bai\s*tap|bài\s*tập)\b", re.IGNORECASE,
        ),
    ),
    ("track", re.compile(r"\btracks?\b", re.IGNORECASE)),
    (
        "test",
        re.compile(
            r"\b(?:tests?|quizzes?|assessments?|bài\s+kiểm\s+tra|"
            r"đề\s+kiểm\s+tra|kiểm\s+tra|bài\s+thi|đề\s+thi|"
            r"bai\s+kiem\s+tra|de\s+kiem\s+tra)\b", re.IGNORECASE,
        ),
    ),
    (
        "review",
        re.compile(r"\b(?:reviews?|on\s*tap|ôn\s*tập|self[- ]check|fun\s*time|"
            r"bài\s+ôn\s+tập|bai\s+on\s+tap|revision)\b", re.IGNORECASE),
    ),
    (
        "grammar",
        re.compile(
            r"\b(?:grammar|grammatical\s+(?:structures?|patterns?|rules?)|"
            r"ngu\s*phap|ngữ\s*pháp|cấu\s*trúc\s*(?:câu|ngữ\s*pháp)?|cau\s*truc\s*cau)\b", re.IGNORECASE,
        ),
    ),
    (
        "sentence",
        re.compile(
            r"\b(?:sentence\s*patterns?|mau\s*cau|mẫu\s*câu|câu\s+ví\s+dụ)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "topic",
        re.compile(
            r"\b(?:chu\s*de|chủ\s*đề|topics?)\b", re.IGNORECASE,
        ),
    ),
    (
        "lesson",
        re.compile(
            r"\b(?:lesson\s+content|nội\s*dung\s+bài\s*học|noi\s*dung\s+bai\s*hoc|"
            r"noi\s*dung\s+lesson|nội\s*dung\s+lesson)\b",
            re.IGNORECASE,
        ),
    ),
)

_VIET_TOPIC_RE = re.compile(
    r"\b(?:ve|topic|chu de)\s+([a-zA-ZÀ-ỹ]{2,})\b", re.IGNORECASE
)


def _append_unique(target: list, value) -> None:
    """Append ``value`` to ``target`` only when it is not there yet."""
    if value not in target:
        target.append(value)


def _extract_book_mentions(text: str) -> list[str]:
    """Chuoi tro toi hieu nguoi dung ve cuon sach.

    ``"Global Success 3 – Tap 1"`` -> ``["global success", "volume 1"]``
    ``"GS-G3-B1"``                   -> ``["gs-g3-b1"]``

    Day la *mentions* (chuoi tho), khong phai slug da chuan hoa — viec
    khop voi catalogue nam o tang graph scope, noi co the doc dung
    ``ex:slug`` / ``ex:gradeNumber`` / ``ex:bookNumber`` tu Fuseki.
    """
    out: list[str] = []
    for m in _SERIES_RE.finditer(text):
        _append_unique(out, "global success")
    for m in _SLUG_RE.finditer(text):
        _append_unique(out, f"gs-g{m.group(1)}-b{m.group(2)}")
    for m in _VOLUME_MENTION_RE.finditer(text):
        _append_unique(out, f"volume {m.group(1)}")
    return out


def detect_content_types(text: str) -> list[str]:
    """Cac loai noi dung nguoi dung hoi, theo thu tu uu tien.

    Dung chung voi :mod:`src.question_answering.intent_classifier` de hai
    tang phan loai khong lech nhau ve danh sach loai noi dung.
    """
    found: list[str] = []
    for name, pattern in _CONTENT_PATTERNS:
        if pattern.search(text):
            _append_unique(found, name)
    # A "mẫu câu chuyện" is one dialogue sample, not a request to
    # separately list sentence patterns and conversations.
    if ("dialogue" in found and "sentence" in found and
            re.search(r"\b(?:mẫu\s*câu\s*chuyện|mau\s*cau\s*chuyen)\b",
                      text, re.IGNORECASE)):
        found.remove("sentence")
    return found


#: Cac regex phat hien "pham vi dac biet" (co so thu tu cu the).
_SPECIFIC_PAGE_RE = _PAGE_RE
_SPECIFIC_UNIT_RE = _UNIT_RE
_SPECIFIC_LESSON_RE = _LESSON_RE
_SPECIFIC_VOLUME_RE = _VOLUME_RE
_SPECIFIC_GRADE_RES = (_GRADE_RE, _GRADE_DIGIT_RE, _GRADE_SERIES_RE, _GRADE_GS_RE)


def detect_scope(text: str) -> str:
    """Pham vi truy xuat suy ra tu **van ban** — thu tu dac biet den rong.

    ``page`` > ``lesson`` > ``unit`` > ``book`` > ``grade`` > ``""``.

    Chi pham vi **co so thu tu cu the** duoc coi la dac biet: "Unit 10"
    la pham vi Unit, nhung "cac unit" (khong co so) thi khong phai.
    """
    if not text:
        return ""
    if _SPECIFIC_PAGE_RE.search(text):
        return "page"
    if _SPECIFIC_LESSON_RE.search(text):
        return "lesson"
    if _SPECIFIC_UNIT_RE.search(text):
        return "unit"
    if _SPECIFIC_VOLUME_RE.search(text):
        return "book"
    for pattern in (*_SPECIFIC_GRADE_RES, _GRADE_VI_BOOK_RE):
        if pattern.search(text):
            return "grade"
    # English numbers written as words, including mixed "lớp four".
    # _SPOKEN_SCOPE_RE is defined later but available at invocation time.
    matches = []
    for found in _SPOKEN_SCOPE_RE.finditer(text):
        count = _parse_spoken_cardinal(found.group("count"))
        if count is None:
            continue
        label = found.group("scope").casefold().rstrip(".")
        if label in ("page","trang") and 1 <= count <= 9999:
            matches.append("page")
        elif label == "lesson" and 1 <= count <= 30:
            matches.append("lesson")
        elif label == "unit" and 1 <= count <= 30:
            matches.append("unit")
        elif label in ("vol","volume","book","tập","tap") and 1 <= count <= 2:
            matches.append("book")
        elif label in ("grade","class","lớp","lop","khối","khoi") and 1 <= count <= 12:
            matches.append("grade")
    for scope in ("page","lesson","unit","book","grade"):
        if scope in matches:
            return scope
    return ""


_REQUESTED_COUNT_RE = re.compile(
    r"(?<![A-Za-z0-9])([1-9]\d{0,2})\s*"
    r"(?:t\u1eeb\s*v\u1ef1ng|tu\s*vung|t\u1eeb\s*m\u1edbi|"
    r"m\u1eabu\s*c\u00e2u|mau\s*cau|"
    r"c\u1ea5u\s*tr\u00fac(?:\s*ng\u1eef\s*ph\u00e1p)?|cau\s*truc|"
    r"ng\u1eef\s*ph\u00e1p|ngu\s*phap|grammar|"
    r"vocab(?:ulary)?|words?|sentence\s*patterns?|bài\s*tập|bai\s*tap|"
    r"exercises?|câu\s+ví\s+dụ|hoạt\s*động|activit(?:y|ies))\b",
    re.IGNORECASE,
)
_SCOPE_NUMBER_PREFIX_RE = re.compile(
    r"(?:l\u1edbp|lop|kh\u1ed1i|khoi|grade|t\u1eadp|tap|volume|book|"
    r"unit|b\u00e0i|bai|lesson|trang|page)\s*$",
    re.IGNORECASE,
)


_NUMBER_WORD_VALUES = {
    "một": 1, "mot": 1, "hai": 2, "ba": 3, "bốn": 4,
    "bon": 4, "năm": 5, "nam": 5, "sáu": 6, "sau": 6,
    "bảy": 7, "bay": 7, "tám": 8, "tam": 8, "chín": 9,
    "chin": 9, "mười": 10, "muoi": 10,
    "one":1, "two":2, "three":3, "four":4, "five":5,
    "six":6, "seven":7, "eight":8, "nine":9, "ten":10,
    "eleven":11, "twelve":12, "thirteen":13, "fourteen":14,
    "fifteen":15, "sixteen":16, "seventeen":17, "eighteen":18,
    "nineteen":19, "twenty":20,
}
_WORD_COUNT_RE=re.compile(
    r"(?<!\w)("+ "|".join(map(re.escape,_NUMBER_WORD_VALUES)) +r")\s+"
    r"(?:từ\s*vựng|tu\s*vung|từ\s*mới|mẫu\s*câu|"
    r"cấu\s*trúc(?:\s*ngữ\s*pháp)?|ngữ\s*pháp|"
    r"bài\s*tập|câu\s+ví\s+dụ|vocab(?:ulary)?|"
    r"words?|sentence\s*patterns?|grammar|exercises?)\b",
    re.I
)


# Count usage examples independently from vocabulary-item and pattern counts.
_EXAMPLE_COUNT_RE = re.compile(
    r"(?<![A-Za-z0-9])([1-9][0-9]{0,2})\s+"
    r"(?:(?:english|tiếng\s+anh)\s+)?"
    r"(?:(?:examples?|sample)\s+)?"
    r"(?:sentences?(?!\s*patterns?)|câu\s+(?:tiếng\s+anh|có\s+sử\s+dụng|"
    r"có\s+dùng|sử\s+dụng|dùng|với\s+từ|chứa|ví\s+dụ))\b", re.I,
)
_EXAMPLE_WORD_COUNT_RE = re.compile(
    r"(?<!\w)("+"|".join(map(re.escape, _NUMBER_WORD_VALUES))+r")\s+"
    r"(?:(?:english|tiếng\s+anh)\s+)?"
    r"(?:(?:examples?|sample)\s+)?sentences?(?!\s*patterns?)\b", re.I,
)


def detect_requested_count(text: str) -> int | None:
    """Extract N in a request for N words/patterns; exclude grade/page N."""
    for match in _REQUESTED_COUNT_RE.finditer(text):
        prefix = text[max(0, match.start() - 17):match.start()]
        if _SCOPE_NUMBER_PREFIX_RE.search(prefix):
            continue
        return int(match.group(1))
    for match in _WORD_COUNT_RE.finditer(text):
        prefix=text[max(0,match.start()-17):match.start()]
        if _SCOPE_NUMBER_PREFIX_RE.search(prefix):
            continue
        return _NUMBER_WORD_VALUES[match.group(1).casefold()]
    for match in _EXAMPLE_COUNT_RE.finditer(text):
        if not _SCOPE_NUMBER_PREFIX_RE.search(text[max(0,match.start()-17):match.start()]):
            return int(match.group(1))
    for match in _EXAMPLE_WORD_COUNT_RE.finditer(text):
        return _NUMBER_WORD_VALUES[match.group(1).casefold()]
    return None


# Spoken English cardinal numbers (1..199) in an EXPLICIT scope only.
# No parsing of free text numerals as grade, volume or page.
_EN_CARDINAL_ONES = {
    "one":1, "two":2, "three":3, "four":4, "five":5,
    "six":6, "seven":7, "eight":8, "nine":9,
    "ten":10, "eleven":11, "twelve":12, "thirteen":13,
    "fourteen":14, "fifteen":15, "sixteen":16,
    "seventeen":17, "eighteen":18, "nineteen":19,
}
_EN_CARDINAL_TENS = {
    "twenty":20,"thirty":30,"forty":40,"fifty":50,
    "sixty":60,"seventy":70,"eighty":80,"ninety":90,
}
_EN_TENS_FRAGMENT = "(?:" + "|".join(_EN_CARDINAL_TENS) + ")"
_EN_ONES_FRAGMENT = "(?:" + "|".join(_EN_CARDINAL_ONES) + ")"
_EN_SINGLE_DIGIT_FRAGMENT = "(?:" + "|".join(list(_EN_CARDINAL_ONES)[:9]) + ")"
_EN_UNDER_HUNDRED_FRAGMENT = (
    "(?:" + _EN_TENS_FRAGMENT +
    r"(?:[\s-]" + _EN_SINGLE_DIGIT_FRAGMENT + r")?|" +
    _EN_ONES_FRAGMENT + ")"
)
_EN_CARDINAL_FRAGMENT = (
    r"(?:one\s+hundred(?:\s+(?:and\s+)?" +
    _EN_UNDER_HUNDRED_FRAGMENT + r")?|" +
    _EN_UNDER_HUNDRED_FRAGMENT + ")"
)
_SPOKEN_SCOPE_RE = re.compile(
    r"\b(?P<scope>grade|class|lớp|lop|khối|khoi|"
    r"vol(?:ume)?\.?|book|tập|tap|unit|lesson|page|trang)\s+"
    r"(?P<count>" + _EN_CARDINAL_FRAGMENT + r")\b", re.I,
)


def _parse_spoken_cardinal(text: str) -> int | None:
    text = re.sub(r"[-\s]+", " ", text.casefold().strip())
    if text in _EN_CARDINAL_ONES:
        return _EN_CARDINAL_ONES[text]
    if text in _EN_CARDINAL_TENS:
        return _EN_CARDINAL_TENS[text]
    if text.startswith("one hundred"):
        rest = text[len("one hundred"):].strip()
        if rest.startswith("and "):
            rest = rest[4:]
        if not rest:
            return 100
        tail = _parse_spoken_cardinal(rest)
        return (100 + tail) if tail and tail < 100 else None
    items = text.split()
    if len(items) == 2 and items[0] in _EN_CARDINAL_TENS and items[1] in _EN_CARDINAL_ONES:
        if _EN_CARDINAL_ONES[items[1]] < 10:
            return _EN_CARDINAL_TENS[items[0]] + _EN_CARDINAL_ONES[items[1]]
    return None


def link_entities(question: str) -> EntityLinkingResult:
    """Rule-based entity extraction.

    Ho tro:
    - Grade: "khoi 3", "lop 5", "grade 4", "g3", "Global Success 3"
    - Volume: "tap 1", "Tap 2", "volume 1"
    - Book: "Global Success 3 - Tap 1", "GS-G3-B1"
    - Unit:  "unit 5", "don vi 5"
    - Lesson: "lesson 12", "bai 12"
    - Page:  "trang 7", "page 12"
    - Content type: "tu vung", "hoi thoai", "hoat dong", "bai tap", "track"
    - Topic: "ve family", "topic animals"
    """
    if not question or not question.strip():
        return EntityLinkingResult()
    from .lexical_intent_v3 import normalize_question
    text = normalize_question(question)
    result = EntityLinkingResult()

    # --- Grades ---
    for pattern in (_GRADE_RE, _GRADE_DIGIT_RE, _GRADE_SERIES_RE,
                    _GRADE_GS_RE, _GRADE_VI_BOOK_RE):
        for m in pattern.finditer(text):
            g = int(m.group(1))
            if 1 <= g <= 12:
                _append_unique(result.grades, g)

    # --- Volumes (tap cua bo sach) ---
    for m in _VOLUME_RE.finditer(text):
        _append_unique(result.volumes, int(m.group(1)))

    # --- Units ---
    for m in _UNIT_RE.finditer(text):
        u = int(m.group(1))
        if 0 < u <= 30:
            _append_unique(result.units, u)

    # --- Lessons (khac Unit) ---
    for m in _LESSON_RE.finditer(text):
        lesson = int(m.group(1))
        if 0 < lesson <= 30:
            _append_unique(result.lessons, lesson)

    # --- Pages ---
    for m in _PAGE_RE.finditer(text):
        p = int(m.group(1))
        # A book never has more than a few hundred pages; a number above
        # that is not a page reference the KB could ever satisfy, so it
        # is kept as an *invalid* page rather than silently dropped —
        # the answer then says "no data for this page" instead of
        # answering about something else.
        if p > 0:
            _append_unique(result.pages, p)

    # --- English spelled-out numbers within explicit textbook scopes ---
    # This never treats "five vocabulary words" as Grade 5.
    for m in _SPOKEN_SCOPE_RE.finditer(text):
        number = _parse_spoken_cardinal(m.group("count"))
        label = m.group("scope").casefold().rstrip(".")
        if number is None:
            continue
        if label in ("grade","class","lớp","lop","khối","khoi") and 1 <= number <= 12:
            _append_unique(result.grades, number)
        elif label in ("vol","volume","book","tập","tap") and 1 <= number <= 2:
            _append_unique(result.volumes, number)
        elif label == "unit" and 1 <= number <= 30:
            _append_unique(result.units, number)
        elif label == "lesson" and 1 <= number <= 30:
            _append_unique(result.lessons, number)
        elif label in ("page","trang") and 1 <= number <= 9999:
            _append_unique(result.pages, number)

    # --- Book mentions ---
    result.book_mentions = _extract_book_mentions(text)

    # --- Content types ---
    result.content_types = detect_content_types(text)
    result.requested_count = detect_requested_count(text)
    result.all_requested = bool(re.search(
        r"\b(?:toàn\s+bộ|tất\s+cả|toàn\s+thể|tất\s+tần\s+tật|"
        r"all|entire|complete\s+list|full\s+list)\b",
        text, re.I,
    ))
    part = re.search(r"\b(?:phần|phan|part)\s*([1-9][0-9]?)\b", text, re.I)
    if part:
        result.list_part = int(part.group(1))

    # --- Topics ---
    for m in _VIET_TOPIC_RE.finditer(text):
        topic = m.group(1).lower().strip()
        if topic and topic not in result.topics:
            result.topics.append(topic)

    # --- Raw tokens (for vocab_term matching downstream) ---
    result.raw_tokens = [
        t.lower().strip(".,!?;:")
        for t in text.split()
        if t.strip()
    ]

    result.scope = detect_scope(text)
    # The numeric scope detector is intentionally strict; incorporate only
    # successfully extracted spoken scopes after recognition.
    if not result.scope:
        for label, values in (("page", result.pages),
                              ("lesson", result.lessons),
                              ("unit", result.units),
                              ("book", result.volumes),
                              ("grade", result.grades)):
            if values:
                result.scope = label
                break
    return result


__all__ = [
    "CONTENT_TYPES",
    "EntityLinkingResult",
    "detect_content_types",
    "detect_scope",
    "link_entities",
]
